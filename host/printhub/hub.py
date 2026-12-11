"""
The TrakoRi agent: everything the technician can do, plus the self-healing monitor.
The web interface is a thin layer over this class.
"""
from __future__ import annotations

import logging
import re
import secrets
import shutil
import tempfile
import threading
import time
import uuid as uuidlib
from pathlib import Path
from typing import Any

from . import backup, discovery, drivers, ipp, netinfo, notify, snmp, testpage, winpackages
from .config import VERSION, Config
from .rawlisten import RawIngress
from .announce import Announcer
from .cups import DRIVER_LABELS, CupsError, protocol_label, device_uri, make_manager, queue_name_for, search_models
from .db import DB

log = logging.getLogger("printhub.hub")

LOW_SUPPLY_PCT = 15
RELOCATE_EVERY_S = 600       # after the first search, wait 10 minutes before scanning again
OFFLINE_AFTER_FAILS = 2      # consecutive failed checks before a printer is reported offline
DISK_FLOOR_PCT = 15          # stop accepting jobs below this much free space
LISTEN_PORT_FIRST = 9101
LISTEN_PORT_LAST = 9199
NOTIFY_WARN = {"alert", "supply", "ip-change", "identity", "disk", "driver"}

# printer-state-reasons that deserve a human-readable message
REASON_TEXT = {
    "media-empty": "Out of paper",
    "media-needed": "Paper needed",
    "media-jam": "Paper jam",
    "toner-empty": "Out of toner",
    "toner-low": "Toner low",
    "marker-supply-empty": "Supply empty",
    "marker-supply-low": "Supply low",
    "door-open": "Door open",
    "cover-open": "Cover open",
    "input-tray-missing": "Paper tray missing",
    "output-area-full": "Output tray full",
    "offline": "Printer reports offline",
    "paused": "Printer paused",
    "spool-area-full": "Printer memory full",
    "marker-waste-full": "Waste toner full",
    "fuser-over-temp": "Fuser overheated",
    "interpreter-resource-unavailable": "Printer cannot process job",
}


def reason_text(reason: str) -> str:
    base = reason
    for suffix in ("-error", "-warning", "-report"):
        if base.endswith(suffix):
            base = base[: -len(suffix)]
    return REASON_TEXT.get(base, base.replace("-", " ").capitalize())


