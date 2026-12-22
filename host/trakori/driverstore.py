"""Stage an OEM driver package into the Windows driver store."""
from __future__ import annotations

import io
import shutil
import subprocess
import zipfile
from pathlib import Path

from printhub import winpackages

from .config import data_dir, is_windows, simulate
from .hidden import run as hidden_run


class DriverError(Exception):
    pass


def cache_root() -> Path:
    path = data_dir() / "DriverCache"
    path.mkdir(parents=True, exist_ok=True)
    return path


def cached_packages() -> list[dict[str, str]]:
    """Driver packages saved on this computer. The INF text is read once and reused."""
    grouped: dict[str, tuple[tuple[int, int], dict[str, str]]] = {}
    root = cache_root().resolve()
    for info in _packages():
        path = info.get("path")
        if not isinstance(path, Path):
            continue
        try:
            rel = Path(path).resolve().relative_to(root)
        except (OSError, ValueError):
            continue
        if len(rel.parts) < 2 or rel.parts[0].lower() == "incoming":
            continue
        ident = f"{rel.parts[0]}/{rel.parts[1]}"
        leaf = rel.parts[1].lower()
        kind = "pool" if leaf == "trakori" else "copier" if leaf.startswith("copier-") else "saved"
        rank = (_arch_rank(Path(path)), _kind_rank(Path(path)))
        current = grouped.get(ident)
        if current and current[0] >= rank:
            continue
        names = [str(name) for name in info.get("names") or []]
        grouped[ident] = (rank, {
            "id": ident,
            "brand": rel.parts[0],
            "kind": kind,
            "label": _preferred_name(names) or rel.parts[1],
        })
    for info in _ppd_packages():
        path = info.get("path")
        if not isinstance(path, Path):
            continue
        try:
            rel = Path(path).resolve().relative_to(root)
        except (OSError, ValueError):
            continue
        if len(rel.parts) < 2 or rel.parts[0].lower() == "incoming":
            continue
        ident = f"{rel.parts[0]}/{rel.parts[1]}"
        if ident in grouped:
            continue
        leaf = rel.parts[1].lower()
        kind = "pool" if leaf == "trakori" else "copier" if leaf.startswith("copier-") else "saved"
        grouped[ident] = ((0, 0), {
            "id": ident,
            "brand": rel.parts[0],
            "kind": kind,
            "label": str(info.get("label") or rel.parts[1]),
        })
    rows = [item[1] for item in grouped.values()]
    rows.sort(key=lambda row: (row["brand"].lower(), row["label"].lower()))
    return rows


def discard_package(package_id: str) -> str:
    """Delete one saved driver package. The folder must stay inside the cache."""
    text = (package_id or "").replace("\\", "/").strip("/")
    parts = text.split("/")
    if len(parts) != 2 or any(part in ("", ".", "..") for part in parts):
        raise DriverError("That driver package is not on this computer.")
    root = cache_root().resolve()
    dest = (root / parts[0] / parts[1]).resolve()
    if root not in dest.parents or not dest.is_dir() or parts[0].lower() == "incoming":
        raise DriverError("That driver package is not on this computer.")
    label = parts[1]
    infs = [path for path in list(dest.rglob("*.inf")) + list(dest.rglob("*.INF")) if path.is_file()]
    if infs:
        info = read_printer_inf(infs[0])
        names = [str(name) for name in (info or {}).get("names") or []]
        label = _preferred_name(names) or label
    try:
        shutil.rmtree(dest)
    except PermissionError:
        _remove_locked(dest)
    _forget_packages()
    return label


def _place_package(src: Path, dest: Path) -> None:
    """Copy a prepared package into the cache. Ask Windows when this account cannot write there."""
    try:
        if dest.exists():
            shutil.rmtree(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src, dest)
        return
    except PermissionError:
        if simulate() or not is_windows():
            raise DriverError("Windows needs an administrator to save this driver file.") from None
    script = (
        f"$src = '{_ps_quote(src)}'\r\n"
        f"$dest = '{_ps_quote(dest)}'\r\n"
        "if (Test-Path -LiteralPath $dest) { Remove-Item -LiteralPath $dest -Recurse -Force }\r\n"
        "New-Item -ItemType Directory -Force -Path (Split-Path -Parent $dest) | Out-Null\r\n"
        "Copy-Item -LiteralPath $src -Destination $dest -Recurse -Force\r\n"
    )
    ok, message = run_elevated(
        script,
        cancelled="Windows asked for permission to save this driver file, and that was cancelled.",
    )
    if not ok:
        raise DriverError(message)


