"""Find copiers on the subnet and fingerprint them with SNMP."""
from __future__ import annotations

import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from printhub import discovery, snmp

from . import fingerprint, monitor, winnet

log = logging.getLogger("trakori.discover")

# Extra Printer-MIB indexes. Failures are ignored; many copiers only fill the first row.
_EXTRA = []
for i in range(1, 13):
    _EXTRA.append((f"name.{i}", f"1.3.6.1.2.1.43.11.1.1.6.1.{i}"))
    _EXTRA.append((f"level.{i}", f"1.3.6.1.2.1.43.11.1.1.9.1.{i}"))
    _EXTRA.append((f"capacity.{i}", f"1.3.6.1.2.1.43.11.1.1.8.1.{i}"))
    _EXTRA.append((f"supply_type.{i}", f"1.3.6.1.2.1.43.11.1.1.5.1.{i}"))
for i in range(1, 5):
    _EXTRA.append((f"life.{i}", f"1.3.6.1.2.1.43.10.2.1.4.1.{i}"))
for i in range(1, 7):
    _EXTRA.append((f"alert_sev.{i}", f"1.3.6.1.2.1.43.18.1.1.2.1.{i}"))
    _EXTRA.append((f"alert_code.{i}", f"1.3.6.1.2.1.43.18.1.1.7.1.{i}"))
    _EXTRA.append((f"alert_text.{i}", f"1.3.6.1.2.1.43.18.1.1.8.1.{i}"))
_EXTRA.append(("uptime", "1.3.6.1.2.1.1.3.0"))
_EXTRA.append(("error_state", "1.3.6.1.2.1.25.3.5.1.2.1"))
for i in range(1, 7):
    _EXTRA.append((f"finisher.{i}", f"1.3.6.1.2.1.43.30.1.1.4.1.{i}"))
    _EXTRA.append((f"in_name.{i}", f"1.3.6.1.2.1.43.8.2.1.13.1.{i}"))
    _EXTRA.append((f"in_desc.{i}", f"1.3.6.1.2.1.43.8.2.1.18.1.{i}"))
    _EXTRA.append((f"in_type.{i}", f"1.3.6.1.2.1.43.8.2.1.2.1.{i}"))
    _EXTRA.append((f"in_max.{i}", f"1.3.6.1.2.1.43.8.2.1.9.1.{i}"))
    _EXTRA.append((f"in_level.{i}", f"1.3.6.1.2.1.43.8.2.1.10.1.{i}"))
    _EXTRA.append((f"in_status.{i}", f"1.3.6.1.2.1.43.8.2.1.11.1.{i}"))
    _EXTRA.append((f"out_name.{i}", f"1.3.6.1.2.1.43.9.2.1.7.1.{i}"))
    _EXTRA.append((f"out_status.{i}", f"1.3.6.1.2.1.43.9.2.1.6.1.{i}"))
    _EXTRA.append((f"cover_name.{i}", f"1.3.6.1.2.1.43.6.1.1.2.1.{i}"))
    _EXTRA.append((f"cover_status.{i}", f"1.3.6.1.2.1.43.6.1.1.3.1.{i}"))
    _EXTRA.append((f"device.{i}", f"1.3.6.1.2.1.25.3.2.1.3.{i}"))
for i in range(1, 3):
    _EXTRA.append((f"marker_status.{i}", f"1.3.6.1.2.1.43.10.2.1.15.1.{i}"))
for i in range(1, 5):
    _EXTRA.append((f"path_name.{i}", f"1.3.6.1.2.1.43.13.4.1.10.1.{i}"))
    _EXTRA.append((f"path_status.{i}", f"1.3.6.1.2.1.43.13.4.1.11.1.{i}"))


