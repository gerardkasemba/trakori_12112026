"""Send Field Tool feedback to TraKoRi Cloud.

Only the note the technician types is sent, plus the platform and version.
The address book, copier, and passwords stay on this laptop.
"""
from __future__ import annotations

import json
import logging
import ssl
import urllib.error
import urllib.request

from . import __version__, cloud
from .appseen import platform_name

log = logging.getLogger("trakori.field")
_TIMEOUT = 8


class FeedbackError(ValueError):
    pass


def clean_name(raw: str) -> str:
    return str(raw or "").strip()[:80]


def clean_email(raw: str) -> str:
    value = str(raw or "").strip()[:120]
    if not value:
        return ""
    if "@" not in value or "." not in value.split("@")[-1] or " " in value:
        raise FeedbackError("Enter an email address, or leave it blank.")
    return value


def clean_message(raw: str) -> str:
    message = str(raw or "").strip()[:2000]
    if len(message) < 8:
        raise FeedbackError("Write a little more so we know what happened.")
    return message


def send_feedback(name: str, email: str, message: str) -> str:
    """Post one feedback note. A missing site or table is reported back to the dashboard."""
    payload = {
        "name": clean_name(name),
        "email": clean_email(email),
        "message": clean_message(message),
        "platform": platform_name(),
        "version": __version__,
    }
    try:
        url = cloud.base_url() + "/api/field/feedback"
    except Exception as exc:
        raise FeedbackError("Feedback could not be sent. Try again when this laptop is online.") from exc
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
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
            raw = answer.read()
    except urllib.error.HTTPError as exc:
        detail = _error_message(exc)
        raise FeedbackError(detail) from exc
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        log.info("Field feedback was not sent: %s", exc)
        raise FeedbackError("Feedback could not be sent. Try again when this laptop is online.") from exc
    try:
        data = json.loads(raw.decode("utf-8") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError):
        data = {}
    if isinstance(data, dict) and data.get("status") == "ok":
        return "Thank you. Your feedback was sent."
    raise FeedbackError("Feedback could not be sent. Try again when this laptop is online.")


def _error_message(exc: urllib.error.HTTPError) -> str:
    try:
        payload = json.loads(exc.read().decode("utf-8") or "{}")
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, AttributeError):
        payload = {}
    message = str(payload.get("message") or "").strip() if isinstance(payload, dict) else ""
    if message:
        return message
    if exc.code == 429:
        return "Too many tries. Wait, then try again."
    if exc.code == 503:
        return "Feedback is not set up yet."
    return "Feedback could not be sent. Try again when this laptop is online."
