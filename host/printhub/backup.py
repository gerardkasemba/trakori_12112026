"""A zip of the database and driver files, so a replacement hub can take over the same queues."""
from __future__ import annotations

import io
import sqlite3
import zipfile
from pathlib import Path

MAX_BACKUP = 500 * 1024 * 1024
MAX_FILES = 20_000

ALLOWED_PREFIXES = ("drivers/", "ppd/")


class BackupError(Exception):
    pass


def _safe_name(name: str) -> bool:
    if name == "printhub.db" or name == "printhub-backup.json":
        return True
    parts = Path(name).parts
    if not parts or ".." in parts or Path(name).is_absolute():
        return False
    folded = name.replace("\\", "/")
    return folded.startswith(ALLOWED_PREFIXES)


def pack(db_file: Path, folders: list[tuple[Path, str]], manifest: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.write(db_file, "printhub.db")
        archive.writestr("printhub-backup.json", manifest)
        for folder, prefix in folders:
            if not folder.exists():
                continue
            for path in folder.rglob("*"):
                if path.is_file():
                    archive.write(path, f"{prefix}/{path.relative_to(folder).as_posix()}")
    return buf.getvalue()


def unpack(data: bytes, dest: Path) -> None:
    """Extract a backup into dest. Rejects path traversal and unexpected names."""
    if len(data) > MAX_BACKUP:
        raise BackupError("That backup is too large.")
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise BackupError("That file is not a TrakoRi backup.") from e
    total = 0
    names = archive.namelist()
    if len(names) > MAX_FILES:
        raise BackupError("That backup contains too many files.")
    if "printhub.db" not in names:
        raise BackupError("That file is not a TrakoRi backup.")
    dest.mkdir(parents=True, exist_ok=True)
    for info in archive.infolist():
        if info.is_dir():
            continue
        if not _safe_name(info.filename):
            raise BackupError("That backup contains an unexpected file and was not restored.")
        total += info.file_size
        if total > MAX_BACKUP:
            raise BackupError("That backup is too large to restore.")
        target = dest / info.filename
        target.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(info) as src, open(target, "wb") as out:
            out.write(src.read())
    _require_database(dest / "printhub.db")


def _require_database(path: Path) -> None:
    try:
        conn = sqlite3.connect(path)
    except sqlite3.Error as e:
        raise BackupError("The backup's database could not be read.") from e
    try:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    except sqlite3.Error as e:
        raise BackupError("The backup's database could not be read.") from e
    finally:
        conn.close()
    if "printers" not in tables or "settings" not in tables:
        raise BackupError("That file is not a TrakoRi backup.")
