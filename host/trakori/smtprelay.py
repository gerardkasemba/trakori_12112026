"""Accept plain scan mail from copiers and send it onward with TLS."""
from __future__ import annotations

import asyncio
import base64
import hmac
import json
import logging
import smtplib
import ssl
import threading
import time
import urllib.parse
import urllib.request
from email import message_from_bytes
from email.message import EmailMessage
from email.utils import getaddresses

from .config import simulate
from .db import DB
from .scans import SCAN_SUFFIXES, ensure_person_folder, inbound_password

log = logging.getLogger("trakori.smtp")
_server: asyncio.AbstractServer | None = None


def config_host() -> str:
    from .config import host_name
    return host_name()


MAX_SCAN_BYTES = 25 * 1024 * 1024


def unstuff(lines: list[bytes]) -> bytes:
    """Undo SMTP dot-stuffing. A line that began with a dot arrives with an extra one."""
    cleaned = []
    for line in lines:
        if line.startswith(b".."):
            line = line[1:]
        cleaned.append(line)
    return b"".join(cleaned)


def _safe_filename(filename: str) -> str:
    suffix = ""
    lower = filename.lower()
    for item in SCAN_SUFFIXES:
        if lower.endswith(item):
            suffix = item
            break
    source = filename[: -len(suffix)] if suffix else filename
    stem = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in source)
    stem = stem.strip("._") or "scan"
    return f"{stem}{suffix or '.pdf'}"


def _place_scan(folder, filename: str, payload: bytes):
    safe = _safe_filename(filename)
    target = folder / safe
    if target.exists():
        stamp = time.strftime("%Y%m%d-%H%M%S")
        target = folder / f"{stamp}-{safe}"
        number = 2
        while target.exists():
            target = folder / f"{stamp}-{number}-{safe}"
            number += 1
    target.write_bytes(payload)
    return target


def _addresses(message, envelope: list[str] | None) -> list[str]:
    """Every address the copier named, from the envelope and from To and Cc."""
    blobs = [str(item) for item in (envelope or [])]
    for header in ("To", "Cc"):
        blobs.extend(str(item) for item in (message.get_all(header) or []))
    found: list[str] = []
    seen: set[str] = set()
    for _name, email in getaddresses(blobs):
        clean = (email or "").strip().lower()
        if "@" not in clean or clean in seen:
            continue
        seen.add(clean)
        found.append(clean)
    return found


def _contacts_for(db: DB, message, envelope: list[str] | None) -> list[tuple[dict, str]]:
    """Each address-book person the copier sent this scan to. A stranger is left out."""
    matched: list[tuple[dict, str]] = []
    seen: set[str] = set()
    for email in _addresses(message, envelope):
        contact = db.contact_by_email(email)
        if contact is None:
            continue
        key = str(contact.get("id") or email)
        if key in seen:
            continue
        seen.add(key)
        matched.append((contact, email))
    return matched