class Hub:
    def __init__(self, config: Config):
        self.config = config
        config.ensure_dirs()
        self.db = DB(config.db_path)
        self.cups = make_manager(config.simulate, config.data_dir)
        if not self.db.get_setting("hub_id"):
            self.db.set_setting("hub_id", str(uuidlib.uuid4()))
            self.db.log("hub", "TrakoRi started for the first time")
        self._fails: dict[int, int] = {}
        self._relocate_after: dict[int, float] = {}
        self._notified: dict[str, float] = {}
        self._lock = threading.RLock()
        # Discovery runs in the background; the UI polls this.
        self.driver_jobs: dict[str, dict[str, Any]] = {}
        self.scan: dict[str, Any] = {"state": "idle", "devices": [], "started": None, "finished": None, "error": None}
        self.ingress = RawIngress(self)
        self.announcer = Announcer(self)
        self._sync_publish()
        self.publish_windows_features()

    # ------------------------------------------------------------------ status
    @property
    def hub_id(self) -> str:
        return self.db.get_setting("hub_id") or ""

    def hub_status(self) -> dict[str, Any]:
        ip = netinfo.local_ip()
        return {
            "hub_id": self.hub_id,
            "version": VERSION,
            "ip": ip,
            "hostname": netinfo.hostname(),
            "gateway": netinfo.gateway(),
            "network": bool(ip),
            "internet": netinfo.internet_ok(),
            "simulated": self.cups.simulated,
            "tls": self.config.tls,
            "health": netinfo.health(),
        }

    def printers(self) -> list[dict[str, Any]]:
        out = self.db.printers()
        for p in out:
            self._decorate(p)
        return out

    def printer(self, pid: int) -> dict[str, Any] | None:
        p = self.db.printer(pid)
        return self._decorate(p) if p else None

    def _decorate(self, p: dict[str, Any]) -> dict[str, Any]:
        st = p.get("status") or {}
        p["driver_label"] = p.get("driver_name") or DRIVER_LABELS.get(p["driver"], p["driver"])
        p["protocol_label"] = protocol_label(p["protocol"], p["port"])
        lib = self.db.driver(p["driver_id"]) if p.get("driver_id") else None
        p["driver_missing"] = lib["missing_filters"] if lib else []
        p["uri"] = device_uri(p["protocol"], p["host"], p["port"], p["ipp_path"], p.get("lpd_queue"))
        p["problems"] = [reason_text(r) for r in st.get("reasons", [])
                         if not r.endswith("-report") and r not in ("none",)]
        for sup in st.get("supplies", []):
            if sup.get("level") is not None and sup["level"] <= LOW_SUPPLY_PCT:
                label = f"{sup['name']} low ({sup['level']}%)"
                if not any(sup["name"].split()[0].lower() in x.lower() for x in p["problems"]):
                    p["problems"].append(label)
        if not p["online"]:
            p["health"] = "offline"
        elif any(r.endswith("-error") for r in st.get("reasons", [])) or st.get("state") == "stopped":
            p["health"] = "error"
        elif p["problems"]:
            p["health"] = "warning"
        else:
            p["health"] = "ready"
        p["client_mode"] = p.get("client_mode") or "simple"
        host = self.client_host()
        if p["client_mode"] == "full" and p.get("listen_port"):
            p["share_url"] = f"{host}:{p['listen_port']}"
            p["share_url_ip"] = p["share_url"]
        else:
            p["share_url"] = f"http://{host}:631/printers/{p['queue']}"
            p["share_url_ip"] = p["share_url"]
        p["pages"] = (st or {}).get("pages")
        try:
            p["job_count"] = len(self.cups.jobs(p["queue"]))
        except Exception:
            p["job_count"] = 0
        return p

    def client_host(self) -> str:
        """Name computers use to reach this hub. The network name survives an IP change."""
        saved = (self.db.get_setting("client_address") or "").strip()
        return saved or f"{netinfo.hostname()}.local"

    def snmp_community(self) -> str:
        saved = (self.db.get_setting("snmp_community") or "").strip()
        return saved or self.config.snmp_community

    def extra_scan_hosts(self) -> list[str]:
        try:
            return netinfo.hosts_for_subnets(self.db.get_setting("extra_subnets") or "")
        except ValueError:
            return []

    def record(self, kind: str, message: str, level: str = "info", printer_id: int | None = None) -> None:
        """Log an event and, for problems, tell the webhook or email address if one is set."""
        self.db.log(kind, message, level=level, printer_id=printer_id)
        if level == "error" or (level == "warn" and kind in NOTIFY_WARN):
            self._notify(level, kind, message)

    def _notify(self, level: str, kind: str, message: str) -> None:
        key = f"{kind}:{message}"
        now = time.time()
        if now - self._notified.get(key, 0) < 3600:
            return
        self._notified[key] = now
        threading.Thread(target=notify.send, args=(self, level, kind, message), daemon=True).start()

    # --------------------------------------------------------------- discovery
    def start_scan(self, manual: list[str] | None = None) -> bool:
        with self._lock:
            if self.scan["state"] == "running":
                return False
            self.scan = {"state": "running", "devices": [], "started": time.time(), "finished": None, "error": None}
        threading.Thread(target=self._scan_worker, args=(manual or [],), daemon=True).start()
        return True

    def _scan_worker(self, manual: list[str]) -> None:
        try:
            devs = discovery.discover(
                extra_targets=self.config.extra_targets + manual,
                do_sweep=not self.config.no_sweep,
                mdns_seconds=0 if self.config.no_sweep and self.config.simulate else 3.0,
                snmp_community=self.snmp_community(),
                extra_hosts=self.extra_scan_hosts(),
            )
            known = self.db.printers()
            result = []
            for d in devs:
                item = d.to_dict()
                match = next((p for p in known if d.matches(p["uuid"], p["serial"], p["mac"])
                              or (p["host"] == d.host and p["port"] == d.port)), None)
                item["existing"] = {"id": match["id"], "name": match["name"]} if match else None
                item["suggested_name"] = suggest_name(d.make_model)
                result.append(item)
            self.scan.update(state="done", devices=result, finished=time.time())
            self.db.log("discovery", f"Network scan found {len(result)} printer(s)")
        except Exception as e:  # surface failure to the UI rather than hanging "running" forever
            log.exception("scan failed")
            self.scan.update(state="error", error=str(e), finished=time.time())

    def scanned_device(self, key: str) -> dict[str, Any] | None:
        return next((d for d in self.scan.get("devices", []) if device_key(d) == key), None)

    def probe_address(self, address: str) -> dict[str, Any] | None:
        """Manually entered IP (optionally host:port). Used when a printer won't show up in the scan."""
        host, _, port = address.strip().partition(":")
        host = host.strip()
        if not re.fullmatch(r"[A-Za-z0-9.\-]{1,253}", host):
            raise ValueError("Enter an IP address like 192.168.1.50.")
        port_n = int(port) if port.isdigit() else 631
        dev = discovery.identify(host, port_n, raw_port=True, snmp_community=self.snmp_community(),
                                 sources=["manual"])
        if not dev:
            return None
        item = dev.to_dict()
        item["existing"] = None
        item["suggested_name"] = suggest_name(dev.make_model)
        self.scan.setdefault("devices", [])
        self.scan["devices"] = [d for d in self.scan["devices"] if device_key(d) != device_key(item)] + [item]
        if self.scan["state"] == "idle":
            self.scan["state"] = "done"
        return item

    # --------------------------------------------------------------- connections & drivers
    def default_connection(self, dev: dict[str, Any]) -> str:
        if dev.get("ipp_port"):
            return "ipp"
        return "socket" if 9100 in (dev.get("raw_ports") or []) or not dev.get("raw_ports") else "lpd"

    def connection_for(self, dev: dict[str, Any], choice: str | None = None, raw_port: Any = None,
                       lpd_queue: str | None = None) -> dict[str, Any]:
        """Turn the technician's connection choice into protocol/port settings."""
        choice = choice or self.default_connection(dev)
        if choice == "ipp":
            if not dev.get("ipp_port"):
                raise ValueError("This device doesn't answer IPP. Choose TCP/IP (port 9100) or LPD instead.")
            return {"protocol": "ipps" if dev.get("protocol") == "ipps" else "ipp", "port": dev["ipp_port"],
                    "lpd_queue": None}
        if choice == "socket":
            try:
                port = int(raw_port or 9100)
            except (TypeError, ValueError):
                raise ValueError("The TCP/IP port must be a number, usually 9100.") from None
            if not 1 <= port <= 65535:
                raise ValueError("The TCP/IP port must be between 1 and 65535, usually 9100.")
            return {"protocol": "socket", "port": port, "lpd_queue": None}
        if choice == "lpd":
            q = (lpd_queue or "lp").strip()
            if not re.fullmatch(r"[A-Za-z0-9_.\-]{1,64}", q):
                raise ValueError("The LPD queue name can use letters, numbers, dots, dashes and underscores.")
            return {"protocol": "lpd", "port": 515, "lpd_queue": q}
        raise ValueError("Choose how TrakoRi should connect to the printer.")

    def driver_choice(self, kind: str, driver_id: Any = None, builtin_ref: str | None = None,
                      upload: tuple[str, bytes] | None = None) -> dict[str, Any]:
        """Resolve the technician's driver choice. Built-in drivers and uploads join the driver library."""
        if kind in ("everywhere", "generic-ps", "generic-pcl"):
            return {"driver": kind, "ref": None, "driver_id": None, "driver_name": None, "missing_filters": []}
        if kind == "upload":
            if not upload or not upload[1]:
                raise ValueError("Choose the driver file to upload.")
            ids = self.import_driver_file(*upload)
            if len(ids) != 1:
                raise ValueError(f"That package contains {len(ids)} drivers. Add it on the Drivers page, "
                                 f"choose the right model there, then pick it here.")
            driver_id, kind = ids[0], "library"
        if kind == "builtin":
            if not builtin_ref:
                raise ValueError("Choose a built-in driver.")
            match = next((m for m in self.cups.models() if m["ref"] == builtin_ref), None)
            if not match:
                raise ValueError("That built-in driver isn't installed on this hub.")
            driver_id, kind = self.add_builtin_driver(match["ref"], match["name"]), "library"
        if kind == "library":
            d = self.db.driver(int(driver_id)) if str(driver_id or "").isdigit() else None
            if not d:
                raise ValueError("Choose a driver from the library, or add one on the Drivers page.")
            kind_out = {"ppd": "ppd", "windows": "windows"}.get(d["kind"], "model")
            return {"driver": kind_out, "ref": d["ref"], "driver_id": d["id"],
                    "driver_name": d["name"], "missing_filters": d["missing_filters"]}
        raise ValueError("Choose a driver.")

    def default_driver_choice(self, dev: dict[str, Any], protocol: str) -> dict[str, Any]:
        if protocol in ("ipp", "ipps") and dev.get("driverless"):
            return self.driver_choice("everywhere")
        match = drivers.best_match(dev.get("make_model", ""), self.db.drivers())
        if match:
            return self.driver_choice("library", match["id"])
        return self.driver_choice("generic-ps")

    def driver_form_defaults(self, dev: dict[str, Any], preset: dict[str, Any] | None = None) -> dict[str, Any]:
        """What the add/replace form should preselect, plus built-in suggestions for this model."""
        library_match = drivers.best_match(dev.get("make_model", ""), self.db.drivers())
        builtin = self.suggest_builtin(dev.get("make_model", ""))
        if dev.get("ipp_port") and dev.get("driverless"):
            kind = "everywhere"
        elif library_match:
            kind = "library"
        elif builtin:
            kind = "builtin"
        else:
            kind = "generic-ps"
        preset = preset or {}
        learned = self.db.model_note(model_key(dev.get("make_model", ""))) or {}
        return {"kind": kind, "library_id": library_match["id"] if library_match else None,
                "builtin": builtin, "connection": preset.get("connection") or self.default_connection(dev),
                "raw_port": preset.get("raw_port") or 9100, "lpd_queue": preset.get("lpd_queue") or "lp",
                "client_mode": preset.get("client_mode") or learned.get("client_mode") or "simple",
                "windows_driver": preset.get("windows_driver") if preset.get("windows_driver") is not None
                else (learned.get("windows_driver") or ""),
                "model_note": learned.get("note") or ""}

    def for_computers(self, dev: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        """Publish a copier so computers find it themselves.

        A Windows driver package for this brand is used when one is saved.
        Otherwise a matching PostScript driver on the hub is used over port 9100.
        Otherwise a driverless copier is published over IPP.
        """
        make_model = dev.get("make_model", "")
        windows = winpackages.match_library(make_model, self.db.drivers())
        if windows:
            ports = dev.get("raw_ports") or []
            if 515 in ports and 9100 not in ports:
                conn = self.connection_for(dev, "lpd", lpd_queue="lp")
            elif dev.get("ipp_port") and 9100 not in ports and 515 not in ports:
                conn = self.connection_for(dev, "ipp")
            else:
                conn = self.connection_for(dev, "socket", 9100)
            drv = self.driver_choice("library", windows["id"])
            features = (windows.get("detail") or {}).get("features") or "Windows driver on the hub"
            return self.client_settings("simple", conn, drv, windows_driver=windows["name"],
                                        make_model=make_model, note=str(features))
        match = drivers.best_match(make_model, self.db.drivers())
        if not match:
            builtin = self.suggest_builtin(make_model)
            if builtin:
                did = self.add_builtin_driver(builtin[0]["ref"], builtin[0]["name"])
                match = self.db.driver(did)
        ports = dev.get("raw_ports") or []
        if match and (9100 in ports or 515 in ports or not dev.get("driverless")):
            if 515 in ports and 9100 not in ports:
                conn = self.connection_for(dev, "lpd", lpd_queue="lp")
            else:
                conn = self.connection_for(dev, "socket", 9100)
            drv = self.driver_choice("library", match["id"])
            return self.client_settings("simple", conn, drv, make_model=make_model,
                                        note="PostScript driver on the hub")
        if dev.get("ipp_port") and dev.get("driverless"):
            conn = self.connection_for(dev, "ipp")
            return self.client_settings("simple", conn, self.driver_choice("everywhere"),
                                        make_model=make_model, note="Driverless")
        if dev.get("ipp_port") and 9100 not in ports and 515 not in ports:
            conn = self.connection_for(dev, "ipp")
        elif 515 in ports and 9100 not in ports:
            conn = self.connection_for(dev, "lpd", lpd_queue="lp")
        else:
            conn = self.connection_for(dev, "socket", 9100)
        return self.client_settings("simple", conn, self.driver_choice("generic-ps"),
                                    make_model=make_model, note="Generic PostScript")

    def passthrough_driver(self) -> dict[str, Any]:
        return {"driver": "raw", "ref": None, "driver_id": None, "driver_name": "Passthrough (computer's driver)",
                "missing_filters": []}

    def client_settings(self, mode: str, conn: dict[str, Any], drv: dict[str, Any], *,
                        windows_driver: str = "", note: str = "", make_model: str = "",
                        listen_port: int | None = None) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        """Simple keeps today's driver. Full sends the computer's finished job through unchanged."""
        mode = "full" if mode == "full" else "simple"
        note = (note or "").strip()[:500]
        windows_driver = (windows_driver or "").strip()[:120]
        if mode == "simple":
            meta = {"client_mode": "simple", "windows_driver": windows_driver, "listen_port": None,
                    "model_note": note, "make_model": make_model}
            return conn, drv, meta
        if conn["protocol"] not in ("socket", "lpd"):
            raise ValueError("Full features sends the computer's print language straight to the copier. "
                             "Choose TCP/IP (port 9100) or LPD, not IPP.")
        port = self.allocate_listen_port(listen_port)
        meta = {"client_mode": "full", "windows_driver": windows_driver, "listen_port": port,
                "model_note": note, "make_model": make_model}
        return conn, self.passthrough_driver(), meta

    def allocate_listen_port(self, current: int | None = None) -> int:
        used = {int(p["listen_port"]) for p in self.db.printers() if p.get("listen_port")}
        if current:
            return int(current)
        port = LISTEN_PORT_FIRST
        while port in used:
            port += 1
            if port > LISTEN_PORT_LAST:
                raise ValueError("TrakoRi has no free port left for a full-feature printer (9101–9199).")
        return port

    def remember_model(self, meta: dict[str, Any]) -> None:
        key = model_key(meta.get("make_model", ""))
        if not key:
            return
        self.db.save_model_note(key, meta.get("client_mode") or "simple", meta.get("windows_driver") or "",
                                meta.get("model_note") or "")

    def _apply_meta(self, pid: int, meta: dict[str, Any] | None) -> None:
        if not meta:
            return
        self.db.update_printer(pid, client_mode=meta["client_mode"], listen_port=meta["listen_port"],
                               windows_driver=meta.get("windows_driver") or "")
        self.remember_model(meta)
        self._sync_publish()

    @staticmethod
    def _validate(conn: dict[str, Any], drv: dict[str, Any]) -> None:
        if drv["driver"] == "everywhere" and conn["protocol"] not in ("ipp", "ipps"):
            raise ValueError("Driverless printing only works over IPP. With a TCP/IP or LPD connection, choose "
                             "Generic PostScript, Generic PCL, or a manufacturer driver.")

    def _driver_warning(self, name: str, drv: dict[str, Any], pid: int) -> None:
        if drv.get("missing_filters"):
            self.record("driver", f"{name}: the driver needs the manufacturer program "
                                   f"{', '.join(drv['missing_filters'])}, which isn't installed on this hub. "
                                   f"Jobs may fail until it is.", level="warn", printer_id=pid)

    # --------------------------------------------------------------- lifecycle
    def add_printer(self, dev: dict[str, Any], name: str, location: str = "", driver: str | None = None,
                    conn: dict[str, Any] | None = None, drv: dict[str, Any] | None = None,
                    meta: dict[str, Any] | None = None) -> int:
        name = name.strip()
        if not name:
            raise ValueError("Give the printer a name employees will recognise.")
        if any(p["name"].lower() == name.lower() for p in self.db.printers()):
            raise ValueError(f"A printer named “{name}” already exists. Choose another name.")
        conn = conn or self.connection_for(dev)
        drv = drv or (self.driver_choice(driver) if driver else self.default_driver_choice(dev, conn["protocol"]))
        self._validate(conn, drv)
        queue = queue_name_for(name, {p["queue"] for p in self.db.printers()} | set(self.cups.queues()))
        uri = device_uri(conn["protocol"], dev["host"], conn["port"], dev.get("ipp_path"), conn["lpd_queue"])
        self.cups.create_queue(queue, name, location, uri, drv["driver"], drv["ref"])
        pid = self.db.add_printer(
            name=name, queue=queue, location=location, host=dev["host"], port=conn["port"],
            protocol=conn["protocol"], ipp_path=dev.get("ipp_path"), ipp_port=dev.get("ipp_port"),
            lpd_queue=conn["lpd_queue"], make_model=dev.get("make_model", ""),
            uuid=dev.get("uuid"), serial=dev.get("serial"), mac=dev.get("mac"), driver=drv["driver"],
            ppd_path=drv["ref"], driver_id=drv["driver_id"], driver_name=drv["driver_name"],
            client_mode=(meta or {}).get("client_mode") or "simple",
            listen_port=(meta or {}).get("listen_port"),
            windows_driver=(meta or {}).get("windows_driver") or "",
            online=1, last_seen=time.time(), status_json="{}",
        )
        if meta:
            meta.setdefault("make_model", dev.get("make_model", ""))
            self.remember_model(meta)
        self._sync_publish()
        self.db.log("added", f"Added {name} ({dev.get('make_model') or 'printer'} at {dev['host']}, "
                             f"{protocol_label(conn['protocol'], conn['port'])})", printer_id=pid)
        self._driver_warning(name, drv, pid)
        self.check(pid, allow_relocate=False)
        return pid

    def update_details(self, pid: int, name: str, location: str) -> None:
        p = self._get(pid)
        name = name.strip()
        if not name:
            raise ValueError("The printer needs a name.")
        if any(o["name"].lower() == name.lower() and o["id"] != pid for o in self.db.printers()):
            raise ValueError(f"A printer named “{name}” already exists.")
        # The CUPS queue name stays the same so existing computers keep working; only the label changes.
        self.cups.set_info(p["queue"], name, location)
        self.db.update_printer(pid, name=name, location=location)
        self.announcer.sync(self.db.printers())
        if name != p["name"]:
            self.db.log("renamed", f"Renamed {p['name']} to {name}", printer_id=pid)

    def replace_device(self, pid: int, dev: dict[str, Any], driver: str | None = None,
                       conn: dict[str, Any] | None = None, drv: dict[str, Any] | None = None,
                       meta: dict[str, Any] | None = None) -> None:
        """Swap the physical device behind a logical printer. Employees notice nothing."""
        p = self._get(pid)
        conn = conn or self.connection_for(dev)
        drv = drv or (self.driver_choice(driver) if driver else self.default_driver_choice(dev, conn["protocol"]))
        self._validate(conn, drv)
        uri = device_uri(conn["protocol"], dev["host"], conn["port"], dev.get("ipp_path"), conn["lpd_queue"])
        self.cups.update_device(p["queue"], uri, drv["driver"], drv["ref"])
        self.db.update_printer(
            pid, host=dev["host"], port=conn["port"], protocol=conn["protocol"], ipp_path=dev.get("ipp_path"),
            ipp_port=dev.get("ipp_port"), lpd_queue=conn["lpd_queue"], make_model=dev.get("make_model", ""),
            uuid=dev.get("uuid"), serial=dev.get("serial"), mac=dev.get("mac"), driver=drv["driver"],
            ppd_path=drv["ref"], driver_id=drv["driver_id"], driver_name=drv["driver_name"], online=1,
            last_seen=time.time(), status_json="{}",
        )
        if meta:
            meta.setdefault("make_model", dev.get("make_model", ""))
            self._apply_meta(pid, meta)
        self._fails.pop(pid, None)
        self.db.log("replaced", f"Replaced {p['make_model'] or 'device'} at {addr(p['host'], p['port'])} with "
                                f"{dev.get('make_model') or 'device'} at {addr(dev['host'], conn['port'])}. "
                                f"{p['name']} keeps its name on every computer.", printer_id=pid)
        self._driver_warning(p["name"], drv, pid)
        self.check(pid, allow_relocate=False)

    def reconfigure(self, pid: int, conn: dict[str, Any], drv: dict[str, Any],
                    meta: dict[str, Any] | None = None) -> None:
        """Change how TrakoRi talks to the same device: connection type and/or driver."""
        p = self._get(pid)
        self._validate(conn, drv)
        uri = device_uri(conn["protocol"], p["host"], conn["port"], p["ipp_path"], conn["lpd_queue"])
        self.cups.update_device(p["queue"], uri, drv["driver"], drv["ref"])
        self.db.update_printer(pid, protocol=conn["protocol"], port=conn["port"], lpd_queue=conn["lpd_queue"],
                               driver=drv["driver"], ppd_path=drv["ref"], driver_id=drv["driver_id"],
                               driver_name=drv["driver_name"])
        if meta:
            meta.setdefault("make_model", p["make_model"])
            self._apply_meta(pid, meta)
        label = drv["driver_name"] or DRIVER_LABELS.get(drv["driver"], drv["driver"])
        self.db.log("driver", f"{p['name']} now prints over {protocol_label(conn['protocol'], conn['port'])} using {label}",
                    printer_id=pid)
        self._driver_warning(p["name"], drv, pid)

    def as_device(self, p: dict[str, Any]) -> dict[str, Any]:
        """A printer's stored details in the shape the connection helpers expect."""
        return {"host": p["host"], "ipp_port": p.get("ipp_port"), "ipp_path": p.get("ipp_path"),
                "protocol": p["protocol"], "make_model": p["make_model"], "raw_ports": [],
                "driverless": p["driver"] == "everywhere"}

    def remove_printer(self, pid: int) -> None:
        p = self._get(pid)
        try:
            self.cups.delete_queue(p["queue"])
        except CupsError as e:
            if "does not exist" not in str(e).lower() and "not found" not in str(e).lower():
                raise
        self.db.delete_printer(pid)
        self._sync_publish()
        self.db.log("removed", f"Removed {p['name']}")

    def test_print(self, pid: int) -> str:
        p = self._get(pid)
        pdf = testpage.build(p["name"], p["make_model"], p["uri"], f"{netinfo.hostname()} ({netinfo.local_ip()})",
                             p["driver_label"])
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            f.write(pdf)
            path = f.name
        try:
            job = self.cups.print_file(p["queue"], path, f"TrakoRi test page: {p['name']}")
        finally:
            Path(path).unlink(missing_ok=True)
        self.db.log("test-print", f"Sent a test page to {p['name']} (job {job})", printer_id=pid)
        return job

    # --------------------------------------------------------------- driver library
    @property
    def driver_dir(self) -> Path:
        d = self.config.data_dir / "drivers"
        d.mkdir(parents=True, exist_ok=True)
        return d

    @property
    def staging_dir(self) -> Path:
        d = self.config.data_dir / "staging"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _store_ppd(self, info: "drivers.PPDInfo", source: str) -> int:
        data = drivers.read_ppd_bytes(info.path)
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", info.display)[:70] or "driver"
        target = self.driver_dir / f"{info.sha}_{safe}.ppd"
        target.write_bytes(data)
        info = drivers.parse_ppd(data, str(target))  # re-check filters against this hub
        did = self.db.add_driver(info.display, info.manufacturer, "ppd", str(target), source,
                                 info.missing_filters)
        self.db.log("driver", f"Added driver {info.display} to the library")
        return did

    def _store_windows_package(self, info: dict[str, Any], source: str) -> int:
        import json
        src = Path(str(info["path"]))
        safe_id = re.sub(r"[^A-Za-z0-9._-]+", "_", str(info["id"]))[:40] or "windows"
        target = self.driver_dir / f"{info['sha']}_{safe_id}.zip"
        if src.resolve() != target.resolve():
            if src.suffix.lower() == ".zip":
                shutil.copyfile(src, target)
            else:
                # Keep a single .inf as a zip so the library has one file to install later.
                import zipfile
                with zipfile.ZipFile(target, "w") as archive:
                    archive.write(src, src.name)
        detail = {key: info.get(key) for key in ("id", "package", "files", "present", "missing", "features", "inf")}
        did = self.db.add_driver(str(info["package"]), str(info["brand"]), "windows", str(target), source, [],
                                 json.dumps(detail))
        self.db.log("driver", f"Added Windows driver {info['package']} to the library")
        return did

    def import_driver_file(self, filename: str, data: bytes) -> list[int]:
        """Synchronous import for small files (a single .ppd or a Windows package). Returns library ids."""
        work = self.staging_dir / f"inline-{secrets.token_hex(6)}"
        work.mkdir()
        try:
            src = work / (re.sub(r"[^A-Za-z0-9._-]+", "_", Path(filename).name) or "driver.ppd")
            src.write_bytes(data)
            windows = winpackages.inspect_file(src)
            if windows:
                return [self._store_windows_package(windows, Path(filename).name)]
            try:
                found = drivers.extract_ppds(src, work / "out")
            except drivers.DriverError as e:
                raise ValueError(str(e)) from e
            if not found:
                raise ValueError("No printer driver was found in that file. Upload the Windows package "
                                 "(.inf, .cat, and .dll), or a PPD.")
            if len(found) > 1:
                return [0] * len(found)  # caller reports "too many"; use the Drivers page for packages
            return [self._store_ppd(found[0], Path(filename).name)]
        finally:
            drivers.cleanup(work)

    def start_driver_import(self, url: str | None = None, upload: tuple[str, bytes] | None = None) -> str:
        """Background import (downloads and big packages). Poll driver_job(token)."""
        token = secrets.token_urlsafe(8)
        job: dict[str, Any] = {"state": "running", "step": "Starting", "candidates": [], "error": None,
                               "source": url or (upload[0] if upload else ""), "received": 0, "total": 0,
                               "added": [], "started": time.time()}
        self.driver_jobs[token] = job
        # Keep only recent jobs in memory.
        for t in [t for t, j in self.driver_jobs.items() if time.time() - j["started"] > 3600]:
            drivers.cleanup(self.staging_dir / t)
            self.driver_jobs.pop(t, None)
        threading.Thread(target=self._driver_import_worker, args=(token, url, upload), daemon=True).start()
        return token

    def _driver_import_worker(self, token: str, url: str | None, upload: tuple[str, bytes] | None) -> None:
        job = self.driver_jobs[token]
        work = self.staging_dir / token
        work.mkdir(parents=True, exist_ok=True)
        try:
            if url:
                job["step"] = "Downloading"
                src = drivers.download(url, work, progress=job)
            else:
                assert upload is not None
                src = work / (re.sub(r"[^A-Za-z0-9._-]+", "_", Path(upload[0]).name) or "driver.bin")
                src.write_bytes(upload[1])
            job["step"] = "Unpacking"
            windows = winpackages.inspect_file(src)
            if windows:
                source = url or upload[0]  # type: ignore[index]
                job["added"] = [self._store_windows_package(windows, source)]
                job["state"] = "added"
                return
            found = drivers.extract_ppds(src, work / "ppds")
            src.unlink(missing_ok=True)
            if not found:
                raise drivers.DriverError("No printer driver was found in that file. Upload the Windows package "
                                          "(.inf, .cat, and .dll), or a PPD.")
            source = url or upload[0]  # type: ignore[index]
            if len(found) == 1:
                job["added"] = [self._store_ppd(found[0], source)]
                job["state"] = "added"
            else:
                job["candidates"] = [c.to_dict() for c in found]
                job["state"] = "choose"
        except (drivers.DriverError, ValueError) as e:
            job.update(state="error", error=str(e))
        except Exception as e:
            log.exception("driver import failed")
            job.update(state="error", error=f"The driver package couldn't be read: {e}")
        finally:
            if job["state"] != "choose":  # keep unpacked files only while the technician is choosing
                drivers.cleanup(work)

    def driver_job(self, token: str) -> dict[str, Any] | None:
        return self.driver_jobs.get(token)

    def add_from_job(self, token: str, shas: list[str]) -> list[int]:
        job = self.driver_jobs.get(token)
        if not job or job["state"] != "choose":
            raise ValueError("That driver package has expired. Add it again.")
        chosen = [c for c in job["candidates"] if c["sha"] in set(shas)]
        if not chosen:
            raise ValueError("Tick at least one driver to add.")
        ids = []
        for c in chosen:
            info = drivers.parse_ppd(drivers.read_ppd_bytes(c["path"]), c["path"])
            ids.append(self._store_ppd(info, job["source"]))
        job.update(state="added", added=ids)
        drivers.cleanup(self.staging_dir / token)
        return ids

    def add_builtin_driver(self, ref: str, name: str) -> int:
        did = self.db.add_driver(name, name.split()[0] if name else "", "model", ref, "Built-in", [])
        return did

    def delete_driver(self, did: int) -> None:
        d = self.db.driver(did)
        if not d:
            return
        if d["used_by"]:
            raise ValueError(f"{d['name']} is used by {', '.join(d['used_by'])}. Change their driver first.")
        if d["kind"] in ("ppd", "windows") and str(self.driver_dir) in d["ref"]:
            Path(d["ref"]).unlink(missing_ok=True)
        self.db.delete_driver(did)
        self.db.log("driver", f"Removed driver {d['name']} from the library")

    def search_builtin(self, query: str) -> list[dict[str, str]]:
        return search_models(self.cups.models(), query)

    def suggest_builtin(self, make_model: str, limit: int = 4) -> list[dict[str, str]]:
        """Built-in drivers for this model, found by its model number (e.g. 'C4500')."""
        tokens = re.findall(r"[A-Za-z0-9-]+", make_model or "")
        numbers = [t for t in tokens if any(c.isdigit() for c in t)]
        if not numbers:
            return []
        brand = next((b for b in KNOWN_BRANDS if b.lower() in (make_model or "").lower()), "")
        hits = search_models(self.cups.models(), f"{brand} {numbers[-1]}".strip(), limit)
        if not hits and brand:
            hits = search_models(self.cups.models(), numbers[-1], limit)
        return hits[:limit]

    def _get(self, pid: int) -> dict[str, Any]:
        p = self.printer(pid)
        if not p:
            raise ValueError("That printer no longer exists.")
        return p

    # --------------------------------------------------------------- monitoring
    def check(self, pid: int, allow_relocate: bool = True) -> dict[str, Any] | None:
        p = self.db.printer(pid)
        if not p:
            return None
        # Resume a paused queue even while the copier is off, so new jobs wait instead of being rejected.
        self.heal_accepting(p)
        attrs = discovery.probe_known(p["host"], p["port"], p["ipp_path"], p["protocol"],
                                      ipp_port=p.get("ipp_port"))

        # Something answered, but is it the *same* device? (DHCP may have given its IP to another printer.)
        if attrs and p["uuid"] and ipp.uuid_of(attrs) and ipp.uuid_of(attrs) != p["uuid"]:
            self.record("identity", f"A different device now answers at {p['host']}; looking for "
                                    f"{p['name']} elsewhere", level="warn", printer_id=pid)
            attrs = None

        if attrs is not None:
            self.heal_queue(p)  # recreate a missing queue only once the device answers
            self._on_seen(p, attrs)
        else:
            fails = self._fails.get(pid, 0) + 1
            self._fails[pid] = fails
            if fails >= OFFLINE_AFTER_FAILS and p["online"]:
                self.db.update_printer(pid, online=0)
                self.record("offline", f"{p['name']} is not responding at {addr(p['host'], p['port'])}", level="error",
                            printer_id=pid)
            if allow_relocate and fails >= OFFLINE_AFTER_FAILS:
                self.relocate_missing()
        return self.printer(pid)

    def heal_accepting(self, p: dict[str, Any]) -> None:
        """Re-enable a queue CUPS paused. Skip this while storage is too low to take more jobs."""
        if self.db.get_setting("disk_hold") == "1":
            return
        state = self.cups.queue_state(p["queue"])
        if state.get("exists") is not True or state.get("enabled", True):
            return
        try:
            self.cups.enable(p["queue"])
            self.record("repaired", f"Resumed {p['name']} after the print system paused it", level="warn",
                        printer_id=p["id"])
        except CupsError as e:
            self.record("repaired", f"Could not resume {p['name']}: {e}", level="error", printer_id=p["id"])

    def heal_queue(self, p: dict[str, Any]) -> None:
        """
        Recreate a queue that vanished (manual change, restored card) once the device answers.
        Pausing is handled separately, so an offline copier does not stop the hub accepting jobs.
        A busy or unreachable CUPS is never treated as "missing".
        """
        state = self.cups.queue_state(p["queue"])
        if state.get("exists") is None:
            return
        try:
            if state["exists"] is False:
                if p["queue"] in self.cups.queues(strict=True):
                    return  # contradictory answers: wait for the next cycle
                uri = device_uri(p["protocol"], p["host"], p["port"], p["ipp_path"], p.get("lpd_queue"))
                self.cups.create_queue(p["queue"], p["name"], p["location"], uri, p["driver"], p["ppd_path"])
                self.record("repaired", f"Recreated the missing print queue for {p['name']}", level="warn",
                            printer_id=p["id"])
        except CupsError as e:
            self.record("repaired", f"Could not repair {p['name']}: {e}", level="error", printer_id=p["id"])

    def _on_seen(self, p: dict[str, Any], attrs: dict[str, Any]) -> None:
        pid = p["id"]
        self._fails.pop(pid, None)
        self._relocate_after.pop(pid, None)
        has_ipp = bool(attrs)
        status = {**ipp.state_summary(attrs), "supplies": ipp.supplies(attrs)} if has_ipp else {"state": "idle",
                                                                                                "reasons": []}
        pages = self._page_count(p["host"], attrs if has_ipp else {})
        if pages is not None:
            status["pages"] = pages
        old_reasons = set((p.get("status") or {}).get("reasons", []))
        new_reasons = set(status.get("reasons", []))
        fields: dict[str, Any] = {"status": status, "last_seen": time.time()}
        if not p["online"]:
            fields["online"] = 1
            self.db.log("online", f"{p['name']} is back online", printer_id=pid)
        if attrs and not p["uuid"] and ipp.uuid_of(attrs):
            fields["uuid"] = ipp.uuid_of(attrs)
        self.db.update_printer(pid, **fields)

        for r in sorted(new_reasons - old_reasons):
            if r.endswith("-report"):
                continue
            level = "error" if r.endswith("-error") else "warn"
            self.record("alert", f"{p['name']}: {reason_text(r)}", level=level, printer_id=pid)
        # Low-supply alerts fire when a level crosses the threshold, compared with the last reading,
        # so restarts don't repeat them.
        previous = {x["name"]: x.get("level") for x in (p.get("status") or {}).get("supplies", [])}
        for sup in status.get("supplies", []):
            lvl, before = sup["level"], previous.get(sup["name"])
            if lvl is not None and lvl <= LOW_SUPPLY_PCT and (before is None or before > LOW_SUPPLY_PCT):
                if before is None and p.get("status"):
                    continue  # first reading after a status reset: already low, avoid a duplicate
                self.record("supply", f"{p['name']}: {sup['name']} at {lvl}%", level="warn", printer_id=pid)

    def relocate_missing(self, force: bool = False) -> list[str]:
        """
        Find printers that stopped answering at their known IP and look for them elsewhere on the
        network by identity (uuid > serial > mac). If found, repoint the CUPS queue. This is what
        makes DHCP address changes invisible to employees.
        """
        now = time.time()
        missing = [p for p in self.db.printers()
                   if self._fails.get(p["id"], 0) >= OFFLINE_AFTER_FAILS or not p["online"]]
        if not missing or not any(p["uuid"] or p["serial"] or p["mac"] for p in missing):
            return []
        # The first time a printer goes missing, search immediately. Later searches wait.
        due = missing if force else [p for p in missing if now >= self._relocate_after.get(p["id"], 0)]
        if not due:
            return []
        devs = discovery.discover(extra_targets=self.config.extra_targets, do_sweep=not self.config.no_sweep,
                                  mdns_seconds=0 if self.config.no_sweep else 3.0,
                                  snmp_community=self.snmp_community(), extra_hosts=self.extra_scan_hosts())
        for p in due:
            self._relocate_after[p["id"]] = now + RELOCATE_EVERY_S
        moved = []
        for p in due:
            dev = next((d for d in devs if d.matches(p["uuid"], p["serial"], p["mac"])), None)
            if not dev or (dev.host == p["host"] and dev.ipp_port == p.get("ipp_port")):
                continue
            # Keep the technician's connection choice: a TCP/IP printer stays on TCP/IP after it moves.
            if p["protocol"] in ("ipp", "ipps"):
                if not dev.ipp_port:
                    continue
                port, protocol = dev.ipp_port, p["protocol"]
            else:
                port, protocol = p["port"], p["protocol"]
            ipp_path = dev.ipp_path or p["ipp_path"]
            uri = device_uri(protocol, dev.host, port, ipp_path, p.get("lpd_queue"))
            try:
                self.cups.update_device(p["queue"], uri)
            except CupsError as e:
                self.record("ip-change", f"Found {p['name']} at {addr(dev.host, port)} but could not update it: {e}",
                            level="error", printer_id=p["id"])
                continue
            self.db.update_printer(p["id"], host=dev.host, port=port, ipp_path=ipp_path, ipp_port=dev.ipp_port,
                                   online=1, last_seen=time.time())
            self._fails.pop(p["id"], None)
            self._relocate_after.pop(p["id"], None)
            self.record("ip-change", f"{p['name']} moved from {addr(p['host'], p['port'])} to {addr(dev.host, port)}. "
                                     f"Updated automatically; no computers needed changes.", level="warn",
                        printer_id=p["id"])
            moved.append(p["name"])
        return moved

    def _page_count(self, host: str, attrs: dict[str, Any]) -> int | None:
        """IPP first. SNMP only on a real hub, and only when IPP didn't report a count."""
        found = ipp.page_count(attrs) if attrs else None
        if found is not None or self.config.simulate:
            return found
        try:
            raw = snmp.get(host, [snmp.OIDS["page_count"]], self.snmp_community(), timeout=0.4, retries=0)
        except (OSError, TimeoutError, ValueError, IndexError):
            return None
        value = raw.get(snmp.OIDS["page_count"])
        return value if isinstance(value, int) and value >= 0 else None

    def guard_disk(self) -> None:
        """Stop accepting jobs when the disk is nearly full, and start again when space returns."""
        free = netinfo.health().get("disk_free_pct")
        if free is None:
            return
        held = self.db.get_setting("disk_hold") == "1"
        printers = self.db.printers()
        if free < DISK_FLOOR_PCT and not held:
            for p in printers:
                try:
                    self.cups.reject(p["queue"])
                except CupsError as e:
                    log.warning("could not pause %s: %s", p["name"], e)
            self.db.set_setting("disk_hold", "1")
            self.record("disk", f"Storage is {free}% free. TrakoRi stopped accepting new jobs until space is freed.",
                        level="error")
        elif free >= DISK_FLOOR_PCT and held:
            self.db.set_setting("disk_hold", "0")
            for p in printers:
                try:
                    self.cups.accept(p["queue"])
                    self.cups.enable(p["queue"])
                except CupsError as e:
                    log.warning("could not resume %s: %s", p["name"], e)
            self.db.log("disk", "Storage recovered. TrakoRi is accepting jobs again.")

    def ensure_queue_policies(self) -> None:
        known = set(self.cups.queues())
        for p in self.db.printers():
            if p["queue"] not in known:
                continue
            try:
                self.cups.ensure_policy(p["queue"])
            except CupsError as e:
                log.warning("could not set queue limits for %s: %s", p["name"], e)

    def export_backup(self) -> bytes:
        snap = self.config.data_dir / "backup-snapshot.db"
        try:
            self.db.snapshot(snap)
            manifest = '{"version": "%s", "hub_id": "%s"}' % (VERSION, self.hub_id)
            return backup.pack(snap, [(self.driver_dir, "drivers"), (self.config.ppd_dir, "ppd")], manifest)
        finally:
            snap.unlink(missing_ok=True)

    def restore_backup(self, data: bytes) -> int:
        """Replace this hub's database and drivers, then recreate the queues. Returns how many printers."""
        work = Path(tempfile.mkdtemp(prefix="printhub-restore-"))
        rollback = work / "rollback.db"
        replaced = False
        try:
            backup.unpack(data, work / "in")
            self.db.snapshot(rollback)
            self.db.close()
            self._swap_db(work / "in" / "printhub.db")
            replaced = True
            _copy_tree(work / "in" / "drivers", self.driver_dir)
            _copy_tree(work / "in" / "ppd", self.config.ppd_dir)
            self.db = DB(self.config.db_path)
            self._retarget_driver_paths()
            count = self.reconcile_queues()
            self._sync_publish()
            self.db.log("hub", f"Restored a backup with {count} printer(s)")
            return count
        except Exception:
            if replaced and rollback.exists():
                try:
                    self._swap_db(rollback)
                except OSError:
                    log.exception("could not roll the database back")
                self.db = DB(self.config.db_path)
            raise
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def _swap_db(self, source: Path) -> None:
        target = Path(self.config.db_path)
        for extra in ("-wal", "-shm"):
            Path(str(target) + extra).unlink(missing_ok=True)
        shutil.copy2(source, target)

    def _retarget_driver_paths(self) -> None:
        """Backups store absolute paths from the hub that made them. Point those at this hub's files."""
        for driver in self.db.drivers():
            if driver["kind"] != "ppd":
                continue
            ref = Path(driver["ref"])
            if ref.exists():
                continue
            candidate = self.driver_dir / ref.name
            if candidate.exists():
                self.db.set_driver_ref(driver["id"], str(candidate))
                self.db.x("UPDATE printers SET ppd_path=? WHERE ppd_path=?", (str(candidate), driver["ref"]))
        for printer in self.db.printers():
            ppd = printer.get("ppd_path")
            if printer["driver"] == "ppd" and ppd and not Path(ppd).exists():
                candidate = self.driver_dir / Path(ppd).name
                if candidate.exists():
                    self.db.update_printer(printer["id"], ppd_path=str(candidate))

    def reconcile_queues(self) -> int:
        """Make CUPS match the database. Used after a backup is restored onto this hub."""
        existing = set(self.cups.queues())
        count = 0
        for p in self.db.printers():
            uri = device_uri(p["protocol"], p["host"], p["port"], p.get("ipp_path"), p.get("lpd_queue"))
            try:
                if p["queue"] in existing:
                    self.cups.update_device(p["queue"], uri, p["driver"], p.get("ppd_path"))
                else:
                    self.cups.create_queue(p["queue"], p["name"], p.get("location") or "", uri, p["driver"],
                                           p.get("ppd_path"))
                self.cups.ensure_policy(p["queue"])
                count += 1
            except CupsError as e:
                self.db.log("repaired", f"Could not restore the queue for {p['name']}: {e}", level="error",
                            printer_id=p["id"])
        return count

    def _sync_publish(self) -> None:
        printers = self.db.printers()
        self.ingress.sync(printers)
        self.announcer.sync(printers)

    def publish_windows_features(self) -> None:
        """Point each simple queue at the driver file that includes Windows' missing options."""
        if self.config.simulate:
            return
        try:
            existing = set(self.cups.queues())
        except CupsError:
            return
        for printer in self.db.printers():
            if (printer.get("client_mode") or "simple") == "full" or printer.get("driver") != "ppd":
                continue
            if not printer.get("ppd_path") or printer["queue"] not in existing:
                continue
            try:
                uri = device_uri(printer["protocol"], printer["host"], printer["port"], printer.get("ipp_path"),
                                 printer.get("lpd_queue"))
                self.cups.update_device(printer["queue"], uri, "ppd", printer["ppd_path"])
            except CupsError:
                log.exception("could not publish Windows features for %s", printer["name"])

    def check_all(self) -> None:
        for p in self.db.printers():
            try:
                self.check(p["id"])
            except Exception:
                log.exception("check failed for %s", p["name"])
        self.announcer.sync(self.db.printers())


# ---------------------------------------------------------------------------- helpers
def _copy_tree(src: Path, dest: Path) -> None:
    if not src.exists():
        return
    dest.mkdir(parents=True, exist_ok=True)
    for path in src.rglob("*"):
        if path.is_file():
            target = dest / path.relative_to(src)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)


