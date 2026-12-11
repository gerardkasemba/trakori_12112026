"""A Windows printer driver package exported from one computer, for the rest."""
from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

MAX_FILES = 2000
MAX_UNCOMPRESSED = 400 * 1024 * 1024


def _safe_rel(name: str) -> bool:
    if not name or name.startswith(("/", "\\")):
        return False
    return ".." not in Path(name).parts


def inspect_driver_zip(data: bytes) -> dict[str, str]:
    """Read the driver name and INF path from a package saved by the first computer."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise ValueError("The driver package is not a zip file.") from e
    try:
        names = [info.filename for info in archive.infolist() if not info.is_dir()]
        total = 0
        for info in archive.infolist():
            if not _safe_rel(info.filename.rstrip("/")):
                raise ValueError("The driver package contains an unsafe path.")
            total += max(info.file_size, 0)
        if len(names) > MAX_FILES or total > MAX_UNCOMPRESSED:
            raise ValueError("The driver package is too large.")
        manifests = [name for name in names if Path(name).name == "manifest.json" and len(Path(name).parts) <= 2]
        if not manifests:
            raise ValueError("The driver package is missing its description.")
        raw = archive.read(manifests[0])
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("utf-16")
        try:
            meta = json.loads(text)
        except json.JSONDecodeError as e:
            raise ValueError("The driver package description could not be read.") from e
        if not isinstance(meta, dict):
            raise ValueError("The driver package description could not be read.")
        driver_name = str(meta.get("name") or "").strip()
        inf = str(meta.get("inf") or "").strip().replace("\\", "/")
        if not driver_name or len(driver_name) > 120:
            raise ValueError("The driver package does not name the Windows driver.")
        if not _safe_rel(inf) or not inf.lower().endswith(".inf"):
            raise ValueError("The driver package does not point at a driver file.")
        inf_members = [name for name in names if name.replace("\\", "/").endswith(inf) or Path(name).name == Path(inf).name]
        if not inf_members:
            raise ValueError("The driver file named in the package is missing.")
        return {"name": driver_name, "inf": inf}
    finally:
        archive.close()
