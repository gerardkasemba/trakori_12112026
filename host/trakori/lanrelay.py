"""Perform one copier HTTP request on this laptop. The brand decision stays on the server."""
from __future__ import annotations

import hashlib
import hmac
import http.client
import json
import ssl
import threading
import urllib.parse
from pathlib import Path
from typing import Any

_PORTS = {80, 443, 8000, 9091, 50001, 50003}
_PIN_LOCK = threading.Lock()
_PINS: dict[str, str] = {}


def perform(ip: str, job: dict[str, Any], *, allow_loopback: bool = False) -> dict[str, Any]:
    """Run one request the server asked for. Refuse any address except this copier."""
    method = str(job.get("method") or "GET").upper()
    url = str(job.get("url") or "")
    headers = job.get("headers") if isinstance(job.get("headers"), dict) else {}
    body = job.get("body") or b""
    if isinstance(body, str):
        body = body.encode("utf-8")
    timeout = max(1, min(int(job.get("timeout") or 8), 30))
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return {"error": "The copier request was not a local web address."}
    if not _same_copier(parsed.hostname, ip, allow_loopback=allow_loopback):
        return {"error": "The Field Tool only talks to the copier in front of you."}
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if port not in _PORTS:
        return {"error": "The Field Tool only talks to the copier in front of you."}
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    clean_headers = {
        str(key): str(value)
        for key, value in headers.items()
        if str(key).lower() not in {"host", "content-length", "connection", "transfer-encoding"}
    }
    try:
        if parsed.scheme == "https":
            connection: http.client.HTTPConnection = http.client.HTTPSConnection(
                parsed.hostname, port, timeout=timeout, context=_pinned(parsed.hostname),
            )
        else:
            connection = http.client.HTTPConnection(parsed.hostname, port, timeout=timeout)
        try:
            connection.request(method, path, body=body or None, headers=clean_headers)
            response = connection.getresponse()
            payload = response.read(2_000_000)
            answer_headers: dict[str, list[str]] = {}
            for key, value in response.getheaders():
                answer_headers.setdefault(key, []).append(value)
            return {
                "status": response.status,
                "reason": response.reason,
                "url": url,
                "headers": answer_headers,
                "body": payload,
            }
        finally:
            connection.close()
    except ssl.SSLError as exc:
        return {"error": str(exc) or "The copier certificate could not be checked."}
    except OSError as exc:
        return {"error": str(exc) or "This computer cannot reach that copier."}


def _same_copier(host: str, ip: str, *, allow_loopback: bool) -> bool:
    wanted = str(ip or "").strip().lower()
    seen = str(host or "").strip().lower()
    if not wanted or seen != wanted:
        return False
    if allow_loopback and seen in {"127.0.0.1", "::1"}:
        return True
    from .addressfmt import office_address
    return office_address(seen)


def _pinned(host: str) -> ssl.SSLContext:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    context.minimum_version = ssl.TLSVersion.TLSv1
    try:
        context.set_ciphers("DEFAULT:@SECLEVEL=0")
    except ssl.SSLError:
        pass
    return _Pinned(context, host)


class _Pinned:
    def __init__(self, context: ssl.SSLContext, host: str) -> None:
        self._ctx = context
        self.host = host

    def wrap_socket(self, sock, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003
        wrapped = self._ctx.wrap_socket(sock, *args, **kwargs)
        name = str(kwargs.get("server_hostname") or self.host or "")
        der = wrapped.getpeercert(binary_form=True) or b""
        _remember(name, hashlib.sha256(der).hexdigest() if der else "")
        return wrapped

    def __getattr__(self, name: str):  # noqa: ANN201
        return getattr(self._ctx, name)


def _pin_path() -> Path:
    from .config import data_dir
    return data_dir() / "config" / "copier-certs.json"


def _load_pins() -> dict[str, str]:
    path = _pin_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(key): str(value) for key, value in data.items()}


def _remember(host: str, digest: str) -> None:
    key = str(host or "").strip().lower().split("%")[0]
    if not key or not digest:
        raise ssl.SSLError("The copier did not present a certificate.")
    with _PIN_LOCK:
        saved = _PINS.get(key) or _load_pins().get(key, "")
        if not saved:
            pins = _load_pins()
            pins[key] = digest
            _PINS[key] = digest
            path = _pin_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(pins, sort_keys=True), encoding="utf-8")
            return
        _PINS[key] = saved
        if not hmac.compare_digest(saved, digest):
            raise ssl.SSLError(
                "This copier's certificate changed. Accept the copier's new certificate, then try again."
            )