def accept_message(raw: bytes, db: DB, envelope: list[str] | None = None) -> str:
    """Save the scan for every address-book recipient. Sending happens afterward."""
    if len(raw) > MAX_SCAN_BYTES:
        raise ValueError("That scan is larger than 25 MB.")
    message = message_from_bytes(raw)
    people = _contacts_for(db, message, envelope)
    if not people:
        raise ValueError("That recipient is not in the address book.")
    saved = ""
    size = 0
    files: list[tuple[str, bytes]] = []
    for part in message.walk():
        filename = part.get_filename() or ""
        if not filename.lower().endswith(tuple(SCAN_SUFFIXES)):
            continue
        payload = part.get_payload(decode=True) or b""
        if not payload or len(payload) > MAX_SCAN_BYTES:
            continue
        files.append((filename, payload))
    if not files:
        db.add_scan_log(
            printer_id="", recipient_name=str(people[0][0]["full_name"]), delivery_method="EMAIL",
            file_path="", file_size_bytes=0, status="FAILED", error_message="The message had no scan file.",
        )
        raise ValueError("The message had no scan file.")
    for contact, _email in people:
        folder = ensure_person_folder(str(contact["smb_folder_name"]))
        for filename, payload in files:
            target = _place_scan(folder, filename, payload)
            if not saved:
                saved = str(target)
                size = len(payload)
    names = ", ".join(str(contact["full_name"]) for contact, _email in people)
    recipients = [email for _contact, email in people]
    provider = db.setting("mail_provider") or "none"
    if provider == "none":
        db.add_scan_log(
            printer_id="", recipient_name=names, delivery_method="EMAIL",
            file_path=saved, file_size_bytes=size, status="SUCCESS",
        )
        return saved
    _rewrite_to(message, recipients)
    from .config import data_dir
    spool = data_dir() / "spool" / "scan-mail"
    spool.mkdir(parents=True, exist_ok=True)
    path = spool / f"{time.time_ns()}.eml"
    path.write_bytes(message.as_bytes())
    log_id = db.add_scan_log(
        printer_id="", recipient_name=names, delivery_method="EMAIL",
        file_path=saved, file_size_bytes=size, status="QUEUED",
    )
    db.queue_scan_mail(raw_path=str(path), recipients=", ".join(recipients), names=names, log_id=log_id)
    _wake.set()
    return saved


MAIL_KEYS = (
    "smtp_host", "smtp_port", "smtp_user", "smtp_password", "mail_from",
    "m365_tenant", "m365_client", "m365_secret", "gmail_client", "gmail_secret", "gmail_refresh",
)


def _draft(db: DB, values: dict[str, str]) -> dict[str, str]:
    provider = (values.get("provider") or "none").strip()
    if provider not in {"none", "smtp", "m365", "gmail"}:
        raise ValueError("Choose a mail provider.")
    draft = {key: (db.setting(key) or "") for key in MAIL_KEYS}
    draft["provider"] = provider
    for key in MAIL_KEYS:
        incoming = values.get(key)
        if incoming:
            draft[key] = incoming.strip()
    if provider == "smtp":
        port = draft["smtp_port"] or "587"
        if not port.isdigit() or not 1 <= int(port) <= 65535:
            raise ValueError("Enter a mail port from 1 to 65535.")
        draft["smtp_port"] = port
        if not draft["smtp_host"]:
            raise ValueError("Enter the upstream mail server.")
    return draft


def configure_mail(db: DB, values: dict[str, str]) -> str:
    draft = _draft(db, values)
    provider = draft["provider"]
    if provider == "none":
        note = "Scan mail will be kept in the inbox only."
    elif provider == "smtp":
        _check_smtp_draft(draft)
        _send_test_smtp(draft)
        note = "Upstream mail accepted a test message."
    elif provider == "m365":
        _send_test_graph(draft)
        note = "Microsoft 365 accepted a test message."
    else:
        _send_test_gmail(draft)
        note = "Google accepted a test message."
    for key in MAIL_KEYS:
        if draft.get(key):
            db.set_setting(key, draft[key])
    db.set_setting("mail_provider", provider)
    return note


def _rewrite_from(message, sender: str):
    if not sender:
        return message
    if "From" in message:
        message.replace_header("From", sender)
    else:
        message["From"] = sender
    return message


def _rewrite_to(message, recipients: list[str]):
    """Send only to address-book people. The same list is used for every mail provider."""
    joined = ", ".join(recipients)
    if "To" in message:
        message.replace_header("To", joined)
    else:
        message["To"] = joined
    for header in ("Cc", "Bcc"):
        if header in message:
            del message[header]
    return message