def _extras(host: str, community: str) -> dict[str, Any]:
    by_oid = {oid: name for name, oid in _EXTRA}
    found: dict[str, Any] = {}
    oids = list(by_oid)
    for start in range(0, len(oids), 12):
        try:
            raw = snmp.get(host, oids[start:start + 12], community=community, timeout=0.8, retries=0)
        except (OSError, TimeoutError, ValueError, IndexError):
            continue
        for oid, value in raw.items():
            if oid in by_oid and value not in (None, ""):
                found[by_oid[oid]] = value
    return found


_WEAK_NAME = {"", "unknown", "unknown printer", "printer", "copier", "n/a", "none"}
_SMALL = ("label printer", "label", "deskjet", "officejet", "receipt", "dymo", "zebra", "brother ql")


def _real_serial(value: object) -> str:
    from .db import strong_serial
    return strong_serial(str(value or ""))


def _real_mac(value: object) -> str:
    from .db import strong_mac
    return strong_mac(str(value or ""))


def _suggest(brand: str, model: str, serial: str) -> bool:
    """Copiers start ticked. Unknown and small printers wait to be chosen."""
    text = f"{brand} {model}".lower()
    if any(word in text for word in _SMALL):
        return False
    if brand.lower() in {"", "universal", "unknown"} and not serial:
        return False
    if model.lower() in _WEAK_NAME and not serial:
        return False
    return True


def _plain(value: object) -> str:
    if isinstance(value, list):
        value = value[0] if value else ""
    return str(value or "").strip()


def _device_id_model(value: object) -> str:
    """MFG and MDL from an IEEE 1284 device id, such as MFG:Canon;MDL:iR-ADV C5560."""
    maker = model = ""
    for part in _plain(value).split(";"):
        if ":" not in part:
            continue
        key, val = part.split(":", 1)
        key = key.strip().upper()
        val = val.strip()
        if key == "MFG":
            maker = val
        elif key == "MDL":
            model = val
    if maker and model and maker.lower() not in model.lower():
        return f"{maker} {model}"
    return model or maker


def _identity_text(device: object, ident: dict[str, Any]) -> str:
    """The first name that is actually a copier, skipping the Unknown printer placeholder."""
    attrs = getattr(device, "ipp_attrs", None) or {}
    candidates = [
        getattr(device, "make_model", ""),
        _device_id_model(attrs.get("printer-device-id")),
        attrs.get("printer-info"),
        attrs.get("printer-make-and-model"),
        ident.get("printer_name"),
        ident.get("sys_descr"),
        ident.get("device_descr"),
    ]
    for item in candidates:
        if _plain(item).lower() not in _WEAK_NAME:
            return _plain(item)[:120]
    return "Copier"


def _canon_model(host: str, text: str, mac: str) -> str:
    """The product name from Canon's discovery port, when the other names are missing or only a series."""
    weak = _plain(text).lower() in _WEAK_NAME
    series = "/" in text
    if not weak and not series and fingerprint.brand_from_mac(mac) != "Canon" and "canon" not in text.lower():
        return ""
    from . import canonslp
    return canonslp.facts(host).get("model", "")


