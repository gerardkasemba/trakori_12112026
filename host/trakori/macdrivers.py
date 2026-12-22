"""Mac and CUPS driver packages the office can save on this computer.

A Mac accepts a .ppd, a .ppd.gz, and the zip, disk image, or installer that
holds those files. Windows driver packages stay available for Windows computers.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from printhub import drivers

_MAC_SUFFIXES = {".ppd", ".gz", ".dmg", ".pkg", ".zip", ".tar", ".tgz", ".bz2", ".xz"}


def looks_like_mac_driver(path: Path) -> bool:
    name = path.name.lower()
    if name.endswith(".ppd.gz") or path.suffix.lower() in _MAC_SUFFIXES:
        return True
    try:
        head = path.read_bytes()[:8]
    except OSError:
        return False
    return head.startswith(b"*PPD-Adobe") or head.startswith(b"xar!") or head[:2] == b"\x1f\x8b"


def extract_saved_ppds(source: Path, dest: Path) -> list[drivers.PPDInfo]:
    """Unpack a Mac driver file and keep every PPD that was inside it."""
    dest.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="trakori-mac-driver-"))
    try:
        unpacked = _expand_mac_wrapper(source, work)
        found: list[drivers.PPDInfo] = []
        seen: set[str] = set()
        files: list[Path] = []
        for item in unpacked:
            if item.is_dir():
                files.extend(path for path in item.rglob("*") if path.is_file())
            elif item.is_file():
                files.append(item)
        for item in files:
            try:
                batch = drivers.extract_ppds(item, dest / f"part-{len(found)}")
            except (drivers.DriverError, OSError):
                continue
            for info in batch:
                if info.sha in seen:
                    continue
                seen.add(info.sha)
                found.append(info)
        return found
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _expand_mac_wrapper(source: Path, work: Path) -> list[Path]:
    suffix = source.suffix.lower()
    head = source.read_bytes()[:8]
    if suffix == ".dmg" or _is_dmg(source):
        return _expand_dmg(source, work)
    if suffix == ".pkg" or head.startswith(b"xar!"):
        return _expand_pkg(source, work)
    return [source]


def _is_dmg(path: Path) -> bool:
    try:
        size = path.stat().st_size
        if size < 512:
            return False
        with path.open("rb") as handle:
            handle.seek(-512, os.SEEK_END)
            return handle.read(4) == b"koly"
    except OSError:
        return False


def _expand_dmg(source: Path, work: Path) -> list[Path]:
    if not hasattr(os, "uname") or os.uname().sysname != "Darwin":
        raise drivers.DriverError("Open this disk image on the Mac office computer, or upload the .ppd inside it.")
    mount = work / "dmg"
    mount.mkdir()
    attached = subprocess.run(
        ["hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", str(mount), str(source)],
        capture_output=True, text=True, timeout=120,
    )
    if attached.returncode != 0:
        detail = (attached.stderr or attached.stdout or "").strip()
        raise drivers.DriverError(detail or "This Mac could not open that disk image.")
    try:
        copied = work / "from-dmg"
        shutil.copytree(mount, copied, dirs_exist_ok=True)
    finally:
        subprocess.run(["hdiutil", "detach", str(mount), "-quiet"], capture_output=True, timeout=60)
    found = [copied]
    for pkg in copied.rglob("*.pkg"):
        found.extend(_expand_pkg(pkg, work / f"pkg-{pkg.stem}"))
    return found


def _expand_pkg(source: Path, work: Path) -> list[Path]:
    work.mkdir(parents=True, exist_ok=True)
    if hasattr(os, "uname") and os.uname().sysname == "Darwin":
        expanded = work / "expanded"
        done = subprocess.run(
            ["pkgutil", "--expand", str(source), str(expanded)],
            capture_output=True, text=True, timeout=120,
        )
        if done.returncode == 0:
            return [expanded]
    xar = shutil.which("tar")
    # A .pkg is a xar archive. bsdtar can read it on macOS.
    if xar:
        done = subprocess.run(
            ["tar", "-xf", str(source), "-C", str(work)],
            capture_output=True, text=True, timeout=120,
        )
        if done.returncode == 0:
            return [work]
    raise drivers.DriverError("This computer could not open that Mac installer. Upload the .ppd or the zip from the manufacturer.")