def _relay(db: DB, message, recipients: list[str]) -> None:
    provider = db.setting("mail_provider") or "none"
    if provider == "none" or not recipients:
        return
    sender = db.setting("mail_from") or db.setting("smtp_user") or ""
    _rewrite_from(message, sender)
    _rewrite_to(message, recipients)
    if provider == "smtp":
        _send_smtp(db, message)
        return
    raw = message.as_bytes()
    if provider == "m365":
        _graph_send(db, recipients, raw)
        return
    if provider == "gmail":
        _gmail_send(db, raw)
        return
    raise ValueError("Mail is not configured.")


_RETRY_SECONDS = (15, 30, 60, 120, 300)
_send_lock = threading.Lock()
_wake = threading.Event()
_worker_started = False


def deliver_pending(db: DB, now: float | None = None) -> int:
    """Send saved scans. A failure stays on the Scans page and is tried again."""
    if not _send_lock.acquire(blocking=False):
        return 0
    try:
        moment = time.time() if now is None else now
        sent = 0
        for row in db.due_scan_mail(moment):
            db.x("UPDATE scan_mail SET status='SENDING' WHERE id=?", (row["id"],))
            recipients = [part.strip() for part in str(row["recipients"]).split(",") if part.strip()]
            try:
                from pathlib import Path
                message = message_from_bytes(Path(row["raw_path"]).read_bytes())
                _relay(db, message, recipients)
            except Exception as exc:
                attempts = int(row["attempts"] or 0) + 1
                delay = _RETRY_SECONDS[min(attempts - 1, len(_RETRY_SECONDS) - 1)]
                db.x(
                    "UPDATE scan_mail SET status='FAILED', attempts=?, error_message=?, next_try=? WHERE id=?",
                    (attempts, str(exc), moment + delay, row["id"]),
                )
                if row.get("log_id"):
                    db.x(
                        "UPDATE scan_logs SET status='FAILED', error_message=? WHERE id=?",
                        (str(exc), row["log_id"]),
                    )
                log.warning("Scan mail for %s was not sent: %s", row.get("names") or "", exc)
                continue
            db.x("UPDATE scan_mail SET status='SUCCESS', error_message=NULL, next_try=0 WHERE id=?", (row["id"],))
            if row.get("log_id"):
                db.x("UPDATE scan_logs SET status='SUCCESS', error_message=NULL WHERE id=?", (row["log_id"],))
            try:
                from pathlib import Path
                Path(row["raw_path"]).unlink(missing_ok=True)
            except OSError:
                pass
            sent += 1
        return sent
    finally:
        _send_lock.release()


def _send_loop(db: DB) -> None:
    while True:
        _wake.wait(5)
        _wake.clear()
        try:
            deliver_pending(db)
        except Exception:
            log.exception("Scan mail could not be sent")


def start_worker(db: DB) -> None:
    global _worker_started
    if _worker_started:
        return
    _worker_started = True
    threading.Thread(target=_send_loop, args=(db,), name="trakori-scan-send", daemon=True).start()


def _check_smtp_draft(draft: dict[str, str]) -> None:
    _smtp_session(draft["smtp_host"], int(draft["smtp_port"]), draft["smtp_user"], draft["smtp_password"], None)


def _send_test_smtp(draft: dict[str, str]) -> None:
    sender = draft["mail_from"] or draft["smtp_user"]
    if not sender or "@" not in sender:
        raise ValueError("Enter the mailbox that sends scans.")
    message = EmailMessage()
    message["To"] = sender
    message["From"] = sender
    message["Subject"] = "TraKoRi mail test"
    message.set_content("TraKoRi can send scan mail from this account.")
    _smtp_session(draft["smtp_host"], int(draft["smtp_port"]), draft["smtp_user"], draft["smtp_password"], message)


def _smtp_session(host: str, port: int, user: str, password: str, message) -> None:
    try:
        with smtplib.SMTP(host, port, timeout=20) as client:
            client.starttls(context=ssl.create_default_context())
            _smtp_sign_in(client, user, _password_for_server(host, password))
            if message is not None:
                sender = message.get("From") or user
                client.send_message(message, from_addr=sender)
    except ValueError:
        raise
    except (OSError, smtplib.SMTPException) as exc:
        raise ValueError(sign_in_failure(exc)) from exc


