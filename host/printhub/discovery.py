"""
Printer discovery.

Three passes, merged by IP address:
  1. mDNS / Bonjour browse  (fast, rich, but often disabled on copiers)
  2. TCP sweep of the local subnet for IPP (631) and raw/JetDirect (9100)
  3. Identification of every candidate via IPP Get-Printer-Attributes + SNMP + ARP

Each result carries an identity (uuid > serial > mac) so TrakoRi can recognise the
same physical device later even if its IP address changes.
"""
from __future__ import annotations

import logging
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from typing import Any, Callable

from . import ipp, netinfo, snmp

log = logging.getLogger("printhub.discovery")

MDNS_TYPES = ["_ipp._tcp.local.", "_ipps._tcp.local.", "_pdl-datastream._tcp.local.", "_printer._tcp.local."]
SWEEP_PORTS = [631, 9100, 515]


@dataclass
class Device:
    host: str
    port: int = 631
    protocol: str = "ipp"            # ipp | ipps | socket | lpd
    ipp_path: str | None = None
    make_model: str = ""
    uuid: str | None = None
    serial: str | None = None
    mac: str | None = None
    driverless: bool = False
    supplies: list[dict[str, Any]] = field(default_factory=list)
    state: dict[str, Any] = field(default_factory=dict)
    sources: list[str] = field(default_factory=list)
    mdns_name: str | None = None
    ipp_port: int | None = None      # set when the device answers IPP (status + toner available)
    raw_ports: list[int] = field(default_factory=list)  # 9100 (TCP/IP raw) and/or 515 (LPD) if open
    ipp_attrs: dict[str, Any] = field(default_factory=dict, repr=False)
    snmp_community: str = ""
    snmp_facts: dict[str, Any] = field(default_factory=dict, repr=False)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("ipp_attrs", None)
        return d

    def matches(self, uuid: str | None, serial: str | None, mac: str | None) -> bool:
        """Same physical device? Strongest available identity wins."""
        if uuid and self.uuid:
            return uuid.lower() == self.uuid.lower()
        if serial and self.serial:
            return serial.strip().lower() == self.serial.strip().lower()
        if mac and self.mac:
            return mac.lower() == self.mac.lower()
        return False


# ---------------------------------------------------------------------------
# Pass 1: mDNS
# ---------------------------------------------------------------------------
def browse_mdns(seconds: float = 3.0) -> dict[str, dict[str, Any]]:
    """Return {ip: hints} from Bonjour announcements. Silently empty if zeroconf is unavailable."""
    try:
        from zeroconf import ServiceBrowser, ServiceStateChange, Zeroconf
    except ImportError:
        log.info("zeroconf not installed; skipping mDNS")
        return {}

    found: dict[str, dict[str, Any]] = {}
    pending: list[tuple[str, str]] = []

    def on_change(zeroconf, service_type, name, state_change):  # noqa: ANN001
        if state_change is ServiceStateChange.Added:
            pending.append((service_type, name))

    zc = Zeroconf()
    try:
        ServiceBrowser(zc, MDNS_TYPES, handlers=[on_change])
        time.sleep(seconds)
        for stype, name in list(pending):
            info = zc.get_service_info(stype, name, timeout=1500)
            if not info:
                continue
            txt = {k.decode(errors="replace"): (v.decode(errors="replace") if v else "")
                   for k, v in (info.properties or {}).items()}
            for addr in info.parsed_addresses():
                if ":" in addr:  # keep it simple: IPv4 only for now
                    continue
                h = found.setdefault(addr, {"names": [], "ports": {}})
                h["names"].append(name.split("._")[0])
                h["ports"][stype] = info.port
                if stype.startswith("_ipp"):
                    h.setdefault("rp", txt.get("rp", "ipp/print"))
                h.setdefault("ty", txt.get("ty") or txt.get("product", "").strip("()"))
                if txt.get("UUID"):
                    h.setdefault("uuid", txt["UUID"].lower())
    finally:
        zc.close()
    return found


