"""Orchestrates discovery, provisioning, AirPrint, and IP healing."""
from __future__ import annotations

import json
import logging
import socket
import subprocess
import threading
import time
import uuid
from typing import Any

from printhub.netinfo import local_ip

from . import announce, config, devmode, discover, driverstore, fingerprint, spooler, winnet
from .power import WakeLock
from .db import DB
from .ipp_gateway import Gateway

log = logging.getLogger("trakori.engine")


def _ip_tail(ip: str) -> str:
    parts = str(ip or "").split(".")
    if len(parts) == 4 and all(part.isdigit() for part in parts):
        return f".{parts[-1]}"
    return str(ip or "")


def _toner_hold(host: str) -> str:
    """Explain a stopped copier before another test page is queued."""
    from printhub import ipp
    try:
        attrs = ipp.get_printer_attributes(host, path="ipp/print", timeout=4)
    except OSError:
        return ""
    reasons = [str(item) for item in (attrs.get("printer-state-reasons") or [])]
    empty = any("toner-empty" in item for item in reasons)
    if not empty and attrs.get("printer-state") != 5:
        return ""
    waiting = int(attrs.get("queued-job-count") or 0)
    if empty:
        text = "A toner cartridge is empty, so the copier will not print until that cartridge is replaced."
    else:
        text = "The copier is stopped, so it will not print a test page right now."
    if waiting:
        jobs = "job" if waiting == 1 else "jobs"
        text += f" It is already holding {waiting} {jobs}."
    return text


def _needs_admin(exc: BaseException) -> bool:
    text = str(exc).lower()
    return "access is denied" in text or "access was denied" in text or "0x80070005" in text


_DONE_WORDS = {"printed", "canceled", "cancelled", "aborted", "deleted", "completed"}
_ipp_paths: dict[str, tuple[float, str]] = {}
_ipp_lock = threading.Lock()
_MISSED = "The copier did not answer. Jobs still on this PC are shown here."


def _offline(printer: dict[str, Any]) -> bool:
    return int(printer.get("reachable") if printer.get("reachable") is not None else 1) == 0


def _finished(status: str) -> bool:
    parts = {piece.strip(" .,") for piece in str(status or "").lower().replace(",", " ").split()}
    return bool(parts & _DONE_WORDS)


def _job_clock(text: str) -> str:
    raw = str(text or "").strip()
    if not raw:
        return ""
    from datetime import datetime
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            stamp = datetime.strptime(raw, fmt)
        except ValueError:
            continue
        hour = stamp.hour % 12 or 12
        return f"{stamp.strftime('%b %d')}, {hour}:{stamp.minute:02d} {'AM' if stamp.hour < 12 else 'PM'}"
    return raw


def _queue_names(printer: dict[str, Any], profiles: list[dict[str, Any]]) -> list[str]:
    names: list[str] = []
    primary = str(printer.get("shared_name") or "").strip()
    if primary:
        names.append(primary)
    for row in profiles:
        share = str(row.get("share_name") or "").strip()
        if share and share not in names:
            names.append(share)
    return names


_NO_ACTIONS = {"pause": False, "resume": False, "cancel": False, "priority": False}
_ADMIN_JOB = "The copier only lets its admin change this job. Use the copier's panel."


def _job_flags(actions: dict[str, bool], *, stopped: bool, status: str, finished: bool,
               hold_while_printing: bool = True) -> dict[str, bool]:
    printing = hold_while_printing and str(status or "").lower().startswith("printing")
    return {
        "pause": bool(actions.get("pause")) and not stopped and not finished and not printing,
        "resume": bool(actions.get("resume")) and stopped and not finished,
        "cancel": bool(actions.get("cancel")) and not finished,
        "priority": bool(actions.get("priority")) and not finished,
    }


def _same_job(left: dict[str, Any], right: dict[str, Any]) -> bool:
    """The same document still in Windows and already on the copier."""
    name = " ".join(str(left.get("document") or "").split()).casefold()
    other = " ".join(str(right.get("document") or "").split()).casefold()
    when = str(left.get("submitted") or "")
    return bool(name and name == other and when and when == str(right.get("submitted") or ""))


