"""Outbound alerts. Printing never waits on these, and a failure here changes nothing locally."""
from __future__ import annotations

import json
import logging
import smtplib
import time
import urllib.request
from email.message import EmailMessage

from .config import VERSION

log = logging.getLogger("printhub.notify")


def send(hub, level: str, kind: str, message: str) -> None:
    """POST a webhook and/or send mail. Both are optional. Errors are logged and swallowed."""
    url = (hub.db.get_setting("notify_url") or "").strip()
    email = (hub.db.get_setting("notify_email") or "").strip()
    smtp_host = (hub.db.get_setting("smtp_host") or "").strip()
    if not url and not (email and smtp_host):
        return
    payload = {
        "hub_id": hub.hub_id,
        "hostname": hub.hub_status()["hostname"],
        "level": level,
        "kind": kind,
        "message": message,
        "sent_at": time.time(),
    }
    if url:
        _webhook(url, payload)
    if email and smtp_host:
        _mail(hub, email, smtp_host, message)


def _webhook(url: str, payload: dict) -> None:
    body = json.dumps(payload).encode()
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json",
        "User-Agent": f"TrakoRi/{VERSION}",
    })
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            if not 200 <= resp.status < 300:
                log.info("notify webhook returned %s", resp.status)
    except Exception as e:
        log.info("notify webhook failed: %s", e)


def _mail(hub, email: str, smtp_host: str, message: str) -> None:
    port = int(hub.db.get_setting("smtp_port") or "587")
    user = (hub.db.get_setting("smtp_user") or "").strip()
    password = hub.db.get_setting("smtp_password") or ""
    sender = (hub.db.get_setting("smtp_from") or "").strip() or user or f"trakori@{smtp_host}"
    msg = EmailMessage()
    msg["Subject"] = "TrakoRi: " + message[:120]
    msg["From"] = sender
    msg["To"] = email
    msg.set_content(message + "\n")
    try:
        if port == 465:
            smtp = smtplib.SMTP_SSL(smtp_host, port, timeout=15)
        else:
            smtp = smtplib.SMTP(smtp_host, port, timeout=15)
        with smtp:
            if port != 465:
                smtp.starttls()
            if user:
                smtp.login(user, password)
            smtp.send_message(msg)
    except Exception as e:
        log.info("notify email failed: %s", e)
