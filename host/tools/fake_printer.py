#!/usr/bin/env python3
"""
A fake network printer that speaks real IPP. Use it to develop and test TrakoRi
without a copier in the room.

    python3 tools/fake_printer.py --port 8631 --model "Kyocera TASKalfa MZ5001ci"
    python3 tools/fake_printer.py --port 8632 --model "Ricoh IM C4500" --toner 12,40,55,70

Received jobs are saved to ./fake_jobs/<port>/ so you can open the PDFs and see what printed.
Send SIGUSR1 to toggle a paper jam, to test alerts:  kill -USR1 <pid>
"""
from __future__ import annotations

import argparse
import os
import signal
import socket
import struct
import threading
import sys
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from printhub import ipp  # noqa: E402

STATE = {"jam": False}


def make_attrs(args: argparse.Namespace) -> list[tuple[int, str, object]]:
    toner = [int(x) for x in args.toner.split(",")]
    names = ["Black Toner"] if len(toner) == 1 else ["Cyan Toner", "Magenta Toner", "Yellow Toner", "Black Toner"]
    colors = ["#000000"] if len(toner) == 1 else ["#00FFFF", "#FF00FF", "#FFFF00", "#000000"]
    reasons = ["media-jam-error"] if STATE["jam"] else ["none"]
    formats = ["application/pdf", "image/pwg-raster", "image/urf", "application/octet-stream"]
    if args.legacy:
        formats = ["application/postscript", "application/vnd.hp-pcl", "application/octet-stream"]
    return [
        (ipp.VT_TEXT, "printer-make-and-model", args.model),
        (ipp.VT_URI, "printer-uuid", f"urn:uuid:{args.uuid}"),
        (ipp.VT_NAME, "printer-name", args.model.replace(" ", "_")),
        (ipp.VT_TEXT, "printer-info", args.model),
        (ipp.VT_TEXT, "printer-location", ""),
        (ipp.VT_ENUM, "printer-state", 5 if STATE["jam"] else 3),
        (ipp.VT_KEYWORD, "printer-state-reasons", reasons),
        (ipp.VT_TEXT, "printer-state-message", "Paper jam in tray 1" if STATE["jam"] else "Ready"),
        (ipp.VT_BOOLEAN, "printer-is-accepting-jobs", True),
        (ipp.VT_INTEGER, "queued-job-count", 0),
        (ipp.VT_NAME, "marker-names", names),
        (ipp.VT_INTEGER, "marker-levels", toner),
        (ipp.VT_NAME, "marker-colors", colors),
        (ipp.VT_KEYWORD, "marker-types", ["toner"] * len(toner)),
        (ipp.VT_MIME, "document-format-supported", formats),
        (ipp.VT_KEYWORD, "ipp-versions-supported", ["1.1"] if args.legacy else ["1.1", "2.0"]),
        (ipp.VT_BOOLEAN, "color-supported", len(toner) > 1),
        (ipp.VT_KEYWORD, "sides-supported", ["one-sided", "two-sided-long-edge", "two-sided-short-edge"]),
        (ipp.VT_ENUM, "finishings-supported", [3, 4, 5]),  # none, staple, punch
    ] + ([] if args.legacy else everywhere_attrs(len(toner) > 1))


def _res(dpi: int) -> bytes:
    return struct.pack(">iiB", dpi, dpi, 3)


