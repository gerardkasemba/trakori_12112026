"""Check an SMTP server from this computer. This does not talk to a copier."""
from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage
from typing import Any


def check(view: dict[str, Any]) -> str:
    """Connect with the SMTP settings on the page. This does not change the copier."""
    host = str(view.get("host") or "").strip()
    if not host:
        raise ValueError("Type the SMTP server first.")
    port_text = str(view.get("port") or "").strip() or "587"
    if not port_text.isdigit() or not 1 <= int(port_text) <= 65535:
        raise ValueError("Use a port from 1 to 65535.")
    port = int(port_text)
    user = str(view.get("user") or "").strip()
    password = str(view.get("password") or "")
    auth = str(view.get("auth") or "").strip().lower()
    reply = str(view.get("reply") or "").strip()
    sign_in = bool(user) and auth not in {"none", "no authentication", "disabled", "off"}
    if sign_in and not password:
        raise ValueError("Type the SMTP password, or pull it from the copier first.")
    mode = _tls_mode(str(view.get("security") or ""), port)
    try:
        if mode == "ssl":
            client = smtplib.SMTP_SSL(host, port, timeout=20, context=ssl.create_default_context())
        else:
            client = smtplib.SMTP(host, port, timeout=20)
        with client:
            client.ehlo()
            if mode == "starttls":
                client.starttls(context=ssl.create_default_context())
                client.ehlo()
            if sign_in:
                client.login(user, password)
            if "@" in reply:
                sender = reply if "@" in reply else user
                message = EmailMessage()
                message["To"] = reply
                message["From"] = sender
                message["Subject"] = "TraKoRi SMTP check"
                message.set_content("TraKoRi connected to this SMTP server and sent this check.")
                client.send_message(message, from_addr=sender)
                return f"The SMTP server {host} accepted a test message to {reply}."
            if sign_in:
                return f"The SMTP server {host} accepted the sign-in for {user}."
            return f"The SMTP server {host} answered on port {port}."
    except ValueError:
        raise
    except (OSError, smtplib.SMTPException) as exc:
        raise ValueError(_smtp_failure(exc, password)) from exc


def _tls_mode(security: str, port: int) -> str:
    text = security.strip().lower()
    if "start" in text or text in {"required", "tls", "starttls"}:
        return "starttls"
    if any(word in text for word in ("ssl", "smtps", "implicit")):
        return "ssl"
    if text in {"none", "disabled", "off", "no", "plain"}:
        return "plain"
    if port == 465:
        return "ssl"
    if port == 25:
        return "plain"
    return "starttls"


def _smtp_failure(exc: BaseException, password: str) -> str:
    text = str(exc) or ""
    if password:
        text = text.replace(password, "")
    lowered = text.lower()
    if isinstance(exc, TimeoutError) or "timed out" in lowered:
        return "The SMTP server did not answer in time."
    if isinstance(exc, smtplib.SMTPAuthenticationError) or "535" in text or "authentication" in lowered or "username and password" in lowered or "badcredentials" in lowered:
        return "The SMTP server refused that username or password."
    if isinstance(exc, smtplib.SMTPServerDisconnected) or "unexpectedly closed" in lowered:
        return "The SMTP server closed the connection."
    return text[:240] or "The SMTP server did not accept these settings."