def model_key(make_model: str) -> str:
    """A stable key such as 'kyocera 3554ci', shared by every unit of that model."""
    tokens = re.findall(r"[A-Za-z0-9]+", make_model or "")
    numbers = [token for token in tokens if any(char.isdigit() for char in token)]
    brand = next((b for b in KNOWN_BRANDS if b.lower() in (make_model or "").lower()), "")
    if numbers:
        return f"{brand} {numbers[-1]}".strip().lower()
    return (make_model or "").strip().lower()[:80]


def addr(host: str, port: int) -> str:
    """Human-readable address; the port only appears when it's non-standard."""
    return host if port in (631, 9100, 515) else f"{host}:{port}"


def device_key(d: dict[str, Any]) -> str:
    """URL-safe identifier for a scanned device, e.g. 192.168.1.50_631."""
    return f"{d['host']}_{d['port']}"


KNOWN_BRANDS = ["Kyocera", "Ricoh", "Canon", "Sharp", "Konica Minolta", "Xerox", "HP", "Brother",
                "Lexmark", "Epson", "Toshiba", "Zebra", "Savin", "Lanier", "Develop", "Olivetti", "Samsung"]


def suggest_name(make_model: str) -> str:
    """A starting point; the technician should replace it with something like 'Main Copier'."""
    mm = (make_model or "").lower()
    for b in KNOWN_BRANDS:
        if b.lower() in mm:
            return f"{b} Printer"
    return "Office Printer"
