"""Trial and signed license for an office that has no dealer.

A dealer connection covers the office: no trial and no payment messages.
A paid key is a signature from TraKoRi. Changing a setting on this PC cannot
create one. When the office is not paid, one copier can still print and its
driver settings can still be changed. Everything else stays off.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import platform
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key

from . import __version__
from .license_public import PUBLIC_KEY_PEM

log = logging.getLogger("trakori.license")

CHOICE = "office_choice"
CHOICE_ON = "office_choice_on"
TRIAL_START = "office_trial_started"
TRIAL_END = "office_trial_ends"
TRIAL_DAYS = "office_trial_days"
OFFER = "office_trial_offer_days"
TRIAL_RECEIPT = "office_trial_receipt"
KEY = "office_license_key"
LATEST = "office_latest_date"
CLOCK_HOLD = "office_clock_hold"
PAYMENT_FAILED = "office_payment_failed"
DEALER_ENDED = "office_dealer_ended"
REFRESHED = "office_refreshed_at"
GRACE = "office_grace_days"
SEAL = "office_trial_seal"
KEPT = "office_kept_printer"
COMPANY = "office_company"
UPDATE_VERSION = "office_update_version"
UPDATE_URL = "office_update_url"
UPDATE_CHECKED = "office_update_checked"
# The lock uses this length. A value stored on the PC cannot make it longer.
GRACE_DAYS = 7
PAUSED = "Printing stays on for one copier, and that driver's settings can still be changed. Everything else stays off until this office pays."

_MONTHLY_REFRESH = 3 * 86400
_YEARLY_REFRESH = 7 * 86400


class LicenseError(Exception):
    """A message for the person at the office PC."""


def pc_hash() -> str:
    """Hash of this PC's own id. The license key works only on that PC."""
    raw = ""
    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography") as key:
                value, _kind = winreg.QueryValueEx(key, "MachineGuid")
                raw = str(value)
        except OSError:
            raw = ""
    if not raw:
        raw = f"{platform.node()}|{platform.system()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def read_key(token: str, public_pem: str = PUBLIC_KEY_PEM) -> dict[str, Any] | None:
    """The claims, or None when the key was edited or was not signed by TraKoRi."""
    parts = str(token or "").split(".")
    if len(parts) != 3 or parts[0] != "TK1" or not parts[1] or not parts[2]:
        return None
    try:
        pad = "=" * (-len(parts[2]) % 4)
        signature = base64.urlsafe_b64decode(parts[2] + pad)
        key = load_pem_public_key(public_pem.encode("utf-8"))
        if not isinstance(key, Ed25519PublicKey):
            return None
        key.verify(signature, parts[1].encode("utf-8"))
        payload = base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4))
        claims = json.loads(payload.decode("utf-8"))
    except Exception:
        return None
    if not isinstance(claims, dict) or claims.get("v") != 1:
        return None
    if claims.get("billing") not in {"monthly", "yearly"}:
        return None
    for field in ("lic", "company", "plan", "until", "iat", "pc"):
        if not isinstance(claims.get(field), str):
            return None
    if not _day(claims["until"]) or not _day(claims["iat"]):
        return None
    limit = claims.get("limit")
    if limit is not None and (isinstance(limit, bool) or not isinstance(limit, int) or limit < 1):
        return None
    if not _grace_ok(claims.get("grace", GRACE_DAYS)):
        return None
    return claims


def read_trial(token: str, public_pem: str = PUBLIC_KEY_PEM) -> dict[str, Any] | None:
    """Trial dates signed by TraKoRi, or None when the receipt was edited."""
    parts = str(token or "").split(".")
    if len(parts) != 3 or parts[0] != "TT1" or not parts[1] or not parts[2]:
        return None
    try:
        pad = "=" * (-len(parts[2]) % 4)
        signature = base64.urlsafe_b64decode(parts[2] + pad)
        key = load_pem_public_key(public_pem.encode("utf-8"))
        if not isinstance(key, Ed25519PublicKey):
            return None
        key.verify(signature, parts[1].encode("utf-8"))
        payload = base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4))
        claims = json.loads(payload.decode("utf-8"))
    except Exception:
        return None
    if not isinstance(claims, dict) or claims.get("v") != 1:
        return None
    if not isinstance(claims.get("pc"), str) or not claims["pc"] or len(claims["pc"]) > 64:
        return None
    if not _day(str(claims.get("start") or "")) or not _day(str(claims.get("end") or "")):
        return None
    if not _grace_ok(claims.get("grace", GRACE_DAYS)):
        return None
    return claims


