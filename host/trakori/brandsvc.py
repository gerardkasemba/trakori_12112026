"""Brand job service. The Field Tool relays copier pages here. Parsers stay on this server.

  python -m trakori.brandsvc
"""
from __future__ import annotations

import base64
import hmac
import json
import os
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlparse

from .copierlink import JobRelay
from . import fieldjobs

_LOCK = threading.Lock()
_JOBS: dict[str, "_Job"] = {}
_JOB_SECONDS = 20 * 60
_MAX_JOBS = 40


class _Job:
    def __init__(self, kind: str, payload: dict[str, Any]) -> None:
        self.id = uuid.uuid4().hex
        self.kind = kind
        self.payload = payload
        self.relay = JobRelay()
        self.created = time.time()
        self.done = threading.Event()
        self.result: dict[str, Any] | None = None
        self.error = ""
        self.lan_id = ""

    def start(self) -> None:
        thread = threading.Thread(target=self._run, name=f"field-job-{self.id[:8]}", daemon=True)
        thread.start()

    def _run(self) -> None:
        try:
            self.result = fieldjobs.run(self.kind, self.payload, self.relay)
        except Exception as exc:
            self.error = _public_error(exc)
        finally:
            self.payload = {}
            self.done.set()


def _public_error(exc: BaseException) -> str:
    from .field import FieldError
    if isinstance(exc, FieldError):
        return str(exc)
    text = str(exc) or "The copier did not finish that."
    return text[:240]


def _token_ok(header: str) -> bool:
    expected = (os.environ.get("TRAKORI_BRAND_TOKEN") or "").strip()
    if not expected:
        return (os.environ.get("TRAKORI_BRAND_OPEN") or "").strip() == "1"
    got = header.removeprefix("Bearer ").strip()
    return bool(got) and hmac.compare_digest(got, expected)


def _sweep() -> None:
    now = time.time()
    dead = [key for key, job in _JOBS.items() if now - job.created > _JOB_SECONDS]
    for key in dead:
        job = _JOBS.pop(key)
        job.relay.close()


def _encode_lan(job: _Job, pending: dict[str, Any]) -> dict[str, Any]:
    job.lan_id = uuid.uuid4().hex
    body = pending.get("body") or b""
    if isinstance(body, str):
        body = body.encode("utf-8")
    return {
        "kind": "lan",
        "job": job.id,
        "lan": job.lan_id,
        "method": pending.get("method") or "GET",
        "url": pending.get("url") or "",
        "headers": pending.get("headers") or {},
        "body": base64.b64encode(body).decode("ascii"),
        "timeout": pending.get("timeout") or 8,
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path in {"/", "/health"}:
            self._send(200, {"status": "ok"})
            return
        self._send(404, {"error": "Unknown brand request."})

    def do_POST(self) -> None:  # noqa: N802
        if not _token_ok(self.headers.get("Authorization") or ""):
            self._send(401, {"error": "The brand service refused that request."})
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length > 3_000_000:
            self._send(413, {"error": "That copier answer is too large."})
            return
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send(400, {"error": "The brand service could not read that request."})
            return
        if not isinstance(payload, dict):
            self._send(400, {"error": "The brand service could not read that request."})
            return
        path = urlparse(self.path).path
        if path == "/v1/start":
            self._start(payload)
            return
        if path == "/v1/next":
            self._next(payload)
            return
        if path == "/v1/lan":
            self._lan(payload)
            return
        self._send(404, {"error": "Unknown brand request."})

    def _start(self, payload: dict[str, Any]) -> None:
        kind = str(payload.get("kind") or "")
        if kind not in {"pull", "pull_book", "pull_smtp", "push", "write_smtp", "write_closed"}:
            self._send(400, {"error": "That Field Tool job is not supported."})
            return
        with _LOCK:
            _sweep()
            if len(_JOBS) >= _MAX_JOBS:
                self._send(429, {"error": "The Field Tool service is busy. Wait, then try again."})
                return
            job = _Job(kind, payload)
            _JOBS[job.id] = job
        job.start()
        self._send(200, {"job": job.id})

    def _next(self, payload: dict[str, Any]) -> None:
        job = _JOBS.get(str(payload.get("job") or ""))
        if job is None:
            self._send(404, {"error": "That Field Tool job has ended. Start it again."})
            return
        if job.done.is_set() and job.relay.pending is None:
            self._finish(job)
            return
        pending = job.relay.take(15)
        if pending is not None:
            self._send(200, _encode_lan(job, pending))
            return
        if job.done.is_set():
            self._finish(job)
            return
        self._send(200, {"kind": "wait", "job": job.id})

    def _lan(self, payload: dict[str, Any]) -> None:
        job = _JOBS.get(str(payload.get("job") or ""))
        if job is None or str(payload.get("lan") or "") != job.lan_id:
            self._send(404, {"error": "That copier answer does not match the current request."})
            return
        body = b""
        raw = payload.get("body") or ""
        if raw:
            try:
                body = base64.b64decode(str(raw), validate=True)
            except (ValueError, TypeError):
                self._send(400, {"error": "The copier answer could not be read."})
                return
        headers = payload.get("headers") if isinstance(payload.get("headers"), dict) else {}
        job.relay.finish({
            "status": int(payload.get("status") or 0),
            "reason": str(payload.get("reason") or ""),
            "url": str(payload.get("url") or ""),
            "headers": headers,
            "body": body,
            "error": str(payload.get("error") or ""),
        })
        self._send(200, {"ok": True})

    def _finish(self, job: _Job) -> None:
        with _LOCK:
            _JOBS.pop(job.id, None)
        if job.error:
            self._send(200, {"kind": "error", "message": job.error})
            return
        self._send(200, {"kind": "done", "result": job.result or {}})

    def _send(self, status: int, body: dict[str, Any]) -> None:
        raw = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)


def serve(host: str = "127.0.0.1", port: int = 8094) -> None:
    ThreadingHTTPServer((host, port), Handler).serve_forever()


def listen_address() -> tuple[str, int]:
    """Local default is 127.0.0.1:8094. A host such as Render sets PORT."""
    public_port = (os.environ.get("PORT") or "").strip()
    host_default = "0.0.0.0" if public_port else "127.0.0.1"
    host = (os.environ.get("TRAKORI_BRAND_HOST") or host_default).strip() or host_default
    port_text = (os.environ.get("TRAKORI_BRAND_PORT") or public_port or "8094").strip() or "8094"
    return host, int(port_text)


def main() -> None:
    host, port = listen_address()
    token = (os.environ.get("TRAKORI_BRAND_TOKEN") or "").strip()
    open_mode = (os.environ.get("TRAKORI_BRAND_OPEN") or "").strip() == "1"
    if host not in {"127.0.0.1", "localhost", "::1"} and not token and not open_mode:
        raise SystemExit("Set TRAKORI_BRAND_TOKEN before opening the brand service.")
    serve(host, port)


if __name__ == "__main__":
    main()
