"""Safe integration checks. A read proves the saved parser still matches the copier.

Address-book and SMTP writes stay off this schedule. A write check has to add a
test contact and then remove it, and that removal is not ready yet.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any

log = logging.getLogger("trakori.canary")

EVERY = 3600
FIRST_WAIT = 90
CAPABILITIES = ("address_read", "smtp_read")
_EMAIL = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.I)
_SKIP = re.compile(
    r"timed out|timeout|unreachable|no route|connection refused|actively refused|"
    r"could not be reached|did not answer|login|sign in|password|locked|certificate",
    re.I,
)


def firmware_of(printer: dict[str, Any]) -> str:
    monitor = printer.get("monitor") if isinstance(printer.get("monitor"), dict) else {}
    text = " ".join(str(monitor.get("firmware") or printer.get("firmware") or "").split())
    return text[:80] or "unknown"


def clean_detail(text: str) -> str:
    line = " ".join(_EMAIL.sub("[address]", str(text or "")).split())
    return line[:400]


def classify(capability: str, view: Any, error: str = "") -> tuple[str, str]:
    """Return pass, fail, or skip, plus a short detail with no contact addresses."""
    if error:
        detail = clean_detail(error)
        if _SKIP.search(detail):
            return "skip", detail or "The copier could not be checked."
        return "fail", detail or "The copier answered, but TraKoRi could not read it."
    if capability == "address_read":
        if isinstance(view, list):
            return "pass", f"Address book read, {len(view)} entries."
        return "fail", "The address book did not come back as a list."
    if capability == "smtp_read":
        if isinstance(view, dict) and all(key in view for key in ("host", "port", "auth", "security")):
            return "pass", "SMTP fields parsed."
        return "fail", "The SMTP page did not show server, port, sign-in, and encryption."
    return "skip", "That check is not on the schedule."


def _reachable(printer: dict[str, Any]) -> bool:
    if not str(printer.get("ip_address") or "").strip():
        return False
    status = str(printer.get("status") or "").upper()
    if status in {"OFFLINE", "UNREACHABLE"}:
        return False
    if printer.get("reachable") == 0:
        return False
    return True


def chosen_printers(printers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One reachable copier for each brand family and firmware."""
    from .copierbook import family

    picked: dict[tuple[str, str], dict[str, Any]] = {}
    for printer in printers:
        if not _reachable(printer):
            continue
        key = (family(printer), firmware_of(printer))
        picked.setdefault(key, printer)
    return list(picked.values())


def _login(db: Any) -> tuple[str, str]:
    user = str(db.setting("copier_admin_user") or "admin")
    try:
        password = str(db.setting("copier_admin_password") or "")
    except Exception:
        password = ""
    return user, password


def run_one(printer: dict[str, Any], capability: str, user: str, password: str) -> dict[str, str]:
    from . import copierbook

    try:
        if capability == "address_read":
            view = copierbook.pull_people(printer, user, password)
        elif capability == "smtp_read":
            view = copierbook.read_smtp(printer, user, password)
        else:
            view = None
        result, detail = classify(capability, view)
    except Exception as exc:
        result, detail = classify(capability, None, str(exc) or exc.__class__.__name__)
    return {
        "family": copierbook.family(printer),
        "firmware": firmware_of(printer),
        "capability": capability,
        "result": result,
        "detail": detail,
        "device_ref": str(printer.get("id") or "")[:120],
        "ran_at": str(int(time.time())),
    }


def run(engine: Any) -> list[dict[str, str]]:
    """Check one copier per brand and firmware. Does not write to the copier."""
    user, password = _login(engine.db)
    try:
        printers = engine.report_printers()
    except Exception:
        printers = engine.db.printers()
    checks = []
    for printer in chosen_printers(printers):
        for capability in CAPABILITIES:
            checks.append(run_one(printer, capability, user, password))
    engine.db.set_setting("canary_last_run", str(int(time.time())))
    return checks


def loop(engine: Any, stop: Any) -> None:
    from . import cloud
    from .config import simulate

    if simulate():
        return
    wait = FIRST_WAIT
    while not stop.wait(wait):
        wait = EVERY
        if getattr(engine, "office_other", ""):
            wait = 60
            continue
        try:
            checks = run(engine)
            if checks:
                if not cloud.connected(engine.db):
                    from . import license
                    license.ensure_open_trial(engine.db)
                    license.sync_trial(engine.db, force=True)
                cloud.report_health(engine.db, checks)
        except Exception:
            log.exception("Integration check failed")