def _send_smtp(db: DB, message) -> None:
    host = db.setting("smtp_host") or ""
    port = int(db.setting("smtp_port") or "587")
    user = db.setting("smtp_user") or ""
    _smtp_session(host, port, user, db.setting("smtp_password") or "", message)


def _password_for_server(host: str, password: str) -> str:
    """Gmail app passwords are 16 letters. The normal account password is rejected."""
    if "gmail" not in (host or "").lower() and "googlemail" not in (host or "").lower():
        return password
    compact = "".join(ch for ch in password if not ch.isspace())
    if compact and len(compact) != 16:
        raise ValueError(
            f"Gmail app passwords are 16 letters. This password is {len(compact)} letters. "
            "Create one at https://myaccount.google.com/apppasswords and paste it into Mail password."
        )
    return compact


def _smtp_sign_in(client: smtplib.SMTP, user: str, password: str) -> None:
    """Sign in once. Python's login() retries and hides the server's refusal."""
    if not user:
        return
    try:
        code, _resp = client.auth(
            "PLAIN",
            lambda challenge=None: f"\0{user}\0{password}",
            initial_response_ok=True,
        )
    except (smtplib.SMTPException, OSError) as exc:
        raise ValueError(sign_in_failure(exc)) from exc
    if code not in (235, 503):
        raise ValueError(sign_in_failure(smtplib.SMTPAuthenticationError(code, b"")))


def sign_in_failure(exc: BaseException) -> str:
    text = str(exc)
    refused = "535" in text or "BadCredentials" in text or "Username and Password not accepted" in text
    closed = isinstance(exc, smtplib.SMTPServerDisconnected) or "unexpectedly closed" in text.lower()
    if refused:
        return ("The mail server refused that username or password. For Gmail, use a 16-letter app password "
                "from the Google account.")
    if closed:
        return "The mail server closed the connection before sign-in finished."
    return text or "The mail server refused the sign-in."


