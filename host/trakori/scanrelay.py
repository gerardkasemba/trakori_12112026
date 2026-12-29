"""Ask TraKoRi Cloud to send a closed-relay scan. The Resend key stays on the server."""
from __future__ import annotations

import json
import logging
import ssl
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from . import cloud
from .db import DB

log = logging.getLogger("trakori.scanrelay")

_TIMEOUT = 40
VIEW = "scan_sender_view"
_SENDER_TTL = 20.0
_sender_at = 0.0


class ScanRelayError(Exception):
    """A message for the person at the office PC."""


def identity(db: DB) -> tuple[str, dict[str, str]]:
    token = str(db.setting(cloud.TOKEN, "") or "")
    if token:
        return token, {}
    from .license import KEY, pc_hash, read_key
    body = {"pc_hash": pc_hash()}
    claims = read_key(str(db.setting(KEY, "") or ""))
    if claims and claims.get("lic"):
        body["license_id"] = str(claims["lic"])
    return "", body


def _post(path: str, body: dict[str, Any], token: str = "", timeout: int = _TIMEOUT) -> dict[str, Any]:
    data = json.dumps(body, separators=(",", ":")).encode("utf-8")
    request = urllib.request.Request(
        cloud.base_url() + path,
        data=data,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            **({"Authorization": f"Bearer {token}"} if token else {}),
        },
    )
    context = ssl.create_default_context()
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=context) as answer:
            raw = answer.read()
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        payload = _json(raw)
        raise ScanRelayError(str(payload.get("message") or "TraKoRi Cloud did not send the scan.")) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise ScanRelayError(f"TraKoRi Cloud could not be reached ({reason}).") from exc
    payload = _json(raw)
    if payload.get("status") not in {"ok", None} and payload.get("message"):
        raise ScanRelayError(str(payload["message"]))
    return payload


