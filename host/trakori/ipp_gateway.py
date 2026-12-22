"""A small IPP listener so a phone or Mac can print to a shared Windows queue.

A job is handed to that queue. Binding port 631 needs an administrator. When the
port is taken, advertisement still runs and the admin page shows that the gateway
did not start.
"""
from __future__ import annotations

import logging
import struct
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from printhub.ipp import (TAG_END, TAG_JOB, TAG_OPERATION, TAG_PRINTER, VT_BOOLEAN, VT_CHARSET, VT_ENUM,
                          VT_INTEGER, VT_KEYWORD, VT_LANGUAGE, VT_MIME, VT_NAME, VT_TEXT, VT_URI,
                          encode_attr, parse_response)

from .phoneprint import Unsupported, submit, too_large
from .spooler import SpoolerError

log = logging.getLogger("trakori.ipp")

OP_GET_PRINTER_ATTRIBUTES = 0x000B
OP_PRINT_JOB = 0x0002
OP_VALIDATE_JOB = 0x0004
OP_CREATE_JOB = 0x0005
OP_SEND_DOCUMENT = 0x0006


def _golden_attributes(printer: dict[str, Any]) -> list[tuple[int, str, Any]]:
    mode = str(printer.get("default_color_mode") or "")
    duplex = str(printer.get("default_duplex") or "")
    if not mode and not duplex:
        return []
    from .devmode import ipp_defaults
    mapped = ipp_defaults({"color_mode": mode or "COLOR", "duplex": duplex or "DUPLEX_LONG_EDGE"})
    attrs: list[tuple[int, str, Any]] = [
        (VT_KEYWORD, "print-color-mode-default", mapped["print-color-mode-default"]),
        (VT_KEYWORD, "sides-default", mapped["sides-default"]),
    ]
    finishers = [str(item).lower() for item in printer.get("finisher_capabilities") or []]
    if any("staple" in item or "booklet" in item for item in finishers):
        attrs.append((VT_ENUM, "finishings-default", 4))
    elif any("punch" in item for item in finishers):
        attrs.append((VT_ENUM, "finishings-default", 5))
    return attrs


def _response(
    status: int,
    request_id: int,
    printer_attrs: list[tuple[int, str, Any]],
    job_attrs: list[tuple[int, str, Any]] | None = None,
) -> bytes:
    out = bytearray(struct.pack(">BBHI", 2, 0, status, request_id))
    out.append(TAG_OPERATION)
    out += encode_attr(VT_CHARSET, "attributes-charset", "utf-8")
    out += encode_attr(VT_LANGUAGE, "attributes-natural-language", "en")
    if printer_attrs:
        out.append(TAG_PRINTER)
        for tag, name, value in printer_attrs:
            out += encode_attr(tag, name, value)
    if job_attrs:
        out.append(TAG_JOB)
        for tag, name, value in job_attrs:
            out += encode_attr(tag, name, value)
    out.append(TAG_END)
    return bytes(out)


def _document(body: bytes) -> bytes:
    end = body.rfind(bytes([TAG_END]))
    document = body[end + 1:] if end >= 0 else b""
    if document.startswith(b"\r\n"):
        document = document.lstrip(b"\r\n")
    return document


class Gateway:
    def __init__(self, spool_dir: Path, lookup) -> None:  # noqa: ANN001
        self.spool_dir = spool_dir
        self.lookup = lookup
        self.httpd: ThreadingHTTPServer | None = None
        self.error = ""
        self._jobs = 0
        self._open: dict[int, str] = {}

    def _office(self) -> str:
        from .config import host_name
        return host_name()

    def start(self) -> bool:
        gateway = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length") or 0)
                if too_large(length):
                    self.send_error(413)
                    return
                body = self.rfile.read(length) if length else b""
                try:
                    parsed = parse_response(body)
                except Exception:
                    self.send_error(400)
                    return
                share = self.path.strip("/").split("/")[-1]
                printer = gateway.lookup(share)
                try:
                    payload = gateway.reply(parsed.status_code, parsed.request_id, printer, body)
                except Exception:
                    log.exception("A phone job for %s was not printed", share)
                    payload = _response(0x0500, parsed.request_id, [])
                self.send_response(200)
                self.send_header("Content-Type", "application/ipp")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, fmt: str, *args: Any) -> None:
                log.debug(fmt, *args)

        try:
            self.httpd = ThreadingHTTPServer(("0.0.0.0", 631), Handler)
        except OSError as exc:
            self.error = f"IPP gateway did not start: {exc}"
            log.warning(self.error)
            return False
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return True

    def reply(self, operation: int, request_id: int, printer: dict[str, Any] | None, body: bytes) -> bytes:
        """Answer one IPP request. A missing printer is client-error-not-found."""
        if printer is None:
            return _response(0x0406, request_id, [])
        if operation == OP_PRINT_JOB:
            return self._accept_job(request_id, printer, _document(body))
        if operation == OP_CREATE_JOB:
            self._jobs += 1
            job_id = self._jobs
            self._open[job_id] = str(printer.get("shared_name") or "")
            return _response(0, request_id, [], [
                (VT_INTEGER, "job-id", job_id),
                (VT_URI, "job-uri", f"ipp://{self._office()}:631/jobs/{job_id}"),
                (VT_ENUM, "job-state", 3),
            ])
        if operation == OP_SEND_DOCUMENT:
            return self._accept_job(request_id, printer, _document(body))
        if operation in {OP_GET_PRINTER_ATTRIBUTES, OP_VALIDATE_JOB}:
            return self._attributes(request_id, printer)
        return self._attributes(request_id, printer)

    def _attributes(self, request_id: int, printer: dict[str, Any]) -> bytes:
        share = printer["shared_name"]
        return _response(0, request_id, [
            (VT_URI, "printer-uri-supported", f"ipp://{self._office()}:631/printers/{share}"),
            (VT_NAME, "printer-name", share),
            (VT_TEXT, "printer-make-and-model", f"{printer['brand']} {printer['model']}"),
            (VT_ENUM, "printer-state", 3),
            (VT_BOOLEAN, "printer-is-accepting-jobs", True),
            (VT_KEYWORD, "ipp-versions-supported", ["1.1", "2.0"]),
            (VT_ENUM, "operations-supported", [
                OP_PRINT_JOB, OP_VALIDATE_JOB, OP_CREATE_JOB, OP_SEND_DOCUMENT, OP_GET_PRINTER_ATTRIBUTES,
            ]),
            (VT_MIME, "document-format-supported", ["application/pdf", "image/jpeg", "image/urf"]),
            (VT_MIME, "document-format-default", "application/pdf"),
            (VT_KEYWORD, "urf-supported", ["V1.4", "W8", "SRGB24", "RS300-600", "DM1"]),
            (VT_KEYWORD, "compression-supported", "none"),
            (VT_KEYWORD, "pdl-override-supported", "attempted"),
            *_golden_attributes(printer),
        ])

    def _accept_job(self, request_id: int, printer: dict[str, Any], document: bytes) -> bytes:
        share = str(printer.get("shared_name") or "")
        try:
            submit(share, document)
        except Unsupported:
            return _response(0x040A, request_id, [])
        except SpoolerError:
            log.exception("A phone job for %s was not printed", share)
            return _response(0x0500, request_id, [])
        return _response(0, request_id, [], [
            (VT_URI, "job-uri", f"ipp://{self._office()}:631/jobs/{request_id}"),
            (VT_INTEGER, "job-id", request_id & 0x7FFFFFFF),
            (VT_ENUM, "job-state", 5),
        ])
