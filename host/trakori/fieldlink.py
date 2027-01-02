"""Field Tool link to TraKoRi. The laptop relays copier pages and keeps the key."""
from __future__ import annotations

import base64
import json
import os
import ssl
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from . import lanrelay
from .field import FieldError

_TIMEOUT = 30


def cloud_url() -> str:
    url = (os.environ.get("TRAKORI_CLOUD_URL") or "https://www.trakori.com").strip().rstrip("/")
    if url.startswith("https://") or url.startswith("http://127.0.0.1") or url.startswith("http://localhost"):
        return url
    raise FieldError("TraKoRi needs a secure internet address.")


def key_path() -> Path | None:
    root = (os.environ.get("TRAKORI_DATA_DIR") or "").strip()
    return None if not root else Path(root) / "field-key"


def saved_key() -> str:
    path = key_path()
    if path is None or not path.is_file():
        return ""
    try:
        from .secretsbox import open_text
        return open_text(path.read_text(encoding="utf-8")).strip()
    except Exception:
        return ""


def save_key(key: str) -> None:
    text = normalize_key(key)
    if not text:
        raise FieldError("Enter the Field Tool key.")
    path = key_path()
    if path is None:
        raise FieldError("This laptop could not save the Field Tool key.")
    from .secretsbox import seal_text
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(seal_text(text), encoding="utf-8")


def normalize_key(value: str) -> str:
    text = "".join(str(value or "").upper().split())
    raw = text.replace("-", "")
    if raw.startswith("TF"):
        raw = raw[2:]
    if len(raw) != 16 or any(char not in "0123456789ABCDEFGHJKMNPQRSTVWXYZ" for char in raw):
        return ""
    return f"TF-{raw[:4]}-{raw[4:8]}-{raw[8:12]}-{raw[12:]}"


def request_code(email: str) -> str:
    """Ask TraKoRi to email a sign-in code."""
    answer = _post("/api/field/signin", {"email": str(email or "").strip()}, key="")
    return str(answer.get("message") or "Check your email for a 6-digit code.")


def sign_in(email: str, code: str) -> None:
    """Trade the emailed code for this laptop's own key."""
    answer = _post("/api/field/signin/code", {"email": str(email or "").strip(), "code": str(code or "").strip()}, key="")
    key = normalize_key(str(answer.get("key") or ""))
    if not key:
        raise FieldError(str(answer.get("message") or "TraKoRi did not finish signing in."))
    save_key(key)
    _remember(answer.get("license"))


def check_key(key: str) -> None:
    text = normalize_key(key)
    if not text:
        raise FieldError("Enter the Field Tool key.")
    answer = _post("/api/field/brand/check", {}, key=text)
    if answer.get("status") != "ok":
        raise FieldError(str(answer.get("message") or "That Field Tool key was not accepted."))
    save_key(text)
    _remember({"state": "ok", "email": answer.get("email")})


def _license_path() -> Path | None:
    path = key_path()
    return None if path is None else path.with_name("field-license.json")


def _remember(found: Any) -> None:
    """Keep the last license answer, so the warning also shows without internet."""
    path = _license_path()
    if path is None or not isinstance(found, dict):
        return
    view = {name: str(found.get(name) or "")[:300] for name in ("state", "email", "revoked_at", "reason")}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(view), encoding="utf-8")
    except OSError:
        return


def license_view() -> dict[str, str]:
    """The last known license: ok, revoked, or refused. Empty before the first answer."""
    path = _license_path()
    if path is None or not saved_key():
        return {}
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def refresh_license() -> dict[str, str]:
    """Ask TraKoRi about the saved key. Without internet, keep the last answer."""
    key = saved_key()
    if not key:
        return {}
    try:
        answer = _post("/api/field/brand/check", {}, key=key, timeout=10)
        if answer.get("status") == "ok":
            _remember({"state": "ok", "email": answer.get("email")})
    except FieldError:
        pass
    return license_view()


def _note_refusal(data: dict[str, Any], key: str) -> None:
    """A revoked or unknown answer about the saved key turns on the dashboard warning."""
    if not key or key != saved_key():
        return
    if data.get("status") == "revoked":
        found = data.get("license")
        _remember({**(found if isinstance(found, dict) else {}), "state": "revoked"})
    elif data.get("status") == "refused":
        _remember({"state": "refused", "email": license_view().get("email")})


def run(kind: str, payload: dict[str, Any], ip: str) -> dict[str, Any]:
    key = saved_key()
    if not key:
        raise FieldError("Sign in before you connect to a copier.")
    started = _post("/api/field/brand/start", {"kind": kind, **payload}, key=key)
    job = str(started.get("job") or "")
    if not job:
        raise FieldError(str(started.get("message") or "TraKoRi did not start that copier job."))
    for _ in range(400):
        step = _post("/api/field/brand/next", {"job": job}, key=key)
        kind_name = str(step.get("kind") or "")
        if kind_name == "wait":
            continue
        if kind_name == "error":
            raise FieldError(str(step.get("message") or "The copier did not finish that."))
        if kind_name == "done":
            result = step.get("result")
            return result if isinstance(result, dict) else {}
        if kind_name != "lan":
            raise FieldError("TraKoRi sent a copier step this Field Tool does not understand.")
        answer = _lan(ip, step)
        _post("/api/field/brand/lan", {"job": job, "lan": step.get("lan"), **answer}, key=key)
    raise FieldError("That copier job took too long. Try again.")


def _lan(ip: str, step: dict[str, Any]) -> dict[str, Any]:
    try:
        body = base64.b64decode(str(step.get("body") or ""), validate=True)
    except (ValueError, TypeError):
        body = b""
    answer = lanrelay.perform(ip, {
        "method": step.get("method"),
        "url": step.get("url"),
        "headers": step.get("headers") if isinstance(step.get("headers"), dict) else {},
        "body": body,
        "timeout": step.get("timeout") or 8,
    })
    payload = answer.get("body") or b""
    if isinstance(payload, str):
        payload = payload.encode("utf-8")
    return {
        "status": answer.get("status") or 0,
        "reason": answer.get("reason") or "",
        "url": answer.get("url") or "",
        "headers": answer.get("headers") or {},
        "body": base64.b64encode(payload).decode("ascii") if payload else "",
        "error": answer.get("error") or "",
    }


def _post(path: str, payload: dict[str, Any], *, key: str, timeout: float = _TIMEOUT) -> dict[str, Any]:
    raw = json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    request = urllib.request.Request(cloud_url() + path, data=raw, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=ssl.create_default_context()) as answer:
            data = json.loads(answer.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        data = _error_body(exc)
        _note_refusal(data, key)
        raise FieldError(str(data.get("message") or "TraKoRi did not accept that Field Tool request.")) from exc
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise FieldError("The Field Tool needs internet to read or write a copier.") from exc
    if not isinstance(data, dict):
        raise FieldError("TraKoRi sent an answer this Field Tool could not read.")
    if data.get("status") in {"bad_request", "rate_limited", "refused"}:
        raise FieldError(str(data.get("message") or "TraKoRi did not accept that Field Tool request."))
    return data


def _error_body(exc: urllib.error.HTTPError) -> dict[str, Any]:
    try:
        data = json.loads(exc.read().decode("utf-8") or "{}")
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}
