"""
CUPS queue management.

TrakoRi never reimplements printing; it drives CUPS through its standard
command-line tools (lpadmin, lpstat, lp, cancel, cupsctl). The key trick that
makes "Replace Printer" and IP-change repair invisible to employees:

    The CUPS *queue name* never changes. Only its device URI and driver do.

Windows clients connect to http://trakori.local:631/printers/<queue>, so as long
as the queue exists, they keep printing no matter what physical device is behind it.
"""
from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from . import ipp


class CupsError(Exception):
    pass


# 100 MB. A single runaway job should not fill the hub.
JOB_K_LIMIT = 102400

DRIVER_MODELS = {
    "everywhere": ["-m", "everywhere"],                         # IPP Everywhere (driverless)
    "generic-ps": ["-m", "drv:///sample.drv/generic.ppd"],      # most copiers accept PostScript
    "generic-pcl": ["-m", "drv:///sample.drv/generpcl.ppd"],
    "raw": ["-m", "raw"],                                       # bytes from the computer's own driver
}

DRIVER_LABELS = {
    "everywhere": "Driverless (IPP Everywhere)",
    "ppd": "Manufacturer driver",
    "model": "Built-in driver",
    "generic-ps": "Generic PostScript",
    "generic-pcl": "Generic PCL",
    "raw": "Passthrough (computer's driver)",
    "windows": "Windows driver package",
}


def friendly_error(raw: str, driver: str) -> str:
    """Translate CUPS errors into what the technician should do next."""
    low = raw.lower()
    if "unable to create ppd" in low or "does not support required ipp" in low:
        return ("This device doesn't fully support driverless printing. Choose Generic PostScript "
                "(works with most copiers) or upload the manufacturer's PPD driver.")
    if "unable to get printer attributes" in low or "unable to connect" in low or "connection refused" in low:
        return "TrakoRi couldn't reach the printer. Check it's powered on and connected, then try again."
    if "bad device-uri" in low:
        return "The printer address isn't valid. Check the IP address."
    return raw


def queue_name_for(name: str, existing: set[str]) -> str:
    """'Main Copier' -> 'Main_Copier'. CUPS names: printable, no spaces, '/', '#', or quotes."""
    base = re.sub(r"[^A-Za-z0-9_.-]+", "_", name.strip()).strip("_.-") or "Printer"
    base = base[:100]
    q, n = base, 2
    while q.lower() in {e.lower() for e in existing}:
        q = f"{base}_{n}"
        n += 1
    return q


PROTOCOL_LABELS = {
    "ipp": "IPP",
    "ipps": "IPP (encrypted)",
    "socket": "TCP/IP (raw)",
    "lpd": "LPD",
}


def device_uri(protocol: str, host: str, port: int, ipp_path: str | None = None,
               lpd_queue: str | None = None) -> str:
    hostpart = f"[{host}]" if ":" in host else host
    if protocol in ("ipp", "ipps"):
        return ipp.printer_uri(host, port, ipp_path or "ipp/print", tls=(protocol == "ipps"))
    if protocol == "socket":
        return f"socket://{hostpart}:{port or 9100}"
    if protocol == "lpd":
        portpart = "" if port in (None, 515) else f":{port}"
        return f"lpd://{hostpart}{portpart}/{lpd_queue or 'lp'}"
    raise CupsError(f"Unknown protocol {protocol}")


def protocol_label(protocol: str, port: int | None) -> str:
    if protocol == "socket":
        return f"TCP/IP (raw, port {port or 9100})"
    return PROTOCOL_LABELS.get(protocol, protocol)


def parse_models(lpinfo_output: str) -> list[dict[str, str]]:
    """Parse `lpinfo -m`, dropping translated duplicates of the same driver (de/es/fr copies)."""
    seen: dict[str, dict[str, str]] = {}
    for line in lpinfo_output.splitlines():
        ref, _, desc = line.strip().partition(" ")
        if not ref or not desc or ref in ("everywhere", "raw"):
            continue
        lang = re.search(r"/(en|de|es|fr|it|ja|nl|pt|zh_CN|zh_TW|ru|pl|cs|da|fi|ko|nb|sv|tr|hu)/", ref)
        key = desc.lower()
        prefer = lang is None or lang.group(1) == "en"
        if key not in seen or (prefer and seen[key].get("_lang") not in (None, "en")):
            seen[key] = {"ref": ref, "name": desc, "_lang": lang.group(1) if lang else None}
    out = [{"ref": v["ref"], "name": v["name"]} for v in seen.values()]
    out.sort(key=lambda m: m["name"].lower())
    return out