def _grace_ok(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 90


def _claim_grace(claims: dict[str, Any]) -> int:
    value = claims.get("grace", GRACE_DAYS)
    return value if _grace_ok(value) else GRACE_DAYS


def _seal(start: str, end: str, pc: str) -> str:
    """Ties a local trial window to this PC. Editing the dates breaks it."""
    message = f"{start}|{end}|{pc}".encode("utf-8")
    key = hashlib.sha256(b"trakori-trial-v1|" + PUBLIC_KEY_PEM.encode("utf-8")).digest()
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def _sealed_window(db: Any, pc: str) -> tuple[date, date] | None:
    start = str(db.setting(TRIAL_START, "") or "")
    end = str(db.setting(TRIAL_END, "") or "")
    seal = str(db.setting(SEAL, "") or "")
    if not start or not end or not seal or len(seal) != len(_seal(start, end, pc)):
        return None
    if not hmac.compare_digest(seal, _seal(start, end, pc)):
        return None
    opened = _day(start)
    closed = _day(end)
    if not opened or not closed:
        return None
    return opened, closed


def _anchor_path():
    try:
        from .config import data_dir
        return data_dir() / "config" / "trial.lock"
    except Exception:
        return None


def _read_anchor() -> tuple[str, str, str] | None:
    path = _anchor_path()
    if path is None or not path.is_file():
        return None
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    if len(lines) != 4:
        return None
    start, end, pc, seal = lines
    expected = _seal(start, end, pc)
    if len(seal) != len(expected) or not hmac.compare_digest(seal, expected):
        return None
    if not _day(start) or not _day(end):
        return None
    return start, end, pc


def _write_anchor(start: str, end: str, pc: str) -> None:
    path = _anchor_path()
    if path is None:
        return
    try:
        path.write_text(f"{start}\n{end}\n{pc}\n{_seal(start, end, pc)}\n", encoding="utf-8")
    except OSError:
        log.info("trial anchor was not saved")


def bind_window(db: Any, start: str, end: str, pc: str) -> None:
    """Record a trial window that does not count if the dates are later edited."""
    opened = _day(start)
    closed = _day(end)
    if not opened or not closed:
        return
    db.set_setting(TRIAL_START, opened.isoformat())
    db.set_setting(TRIAL_END, closed.isoformat())
    db.set_setting(TRIAL_DAYS, str((closed - opened).days + 1))
    db.set_setting(SEAL, _seal(opened.isoformat(), closed.isoformat(), pc))
    if not str(db.setting(KEY, "") or ""):
        db.set_setting(CHOICE, "trial")


def _day(value: str) -> date | None:
    try:
        return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _setting_day(db: Any, key: str) -> date | None:
    return _day(str(db.setting(key, "") or ""))


def _clock_rolled_back(db: Any, today: date) -> bool:
    seen = _setting_day(db, LATEST)
    if db.setting(CLOCK_HOLD, "") == "1":
        return True
    if seen and today < seen - timedelta(days=2):
        db.set_setting(CLOCK_HOLD, "1")
        return True
    if not seen or today.isoformat() > seen.isoformat():
        db.set_setting(LATEST, today.isoformat())
    return False


def _left_label(left: int) -> str:
    unit = "day" if left == 1 else "days"
    return f"{left} {unit} left"


def _simple_phase(today: date, end: date, grace_days: int, span_days: int) -> str:
    if today <= end:
        used = span_days - (end - today).days
        # used is the day number when span_days is the length and end is the last day.
        if used <= max(0, span_days - 6):
            return "quiet"
        return "soon"
    if today <= end + timedelta(days=grace_days):
        return "grace"
    return "paused"


def access(db: Any, *, dealer_connected: bool, today: date | None = None, pc: str | None = None, public_pem: str = PUBLIC_KEY_PEM) -> dict[str, Any]:
    """What this PC may do today. features is the paid work. Printing is separate."""
    today = today or date.today()
    if dealer_connected:
        return _view("dealer", True, "", "", "Covered by your dealer", None, "")
    rolled = _clock_rolled_back(db, today)
    claims = read_key(str(db.setting(KEY, "") or ""), public_pem)
    identity = pc if pc is not None else pc_hash()
    if claims and claims.get("pc") == identity:
        grace = _claim_grace(claims)
        if rolled or ( _day(claims["iat"]) and today + timedelta(days=2) < _day(claims["iat"]) ):
            return _view("clock", False, "bad", "The date on this PC went backwards. Connect to the internet so TraKoRi can check the license.", PAUSED, claims.get("limit"), claims.get("company") or "")
        until = _day(claims["until"])
        if until:
            phase = _simple_phase(today, until, grace, 45 if claims.get("billing") == "monthly" else 365)
            failed = db.setting(PAYMENT_FAILED, "") == "1"
            pause_on = (until + timedelta(days=grace + 1)).strftime("%b %d")
            if phase == "paused":
                return _view("paused", False, "bad", PAUSED, PAUSED, claims.get("limit"), claims.get("company") or "", plan=claims.get("plan") or "", until=claims["until"])
            banner = ""
            tone = ""
            if failed:
                banner, tone = "Update your card. TraKoRi keeps working until the current key expires.", "bad"
            elif phase == "grace":
                banner, tone = f"Payment ended. Paid features pause on {pause_on}.", "bad"
            return _view("licensed" if phase != "grace" else "grace", True, tone, banner, "", claims.get("limit"), claims.get("company") or "", plan=claims.get("plan") or "", until=claims["until"])
    if rolled and claims:
        return _view("clock", False, "bad", "The date on this PC went backwards. Connect to the internet so TraKoRi can check the license.", PAUSED, None, "")
    ended = _setting_day(db, DEALER_ENDED)
    if ended:
        return _grace_window(today, ended, GRACE_DAYS, "Your dealer disconnected this PC.")
    if db.setting(CHOICE, "") == "dealer":
        started = _setting_day(db, CHOICE_ON) or today
        return _grace_window(today, started, GRACE_DAYS, "Enter the dealer code.")
    raw_receipt = str(db.setting(TRIAL_RECEIPT, "") or "")
    receipt = read_trial(raw_receipt, public_pem) if raw_receipt else None
    if raw_receipt and (not receipt or receipt.get("pc") != identity):
        return _view("paused", False, "bad", PAUSED, PAUSED, None, "")
    trial_start: date | None
    trial_end: date | None
    if receipt and receipt.get("pc") == identity:
        trial_start = _day(str(receipt.get("start") or ""))
        trial_end = _day(str(receipt.get("end") or ""))
        grace = _claim_grace(receipt)
    else:
        sealed = _sealed_window(db, identity)
        grace = GRACE_DAYS
        if sealed:
            trial_start, trial_end = sealed
        elif _setting_day(db, TRIAL_START) or _setting_day(db, TRIAL_END):
            return _view("paused", False, "bad", PAUSED, PAUSED, None, "")
        else:
            trial_start, trial_end = None, None
    if trial_end and trial_start:
        span = max(1, (trial_end - trial_start).days + 1)
        phase = _simple_phase(today, trial_end, grace, span)
        left = (trial_end - today).days + 1
        through = trial_end.strftime("%b %d, %Y")
        pause_on = (trial_end + timedelta(days=grace + 1)).strftime("%b %d")
        if phase == "quiet":
            return _view("trial", True, "", "", f"Trial: {_left_label(left)}, through {through}", None, "", until=trial_end.isoformat())
        if phase == "soon":
            return _view("trial", True, "warn", "Choose a plan. The trial is almost over.", f"Trial: {_left_label(left)}, through {through}", None, "", until=trial_end.isoformat())
        if phase == "grace":
            return _view("grace", True, "bad", f"Trial ended. Paid features pause on {pause_on}.", "", None, "", until=trial_end.isoformat())
        return _view("paused", False, "bad", PAUSED, PAUSED, None, "", until=trial_end.isoformat())
    if db.setting(CHOICE, "") == "":
        return _view("unset", True, "", "", "", None, "")
    return _view("paused", False, "bad", "Choose a plan to turn paid features back on.", PAUSED, None, "")


def _grace_window(today: date, start: date, grace: int, lead: str) -> dict[str, Any]:
    """Paid features stay on for the grace days, then pause. This is not a second trial."""
    pause_on = start + timedelta(days=max(0, grace))
    shown = pause_on.strftime("%b %d")
    if today < pause_on:
        return _view("grace", True, "bad", f"{lead} Paid features pause on {shown}.", "", None, "")
    return _view("paused", False, "bad", "Choose a plan. There is no second free trial.", PAUSED, None, "")


def _view(mode: str, features: bool, tone: str, banner: str, note: str, limit: Any, company: str, plan: str = "", until: str = "") -> dict[str, Any]:
    return {
        "mode": mode,
        "features": features,
        "tone": tone,
        "banner": banner,
        "note": note,
        "limit": limit if isinstance(limit, int) else None,
        "company": company,
        "plan": plan,
        "until": until,
    }


def features_on(db: Any) -> bool:
    """Paid work is on. A dealer stays on. Any other check that fails stays off."""
    try:
        from . import cloud
        if cloud.connected(db):
            return True
        return bool(access(db, dealer_connected=False)["features"])
    except Exception:
        log.exception("license check failed closed")
        return False


def adopt_unsealed_trial(db: Any, today: date | None = None, pc: str | None = None) -> None:
    """Keep a trial that started before the seal existed. A later edit of the date does not count."""
    if str(db.setting(KEY, "") or "") or str(db.setting(DEALER_ENDED, "") or ""):
        return
    if str(db.setting(TRIAL_RECEIPT, "") or "") or str(db.setting(SEAL, "") or ""):
        return
    start = _setting_day(db, TRIAL_START)
    end = _setting_day(db, TRIAL_END)
    if not start or not end:
        return
    span = (end - start).days + 1
    today = today or date.today()
    if span < 1 or span > 365 or start > today + timedelta(days=1):
        return
    identity = pc if pc is not None else pc_hash()
    bind_window(db, start.isoformat(), end.isoformat(), identity)
    if pc is None:
        _write_anchor(start.isoformat(), end.isoformat(), identity)


def ensure_open_trial(db: Any, today: date | None = None) -> None:
    """An office with no dealer and no license is on the free trial, so the day count can show."""
    adopt_unsealed_trial(db, today=today)
    if str(db.setting(KEY, "") or "") or str(db.setting(DEALER_ENDED, "") or ""):
        return
    if str(db.setting(CHOICE, "") or "") or str(db.setting(TRIAL_START, "") or ""):
        return
    anchor = _read_anchor()
    if _anchor_path() is not None and _anchor_path().is_file() and anchor is None:
        db.set_setting(CHOICE, "trial")
        return
    if anchor and anchor[2] == pc_hash():
        bind_window(db, anchor[0], anchor[1], anchor[2])
        return
    days = trial_length(db)
    if days < 1:
        db.set_setting(CHOICE, "trial")
        return
    _begin_trial(db, today or date.today(), days)


def needs_choice(db: Any) -> bool:
    from . import cloud
    if cloud.connected(db):
        return False
    return not str(db.setting(CHOICE, "") or "")


def paid_post(path: str) -> bool:
    """Posts that change paid features. Shared printing and sign-in stay open."""
    text = str(path or "").split("?", 1)[0]
    if text.startswith("/settings/") or text.startswith("/setup") or text.startswith("/scans/unlock") or text.startswith("/start"):
        return False
    if text in {"/discover", "/discovery/add", "/discovery/restore", "/drivers/upload", "/api/printers/provision"}:
        return True
    if text.startswith("/api/discover") or text.startswith("/drivers/"):
        return True
    if text.startswith("/scans/"):
        return True
    if "/job" in text or text.endswith("/share") or text.endswith("/provision") or text.endswith("/test") or "/drivers/" in text:
        return True
    if text.endswith("/prediction"):
        return True
    return False


def kept_id(printer_ids: list[str]) -> str:
    """The one copier that still prints when the office is not paid."""
    ids = sorted({str(item) for item in printer_ids if str(item)})
    return ids[0] if ids else ""


def chosen_printer(printer_ids: list[str], chosen: str) -> str:
    """The copier the office picked. Empty until they pick one."""
    ids = {str(item) for item in printer_ids if str(item)}
    return chosen if chosen in ids else ""


def request_locked(path: str, method: str, *, features: bool, kept: str) -> bool:
    """True when this request stays off until the office pays."""
    if features:
        return False
    text = str(path or "").split("?", 1)[0]
    verb = str(method or "GET").upper()
    if text.startswith(("/static", "/settings", "/setup", "/recover", "/start")):
        return False
    if text in {"/", "/scans/unlock", "/sign-out"}:
        return False
    if verb in {"GET", "HEAD", "OPTIONS"} and text in {"/api/printers", "/api/status"}:
        return False
    if text.startswith("/api/client/TraKoRi-Connect"):
        return False
    if verb in {"GET", "HEAD"} and text.startswith("/printers/"):
        return False
    if kept and verb in {"GET", "HEAD"} and text in {f"/api/client/driver/{kept}", f"/api/client/windows-connect/{kept}"}:
        return False
    if kept and _driver_settings(text, verb, kept):
        return False
    return True


def _driver_settings(path: str, method: str, printer_id: str) -> bool:
    """Print-driver settings for the one copier that stays available."""
    if method == "GET" and path == f"/printers/{printer_id}":
        return True
    if path in {f"/api/printers/{printer_id}/configure-defaults", f"/api/printers/{printer_id}/push-defaults"}:
        return True
    prefix = f"/printers/{printer_id}/drivers/"
    return path.startswith(prefix) and path.endswith("/defaults")


def add_block(db: Any, have: int, adding: int) -> str:
    """Empty when another copier may be shared. Existing copiers are never removed."""
    info = access(db, dealer_connected=False)
    if not info["features"]:
        return PAUSED
    limit = info["limit"]
    if not isinstance(limit, int):
        return ""
    if have + max(1, adding) > limit:
        return f"This plan shares {limit} copiers. Change plan to add another. The ones already shared keep printing."
    return ""


def set_company(db: Any, name: str) -> str:
    """The office name shown for this trial. The computer name is not a company."""
    cleaned = " ".join(str(name or "").split())[:160]
    if len(cleaned) < 2:
        raise LicenseError("Enter the company name.")
    db.set_setting(COMPANY, cleaned)
    return cleaned


_trial_sync_at = 0.0


def sync_trial(db: Any, *, force: bool = False) -> None:
    """Pull the trial end the admin saved. A shorter or longer date replaces the one on this PC."""
    global _trial_sync_at
    if os.environ.get("TRAKORI_SIMULATE", "").strip().lower() in {"1", "true", "yes", "on"}:
        return
    from . import cloud
    if cloud.connected(db) or not db.setting(TRIAL_START, ""):
        return
    now = time.time()
    if not force and now - _trial_sync_at < 20:
        return
    _trial_sync_at = now
    try:
        _register_trial(db, date.today())
    except Exception:
        log.info("trial dates will update when this PC is online")


def publish_trial(db: Any, today: date | None = None) -> None:
    """Send this PC's trial, including the company name, when the site can be reached."""
    if not db.setting(TRIAL_START, ""):
        return
    try:
        _register_trial(db, today or date.today())
    except Exception:
        log.info("trial will register when this PC is online")


def choose(db: Any, choice: str, today: date | None = None) -> None:
    today = today or date.today()
    if choice not in {"dealer", "license", "trial"}:
        raise LicenseError("Choose a dealer code, a license key, or the free trial.")
    db.set_setting(CHOICE, choice)
    db.set_setting(CHOICE_ON, today.isoformat())
    if choice == "trial" and not db.setting(TRIAL_START, ""):
        days = trial_length(db)
        if days >= 1:
            _begin_trial(db, today, days)
            try:
                _register_trial(db, today)
            except Exception:
                log.info("trial will register when this PC is online")


def trial_length(db: Any) -> int:
    """How many days a new trial lasts. The admin's number wins when the site answers."""
    fresh = _fetch_trial_days()
    if fresh is not None:
        db.set_setting(OFFER, str(fresh))
        return fresh
    return _stored_offer(db)


def _stored_offer(db: Any) -> int:
    try:
        days = int(str(db.setting(OFFER, "") or "30"))
    except ValueError:
        return 30
    if days < 0 or days > 365:
        return 30
    return days


def _fetch_trial_days() -> int | None:
    if os.environ.get("TRAKORI_SIMULATE", "").strip().lower() in {"1", "true", "yes", "on"}:
        return None
    try:
        from . import cloud
        request = urllib.request.Request(
            cloud.base_url() + "/api/plans",
            method="GET",
            headers={"Accept": "application/json", "User-Agent": "TraKoRi"},
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            payload = json.loads(response.read().decode("utf-8") or "{}")
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None
    try:
        days = int(payload.get("trial_days"))
    except (TypeError, ValueError):
        return None
    if days < 0 or days > 365:
        return None
    return days


def _begin_trial(db: Any, today: date, days: int) -> None:
    days = max(1, int(days))
    start = today.isoformat()
    end = (today + timedelta(days=days - 1)).isoformat()
    identity = pc_hash()
    bind_window(db, start, end, identity)
    _write_anchor(start, end, identity)


def _register_trial(db: Any, today: date) -> None:
    from .config import host_name
    body = {
        "pc_hash": pc_hash(),
        "started": db.setting(TRIAL_START, "") or today.isoformat(),
        "email": "",
        "computer_name": host_name()[:120],
        "company_name": str(db.setting(COMPANY, "") or "")[:160],
    }
    answer = _post("/api/trial/start", body)
    if answer.get("status") != "ok":
        return
    if answer.get("started"):
        db.set_setting(TRIAL_START, str(answer["started"])[:10])
    if answer.get("ends"):
        db.set_setting(TRIAL_END, str(answer["ends"])[:10])
    receipt = read_trial(str(answer.get("token") or ""))
    if receipt and receipt.get("pc") == pc_hash():
        db.set_setting(TRIAL_RECEIPT, str(answer["token"]))
        bind_window(db, str(receipt["start"])[:10], str(receipt["end"])[:10], pc_hash())
        _write_anchor(str(receipt["start"])[:10], str(receipt["end"])[:10], pc_hash())
    started = _setting_day(db, TRIAL_START)
    ends = _setting_day(db, TRIAL_END)
    if started and ends:
        db.set_setting(TRIAL_DAYS, str((ends - started).days + 1))


def _short_code(token: str) -> str:
    """Eight characters from LK-XXXX-XXXX, or empty when this is a signed key."""
    raw = "".join(ch for ch in str(token or "").upper() if ch.isalnum())
    if raw.startswith("LK") and len(raw) == 10:
        raw = raw[2:]
    raw = raw.replace("O", "0").replace("I", "1").replace("L", "1")
    if len(raw) == 8 and all(ch in "0123456789ABCDEFGHJKMNPQRSTVWXYZ" for ch in raw):
        return raw
    return ""


def activate(db: Any, token: str, move: bool) -> str:
    code = _short_code(token)
    if code:
        return _activate_code(db, code, move)
    claims = read_key(token)
    if not claims:
        raise LicenseError("That key was changed or is not a TraKoRi license.")
    identity = pc_hash()
    if claims.get("pc") == identity:
        db.set_setting(KEY, token.strip())
        db.set_setting(CHOICE, "license")
        db.set_setting(CLOCK_HOLD, "0")
        return f"Licensed to {claims.get('company') or 'this office'}."
    answer = _post("/api/license/activate", {
        "token": token.strip(),
        "pc_hash": identity,
        "computer_name": _computer(),
        "move": bool(move),
    })
    status = str(answer.get("status") or "")
    if status == "move":
        raise LicenseError(str(answer.get("message") or "This license is on another PC."))
    if status != "ok" or not answer.get("token"):
        raise LicenseError(str(answer.get("message") or "TraKoRi did not accept that key."))
    bound = read_key(str(answer["token"]))
    if not bound or bound.get("pc") != identity:
        raise LicenseError("The key that came back does not belong to this PC.")
    db.set_setting(KEY, str(answer["token"]))
    db.set_setting(CHOICE, "license")
    db.set_setting(CLOCK_HOLD, "0")
    db.set_setting(LATEST, date.today().isoformat())
    return f"Licensed to {bound.get('company') or 'this office'}."


def _activate_code(db: Any, code: str, move: bool) -> str:
    answer = _post("/api/license/activate", {
        "code": f"LK-{code[:4]}-{code[4:]}",
        "pc_hash": pc_hash(),
        "computer_name": _computer(),
        "move": bool(move),
    })
    status = str(answer.get("status") or "")
    if status == "move":
        raise LicenseError(str(answer.get("message") or "This license is on another PC."))
    if status != "ok" or not answer.get("token"):
        raise LicenseError(str(answer.get("message") or "TraKoRi did not accept that key."))
    bound = read_key(str(answer["token"]))
    if not bound or bound.get("pc") != pc_hash():
        raise LicenseError("The key that came back does not belong to this PC.")
    db.set_setting(KEY, str(answer["token"]))
    db.set_setting(CHOICE, "license")
    db.set_setting(CLOCK_HOLD, "0")
    db.set_setting(LATEST, date.today().isoformat())
    return f"Licensed to {bound.get('company') or 'this office'}."


def _return_to_trial(db: Any) -> None:
    """Drop a revoked or deleted key and keep the trial this PC started. Do not start another."""
    db.set_setting(KEY, "")
    db.set_setting(PAYMENT_FAILED, "")
    db.set_setting(CLOCK_HOLD, "0")
    db.set_setting(CHOICE, "trial")
    db.set_setting(REFRESHED, str(time.time()))


def remove_local(db: Any) -> None:
    claims = read_key(str(db.setting(KEY, "") or ""))
    token_id = str(claims.get("lic") or "") if claims else ""
    db.set_setting(KEY, "")
    db.set_setting(PAYMENT_FAILED, "")
    if token_id:
        try:
            _post("/api/license/deactivate", {"license_id": token_id, "pc_hash": pc_hash()})
        except Exception:
            log.info("license removed on this PC; the site was not reached")


def _version_parts(value: str) -> tuple[int, ...] | None:
    text = str(value or "").strip()
    if text[:1].lower() == "v":
        text = text[1:]
    parts = text.split(".")
    if not parts or len(parts) > 4 or any(not part.isdigit() for part in parts):
        return None
    return tuple(int(part) for part in parts)


def _version_newer(remote: str, local: str) -> bool:
    left = _version_parts(remote)
    right = _version_parts(local)
    if left is None or right is None:
        return False
    width = max(len(left), len(right))
    return left + (0,) * (width - len(left)) > right + (0,) * (width - len(right))


def update_offer(db: Any) -> dict[str, str] | None:
    """A newer installer the admin published, or nothing."""
    remote = str(db.setting(UPDATE_VERSION, "") or "")
    url = str(db.setting(UPDATE_URL, "") or "")
    if not _version_newer(remote, __version__):
        return None
    if not (url.startswith("https://") or url.startswith("http://127.0.0.1") or url.startswith("http://localhost")):
        return None
    return {"version": remote, "url": url}


def refresh_update(db: Any, *, force: bool = False) -> None:
    """Ask the site which installer is current. A missed answer leaves the last notice."""
    if os.environ.get("TRAKORI_SIMULATE", "").strip().lower() in {"1", "true", "yes", "on"}:
        return
    if not force:
        try:
            last = float(db.setting(UPDATE_CHECKED, "0") or 0)
        except ValueError:
            last = 0
        if time.time() - last < 6 * 3600:
            return
    db.set_setting(UPDATE_CHECKED, str(time.time()))
    try:
        from . import cloud
        request = urllib.request.Request(
            cloud.base_url() + "/api/host/release",
            method="GET",
            headers={"Accept": "application/json", "User-Agent": f"TraKoRi/{__version__}"},
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            payload = json.loads(response.read().decode("utf-8") or "{}")
    except Exception:
        log.info("program update will be checked when this PC is online")
        return
    if not isinstance(payload, dict):
        return
    remote = str(payload.get("version") or "").strip()
    if _version_parts(remote) is None:
        db.set_setting(UPDATE_VERSION, "")
        db.set_setting(UPDATE_URL, "")
        return
    download = str(payload.get("windows") or "") if sys.platform == "win32" else str(payload.get("mac") or "")
    if not (download.startswith("https://") or download.startswith("http://127.0.0.1") or download.startswith("http://localhost")):
        try:
            download = cloud.base_url() + "/#office"
        except Exception:
            download = ""
    db.set_setting(UPDATE_VERSION, remote)
    db.set_setting(UPDATE_URL, download)


def maybe_refresh(db: Any) -> None:
    """Extend a paid key, or register a trial, when this PC is online and the interval has passed."""
    from . import cloud
    refresh_update(db, force=True)
    if cloud.connected(db):
        return
    sync_trial(db, force=True)
    claims = read_key(str(db.setting(KEY, "") or ""))
    if not claims or claims.get("pc") != pc_hash():
        return
    interval = _YEARLY_REFRESH if claims.get("billing") == "yearly" else _MONTHLY_REFRESH
    try:
        last = float(db.setting(REFRESHED, "0") or 0)
    except ValueError:
        last = 0
    try:
        answer = _post("/api/license/refresh", {"license_id": claims["lic"], "pc_hash": pc_hash()})
    except Exception:
        log.info("license refresh is waiting for the network")
        return
    if answer.get("status") in {"revoked", "unknown"}:
        _return_to_trial(db)
        return
    if time.time() - last < interval:
        return
    db.set_setting(REFRESHED, str(time.time()))
    if answer.get("status") == "ok" and answer.get("token"):
        db.set_setting(KEY, str(answer["token"]))
        db.set_setting(PAYMENT_FAILED, "1" if answer.get("payment_failed") else "")
        db.set_setting(CLOCK_HOLD, "0")
        if answer.get("server_today"):
            db.set_setting(LATEST, str(answer["server_today"])[:10])


def pricing_url() -> str:
    try:
        from . import cloud
        return cloud.base_url() + "/pricing"
    except Exception:
        return "http://127.0.0.1:3000/pricing"


def _computer() -> str:
    try:
        from .config import host_name
        return host_name()[:120]
    except Exception:
        return ""


def _post(path: str, body: dict[str, Any]) -> dict[str, Any]:
    from . import cloud
    data = json.dumps(body, separators=(",", ":")).encode("utf-8")
    request = urllib.request.Request(
        cloud.base_url() + path,
        data=data,
        method="POST",
        headers={"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "TraKoRi"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            raw = response.read()
            status = response.status
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        status = exc.code
    payload = json.loads(raw.decode("utf-8") or "{}")
    if not isinstance(payload, dict):
        payload = {}
    payload.setdefault("status", "ok" if status == 200 else "bad")
    return payload
