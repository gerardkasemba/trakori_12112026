"""Copier meters, alerts, paper, supplies, security, and scan health.

The numbers come from the Printer MIB. A page shows the last reading.
"""
from __future__ import annotations

import json
import re
import socket
import ssl
import time
from typing import Any

# prtMarkerLifeCount.1.1 through .1.4 — total, and extra counters when the copier has them.
# prtAlertSeverityLevel / prtAlertCode / prtAlertDescription, rows 1–6.
# prtInputCurrentLevel, prtMarkerSuppliesType, hrPrinterDetectedErrorState, sysUpTime, sysDescr.
_OIDS: list[tuple[str, str]] = [
    ("uptime", "1.3.6.1.2.1.1.3.0"),
    ("sys_descr", "1.3.6.1.2.1.1.1.0"),
    ("error_state", "1.3.6.1.2.1.25.3.5.1.2.1"),
]
for _i in range(1, 5):
    _OIDS.append((f"life.{_i}", f"1.3.6.1.2.1.43.10.2.1.4.1.{_i}"))
for _i in range(1, 7):
    _OIDS.append((f"alert_sev.{_i}", f"1.3.6.1.2.1.43.18.1.1.2.1.{_i}"))
    _OIDS.append((f"alert_code.{_i}", f"1.3.6.1.2.1.43.18.1.1.7.1.{_i}"))
    _OIDS.append((f"alert_text.{_i}", f"1.3.6.1.2.1.43.18.1.1.8.1.{_i}"))
    _OIDS.append((f"cover_name.{_i}", f"1.3.6.1.2.1.43.6.1.1.2.1.{_i}"))
    _OIDS.append((f"cover_status.{_i}", f"1.3.6.1.2.1.43.6.1.1.3.1.{_i}"))
    _OIDS.append((f"in_name.{_i}", f"1.3.6.1.2.1.43.8.2.1.13.1.{_i}"))
    _OIDS.append((f"in_status.{_i}", f"1.3.6.1.2.1.43.8.2.1.11.1.{_i}"))
    _OIDS.append((f"in_max.{_i}", f"1.3.6.1.2.1.43.8.2.1.9.1.{_i}"))
    _OIDS.append((f"in_level.{_i}", f"1.3.6.1.2.1.43.8.2.1.10.1.{_i}"))
    _OIDS.append((f"out_name.{_i}", f"1.3.6.1.2.1.43.9.2.1.7.1.{_i}"))
    _OIDS.append((f"out_status.{_i}", f"1.3.6.1.2.1.43.9.2.1.6.1.{_i}"))
for _i in range(1, 3):
    _OIDS.append((f"marker_status.{_i}", f"1.3.6.1.2.1.43.10.2.1.15.1.{_i}"))
for _i in range(1, 5):
    _OIDS.append((f"path_name.{_i}", f"1.3.6.1.2.1.43.13.4.1.10.1.{_i}"))
    _OIDS.append((f"path_status.{_i}", f"1.3.6.1.2.1.43.13.4.1.11.1.{_i}"))
for _i in range(1, 13):
    _OIDS.append((f"supply_type.{_i}", f"1.3.6.1.2.1.43.11.1.1.5.1.{_i}"))

_ERROR_BITS = (
    (0, "Low paper"),
    (1, "Out of paper"),
    (2, "Toner low"),
    (3, "Toner out"),
    (4, "Door open"),
    (5, "Paper jam"),
    (6, "Offline"),
    (7, "Service requested"),
    (13, "A tray is empty"),
    (15, "Maintenance is due"),
)
_CODE = re.compile(r"\b(?:SC\s*\d{2,4}|E\d{3,4}|C\d{3,4}|CF\d{3,4})\b", re.I)
_STALE = 15 * 60


def due(view: dict[str, Any], now: float) -> bool:
    return now - float(view.get("read_at") or 0) > _STALE


def oid_pairs() -> list[tuple[str, str]]:
    return list(_OIDS)


