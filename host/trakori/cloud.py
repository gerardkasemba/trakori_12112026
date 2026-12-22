"""Dealer connection: pair with an access code, report copiers every 15 minutes, disconnect.

The office enters the access code its dealer gave it. TraKoRi Cloud answers with a
token that only this PC keeps (encrypted, like the other passwords). Each check-in
sends copier status, page counts, supplies, alerts and forecasts. It never sends
document names, scans, user names or passwords. Printing never depends on it.
"""
from __future__ import annotations

import json
import logging
import os
import platform
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from . import __version__
from .config import host_name, simulate

log = logging.getLogger("trakori.cloud")

# The public site does not have these pages yet. This build talks to the site
# running on this PC. Set the public https address before a customer installer.
DEFAULT_URL = "http://127.0.0.1:3000"
CHECK_IN_SECONDS = 900
_FIRST_WAIT = 60
_TIMEOUT = 20

# Settings in config.db. cloud_token is in db.SECRET_KEYS, so it is stored encrypted.
TOKEN = "cloud_token"
CLIENT = "cloud_client"
DEALER = "cloud_dealer"
PAIRED_AT = "cloud_paired_at"
LAST_OK = "cloud_last_ok"
LAST_ERROR = "cloud_last_error"
LAST_COUNT = "cloud_last_count"
LIMIT = "cloud_copier_limit"
EVERY = "cloud_every"


class CloudError(Exception):
    """A message for the person at the office PC."""


def base_url() -> str:
    """TraKoRi Cloud's address. Only https, except this PC itself for testing."""
    url = (os.environ.get("TRAKORI_CLOUD_URL") or DEFAULT_URL).strip().rstrip("/")
    parsed = urllib.parse.urlparse(url)
    local = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    if parsed.scheme != "https" and not (parsed.scheme == "http" and local):
        raise CloudError("TraKoRi Cloud's address must start with https://.")
    return url


def connected(db: Any) -> bool:
    return bool(db.setting(TOKEN, ""))


def state(db: Any) -> dict[str, Any]:
    """What the Dealer connection page shows."""
    last_ok = float(db.setting(LAST_OK, "0") or 0)
    count = int(db.setting(LAST_COUNT, "0") or 0)
    limit = int(db.setting(LIMIT, "0") or 0)
    return {
        "connected": connected(db),
        "client": db.setting(CLIENT, "") or "",
        "dealer": db.setting(DEALER, "") or "",
        "paired_at": _when(float(db.setting(PAIRED_AT, "0") or 0)),
        "last_ok": _when(last_ok),
        "last_error": db.setting(LAST_ERROR, "") or "",
        "copier_count": count,
        "copier_limit": limit,
        "over_limit": bool(limit and count > limit),
    }


def _when(stamp: float) -> str:
    if not stamp:
        return ""
    return time.strftime("%b %d, %Y %H:%M", time.localtime(stamp))


def _request(path: str, body: dict[str, Any], token: str = "") -> tuple[int, dict[str, Any]]:
    data = json.dumps(body, separators=(",", ":")).encode("utf-8")
    request = urllib.request.Request(
        base_url() + path,
        data=data,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": f"TraKoRi/{__version__}",
            **({"Authorization": f"Bearer {token}"} if token else {}),
        },
    )
    # The real certificate is checked. Copier pages use their own looser settings; this does not.
    context = ssl.create_default_context()
    try:
        with urllib.request.urlopen(request, timeout=_TIMEOUT, context=context) as answer:
            return answer.status, _json(answer.read())
    except urllib.error.HTTPError as exc:
        return exc.code, _json(exc.read())
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise CloudError(f"TraKoRi Cloud could not be reached ({reason}). Check this PC's internet connection.") from exc


