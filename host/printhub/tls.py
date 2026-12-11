"""Self-signed certificate for the technician site. Printing stays on port 631, unchanged."""
from __future__ import annotations

import logging
import shutil
import subprocess
from pathlib import Path

from .config import Config
from . import netinfo

log = logging.getLogger("printhub.tls")


def openssl_available() -> bool:
    return shutil.which("openssl") is not None


def ensure_certificate(config: Config) -> tuple[Path, Path] | None:
    """Return (cert, key) paths, creating a 10-year certificate on first boot."""
    if not openssl_available():
        log.warning("openssl is not installed; the technician page will stay on HTTP")
        return None
    folder = config.data_dir / "tls"
    folder.mkdir(parents=True, exist_ok=True)
    cert, key = folder / "cert.pem", folder / "key.pem"
    if cert.exists() and key.exists():
        return cert, key
    name = netinfo.hostname()
    san = f"DNS:{name},DNS:{name}.local"
    cmd = [
        "openssl", "req", "-x509", "-newkey", "rsa:2048", "-sha256", "-days", "3650", "-nodes",
        "-keyout", str(key), "-out", str(cert),
        "-subj", f"/CN={name}.local",
        "-addext", f"subjectAltName={san}",
    ]
    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("could not create a certificate: %s", e)
        cert.unlink(missing_ok=True)
        key.unlink(missing_ok=True)
        return None
    try:
        key.chmod(0o600)
    except OSError:
        pass
    log.info("Created a self-signed certificate for %s.local", name)
    return cert, key