def everywhere_attrs(color: bool) -> list[tuple[int, str, object]]:
    """The capability set a real IPP Everywhere printer reports (enough for CUPS to build a driver)."""
    media = ["na_letter_8.5x11in", "na_legal_8.5x14in", "iso_a4_210x297mm", "na_ledger_11x17in"]
    types = ["black_8", "sgray_8"] + (["srgb_8"] if color else [])
    return [
        (ipp.VT_KEYWORD, "media-supported", media),
        (ipp.VT_KEYWORD, "media-default", "na_letter_8.5x11in"),
        (ipp.VT_KEYWORD, "media-ready", ["na_letter_8.5x11in"]),
        (ipp.VT_KEYWORD, "media-type-supported", ["stationery", "cardstock", "labels"]),
        (ipp.VT_KEYWORD, "media-source-supported", ["auto", "tray-1", "tray-2", "manual"]),
        (ipp.VT_RESOLUTION, "pwg-raster-document-resolution-supported", [_res(300), _res(600)]),
        (ipp.VT_KEYWORD, "pwg-raster-document-type-supported", types),
        (ipp.VT_KEYWORD, "pwg-raster-document-sheet-back", "rotated"),
        (ipp.VT_KEYWORD, "urf-supported", ["V1.4", "CP1", "W8", "RS300-600", "DM1"] + (["SRGB24"] if color else [])),
        (ipp.VT_RESOLUTION, "printer-resolution-supported", [_res(300), _res(600)]),
        (ipp.VT_RESOLUTION, "printer-resolution-default", _res(600)),
        (ipp.VT_KEYWORD, "print-color-mode-supported", ["monochrome"] + (["color", "auto"] if color else [])),
        (ipp.VT_KEYWORD, "print-color-mode-default", "auto" if color else "monochrome"),
        (ipp.VT_ENUM, "print-quality-supported", [3, 4, 5]),
        (ipp.VT_ENUM, "print-quality-default", 4),
        (ipp.VT_KEYWORD, "sides-default", "one-sided"),
        (ipp.VT_KEYWORD, "output-bin-supported", ["face-down"]),
        (ipp.VT_KEYWORD, "output-bin-default", "face-down"),
        (ipp.VT_MIME, "document-format-default", "application/octet-stream"),
        (ipp.VT_KEYWORD, "operations-supported-names", ["Print-Job", "Get-Printer-Attributes"]),
        (ipp.VT_ENUM, "operations-supported", [0x0002, 0x0004, 0x0008, 0x0009, 0x000A, 0x000B]),
        (ipp.VT_URI, "printer-uri-supported", "ipp://localhost/ipp/print"),
        (ipp.VT_KEYWORD, "uri-security-supported", "none"),
        (ipp.VT_KEYWORD, "uri-authentication-supported", "none"),
        (ipp.VT_KEYWORD, "pdl-override-supported", "attempted"),
        (ipp.VT_RANGE, "copies-supported", struct.pack(">ii", 1, 999)),
        (ipp.VT_INTEGER, "copies-default", 1),
    ]


def response(status: int, request_id: int, printer_attrs=None, job_attrs=None) -> bytes:  # noqa: ANN001
    out = bytearray(struct.pack(">BBHI", 2, 0, status, request_id))
    out.append(ipp.TAG_OPERATION)
    out += ipp.encode_attr(ipp.VT_CHARSET, "attributes-charset", "utf-8")
    out += ipp.encode_attr(ipp.VT_LANGUAGE, "attributes-natural-language", "en")
    if printer_attrs:
        out.append(ipp.TAG_PRINTER)
        for tag, name, val in printer_attrs:
            out += ipp.encode_attr(tag, name, val)
    if job_attrs:
        out.append(ipp.TAG_JOB)
        for tag, name, val in job_attrs:
            out += ipp.encode_attr(tag, name, val)
    out.append(ipp.TAG_END)
    return bytes(out)


def split_request(body: bytes) -> tuple[int, int, bytes]:
    """Return (operation, request_id, document_bytes)."""
    _, _, op, rid = struct.unpack(">BBHI", body[:8])
    i = 8
    while i < len(body):
        tag = body[i]
        if tag == ipp.TAG_END:
            return op, rid, body[i + 1:]
        if tag <= 0x0F:
            i += 1
            continue
        nlen = struct.unpack(">H", body[i + 1:i + 3])[0]
        vlen = struct.unpack(">H", body[i + 3 + nlen:i + 5 + nlen])[0]
        i += 5 + nlen + vlen
    return op, rid, b""


