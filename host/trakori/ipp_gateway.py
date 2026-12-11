"""A small IPP listener so AirPrint clients can see the shared Windows queue.

Binding port 631 needs an administrator. When the port is taken, advertisement
still runs and the admin page shows that the gateway did not start.
"""
from __future__ import annotations

import logging
import struct
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from printhub.ipp import (TAG_END, TAG_OPERATION, TAG_PRINTER, VT_BOOLEAN, VT_CHARSET, VT_ENUM,
                          VT_KEYWORD, VT_LANGUAGE, VT_MIME, VT_NAME, VT_TEXT, VT_URI, encode_attr,
                          parse_response)

log = logging.getLogger("trakori.ipp")

OP_GET_PRINTER_ATTRIBUTES = 0x000B
OP_PRINT_JOB = 0x0002
OP_VALIDATE_JOB = 0x0004
_MAX_IPP_BYTES = 64 * 1024
_CLIENT_ERROR_NOT_POSSIBLE = 0x0404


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


def _response(status: int, request_id: int, printer_attrs: list[tuple[int, str, Any]]) -> bytes:
    out = bytearray(struct.pack(">BBHI", 2, 0, status, request_id))
    out.append(TAG_OPERATION)
    out += encode_attr(VT_CHARSET, "attributes-charset", "utf-8")
    out += encode_attr(VT_LANGUAGE, "attributes-natural-language", "en")
    if printer_attrs:
        out.append(TAG_PRINTER)
        for tag, name, value in printer_attrs:
            out += encode_attr(tag, name, value)
    out.append(TAG_END)
    return bytes(out)


class Gateway:
    def __init__(self, spool_dir: Path, lookup) -> None:  # noqa: ANN001
        self.spool_dir = spool_dir
        self.lookup = lookup
        self.httpd: ThreadingHTTPServer | None = None
        self.error = ""

    def _office(self) -> str:
        from .config import host_name
        return host_name()

    def start(self) -> bool:
        gateway = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    length = -1
                if length < 0 or length > _MAX_IPP_BYTES:
                    self.send_error(413)
                    self.close_connection = True
                    return
                body = self.rfile.read(length) if length else b""
                try:
                    parsed = parse_response(body)
                except Exception:
                    self.send_error(400)
                    return
                share = self.path.strip("/").split("/")[-1]
                printer = gateway.lookup(share)
                if printer is None:
                    payload = _response(0x0400, parsed.request_id, [])
                elif parsed.status == OP_PRINT_JOB:
                    # AirPrint can see the queue. A job is not saved here: this port has no
                    # password, and the file was never handed to the Windows queue.
                    payload = _response(_CLIENT_ERROR_NOT_POSSIBLE, parsed.request_id, [])
                else:
                    payload = gateway._attributes(parsed.request_id, printer)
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

    def _attributes(self, request_id: int, printer: dict[str, Any]) -> bytes:
        share = printer["shared_name"]
        return _response(0, request_id, [
            (VT_URI, "printer-uri-supported", f"ipp://{self._office()}:631/printers/{share}"),
            (VT_NAME, "printer-name", share),
            (VT_TEXT, "printer-make-and-model", f"{printer['brand']} {printer['model']}"),
            (VT_ENUM, "printer-state", 3),
            (VT_BOOLEAN, "printer-is-accepting-jobs", False),
            (VT_KEYWORD, "ipp-versions-supported", ["1.1", "2.0"]),
            (VT_MIME, "document-format-supported", ["application/pdf", "image/urf", "image/jpeg"]),
            (VT_KEYWORD, "urf-supported", "V1.4,CP1,W8,SRGB24,RS600"),
            *_golden_attributes(printer),
        ])