def _remove_locked(dest: Path) -> None:
    if simulate() or not is_windows():
        raise DriverError("Windows needs an administrator to remove this driver file.")
    script = (
        f"$dest = '{_ps_quote(dest)}'\r\n"
        "if (Test-Path -LiteralPath $dest) { Remove-Item -LiteralPath $dest -Recurse -Force }\r\n"
    )
    ok, message = run_elevated(
        script,
        cancelled="Windows asked for permission to remove this driver file, and that was cancelled.",
    )
    if not ok:
        raise DriverError(message)


def stage_upload(filename: str, payload: bytes, *, folder: str = "", brand: str = "") -> dict[str, object]:
    """Save a Windows driver package on this PC. Create shared printer installs it later.

    folder is the cache directory under the brand. trakori is the admin pool.
    copier-<id> is one copier's own file. An empty folder uses the package's own name.
    """
    import tempfile
    work = Path(tempfile.mkdtemp(prefix="trakori-driver-"))
    try:
        safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in Path(filename).name) or "driver.zip"
        target = work / safe
        target.write_bytes(payload)
        package = _readable_package(target)
        info = winpackages.inspect_file(package)
        if not info:
            saved = _stage_mac_driver(target, work, folder=folder, brand=brand)
            if saved:
                return saved
            raise DriverError(_reject_message(target))
        leaf = folder.strip().replace("\\", "/").strip("/")
        if "/" in leaf or leaf.lower() in {"incoming", ".", ".."}:
            raise DriverError("That driver folder is not allowed.")
        brand_name = (brand or str(info["brand"])).replace("/", "-").replace(" ", "")
        if not brand_name or brand_name in {".", ".."}:
            raise DriverError("That driver has no brand.")
        dest = cache_root() / brand_name / (leaf or str(info["id"]))
        built = work / "package"
        built.mkdir()
        if _is_zip(package):
            _extract_zip(package, built)
            if not _has_inf(built):
                _unpack_nested_installer(built)
        else:
            shutil.copyfile(package, built / package.name)
        _place_package(built, dest)
        infs = _inf_paths(dest)
        message = "Saved in the driver cache."
        if infs and not is_windows():
            message = "Saved. Windows computers use this file. This Mac shares the printer with the Mac driver, or with IPP Everywhere when no Mac driver is saved."
        elif not infs:
            message = "The package was saved, but no .inf file was inside it."
        info["cached"] = str(dest)
        info["installed"] = False
        info["message"] = message
        _forget_packages()
        return info
    finally:
        shutil.rmtree(work, ignore_errors=True)


def stage_pool(brand: str, filename: str, payload: bytes) -> dict[str, object]:
    """Save the TraKoRi driver for one brand. A copier's own file is left where it is."""
    return stage_upload(filename, payload, folder="trakori", brand=brand)


def stage_copier(printer_id: str, brand: str, filename: str, payload: bytes) -> dict[str, object]:
    """Save a driver for one copier. It does not replace the TraKoRi driver."""
    safe = "".join(ch for ch in str(printer_id) if ch.isalnum() or ch in "_-")[:80]
    if not safe:
        raise DriverError("That copier is not on this host.")
    return stage_upload(filename, payload, folder=f"copier-{safe}", brand=brand)


def copier_folder(printer_id: str, brand: str) -> str:
    """The cache path stored on the copier, relative to the driver cache."""
    safe = "".join(ch for ch in str(printer_id) if ch.isalnum() or ch in "_-")[:80]
    key = (brand or "").replace("/", "-").replace(" ", "")
    return f"{key}/copier-{safe}"


def _reject_message(target: Path) -> str:
    if target.suffix.lower() in {".exe", ".msi"}:
        return "That installer did not unpack into a Windows driver. TraKoRi looked inside the .exe and did not find an .inf."
    return (
        "That file is not a driver TraKoRi can save. "
        "A Windows package needs an .inf. A Mac package can be a .ppd, .ppd.gz, .zip, .dmg, or .pkg."
    )


def _is_zip(path: Path) -> bool:
    if path.suffix.lower() == ".zip":
        return True
    try:
        return path.read_bytes()[:4] == b"PK\x03\x04"
    except OSError:
        return False


def _has_inf(folder: Path) -> bool:
    if not folder.is_dir():
        return False
    return any(path.is_file() and path.suffix.lower() == ".inf" for path in folder.rglob("*"))


def _inf_paths(folder: Path) -> list[Path]:
    found: list[Path] = []
    seen: set[str] = set()
    if not folder.is_dir():
        return found
    for path in folder.rglob("*"):
        if not path.is_file() or path.suffix.lower() != ".inf":
            continue
        key = str(path.resolve()).lower()
        if key in seen:
            continue
        seen.add(key)
        found.append(path)
    return found


def _zip_with_inf(data: bytes) -> bytes | None:
    """A setup .exe often has the driver zip appended after the program stub."""
    start = 0
    while True:
        pos = data.find(b"PK\x03\x04", start)
        if pos < 0:
            return None
        blob = data[pos:]
        try:
            with zipfile.ZipFile(io.BytesIO(blob)) as archive:
                names = [item.filename.lower() for item in archive.infolist()]
        except zipfile.BadZipFile:
            start = pos + 4
            continue
        if any(name.endswith(".inf") for name in names):
            return blob
        start = pos + 4