def scan(cidr: str | None, communities: list[str], progress: Callable[[str], None] | None = None,
         full: bool = True) -> list[dict[str, Any]]:
    """Find copiers. A full scan checks every address. Reopening the host only listens for announcements."""
    def say(message: str) -> None:
        log.info(message)
        if progress:
            progress(message)

    names = [item.strip() for item in communities if str(item).strip()] or ["public"]
    if full and cidr:
        hosts = winnet.subnet_hosts(cidr)
        say(f"Scanning {len(hosts)} {'address' if len(hosts) == 1 else 'addresses'}")
        devices = discovery.discover(
            do_sweep=True, mdns_seconds=2.0, snmp_community=names[0], snmp_communities=names,
            extra_hosts=hosts, hosts_only=True, progress=say,
        )
    elif full:
        hosts = winnet.subnet_hosts(None)
        say(f"Scanning {len(hosts)} {'address' if len(hosts) == 1 else 'addresses'}")
        devices = discovery.discover(
            do_sweep=True, mdns_seconds=2.0, snmp_community=names[0], snmp_communities=names,
            extra_hosts=[], hosts_only=False, progress=say,
        )
    else:
        say("Checking printers that announce themselves")
        devices = discovery.discover(
            do_sweep=False, mdns_seconds=1.5, snmp_community=names[0], snmp_communities=names,
            extra_hosts=[], progress=say,
        )
    found_word = "printer" if len(devices) == 1 else "printers"
    say(f"Found {len(devices)} {found_word}")

    def one(device: discovery.Device) -> dict[str, Any]:
        facts = getattr(device, "snmp_facts", None) or {}
        text = _identity_text(device, facts)
        looked = _real_mac(device.mac or winnet.mac_for(device.host) or "")
        text = _canon_model(device.host, text, looked) or text
        info = fingerprint.identify(str(text), looked)
        community = str(getattr(device, "snmp_community", "") or "")
        extra = _extras(device.host, community) if facts and community else {}
        serial = _real_serial(device.serial or facts.get("serial") or "")
        device_uuid = str(getattr(device, "uuid", "") or "").strip().lower()
        if serial:
            stored_serial = serial
        elif device_uuid:
            stored_serial = f"uuid:{device_uuid}"
        else:
            stored_serial = f"unread-{uuid.uuid4().hex[:12]}"
        stored_mac = looked or f"pending-{device.host.replace('.', '-')}"
        port = 9100 if 9100 in (device.raw_ports or []) else (515 if 515 in (device.raw_ports or []) else 9100)
        items = []
        type_name = {4: "Waste toner", 9: "Drum", 15: "Fuser", 18: "Cleaner", 20: "Transfer belt"}
        for index in range(1, 13):
            kind = extra.get(f"supply_type.{index}")
            name = extra.get(f"name.{index}")
            if isinstance(kind, int) and kind in type_name:
                if not isinstance(name, str) or not name.strip():
                    extra[f"name.{index}"] = type_name[kind]
                elif kind == 4 and "waste" not in str(name).lower():
                    extra[f"name.{index}"] = f"Waste {name}"
        for item in device.supplies or []:
            items.append({"name": item.get("name"), "level": item.get("level"), "capacity": 100})
        for index in range(1, 13):
            if extra.get(f"name.{index}"):
                items.append({
                    "name": extra.get(f"name.{index}"),
                    "level": extra.get(f"level.{index}"),
                    "capacity": extra.get(f"capacity.{index}"),
                })
        supplies = fingerprint.merge_supplies(items)
        finishers = fingerprint.finishers_from_snmp(extra)
        features = fingerprint.features_from(extra, getattr(device, "ipp_attrs", None) or {}, finishers)
        if any(key in supplies for key in ("cyan_toner", "magenta_toner", "yellow_toner")):
            features["color"] = True
        reading = dict(extra)
        reading.setdefault("sys_descr", facts.get("sys_descr") or "")
        return {
            "id": fingerprint.printer_id(info["brand"], info["model"], stored_serial),
            "brand": info["brand"],
            "model": info["model"],
            "serial_number": stored_serial,
            "device_uuid": device_uuid,
            "mac_address": stored_mac,
            "ip_address": device.host,
            "port_number": port,
            "driver_name": info["driver_name"],
            "shared_name": fingerprint.share_name(info["brand"], info["model"]),
            "finisher_capabilities": finishers,
            "features": features,
            "supplies": supplies,
            "monitor": monitor.build(reading, None, 0),
            "snmp_community": community,
            "suggested": _suggest(info["brand"], info["model"], serial),
            "status": "DISCOVERED",
            "airprint": True,
        }

    if not devices:
        return []
    with ThreadPoolExecutor(max_workers=min(8, len(devices))) as pool:
        return list(pool.map(one, devices))