def _token_request(url: str, form: dict[str, str]) -> dict:
    data = urllib.parse.urlencode(form).encode()
    request = urllib.request.Request(url, data=data, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise ValueError(detail[:240] or "The mail provider refused the sign-in.") from exc


def _send_test_graph(draft: dict[str, str]) -> None:
    sender = draft.get("mail_from") or ""
    if "@" not in sender:
        raise ValueError("Enter the mailbox that sends scans.")
    token = _graph_token_values(draft.get("m365_tenant") or "", draft.get("m365_client") or "", draft.get("m365_secret") or "")
    _graph_post(token, sender, [sender], "TraKoRi mail test", "TraKoRi can send scan mail from this account.", None)


def _send_test_gmail(draft: dict[str, str]) -> None:
    sender = draft.get("mail_from") or ""
    if "@" not in sender:
        raise ValueError("Enter the mailbox that sends scans.")
    token = _gmail_token_values(draft.get("gmail_client") or "", draft.get("gmail_secret") or "", draft.get("gmail_refresh") or "")
    message = EmailMessage()
    message["To"] = sender
    message["From"] = sender
    message["Subject"] = "TraKoRi mail test"
    message.set_content("TraKoRi can send scan mail from this account.")
    _gmail_post(token, message.as_bytes())


def _graph_token_values(tenant: str, client_id: str, secret: str) -> str:
    if not (tenant and client_id and secret):
        raise ValueError("Enter the Microsoft 365 tenant, client, and secret.")
    return _access_token(
        f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token",
        {
            "client_id": client_id,
            "client_secret": secret,
            "scope": "https://graph.microsoft.com/.default",
            "grant_type": "client_credentials",
        },
    )


def _access_token(url: str, form: dict[str, str]) -> str:
    body = _token_request(url, form)
    token = str(body.get("access_token") or "")
    if not token:
        raise ValueError("The mail provider did not return a token.")
    return token


def _graph_token(db: DB) -> str:
    return _graph_token_values(db.setting("m365_tenant") or "", db.setting("m365_client") or "", db.setting("m365_secret") or "")


def _graph_post(token: str, sender: str, recipients: list[str], subject: str, content: str, attachment: dict | None) -> None:
    payload = {
        "message": {
            "subject": subject,
            "body": {"contentType": "Text", "content": content},
            "toRecipients": [{"emailAddress": {"address": address}} for address in recipients],
            "attachments": [attachment] if attachment else [],
        }
    }
    request = urllib.request.Request(
        f"https://graph.microsoft.com/v1.0/users/{urllib.parse.quote(sender)}/sendMail",
        data=json.dumps(payload).encode(),
        method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    _open_mail(request)


def _graph_send(db: DB, recipients: list[str], raw: bytes) -> None:
    token = _graph_token(db)
    sender = db.setting("mail_from") or ""
    if not sender:
        raise ValueError("Enter the mailbox that sends scans.")
    message = message_from_bytes(raw)
    attachment = None
    for part in message.walk():
        filename = part.get_filename() or ""
        if not filename.lower().endswith(tuple(SCAN_SUFFIXES)):
            continue
        attachment = {
            "@odata.type": "#microsoft.graph.fileAttachment",
            "name": filename,
            "contentType": "application/octet-stream",
            "contentBytes": base64.b64encode(part.get_payload(decode=True) or b"").decode(),
        }
        break
    _graph_post(token, sender, recipients, message.get("Subject") or "Scan", "Scanned document from TraKoRi.", attachment)


def _open_mail(request: urllib.request.Request) -> None:
    try:
        with urllib.request.urlopen(request, timeout=30):
            return
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:240]
        raise ValueError(detail or "The mail provider refused the message.") from exc
    except urllib.error.URLError as exc:
        raise ValueError("The mail provider could not be reached.") from exc


def _gmail_token_values(client_id: str, secret: str, refresh: str) -> str:
    if not (client_id and secret and refresh):
        raise ValueError("Enter the Google client, secret, and refresh token.")
    return _access_token(
        "https://oauth2.googleapis.com/token",
        {
            "client_id": client_id,
            "client_secret": secret,
            "refresh_token": refresh,
            "grant_type": "refresh_token",
        },
    )


def _gmail_token(db: DB) -> str:
    return _gmail_token_values(db.setting("gmail_client") or "", db.setting("gmail_secret") or "", db.setting("gmail_refresh") or "")


def _gmail_post(token: str, raw: bytes) -> None:
    encoded = base64.urlsafe_b64encode(raw).decode()
    request = urllib.request.Request(
        "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
        data=json.dumps({"raw": encoded}).encode(),
        method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    _open_mail(request)


def _gmail_send(db: DB, raw: bytes) -> None:
    _gmail_post(_gmail_token(db), raw)


def build_test_message(recipient: str, pdf: bytes, filename: str = "scan.pdf") -> bytes:
    message = EmailMessage()
    message["To"] = recipient
    message["From"] = f"copier@{config_host()}"
    message["Subject"] = "Scan"
    message.add_attachment(pdf, maintype="application", subtype="pdf", filename=filename)
    return message.as_bytes()


def _b64(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    try:
        return base64.b64decode(text + pad)
    except Exception:
        return b""


def _plain_parts(blob: bytes) -> tuple[str, str]:
    parts = blob.split(b"\0")
    if len(parts) < 3:
        return "", ""
    return parts[1].decode("utf-8", "replace"), parts[2].decode("utf-8", "replace")


def _password_ok(secret: str, expected: str) -> bool:
    if not secret or not expected:
        return False
    return hmac.compare_digest(secret.encode("utf-8"), expected.encode("utf-8"))


def _smtp_reply(text: str) -> bytes:
    clean = " ".join(text.replace("\r", " ").replace("\n", " ").split())
    return f"550 {clean[:180]}\r\n".encode()


async def _handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, db: DB) -> None:
    writer.write(f"220 {config_host()} TraKoRi scan relay\r\n".encode())
    await writer.drain()
    expected = inbound_password(db)
    authed = False
    auth_step = ""
    recipients: list[str] = []
    lines: list[bytes] = []
    size = 0
    collecting = False
    overflow = False
    try:
        while True:
            line = await reader.readline()
            if not line:
                break
            if collecting:
                if line == b".\r\n":
                    if overflow:
                        writer.write(b"552 scan is larger than 25 MB\r\n")
                    else:
                        try:
                            accept_message(unstuff(lines), db, recipients)
                            writer.write(b"250 queued\r\n")
                        except ValueError as exc:
                            writer.write(_smtp_reply(str(exc)))
                    await writer.drain()
                    lines, size, collecting, overflow = [], 0, False, False
                    recipients = []
                elif overflow or size + len(line) > MAX_SCAN_BYTES:
                    overflow = True
                    lines = []
                else:
                    lines.append(line)
                    size += len(line)
                continue
            raw_line = line.decode("utf-8", "replace").strip()
            command = raw_line.upper()
            if auth_step == "user":
                auth_step = "pass"
                writer.write(b"334 UGFzc3dvcmQ6\r\n")
            elif auth_step == "pass":
                authed = _password_ok(_b64(raw_line).decode("utf-8", "replace"), expected)
                auth_step = ""
                writer.write(b"235 ok\r\n" if authed else b"535 authentication failed\r\n")
            elif command.startswith("EHLO") or command.startswith("HELO"):
                writer.write(f"250-{config_host()}\r\n250 AUTH PLAIN LOGIN\r\n".encode())
            elif command.startswith("AUTH PLAIN"):
                _user, secret = _plain_parts(_b64(raw_line[10:].strip()))
                authed = _password_ok(secret, expected)
                writer.write(b"235 ok\r\n" if authed else b"535 authentication failed\r\n")
            elif command.startswith("AUTH LOGIN"):
                auth_step = "user"
                writer.write(b"334 VXNlcm5hbWU6\r\n")
            elif command.startswith("AUTH"):
                writer.write(b"504 unsupported\r\n")
            elif command.startswith("MAIL FROM"):
                writer.write(b"250 ok\r\n" if authed else b"530 sign in first\r\n")
            elif command.startswith("RCPT TO"):
                if not authed:
                    writer.write(b"530 sign in first\r\n")
                else:
                    recipients.append(raw_line.split(":", 1)[-1].strip())
                    writer.write(b"250 ok\r\n")
            elif command.startswith("DATA"):
                if not authed:
                    writer.write(b"530 sign in first\r\n")
                elif not recipients:
                    writer.write(b"503 say who the scan is for\r\n")
                else:
                    collecting = True
                    writer.write(b"354 send the message\r\n")
            elif command.startswith("RSET"):
                recipients = []
                writer.write(b"250 ok\r\n")
            elif command.startswith("QUIT"):
                writer.write(b"221 bye\r\n")
                await writer.drain()
                break
            elif command.startswith("NOOP"):
                writer.write(b"250 ok\r\n")
            else:
                writer.write(b"502 unsupported\r\n")
            await writer.drain()
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass


def start(db: DB) -> None:
    global _server
    if simulate():
        return
    start_worker(db)
    if _server is not None:
        return

    def run() -> None:
        global _server
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        async def serve() -> None:
            global _server
            try:
                _server = await asyncio.start_server(
                    lambda r, w: _handle(r, w, db), "0.0.0.0", 2525,
                )
                log.info("Scan mail is listening on port 2525")
                async with _server:
                    await _server.serve_forever()
            except OSError as exc:
                log.warning("Scan mail did not start: %s", exc)

        loop.run_until_complete(serve())

    threading.Thread(target=run, name="trakori-scan-mail", daemon=True).start()