def _merge_sending(windows_jobs: list[dict[str, Any]], copier_jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    used: set[int] = set()
    merged: list[dict[str, Any]] = []
    for job in windows_jobs:
        match = next((index for index, other in enumerate(copier_jobs) if index not in used and _same_job(job, other)), None)
        row = dict(job)
        if match is not None:
            used.add(match)
            row["status"] = "Sending to copier"
        merged.append(row)
    for index, job in enumerate(copier_jobs):
        if index not in used:
            merged.append(job)
    return merged


def _device_row(job: dict[str, Any], actions: dict[str, bool] | None = None) -> dict[str, Any]:
    status = job.get("status") or "Waiting"
    stopped = bool(job.get("held"))
    finished = _finished(str(status))
    allowed = actions if actions is not None else dict(_NO_ACTIONS)
    return {
        "id": int(job.get("id") or 0),
        "document": job.get("document") or "Document",
        "user": job.get("user") or "Unknown",
        "computer": "",
        "status": status,
        "detail": job.get("detail") or "",
        "stopped": stopped,
        "priority": int(job.get("priority") or 1),
        "pages": 0,
        "printed": 0,
        "submitted": job.get("when") or "",
        "place": "Copier",
        "printer": "",
        "kind": "copier",
        "flags": _job_flags(allowed, stopped=stopped, status=str(status), finished=finished),
    }


def _port_open(ip: str, timeout: float = 0.6) -> bool:
    try:
        with socket.create_connection((ip, 631), timeout):
            return True
    except OSError:
        return False


def _copier_job_lists(ip: str) -> dict[str, Any]:
    """Ongoing and finished jobs from one copier. A closed port returns immediately."""
    from printhub import ipp
    empty = {"ongoing": [], "history": [], "note": _MISSED}
    if not ip or not _port_open(ip):
        return empty
    now = time.monotonic()
    paths: list[str] = []
    with _ipp_lock:
        cached = _ipp_paths.get(ip)
    if cached and now - cached[0] < 600:
        paths.append(cached[1])
    for path in ("ipp/print", "ipp", "ipp/printer"):
        if path not in paths:
            paths.append(path)
    for path in paths:
        try:
            active = ipp.list_jobs(ip, path=path, timeout=2.0)
            done = ipp.list_jobs(ip, path=path, which="completed", limit=40, timeout=2.0)
        except (OSError, ipp.IPPError):
            continue
        with _ipp_lock:
            _ipp_paths[ip] = (time.monotonic(), path)
        try:
            actions = ipp.printer_job_actions(ip, path, timeout=2.0)
        except (OSError, ipp.IPPError):
            actions = dict(_NO_ACTIONS)
        return {"ongoing": active, "history": done, "note": "", "actions": actions}
    return {"ongoing": [], "history": [], "note": "The copier did not share its job list. Jobs still on this PC are shown here."}


def _read_devices(printers: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    if not printers:
        return {}
    from concurrent.futures import ThreadPoolExecutor
    found: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=min(4, len(printers))) as pool:
        futures = {
            pool.submit(_copier_job_lists, str(printer.get("ip_address") or "")): str(printer["id"])
            for printer in printers
        }
        for future, pid in futures.items():
            try:
                found[pid] = future.result()
            except Exception:
                log.exception("Could not read jobs from a copier")
                found[pid] = {"ongoing": [], "history": [], "note": _MISSED}
    return found


class Engine:
    def __init__(self, database: DB | None = None) -> None:
        self.db = database or DB(config.db_path())
        self.started = time.time()
        self.jobs: dict[str, dict[str, Any]] = {}
        self.ip = local_ip() or "127.0.0.1"
        self.advertiser = announce.Advertiser(self.ip)
        self.gateway = Gateway(config.data_dir() / "spool" / "temp", self._by_share)
        self._heal_stop = threading.Event()
        self._slp_miss: set[str] = set()
        self._device_state: dict[str, str] = {}
        self._presence_lock = threading.Lock()
        self.wake = WakeLock()

    def start(self) -> None:
        if not config.simulate() and config.is_windows():
            try:
                from . import hostacl
                hostacl.ensure()
            except Exception:
                log.exception("Could not check the data folder permissions")
        if not config.simulate():
            self.wake.acquire()
        if config.heal_enabled():
            threading.Thread(target=self._heal_loop, daemon=True).start()
        if not config.simulate():
            try:
                self.note_presence()
            except Exception:
                log.exception("Could not check which copiers are on this network")
        if not config.simulate():
            threading.Thread(target=self._bring_up, daemon=True).start()
        self.db.log("TraKoRi host started")

    def _bring_up(self) -> None:
        """Finish wake, sharing, and a short printer check after the page can open."""
        try:
            if config.ipp_enabled() and config.is_windows():
                self.gateway.start()
            from . import scans, smtprelay
            scans.provision_share(self.db)
            smtprelay.start(self.db)
            threading.Thread(target=self._scan_watch, daemon=True).start()
            from . import cloud
            threading.Thread(target=cloud.loop, args=(self, self._heal_stop), daemon=True).start()
            self._remember_host_ip()
            self.start_discovery(None, ["public"], full=False)
        except Exception:
            log.exception("The host finished starting, but a background step failed")

    def _scan_watch(self) -> None:
        from . import scans
        while not self._heal_stop.wait(15):
            try:
                scans.note_new_files(self.db)
            except Exception:
                log.exception("Scan folders could not be checked")

    def _remember_host_ip(self) -> None:
        previous = self.db.setting("host_ip")
        if previous and previous != self.ip:
            self.db.log(f"This host address changed from {previous} to {self.ip}")
            from . import copiersync
            try:
                copiersync.sync_all(self.db, self.ip)
            except Exception as exc:
                self.db.log(f"Address book was not updated after the address change: {exc}", level="error")
        self.db.set_setting("host_ip", self.ip)

    def close(self) -> None:
        self._heal_stop.set()
        self.wake.release()
        self.advertiser.close()

    def status(self) -> dict[str, Any]:
        self._trim_jobs()
        return {
            "host_name": config.host_name(),
            "mdns_hostname": config.host_name(),
            "port": config.port(),
            "ip_address": self.ip,
            "spooler_running": spooler.spooler_running(),
            "system": config.system_name(),
            "service_uptime_seconds": int(time.time() - self.started),
            "monitored_printers_count": len(self.db.printers()),
            "ipp_gateway": not self.gateway.error if config.ipp_enabled() and not config.simulate() else False,
            "ipp_error": self.gateway.error,
            "simulated": config.simulate(),
            "stay_awake": self.wake.active,
        }

    def start_discovery(self, cidr: str | None, communities: list[str], full: bool = True) -> dict[str, Any]:
        if cidr:
            from printhub.netinfo import hosts_for_subnets
            hosts_for_subnets(cidr)
        for existing in self.jobs.values():
            if existing.get("status") in ("QUEUED", "RUNNING"):
                return {
                    "job_id": existing["id"],
                    "status": existing["status"],
                    "stream_url": f"/api/ws/discovery/{existing['id']}",
                }
        job_id = "disc_" + uuid.uuid4().hex[:8]
        job: dict[str, Any] = {"id": job_id, "status": "QUEUED", "events": [], "found": 0, "candidates": []}
        self.jobs[job_id] = job

        def run() -> None:
            job["status"] = "RUNNING"

            gate = threading.Lock()

            def progress(message: str) -> None:
                with gate:
                    job["events"].append(message)
                self.db.log(message)

            try:
                rows = discover.scan(cidr, communities or ["public"], progress, full=full)
                fresh = []
                already = 0
                for row in rows:
                    serial = str(row.get("serial_number") or "")
                    mac = str(row.get("mac_address") or "")
                    if self.db.is_removed(serial, mac):
                        continue
                    known = self.db.find_existing_printer(row)
                    if known:
                        already += 1
                        current = self.db.printer(known)
                        new_ip = str(row.get("ip_address") or "")
                        if current and new_ip and new_ip != str(current.get("ip_address") or ""):
                            if current.get("status") in ("ONLINE", "PROVISIONED"):
                                self._move_printer(current, new_ip)
                            else:
                                self.db.update_ip(known, new_ip, str(current.get("port_name") or ""))
                        self.db.remember_scan(
                            known,
                            str(row.get("snmp_community") or ""),
                            str(row.get("device_uuid") or ""),
                        )
                        continue
                    fresh.append(row)
                    progress(f"New copier: {row['brand']} {row['model']} at {row['ip_address']}")
                job["found"] = len(fresh)
                job["already"] = already
                job["fresh"] = [
                    {"id": row["id"], "brand": row["brand"], "model": row["model"], "ip_address": row["ip_address"]}
                    for row in fresh
                ]
                job["candidates"] = fresh
                if fresh and already:
                    progress(f"{already} already on this host.")
                elif not fresh:
                    progress("No new copiers. The ones already on this host stayed there.")
                job["status"] = "DONE"
                job["finished_at"] = time.time()
                self._trim_jobs()
                self.db.log(f"Discovery finished with {len(fresh)} new copier(s)")
            except ValueError as exc:
                job["status"] = "ERROR"
                job["finished_at"] = time.time()
                job["error"] = str(exc)
                job["events"].append(str(exc))
                self.db.log(str(exc), level="error")
                self._trim_jobs()
            except Exception as exc:
                log.exception("discovery failed")
                job["status"] = "ERROR"
                job["finished_at"] = time.time()
                job["error"] = "The scan stopped before it finished. Try again, or type the copier's network."
                job["events"].append(job["error"])
                self.db.log(str(exc), level="error")
                self._trim_jobs()

        threading.Thread(target=run, daemon=True).start()
        return {"job_id": job_id, "status": "QUEUED", "stream_url": f"/api/ws/discovery/{job_id}"}

    def add_discovered(self, job_id: str, ids: list[str]) -> str:
        job = self.jobs.get(job_id)
        if not job or job.get("status") != "DONE":
            raise ValueError("That scan is no longer available. Scan again.")
        wanted = {str(item) for item in ids if str(item).strip()}
        chosen = [row for row in job.get("candidates") or [] if str(row.get("id") or "") in wanted]
        if not chosen:
            raise ValueError("Select a copier first.")
        saved = 0
        kept: list[dict[str, Any]] = []
        for row in job.get("candidates") or []:
            if str(row.get("id") or "") not in wanted:
                kept.append(row)
                continue
            if self.db.is_removed(str(row.get("serial_number") or ""), str(row.get("mac_address") or "")):
                continue
            row = dict(row)
            known = self.db.find_existing_printer(row)
            current = self.db.printer(known) if known else None
            new_ip = str(row.get("ip_address") or "")
            if current and new_ip and new_ip != str(current.get("ip_address") or "") and current.get("status") in ("ONLINE", "PROVISIONED"):
                if not self._move_printer(current, new_ip):
                    row["ip_address"] = current["ip_address"]
            self.db.upsert_printer(row)
            saved += 1
        job["candidates"] = kept
        job["fresh"] = [
            {"id": row["id"], "brand": row["brand"], "model": row["model"], "ip_address": row["ip_address"]}
            for row in kept
        ]
        job["found"] = len(kept)
        word = "copier" if saved == 1 else "copiers"
        return f"Added {saved} {word}."

    def _trim_jobs(self) -> None:
        """Drop finished discovery scans. The page can still read a scan that just ended."""
        now = time.time()
        for key, item in list(self.jobs.items()):
            if item.get("status") not in ("DONE", "ERROR"):
                continue
            finished = item.get("finished_at")
            if finished is not None and now - float(finished) > 30 * 60:
                self.jobs.pop(key, None)
        finished_keys = [key for key, item in self.jobs.items() if item.get("status") in ("DONE", "ERROR")]
        for key in finished_keys[:-8]:
            self.jobs.pop(key, None)

    def provision(self, printer_id: str, share: str | None, airprint: bool) -> dict[str, Any]:
        printer = self.db.printer(printer_id)
        if not printer:
            raise ValueError("That copier is not in the discovery list. Scan again.")
        previous = str(printer.get("shared_name") or "")
        from .fingerprint import clean_share_name
        share_name = clean_share_name(share or previous)
        chosen = driverstore.choose(printer) if config.is_windows() and not config.simulate() else None
        if chosen:
            printer = dict(printer)
            printer["driver_name"] = str(chosen["driver_name"])
        inf = str(chosen["path"]) if chosen else ""
        missing_driver = (
            not chosen
            and config.is_windows()
            and not config.simulate()
            and not spooler.printer_driver_installed(str(printer.get("driver_name") or ""))
        )
        if missing_driver:
            error = "Save the driver for this copier on this computer first. The shared queue needs that driver."
            result = {"queue_name": share_name, "port_created": f"IP_{printer['ip_address']}",
                      "driver_staged": printer["driver_name"]}
        elif config.is_windows() and not config.simulate() and not driverstore.is_admin():
            ok, message = driverstore.run_elevated(spooler.setup_script(printer, share_name, inf, previous))
            result = {"queue_name": share_name, "port_created": f"IP_{printer['ip_address']}",
                      "driver_staged": printer["driver_name"]}
            error = "" if ok else message
        else:
            error = ""
            result = None
            if inf:
                added, note = driverstore._pnputil(chosen["path"])
                if not added:
                    error = note or "Windows did not add the driver."
            if not error:
                try:
                    result = spooler.provision(printer, share_name, inf)
                except spooler.SpoolerError as exc:
                    error = str(exc)
            if result is None:
                result = {"queue_name": share_name, "port_created": f"IP_{printer['ip_address']}",
                          "driver_staged": printer["driver_name"]}
        self.db.mark_provisioned(
            printer_id, queue_name=result["queue_name"], port_name=result["port_created"],
            driver_name=result["driver_staged"], shared_name=share_name, error=error,
        )
        fresh = self.db.printer(printer_id) or printer
        mdns_ok = False
        if airprint and not error and not config.simulate():
            mdns_ok = self.advertiser.publish(fresh)
        self.db.log(
            f"Provisioned {share_name}" if not error else f"Could not provision {share_name}: {error}",
            level="info" if not error else "error",
        )
        return {
            "status": "SUCCESS" if not error else "ERROR",
            "queue_name": share_name,
            "port_created": result["port_created"],
            "driver_staged": result["driver_staged"],
            "mdns_registered": mdns_ok,
            "error": error,
        }

    def save_share_name(self, printer_id: str, share: str) -> str:
        """Keep the name the person typed. A later scan does not put the model name back."""
        from .fingerprint import clean_share_name
        printer = self.db.printer(printer_id)
        if not printer:
            raise ValueError("That copier is not on this host.")
        name = clean_share_name(share)
        previous = str(printer.get("queue_name") or printer.get("shared_name") or "")
        if previous != name and not config.simulate() and config.is_windows() and spooler.queue_installed(previous):
            script = spooler.rename_script(previous, name)
            if driverstore.is_admin():
                try:
                    spooler._ps(script)
                except spooler.SpoolerError as exc:
                    raise ValueError(str(exc)) from exc
            else:
                ok, message = driverstore.run_elevated(script)
                if not ok:
                    raise ValueError(message)
        self.db.set_share_name(printer_id, name)
        if previous != name:
            self.db.x(
                "UPDATE queue_profiles SET share_name=? WHERE printer_id=? AND share_name=?",
                (name, printer_id, previous),
            )
            self.db.rename_share_access(previous, name)
        self.db.log(f"Share name is {name}")
        return name

    def _queue_port(self, printer: dict[str, Any], share: str) -> str:
        port = str(printer.get("port_name") or f"IP_{printer['ip_address']}")
        if config.simulate() or not config.is_windows():
            return port
        if not spooler.queue_installed(share):
            raise ValueError("That queue is not on this computer yet. Create the shared printer first.")
        return port

    def _owned_share(self, printer: dict[str, Any], share: str) -> dict[str, Any] | None:
        if share == str(printer.get("shared_name") or ""):
            return self.db.queue_profile_by_share(share)
        profile = self.db.queue_profile_by_share(share)
        if not profile or profile["printer_id"] != printer["id"]:
            raise ValueError("That driver is not on this copier.")
        return profile

    def _remember_golden(self, printer: dict[str, Any], share: str, blob: bytes, registry: dict[str, Any]) -> int:
        summary = devmode.describe(blob)
        profile = self.db.queue_profile_by_share(share)
        profile_id = int(profile["id"]) if profile and profile["printer_id"] == printer["id"] else None
        new_id = self.db.save_golden(
            str(printer["id"]), share, blob=blob, driver_data_json=devmode.registry_json(registry),
            color_mode=summary["color_mode"], duplex=summary["duplex"], paper=summary["paper"],
            profile_id=profile_id,
        )
        self._announce_golden(printer, share, summary)
        self.db.log(f"Saved driver defaults for {share}: {summary['color_label']}, {summary['sides_label']}")
        return new_id

    def _announce_golden(self, printer: dict[str, Any], share: str, summary: dict[str, str]) -> bool:
        if config.simulate():
            return False
        shown = dict(printer)
        shown["shared_name"] = share
        shown["default_color_mode"] = summary["color_mode"]
        shown["default_duplex"] = summary["duplex"]
        return self.advertiser.publish(shown)

    def configure_defaults(self, printer_id: str, *, launch_ui: bool = False,
                           overrides: dict[str, Any] | None = None, share: str | None = None) -> dict[str, Any]:
        """Save color, sides, and paper. The driver builds the bytes. No driver window opens."""
        printer = self.db.printer(printer_id)
        if not printer:
            raise ValueError("That copier is not on this host.")
        from .fingerprint import clean_share_name
        name = clean_share_name(share or str(printer.get("shared_name") or ""))
        self._owned_share(printer, name)
        self._queue_port(printer, name)
        del launch_ui
        if not overrides:
            raise ValueError("Choose color, sides, or paper.")
        try:
            blob, registry = devmode.capture(name)
            blob = self._defaults_from_ticket(name, blob, overrides)
            devmode.apply(name, blob)
            if not config.simulate() and config.is_windows():
                saved, registry = devmode.capture(name)
                wanted = devmode.describe(blob)
                got = devmode.describe(saved)
                for key, field in (("color_mode", "color_mode"), ("duplex", "duplex"), ("paper", "paper_size")):
                    if not overrides.get(field):
                        continue
                    if got.get(key) != wanted.get(key):
                        raise ValueError("Windows did not keep these defaults.")
                blob = saved
            self._remember_golden(printer, name, blob, registry)
        except devmode.DevModeError as exc:
            raise ValueError(str(exc)) from exc
        except OSError as exc:
            raise ValueError("Windows did not return the driver defaults.") from exc
        return {
            "status": "SUCCESS",
            "printer_id": printer_id,
            "devmode_size_bytes": len(blob),
            "registry_keys_captured": devmode.registry_count(registry),
            "synced_to_spooler_level_8": True,
            "summary": devmode.describe(blob),
        }

    def _defaults_from_ticket(self, share: str, base: bytes, overrides: dict[str, Any]) -> bytes:
        """Ask the driver to build the default bytes. A stand-in is used in tests."""
        from . import printticket
        selected: list[dict[str, str]] = []
        color = str(overrides.get("color_mode") or "")
        if color == "COLOR":
            selected.append({"feature": "PageOutputColor", "option": "Color"})
        elif color == "MONOCHROME":
            selected.append({"feature": "PageOutputColor", "option": "Monochrome"})
        sides = {
            "SIMPLEX": "OneSided",
            "DUPLEX_LONG_EDGE": "TwoSidedLongEdge",
            "DUPLEX_SHORT_EDGE": "TwoSidedShortEdge",
        }
        duplex = str(overrides.get("duplex") or "")
        if duplex in sides:
            selected.append({"feature": "JobDuplexAllDocumentsContiguously", "option": sides[duplex]})
        papers = {"LETTER": "NorthAmericaLetter", "LEGAL": "NorthAmericaLegal", "A4": "ISOA4"}
        paper = str(overrides.get("paper_size") or "")
        if paper in papers:
            selected.append({"feature": "PageMediaSize", "option": papers[paper]})
        if not selected:
            return devmode.mutate(base, overrides)
        try:
            return printticket.devmode_for(share, printticket.read_capabilities(share), selected, base)
        except printticket.PrintTicketError:
            return devmode.mutate(base, overrides)

    def push_defaults(self, printer_id: str, share: str | None = None) -> dict[str, Any]:
        """Write the stored defaults back onto the queue and publish the AirPrint record."""
        printer = self.db.printer(printer_id)
        if not printer:
            raise ValueError("That copier is not on this host.")
        name = share or str(printer.get("shared_name") or "")
        profile = self._owned_share(printer, name)
        blob = bytes(profile["devmode_blob"]) if profile and profile.get("devmode_blob") else b""
        if not blob:
            raise ValueError("Edit default settings before sending them out again.")
        try:
            registry = json.loads(str(profile.get("driver_data_json") or "{}"))
        except json.JSONDecodeError:
            registry = {}
        if not isinstance(registry, dict):
            registry = {}
        try:
            devmode.apply(name, blob)
            devmode.write_registry(name, registry)
        except devmode.DevModeError as exc:
            raise ValueError(str(exc)) from exc
        summary = devmode.describe(blob)
        self._announce_golden(printer, name, summary)
        return {
            "status": "SUCCESS",
            "printer_id": printer_id,
            "spooler_notified": True,
            "zeroconf_txt_record": devmode.txt_record(summary, note=f"{printer['brand']} {printer['model']}"),
        }

    def duplicate_queue(self, printer_id: str, new_shared_name: str, overrides: dict[str, Any] | None = None,
                        source_share: str | None = None, prepared: bytes | None = None) -> dict[str, Any]:
        """A second shared queue on the same port and driver, with the same trays and finisher."""
        printer = self.db.printer(printer_id)
        if not printer:
            raise ValueError("That copier is not on this host.")
        from .fingerprint import clean_share_name
        source = source_share or str(printer.get("shared_name") or "")
        self._owned_share(printer, source)
        name = clean_share_name(new_shared_name)
        if self.db.share_taken(name):
            raise ValueError("That share name is already used.")
        port = self._queue_port(printer, source)
        profile = self.db.queue_profile_by_share(source)
        blob = bytes(profile["devmode_blob"]) if profile and profile.get("devmode_blob") else b""
        registry: dict[str, Any] = {}
        if blob and profile:
            try:
                loaded = json.loads(str(profile.get("driver_data_json") or "{}"))
                registry = loaded if isinstance(loaded, dict) else {}
            except json.JSONDecodeError:
                registry = {}
        if not blob:
            try:
                blob, registry = devmode.capture(source)
            except devmode.DevModeError as exc:
                raise ValueError(str(exc)) from exc
        live = ""
        copied = False
        try:
            if prepared:
                blob = prepared
            elif overrides:
                blob = devmode.mutate(blob, overrides)
            try:
                live = spooler.clone_queue(source, name)
                copied = devmode.copy_driver_data(source, name, registry)
                devmode.apply(name, blob)
            except (spooler.SpoolerError, PermissionError) as exc:
                if not _needs_admin(exc):
                    raise
                devmode.install_duplicate(source, name, blob)
                spooler.remember_queue(name, True)
                live = spooler.queue_driver(name) or live
                if not live:
                    time.sleep(0.6)
                    live = spooler.queue_driver(name) or live
                copied = True
            if live:
                self.db.x("UPDATE printers SET driver_name=? WHERE id=?", (live, printer_id))
                printer = dict(printer)
                printer["driver_name"] = live
        except (devmode.DevModeError, spooler.SpoolerError, PermissionError, OSError) as exc:
            if name != source:
                try:
                    spooler.remove_queue(name)
                except spooler.SpoolerError:
                    pass
            raise ValueError(str(exc)) from exc
        new_id = self._remember_golden(printer, name, blob, registry)
        self.db.copy_share_access(source, name)
        summary = devmode.describe(blob)
        announced = self._announce_golden(printer, name, summary)
        self.db.log(f"Duplicated {source} as {name}")
        return {
            "status": "CREATED",
            "cloned_printer_id": f"{printer_id}_var{int(new_id):02d}",
            "parent_printer_id": printer_id,
            "shared_name": name,
            "port_name": port,
            "driver_name": str(printer.get("driver_name") or ""),
            "accessories_cloned": copied,
            "mdns_announced": announced,
        }

    def _drop_queue(self, share: str) -> None:
        if not share:
            return
        if not config.simulate() and config.is_windows():
            try:
                spooler.remove_queue(share)
            except spooler.SpoolerError as exc:
                ok, message = driverstore.run_elevated(
                    f"$q={spooler._quote(share)}; "
                    "if (Get-Printer -Name $q -ErrorAction SilentlyContinue) { Remove-Printer -Name $q }"
                )
                if not ok:
                    raise ValueError(message or str(exc)) from exc
        self.advertiser.withdraw(share)

    def remove_driver(self, printer_id: str, profile_id: int) -> str:
        """Take one shared driver off this computer. The copier stays in the list."""
        printer = self.db.printer(printer_id)
        if not printer:
            raise ValueError("That copier is not on this host.")
        profile = None
        if profile_id == 0:
            share = str(printer.get("shared_name") or "")
            profile = self.db.queue_profile_by_share(share)
            if profile and profile["printer_id"] != printer_id:
                profile = None
        else:
            profile = self.db.queue_profile(profile_id)
            if not profile or profile["printer_id"] != printer_id:
                raise ValueError("That driver is not on this copier.")
            share = str(profile["share_name"] or "")
        if not share:
            raise ValueError("That driver is not on this computer.")
        if share == str(printer.get("shared_name") or ""):
            raise ValueError("The original driver stays on this copier.")
        self._drop_queue(share)
        self.db.clear_share_access(share)
        if profile:
            self.db.delete_queue_profile(int(profile["id"]))
        self.db.log(f"Removed driver {share}")
        return share

    def remove_copier(self, printer_id: str) -> str:
        """Take the copier and every shared driver off this computer."""
        printer = self.db.printer(printer_id)
        if not printer:
            raise ValueError("That copier is not on this host.")
        shares: list[str] = []
        primary = str(printer.get("shared_name") or "")
        if primary:
            shares.append(primary)
        for row in self.db.queue_profiles(printer_id):
            name = str(row.get("share_name") or "")
            if name and name not in shares:
                shares.append(name)
        for share in shares:
            self._drop_queue(share)
            self.db.clear_share_access(share)
        port = str(printer.get("port_name") or "")
        if port and not config.simulate() and config.is_windows():
            still = any(
                item["id"] != printer_id and str(item.get("port_name") or "") == port
                for item in self.db.printers()
            )
            if not still:
                spooler.remove_port(port)
        label = f"{printer['brand']} {printer['model']}".strip()
        self.db.remember_removed(str(printer.get("serial_number") or ""), str(printer.get("mac_address") or ""), label)
        self.db.delete_printer(printer_id)
        self.db.log(f"Removed {label}")
        return label

    def test_print(self, printer_id: str, share: str = "") -> str:
        """Print a test page through the driver the office chose."""
        printer = self.db.printer(printer_id)
        if not printer:
            raise ValueError("That copier is not on this host.")
        name = f"{printer['brand']} {printer['model']}".strip()
        chosen = str(share or "").strip()
        if chosen:
            self._owned_share(printer, chosen)
        else:
            chosen = str(printer.get("queue_name") or printer.get("shared_name") or "")
        label = f"{name} on {chosen}" if chosen else name
        if config.simulate():
            self.db.log(f"Test page for {label}")
            return f"Sent a test page for {label}."
        if chosen and spooler.queue_installed(chosen):
            spooler.print_test_page(chosen)
            self.db.log(f"Sent a Windows test page to {label}")
            return f"Sent a test page to {label} through the Windows driver."
        if chosen and chosen != str(printer.get("shared_name") or ""):
            raise ValueError(f"{chosen} is not on this computer yet. Create the shared printer first.")
        from printhub import ipp
        from trakori import testprint
        image = testprint.build_jpeg(name, [
            str(printer.get("ip_address") or ""),
            str(printer.get("driver_name") or ""),
        ])
        found = ipp.find_ipp_path(printer["ip_address"], timeout=4)
        if not found:
            if driverstore.choose(printer):
                raise ValueError("The driver is on this PC. Create the shared printer, then send the test page.")
            raise ValueError("Save the driver for this copier and create the shared printer, then send the test page.")
        path, _attrs = found
        held = _toner_hold(printer["ip_address"])
        if held:
            raise ValueError(held)
        try:
            response = ipp.print_job(
                printer["ip_address"], 631, path, image,
                document_format="image/jpeg", job_name="TraKoRi test page", timeout=20,
            )
        except TimeoutError:
            held = _toner_hold(printer["ip_address"])
            raise ValueError(held or "The copier did not answer in time. If a page is already printing, wait before sending another.")
        if not response.ok:
            raise ValueError("The copier refused the test page.")
        self.db.log(f"Sent a test page to {label}")
        return f"Sent a test page to {label}. The Windows queue is not installed yet, so this page went straight to the copier."

    def print_queues(self, include_devices: bool = True) -> dict[str, Any]:
        """Jobs grouped by copier. The first paint can skip the copiers and fill them in after."""
        printers = list(self.db.printers())
        names: list[str] = []
        shares_by_id: dict[str, list[str]] = {}
        for printer in printers:
            pid = str(printer["id"])
            owned = _queue_names(printer, self.db.queue_profiles(pid))
            shares_by_id[pid] = owned
            for name in owned:
                if name not in names:
                    names.append(name)
        windows = spooler.list_queues(names) if names else []
        by_name = {str(queue.get("name") or ""): queue for queue in windows}
        from . import reach
        if include_devices:
            self.note_presence()
        live = []
        if not config.simulate():
            for printer in printers:
                if self._device_state.get(str(printer["id"])) == "OFFLINE" or (
                    str(printer["id"]) not in self._device_state and _offline(printer)
                ):
                    continue
                if str(printer.get("ip_address") or ""):
                    live.append(printer)
        devices = _read_devices(live) if include_devices else {}
        copiers = []
        for printer in printers:
            pid = str(printer["id"])
            word = self._device_state.get(pid, "")
            offline = word == "OFFLINE" or (not word and _offline(printer))
            queues = [by_name[name] for name in shares_by_id.get(pid, []) if name in by_name]
            windows_ongoing: list[dict[str, Any]] = []
            history: list[dict[str, Any]] = []
            for queue in queues:
                waiting = 0
                for job in queue.get("jobs") or []:
                    finished = _finished(str(job.get("status") or ""))
                    if not finished:
                        waiting += 1
                    row = dict(job)
                    row["printer"] = queue["name"]
                    row["place"] = f"This PC – {queue['name']}"
                    row["kind"] = "windows"
                    row["detail"] = ""
                    row["submitted"] = _job_clock(str(job.get("submitted") or ""))
                    row["flags"] = _job_flags(
                        {"pause": True, "resume": True, "cancel": True, "priority": True},
                        stopped=bool(job.get("stopped")),
                        status=str(job.get("status") or ""),
                        finished=finished,
                        hold_while_printing=False,
                    )
                    if finished:
                        history.append(row)
                    else:
                        windows_ongoing.append(row)
                queue["waiting"] = waiting
                if waiting == 1:
                    queue["clear_prompt"] = f"Delete the job waiting on {queue['name']}?"
                elif waiting == 0:
                    queue["clear_prompt"] = f"Delete every job waiting on {queue['name']}?"
                else:
                    queue["clear_prompt"] = f"Delete all {waiting} jobs waiting on {queue['name']}?"
            device = devices.get(pid) if include_devices else None
            copier_ongoing: list[dict[str, Any]] = []
            note = ""
            if offline:
                note = "This copier is offline, so this page did not wait for it."
            elif not include_devices:
                note = "Reading this copier's jobs."
            elif device:
                note = str(device.get("note") or "")
                allowed = device.get("actions") or dict(_NO_ACTIONS)
                for job in device.get("ongoing") or []:
                    row = _device_row(job, allowed)
                    if _finished(row["status"]):
                        history.append(row)
                    else:
                        copier_ongoing.append(row)
                for job in device.get("history") or []:
                    history.append(_device_row(job, allowed))
            ongoing = _merge_sending(windows_ongoing, copier_ongoing)
            label = f"{printer.get('brand') or ''} {printer.get('model') or ''}".strip() or pid
            copiers.append({
                "id": pid,
                "name": label,
                "ip": str(printer.get("ip_address") or ""),
                "offline": offline,
                "status": word,
                "status_tone": reach.tone(word) if word else "",
                "queues": queues,
                "ongoing": ongoing,
                "history": history,
                "note": note,
            })
        copiers.sort(key=lambda item: (bool(item["offline"]), str(item["name"]).lower()))
        from datetime import datetime
        updated = _job_clock(datetime.now().strftime("%Y-%m-%d %H:%M"))
        return {"windows": windows, "devices": [], "copiers": copiers, "updated": updated}

    def device_job_action(self, printer_id: str, job_id: int, action: str, priority: int = 1) -> str:
        if action not in {"pause", "resume", "cancel", "priority", "next", "normal", "clear"}:
            raise ValueError("That action is not available.")
        if action == "next":
            priority = 100
        elif action == "normal":
            priority = 50
        if config.simulate():
            if action == "pause":
                return "Paused the job."
            if action in {"next", "normal", "priority"}:
                return "This job will print next." if int(priority) >= 100 else "This job is back to normal."
            if action == "cancel":
                return "Removed the job from the copier."
            return "The job will print again."
        printer = self.db.printer(printer_id)
        if not printer:
            raise ValueError("That copier is not on this host.")
        from printhub import ipp
        found = ipp.find_ipp_path(printer["ip_address"], timeout=4)
        if not found:
            raise ValueError("The copier did not answer.")
        path = found[0]
        host = printer["ip_address"]
        try:
            allowed = ipp.printer_job_actions(host, path, timeout=2.0)
        except (OSError, ipp.IPPError):
            allowed = dict(_NO_ACTIONS)
        needed = "priority" if action in {"next", "normal", "priority"} else action
        if action != "clear" and not allowed.get(needed):
            raise ValueError(_ADMIN_JOB)
        try:
            if action == "clear":
                if not allowed.get("cancel"):
                    raise ValueError(_ADMIN_JOB)
                for job in ipp.list_jobs(host, path=path):
                    ipp.cancel_job(host, int(job["id"]), path)
                return "Cleared the jobs on the copier."
            if action == "cancel":
                ipp.cancel_job(host, int(job_id), path)
                return "Removed the job from the copier."
            if action == "pause":
                ipp.hold_job(host, int(job_id), path)
                return "Paused the job."
            if action == "resume":
                ipp.release_job(host, int(job_id), path)
                return "The job will print again."
            level = max(1, min(100, int(priority)))
            ipp.set_job_priority(host, int(job_id), level, path)
        except ipp.IPPError as exc:
            self.db.log(
                f"The copier refused a job change ({exc.code:#06x})." if exc.code else str(exc),
                level="error",
            )
            raise ValueError(str(exc) or _ADMIN_JOB) from exc
        return "This job will print next." if level >= 100 else "This job is back to normal."

    def _by_share(self, share: str) -> dict[str, Any] | None:
        return self.db.printer_by_share(share)

    def _heal_loop(self) -> None:
        ticks = 0
        while not self._heal_stop.wait(15):
            ticks += 1
            try:
                self.note_presence(fresh=True)
            except Exception:
                log.exception("Could not check which copiers are on this network")
            if ticks % 4 == 0:
                self.refresh_address()
                self.heal_once()
            if ticks % 40 == 0:
                self.refresh_monitors()

    def refresh_monitors(self) -> None:
        """Read meters for a couple of copiers. The page uses the last reading."""
        from . import monitor
        if config.simulate():
            return
        now = time.time()
        done = 0
        for printer in self.db.printers():
            if done >= 2:
                break
            if not monitor.due(monitor.stored(printer), now):
                continue
            try:
                monitor.refresh(self.db, printer)
            except Exception:
                log.exception("Could not read meters")
            done += 1

    def note_presence(self, fresh: bool = False) -> None:
        """Read each copier's own status. A page uses the last reading. The background pass asks again."""
        from concurrent.futures import ThreadPoolExecutor

        from . import reach
        if not self._presence_lock.acquire(blocking=False):
            return
        try:
            printers = list(self.db.printers())
            if not printers:
                return
            nets = reach.local_networks()

            def one(printer: dict[str, Any]) -> tuple[str, str]:
                try:
                    word = reach.condition(
                        str(printer.get("ip_address") or ""),
                        int(printer.get("port_number") or 9100),
                        str(printer.get("brand") or ""),
                        nets,
                        fresh=fresh,
                        community=str(printer.get("snmp_community") or "public"),
                    )
                except Exception:
                    log.exception("Could not read a copier status")
                    word = ""
                return str(printer["id"]), word

            with ThreadPoolExecutor(max_workers=8) as pool:
                found = list(pool.map(one, printers))
            by_id = {str(printer["id"]): printer for printer in printers}
            for pid, word in found:
                if not word:
                    continue
                self._apply_presence(by_id[pid], word)
        finally:
            self._presence_lock.release()

    def _apply_presence(self, printer: dict[str, Any], word: str) -> None:
        pid = str(printer["id"])
        previous_word = self._device_state.get(pid)
        self._device_state[pid] = word
        here = word != "OFFLINE"
        previous = int(printer.get("reachable") if printer.get("reachable") is not None else 1)
        if int(here) != previous:
            self.db.set_reachable(pid, here)
        if word == previous_word:
            return
        if previous_word is None and word == "Ready":
            return
        label = f"{printer.get('brand') or ''} {printer.get('model') or ''}".strip() or pid
        share = str(printer.get("shared_name") or "")
        if word == "OFFLINE":
            self.db.log(f"{label} is not on this network")
            if share and not config.simulate():
                self.advertiser.withdraw(share)
            return
        if previous_word == "OFFLINE":
            self.db.log(f"{label} is on this network again")
            fresh = self.db.printer(pid)
            if fresh and fresh.get("status") == "ONLINE" and not config.simulate():
                self.advertiser.publish(fresh)
        if word == "Sleeping":
            self.db.log(f"{label} is sleeping")
        elif word == "Ready":
            self.db.log(f"{label} is ready")
        else:
            self.db.log(f"{label}: {word}")

    def shown_printers(self) -> list[dict[str, Any]]:
        self._correct_names()
        self.note_presence()
        return [self._shown(printer) for printer in self.db.printers()]

    def _correct_names(self) -> None:
        """A Canon that answered as Unknown printer, or as iR-ADV without the brand, is still a Canon."""
        from . import fingerprint
        for printer in self.db.printers():
            if str(printer.get("brand") or "") not in {"", "Universal", "Windows"}:
                continue
            info = fingerprint.identify(str(printer.get("model") or ""), str(printer.get("mac_address") or ""))
            if info["brand"] in {"", "Universal"}:
                continue
            if info["brand"] == printer.get("brand") and info["model"] == printer.get("model"):
                continue
            self.db.rename_identity(str(printer["id"]), info["brand"], info["model"], info["driver_name"])
            self.db.log(f"{info['brand']} {info['model']} was listed under the wrong name")
        self._read_canon_models()

    def _read_canon_models(self) -> None:
        """Ask a Canon that never sent a model. Its discovery port often has the product name."""
        from . import canonslp, fingerprint
        vague = {"", "copier", "unknown printer", "unknown", "printer"}
        for printer in self.db.printers():
            model = str(printer.get("model") or "")
            brand = str(printer.get("brand") or "")
            if brand not in {"", "Universal", "Windows", "Canon"}:
                continue
            if model.lower() not in vague and "/" not in model:
                continue
            ip = str(printer.get("ip_address") or "")
            if not ip or ip in self._slp_miss:
                continue
            found = canonslp.facts(ip).get("model", "")
            if not found:
                self._slp_miss.add(ip)
                continue
            info = fingerprint.profile(found)
            if info["brand"] == "Universal":
                info = fingerprint.profile(f"Canon {found}")
            if info["brand"] == brand and info["model"] == model:
                continue
            self.db.rename_identity(str(printer["id"]), info["brand"], info["model"], info["driver_name"])
            self.db.log(f"{info['brand']} {info['model']} sent its model")

    def shown_printer(self, printer_id: str) -> dict[str, Any] | None:
        self._correct_names()
        self.note_presence()
        printer = self.db.printer(printer_id)
        return self._shown(printer) if printer else None

    def _shown(self, printer: dict[str, Any]) -> dict[str, Any]:
        shown = dict(printer)
        chosen = driverstore.choose(printer)
        if chosen:
            shown["driver_name"] = str(chosen["driver_name"])
        shown["queue_ready"] = self._queue_ready(printer)
        shown["driver_installed"] = bool(chosen) or shown["queue_ready"]
        download = fingerprint.driver_download(str(printer.get("brand") or ""), str(printer.get("model") or ""))
        shown["driver_download_url"] = download["url"]
        shown["driver_download_label"] = download["label"]
        word = self._device_state.get(str(printer["id"]), "")
        if word:
            shown["status"] = word
        elif int(shown.get("reachable") if shown.get("reachable") is not None else 1) == 0:
            shown["status"] = "OFFLINE"
        from . import reach
        shown["status_tone"] = reach.tone(str(shown.get("status") or ""))
        return shown

    def _queue_ready(self, printer: dict[str, Any]) -> bool:
        """The shared Windows queue exists, which is separate from the driver files being saved."""
        if printer.get("status") not in ("ONLINE", "PROVISIONED", "ERROR"):
            return False
        share = str(printer.get("queue_name") or printer.get("shared_name") or "")
        if not share:
            return False
        if config.simulate():
            return True
        return spooler.queue_installed(share)

    def refresh_address(self) -> None:
        """Read this PC's address again. Employee printers use the computer name, not this number."""
        current = local_ip() or self.ip
        if current == self.ip:
            return
        self.ip = current
        self.advertiser.host_ip = current
        self._remember_host_ip()
        if config.simulate():
            return
        for printer in self.db.printers():
            if printer.get("status") in ("ONLINE", "PROVISIONED"):
                self.advertiser.publish(printer)

    def heal_once(self) -> None:
        table = winnet.arp_table()
        scanned: list[dict[str, Any]] | None = None
        for printer in self.db.printers():
            if printer["status"] not in ("ONLINE", "PROVISIONED"):
                continue
            mac = (printer.get("mac_address") or "").lower()
            if not mac or mac.startswith("pending-"):
                continue
            current = next((ip for ip, found in table.items() if found == mac), None)
            if not current:
                current, scanned = self._seek_copier(printer, scanned)
            if not current or current == printer["ip_address"]:
                continue
            self._move_printer(printer, current)

    def _move_printer(self, printer: dict[str, Any], current: str) -> bool:
        """Point every Windows port for this copier at the address it is using now."""
        old = str(printer.get("ip_address") or "")
        label = f"{printer.get('brand') or ''} {printer.get('model') or ''}".strip() or str(printer.get("shared_name") or "Copier")
        shares = self._shares_on_port(printer)
        try:
            port_name = ""
            for share in shares:
                port_name = spooler.update_port(share, current, int(printer.get("port_number") or 9100))
        except spooler.SpoolerError as exc:
            self.db.log(f"{label} moved to {current}, but the port was not updated: {exc}", level="error")
            self.db.set_address_warning(
                str(printer["id"]),
                "TraKoRi could not change the Windows port. Printing still uses the old address.",
            )
            return False
        self.db.update_ip(str(printer["id"]), current, port_name)
        fresh = self.db.printer(str(printer["id"]))
        if fresh:
            self.advertiser.publish(fresh)
        self.db.log(f"{label} moved from {_ip_tail(old)} to {_ip_tail(current)}")
        return True

    def _shares_on_port(self, printer: dict[str, Any]) -> list[str]:
        """The main printer and every copy that still points at the old address."""
        names: list[str] = []
        main = str(printer.get("shared_name") or printer.get("queue_name") or "")
        if main:
            names.append(main)
        for row in self.db.queue_profiles(str(printer["id"])):
            share = str(row.get("share_name") or "")
            if share and share not in names:
                names.append(share)
        old = str(printer.get("port_name") or "")
        if old:
            for other in self.db.printers():
                if str(other.get("port_name") or "") != old:
                    continue
                share = str(other.get("shared_name") or "")
                if share and share not in names:
                    names.append(share)
        return names

    def _seek_copier(self, printer: dict[str, Any], scanned: list[dict[str, Any]] | None) -> tuple[str | None, list[dict[str, Any]] | None]:
        """Find a copier the ARP cache does not list, by MAC address or serial number."""
        mac = str(printer.get("mac_address") or "").lower()
        serial = str(printer.get("serial_number") or "").strip().lower()
        if not config.simulate():
            ip = str(printer.get("ip_address") or "")
            try:
                from .hidden import run as hidden_run
                hidden_run(["ping", "-n", "1", "-w", "400", ip], capture_output=True, timeout=3)
            except (OSError, subprocess.SubprocessError):
                pass
            seen = winnet.mac_for(ip)
            if seen and seen == mac:
                return ip, scanned
            moved = next((addr for addr, found in winnet.arp_table().items() if found == mac), None)
            if moved:
                return moved, scanned
        if scanned is None:
            from . import discover
            try:
                scanned = discover.scan(None, ["public"], full=True)
            except Exception:
                log.exception("Could not scan for a copier that left its old address")
                scanned = []
        for row in scanned:
            row_mac = str(row.get("mac_address") or "").lower()
            row_serial = str(row.get("serial_number") or "").strip().lower()
            if row_mac == mac or (serial and not serial.startswith("unknown") and row_serial == serial):
                return str(row.get("ip_address") or "") or None, scanned
        return None, scanned
