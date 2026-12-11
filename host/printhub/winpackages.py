"""
Windows driver packages TrakoRi installs on the hub.

These are the manufacturer's .inf, .cat, and .dll files, not Linux PPD files.
The package bytes stay in the driver library. TrakoRi does not ship the
manufacturer's binaries; the technician uploads each package once.
"""
from __future__ import annotations

import hashlib
import io
import zipfile
from pathlib import Path

MAX_FILES = 4000
MAX_UNCOMPRESSED = 800 * 1024 * 1024
_DRIVER_SUFFIXES = (".inf", ".cat", ".dll")

# Order is the order shown on the Drivers page. Specific brands are matched
# before the universal package.
CATALOG: list[dict[str, object]] = [
    {
        "id": "universal-v4",
        "brand": "Universal / Multi-Brand",
        "package": "Windows V4 Universal Driver",
        "files": ["mxdwdrv.dll", "unidrv.dll", ".inf"],
        "need": ["mxdwdrv.dll", "unidrv.dll"],
        "tokens": [],
        "features": "Basic printing, duplex, standard tray selection across all network brands.",
    },
    {
        "id": "canon-ufr",
        "brand": "Canon",
        "package": "Canon UFR II / PCL6 Driver Package",
        "files": ["CNP60MA.INF", "CNP60MA.CAT", "CNP6UI.DLL"],
        "need": ["cnp60ma.inf", "cnp6ui.dll"],
        "tokens": ["canon", "imagerunner"],
        "features": "Complete imageRUNNER ADVANCE finishing, tray routing, and job accounting.",
    },
    {
        "id": "xerox-gpd",
        "brand": "Xerox",
        "package": "Xerox Global Print Driver (PostScript/PCL6)",
        "files": ["x2UNIVX.inf", "x2UNIVX.cat", "x2UI.dll"],
        "need": ["x2univx.inf", "x2ui.dll"],
        "tokens": ["xerox", "altalink", "versalink"],
        "features": "Full AltaLink / VersaLink finishing (stapling, booklet fold, hole punch).",
    },
    {
        "id": "ricoh-pcl6",
        "brand": "Ricoh / Savin",
        "package": "Ricoh Universal PCL6 Driver",
        "files": ["r4600.inf", "r4600.cat", "r4600ui.dll"],
        "need": ["r4600.inf", "r4600ui.dll"],
        "tokens": ["ricoh", "savin", "lanier", "aficio"],
        "features": "Full IM / Aficio series finishing and user code billing tracking.",
    },
    {
        "id": "km-universal",
        "brand": "Konica Minolta",
        "package": "Konica Minolta bizhub Universal",
        "files": ["KOBJ...INF", "KOBJ...CAT", "KOBJ...DLL"],
        "need": [],
        "prefix": "kobj",
        "tokens": ["konica", "minolta", "bizhub"],
        "features": "Full bizhub finisher features and booklet creation.",
    },
]


def _safe_rel(name: str) -> bool:
    if not name or name.startswith(("/", "\\")):
        return False
    return ".." not in Path(name).parts


def _driver_names(names: list[str]) -> dict[str, str]:
    """Map a lower-case file name to the name as it appears in the package."""
    found: dict[str, str] = {}
    for name in names:
        base = Path(name).name
        if base.lower().endswith(_DRIVER_SUFFIXES):
            found.setdefault(base.lower(), base)
    return found


def _members(path: Path) -> tuple[dict[str, str], dict[str, bytes]]:
    data = path.read_bytes()
    suffix = path.suffix.lower()
    if suffix == ".inf" or (suffix not in (".zip", ".cab") and data.lstrip()[:1:] == b"["):
        return {path.name.lower(): path.name}, {path.name.lower(): data[:65536]}
    if not data.startswith(b"PK\x03\x04"):
        return {}, {}
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return {}, {}
    names: list[str] = []
    infs: dict[str, bytes] = {}
    total = 0
    try:
        for info in archive.infolist():
            if info.is_dir() or not _safe_rel(info.filename.rstrip("/")):
                continue
            total += max(info.file_size, 0)
            if len(names) > MAX_FILES or total > MAX_UNCOMPRESSED:
                raise ValueError("The driver package is too large.")
            base = Path(info.filename).name
            if not base.lower().endswith(_DRIVER_SUFFIXES):
                continue
            names.append(base)
            if base.lower().endswith(".inf") and base.lower() not in infs:
                infs[base.lower()] = archive.read(info)[:65536]
    finally:
        archive.close()
    return _driver_names(names), infs


