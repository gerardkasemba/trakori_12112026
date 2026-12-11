"""CUPS queues for a macOS or Linux host. Windows keeps using the spooler module."""
from __future__ import annotations

import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any


def _fail(message: str) -> None:
    from .spooler import SpoolerError
    raise SpoolerError(message)


def _run(args: list[str], timeout: int = 60) -> str:
    try:
        done = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        _fail(f"{args[0]} was not found. Install CUPS, then share the queue again.")
    except (OSError, subprocess.SubprocessError) as exc:
        _fail(str(exc))
    if done.returncode != 0:
        detail = (done.stderr or done.stdout or "").strip()
        _fail(detail or f"{args[0]} failed ({done.returncode})")
    return (done.stdout or "").strip()


def _queue(name: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,120}", name or ""):
        _fail("The share name can use letters, numbers, dots, and dashes.")
    return name


def spooler_running() -> bool:
    try:
        done = subprocess.run(["lpstat", "-r"], capture_output=True, text=True, timeout=8)
    except (OSError, subprocess.SubprocessError):
        return False
    return "running" in (done.stdout or "").lower()


def parse_lpstat(text: str) -> list[dict[str, Any]]:
    queues = []
    for line in text.splitlines():
        match = re.match(r"^printer\s+(\S+)\s+(.*)$", line.strip())
        if not match:
            continue
        name, rest = match.group(1), match.group(2).lower()
        paused = "disabled" in rest
        if paused:
            status = "Paused"
        elif "printing" in rest:
            status = "Printing"
        else:
            status = "Ready"
        queues.append({"name": name, "share": name, "status": status, "paused": paused, "jobs": []})
    return queues


def parse_lpq(text: str) -> dict[str, list[dict[str, Any]]]:
    """Jobs grouped by the printer name lpq printed above them."""
    current = ""
    found: dict[str, list[dict[str, Any]]] = {}
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line or line.lower().startswith("rank") or "no entries" in line.lower():
            continue
        header = re.match(r"^(\S+)\s+is\s+", line)
        if header:
            current = header.group(1)
            found.setdefault(current, [])
            continue
        parts = line.split()
        if not current or len(parts) < 4 or not parts[2].isdigit():
            continue
        document = " ".join(parts[3:-2]) if len(parts) > 5 and parts[-1] == "bytes" else " ".join(parts[3:])
        found.setdefault(current, []).append({
            "id": int(parts[2]),
            "document": document or "Document",
            "user": parts[1],
            "computer": "",
            "status": "Printing" if parts[0] == "active" else "Waiting",
            "stopped": False,
            "priority": 50,
            "pages": 0,
            "printed": 0,
            "submitted": "",
        })
    return found


def list_queues() -> list[dict[str, Any]]:
    queues = parse_lpstat(_run(["lpstat", "-p"]))
    try:
        jobs = parse_lpq(_run(["lpq", "-a"]))
    except Exception:
        jobs = {}
    for queue in queues:
        queue["jobs"] = jobs.get(queue["name"], [])
    return queues


def queue_installed(share: str) -> bool:
    try:
        _run(["lpstat", "-p", _queue(share)], timeout=15)
    except Exception:
        return False
    return True


def provision(printer: dict[str, Any], share: str) -> dict[str, Any]:
    name = _queue(share)
    ip = str(printer["ip_address"])
    port = int(printer.get("port_number") or 9100)
    uri = f"socket://{ip}:{port}"
    label = f"{printer.get('brand', '')} {printer.get('model', '')}".strip() or name
    from .spooler import SpoolerError
    driver = "IPP Everywhere"
    try:
        _run(["lpadmin", "-p", name, "-E", "-v", uri, "-m", "everywhere",
              "-D", label, "-o", "printer-is-shared=true",
              "-o", "printer-error-policy=retry-job", "-u", "allow:all"], timeout=90)
    except SpoolerError:
        driver = "Raw"
        _run(["lpadmin", "-p", name, "-E", "-v", uri, "-m", "raw",
              "-D", label, "-o", "printer-is-shared=true",
              "-o", "printer-error-policy=retry-job", "-u", "allow:all"], timeout=90)
    try:
        _run(["cupsctl", "--share-printers"])
    except SpoolerError:
        pass
    _run(["cupsenable", name])
    _run(["cupsaccept", name])
    return {
        "queue_name": name,
        "port_created": f"IP_{ip}:{port}",
        "driver_staged": driver,
        "finisher_note": "",
    }


def update_port(share: str, ip: str, port: int) -> str:
    _run(["lpadmin", "-p", _queue(share), "-v", f"socket://{ip}:{int(port)}"])
    return f"IP_{ip}:{port}"


def print_test_page(share: str) -> None:
    from .testprint import build_jpeg
    name = _queue(share)
    image = build_jpeg(name, ["TraKoRi test page"])
    with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as handle:
        handle.write(image)
        path = handle.name
    try:
        _run(["lp", "-d", name, "-t", "TraKoRi test page", path], timeout=60)
    finally:
        Path(path).unlink(missing_ok=True)


def job_action(printer: str, job_id: int, action: str, priority: int = 1) -> str:
    name = _queue(printer)
    job = f"{name}-{int(job_id)}"
    if action == "pause":
        _run(["lp", "-i", job, "-H", "hold"])
        return "Paused the job."
    if action == "resume":
        _run(["lp", "-i", job, "-H", "resume"])
        return "The job will print again."
    if action == "cancel":
        _run(["cancel", job])
        return "Removed the job."
    if action == "priority":
        level = max(1, min(100, int(priority)))
        _run(["lp", "-i", job, "-q", str(level)])
        return "This job will print next." if level >= 100 else "This job is back to normal."
    _fail("That action is not available.")
    return ""


def clear_queue(printer: str) -> str:
    _run(["cancel", "-a", _queue(printer)])
    return "Cleared the jobs waiting on this printer."


def set_queue_paused(printer: str, paused: bool) -> str:
    name = _queue(printer)
    _run(["cupsdisable", name] if paused else ["cupsenable", name])
    return "Paused this printer." if paused else "This printer will print again."