def empty() -> dict[str, Any]:
    return {
        "read_at": 0,
        "meters": [],
        "alerts": [],
        "history": [],
        "paper": [],
        "codes": [],
        "firmware": "",
        "uptime": "",
        "restarts": 0,
        "restarted": False,
        "ports": {},
        "tls": "",
        "sensors": [],
    }


def _byte(value: Any, index: int) -> int:
    if isinstance(value, int):
        return (value >> (8 * index)) & 0xFF
    if isinstance(value, (bytes, bytearray)):
        return value[index] if index < len(value) else 0
    text = str(value or "")
    if ":" in text:
        parts = text.split(":")
        if index < len(parts):
            try:
                return int(parts[index], 16)
            except ValueError:
                return 0
        return 0
    if index < len(text):
        return ord(text[index])
    return 0


def _error_labels(value: Any) -> list[str]:
    found = []
    for index, label in _ERROR_BITS:
        if _byte(value, index // 8) & (1 << (7 - (index % 8))):
            found.append(label)
    return found


def _pages(value: Any) -> int | None:
    if isinstance(value, int) and value >= 0:
        return value
    return None


def meters_from(raw: dict[str, Any]) -> list[dict[str, Any]]:
    counts = [(index, _pages(raw.get(f"life.{index}"))) for index in range(1, 5)]
    present = [(index, count) for index, count in counts if count is not None]
    if not present:
        return []
    rows = [{"label": "Total", "pages": present[0][1]}]
    for index, count in present[1:]:
        rows.append({"label": f"Counter {index}", "pages": count})
    return rows


def alerts_from(raw: dict[str, Any]) -> list[dict[str, str]]:
    rows = []
    seen = set()
    for label in _error_labels(raw.get("error_state")):
        if label not in seen:
            seen.add(label)
            rows.append({"severity": "warning", "text": label})
    for index in range(1, 7):
        text = " ".join(str(raw.get(f"alert_text.{index}") or "").split())
        if not text or text.lower() in {"", "none", "null"}:
            continue
        if text in seen:
            continue
        seen.add(text)
        severity = raw.get(f"alert_sev.{index}")
        rows.append({
            "severity": "critical" if severity == 3 else "warning",
            "text": text,
        })
    return rows


def codes_from(raw: dict[str, Any], panel: str = "") -> list[str]:
    blob = " ".join(
        [panel] + [str(raw.get(f"alert_text.{index}") or "") for index in range(1, 7)]
    )
    found = []
    for match in _CODE.findall(blob):
        code = re.sub(r"\s+", "", match).upper()
        if code not in found:
            found.append(code)
    return found


def paper_from(raw: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for index in range(1, 7):
        name = raw.get(f"in_name.{index}")
        if not isinstance(name, str) or not name.strip():
            continue
        level = raw.get(f"in_level.{index}")
        capacity = raw.get(f"in_max.{index}")
        cap = capacity if isinstance(capacity, int) and capacity > 1 else None
        if not isinstance(level, int):
            label = "Not reported"
            percent = None
        elif level == 0:
            label, percent = "Empty", 0
        elif level < 0:
            label, percent = "Some paper", None
        elif cap:
            percent = max(0, min(100, int(round(100 * level / cap))))
            label = f"{level} of {cap}"
        else:
            label, percent = f"{level}", None
        rows.append({"name": name.strip(), "label": label, "percent": percent})
    return rows


def _label(value: Any, fallback: str) -> str:
    text = " ".join(str(value or "").split())
    return text or fallback


def subunit_state(value: int) -> tuple[str, str]:
    """Printer-MIB sub-unit status. 0 is idle and online. Broken, critical, or offline is not working."""
    availability = value & 7
    labels = {
        0: "Idle",
        1: "Waiting",
        2: "Standby",
        3: "Broken",
        4: "Printing",
        5: "Unknown",
        6: "Busy",
    }
    detail = labels.get(availability, "Unknown")
    notes = []
    if value & 8:
        notes.append("needs attention")
    if value & 16:
        notes.append("critical")
    if value & 32:
        notes.append("offline")
    if value & 64:
        notes.append("changing state")
    if notes:
        detail = f"{detail}, {', '.join(notes)}"
    if availability in {0, 2, 4, 6} and not (value & 48):
        return ("attention" if value & 8 else "ok"), detail
    if availability == 1 and not (value & 48):
        return "attention", detail
    if availability == 5 and not (value & 48):
        return "unknown", detail
    return "bad", detail


def cover_state(value: int) -> tuple[str, str]:
    return {
        3: ("bad", "Open"),
        4: ("ok", "Closed"),
        5: ("bad", "Interlock open"),
        6: ("ok", "Interlock closed"),
    }.get(value, ("unknown", "Not reported"))


def _sensor(kind: str, name: str, status: Any, cover: bool = False) -> dict[str, str] | None:
    if not isinstance(status, int):
        return None
    group, detail = cover_state(status) if cover else subunit_state(status)
    return {"kind": kind, "name": name, "group": group, "detail": detail}


def sensors_from(raw: dict[str, Any]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for index in range(1, 7):
        row = _sensor("Cover", _label(raw.get(f"cover_name.{index}"), f"Cover {index}"), raw.get(f"cover_status.{index}"), cover=True)
        if row:
            rows.append(row)
        row = _sensor("Tray", _label(raw.get(f"in_name.{index}"), f"Tray {index}"), raw.get(f"in_status.{index}"))
        if row:
            rows.append(row)
        row = _sensor("Output", _label(raw.get(f"out_name.{index}"), f"Output {index}"), raw.get(f"out_status.{index}"))
        if row:
            rows.append(row)
    for index in range(1, 3):
        row = _sensor("Print engine", "Print engine" if index == 1 else f"Print engine {index}", raw.get(f"marker_status.{index}"))
        if row:
            rows.append(row)
    for index in range(1, 5):
        row = _sensor("Paper path", _label(raw.get(f"path_name.{index}"), f"Paper path {index}"), raw.get(f"path_status.{index}"))
        if row:
            rows.append(row)
    return rows


def firmware_from(text: str) -> str:
    line = " ".join(str(text or "").split())
    match = re.search(r"\b[vV]?\d+\.\d+(?:\.\d+){0,3}\b", line)
    return match.group(0) if match else ""


def uptime_from(ticks: Any, previous_ticks: Any, restarts: int) -> dict[str, Any]:
    if not isinstance(ticks, int) or ticks < 0:
        return {"uptime": "", "restarts": restarts, "restarted": False, "ticks": previous_ticks}
    seconds = ticks // 100
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes = rest // 60
    if days:
        label = f"{days}d {hours}h"
    else:
        label = f"{hours}h {minutes}m"
    restarted = isinstance(previous_ticks, int) and ticks + 500 < previous_ticks
    return {
        "uptime": label,
        "restarts": restarts + (1 if restarted else 0),
        "restarted": restarted,
        "ticks": ticks,
    }


def forecast(samples: list[dict[str, Any]], current: dict[str, int | None], now: float) -> list[dict[str, str]]:
    """Days left when the level is falling. Flat or rising levels are not a forecast."""
    rows = []
    for key, percent in current.items():
        if not isinstance(percent, int):
            continue
        earlier = [
            (float(item["ts"]), int(item["toner"][key]))
            for item in samples
            if isinstance(item.get("toner"), dict) and isinstance(item["toner"].get(key), int)
            and now - float(item["ts"]) >= 6 * 3600
        ]
        if not earlier:
            continue
        then, was = min(earlier, key=lambda item: item[0])
        elapsed = (now - then) / 86400
        used = was - percent
        if elapsed <= 0 or used <= 0:
            continue
        days = int(round(percent / (used / elapsed)))
        label = key.replace("_", " ")
        rows.append({"label": label, "days": f"about {days} days" if days else "today"})
    return rows


def security_lines(community: str, factory_open: bool, ports: dict[str, bool], tls: str, snmp_open: bool = False) -> list[str]:
    lines = []
    if factory_open:
        lines.append("The factory admin password still signs in.")
    if snmp_open and str(community or "public").strip().lower() in {"", "public"}:
        lines.append("SNMP still answers to public.")
    if ports.get("http") and not ports.get("https"):
        lines.append("The web page is only on HTTP.")
    if tls == "old":
        lines.append("The web page allows old TLS.")
    if ports.get("telnet"):
        lines.append("Telnet is open.")
    if ports.get("ftp"):
        lines.append("FTP is open.")
    if not lines:
        if snmp_open or any(ports.values()):
            lines.append("No problem found in this check.")
        else:
            lines.append("The copier did not answer this check.")
    return lines


def scan_view(logs: list[dict[str, Any]], mail: list[dict[str, Any]], now: float) -> dict[str, Any]:
    day = 24 * 3600
    recent = 0
    for row in logs:
        stamp = _stamp(row.get("created_at"), now)
        if now - stamp <= day:
            recent += 1
    failed = [row for row in mail if str(row.get("status") or "") == "FAILED"]
    waiting = [row for row in mail if str(row.get("status") or "") in {"QUEUED", "SENDING", "FAILED"}]
    oldest = ""
    if waiting:
        age = max(now - _stamp(row.get("created_at"), now) for row in waiting)
        hours = int(age // 3600)
        oldest = f"{hours}h" if hours else "under an hour"
    return {"today": recent, "failed": len(failed), "oldest": oldest}


def _stamp(value: Any, now: float) -> float:
    text = str(value or "")
    if not text:
        return now
    try:
        parsed = time.strptime(text[:19], "%Y-%m-%d %H:%M:%S")
        return time.mktime(parsed)
    except ValueError:
        return now


def remember_history(previous: list[dict[str, Any]], alerts: list[dict[str, str]], now: float) -> list[dict[str, Any]]:
    history = [dict(item) for item in previous if item.get("text")]
    known = {str(item.get("text")) for item in history[-12:]}
    for alert in alerts:
        if alert["text"] in known:
            continue
        history.append({"text": alert["text"], "severity": alert["severity"], "at": now})
    return history[-40:]


def build(raw: dict[str, Any], previous: dict[str, Any] | None, now: float, panel: str = "") -> dict[str, Any]:
    prior = previous or empty()
    uptime = uptime_from(raw.get("uptime"), prior.get("ticks"), int(prior.get("restarts") or 0))
    alerts = alerts_from(raw)
    view = empty()
    view.update({
        "read_at": now,
        "meters": meters_from(raw),
        "alerts": alerts,
        "history": remember_history(list(prior.get("history") or []), alerts, now),
        "paper": paper_from(raw),
        "sensors": sensors_from(raw),
        "codes": codes_from(raw, panel),
        "firmware": firmware_from(str(raw.get("sys_descr") or "")),
        "uptime": uptime["uptime"],
        "restarts": uptime["restarts"],
        "restarted": uptime["restarted"],
        "ticks": uptime["ticks"],
        "ports": dict(prior.get("ports") or {}),
        "tls": str(prior.get("tls") or ""),
    })
    return view


def _open(ip: str, port: int, timeout: float = 0.4) -> bool:
    try:
        with socket.create_connection((ip, port), timeout):
            return True
    except OSError:
        return False


def _tls_old(ip: str) -> str:
    """old when the copier still accepts TLS 1.0 or 1.1. Empty when HTTPS did not answer."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    try:
        context.minimum_version = ssl.TLSVersion.TLSv1
        context.maximum_version = ssl.TLSVersion.TLSv1_1
    except (AttributeError, ValueError):
        return ""
    try:
        with socket.create_connection((ip, 443), 0.6) as sock:
            with context.wrap_socket(sock, server_hostname=ip):
                return "old"
    except ssl.SSLError:
        return "ok"
    except OSError:
        return ""


def check_ports(ip: str) -> tuple[dict[str, bool], str]:
    ports = {
        "ftp": _open(ip, 21),
        "telnet": _open(ip, 23),
        "http": _open(ip, 80),
        "https": _open(ip, 443),
    }
    tls = _tls_old(ip) if ports["https"] else ""
    return ports, tls


def read_snmp(ip: str, community: str) -> dict[str, Any]:
    from printhub import snmp

    by_oid = {oid: name for name, oid in _OIDS}
    found: dict[str, Any] = {}
    oids = list(by_oid)
    for start in range(0, len(oids), 12):
        try:
            raw = snmp.get(ip, oids[start:start + 12], community=community or "public", timeout=0.8, retries=0)
        except (OSError, TimeoutError, ValueError, IndexError):
            continue
        for oid, value in raw.items():
            if oid in by_oid and value not in (None, ""):
                found[by_oid[oid]] = value
    return found


def _loads(text: str) -> dict[str, Any]:
    try:
        payload = json.loads(text or "{}")
    except json.JSONDecodeError:
        return empty()
    return payload if isinstance(payload, dict) else empty()


def stored(printer: dict[str, Any]) -> dict[str, Any]:
    raw = printer.get("monitor")
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw:
        return _loads(raw)
    return empty()


def for_page(db: Any, printer: dict[str, Any], fresh: bool = True) -> dict[str, Any]:
    """The last reading, plus scan counts and the factory-password warning.

    fresh=False never reads the copier again; the dealer check-in uses the stored reading.
    """
    from .config import simulate
    from .copierbook import factory_still_open

    view = stored(printer)
    now = time.time()
    if fresh and not simulate() and now - float(view.get("read_at") or 0) > _STALE:
        try:
            view = refresh(db, printer)
        except (OSError, TimeoutError, ValueError):
            view = stored(printer)
    pid = str(printer.get("id") or "")
    mail = db.scan_mail_for(pid) if pid else []
    logs = db.scan_logs_for(pid) if pid else []
    samples = db.toner_samples(pid) if pid else []
    supplies = printer.get("supplies") if isinstance(printer.get("supplies"), dict) else {}
    view = dict(view)
    view.setdefault("sensors", [])
    view["scans"] = scan_view(logs, mail, now)
    from . import predict
    spec = db.model_spec(str(printer.get("brand") or ""), str(printer.get("model") or "")) if pid else {}
    view["prediction"] = predict.assess(
        samples,
        supplies,
        list(view.get("meters") or []),
        spec,
        str(printer.get("in_service") or ""),
        str(printer.get("lease_end") or ""),
        now,
    )
    answered = bool(view.get("meters") or view.get("uptime") or view.get("firmware") or view.get("paper") or view.get("alerts"))
    checked = bool(view.get("read_at")) or factory_still_open(str(printer.get("ip_address") or ""))
    if not checked:
        view["security"] = ["Not checked yet."]
    else:
        view["security"] = security_lines(
            str(printer.get("snmp_community") or "public"),
            factory_still_open(str(printer.get("ip_address") or "")),
            dict(view.get("ports") or {}),
            str(view.get("tls") or ""),
            answered,
        )
    view["history_lines"] = [
        {"text": item.get("text") or "", "when": time.strftime("%b %d %H:%M", time.localtime(float(item.get("at") or now)))}
        for item in list(view.get("history") or [])
        if item.get("text")
    ]
    return view


def refresh(db: Any, printer: dict[str, Any]) -> dict[str, Any]:
    ip = str(printer.get("ip_address") or "")
    if not ip:
        return stored(printer)
    raw = read_snmp(ip, str(printer.get("snmp_community") or "public"))
    now = time.time()
    view = build(raw, stored(printer), now, str(printer.get("status") or ""))
    ports, tls = check_ports(ip)
    view["ports"] = ports
    view["tls"] = tls
    db.save_monitor(str(printer["id"]), view)
    supplies = printer.get("supplies") if isinstance(printer.get("supplies"), dict) else {}
    payload = {key: int(value) for key, value in supplies.items() if isinstance(value, int)}
    meters = view.get("meters") or []
    if meters and meters[0].get("label") == "Total" and isinstance(meters[0].get("pages"), int):
        payload["_pages"] = int(meters[0]["pages"])
    history = view.get("history") or []
    payload["_jams"] = sum(1 for item in history if "jam" in str(item.get("text") or "").lower())
    payload["_restarts"] = int(view.get("restarts") or 0)
    payload["_errors"] = len(view.get("codes") or [])
    if any(key for key in payload if not str(key).startswith("_")) or "_pages" in payload:
        db.add_toner_sample(str(printer["id"]), now, payload)
    return view