def _json(raw: bytes) -> dict[str, Any]:
    try:
        value = json.loads(raw.decode("utf-8") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _put(url: str, payload: bytes) -> None:
    request = urllib.request.Request(
        url,
        data=payload,
        method="PUT",
        headers={"Content-Type": "application/octet-stream"},
    )
    context = ssl.create_default_context()
    try:
        with urllib.request.urlopen(request, timeout=_TIMEOUT, context=context) as answer:
            answer.read()
    except urllib.error.HTTPError as exc:
        raise ScanRelayError("The scan file could not be handed to TraKoRi Cloud.") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise ScanRelayError(f"TraKoRi Cloud could not be reached ({reason}).") from exc


def remember(db: DB, sender: dict[str, Any]) -> None:
    db.set_setting(VIEW, json.dumps(sender, separators=(",", ":")))


def cached(db: DB) -> dict[str, Any]:
    raw = db.setting(VIEW, "") or ""
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def domain_action(db: DB, action: str, domain: str = "", timeout: int = _TIMEOUT, local: str = "", display: str = "") -> dict[str, Any]:
    global _sender_at
    token, body = identity(db)
    body = {**body, "action": action}
    if domain:
        body["domain"] = domain
    if local:
        body["local"] = local
    if display:
        body["display"] = display
    answer = _post("/api/host/scan-domain", body, token, timeout)
    sender = answer.get("sender") if isinstance(answer.get("sender"), dict) else {}
    if sender:
        remember(db, sender)
        _sender_at = time.monotonic()
    return sender


SMTP_PASSWORD = "resend_smtp_password"


def office_smtp(db: DB, timeout: int = _TIMEOUT) -> dict[str, str]:
    """Ask TraKoRi Cloud for the Resend SMTP settings this office can write onto a copier."""
    token, body = identity(db)
    answer = _post("/api/host/scan-domain", {**body, "action": "smtp"}, token, timeout)
    sender = answer.get("sender") if isinstance(answer.get("sender"), dict) else {}
    if sender:
        remember(db, sender)
    smtp = answer.get("smtp") if isinstance(answer.get("smtp"), dict) else {}
    password = str(smtp.get("password") or "").strip()
    if password:
        db.set_setting(SMTP_PASSWORD, password)
    host = str(smtp.get("host") or "smtp.resend.com").strip() or "smtp.resend.com"
    return {
        "host": host,
        "port": str(smtp.get("port") or "587"),
        "security": str(smtp.get("security") or "STARTTLS"),
        "user": str(smtp.get("user") or "resend"),
        "password": password or str(db.setting(SMTP_PASSWORD, "") or ""),
        "reply": str(smtp.get("reply") or sender.get("fromAddress") or sender.get("managedAddress") or ""),
        "auth": "SMTP",
    }


def check_managed_from(db: DB, local: str, timeout: int = _TIMEOUT) -> dict[str, Any]:
    token, body = identity(db)
    body = {**body, "action": "managed-from-check", "local": local}
    return _post("/api/host/scan-domain", body, token, timeout)


def refresh_sender(db: DB) -> dict[str, Any]:
    cached_view = cached(db)
    if cached_view and time.monotonic() - _sender_at < _SENDER_TTL:
        return cached_view
    try:
        return domain_action(db, "status", timeout=4)
    except ScanRelayError:
        return cached_view


_TEST_PDF = b"""%PDF-1.4
1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj
2 0 obj<</Type/Pages/Count 1/Kids[3 0 R]>>endobj
3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>endobj
4 0 obj<</Length 55>>stream
BT /F1 24 Tf 72 720 Td (TraKoRi test scan) Tj ET
endstream
endobj
5 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj
xref
0 6
0000000000 65535 f 
0000000009 00000 n 
0000000058 00000 n 
0000000115 00000 n 
0000000214 00000 n 
0000000319 00000 n 
trailer<</Size 6/Root 1 0 R>>
startxref
398
%%EOF
"""


def _test_address(raw: str) -> str:
    address = str(raw or "").strip().lower()
    if address.count("@") != 1 or " " in address or "." not in address.rsplit("@", 1)[-1]:
        raise ScanRelayError("Enter an email address, such as name@company.com.")
    local, host = address.split("@")
    if not local or not host or host.startswith(".") or host.endswith("."):
        raise ScanRelayError("Enter an email address, such as name@company.com.")
    return address


def send_test_scan(db: DB, raw: str) -> str:
    """Send one closed-relay test scan to the address the office typed."""
    import os
    from .config import data_dir, simulate
    from .scanmode import blocked_addresses

    address = _test_address(raw)
    if address in blocked_addresses(db):
        raise ScanRelayError("That address is blocked.")
    if simulate() or os.environ.get("TRAKORI_SCAN_SEND") == "0":
        raise ScanRelayError("This preview does not send the test scan.")
    folder = data_dir() / "Scans"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "trakori-test-scan.pdf"
    path.write_bytes(_TEST_PDF)
    send_scan(db, str(path), [address])
    return f"TraKoRi sent a test scan to {address}."


def send_scan(db: DB, path: str, recipients: list[str]) -> str:
    file_path = Path(path)
    if not file_path.is_file():
        raise ScanRelayError("The saved scan is no longer on this PC.")
    payload = file_path.read_bytes()
    token, body = identity(db)
    started = _post("/api/host/scan-mail", {
        **body,
        "action": "start",
        "filename": file_path.name,
        "bytes": len(payload),
        "recipients": recipients,
    }, token)
    upload = str(started.get("upload_url") or "")
    delivery = str(started.get("delivery_id") or "")
    if not upload or not delivery:
        raise ScanRelayError("TraKoRi Cloud did not accept the scan.")
    _put(upload, payload)
    _post("/api/host/scan-mail", {**body, "action": "finish", "delivery_id": delivery}, token)
    return delivery


def mail_events(db: DB, items: list[dict[str, str]], timeout: int = 6) -> list[dict[str, str]]:
    """Ask TraKoRi Cloud what the mail service did with each emailed scan."""
    if not items:
        return []
    token, body = identity(db)
    answer = _post("/api/host/scan-mail", {**body, "action": "status", "items": items}, token, timeout)
    rows = answer.get("events")
    if not isinstance(rows, list):
        return []
    found: list[dict[str, str]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        found.append({
            "delivery_id": str(row.get("delivery_id") or ""),
            "filename": str(row.get("filename") or ""),
            "event": str(row.get("event") or ""),
        })
    return found


def refresh_mail_events(db: DB) -> None:
    """Update recent emailed scans with the mail service result."""
    import os
    from .config import simulate
    if simulate() or os.environ.get("TRAKORI_SCAN_SEND") == "0":
        return
    pending = []
    rows = []
    for row in db.scan_mail_rows(40):
        event = str(row.get("mail_event") or "")
        if str(row.get("status") or "") != "SUCCESS":
            continue
        if event in {"delivered", "opened", "clicked", "bounced", "complained", "failed"}:
            continue
        filename = Path(str(row.get("raw_path") or "")).name
        pending.append({
            "delivery_id": str(row.get("cloud_id") or ""),
            "filename": filename,
            "recipients": str(row.get("recipients") or ""),
        })
        rows.append(row)
        if len(pending) >= 12:
            break
    if not pending:
        return
    try:
        events = mail_events(db, pending)
    except ScanRelayError:
        return
    by_id = {item["delivery_id"]: item for item in events if item.get("delivery_id")}
    by_name = {item["filename"]: item for item in events if item.get("filename")}
    for row in rows:
        cloud_id = str(row.get("cloud_id") or "")
        filename = Path(str(row.get("raw_path") or "")).name
        found = by_id.get(cloud_id) or by_name.get(filename)
        if not found or not found.get("event"):
            continue
        db.remember_scan_mail_event(int(row["id"]), found["event"], found.get("delivery_id") or cloud_id)
