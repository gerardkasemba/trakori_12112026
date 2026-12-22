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


def provision(printer: dict[str, Any], share: str, ppd: str = "") -> dict[str, Any]:
    name = _queue(share)
    ip = str(printer["ip_address"])
    port = int(printer.get("port_number") or 9100)
    uri = f"socket://{ip}:{port}"
    label = f"{printer.get('brand', '')} {printer.get('model', '')}".strip() or name
    from .spooler import SpoolerError
    driver = "IPP Everywhere"
    ppd_path = Path(ppd) if ppd else None
    if ppd_path and ppd_path.is_file():
        driver = str(printer.get("driver_name") or ppd_path.stem)
        _run(["lpadmin", "-p", name, "-E", "-v", uri, "-P", str(ppd_path),
              "-D", label, "-o", "printer-is-shared=true",
              "-o", "printer-error-policy=retry-job", "-u", "allow:all"], timeout=90)
    else:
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


def remove_queue(share: str) -> None:
    name = _queue(share)
    try:
        _run(["lpadmin", "-x", name], timeout=30)
    except Exception:
        return


def _device_uri(share: str) -> str:
    device = _run(["lpstat", "-v", _queue(share)], timeout=15)
    uri = device.split(":", 1)[-1].strip() if ":" in device else ""
    if not uri:
        _fail("That printer address could not be read.")
    return uri


def _queue_ppd(share: str) -> Path | None:
    path = Path(f"/etc/cups/ppd/{_queue(share)}.ppd")
    return path if path.is_file() else None


def _add_queue(name: str, uri: str, ppd: Path | None, label: str = "") -> str:
    title = label or name
    if ppd and ppd.is_file():
        _run(["lpadmin", "-p", name, "-E", "-v", uri, "-P", str(ppd),
              "-D", title, "-o", "printer-is-shared=true",
              "-o", "printer-error-policy=retry-job", "-u", "allow:all"], timeout=90)
        driver = ppd.stem
    else:
        from .spooler import SpoolerError
        driver = "IPP Everywhere"
        try:
            _run(["lpadmin", "-p", name, "-E", "-v", uri, "-m", "everywhere",
                  "-D", title, "-o", "printer-is-shared=true",
                  "-o", "printer-error-policy=retry-job", "-u", "allow:all"], timeout=90)
        except SpoolerError:
            driver = "Raw"
            _run(["lpadmin", "-p", name, "-E", "-v", uri, "-m", "raw",
                  "-D", title, "-o", "printer-is-shared=true",
                  "-o", "printer-error-policy=retry-job", "-u", "allow:all"], timeout=90)
    _run(["cupsenable", name])
    _run(["cupsaccept", name])
    return driver


def rename_queue(previous: str, name: str) -> None:
    old = _queue(previous)
    new = _queue(name)
    if old == new:
        return
    uri = _device_uri(old)
    _add_queue(new, uri, _queue_ppd(old), new)
    _run(["lpadmin", "-x", old], timeout=30)


def clone_queue(source: str, share: str) -> str:
    old = _queue(source)
    new = _queue(share)
    return _add_queue(new, _device_uri(old), _queue_ppd(old), new)


def use_ppd(share: str, ppd: str) -> str:
    name = _queue(share)
    path = Path(ppd)
    if not path.is_file():
        _fail("That Mac driver file is not on this computer.")
    return _add_queue(name, _device_uri(name), path, name)


def apply_defaults(share: str, summary: dict[str, str]) -> None:
    name = _queue(share)
    args = ["lpadmin", "-p", name]
    if summary.get("color_mode") == "MONOCHROME":
        args.extend(["-o", "ColorModel=Gray", "-o", "print-color-mode=monochrome"])
    elif summary.get("color_mode") == "COLOR":
        args.extend(["-o", "ColorModel=RGB", "-o", "print-color-mode=color"])
    sides = {
        "SIMPLEX": "one-sided",
        "DUPLEX_LONG_EDGE": "two-sided-long-edge",
        "DUPLEX_SHORT_EDGE": "two-sided-short-edge",
    }.get(summary.get("duplex") or "")
    if sides:
        args.extend(["-o", f"sides={sides}"])
    paper = {"LETTER": "Letter", "LEGAL": "Legal", "A4": "A4"}.get(summary.get("paper") or "")
    if paper:
        args.extend(["-o", f"media={paper}"])
    if len(args) > 3:
        _run(args, timeout=30)


def parse_lpoptions(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for part in text.split():
        if "=" not in part:
            continue
        key, _, value = part.partition("=")
        values[key] = value.strip("'\"")
    color = ""
    model = values.get("ColorModel") or values.get("print-color-mode") or ""
    if model.lower() in {"gray", "grey", "monochrome", "black"}:
        color = "Black and white"
    elif model:
        color = "Color"
    sides = {
        "one-sided": "One side",
        "two-sided-long-edge": "Both sides, long edge",
        "two-sided-short-edge": "Both sides, short edge",
    }.get(values.get("sides") or "", "")
    paper = values.get("media") or values.get("PageSize") or ""
    paper = {"Letter": "Letter", "Legal": "Legal", "A4": "A4", "na_letter_8.5x11in": "Letter",
             "na_legal_8.5x14in": "Legal", "iso_a4_210x297mm": "A4"}.get(paper, paper)
    shown = {}
    if color:
        shown["color_label"] = color
    if sides:
        shown["sides_label"] = sides
    if paper:
        shown["paper_label"] = paper
    return shown


def queue_settings(share: str) -> dict[str, str]:
    try:
        text = _run(["lpoptions", "-p", _queue(share)], timeout=15)
    except Exception:
        return {}
    return parse_lpoptions(text)


def finished_jobs(names: list[str]) -> list[dict[str, Any]]:
    wanted = {name.casefold() for name in names if name}
    log = Path("/var/log/cups/page_log")
    if not wanted or not log.is_file():
        return []
    rows: list[dict[str, Any]] = []
    try:
        lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    for line in lines[-400:]:
        parts = line.split()
        if len(parts) < 6:
            continue
        printer, user, job_id = parts[0], parts[1], parts[2]
        if printer.casefold() not in wanted:
            continue
        rows.append({
            "id": job_id,
            "document": "Printed job",
            "user": user,
            "computer": "",
            "printer": printer,
            "pages": parts[5] if parts[5].isdigit() else "0",
            "submitted": parts[3].strip("[]") if len(parts) > 3 else "",
        })
    rows.reverse()
    return rows[:80]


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
