"""Paths and runtime flags for the designated host."""
from __future__ import annotations

import os
import sys
from pathlib import Path


def _bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def is_windows() -> bool:
    return sys.platform == "win32"


def system_name() -> str:
    if sys.platform == "win32":
        return "Windows"
    if sys.platform == "darwin":
        return "macOS"
    return "Linux"


def data_dir() -> Path:
    override = os.environ.get("TRAKORI_DATA_DIR")
    if override:
        root = Path(override)
    elif is_windows():
        root = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "TraKoRi"
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Application Support" / "TraKoRi"
    else:
        root = Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local" / "share"))) / "TraKoRi"
    for folder in (root / "config", root / "DriverCache", root / "spool" / "temp", root / "logs", root / "Scans"):
        folder.mkdir(parents=True, exist_ok=True)
    return root


def db_path() -> Path:
    return data_dir() / "config" / "config.db"


def port() -> int:
    return int(os.environ.get("TRAKORI_PORT", "8080"))


def host_name() -> str:
    """The Windows computer name. Employee PCs use it instead of an IP address."""
    import socket
    name = (socket.gethostname() or "").split(".")[0].strip()
    return name or "OFFICE-PC"


def simulate() -> bool:
    """Skip Windows spooler, driver-store, and firewall changes. Used by tests."""
    return _bool("TRAKORI_SIMULATE")


def heal_enabled() -> bool:
    return not _bool("TRAKORI_NO_HEAL")


def ipp_enabled() -> bool:
    return not _bool("TRAKORI_NO_IPP")


def show_window() -> bool:
    """A visible window so it is obvious the agent is running."""
    return not _bool("TRAKORI_NO_WINDOW")