class Handler(BaseHTTPRequestHandler):
    args: argparse.Namespace
    jobs = 0

    def log_message(self, fmt, *a):  # noqa: ANN001
        if not self.args.quiet:
            sys.stderr.write(f"[fake {self.args.port}] {fmt % a}\n")

    protocol_version = "HTTP/1.1"

    def _read_body(self) -> bytes:
        if "chunked" in self.headers.get("Transfer-Encoding", "").lower():
            out = bytearray()
            while True:
                size = int(self.rfile.readline().split(b";")[0].strip() or b"0", 16)
                if size == 0:
                    self.rfile.readline()  # trailing CRLF
                    return bytes(out)
                out += self.rfile.read(size)
                self.rfile.readline()
        return self.rfile.read(int(self.headers.get("Content-Length", 0)))

    def do_POST(self):  # noqa: N802
        body = self._read_body()
        try:
            op, rid, doc = split_request(body)
        except Exception:
            self.send_error(400)
            return
        if op == ipp.OP_GET_PRINTER_ATTRIBUTES:
            data = response(0, rid, printer_attrs=make_attrs(self.args))
        elif op == ipp.OP_PRINT_JOB and self.args.ipp_print_broken:
            # Like some real copiers: status over IPP works, but IPP printing is refused.
            data = response(0x0500, rid)  # server-error-internal-error
        elif op == ipp.OP_PRINT_JOB:
            Handler.jobs += 1
            outdir = Path("fake_jobs") / str(self.args.port)
            outdir.mkdir(parents=True, exist_ok=True)
            ext = ".pdf" if doc.startswith(b"%PDF") else ".bin"
            (outdir / f"job-{int(time.time())}-{Handler.jobs}{ext}").write_bytes(doc)
            data = response(0, rid, job_attrs=[(ipp.VT_INTEGER, "job-id", Handler.jobs),
                                               (ipp.VT_ENUM, "job-state", 9)])
        elif op in (0x0004, 0x0008):  # Validate-Job, Cancel-Job
            data = response(0, rid)
        elif op == 0x0009:  # Get-Job-Attributes: report every job as completed
            data = response(0, rid, job_attrs=[(ipp.VT_INTEGER, "job-id", Handler.jobs),
                                               (ipp.VT_ENUM, "job-state", 9),
                                               (ipp.VT_KEYWORD, "job-state-reasons", "job-completed-successfully")])
        elif op == ipp.OP_GET_JOBS:
            data = response(0, rid)
        else:
            data = response(0x0501, rid)  # server-error-operation-not-supported
        self.send_response(200)
        self.send_header("Content-Type", "application/ipp")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def serve_raw(args: argparse.Namespace) -> None:
    """Raw TCP/IP printing: the client connects, sends the whole job, and closes."""
    srv = socket.create_server((args.host, args.raw_port), reuse_port=False)
    n = 0
    while True:
        conn, _ = srv.accept()
        with conn:
            chunks = []
            while data := conn.recv(65536):
                chunks.append(data)
        if chunks:
            n += 1
            outdir = Path("fake_jobs") / f"{args.port}-raw{args.raw_port}"
            outdir.mkdir(parents=True, exist_ok=True)
            (outdir / f"job-{int(time.time())}-{n}.prn").write_bytes(b"".join(chunks))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8631)
    ap.add_argument("--model", default="Kyocera TASKalfa MZ5001ci")
    ap.add_argument("--uuid", default=None, help="Stable device identity. Reuse it to simulate an IP change.")
    ap.add_argument("--toner", default="80,65,72,45", help="One value (mono) or four (C,M,Y,K)")
    ap.add_argument("--legacy", action="store_true", help="Pretend to be an older, non-driverless device")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--raw-port", type=int, default=None,
                    help="Also accept raw TCP/IP (JetDirect-style) jobs on this port, e.g. 9100")
    ap.add_argument("--ipp-print-broken", action="store_true",
                    help="Answer IPP status queries but refuse IPP print jobs")
    args = ap.parse_args()
    args.uuid = args.uuid or str(uuid.uuid5(uuid.NAMESPACE_URL, f"fake-printer-{args.model}"))

    def toggle_jam(*_):  # noqa: ANN002
        STATE["jam"] = not STATE["jam"]
        print(f"[fake {args.port}] paper jam {'ON' if STATE['jam'] else 'cleared'}", flush=True)

    if hasattr(signal, "SIGUSR1"):
        signal.signal(signal.SIGUSR1, toggle_jam)
    Handler.args = args
    if args.raw_port:
        threading.Thread(target=serve_raw, args=(args,), daemon=True).start()
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    raw = f", raw TCP/IP on port {args.raw_port}" if args.raw_port else ""
    print(f"Fake printer '{args.model}' (uuid {args.uuid}) on ipp://{args.host}:{args.port}/ipp/print{raw}, "
          f"pid {os.getpid()}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
