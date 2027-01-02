"""Send copier HTTP through a Field Tool relay when the brand job runs on the server.

Office TraKoRi leaves this unset, so the same brand code still talks to the copier
on the local network.
"""
from __future__ import annotations

import threading
import urllib.request
from email.message import Message
from typing import Any
from urllib.response import addinfourl

_LOCAL = threading.local()


class RelayError(OSError):
    """The laptop could not finish the copier request."""


class JobRelay:
    """One brand job. The worker waits here until the laptop returns the copier answer."""

    def __init__(self) -> None:
        self._ready = threading.Event()
        self._answered = threading.Event()
        self._lock = threading.Lock()
        self.pending: dict[str, Any] | None = None
        self.answer: dict[str, Any] | None = None
        self.closed = False

    def handler(self) -> "_RelayHandler":
        return _RelayHandler(self)

    def exchange(self, request: urllib.request.Request, timeout: float) -> dict[str, Any]:
        headers = {str(key): str(value) for key, value in request.header_items()}
        body = request.data or b""
        if isinstance(body, str):
            body = body.encode("utf-8")
        pending = {
            "method": request.get_method(),
            "url": request.full_url,
            "headers": headers,
            "body": body,
            "timeout": max(1, min(int(timeout or 8), 30)),
        }
        with self._lock:
            if self.closed:
                raise RelayError("The Field Tool stopped this copier job.")
            self.pending = pending
            self.answer = None
            self._answered.clear()
            self._ready.set()
        if not self._answered.wait(max(5.0, float(timeout or 8) + 20)):
            raise RelayError("The Field Tool did not return the copier answer.")
        with self._lock:
            answer = self.answer or {}
            self.pending = None
        if answer.get("error"):
            raise RelayError(str(answer.get("error")))
        return answer

    def take(self, wait: float) -> dict[str, Any] | None:
        if not self._ready.wait(wait):
            return None
        with self._lock:
            pending = self.pending
            self._ready.clear()
        return pending

    def finish(self, answer: dict[str, Any]) -> None:
        with self._lock:
            self.answer = answer
            self._answered.set()

    def close(self) -> None:
        with self._lock:
            self.closed = True
            self.answer = {"error": "The Field Tool stopped this copier job."}
            self._answered.set()
            self._ready.set()


def use(relay: JobRelay | None) -> None:
    _LOCAL.relay = relay


def current() -> JobRelay | None:
    return getattr(_LOCAL, "relay", None)


def build_opener(*handlers: Any) -> Any:
    relay = current()
    if relay is None:
        return urllib.request.build_opener(*handlers)
    kept = [
        handler for handler in handlers
        if not isinstance(handler, (urllib.request.HTTPHandler, urllib.request.HTTPSHandler))
    ]
    return urllib.request.build_opener(*kept, relay.handler())


def urlopen(request: urllib.request.Request, timeout: float = 20, context: Any = None) -> Any:
    relay = current()
    if relay is None:
        return urllib.request.urlopen(request, timeout=timeout, context=context)
    return build_opener().open(request, timeout=timeout)


class _RelayHandler(urllib.request.BaseHandler):
    handler_order = 100

    def __init__(self, relay: JobRelay) -> None:
        self.relay = relay

    def http_open(self, request: urllib.request.Request) -> Any:
        return self._open(request)

    def https_open(self, request: urllib.request.Request) -> Any:
        return self._open(request)

    def _open(self, request: urllib.request.Request) -> Any:
        timeout = getattr(request, "timeout", None) or 8
        answer = self.relay.exchange(request, float(timeout))
        status = int(answer.get("status") or 0)
        raw_headers = answer.get("headers") if isinstance(answer.get("headers"), dict) else {}
        message = Message()
        for key, value in raw_headers.items():
            if isinstance(value, list):
                for item in value:
                    message[str(key)] = str(item)
            else:
                message[str(key)] = str(value)
        body = answer.get("body") or b""
        if isinstance(body, str):
            body = body.encode("utf-8")
        response = _RelayResponse(_Body(body), message, str(answer.get("url") or request.full_url), status, str(answer.get("reason") or ""))
        if status == 200:
            return response
        return self.parent.error("http", request, response, status, response.msg, message)


class _RelayResponse:
    def __init__(self, body: "_Body", headers: Message, url: str, status: int, reason: str) -> None:
        self._body = body
        self.headers = headers
        self._url = url
        self.status = status
        self.code = status
        self.msg = reason
        self.reason = reason

    def read(self, size: int = -1) -> bytes:
        return self._body.read(size)

    def geturl(self) -> str:
        return self._url

    def info(self) -> Message:
        return self.headers

    def close(self) -> None:
        self._body.close()

    def __enter__(self) -> "_RelayResponse":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()


class _Body:
    def __init__(self, data: bytes) -> None:
        self._data = data

    def read(self, size: int = -1) -> bytes:
        if size is None or size < 0:
            data, self._data = self._data, b""
            return data
        data, self._data = self._data[:size], self._data[size:]
        return data

    def close(self) -> None:
        return None