# ---------------------------------------------------------------------------
# Pass 2: sweep
# ---------------------------------------------------------------------------
def _port_open(host: str, port: int, timeout: float) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def sweep(hosts: list[str], ports: list[int] = SWEEP_PORTS, timeout: float = 0.4,
          workers: int = 128, on_progress: Callable[[int, int], None] | None = None) -> dict[str, list[int]]:
    targets = [(h, p) for h in hosts for p in ports]
    open_ports: dict[str, list[int]] = {}
    if not targets:
        return open_ports
    per_host = len(ports)
    finished = 0
    seen: dict[str, int] = {}
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futures = {ex.submit(_port_open, host, port, timeout): (host, port) for host, port in targets}
        for future in as_completed(futures):
            host, port = futures[future]
            try:
                ok = future.result()
            except Exception:
                ok = False
            if ok:
                open_ports.setdefault(host, []).append(port)
            seen[host] = seen.get(host, 0) + 1
            if seen[host] == per_host:
                finished += 1
                if on_progress and (finished == len(hosts) or finished % 40 == 0):
                    on_progress(finished, len(hosts))
    return open_ports


# ---------------------------------------------------------------------------
# Pass 3: identify
# ---------------------------------------------------------------------------
def identify(host: str, ipp_port: int | None = 631, path_hint: str | None = None, tls: bool = False,
             raw_port: bool = False, snmp_community: str = "public", sources: list[str] | None = None,
             mdns: dict[str, Any] | None = None, snmp_communities: list[str] | None = None) -> Device | None:
    dev = Device(host=host, sources=list(sources or []))
    mdns = mdns or {}

    if ipp_port:
        found = ipp.find_ipp_path(host, ipp_port, hint=path_hint, tls=tls)
        if found:
            path, attrs = found
            dev.port, dev.ipp_path, dev.ipp_attrs = ipp_port, path, attrs
            dev.ipp_port = ipp_port
            dev.protocol = "ipps" if tls else "ipp"
            dev.make_model = str(attrs.get("printer-make-and-model") or "")
            dev.uuid = ipp.uuid_of(attrs)
            dev.driverless = ipp.is_driverless(attrs)
            dev.supplies = ipp.supplies(attrs)
            dev.state = ipp.state_summary(attrs)

    # Which TCP/IP print paths are open? Many copiers print reliably over raw 9100 even when IPP misbehaves.
    dev.raw_ports = [p for p in (9100, 515) if _port_open(host, p, 0.8)]

    if not dev.ipp_path:
        if 9100 in dev.raw_ports:
            dev.protocol, dev.port = "socket", 9100
        elif 515 in dev.raw_ports:
            dev.protocol, dev.port = "lpd", 515
        else:
            return None  # nothing printable here (e.g. a Mac sharing printers on 631)

    communities = [item for item in (snmp_communities or [snmp_community]) if str(item).strip()]
    ident: dict[str, Any] = {}
    used = ""
    for community in communities or ["public"]:
        ident = snmp.identify(host, community=community, timeout=0.8)
        if ident:
            used = community
            break
    dev.snmp_facts = ident
    dev.snmp_community = used
    dev.serial = ident.get("serial")
    if not dev.make_model:
        dev.make_model = mdns.get("ty") or ident.get("device_descr") or (ident.get("sys_descr") or "")[:60]
    dev.make_model = dev.make_model or "Unknown printer"
    dev.uuid = dev.uuid or mdns.get("uuid")
    dev.mac = netinfo.mac_for(host)
    if not dev.mac:
        # The ARP table is sometimes still empty immediately after the first packets.
        time.sleep(0.15)
        dev.mac = netinfo.mac_for(host)
    if mdns.get("names"):
        dev.mdns_name = mdns["names"][0]
    return dev