def _json(raw: bytes) -> dict[str, Any]:
    try:
        value = json.loads(raw.decode("utf-8") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _host_facts() -> dict[str, str | bool]:
    return {
        "computer_name": host_name()[:120],
        "version": __version__,
        "platform": platform.system().lower()[:40] or "unknown",
        "complete": True,
    }


def pair(db: Any, code: str) -> str:
    """Connect this PC to the dealer with a one-time access code. Returns the message to show."""
    text = " ".join(str(code or "").split())
    if not text:
        raise CloudError("Enter the access code from your dealer.")
    if len(text) > 40:
        raise CloudError("That does not look like an access code. It looks like TK-XXXX-XXXX-XXXX.")
    status, answer = _request("/api/host/pair", {"code": text, **_host_facts()})
    if status != 200 or answer.get("status") != "ok" or not answer.get("token"):
        raise CloudError(str(answer.get("message") or "TraKoRi Cloud did not accept the code. Try again."))
    db.set_setting("office_dealer_ended", "")
    db.set_setting(TOKEN, str(answer["token"]))
    db.set_setting(CLIENT, str(answer.get("client_name") or ""))
    db.set_setting(DEALER, str(answer.get("dealer_name") or ""))
    db.set_setting(PAIRED_AT, str(time.time()))
    db.set_setting(EVERY, str(int(answer.get("check_in_seconds") or CHECK_IN_SECONDS)))
    db.set_setting(LAST_ERROR, "")
    dealer = answer.get("dealer_name") or "your dealer"
    db.log(f"Connected to {dealer} for copier monitoring")
    replaced = str(answer.get("replaced_computer") or "").strip()
    if replaced:
        return (
            f"Connected to {dealer}. This PC replaced {replaced}. "
            "If that was not expected, disconnect and ask your dealer for a new code."
        )
    return f"Connected to {dealer}. TraKoRi sends copier status every 15 minutes."


def _forget(db: Any) -> None:
    if db.setting(TOKEN, ""):
        db.set_setting("office_dealer_ended", time.strftime("%Y-%m-%d"))
    for key in (TOKEN, CLIENT, DEALER, PAIRED_AT, LAST_OK, LAST_COUNT, LIMIT):
        db.set_setting(key, "")


def unpair(db: Any) -> str:
    """End the connection here and tell TraKoRi Cloud. Works offline too."""
    token = db.setting(TOKEN, "") or ""
    dealer = db.setting(DEALER, "") or "the dealer"
    _forget(db)
    db.set_setting(LAST_ERROR, "")
    if token:
        try:
            _request("/api/host/unpair", {}, token)
        except CloudError:
            log.info("TraKoRi Cloud was not reached while disconnecting; the token is forgotten here anyway")
    db.log(f"Disconnected from {dealer}")
    return f"Disconnected from {dealer}. TraKoRi keeps printing as before."


def _percent(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = int(value)
    return number if 0 <= number <= 100 else None


def _total(meters: list[dict[str, Any]]) -> int | None:
    for meter in meters:
        if str(meter.get("label") or "").lower() == "total" and isinstance(meter.get("pages"), int):
            return int(meter["pages"])
    return None


def _split_pages(meters: list[dict[str, Any]]) -> tuple[int | None, int | None]:
    """Black and color counts when the meter label says which is which."""
    black_labels = {"black", "bk", "k", "mono", "monochrome"}
    color_labels = {"color", "colour", "full color", "color pages"}
    total = black = color = None
    for meter in meters:
        label = str(meter.get("label") or "").strip().lower()
        pages = meter.get("pages")
        if isinstance(pages, bool) or not isinstance(pages, int) or pages < 0:
            continue
        if label == "total":
            total = pages
        elif label in black_labels:
            black = pages if black is None else black + pages
        elif label in color_labels:
            color = pages if color is None else color + pages
    if black is not None and color is None and total is not None and total >= black:
        color = total - black
    elif color is not None and black is None and total is not None and total >= color:
        black = total - color
    return black, color


def copier_report(db: Any, printer: dict[str, Any]) -> dict[str, Any]:
    """One copier as TraKoRi Cloud stores it. Uses the last reading already saved here."""
    del db
    supplies_raw = printer.get("supplies") if isinstance(printer.get("supplies"), dict) else {}
    supplies = {str(key)[:60]: _percent(value) for key, value in supplies_raw.items() if not str(key).startswith("_")}
    view = printer.get("monitor") if isinstance(printer.get("monitor"), dict) else {}
    prediction = dict(view.get("prediction") or {})
    prediction.pop("spec", None)
    meters = [
        {"label": str(item.get("label") or "")[:60], "pages": int(item["pages"])}
        for item in list(view.get("meters") or [])
        if isinstance(item.get("pages"), int) and item["pages"] >= 0
    ][:16]
    alerts = [
        {"severity": str(item.get("severity") or "")[:20], "text": str(item.get("text") or "")[:200]}
        for item in list(view.get("alerts") or [])
    ][:40]
    lines = list(prediction.get("toner") or []) + list(prediction.get("parts") or [])
    lines += [prediction.get(key) for key in ("life", "size", "lease") if isinstance(prediction.get(key), dict)]
    needs_action = (
        any(bool(line.get("act")) for line in lines if isinstance(line, dict))
        or any(item["severity"] == "critical" for item in alerts)
        or any(value is not None and value < 15 for value in supplies.values())
    )
    read_at = view.get("read_at")
    black_pages, color_pages = _split_pages(meters)
    return {
        "local_id": str(printer.get("id") or "")[:120],
        "serial_number": str(printer.get("serial_number") or "")[:80],
        "brand": str(printer.get("brand") or "")[:60],
        "model": str(printer.get("model") or "")[:120],
        "ip_address": str(printer.get("ip_address") or "")[:64],
        "mac_address": "" if str(printer.get("mac_address") or "").startswith("pending-") else str(printer.get("mac_address") or "")[:40],
        "share_name": str(printer.get("shared_name") or "")[:120],
        "status": str(printer.get("status") or "")[:80],
        "total_pages": _total(meters),
        "black_pages": black_pages,
        "color_pages": color_pages,
        "needs_action": needs_action,
        "in_service": str(printer.get("in_service") or "")[:20],
        "lease_end": str(printer.get("lease_end") or "")[:20],
        "supplies": supplies,
        "monitor": {
            **({"read_at": float(read_at)} if isinstance(read_at, (int, float)) and read_at > 0 else {}),
            "meters": meters,
            "alerts": alerts,
            "history": [
                {"severity": str(item.get("severity") or "")[:20], "text": str(item.get("text") or "")[:200], "at": float(item.get("at") or 0)}
                for item in list(view.get("history") or [])
                if item.get("text")
            ][-40:],
            "paper": [
                {"name": str(item.get("name") or "")[:80], "label": str(item.get("label") or "")[:80], "percent": _percent(item.get("percent"))}
                for item in list(view.get("paper") or [])
            ][:12],
            "codes": [str(code)[:40] for code in list(view.get("codes") or [])][:20],
            "firmware": str(view.get("firmware") or "")[:80],
            "uptime": str(view.get("uptime") or "")[:60],
            "restarts": int(view.get("restarts") or 0),
            "security": [str(line)[:200] for line in list(view.get("security") or [])][:12],
            "scans": {
                "today": int((view.get("scans") or {}).get("today") or 0),
                "failed": int((view.get("scans") or {}).get("failed") or 0),
                "oldest": str((view.get("scans") or {}).get("oldest") or "")[:40],
            },
            "forecast": [
                {"label": str(item.get("label") or "")[:60], "days": str(item.get("days") or "")[:40]}
                for item in list(view.get("forecast") or [])
            ][:12],
        },
        "prediction": {
            key: value
            for key, value in prediction.items()
            if key in {"history", "toner", "parts", "life", "size", "lease", "reliability"}
        },
    }


def check_in(db: Any, printers: list[dict[str, Any]]) -> str:
    """Send one report. Returns "ok", "offline", "paused", "disconnected" or "not connected"."""
    token = db.setting(TOKEN, "") or ""
    if not token:
        return "not connected"
    copiers = []
    for printer in printers[:200]:
        if not printer.get("id"):
            continue
        try:
            copiers.append(copier_report(db, printer))
        except Exception:
            log.exception("Copier %s was left out of the check-in", printer.get("id"))
    try:
        status, answer = _request("/api/host/check-in", {"host": _host_facts(), "copiers": copiers}, token)
    except CloudError as exc:
        db.set_setting(LAST_ERROR, str(exc))
        return "offline"

    if status == 200 and answer.get("status") == "ok":
        db.set_setting(LAST_OK, str(time.time()))
        db.set_setting(LAST_ERROR, "")
        db.set_setting(LAST_COUNT, str(int(answer.get("copier_count") or len(copiers))))
        db.set_setting(LIMIT, str(int(answer.get("copier_limit") or 0)))
        if answer.get("client_name"):
            db.set_setting(CLIENT, str(answer["client_name"]))
        if answer.get("dealer_name"):
            db.set_setting(DEALER, str(answer["dealer_name"]))
        db.set_setting(EVERY, str(int(answer.get("check_in_seconds") or CHECK_IN_SECONDS)))
        return "ok"
    if status == 429 or answer.get("status") == "rate_limited":
        db.set_setting(LAST_ERROR, str(answer.get("message") or "TraKoRi will send the next update on its own."))
        return "offline"
    if status == 401 and answer.get("status") in {"revoked", "unknown_host"}:
        dealer = db.setting(DEALER, "") or "The dealer"
        _forget(db)
        message = str(answer.get("message") or "The dealer connection was ended.")
        db.set_setting(LAST_ERROR, message)
        db.log(f"{dealer} connection ended: {message}")
        return "disconnected"
    if status == 403 and answer.get("status") in {"paused", "dealer_suspended"}:
        db.set_setting(LAST_ERROR, str(answer.get("message") or "Your dealer has paused copier monitoring."))
        return "paused"
    db.set_setting(LAST_ERROR, str(answer.get("message") or f"TraKoRi Cloud answered HTTP {status}."))
    return "offline"


def every(db: Any) -> int:
    """Seconds between check-ins, as TraKoRi Cloud last asked. Never under 5 minutes."""
    try:
        seconds = int(db.setting(EVERY, str(CHECK_IN_SECONDS)) or CHECK_IN_SECONDS)
    except ValueError:
        seconds = CHECK_IN_SECONDS
    return max(300, min(seconds, 6 * 3600))


def report_health(db: Any, checks: list[dict[str, Any]]) -> str:
    """Send canary results. Contact names and passwords stay on this PC."""
    from .license import pc_hash

    token = db.setting(TOKEN, "") or ""
    payload = []
    for check in checks[:40]:
        payload.append({
            "family": str(check.get("family") or "")[:40],
            "firmware": str(check.get("firmware") or "unknown")[:80],
            "capability": str(check.get("capability") or "")[:40],
            "result": str(check.get("result") or "")[:12],
            "detail": str(check.get("detail") or "")[:400],
            "device_ref": str(check.get("device_ref") or "")[:120],
            "ran_at": int(check.get("ran_at") or 0),
        })
    if not payload:
        return "ok"
    try:
        status, answer = _request("/api/host/health", {"pc_hash": pc_hash(), "checks": payload}, token)
    except CloudError as exc:
        db.set_setting("canary_last_error", str(exc))
        return "offline"
    if status == 200 and answer.get("status") == "ok":
        db.set_setting("canary_last_error", "")
        return "ok"
    db.set_setting("canary_last_error", str(answer.get("message") or f"TraKoRi Cloud answered HTTP {status}."))
    return "offline"


def loop(engine: Any, stop: Any) -> None:
    """Check in while connected. Runs in the engine's background thread until stop is set."""
    if simulate():
        return
    wait = _FIRST_WAIT
    while not stop.wait(wait):
        wait = every(engine.db)
        if getattr(engine, "office_other", ""):
            wait = 60
            continue
        if not connected(engine.db):
            wait = 60
            continue
        try:
            try:
                printers = engine.report_printers()
            except Exception:
                printers = engine.db.printers()
            result = check_in(engine.db, printers)
            if result == "offline":
                wait = min(wait, 300)
        except Exception:
            log.exception("Dealer check-in failed")
