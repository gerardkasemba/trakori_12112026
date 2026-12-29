"""Tell TraKoRi Cloud that this office PC or Field Tool is open.

The report is the app name, a local install id, the platform, and the version.
It never sends an address book, a copier, or a password.
"""
from __future__ import annotations

import json
import logging
import os
import ssl
import sys
import urllib.error
import urllib.request
import uuid

from . import __version__, cloud
from .config import data_dir, simulate

log = logging.getLogger("trakori.appseen")
_TIMEOUT = 5
_FIELD_ID = "field-install-id"


def platform_name() -> str:
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin":
        return "mac"
    return "linux"


def field_install_id() -> str:
    """A random id kept on this laptop. It is not a computer name."""
    path = data_dir() / _FIELD_ID
    try:
        saved = path.read_text(encoding="utf-8").strip().lower().replace("-", "")
        if len(saved) >= 32 and all(char in "0123456789abcdef" for char in saved):
            return saved[:64]
    except OSError:
        saved = ""
    fresh = uuid.uuid4().hex
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(fresh + "\n", encoding="utf-8")
    except OSError:
        log.info("Field Tool install id could not be saved")
    return fresh


def office_install_id() -> str:
    from .license import pc_hash

    return pc_hash()


def report(app: str) -> None:
    """Send one running report. A missed answer is left for the next try."""
    if simulate() or app not in {"office", "field"}:
        return
    if os.environ.get("TRAKORI_NO_SEEN", "").strip().lower() in {"1", "true", "yes", "on"}:
        return
    install_id = office_install_id() if app == "office" else field_install_id()
    body = json.dumps({
        "app": app,
        "install_id": install_id,
        "platform": platform_name(),
        "version": __version__,
    }, separators=(",", ":")).encode("utf-8")
    try:
        url = cloud.base_url() + "/api/app/seen"
    except Exception:
        return
    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": f"TraKoRi/{__version__}",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=_TIMEOUT, context=ssl.create_default_context()) as answer:
            answer.read()
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        log.info("running report was not sent: %s", exc)