def discover(extra_targets: list[str] | None = None, do_sweep: bool = True, mdns_seconds: float = 3.0,
             snmp_community: str = "public", extra_hosts: list[str] | None = None, hosts_only: bool = False,
             snmp_communities: list[str] | None = None,
             progress: Callable[[str], None] | None = None) -> list[Device]:
    self_ip = netinfo.local_ip()
    mdns = browse_mdns(mdns_seconds) if mdns_seconds > 0 else {}
    mdns.pop(self_ip, None)  # don't discover our own shared queues
    communities = snmp_communities or [snmp_community]

    if do_sweep:
        if hosts_only:
            hosts = list(extra_hosts or [])
            allowed = set(hosts)
            mdns = {ip: hints for ip, hints in mdns.items() if ip in allowed}
        else:
            hosts = netinfo.scan_hosts()
            seen = set(hosts)
            for host in extra_hosts or []:
                if host not in seen:
                    hosts.append(host)
                    seen.add(host)

        def sweep_progress(done: int, total: int) -> None:
            if progress:
                progress(f"Checked {done} of {total} addresses · 0 copiers so far")

        swept = sweep(hosts, on_progress=sweep_progress)
    else:
        swept = {}
    swept.pop(self_ip or "", None)

    # Build a probe plan per (host, ipp port)
    plan: dict[tuple[str, int | None], dict[str, Any]] = {}
    for ip, hints in mdns.items():
        ports = hints["ports"]
        if "_ipp._tcp.local." in ports:
            key, opts = (ip, ports["_ipp._tcp.local."]), {}
        elif "_ipps._tcp.local." in ports:
            key, opts = (ip, ports["_ipps._tcp.local."]), {"tls": True}
        else:
            key, opts = (ip, None), {}
        opts.update(hint=hints.get("rp"), mdns=hints, sources=["mdns"],
                    raw="_pdl-datastream._tcp.local." in ports)
        plan[key] = opts
    for ip, ports in swept.items():
        key = next((k for k in plan if k[0] == ip), None)
        if key:
            plan[key]["sources"].append("sweep")
            plan[key]["raw"] = plan[key].get("raw") or 9100 in ports
            continue
        plan[(ip, 631 if 631 in ports else None)] = {"sources": ["sweep"], "raw": 9100 in ports}
    for t in extra_targets or []:
        h, _, p = t.rpartition(":")
        plan[(h, int(p))] = {"sources": ["manual"]}

    found = 0
    finished = 0
    total = len(plan)
    address_total = len(hosts) if do_sweep else max(total, 1)
    lock = threading.Lock()

    def run(item: tuple[tuple[str, int | None], dict[str, Any]]) -> Device | None:
        nonlocal found, finished
        (ip, port), opts = item
        device = None
        try:
            device = identify(ip, port, path_hint=opts.get("hint"), tls=opts.get("tls", False),
                              raw_port=opts.get("raw", False), snmp_community=communities[0],
                              snmp_communities=communities, sources=opts.get("sources"), mdns=opts.get("mdns"))
        except Exception:  # never let one odd device break discovery
            log.exception("identify failed for %s", ip)
        with lock:
            finished += 1
            if device:
                found += 1
            if progress and total and (finished == total or finished % 5 == 0):
                progress(f"Checked {address_total} of {address_total} addresses · {found} copiers so far")
        return device

    with ThreadPoolExecutor(max_workers=16) as ex:
        devices = [d for d in ex.map(run, plan.items()) if d]
    devices.sort(key=lambda d: tuple(int(x) if x.isdigit() else 0 for x in d.host.split(".")) + (d.port,))
    return devices


def probe_known(host: str, port: int, path: str | None, protocol: str, timeout: float = 4.0,
                ipp_port: int | None = None) -> dict[str, Any] | None:
    """
    Health check at the last known address. Returns IPP attributes (status + toner), {} if the device
    is reachable but only for printing, or None if it doesn't answer at all.

    Status comes from IPP whenever the device speaks it, even if jobs go over TCP/IP 9100 or LPD.
    """
    status_port = ipp_port or (port if protocol in ("ipp", "ipps") else None)
    if status_port and path is not None:
        try:
            return ipp.get_printer_attributes(host, status_port, path, tls=(protocol == "ipps"), timeout=timeout)
        except Exception:
            if protocol in ("ipp", "ipps"):
                return None
    if protocol in ("socket", "lpd"):
        return {} if _port_open(host, port, timeout) else None
    return None