def _readable_package(target: Path) -> Path:
    """Return a zip or .inf. An .exe is unpacked when the driver files are packed inside it."""
    if target.suffix.lower() == ".inf":
        return target
    try:
        data = target.read_bytes()
    except OSError:
        return target
    blob = data if data.startswith(b"PK\x03\x04") else _zip_with_inf(data)
    if blob is not None and not data.startswith(b"PK\x03\x04"):
        inner = target.with_name(target.stem + "-inner.zip")
        inner.write_bytes(blob)
        return inner
    if blob is not None:
        return target
    folder = _extract_installer(target)
    if folder and _has_inf(folder):
        inner = target.with_name(target.stem + "-inner.zip")
        _zip_tree(folder, inner)
        return inner
    return target


def _extract_zip(package: Path, dest: Path) -> None:
    with zipfile.ZipFile(package) as archive:
        for member in archive.infolist():
            name = member.filename.replace("\\", "/")
            if member.is_dir() or ".." in Path(name).parts or name.startswith("/"):
                continue
            out = dest / name
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(archive.read(member))


def _unpack_nested_installer(dest: Path) -> None:
    """A downloaded zip sometimes contains only the maker's setup .exe."""
    installers = [
        path for path in dest.rglob("*")
        if path.is_file() and path.suffix.lower() in {".exe", ".msi"}
    ]
    for installer in installers:
        package = _readable_package(installer)
        if package != installer and _is_zip(package):
            _extract_zip(package, dest)
            if _has_inf(dest):
                return


def _zip_tree(folder: Path, dest: Path) -> None:
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in folder.rglob("*"):
            if path.is_file() and path.suffix.lower() != ".tar":
                archive.write(path, path.relative_to(folder).as_posix())


def _extract_installer(target: Path) -> Path | None:
    """Pull driver files out of a setup program without leaving them only inside the .exe."""
    if simulate() or not is_windows() or target.suffix.lower() not in {".exe", ".msi"}:
        return None
    root = target.with_name(target.stem + "-files")
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True)
    if target.suffix.lower() == ".msi":
        _admin_install(target, root)
        _expand_layout(root)
        return root if _has_inf(root) else None
    if _tar_extract(target, root):
        _admin_install_print_msis(root)
        _expand_layout(root)
    if not _has_inf(root):
        if any(path.suffix.lower() == ".cab" and path.is_file() for path in root.rglob("*")):
            _expand_nested_cabs(root)
        else:
            _expand_cab(target, root)
        _expand_layout(root)
    if _has_inf(root):
        return root
    attempts = [
        [str(target), f"/extract:{root}"],
        [str(target), "/extract", str(root)],
        [str(target), "/x", str(root)],
        [str(target), f"-o{root}", "-y"],
        [str(target), f"/T:{root}", "/C", "/Q"],
        [str(target), "/s", "/e", f"/f{root}"],
        [str(target), "/VERYSILENT", f"/DIR={root}", "/NORESTART", "/SUPPRESSMSGBOXES"],
    ]
    for args in attempts:
        if _has_inf(root):
            return root
        _quiet(args, 30)
    return root if _has_inf(root) else None