def search_models(models: list[dict[str, str]], query: str, limit: int = 60) -> list[dict[str, str]]:
    terms = [t for t in re.split(r"\s+", query.lower().strip()) if t]
    if not terms:
        return []
    hits = [m for m in models if all(t in m["name"].lower() for t in terms)]
    # Prefer PostScript-style drivers for copiers: they need no extra filter programs.
    hits.sort(key=lambda m: (not any(k in m["name"] for k in ("PS", "KPDL", "Postscript", "PostScript")),
                             m["name"].lower()))
    return hits[:limit]


class CupsManager:
    """Real CUPS backend."""

    simulated = False

    def _run(self, args: list[str], timeout: float = 60) -> str:
        try:
            # Force English output: queue_state() parses lpstat text.
            env = {**os.environ, "LC_ALL": "C", "LANG": "C"}
            p = subprocess.run(args, capture_output=True, text=True, timeout=timeout, env=env)
        except FileNotFoundError as e:
            raise CupsError(f"{args[0]} not found. Is CUPS installed?") from e
        except subprocess.TimeoutExpired as e:
            raise CupsError(f"{args[0]} timed out") from e
        # lpadmin prints a deprecation warning for PPD drivers on stderr; that's not a failure.
        if p.returncode != 0:
            raise CupsError((p.stderr or p.stdout).strip() or f"{args[0]} failed ({p.returncode})")
        return p.stdout

    def _driver_args(self, driver: str, ppd_path: str | None) -> list[str]:
        if driver == "ppd":
            if not ppd_path or not Path(ppd_path).exists():
                raise CupsError("Driver file is missing. Upload the manufacturer's PPD again.")
            from .features import materialize
            return ["-P", materialize(ppd_path) or ppd_path]
        if driver == "model":
            if not ppd_path:
                raise CupsError("No built-in driver was chosen.")
            return ["-m", ppd_path]
        if driver not in DRIVER_MODELS:
            raise CupsError(f"Unknown driver type {driver}")
        return DRIVER_MODELS[driver]

    _models_cache: tuple[float, list[dict[str, str]]] = (0.0, [])

    def models(self) -> list[dict[str, str]]:
        """Every driver installed in CUPS (cached: lpinfo takes seconds with large driver packages)."""
        ts, cached = CupsManager._models_cache
        if cached and time.time() - ts < 600:
            return cached
        try:
            out = self._run(["lpinfo", "-m"], timeout=120)
        except CupsError:
            return cached
        models = parse_models(out)
        CupsManager._models_cache = (time.time(), models)
        return models

    def ensure_sharing(self) -> None:
        """Share queues on the LAN. TrakoRi announces the names itself so Windows Add device can list them."""
        self._run(["cupsctl", "--share-printers", "--remote-any", "--no-remote-admin"])

    def release_discovery(self) -> None:
        """Leave the names to TrakoRi. Two announcements of “Main Office” hide the one Windows can install."""
        self._run(["cupsctl", "BrowseLocalProtocols=none"])

    def create_queue(self, queue: str, info: str, location: str, uri: str, driver: str,
                     ppd_path: str | None = None) -> None:
        existed = queue in self.queues()
        try:
            self._run(["lpadmin", "-p", queue, "-E", "-v", uri, *self._driver_args(driver, ppd_path),
                       "-D", info, "-L", location or "",
                       "-o", "printer-is-shared=true",
                       "-o", "printer-error-policy=retry-job",   # never disable the queue if the copier is off
                       "-o", f"job-k-limit={JOB_K_LIMIT}",
                       "-u", "allow:all"], timeout=90)
            self._run(["cupsenable", queue])
            self._run(["cupsaccept", queue])
        except CupsError as e:
            # lpadmin can fail after creating the queue; never leave a half-made queue behind.
            # But never delete a queue that was already there before this call.
            if not existed:
                try:
                    self._run(["lpadmin", "-x", queue])
                except CupsError:
                    pass
            raise CupsError(friendly_error(str(e), driver)) from e

    def _apply_device(self, args: list[str], driver: str | None) -> None:
        try:
            self._run(args, timeout=90)
        except CupsError as e:
            raise CupsError(friendly_error(str(e), driver or "")) from e

    def update_device(self, queue: str, uri: str, driver: str | None = None, ppd_path: str | None = None) -> None:
        args = ["lpadmin", "-p", queue, "-v", uri]
        if driver:
            args += self._driver_args(driver, ppd_path)
        self._apply_device(args, driver)
        self._run(["cupsenable", queue])
        self._run(["cupsaccept", queue])

    def set_info(self, queue: str, info: str, location: str) -> None:
        self._run(["lpadmin", "-p", queue, "-D", info, "-L", location or ""])

    def delete_queue(self, queue: str) -> None:
        self._run(["lpadmin", "-x", queue])

    def print_file(self, queue: str, path: str, title: str) -> str:
        out = self._run(["lp", "-d", queue, "-t", title, path])
        m = re.search(r"request id is (\S+)", out)
        return m.group(1) if m else out.strip()

    def print_raw(self, queue: str, path: str, title: str) -> str:
        """Submit a job the computer's driver already finished. CUPS must not rewrite it."""
        out = self._run(["lp", "-d", queue, "-o", "raw", "-t", title, path])
        m = re.search(r"request id is (\S+)", out)
        return m.group(1) if m else out.strip()

    def ensure_policy(self, queue: str) -> None:
        self._run(["lpadmin", "-p", queue, "-o", "printer-error-policy=retry-job",
                   "-o", f"job-k-limit={JOB_K_LIMIT}"])

    def reject(self, queue: str, reason: str = "TrakoRi is low on storage") -> None:
        self._run(["cupsreject", "-r", reason, queue])

    def accept(self, queue: str) -> None:
        self._run(["cupsaccept", queue])

    def jobs(self, queue: str) -> list[dict[str, Any]]:
        try:
            out = self._run(["lpstat", "-o", queue])
        except CupsError:
            return []
        jobs = []
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 3:
                jobs.append({"id": parts[0], "user": parts[1], "size": parts[2], "when": " ".join(parts[3:])})
        return jobs

    def cancel_all(self, queue: str) -> None:
        self._run(["cancel", "-a", queue])

    def enable(self, queue: str) -> None:
        self._run(["cupsenable", queue])
        self._run(["cupsaccept", queue])

    def queue_state(self, queue: str) -> dict[str, Any]:
        """exists is True, False, or None (unknown: CUPS busy or unreachable; take no action)."""
        try:
            out = self._run(["lpstat", "-p", queue], timeout=15)
        except CupsError as e:
            msg = str(e).lower()
            if "invalid destination" in msg or "does not exist" in msg or "not found" in msg:
                return {"exists": False, "error": str(e)}
            return {"exists": None, "error": str(e)}
        return {"exists": True, "enabled": "disabled" not in out, "text": out.strip()}

    def queues(self, strict: bool = False) -> list[str]:
        try:
            out = self._run(["lpstat", "-e"])
        except CupsError:
            if strict:
                raise
            return []
        return [q.strip() for q in out.splitlines() if q.strip()]