def _present(found: dict[str, str]) -> list[str]:
    return sorted(found.values(), key=str.lower)


def _missing(spec: dict[str, object], found: dict[str, str]) -> list[str]:
    missing = []
    for name in spec["files"]:  # type: ignore[index]
        text = str(name)
        if text.startswith(".") or "..." in text or "…" in text:
            continue
        if text.lower() not in found:
            missing.append(text)
    return missing


def _record(spec: dict[str, object], found: dict[str, str], infs: dict[str, bytes], sha: str) -> dict[str, object]:
    inf = next((found[k] for k in found if k.endswith(".inf")), "")
    return {
        "id": spec["id"],
        "brand": spec["brand"],
        "package": spec["package"],
        "files": list(spec["files"]),  # type: ignore[arg-type]
        "present": _present(found),
        "missing": _missing(spec, found),
        "features": spec["features"],
        "inf": inf,
        "sha": sha,
    }


def _matches(spec: dict[str, object], found: dict[str, str]) -> bool:
    prefix = str(spec.get("prefix") or "")
    if prefix:
        return any(name.startswith(prefix) and name.endswith((".inf", ".cat", ".dll")) for name in found)
    need = [str(n).lower() for n in spec.get("need", [])]  # type: ignore[union-attr]
    return bool(need) and all(n in found for n in need)


def classify(found: dict[str, str], infs: dict[str, bytes], sha: str) -> dict[str, object] | None:
    if not found:
        return None
    for spec in CATALOG:
        if spec["id"] == "universal-v4":
            continue
        if _matches(spec, found):
            return _record(spec, found, infs, sha)
    if any(name in found for name in ("x2univx.inf", "x3univx.inf")):
        spec = next(item for item in CATALOG if item["id"] == "xerox-gpd")
        return _record(spec, found, infs, sha)
    if any("kx" in name for name in found):
        return {
            "id": "kyocera-kx",
            "brand": "Kyocera",
            "package": "Kyocera KX Print Driver",
            "files": _present(found),
            "present": _present(found),
            "missing": [],
            "features": "Kyocera Windows driver package, including the finishing options in that package.",
            "inf": next((found[k] for k in found if k.endswith(".inf")), ""),
            "sha": sha,
        }
    universal = CATALOG[0]
    if _matches(universal, found):
        return _record(universal, found, infs, sha)
    if any(name.endswith(".inf") for name in found):
        inf = next(found[k] for k in found if k.endswith(".inf"))
        return {
            "id": "windows-" + Path(inf).stem.lower()[:40],
            "brand": "Windows",
            "package": Path(inf).stem,
            "files": _present(found),
            "present": _present(found),
            "missing": [],
            "features": "Windows driver package.",
            "inf": inf,
            "sha": sha,
        }
    return None


def inspect_file(path: Path) -> dict[str, object] | None:
    """Recognize a Windows driver package. Returns None when the file is not one."""
    found, infs = _members(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    info = classify(found, infs, digest)
    if info is not None:
        info["path"] = str(path)
    return info


def match_library(make_model: str, library: list[dict]) -> dict | None:
    """The saved Windows package for this copier, or the universal package if that is all that is saved."""
    windows = [d for d in library if d.get("kind") == "windows"]
    if not windows:
        return None
    text = (make_model or "").lower()
    for spec in CATALOG:
        tokens = [str(t) for t in spec.get("tokens", [])]  # type: ignore[union-attr]
        if not tokens or not any(token in text for token in tokens):
            continue
        hit = next((d for d in windows if (d.get("detail") or {}).get("id") == spec["id"]), None)
        if hit:
            return hit
    return next((d for d in windows if (d.get("detail") or {}).get("id") == "universal-v4"), None)