def _tar_extract(target: Path, dest: Path) -> bool:
    """Windows tar reads a WinRAR setup program, which is how Lexmark and others ship the driver."""
    try:
        done = hidden_run(
            ["tar", "-xf", str(target), "-C", str(dest)],
            capture_output=True, text=True, timeout=180,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0 and any(dest.rglob("*"))


def _print_driver_msi(path: Path) -> bool:
    text = str(path).lower().replace("\\", "/")
    if any(word in text for word in ("scan", "fax", "twain", "supportlink", "recycling", "informationcenter")):
        return False
    name = path.name.lower()
    return "print" in name or "driver" in name


def _admin_install(msi: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    folder = str(dest)
    if not folder.endswith("\\"):
        folder += "\\"
    _quiet(["msiexec.exe", "/a", str(msi), "/qn", f"TARGETDIR={folder}"], 180)


def _admin_install_print_msis(root: Path) -> None:
    msis = [path for path in root.rglob("*.msi") if path.is_file() and _print_driver_msi(path)]
    preferred = [
        path for path in msis
        if "/x64/" in str(path).lower().replace("\\", "/") or "x86_x64" in str(path).lower()
    ]
    for msi in preferred or msis:
        _admin_install(msi, root / "unpacked" / msi.stem)


def _source_names(inf: Path) -> dict[str, str]:
    wanted: dict[str, str] = {}
    section = ""
    for raw in _inf_text(inf).splitlines():
        line = raw.split(";", 1)[0].strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip().lower()
            continue
        if section.startswith("sourcedisksfiles") and "=" in line:
            name = line.split("=", 1)[0].strip().strip('"')
            if name:
                wanted[name.lower()] = name
    return wanted


def _expand_layout(folder: Path) -> None:
    """Turn the installer's .dl_ files into the .dll names the INF asks for."""
    if not folder.is_dir():
        return
    wanted: dict[str, str] = {}
    for inf in _inf_paths(folder):
        wanted.update(_source_names(inf))
    fallback = {
        ".dl_": ".dll", ".ex_": ".exe", ".gp_": ".gpd", ".gd_": ".gdl",
        ".xm_": ".xml", ".pn_": ".png", ".in_": ".ini", ".tx_": ".txt", ".ch_": ".chm",
        ".pp_": ".ppd",
    }
    for path in list(folder.rglob("*")):
        if not path.is_file():
            continue
        expanded = fallback.get(path.suffix.lower())
        if not expanded:
            continue
        guess = f"{path.stem}{expanded}".lower()
        desired = wanted.get(guess) or f"{path.stem}{expanded}"
        out = path.with_name(desired)
        if out.exists():
            continue
        _quiet(["expand.exe", str(path), str(out)], 30)


def _expand_cab(target: Path, dest: Path) -> bool:
    """Open an IExpress setup program. The driver cabinet is often packed inside another cabinet."""
    try:
        data = target.read_bytes()
    except OSError:
        return False
    pos = data.find(b"MSCF")
    if pos < 0:
        return False
    cab = dest.parent / (target.stem + ".cab")
    dest.mkdir(parents=True, exist_ok=True)
    cab.write_bytes(data[pos:])
    _expand_one_cab(cab, dest)
    _expand_nested_cabs(dest)
    return _has_inf(dest)


def _expand_nested_cabs(dest: Path) -> None:
    """A setup cabinet often holds the real driver cabinet inside it."""
    for _ in range(3):
        if _has_inf(dest):
            return
        nested = [path for path in list(dest.rglob("*.cab")) if path.is_file()]
        if not nested:
            return
        for item in nested:
            _expand_one_cab(item, item.parent)
            try:
                item.unlink()
            except OSError:
                pass


def _expand_one_cab(cab: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    _quiet(["expand.exe", "-F:*", str(cab), str(dest)], 300)


def _quiet(args: list[str], timeout: int) -> None:
    try:
        hidden_run(args, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return


def _pnputil(inf: Path) -> tuple[bool, str]:
    try:
        done = hidden_run(
            ["pnputil.exe", "/add-driver", str(inf), "/install"],
            capture_output=True, text=True, timeout=180,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    text = " ".join((done.stdout or done.stderr or "").split())
    if done.returncode != 0:
        if "access is denied" in text.lower():
            return False, "Windows needs an administrator to install this driver on the PC."
        if len(text) > 240:
            text = text[:240].rstrip() + "..."
        return False, text or f"pnputil failed ({done.returncode})"
    return True, "Windows installed this driver."


def _hash_tree(root: Path) -> str:
    import hashlib

    if not root.is_dir():
        return "none"
    digest = hashlib.sha256()
    files = sorted(path for path in root.rglob("*") if path.is_file())
    if not files:
        return "none"
    for path in files:
        stat = path.stat()
        digest.update(str(path.relative_to(root)).encode())
        digest.update(str(stat.st_size).encode())
        digest.update(str(getattr(stat, "st_mtime_ns", int(stat.st_mtime))).encode())
    return digest.hexdigest()[:12]


def revision_for(brand: str) -> str:
    """Changes when the cached driver files for this brand change."""
    return _hash_tree(cache_root() / brand.replace("/", "-").replace(" ", ""))


def _saved_package_dir(inf: Path) -> Path:
    """The folder one upload saved. Files beside the INF belong to that package."""
    root = cache_root().resolve()
    path = inf.resolve()
    relative = path.relative_to(root)
    if len(relative.parts) >= 3:
        return root / relative.parts[0] / relative.parts[1]
    return path.parent


def _print_packages() -> list[dict[str, object]]:
    packages = [package for package in _packages() if _usable_print_inf(package.get("path"))]
    real = [package for package in packages if "/etc/" not in _path_key(package.get("path"))]
    return real or packages


def client_package(printer: dict[str, object]) -> tuple[Path, str] | None:
    """The print package this host queue uses, and the INF inside it."""
    chosen = _package_named(printer, str(printer.get("driver_name") or "").strip()) or choose(printer)
    if not chosen or not chosen.get("path"):
        return None
    inf = Path(str(chosen["path"]))
    if not inf.is_file():
        return None
    folder = _saved_package_dir(inf)
    try:
        relative = inf.resolve().relative_to(folder.resolve()).as_posix()
    except ValueError:
        return None
    return folder, relative


def _package_named(printer: dict[str, object], driver_name: str) -> dict[str, object] | None:
    """The usable print INF that publishes the driver name already on the host queue."""
    if not driver_name:
        return None
    best: dict[str, object] | None = None
    best_score = -1
    for package in _print_packages():
        names = [str(name) for name in package.get("names") or []]
        if driver_name not in names:
            continue
        score, _found = _score(package, str(printer.get("model") or ""), str(printer.get("brand") or ""))
        rank = score if score > 0 else 1
        candidate = {**package, "driver_name": driver_name}
        if best is None or _prefer_package(candidate, rank, best, best_score):
            best = candidate
            best_score = rank
    return best


def revision_for_printer(printer: dict[str, object]) -> str:
    """Changes when this copier's package changes, not when another model of the same brand is uploaded."""
    found = client_package(printer)
    if not found:
        return "none"
    return _hash_tree(found[0])


def read_printer_inf(path: Path) -> dict[str, object] | None:
    """Driver names published by one INF. Utility INFs with no model list are skipped."""
    text = _inf_text(path)
    strings: dict[str, str] = {}
    pending: list[str] = []
    hardware: list[str] = []
    manufacturer = ""
    section = ""
    for raw in text.splitlines():
        line = raw.split(";", 1)[0].strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip().lower()
            continue
        if "=" not in line:
            continue
        left, right = line.split("=", 1)
        if section == "strings":
            strings[left.strip()] = right.strip().strip('"')
            continue
        if section == "manufacturer" and not manufacturer:
            manufacturer = left.strip().strip('"')
        if section.startswith("models") or (".nt" in section and "\\" in right):
            pending.append(left.strip())
            hardware.append(right)
    names: list[str] = []
    for token in pending:
        if token.startswith("%") and token.endswith("%"):
            token = strings.get(token[1:-1], "")
        token = token.strip().strip('"')
        if token and token not in names:
            names.append(token)
    if not names:
        return None
    return {
        "path": path,
        "names": names,
        "manufacturer": manufacturer,
        "hardware": " ".join(hardware),
        "mtime": path.stat().st_mtime,
    }


def match_saved_ppd(folder: Path, printer: dict[str, object]) -> tuple[str, str] | None:
    """The Mac PPD in this saved package for one copier."""
    if not folder.is_dir():
        return None
    root = folder.resolve()
    packages = []
    for package in _ppd_packages():
        path = package.get("path")
        if not isinstance(path, Path):
            continue
        try:
            path.resolve().relative_to(root)
        except (OSError, ValueError):
            continue
        packages.append(package)
    found = _best_ppd(packages, printer)
    if not found:
        return None
    return str(found["driver_name"]), str(found["path"])


def match_saved(folder: Path, printer: dict[str, object]) -> tuple[str, str] | None:
    """The print driver in this saved package for one copier. Fax and scan packages are skipped."""
    if not folder.is_dir():
        return None
    best_score = 0
    best: tuple[str, str] | None = None
    for path in _inf_paths(folder):
        if not _usable_print_inf(path):
            continue
        info = read_printer_inf(path)
        if not info:
            continue
        score, driver_name = _score(info, str(printer.get("model") or ""), str(printer.get("brand") or ""))
        if not driver_name or score <= 0 or score < best_score:
            continue
        best_score = score
        best = (driver_name, str(path))
    return best


def choose_ppd(printer: dict[str, object]) -> dict[str, object] | None:
    """The Mac PPD this copier should use. A file uploaded for this copier wins."""
    packages = _ppd_packages()
    own = str(printer.get("driver_file") or "").replace("\\", "/").strip("/")
    if own:
        found = _best_ppd([package for package in packages if _under(package, own)], printer)
        if found:
            found["source"] = "copier"
        return found
    general = [package for package in packages if _role(package) != "copier"]
    found = _best_ppd([package for package in general if _role(package) == "pool"], printer)
    if found:
        found["source"] = "pool"
        return found
    found = _best_ppd([package for package in general if _role(package) != "pool"], printer)
    if found:
        found["source"] = "saved"
    return found


def choose(printer: dict[str, object]) -> dict[str, object] | None:
    """The driver Windows should attach to this copier.

    A file uploaded for this copier wins. Otherwise the TraKoRi driver for the brand wins.
    Another copier's file is never used. A driver saved on this PC is used when TraKoRi
    does not have that brand.
    """
    packages = [package for package in _packages() if _usable_print_inf(package.get("path"))]
    # Canon ships a second INF under etc. It is not the driver Windows installs.
    real = [package for package in packages if "/etc/" not in _path_key(package.get("path"))]
    if real:
        packages = real
    own = str(printer.get("driver_file") or "").replace("\\", "/").strip("/")
    if own:
        found = _best([package for package in packages if _under(package, own)], printer)
        if found:
            found["source"] = "copier"
        return found
    general = [package for package in packages if _role(package) != "copier"]
    found = _best([package for package in general if _role(package) == "pool"], printer)
    if found:
        found["source"] = "pool"
        return found
    found = _best([package for package in general if _role(package) != "pool"], printer)
    if found:
        found["source"] = "saved"
    return found


def _best(packages: list[dict[str, object]], printer: dict[str, object]) -> dict[str, object] | None:
    model = str(printer.get("model") or "")
    brand = str(printer.get("brand") or "")
    best: dict[str, object] | None = None
    best_score = 0
    for package in packages:
        score, driver_name = _score(package, model, brand)
        if not driver_name or score <= 0:
            continue
        candidate = {**package, "driver_name": driver_name}
        if best is None or _prefer_package(candidate, score, best, best_score):
            best = candidate
            best_score = score
    return best


def _cache_rel(path: object) -> str:
    try:
        return Path(str(path)).resolve().relative_to(cache_root().resolve()).as_posix()
    except (OSError, ValueError):
        return _path_key(path)


def _under(package: dict[str, object], folder: str) -> bool:
    rel = _cache_rel(package.get("path")).lower()
    own = folder.lower()
    return rel == own or rel.startswith(own + "/")


def _role(package: dict[str, object]) -> str:
    parts = _cache_rel(package.get("path")).split("/")
    if len(parts) >= 2 and parts[1].lower() == "trakori":
        return "pool"
    if len(parts) >= 2 and parts[1].lower().startswith("copier-"):
        return "copier"
    return "saved"


def run_elevated(script: str, *, cancelled: str = "", timeout_ms: int = 120000) -> tuple[bool, str]:
    """Ask Windows for permission, run the script, and return its message."""
    import os
    import tempfile

    folder = Path(os.environ.get("TEMP", tempfile.gettempdir()))
    program = folder / "trakori-driver-setup.ps1"
    log = folder / "trakori-driver-setup.txt"
    quoted = _ps_quote(log)
    program.write_text(
        f"'started' | Set-Content -Encoding utf8 '{quoted}'\r\n"
        "$ErrorActionPreference = 'Stop'\r\n"
        "try {\r\n"
        f"{script}\r\n"
        f"'ok' | Set-Content -Encoding utf8 '{quoted}'\r\n"
        "} catch {\r\n"
        f"$_.Exception.Message | Set-Content -Encoding utf8 '{quoted}'\r\n"
        "exit 1\r\n"
        "}\r\n",
        encoding="utf-8",
    )
    if log.exists():
        log.unlink()
    code = _elevate(str(program), timeout_ms)
    detail = ""
    if log.is_file():
        detail = log.read_text(encoding="utf-8-sig", errors="replace").strip()
    if code == 1223:
        return False, cancelled or "Windows asked for permission to add the driver, and that was cancelled."
    if code != 0:
        if detail == "started":
            return False, "Windows did not finish copying this driver."
        return False, detail or "Windows did not add the driver."
    if detail and detail != "ok":
        return False, detail
    return True, "ok"


_listed: tuple[tuple, list[dict[str, object]]] | None = None


def _package_stamp(root: Path) -> tuple:
    if not root.is_dir():
        return ()
    marks = [root.stat().st_mtime_ns]
    for brand in root.iterdir():
        if not brand.is_dir() or brand.name.lower() == "incoming":
            continue
        marks.append(brand.stat().st_mtime_ns)
        for package in brand.iterdir():
            if package.is_dir():
                marks.append(package.stat().st_mtime_ns)
    return tuple(marks)


def _forget_packages() -> None:
    global _listed
    _listed = None


def _stage_mac_driver(target: Path, work: Path, *, folder: str, brand: str) -> dict[str, object] | None:
    from printhub.drivers import DriverError as MacDriverError
    from .macdrivers import extract_saved_ppds, looks_like_mac_driver

    if not looks_like_mac_driver(target):
        return None
    built = work / "mac-package"
    try:
        found = extract_saved_ppds(target, built)
    except MacDriverError as exc:
        raise DriverError(str(exc)) from exc
    if not found:
        return None
    leaf = folder.strip().replace("\\", "/").strip("/")
    if "/" in leaf or leaf.lower() in {"incoming", ".", ".."}:
        raise DriverError("That driver folder is not allowed.")
    first = found[0]
    brand_name = (brand or first.manufacturer or "Mac").replace("/", "-").replace(" ", "")
    if not brand_name or brand_name in {".", ".."}:
        raise DriverError("That driver has no brand.")
    ident = "mac-" + (first.sha or target.stem.lower())[:40]
    dest = cache_root() / brand_name / (leaf or ident)
    _place_package(built, dest)
    _forget_packages()
    label = first.display or target.name
    return {
        "id": ident,
        "brand": brand_name,
        "package": label,
        "cached": str(dest),
        "installed": False,
        "message": (
            "Saved. A Mac uses this driver. Windows computers still use the Windows driver."
            if is_windows()
            else "Saved. Share the printer and this Mac uses that driver."
        ),
    }


def _ppd_paths(folder: Path) -> list[Path]:
    found: list[Path] = []
    if not folder.is_dir():
        return found
    for path in folder.rglob("*"):
        if path.is_file() and path.suffix.lower() == ".ppd":
            found.append(path)
    return found


def _ppd_packages() -> list[dict[str, object]]:
    from printhub.drivers import parse_ppd, read_ppd_bytes

    found: list[dict[str, object]] = []
    root = cache_root()
    for path in _ppd_paths(root):
        if "incoming" in {part.lower() for part in path.parts}:
            continue
        try:
            info = parse_ppd(read_ppd_bytes(path), str(path))
        except OSError:
            continue
        names = [name for name in (info.nickname, info.model, info.display) if name]
        found.append({
            "path": path,
            "names": names,
            "manufacturer": info.manufacturer,
            "hardware": info.model,
            "label": info.display or path.stem,
            "mtime": path.stat().st_mtime,
        })
    return found


def _best_ppd(packages: list[dict[str, object]], printer: dict[str, object]) -> dict[str, object] | None:
    model = str(printer.get("model") or "")
    brand = str(printer.get("brand") or "")
    best: dict[str, object] | None = None
    best_score = 0
    for package in packages:
        score, driver_name = _score(package, model, brand)
        if not driver_name:
            names = [str(name) for name in package.get("names") or []]
            driver_name = names[0] if names else ""
            score = 10 if driver_name else 0
        if not driver_name or score <= 0:
            continue
        candidate = {**package, "driver_name": driver_name}
        if best is None or score > best_score:
            best = candidate
            best_score = score
    return best


def _packages() -> list[dict[str, object]]:
    global _listed
    root = cache_root()
    stamp = _package_stamp(root)
    if _listed and _listed[0] == stamp:
        return _listed[1]
    found: list[dict[str, object]] = []
    for path in _inf_paths(root):
        if "incoming" in {part.lower() for part in path.parts}:
            continue
        info = read_printer_inf(path)
        if info:
            found.append(info)
    _listed = (stamp, found)
    return found


def _score(package: dict[str, object], model: str, brand: str) -> tuple[int, str]:
    names = [str(name) for name in package.get("names") or []]
    hardware = str(package.get("hardware") or "")
    manufacturer = str(package.get("manufacturer") or "")
    blob = f"{hardware} {manufacturer} {' '.join(names)}".lower()
    if _foreign_driver(manufacturer, names, brand):
        return 0, ""
    model_low = model.lower().strip()
    score = 0
    driver_name = _preferred_name(names)
    for name in names:
        if model_low and model_low in name.lower():
            return 100, name
    for token in _tokens(model):
        if any(token in name.lower() for name in names):
            hit = next(name for name in names if token in name.lower())
            return 90, hit
        if token in hardware.lower():
            score = max(score, 70)
    brand_low = brand.lower().strip()
    if brand_low and brand_low not in {"universal", "windows"} and _brand_hit(blob, brand_low):
        score = max(score, 50)
    return score, driver_name if score else ""


def _usable_print_inf(path: object) -> bool:
    """Scan and fax packages are not the driver a shared print queue uses."""
    low = str(path or "").lower().replace("\\", "/")
    name = low.rsplit("/", 1)[-1]
    if any(part in low for part in ("/wia/", "/scan/", "/fax/", "/twain/")):
        return False
    if any(part in name for part in ("scan", "wia", "fax", "twain")):
        return False
    try:
        folded = _inf_text(Path(str(path))).lower().replace(" ", "")
    except OSError:
        return False
    if any(marker in folded for marker in ("class=image", "class=usb", "class=fax")):
        return False
    return True


def _arch_rank(path: object) -> int:
    """A 64-bit PC cannot install the 32-bit copy of the same driver."""
    low = str(path).lower().replace("\\", "/")
    if any(part in low for part in ("/64bit/", "/x64/", "/amd64/", "x86_x64")):
        return 2
    if any(part in low for part in ("/32bit/", "/x86/", "/i386/")):
        return 0
    return 1


def _prefer_package(candidate: dict[str, object], score: int, best: dict[str, object], best_score: int) -> bool:
    if score != best_score:
        return score > best_score
    arch = _arch_rank(candidate.get("path"))
    other = _arch_rank(best.get("path"))
    if arch != other:
        return arch > other
    kind = _kind_rank(candidate.get("path"))
    other_kind = _kind_rank(best.get("path"))
    if kind != other_kind:
        return kind > other_kind
    return float(candidate.get("mtime") or 0) > float(best.get("mtime") or 0)


def _path_key(path: object) -> str:
    return str(path or "").lower().replace("\\", "/")


def _kind_rank(path: object) -> int:
    """The universal print driver, not the PostScript copy packed beside it."""
    low = str(path).lower().replace("\\", "/")
    if "/uni/" in low:
        return 2
    if "/ps/" in low:
        return 0
    return 1


def _preferred_name(names: list[str]) -> str:
    for name in names:
        low = name.lower()
        if "global print driver" in low or "universal" in low:
            return name
    return names[0] if names else ""


_MAKERS = ("kyocera", "canon", "ricoh", "xerox", "lexmark", "toshiba", "brother", "konica", "sharp", "hp")


def _foreign_driver(manufacturer: str, names: list[str], brand: str) -> bool:
    """A Kyocera model number must not claim a Canon copier that happens to share those digits."""
    brand_low = brand.lower().strip()
    if brand_low in {"", "universal", "windows"}:
        return False
    label = f"{manufacturer} {' '.join(names[:4])}".lower()
    for maker in _MAKERS:
        if maker == brand_low or brand_low.startswith(maker) or maker.startswith(brand_low):
            continue
        if _brand_hit(label, maker):
            return True
    return False


def _brand_hit(blob: str, brand: str) -> bool:
    """A short brand such as HP must be its own word. Otherwise RicohPCL counts as HP."""
    import re
    if len(brand) <= 3:
        return re.search(rf"(?<![a-z0-9]){re.escape(brand)}(?![a-z0-9])", blob) is not None
    return brand in blob


def _tokens(model: str) -> list[str]:
    import re
    skip = {"series", "color", "laser", "printer", "universal", "windows", "driver", "print"}
    return [
        token.lower() for token in re.findall(r"[A-Za-z0-9]{5,}", model)
        if token.lower() not in skip
    ]


def _inf_text(path: Path) -> str:
    raw = path.read_bytes()
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16", errors="replace")
    return raw.decode("utf-8", errors="replace")


def _ps_quote(path: Path) -> str:
    return str(path).replace("'", "''")


def _powershell() -> str:
    """The 64-bit PowerShell. A 32-bit one cannot see the 64-bit print drivers."""
    import os
    windir = Path(os.environ.get("WINDIR", r"C:\Windows"))
    native = windir / "Sysnative" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if native.is_file():
        return str(native)
    return str(windir / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe")


def _elevate(program: str, timeout_ms: int = 120000) -> int:
    import ctypes
    from ctypes import wintypes

    class ShellExecuteInfo(ctypes.Structure):
        _fields_ = (
            ("cbSize", wintypes.DWORD),
            ("fMask", ctypes.c_ulong),
            ("hwnd", wintypes.HWND),
            ("lpVerb", wintypes.LPCWSTR),
            ("lpFile", wintypes.LPCWSTR),
            ("lpParameters", wintypes.LPCWSTR),
            ("lpDirectory", wintypes.LPCWSTR),
            ("nShow", ctypes.c_int),
            ("hInstApp", wintypes.HINSTANCE),
            ("lpIDList", ctypes.c_void_p),
            ("lpClass", wintypes.LPCWSTR),
            ("hkeyClass", wintypes.HKEY),
            ("dwHotKey", wintypes.DWORD),
            ("hMonitor", wintypes.HANDLE),
            ("hProcess", wintypes.HANDLE),
        )

    info = ShellExecuteInfo()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000040
    info.lpVerb = "runas"
    info.lpFile = _powershell()
    info.lpParameters = f"-NoProfile -ExecutionPolicy Bypass -File \"{program}\""
    info.nShow = 0
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        error = ctypes.get_last_error()
        return 1223 if error in (0, 1223) else error or 1
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    try:
        waited = kernel32.WaitForSingleObject(info.hProcess, timeout_ms)
        if waited != 0:
            try:
                kernel32.GetProcessId.argtypes = [wintypes.HANDLE]
                kernel32.GetProcessId.restype = wintypes.DWORD
                pid = int(kernel32.GetProcessId(info.hProcess) or 0)
                if pid:
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, timeout=15)
            except (OSError, subprocess.SubprocessError):
                pass
            return 1
        code = wintypes.DWORD()
        kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
        return int(code.value)
    finally:
        kernel32.CloseHandle(info.hProcess)


def is_admin() -> bool:
    import ctypes
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except OSError:
        return False


def cached_for(brand: str) -> Path | None:
    root = cache_root() / brand.replace("/", "-").replace(" ", "")
    if not root.is_dir():
        return None
    infs = [path for path in list(root.rglob("*.inf")) + list(root.rglob("*.INF")) if path.is_file()]
    return infs[0] if infs else None