class SimulatedCups:
    """
    Stand-in for CUPS on a development laptop. Queues are stored in a JSON file.
    Test prints are sent straight to the device over IPP so the full flow is exercised.
    """

    simulated = True

    def __init__(self, data_dir: Path):
        self.path = data_dir / "simulated_cups.json"
        self._lock = threading.Lock()
        self.state: dict[str, Any] = json.loads(self.path.read_text()) if self.path.exists() else {"queues": {}}
        self._job = 100

    def _save(self) -> None:
        self.path.write_text(json.dumps(self.state, indent=2))

    def ensure_sharing(self) -> None:
        pass

    def release_discovery(self) -> None:
        pass

    def models(self):
        return parse_models("\n".join([
            "drv:///sample.drv/generic.ppd Generic PostScript Printer",
            "openprinting-ppds:0/ppd/openprinting/Kyocera/en/Kyocera_TASKalfa_5052ci.ppd Kyocera TASKalfa 5052ci (KPDL)",
            "openprinting-ppds:0/ppd/openprinting/Kyocera/de/Kyocera_TASKalfa_5052ci.ppd Kyocera TASKalfa 5052ci (KPDL)",
            "openprinting-ppds:0/ppd/openprinting/Ricoh/PS/Ricoh-IM_C4500_PS.ppd Ricoh IM C4500 PS",
            "openprinting-ppds:0/ppd/openprinting/Ricoh/PDF/Ricoh-IM_C4500_PDF.ppd Ricoh IM C4500 PDF",
            "openprinting-ppds:0/ppd/openprinting/Sharp/Sharp-MX-M350-ps.ppd Sharp MX-M350 PS",
        ]))

    def create_queue(self, queue, info, location, uri, driver, ppd_path=None):  # noqa: ANN001
        if driver in ("ppd", "windows") and (not ppd_path or not Path(ppd_path).exists()):
            raise CupsError("Driver file is missing. Upload the manufacturer's driver again.")
        with self._lock:
            self.state["queues"][queue] = {"info": info, "location": location, "uri": uri,
                                           "driver": driver, "ppd": ppd_path, "jobs": [],
                                           "enabled": True, "accepting": True, "job_k_limit": JOB_K_LIMIT}
            self._save()

    def update_device(self, queue, uri, driver=None, ppd_path=None):  # noqa: ANN001
        with self._lock:
            q = self._q(queue)
            q["uri"] = uri
            if driver:
                q["driver"], q["ppd"] = driver, ppd_path
            self._save()

    def set_info(self, queue, info, location):  # noqa: ANN001
        with self._lock:
            q = self._q(queue)
            q["info"], q["location"] = info, location
            self._save()

    def delete_queue(self, queue):  # noqa: ANN001
        with self._lock:
            self.state["queues"].pop(queue, None)
            self._save()

    def print_file(self, queue, path, title):  # noqa: ANN001
        q = self._q(queue)
        if not q.get("accepting", True):
            raise CupsError("TrakoRi is not accepting jobs right now.")
        uri = q["uri"]
        m = re.match(r"(ipps?)://([^/:]+)(?::(\d+))?/(.*)", uri)
        if m:
            scheme, host, port, ipath = m.groups()
            resp = ipp.print_job(host, int(port or 631), ipath, Path(path).read_bytes(),
                                 job_name=title, tls=(scheme == "ipps"))
            if not resp.ok:
                raise CupsError(f"Printer refused the job (IPP status 0x{resp.status_code:04x})")
        self._job += 1
        return f"{queue}-{self._job}"

    def print_raw(self, queue, path, title):  # noqa: ANN001
        q = self._q(queue)
        if not q.get("accepting", True):
            raise CupsError("TrakoRi is not accepting jobs right now.")
        uri = q["uri"]
        m = re.match(r"socket://([^/:]+):(\d+)", uri)
        if m:
            host, port = m.group(1), int(m.group(2))
            with socket.create_connection((host, port), timeout=10) as sock:
                sock.sendall(Path(path).read_bytes())
        self._job += 1
        return f"{queue}-{self._job}"

    def ensure_policy(self, queue):  # noqa: ANN001
        with self._lock:
            q = self._q(queue)
            q["job_k_limit"] = JOB_K_LIMIT
            q["error_policy"] = "retry-job"
            self._save()

    def reject(self, queue, reason="TrakoRi is low on storage"):  # noqa: ANN001
        with self._lock:
            self._q(queue)["accepting"] = False
            self._save()

    def accept(self, queue):  # noqa: ANN001
        with self._lock:
            self._q(queue)["accepting"] = True
            self._save()

    def jobs(self, queue):  # noqa: ANN001
        return []

    def cancel_all(self, queue):  # noqa: ANN001
        pass

    def enable(self, queue):  # noqa: ANN001
        with self._lock:
            q = self._q(queue)
            q["enabled"] = True
            self._save()

    def queue_state(self, queue):  # noqa: ANN001
        q = self.state["queues"].get(queue)
        if not q:
            return {"exists": False, "enabled": False, "text": "simulated"}
        return {"exists": True, "enabled": q.get("enabled", True), "text": "simulated"}

    def queues(self, strict=False):  # noqa: ANN001
        return list(self.state["queues"])

    def _q(self, queue: str) -> dict[str, Any]:
        if queue not in self.state["queues"]:
            raise CupsError(f"Queue {queue} does not exist")
        return self.state["queues"][queue]


def make_manager(simulate: bool, data_dir: Path) -> CupsManager | SimulatedCups:
    return SimulatedCups(data_dir) if simulate else CupsManager()


def wait_for_cups(timeout: float = 30) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        try:
            if subprocess.run(["lpstat", "-r"], capture_output=True, text=True, timeout=5).stdout.startswith(
                    "scheduler is running"):
                return True
        except (OSError, subprocess.SubprocessError):
            pass
        time.sleep(1)
    return False
