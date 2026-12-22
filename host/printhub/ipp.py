"""
Minimal, dependency-free IPP (Internet Printing Protocol) client.

TrakoRi uses IPP to talk *directly* to printers, independent of CUPS, so it can:
  * identify a printer by a permanent ID (printer-uuid) instead of its IP address
  * read make/model, status, error reasons and toner levels
  * decide whether a printer supports driverless printing

Spec references: RFC 8010 (encoding), RFC 8011 (semantics), PWG 5100.14 (IPP Everywhere).
"""
from __future__ import annotations

import http.client
import itertools
import ssl
import struct
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

# ---- Operation IDs ---------------------------------------------------------
OP_PRINT_JOB = 0x0002
OP_CANCEL_JOB = 0x0008
OP_GET_JOBS = 0x000A
OP_GET_PRINTER_ATTRIBUTES = 0x000B
OP_HOLD_JOB = 0x000C
OP_RELEASE_JOB = 0x000D
OP_SET_JOB_ATTRIBUTES = 0x0014

# ---- Delimiter tags ---------------------------------------------------------
TAG_OPERATION = 0x01
TAG_JOB = 0x02
TAG_END = 0x03
TAG_PRINTER = 0x04
TAG_UNSUPPORTED_GROUP = 0x05

# ---- Value tags -------------------------------------------------------------
VT_UNSUPPORTED = 0x10
VT_UNKNOWN = 0x12
VT_NO_VALUE = 0x13
VT_INTEGER = 0x21
VT_BOOLEAN = 0x22
VT_ENUM = 0x23
VT_OCTET = 0x30
VT_DATETIME = 0x31
VT_RESOLUTION = 0x32
VT_RANGE = 0x33
VT_BEG_COLLECTION = 0x34
VT_TEXT_LANG = 0x35
VT_NAME_LANG = 0x36
VT_END_COLLECTION = 0x37
VT_TEXT = 0x41
VT_NAME = 0x42
VT_KEYWORD = 0x44
VT_URI = 0x45
VT_CHARSET = 0x47
VT_LANGUAGE = 0x48
VT_MIME = 0x49
VT_MEMBER_NAME = 0x4A

GROUP_NAMES = {
    TAG_OPERATION: "operation",
    TAG_JOB: "job",
    TAG_PRINTER: "printer",
    TAG_UNSUPPORTED_GROUP: "unsupported",
}

PRINTER_STATES = {3: "idle", 4: "processing", 5: "stopped"}
JOB_STATES = {
    3: "Waiting",
    4: "Held",
    5: "Printing",
    6: "Stopped",
    7: "Canceled",
    8: "Aborted",
    9: "Printed",
}

# Paths printers commonly answer IPP on. mDNS TXT records ("rp=") give the exact
# one when available; otherwise we try these in order.
COMMON_PATHS = ["ipp/print", "ipp", "printer", "ipp/printer", ""]

STATUS_ATTRS = [
    "printer-make-and-model", "printer-uuid", "printer-name", "printer-info",
    "printer-location", "printer-state", "printer-state-reasons",
    "printer-state-message", "printer-is-accepting-jobs", "queued-job-count",
    "marker-names", "marker-levels", "marker-colors", "marker-types",
    "marker-high-levels", "marker-low-levels",
    "document-format-supported", "ipp-versions-supported", "printer-device-id",
    "printer-impressions-completed",
    "printer-more-info", "color-supported", "sides-supported",
    "finishings-supported", "urf-supported", "printer-firmware-string-version",
]

_request_ids = itertools.count(1)


class IPPError(Exception):
    def __init__(self, message: str, code: int = 0) -> None:
        super().__init__(message)
        self.code = code


_JOB_REFUSED = "The copier only lets its admin change this job. Use the copier's panel."


