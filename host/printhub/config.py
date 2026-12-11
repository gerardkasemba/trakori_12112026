"""Runtime configuration, read from environment variables (set in /etc/printhub/printhub.env)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

VERSION = "0.2.0"


def _bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


@dataclass
class Config:
    data_dir: Path = field(default_factory=lambda: Path(os.environ.get("PRINTHUB_DATA_DIR", "/var/lib/printhub")))
    host: str = field(default_factory=lambda: os.environ.get("PRINTHUB_HOST", "0.0.0.0"))
    port: int = field(default_factory=lambda: int(os.environ.get("PRINTHUB_PORT", "80")))
    # Simulation mode: no real CUPS changes; lets you develop the UI on any laptop.
    simulate: bool = field(default_factory=lambda: _bool("PRINTHUB_SIMULATE"))
    # Extra "host:port" IPP targets to probe during discovery (used with tools/fake_printer.py).
    extra_targets: list[str] = field(default_factory=lambda: [
        t.strip() for t in os.environ.get("PRINTHUB_EXTRA_TARGETS", "").split(",") if t.strip()])
    monitor_interval: int = field(default_factory=lambda: int(os.environ.get("PRINTHUB_MONITOR_INTERVAL", "60")))
    snmp_community: str = field(default_factory=lambda: os.environ.get("PRINTHUB_SNMP_COMMUNITY", "public"))
    # Skip the network sweep (mDNS + extra targets only). Useful in tests.
    no_sweep: bool = field(default_factory=lambda: _bool("PRINTHUB_NO_SWEEP"))
    # Technician site over HTTPS. Off unless the installer (or you) sets PRINTHUB_TLS=1.
    # main() also turns it on for a real hub when openssl is available and this was left unset.
    tls: bool = field(default_factory=lambda: _bool("PRINTHUB_TLS"))
    https_port: int = field(default_factory=lambda: int(os.environ.get("PRINTHUB_HTTPS_PORT", "443")))

    @property
    def db_path(self) -> Path:
        return self.data_dir / "printhub.db"

    @property
    def ppd_dir(self) -> Path:
        return self.data_dir / "ppd"

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.ppd_dir.mkdir(parents=True, exist_ok=True)
