"""
Minimal SNMP v2c GET client (no dependencies).

Used as a secondary identity source: serial numbers and model strings from the
standard Printer MIB (RFC 3805) and Host Resources MIB, which almost every
office printer and copier exposes with the default "public" community.
"""
from __future__ import annotations

import random
import socket
from typing import Any

OIDS = {
    "sys_descr": "1.3.6.1.2.1.1.1.0",
    "sys_name": "1.3.6.1.2.1.1.5.0",
    "device_descr": "1.3.6.1.2.1.25.3.2.1.3.1",       # hrDeviceDescr.1
    "printer_name": "1.3.6.1.2.1.43.5.1.1.16.1",       # prtGeneralPrinterName.1
    "serial": "1.3.6.1.2.1.43.5.1.1.17.1",             # prtGeneralSerialNumber.1
    "page_count": "1.3.6.1.2.1.43.10.2.1.4.1.1",       # prtMarkerLifeCount.1.1
}


# ---- BER encoding -----------------------------------------------------------
def _len(n: int) -> bytes:
    if n < 0x80:
        return bytes([n])
    b = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(b)]) + b


def _tlv(tag: int, value: bytes) -> bytes:
    return bytes([tag]) + _len(len(value)) + value


def _int(v: int) -> bytes:
    length = max(1, (v.bit_length() + 8) // 8)
    return _tlv(0x02, v.to_bytes(length, "big", signed=True))


def _oid(oid: str) -> bytes:
    parts = [int(p) for p in oid.split(".")]
    out = bytearray([40 * parts[0] + parts[1]])
    for p in parts[2:]:
        chunk = [p & 0x7F]
        p >>= 7
        while p:
            chunk.append(0x80 | (p & 0x7F))
            p >>= 7
        out += bytes(reversed(chunk))
    return _tlv(0x06, bytes(out))


def build_get(oids: list[str], community: str = "public", request_id: int | None = None) -> bytes:
    rid = request_id if request_id is not None else random.randint(1, 0x7FFFFFFF)
    varbinds = b"".join(_tlv(0x30, _oid(o) + b"\x05\x00") for o in oids)
    pdu = _tlv(0xA0, _int(rid) + _int(0) + _int(0) + _tlv(0x30, varbinds))
    return _tlv(0x30, _int(1) + _tlv(0x04, community.encode()) + pdu)  # version 1 == v2c


# ---- BER decoding -----------------------------------------------------------
def _read_tlv(data: bytes, i: int) -> tuple[int, bytes, int]:
    tag = data[i]
    i += 1
    length = data[i]
    i += 1
    if length & 0x80:
        n = length & 0x7F
        length = int.from_bytes(data[i:i + n], "big")
        i += n
    return tag, data[i:i + length], i + length


def _decode_oid(raw: bytes) -> str:
    parts = [raw[0] // 40, raw[0] % 40]
    v = 0
    for b in raw[1:]:
        v = (v << 7) | (b & 0x7F)
        if not b & 0x80:
            parts.append(v)
            v = 0
    return ".".join(map(str, parts))


def _decode_value(tag: int, raw: bytes) -> Any:
    if tag in (0x02, 0x41, 0x42, 0x43, 0x46):  # INTEGER, Counter32, Gauge32, TimeTicks, Counter64
        return int.from_bytes(raw, "big", signed=(tag == 0x02))
    if tag == 0x04:
        txt = raw.rstrip(b"\x00")
        try:
            return txt.decode("utf-8").strip()
        except UnicodeDecodeError:
            return raw.hex(":")
    if tag == 0x06:
        return _decode_oid(raw)
    if tag == 0x40 and len(raw) == 4:
        return ".".join(map(str, raw))
    return None  # NULL, noSuchObject (0x80), noSuchInstance (0x81), endOfMibView (0x82)


def parse_response(data: bytes) -> dict[str, Any]:
    _, msg, _ = _read_tlv(data, 0)
    i = 0
    _, _ver, i = _read_tlv(msg, i)
    _, _comm, i = _read_tlv(msg, i)
    pdu_tag, pdu, _ = _read_tlv(msg, i)
    if pdu_tag != 0xA2:
        raise ValueError("Not an SNMP response")
    j = 0
    _, _rid, j = _read_tlv(pdu, j)
    _, err, j = _read_tlv(pdu, j)
    _, _eidx, j = _read_tlv(pdu, j)
    _, vbl, _ = _read_tlv(pdu, j)
    result: dict[str, Any] = {}
    k = 0
    while k < len(vbl):
        _, vb, k = _read_tlv(vbl, k)
        _, oid_raw, m = _read_tlv(vb, 0)
        vtag, vraw, _ = _read_tlv(vb, m)
        result[_decode_oid(oid_raw)] = _decode_value(vtag, vraw)
    if int.from_bytes(err, "big") != 0 and not result:
        raise ValueError(f"SNMP error status {int.from_bytes(err, 'big')}")
    return result


def get_next(host: str, oid: str, community: str = "public", port: int = 161,
             timeout: float = 1.2) -> tuple[str | None, Any]:
    """The next OID after this one. (None, None) when the copier does not answer."""
    rid = random.randint(1, 0x7FFFFFFF)
    varbind = _tlv(0x30, _oid(oid) + b"\x05\x00")
    pdu = _tlv(0xA1, _int(rid) + _int(0) + _int(0) + _tlv(0x30, varbind))
    packet = _tlv(0x30, _int(1) + _tlv(0x04, community.encode()) + pdu)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        sock.sendto(packet, (host, port))
        try:
            data, _ = sock.recvfrom(65535)
        except socket.timeout:
            return None, None
    parsed = parse_response(data)
    if not parsed:
        return None, None
    key, value = next(iter(parsed.items()))
    return key, value


def walk(host: str, root: str, community: str = "public", port: int = 161,
         limit: int = 16, timeout: float = 1.2) -> list[tuple[str, Any]]:
    """Rows under one Printer-MIB column. Stops at the first OID outside that column."""
    oid = root
    rows: list[tuple[str, Any]] = []
    for _ in range(limit):
        try:
            nxt, value = get_next(host, oid, community, port, timeout)
        except (OSError, ValueError, IndexError, TimeoutError):
            break
        if not nxt or nxt == oid or not nxt.startswith(root + "."):
            break
        rows.append((nxt, value))
        oid = nxt
    return rows


def get(host: str, oids: list[str], community: str = "public", port: int = 161,
        timeout: float = 1.5, retries: int = 1) -> dict[str, Any]:
    packet = build_get(oids, community)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(timeout)
        for _ in range(retries + 1):
            try:
                s.sendto(packet, (host, port))
                data, _ = s.recvfrom(65535)
                return parse_response(data)
            except socket.timeout:
                continue
    raise TimeoutError(f"No SNMP response from {host}")


def identify(host: str, community: str = "public", port: int = 161, timeout: float = 1.5) -> dict[str, Any]:
    """Return friendly identity fields; empty dict if the device doesn't answer SNMP."""
    try:
        raw = get(host, list(OIDS.values()), community, port, timeout)
    except (OSError, TimeoutError, ValueError, IndexError):
        return {}
    by_oid = {v: k for k, v in OIDS.items()}
    return {by_oid[o]: v for o, v in raw.items() if o in by_oid and v not in (None, "")}