@dataclass
class IPPResponse:
    version: tuple[int, int]
    status_code: int
    request_id: int
    groups: list[tuple[str, dict[str, Any]]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        # 0x0000-0x00FF are "successful-*" status codes
        return self.status_code < 0x0100

    def group(self, name: str) -> dict[str, Any]:
        """Merged attributes of every group with this name."""
        merged: dict[str, Any] = {}
        for gname, attrs in self.groups:
            if gname == name:
                merged.update(attrs)
        return merged

    def groups_named(self, name: str) -> list[dict[str, Any]]:
        return [a for g, a in self.groups if g == name]


# ---------------------------------------------------------------------------
# Encoding
# ---------------------------------------------------------------------------
def _enc_value(tag: int, value: Any) -> bytes:
    if tag in (VT_INTEGER, VT_ENUM):
        return struct.pack(">i", int(value))
    if tag == VT_BOOLEAN:
        return b"\x01" if value else b"\x00"
    if tag in (VT_NO_VALUE, VT_UNKNOWN, VT_UNSUPPORTED):
        return b""
    if isinstance(value, bytes):
        return value
    return str(value).encode("utf-8")


def encode_attr(tag: int, name: str, values: Any) -> bytes:
    if not isinstance(values, (list, tuple)):
        values = [values]
    out = bytearray()
    for i, v in enumerate(values):
        nm = name.encode("utf-8") if i == 0 else b""
        val = _enc_value(tag, v)
        out += struct.pack(">BH", tag, len(nm)) + nm + struct.pack(">H", len(val)) + val
    return bytes(out)


def build_request(operation: int, printer_uri: str, extra_op_attrs: list[tuple[int, str, Any]] | None = None,
                  job_attrs: list[tuple[int, str, Any]] | None = None,
                  request_id: int | None = None) -> bytes:
    rid = request_id if request_id is not None else next(_request_ids)
    out = bytearray(struct.pack(">BBHI", 2, 0, operation, rid))
    out.append(TAG_OPERATION)
    out += encode_attr(VT_CHARSET, "attributes-charset", "utf-8")
    out += encode_attr(VT_LANGUAGE, "attributes-natural-language", "en")
    out += encode_attr(VT_URI, "printer-uri", printer_uri)
    for tag, name, val in extra_op_attrs or []:
        out += encode_attr(tag, name, val)
    if job_attrs:
        out.append(TAG_JOB)
        for tag, name, val in job_attrs:
            out += encode_attr(tag, name, val)
    out.append(TAG_END)
    return bytes(out)


# ---------------------------------------------------------------------------
# Decoding
# ---------------------------------------------------------------------------
def _dec_value(tag: int, raw: bytes) -> Any:
    if tag in (VT_INTEGER, VT_ENUM) and len(raw) == 4:
        return struct.unpack(">i", raw)[0]
    if tag == VT_BOOLEAN and len(raw) == 1:
        return raw != b"\x00"
    if tag == VT_RANGE and len(raw) == 8:
        return struct.unpack(">ii", raw)
    if tag == VT_RESOLUTION and len(raw) == 9:
        x, y, unit = struct.unpack(">iiB", raw)
        return (x, y, "dpi" if unit == 3 else "dpcm")
    if tag in (VT_TEXT_LANG, VT_NAME_LANG) and len(raw) >= 4:
        llen = struct.unpack(">H", raw[:2])[0]
        tlen = struct.unpack(">H", raw[2 + llen:4 + llen])[0]
        return raw[4 + llen:4 + llen + tlen].decode("utf-8", "replace")
    if tag in (VT_NO_VALUE, VT_UNKNOWN, VT_UNSUPPORTED):
        return None
    if tag in (VT_OCTET, VT_DATETIME):
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            return raw
    if 0x40 <= tag <= 0x5F:
        return raw.decode("utf-8", "replace")
    return raw


class _Reader:
    def __init__(self, data: bytes):
        self.d = data
        self.i = 0

    def take(self, n: int) -> bytes:
        if self.i + n > len(self.d):
            raise IPPError("Truncated IPP response")
        chunk = self.d[self.i:self.i + n]
        self.i += n
        return chunk

    def u8(self) -> int:
        return self.take(1)[0]

    def u16(self) -> int:
        return struct.unpack(">H", self.take(2))[0]

    def peek(self) -> int:
        if self.i >= len(self.d):
            raise IPPError("Truncated IPP response")
        return self.d[self.i]

    def attr_header(self) -> tuple[int, str, bytes]:
        tag = self.u8()
        name = self.take(self.u16()).decode("utf-8", "replace")
        raw = self.take(self.u16())
        return tag, name, raw


def _read_collection(r: _Reader) -> dict[str, Any]:
    coll: dict[str, Any] = {}
    member: str | None = None
    while True:
        tag, _name, raw = r.attr_header()
        if tag == VT_END_COLLECTION:
            return coll
        if tag == VT_MEMBER_NAME:
            member = raw.decode("utf-8", "replace")
            continue
        val = _read_collection(r) if tag == VT_BEG_COLLECTION else _dec_value(tag, raw)
        if member is None:
            continue
        if member in coll:  # additional value of the same member
            if not isinstance(coll[member], list):
                coll[member] = [coll[member]]
            coll[member].append(val)
        else:
            coll[member] = val


def parse_response(data: bytes) -> IPPResponse:
    r = _Reader(data)
    major, minor, status, rid = struct.unpack(">BBHI", r.take(8))
    resp = IPPResponse((major, minor), status, rid)
    current: dict[str, Any] | None = None
    last_name: str | None = None
    while r.i < len(data):
        tag = r.peek()
        if tag <= 0x0F:  # delimiter
            r.u8()
            if tag == TAG_END:
                break
            current = {}
            resp.groups.append((GROUP_NAMES.get(tag, f"group-{tag}"), current))
            last_name = None
            continue
        vtag, name, raw = r.attr_header()
        value = _read_collection(r) if vtag == VT_BEG_COLLECTION else _dec_value(vtag, raw)
        if current is None:
            raise IPPError("Attribute outside of a group")
        if name:
            last_name = name
            current[name] = [value]
        elif last_name is not None:  # additional value (empty name)
            current[last_name].append(value)
    # Collapse single-element lists for convenience, except known multi-valued attrs.
    for _g, attrs in resp.groups:
        for k, v in list(attrs.items()):
            if isinstance(v, list) and len(v) == 1 and k not in MULTI_VALUED:
                attrs[k] = v[0]
    return resp


MULTI_VALUED = {
    "printer-state-reasons", "marker-names", "marker-levels", "marker-colors",
    "marker-types", "marker-high-levels", "marker-low-levels",
    "document-format-supported", "ipp-versions-supported", "sides-supported",
    "finishings-supported", "urf-supported", "job-state-reasons",
    "operations-supported",
}


# ---------------------------------------------------------------------------
# Transport
# ---------------------------------------------------------------------------
def _redirect_target(host: str, location: str) -> tuple[int, str, bool] | None:
    """Follow one redirect that stays on this copier. A different host is ignored."""
    parsed = urlparse(location)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return None
    if parsed.username or parsed.password or parsed.hostname.lower() != host.lower():
        return None
    tls = parsed.scheme == "https"
    port = parsed.port or (443 if tls else 80)
    return port, parsed.path.lstrip("/"), tls


def post(host: str, port: int, path: str, body: bytes, tls: bool = False, timeout: float = 5.0,
         _again: bool = True) -> IPPResponse:
    path = "/" + path.lstrip("/")
    if tls:
        ctx = ssl.create_default_context()
        # Printers ship self-signed certificates; we only use TLS for privacy on the LAN.
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        conn: http.client.HTTPConnection = http.client.HTTPSConnection(host, port, timeout=timeout, context=ctx)
    else:
        conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.request("POST", path, body=body, headers={
            "Content-Type": "application/ipp",
            "Content-Length": str(len(body)),
        })
        resp = conn.getresponse()
        if resp.status in {301, 302, 307, 308} and _again:
            target = _redirect_target(host, resp.getheader("Location") or "")
            resp.read()
            if target:
                nxt_port, nxt_path, nxt_tls = target
                return post(host, nxt_port, nxt_path, body, tls=nxt_tls, timeout=timeout, _again=False)
            raise IPPError(f"HTTP {resp.status} from {host}:{port}{path}")
        data = resp.read()
        if resp.status != 200:
            raise IPPError(f"HTTP {resp.status} from {host}:{port}{path}")
        return parse_response(data)
    finally:
        conn.close()


def printer_uri(host: str, port: int, path: str, tls: bool = False) -> str:
    scheme = "ipps" if tls else "ipp"
    hostpart = f"[{host}]" if ":" in host else host
    portpart = "" if port == 631 else f":{port}"
    return f"{scheme}://{hostpart}{portpart}/{path.lstrip('/')}"


def get_printer_attributes(host: str, port: int = 631, path: str = "ipp/print", tls: bool = False,
                           attrs: list[str] | None = None, timeout: float = 5.0) -> dict[str, Any]:
    body = build_request(
        OP_GET_PRINTER_ATTRIBUTES,
        printer_uri(host, port, path, tls),
        [
            (VT_NAME, "requesting-user-name", "printhub"),
            (VT_KEYWORD, "requested-attributes", attrs or STATUS_ATTRS),
        ],
    )
    resp = post(host, port, path, body, tls=tls, timeout=timeout)
    if not resp.ok:
        raise IPPError(f"IPP status 0x{resp.status_code:04x}")
    return resp.group("printer")


def find_ipp_path(host: str, port: int = 631, hint: str | None = None, tls: bool = False,
                  timeout: float = 3.0) -> tuple[str, dict[str, Any]] | None:
    """Try the hinted path then common ones; return (path, attributes) for the first that answers."""
    candidates = ([hint] if hint is not None else []) + [p for p in COMMON_PATHS if p != hint]
    for path in candidates:
        try:
            return path, get_printer_attributes(host, port, path, tls=tls, timeout=timeout)
        except (OSError, IPPError, http.client.HTTPException):
            continue
    return None


def _ipp_clock(value: Any) -> str:
    """Turn an IPP dateTime into the same 12-hour stamp used on the other pages."""
    raw = value if isinstance(value, (bytes, bytearray)) else b""
    if len(raw) < 8:
        return ""
    year = int.from_bytes(raw[0:2], "big")
    month, day, hour, minute = raw[2], raw[3], raw[4], raw[5]
    try:
        from datetime import datetime
        stamp = datetime(year, month, day, hour, minute)
    except (TypeError, ValueError):
        return ""
    clock = hour % 12 or 12
    return f"{stamp.strftime('%b %d')}, {clock}:{minute:02d} {'AM' if hour < 12 else 'PM'}"


def list_jobs(host: str, port: int = 631, path: str = "ipp/print", tls: bool = False,
              timeout: float = 4.0, which: str = "not-completed", limit: int = 0) -> list[dict[str, Any]]:
    """Jobs on the copier. which is not-completed, completed, or all."""
    if which not in {"not-completed", "completed", "all"}:
        which = "not-completed"
    operation = [
        (VT_NAME, "requesting-user-name", "printhub"),
        (VT_KEYWORD, "which-jobs", which),
        (VT_KEYWORD, "requested-attributes", [
            "job-id", "job-name", "job-originating-user-name",
            "job-state", "job-state-reasons", "job-priority",
            "date-time-at-completed", "date-time-at-creation",
        ]),
    ]
    if limit > 0:
        operation.append((VT_INTEGER, "limit", int(limit)))
    body = build_request(
        OP_GET_JOBS,
        printer_uri(host, port, path, tls),
        operation,
    )
    resp = post(host, port, path, body, tls=tls, timeout=timeout)
    if not resp.ok:
        raise IPPError(f"IPP status 0x{resp.status_code:04x}")
    jobs: list[dict[str, Any]] = []
    for attrs in resp.groups_named("job"):
        if "job-id" not in attrs:
            continue
        reasons = attrs.get("job-state-reasons") or []
        if isinstance(reasons, str):
            reasons = [reasons]
        jobs.append({
            "id": int(attrs["job-id"]),
            "document": attrs.get("job-name") or "Document",
            "user": attrs.get("job-originating-user-name") or "Unknown",
            "status": JOB_STATES.get(attrs.get("job-state"), "Waiting"),
            "held": attrs.get("job-state") in (4, 6),
            "priority": int(attrs.get("job-priority") or 1),
            "detail": _job_detail(reasons),
            "when": _ipp_clock(attrs.get("date-time-at-completed")) or _ipp_clock(attrs.get("date-time-at-creation")),
        })
    return jobs


def supported_job_actions(values: Any) -> dict[str, bool]:
    """Which job buttons this copier listed in operations-supported."""
    if values is None:
        raw: list[Any] = []
    elif isinstance(values, (list, tuple, set)):
        raw = list(values)
    else:
        raw = [values]
    codes: set[int] = set()
    for item in raw:
        try:
            codes.add(int(item))
        except (TypeError, ValueError):
            continue
    return {
        "cancel": OP_CANCEL_JOB in codes,
        "pause": OP_HOLD_JOB in codes,
        "resume": OP_RELEASE_JOB in codes,
        "priority": OP_SET_JOB_ATTRIBUTES in codes,
    }


def printer_job_actions(host: str, path: str, port: int = 631, timeout: float = 2.0, tls: bool = False) -> dict[str, bool]:
    attrs = get_printer_attributes(host, port, path, tls=tls, attrs=["operations-supported"], timeout=timeout)
    return supported_job_actions(attrs.get("operations-supported"))


def _job_op(operation: int, host: str, job_id: int, path: str, port: int = 631,
            job_attrs: list[tuple[int, str, Any]] | None = None, timeout: float = 8.0) -> None:
    body = build_request(
        operation,
        printer_uri(host, port, path),
        [
            (VT_NAME, "requesting-user-name", "printhub"),
            (VT_INTEGER, "job-id", int(job_id)),
        ],
        job_attrs,
    )
    resp = post(host, port, path, body, timeout=timeout)
    if not resp.ok:
        raise IPPError(_JOB_REFUSED, code=resp.status_code)


def cancel_job(host: str, job_id: int, path: str, port: int = 631) -> None:
    _job_op(OP_CANCEL_JOB, host, job_id, path, port)


def hold_job(host: str, job_id: int, path: str, port: int = 631) -> None:
    _job_op(OP_HOLD_JOB, host, job_id, path, port)


def release_job(host: str, job_id: int, path: str, port: int = 631) -> None:
    _job_op(OP_RELEASE_JOB, host, job_id, path, port)


def set_job_priority(host: str, job_id: int, priority: int, path: str, port: int = 631) -> None:
    level = max(1, min(100, int(priority)))
    _job_op(
        OP_SET_JOB_ATTRIBUTES, host, job_id, path, port,
        job_attrs=[(VT_INTEGER, "job-priority", level)],
    )


def _job_detail(reasons: list[Any]) -> str:
    known = {
        "job-incoming": "Receiving",
        "job-printing": "Printing",
        "printer-stopped": "Copier stopped",
        "job-hold-until-specified": "Held",
        "processing-to-stop-point": "Stopping",
    }
    labels = []
    for reason in reasons:
        text = str(reason or "")
        if not text or text == "none":
            continue
        if "toner-empty" in text:
            labels.append("Out of toner")
        elif "toner-low" in text:
            labels.append("Toner low")
        elif "paper-jam" in text:
            labels.append("Paper jam")
        elif "media-empty" in text or "paper-empty" in text:
            labels.append("Out of paper")
        elif text in known:
            labels.append(known[text])
        else:
            labels.append(text.replace("-", " "))
    return ", ".join(dict.fromkeys(labels))


def print_job(host: str, port: int, path: str, document: bytes, document_format: str = "application/pdf",
              job_name: str = "TrakoRi test page", tls: bool = False, timeout: float = 30.0) -> IPPResponse:
    body = build_request(
        OP_PRINT_JOB,
        printer_uri(host, port, path, tls),
        [
            (VT_NAME, "requesting-user-name", "printhub"),
            (VT_NAME, "job-name", job_name),
            (VT_MIME, "document-format", document_format),
        ],
    ) + document
    return post(host, port, path, body, tls=tls, timeout=timeout)


# ---------------------------------------------------------------------------
# Interpretation helpers
# ---------------------------------------------------------------------------
def uuid_of(attrs: dict[str, Any]) -> str | None:
    u = attrs.get("printer-uuid")
    if isinstance(u, str) and u:
        return u.lower().removeprefix("urn:uuid:")
    return None


def is_driverless(attrs: dict[str, Any]) -> bool:
    """IPP Everywhere / AirPrint capable: IPP 2.0 and a driverless raster or PDF format."""
    versions = attrs.get("ipp-versions-supported") or []
    formats = attrs.get("document-format-supported") or []
    has_v2 = any(str(v).startswith("2.") for v in versions)
    has_fmt = any(f in formats for f in ("image/pwg-raster", "image/urf", "application/pdf"))
    return bool(has_fmt and (has_v2 or "image/urf" in formats))


def page_count(attrs: dict[str, Any]) -> int | None:
    """Lifetime page count, when the copier reports one. None if the field is missing."""
    value = attrs.get("printer-impressions-completed")
    if isinstance(value, int) and value >= 0:
        return value
    return None


def supplies(attrs: dict[str, Any]) -> list[dict[str, Any]]:
    names = attrs.get("marker-names") or []
    levels = attrs.get("marker-levels") or []
    colors = attrs.get("marker-colors") or []
    types = attrs.get("marker-types") or []
    out = []
    for i, name in enumerate(names):
        level = levels[i] if i < len(levels) else -1
        out.append({
            "name": name,
            "level": level if isinstance(level, int) and level >= 0 else None,  # -1/-2/-3 mean unknown
            "color": colors[i] if i < len(colors) else None,
            "type": types[i] if i < len(types) else None,
        })
    return out


def state_summary(attrs: dict[str, Any]) -> dict[str, Any]:
    reasons = [r for r in (attrs.get("printer-state-reasons") or []) if r and r != "none"]
    return {
        "state": PRINTER_STATES.get(attrs.get("printer-state"), "unknown"),
        "reasons": reasons,
        "message": attrs.get("printer-state-message") or "",
        "accepting": attrs.get("printer-is-accepting-jobs", True),
    }
