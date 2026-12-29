"""Local admin site and client install portal. No CDN. Everything is served from this host."""
from __future__ import annotations

import html
import json
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import aijobs, clientsign, cloud, computers, config, copiersmtp, copiersync, driverstore, fingerprint, gate, license, monitor, predict, printticket, scanmode, scanrelay, scans, smtprelay, spooler
from .copierbook import kyocera_certificates
from .clientos import client_platform
from .macconnect import build_pkg_and_dmg, connect_files

_COLOR_LABEL = {"MONOCHROME": "Black and white", "COLOR": "Color"}
_DUPLEX_LABEL = {
    "SIMPLEX": "One side",
    "DUPLEX_LONG_EDGE": "Both sides, long edge",
    "DUPLEX_SHORT_EDGE": "Both sides, short edge",
}
_PAPER_LABEL = {"LETTER": "Letter", "LEGAL": "Legal", "A4": "A4"}


def _show_profile(row: dict, *, virtual: bool = False) -> dict:
    shown = {key: value for key, value in row.items() if key not in {"devmode_blob", "driver_data_json", "auth_code"}}
    shown["virtual"] = virtual
    shown["captured"] = bool(row.get("devmode_blob"))
    shown["color_label"] = _COLOR_LABEL.get(str(row.get("default_color_mode") or ""), "")
    shown["sides_label"] = _DUPLEX_LABEL.get(str(row.get("default_duplex") or ""), "")
    shown["paper_label"] = _PAPER_LABEL.get(str(row.get("paper_size") or ""), "")
    return shown
from .connect import build_connect_exe, connect_all_script, connect_script, double_click_bat
from .engine import Engine

ROOT = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(ROOT / "templates"))
_ACTIVITY_PAGE = 40
_ACTIVITY_PREVIEW = 160
_OPEN_ROOTS = (
    "/queue", "/discovery", "/discover", "/printers", "/copiers", "/install", "/activity",
    "/users", "/scans", "/address-book", "/drivers", "/setup", "/recover", "/settings", "/start",
)


def open_on_the_network(path: str, method: str) -> bool:
    """TraKoRi-Connect reads these. Scan mail uses the mail port, not this site."""
    text = str(path or "").split("?", 1)[0]
    if text.startswith("/static") or text.startswith("/api/client"):
        return True
    if text == "/install" and method.upper() in {"GET", "HEAD", "OPTIONS"}:
        return True
    if text in {"/api/printers", "/api/status"} and method.upper() in {"GET", "HEAD", "OPTIONS"}:
        return True
    return False


def _from_this_pc(peer: str, host_ip: str, simulated: bool) -> bool:
    if simulated:
        return True
    if peer in {"127.0.0.1", "::1", "localhost", "testclient"}:
        return True
    return gate.from_this_pc(peer, host_ip)


_HERE_ONLY = """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>TraKoRi</title>
<link rel="icon" href="/static/trakori-app-icon.svg" type="image/svg+xml"></head>
<body>
<p><img src="/static/trakori-logo.svg" alt="TraKoRi" width="240"></p>
<h1>Open TraKoRi on this PC</h1>
<p>The admin site stays on the office computer. The password is not sent across the network.</p>
<p>Other computers add a printer with TraKoRi-Connect.</p>
</body>
</html>
"""


def _kept_printer(db) -> str:
    try:
        ids = [str(row.get("id") or "") for row in db.printers()]
    except Exception:
        return ""
    return license.chosen_printer(ids, str(db.setting(license.KEPT, "") or ""))


def _withheld(db, printer_id: str) -> bool:
    """An extra copier is hidden once this office is unpaid and has no dealer."""
    if cloud.connected(db) or license.features_on(db):
        return False
    return str(printer_id) != _kept_printer(db)


def _license_gate(path: str, method: str, db):
    """Unpaid offices keep one copier's printing and driver settings. A dealer is left alone."""
    if cloud.connected(db):
        return None
    try:
        open_features = bool(license.access(db, dealer_connected=False)["features"])
    except Exception:
        open_features = False
    if not license.request_locked(path, method, features=open_features, kept=_kept_printer(db)):
        return None
    text = str(path or "").split("?", 1)[0]
    if text.startswith("/api/"):
        return JSONResponse({"detail": license.PAUSED}, status_code=403)
    return RedirectResponse(f"/settings/license?notice={quote(license.PAUSED)}", status_code=303)


def needs_sign_in(path: str, method: str) -> bool:
    """The office pages stay closed. TraKoRi-Connect can still read its printer list."""
    text = str(path or "").split("?", 1)[0]
    if text.startswith("/static") or text.startswith("/setup") or text.startswith("/recover") or text == "/scans/unlock":
        return False
    if text.startswith("/api/client"):
        return False
    if text in {"/api/printers", "/api/status"} and method.upper() in {"GET", "HEAD", "OPTIONS"}:
        return False
    return True


def _safe_next(path: str) -> str:
    text = str(path or "").split("?", 1)[0]
    if not text.startswith("/") or text.startswith("//") or text.startswith("/\\"):
        return "/"
    if text.startswith("/static") or text.startswith("/api/"):
        return "/"
    if text == "/" or any(text == root or text.startswith(root + "/") for root in _OPEN_ROOTS):
        return text
    return "/"


def _clock(text: str) -> str:
    raw = str(text or "").strip()
    if not raw:
        return ""
    try:
        stamp = datetime.strptime(raw, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return raw
    hour = stamp.hour % 12 or 12
    return f"{stamp.strftime('%b %d')}, {hour}:{stamp.minute:02d} {'AM' if stamp.hour < 12 else 'PM'}"


def _activity_row(row: dict) -> dict:
    message = str(row.get("message") or "")
    preview = message if len(message) <= _ACTIVITY_PREVIEW else message[:_ACTIVITY_PREVIEW].rstrip() + "…"
    stamp = datetime.fromtimestamp(float(row["ts"]))
    hour = stamp.hour % 12 or 12
    when = f"{stamp.strftime('%b %d')}, {hour}:{stamp.minute:02d} {'AM' if stamp.hour < 12 else 'PM'}"
    return {
        "when": when,
        "level": str(row.get("level") or "info"),
        "message": message,
        "preview": preview,
        "long": message != preview,
    }


def update_saved_driver(db, folder: str, brand: str) -> tuple[str, bool]:
    """Point existing queues, including copies, at the print driver that was just saved."""
    if config.simulate() or not folder:
        return "", False
    if not config.is_windows():
        return _update_saved_mac_driver(db, folder, brand)
    saved = Path(folder)
    wanted = brand.lower().replace(" ", "").replace("/", "")
    jobs: list[tuple[dict, str, str, list[str]]] = []
    staged: list[str] = []
    pieces: list[str] = []
    for printer in db.printers():
        found = str(printer.get("brand") or "").lower().replace(" ", "").replace("/", "")
        if not wanted or found != wanted:
            continue
        matched = driverstore.match_saved(saved, printer)
        if not matched:
            continue
        driver_name, inf = matched
        names = [str(printer.get("shared_name") or "")]
        for row in db.queue_profiles(str(printer.get("id") or "")):
            share = str(row.get("share_name") or "")
            if share and share not in names:
                names.append(share)
        shares = [name for name in names if name and spooler.queue_installed(name)]
        if not shares:
            continue
        jobs.append((printer, driver_name, inf, shares))
        if inf not in staged:
            pieces.append(spooler.refresh_queues_script(shares, driver_name, inf))
            staged.append(inf)
        else:
            pieces.append(spooler.refresh_queues_script(shares, driver_name, ""))
    script = " ".join(part for part in pieces if part)
    if not script:
        return "", False
    if driverstore.is_admin():
        try:
            spooler._ps(script, timeout=180)
            ok, detail = True, ""
        except spooler.SpoolerError as exc:
            ok, detail = False, str(exc)
    else:
        ok, detail = driverstore.run_elevated(
            script,
            cancelled="Windows asked for permission to update the existing printers, and that was cancelled.",
        )
    if not ok:
        return detail or "The existing printers were not updated.", True
    for printer, driver_name, _inf, _shares in jobs:
        db.x("UPDATE printers SET driver_name=? WHERE id=?", (driver_name, printer["id"]))
    listed = ", ".join(share for _printer, _driver, _inf, shares in jobs for share in shares)
    return f"Updated {listed} to the saved driver.", False


def _update_saved_mac_driver(db, folder: str, brand: str) -> tuple[str, bool]:
    """Point existing CUPS queues at the Mac driver that was just saved."""
    from . import unixprint
    saved = Path(folder)
    wanted = brand.lower().replace(" ", "").replace("/", "")
    updated: list[str] = []
    for printer in db.printers():
        found = str(printer.get("brand") or "").lower().replace(" ", "").replace("/", "")
        if not wanted or found != wanted:
            continue
        matched = driverstore.match_saved_ppd(saved, printer)
        if not matched:
            continue
        driver_name, ppd = matched
        names = [str(printer.get("shared_name") or "")]
        for row in db.queue_profiles(str(printer.get("id") or "")):
            share = str(row.get("share_name") or "")
            if share and share not in names:
                names.append(share)
        for share in names:
            if not share or not spooler.queue_installed(share):
                continue
            try:
                unixprint.use_ppd(share, ppd)
            except spooler.SpoolerError as exc:
                return str(exc) or "The existing printers were not updated.", True
            updated.append(share)
        if updated:
            db.x("UPDATE printers SET driver_name=? WHERE id=?", (driver_name, printer["id"]))
    if not updated:
        return "", False
    return f"Updated {', '.join(updated)} to the saved driver.", False


def create_app(engine: Engine | None = None) -> FastAPI:
    app = FastAPI(title="TraKoRi", docs_url=None, redoc_url=None)
    app.state.engine = engine or Engine()
    static = ROOT / "static"
    static.mkdir(parents=True, exist_ok=True)
    app.mount("/static", StaticFiles(directory=str(static)), name="static")

    def hub() -> Engine:
        return app.state.engine

    def _session_name(request: Request) -> dict[str, object]:
        db = hub().db
        name = gate.username(db) if gate.allowed(request.cookies, db) else ""
        covered = cloud.connected(db)
        guest = bool(getattr(request.state, "guest", False))
        if not guest and not covered:
            license.ensure_open_trial(db)
            license.sync_trial(db, force=request.url.path.startswith("/settings/account"))
        try:
            license.refresh_update(db)
            update_offer = None if guest else license.update_offer(db)
        except Exception:
            update_offer = None
        view = {} if guest else license.access(db, dealer_connected=covered)
        paused = view.get("mode") == "paused"
        attention = 0
        if not guest:
            for printer in hub().shown_printers():
                word = str(printer.get("status") or "").strip()
                short = word.upper() in {"ONLINE", "PROVISIONED", "OFFLINE", "ERROR", "SLEEPING", "PRINTING", "READY", "DISCOVERED"} or word.lower() in {"printing", "warming up", "ready"}
                if word.upper() in {"OFFLINE", "ERROR"} or not printer.get("driver_installed") or printer.get("last_error") or printer.get("address_warning") or (word and not short):
                    attention += 1
        return {
            "printers_attention": attention,
            "session_name": name,
            "admin_local_only": gate.admin_local_only(db),
            "guest": guest,
            "license_banner": view.get("banner") or "",
            "license_tone": view.get("tone") or "",
            "license_note": view.get("note") or "",
            "update_offer": update_offer,
            "pricing_url": license.pricing_url(),
            "pick_copier": paused,
            "kept_printer": _kept_printer(db) if paused else "",
            "office_name": str(db.setting(license.COMPANY, "") or ""),
        }

    templates.context_processors = [_session_name]

    @app.middleware("http")
    async def _host_lock(request: Request, call_next):
        path = request.url.path
        peer = request.client.host if request.client else ""
        remote = (
            gate.admin_local_only(hub().db)
            and not _from_this_pc(peer, str(hub().ip or ""), config.simulate())
        )
        if remote and not open_on_the_network(path, request.method):
            if path.startswith("/api/"):
                return JSONResponse({"detail": "Open TraKoRi on this PC."}, status_code=403)
            if request.method.upper() in {"GET", "HEAD"}:
                return RedirectResponse("/install", status_code=303)
            return HTMLResponse(_HERE_ONLY, status_code=403)
        if remote and path == "/install":
            request.state.guest = True
            return await call_next(request)
        if config.simulate() or not needs_sign_in(path, request.method):
            return await call_next(request)
        db = hub().db
        if gate.allowed(request.cookies, db):
            gated = _license_gate(path, request.method, db)
            if gated is not None:
                return gated
            return await call_next(request)
        if path.startswith("/api/"):
            return JSONResponse({"detail": "Sign in on this host first."}, status_code=401)
        door = "/setup" if not gate.password_set(db) else "/scans/unlock"
        return RedirectResponse(f"{door}?next={quote(_safe_next(path))}", status_code=303)

    @app.on_event("startup")
    def _start() -> None:
        hub().start()

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request, notice: str = "") -> HTMLResponse:
        shown = [_activity_row(row) for row in hub().db.events(8)]
        try:
            packages = driverstore.cached_packages()
        except OSError:
            packages = []
        return templates.TemplateResponse(request, "index.html", {
            "status": hub().status(),
            "printers": hub().shown_printers(),
            "packages": packages,
            "events": shown,
            "event_total": hub().db.event_count(),
            "notice": notice,
            "scan_mode": scanmode.scan_mode(hub().db),
            "scan_port": scanmode.active_port(hub().db),
            "contact_count": len(hub().db.contacts()),
            "scan_mail": scanrelay.cached(hub().db),
        })

    @app.get("/copiers", response_class=HTMLResponse)
    def copiers_page(request: Request) -> HTMLResponse:
        return templates.TemplateResponse(request, "copiers.html", {
            "status": hub().status(),
            "printers": hub().shown_printers(),
        })

    @app.get("/drivers", response_class=HTMLResponse)
    def drivers_page(request: Request, notice: str = "", bad: int = 0) -> HTMLResponse:
        try:
            packages = driverstore.cached_packages()
        except OSError:
            packages = []
        return templates.TemplateResponse(request, "drivers.html", {
            "status": hub().status(),
            "packages": packages,
            "notice": notice,
            "notice_bad": bool(bad),
        })

    @app.get("/activity", response_class=HTMLResponse)
    def activity_page(request: Request, page: int = 1) -> HTMLResponse:
        total = hub().db.event_count()
        pages = max(1, (total + _ACTIVITY_PAGE - 1) // _ACTIVITY_PAGE)
        page = min(max(1, page), pages)
        rows = [_activity_row(row) for row in hub().db.events(_ACTIVITY_PAGE, (page - 1) * _ACTIVITY_PAGE)]
        return templates.TemplateResponse(request, "activity.html", {
            "status": hub().status(),
            "events": rows,
            "page": page,
            "pages": pages,
            "total": total,
            "start": (page - 1) * _ACTIVITY_PAGE + 1 if total else 0,
            "end": min(page * _ACTIVITY_PAGE, total),
        })

    def _queue_view(include_devices: bool) -> dict:
        try:
            queues = hub().print_queues(include_devices=include_devices)
            notice = ""
            bad = False
        except spooler.SpoolerError as exc:
            _log_spooler(exc)
            queues = {"windows": [], "devices": [], "copiers": [], "updated": ""}
            notice = str(exc)
            bad = True
        return {
            "status": hub().status(),
            "copiers": queues.get("copiers", []),
            "updated": queues.get("updated", ""),
            "notice": notice,
            "notice_bad": bad,
            "prime": not include_devices,
        }

    def _log_spooler(exc: BaseException) -> None:
        raw = getattr(exc, "raw", "") or ""
        if raw and raw != str(exc):
            hub().db.log(raw, level="error")

    @app.get("/queue", response_class=HTMLResponse)
    def queue_page(request: Request, notice: str = "", bad: int = 0) -> HTMLResponse:
        view = _queue_view(False)
        if notice:
            view["notice"] = notice
            view["notice_bad"] = bool(bad)
        return templates.TemplateResponse(request, "queue.html", view)

    @app.get("/queue/live", response_class=HTMLResponse)
    def queue_live(request: Request) -> HTMLResponse:
        view = _queue_view(True)
        view["prime"] = False
        return templates.TemplateResponse(request, "queue_live.html", view)

    def _queue_back(note: str, bad: bool = False) -> RedirectResponse:
        return RedirectResponse(f"/queue?notice={quote(note)}&bad={1 if bad else 0}", status_code=303)

    def _queue_failed(exc: BaseException, fallback: str) -> RedirectResponse:
        _log_spooler(exc)
        return _queue_back(str(exc) or fallback, True)

    @app.post("/queue/job")
    def queue_job(printer: str = Form(...), job_id: int = Form(...), action: str = Form(...),
                  priority: int = Form(1)) -> RedirectResponse:
        try:
            note = spooler.job_action(printer, job_id, action, priority)
            bad = False
        except (spooler.SpoolerError, ValueError) as exc:
            return _queue_failed(exc, "That job could not be changed.")
        return _queue_back(note, bad)

    @app.post("/queue/clear")
    def queue_clear(printer: str = Form(...)) -> RedirectResponse:
        try:
            note = spooler.clear_queue(printer)
            bad = False
        except spooler.SpoolerError as exc:
            return _queue_failed(exc, "The queue could not be cleared.")
        return _queue_back(note, bad)

    @app.post("/queue/pause")
    def queue_pause(printer: str = Form(...), paused: int = Form(1)) -> RedirectResponse:
        try:
            note = spooler.set_queue_paused(printer, bool(paused))
            bad = False
        except spooler.SpoolerError as exc:
            return _queue_failed(exc, "The queue could not be changed.")
        return _queue_back(note, bad)

    @app.post("/queue/device")
    def queue_device(printer_id: str = Form(...), action: str = Form(...), job_id: int = Form(0),
                     priority: int = Form(1)) -> RedirectResponse:
        try:
            note = hub().device_job_action(printer_id, job_id, action, priority)
            bad = False
        except (ValueError, OSError) as exc:
            return _queue_failed(exc, "The copier refused that.")
        return _queue_back(note, bad)

    def _people() -> list[dict]:
        host = hub().status()["ip_address"]
        people = []
        for contact in hub().db.contacts():
            item = dict(contact)
            item["destination"] = str(contact.get("destination") or "email")
            item["password_set"] = bool(contact.get("smb_password"))
            item["unc"] = scans.unc_path(str(contact["smb_folder_name"]), scans.scan_host(hub().db, host), scans.share_name(hub().db))
            item["local"] = str(scans.scans_root() / str(contact["smb_folder_name"]))
            item["network"] = f"\\\\{contact.get('smb_host') or ''}\\{contact.get('smb_path') or ''}"
            people.append(item)
        return people

    @app.get("/address-book", response_class=HTMLResponse)
    def address_page(request: Request, notice: str = "", bad: int = 0, tab: str = "") -> HTMLResponse:
        domain, pattern = _email_style()
        return templates.TemplateResponse(request, "address_book.html", {
            "status": hub().status(),
            "people": _people(),
            "notice": notice,
            "notice_bad": bool(bad),
            "admin_user": hub().db.setting("copier_admin_user") or "admin",
            "copiers": hub().db.printers(),
            "email_domain": domain,
            "email_pattern": pattern,
            "network_users": hub().db.accounts(),
            "page_tab": tab if tab in ("people", "add", "settings") else "people",
        })

    def _email_style() -> tuple[str, str]:
        domain = (hub().db.setting("address_email_domain") or "").strip().lstrip("@").lower()
        pattern = (hub().db.setting("address_email_pattern") or "").strip()
        if pattern not in copiersync.EMAIL_PATTERNS:
            pattern = ""
        return domain, pattern

    @app.post("/address-book/email-style")
    def address_email_style(email_domain: str = Form(""), email_pattern: str = Form("")) -> RedirectResponse:
        pattern = (email_pattern or "").strip()
        if pattern not in ("", *copiersync.EMAIL_PATTERNS):
            return _queue_back_address("Choose how the name becomes the address.", True, "settings")
        try:
            domain = copiersync.clean_email_domain(email_domain)
        except ValueError as exc:
            return _queue_back_address(str(exc), True, "settings")
        if pattern and not domain:
            return _queue_back_address("Enter the email ending, such as trakori.com.", True, "settings")
        hub().db.set_setting("address_email_domain", domain)
        hub().db.set_setting("address_email_pattern", pattern)
        if domain and pattern:
            note = "New contacts will use that ending and that name pattern."
        elif domain:
            note = f"New contacts get @{domain} when you leave the ending off."
        else:
            note = "Each new contact needs the full email address."
        return _queue_back_address(note, False, "settings")

    def _ways(destination: list[str] | str | None) -> str:
        if destination is None:
            values: list[str] = []
        elif isinstance(destination, str):
            values = [destination]
        else:
            values = list(destination)
        picked = {str(item).strip().lower() for item in values if str(item).strip()}
        email = "email" in picked or "both" in picked
        folder = "smb" in picked or "both" in picked
        if email and folder:
            return "both"
        if email:
            return "email"
        if folder:
            return "smb"
        raise ValueError("Choose email, a network folder, or both.")

    def _store_person(full_name: str, destination: str, email: str, pin_code: str, smb_host: str,
                      smb_path: str, smb_username: str, smb_password: str, existing: dict | None = None) -> dict:
        keep = bool(existing and existing.get("smb_password") and not str(smb_password or "").strip()
                    and destination in ("smb", "both"))
        domain, pattern = _email_style()
        email = copiersync.finish_email(full_name, email, domain, pattern, from_name=existing is None)
        fields = copiersync.person_fields(
            full_name, destination, email, smb_host, smb_path, smb_username, smb_password,
            password_required=not keep,
        )
        if keep:
            fields["smb_password"] = str(existing.get("smb_password") or "")
        if fields["destination"] == "smb" and existing:
            fields["pin"] = existing.get("pin_code")
        elif fields["destination"] == "smb":
            fields["pin"] = None
        else:
            fields["pin"] = pin_code.strip() or None
        return fields

    def _added_where(fields: dict) -> str:
        parts = []
        if fields["destination"] != "smb":
            parts.append(f"Scans are emailed to {fields['email']}.")
        if fields["destination"] != "email":
            parts.append(f"Scans go to \\\\{fields['smb_host']}\\{fields['smb_path']}.")
        if fields.get("place_note"):
            parts.append(str(fields["place_note"]))
        return " ".join(parts)

    def _release_folder(contact: dict) -> str:
        """Remove a Windows folder TraKoRi created. A Mac folder, and a folder someone else uses, stays."""
        host = str(contact.get("smb_host") or "").strip()
        path = str(contact.get("smb_path") or "").strip()
        if not host or not path or str(contact.get("destination") or "") == "email":
            return ""
        others = [
            row for row in hub().db.contacts()
            if int(row["id"]) != int(contact["id"])
            and str(row.get("destination") or "") != "email"
            and str(row.get("smb_host") or "").lower() == host.lower()
            and str(row.get("smb_path") or "") == path
        ]
        if others:
            return "That folder stays because someone else still uses it."
        from . import scanplace
        note = scanplace.remove_created(
            host, path, str(contact.get("smb_username") or ""), str(contact.get("smb_password") or ""),
        )
        if "\\" in path or "/" in path:
            return note
        cleared = scans.remove_desktop_folder(
            host, str(contact.get("smb_username") or ""), path, str(contact.get("smb_password") or ""),
        )
        if cleared and "removed from" in cleared:
            return cleared
        return note or cleared

    def _smb_to_create(network_user: str, manual_name: str, manual_host: str, password: str,
                       drive: str, display_name: str) -> tuple[str, str, str, str, str]:
        """Folder name, computer, username, share path, and the drive letter.

        The folder is the display name. The username is the Windows account they picked.
        The drive is a disk on that computer, such as D:.
        """
        picked = (network_user or "").strip()
        typed = scans.folder_label(display_name)
        if picked == "manual":
            display = scans.folder_label(manual_name) or typed
            computer = " ".join((manual_host or "").split())
            username = display
        elif picked.isdigit():
            account = hub().db.account(int(picked))
            if account is None:
                raise ValueError("Choose a user on the network, or type a name.")
            username = str(account.get("name") or "").strip()
            display = typed or scans.folder_label(username)
            computer = str(account.get("computer_name") or "").strip()
        else:
            raise ValueError("Choose a user on the network, or type a name.")
        if not display or not computer or not username:
            raise ValueError("Choose a user on the network, or type a name.")
        if not (password or "").strip():
            raise ValueError("Enter the password for that computer.")
        letter = scans._drive_letter(drive)
        return display, computer, username, display, letter

    @app.post("/address-book/test-smb")
    async def address_test_smb(request: Request) -> JSONResponse:
        form = await request.form()
        password = str(form.get("smb_password") or "")
        contact_id = str(form.get("contact_id") or "").strip()
        typed_user = str(form.get("smb_username") or "").strip()
        if not password and contact_id.isdigit():
            saved = hub().db.contact(int(contact_id))
            stored = str((saved or {}).get("smb_username") or "").strip()
            if saved and typed_user.lower() == stored.lower():
                password = str(saved.get("smb_password") or "")
        try:
            note = scans.test_share(
                str(form.get("smb_host") or ""),
                str(form.get("smb_path") or ""),
                str(form.get("smb_username") or ""),
                password,
            )
        except ValueError as exc:
            return JSONResponse({"ok": False, "detail": str(exc)})
        return JSONResponse({"ok": True, "detail": note})

    @app.get("/address-book/drives")
    def address_drives(computer: str = "") -> JSONResponse:
        try:
            rows = scans.drives_on(computer)
        except ValueError as exc:
            return JSONResponse({"drives": [], "detail": str(exc)})
        return JSONResponse({"drives": rows})

    @app.post("/address-book")
    def address_add(full_name: str = Form(...), destination: list[str] = Form(default=[]), email: str = Form(""),
                    pin_code: str = Form(""), smb_host: str = Form(""), smb_path: str = Form(""),
                    smb_username: str = Form(""), smb_password: str = Form(""),
                    smb_mode: str = Form("existing"), folder_mode: str = Form(""),
                    network_user: str = Form(""), account_id: str = Form(""),
                    manual_name: str = Form(""), manual_host: str = Form(""),
                    drive_letter: str = Form(""), drive_typed: str = Form(""), win_drive: str = Form(""),
                    win_username: str = Form(""), win_password: str = Form(""),
                    mac_name: str = Form(""), mac_account: str = Form(""),
                    mac_username: str = Form(""), mac_password: str = Form(""),
                    one_touch: str = Form("")) -> RedirectResponse:
        tab = "people"
        try:
            kind = _ways(destination)
            asked = (folder_mode or "").strip().lower()
            mode = asked if asked in {"mac", "windows"} else (smb_mode or "existing").strip().lower()
            creating = kind in {"smb", "both"} and mode == "create"
            letter = ""
            place_note = ""
            if kind in {"smb", "both"} and mode == "mac":
                from . import scanplace
                smb_host, smb_path = scanplace.mac_share(mac_name, mac_account, full_name)
                smb_username = (mac_username or mac_account).strip()
                smb_password = mac_password
                place_note = scanplace.mac_notice(mac_account, full_name)
            elif kind in {"smb", "both"} and mode == "windows":
                from . import scanplace
                if not str(account_id or "").strip().isdigit():
                    raise ValueError("Choose a Windows account from the users list.")
                account = hub().db.account(int(account_id))
                if account is None:
                    raise ValueError("Choose a Windows account from the users list.")
                if not full_name.strip():
                    full_name = str(account.get("name") or "")
                made = scanplace.create_on_windows(
                    str(account.get("computer_name") or ""),
                    str(account.get("ip_address") or ""),
                    str(account.get("name") or ""),
                    win_username,
                    win_password,
                    scanplace.scan_drive(win_drive or drive_letter or "C"),
                    full_name,
                )
                smb_host, smb_path, smb_username, smb_password = made.host, made.path, win_username, win_password
                place_note = scanplace.windows_notice(made)
            elif creating:
                display, computer, username, path, letter = _smb_to_create(
                    network_user, manual_name, manual_host, smb_password, win_drive or drive_letter or drive_typed, full_name,
                )
                if not full_name.strip():
                    full_name = display
                smb_host, smb_path, smb_username = computer, path, username
            fields = _store_person(full_name, kind, email, pin_code, smb_host, smb_path, smb_username, smb_password)
            taken = hub().db.contact_by_email(fields["email"]) if fields["email"] else None
            if taken:
                raise ValueError("That email already belongs to someone else in the address book.")
            fields["place_note"] = place_note
            folder = scans.unique_folder(hub().db, fields["full_name"])
            hub().db.add_contact(
                fields["full_name"], fields["email"], folder, fields["pin"], fields["destination"],
                fields["smb_host"], fields["smb_path"], fields["smb_username"], fields["smb_password"],
                1 if str(one_touch or "") in {"1", "on", "true"} else 0,
            )
            if fields["destination"] != "smb":
                scans.ensure_person_folder(folder)
            hub().db.log(f"Added {fields['full_name']} to the address book")
            note, bad = f"Added {fields['full_name']}. {_added_where(fields)}", False
            if creating:
                display = scans.folder_label(fields["smb_path"].split("\\")[-1])
                try:
                    scans.place_desktop_folder(fields["smb_host"], fields["smb_username"], display, letter, fields["smb_password"])
                    note = (
                        f"Added {fields['full_name']}. Created {display} on {letter}: for {fields['smb_username']} "
                        "and put a shortcut on that desktop."
                    )
                except Exception as exc:
                    note = (
                        f"Added {fields['full_name']}. The folder or the shortcut was not finished. {exc}"
                    )
                    bad = True
        except Exception as exc:
            note, bad = str(exc) or "That person could not be added.", True
            tab = "add"
        return _queue_back_address(note, bad, tab)

    @app.post("/address-book/{contact_id}/edit")
    def address_edit(contact_id: int, full_name: str = Form(...), destination: list[str] = Form(default=[]),
                     email: str = Form(""), pin_code: str = Form(""), smb_host: str = Form(""),
                     smb_path: str = Form(""),                      smb_username: str = Form(""),
                     smb_password: str = Form(""), one_touch: str = Form("")) -> RedirectResponse:
        existing = hub().db.contact(contact_id)
        if not existing:
            return _queue_back_address("That person is no longer in the address book.", True)
        try:
            fields = _store_person(
                full_name, _ways(destination), email, pin_code, smb_host, smb_path, smb_username, smb_password, existing,
            )
            taken = hub().db.contact_by_email(fields["email"]) if fields["email"] else None
            if taken and int(taken.get("id") or 0) != int(contact_id):
                raise ValueError("That email already belongs to someone else in the address book.")
            leaving = str(existing.get("destination") or "") in {"smb", "both"} and (
                fields["destination"] == "email"
                or str(existing.get("smb_host") or "").lower() != str(fields["smb_host"]).lower()
                or str(existing.get("smb_path") or "") != str(fields["smb_path"])
            )
            released = _release_folder(existing) if leaving else ""
            hub().db.update_contact(
                contact_id, fields["full_name"], fields["email"], fields["pin"],
                destination=fields["destination"], smb_host=fields["smb_host"], smb_path=fields["smb_path"],
                smb_username=fields["smb_username"], smb_password=fields["smb_password"],
                one_touch=1 if str(one_touch or "") in {"1", "on", "true"} else 0,
            )
            if fields["destination"] != "smb":
                scans.ensure_person_folder(str(existing["smb_folder_name"]))
            hub().db.log(f"Updated {fields['full_name']} in the address book")
            note, bad = f"Saved {fields['full_name']}.", False
            if released:
                note = f"{note} {released}"
        except Exception as exc:
            note, bad = str(exc) or "That person could not be saved.", True
        return _queue_back_address(note, bad)

    def _queue_back_address(note: str, bad: bool, tab: str = "people") -> RedirectResponse:
        extra = f"&tab={quote(tab)}" if tab in ("add", "settings") else ""
        return RedirectResponse(f"/address-book?notice={quote(note)}&bad={1 if bad else 0}{extra}", status_code=303)

    @app.post("/address-book/{contact_id}/delete")
    def address_delete(contact_id: int) -> RedirectResponse:
        contact = hub().db.contact(contact_id)
        released = _release_folder(contact) if contact else ""
        hub().db.delete_contact(contact_id)
        if released:
            return _queue_back_address(f"Removed that person. {released}", False)
        return _queue_back_address("Removed that person. Their scan folder was kept.", False)

    @app.post("/address-book/remove")
    async def address_remove_selected(request: Request) -> RedirectResponse:
        form = await request.form()
        ids = []
        for item in form.getlist("contact_id"):
            text = str(item).strip()
            if text.isdigit():
                ids.append(int(text))
        if not ids:
            return _queue_back_address("Select people before removing them.", True)
        for contact_id in ids:
            contact = hub().db.contact(contact_id)
            if contact:
                _release_folder(contact)
            hub().db.delete_contact(contact_id)
        noun = "person" if len(ids) == 1 else "people"
        return _queue_back_address(f"Removed {len(ids)} {noun}. Their scan folders were kept.", False)

    @app.post("/address-book/sync")
    async def address_sync_form(request: Request) -> RedirectResponse:
        form = await request.form()
        printer_id = str(form.get("printer_id") or "")
        if not printer_id.strip():
            return _queue_back_address("Choose the copier that should receive the address book.", True)
        chosen = [str(item) for item in form.getlist("contact_id") if str(item).strip()] if "choose" in form else None
        account, secret = _copier_login(str(form.get("admin_user") or ""), str(form.get("admin_password") or ""))
        chosen_printer = next((item for item in hub().db.printers() if item["id"] == printer_id.strip()), None)
        if chosen_printer is not None:
            _accept_cert(chosen_printer, str(form.get("accept_cert") or ""))
        results = copiersync.sync_all(
            hub().db, hub().status()["ip_address"], [printer_id.strip()], chosen, account, secret,
            str(form.get("one_touch") or "") in {"1", "on", "true"},
            str(form.get("one_touch_start_key") or ""),
        )
        if not results:
            note = "No copiers are on this host yet."
        else:
            note = " ".join(f"{item['name']}: {item['message']}" for item in results)
        bad = not any(item["message"].startswith("Sent") for item in results)
        if not bad:
            _remember_copier_login(account, secret)
        return _queue_back_address(note, bad)

    @app.post("/address-book/pull")
    def address_pull(admin_user: str = Form("admin"), admin_password: str = Form(""),
                     printer_id: str = Form(""), accept_cert: str = Form("")) -> RedirectResponse:
        if not printer_id.strip():
            return _queue_back_address("Choose the copier to read the address book from.", True)
        printer = next((item for item in hub().db.printers() if item["id"] == printer_id.strip()), None)
        if printer is None:
            return _queue_back_address("Choose the copier to read the address book from.", True)
        label = f"{printer['brand']} {printer['model']}".strip()
        _accept_cert(printer, accept_cert)
        try:
            account, secret = _copier_login(admin_user, admin_password)
            message = copiersync.pull(printer, hub().db, account, secret)
            bad = not (
                message.startswith("Pulled")
                or "already in TraKoRi" in message
                or message.endswith("is empty.")
            )
            if not bad:
                _remember_copier_login(account, secret)
        except (ValueError, OSError) as exc:
            message, bad = str(exc), True
        return _queue_back_address(f"{label}: {message}", bad)

    @app.get("/api/address-book")
    def api_address_book() -> list[dict]:
        people = []
        for contact in hub().db.contacts():
            item = dict(contact)
            item["password_set"] = bool(item.get("smb_password"))
            item.pop("smb_password", None)
            people.append(item)
        return people

    @app.post("/api/address-book", status_code=201)
    async def api_address_add(request: Request) -> dict:
        body = await request.json()
        try:
            fields = _store_person(
                str(body.get("full_name") or ""),
                _ways(body.get("destination") or "email"),
                str(body.get("email") or ""),
                str(body.get("pin_code") or ""),
                str(body.get("smb_host") or ""),
                str(body.get("smb_path") or ""),
                str(body.get("smb_username") or ""),
                str(body.get("smb_password") or ""),
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        taken = hub().db.contact_by_email(fields["email"]) if fields["email"] else None
        if taken:
            raise HTTPException(400, "That email already belongs to someone else in the address book.")
        folder = scans.unique_folder(hub().db, fields["full_name"])
        contact_id = hub().db.add_contact(
            fields["full_name"], fields["email"], folder, fields["pin"], fields["destination"],
            fields["smb_host"], fields["smb_path"], fields["smb_username"], fields["smb_password"],
        )
        if fields["destination"] != "smb":
            scans.ensure_person_folder(folder)
        return {"id": contact_id, "smb_folder_name": folder, "destination": fields["destination"]}

    @app.post("/api/address-book/sync", status_code=202)
    async def api_address_sync(request: Request) -> dict:
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}
        requested = body.get("copier_ids") or ["all"]
        if isinstance(requested, str):
            requested = [requested]
        return {"results": copiersync.sync_all(hub().db, hub().status()["ip_address"], list(requested)),
                "requested": requested}

    @app.get("/api/address-book.csv")
    def address_csv() -> Response:
        host = scans.scan_host(hub().db, hub().status()["ip_address"])
        payload = copiersync.address_csv(
            hub().db.contacts(), host, scans.account_name(hub().db),
            scans.account_password(hub().db), scans.share_name(hub().db),
        )
        return Response(payload, media_type="text/csv", headers={
            "Content-Disposition": "attachment; filename=address-book.csv",
        })

    @app.get("/scans", response_class=HTMLResponse)
    def scans_page(request: Request, notice: str = "", bad: int = 0, tab: str = "", typed_from: str = "", typed_display: str = "") -> HTMLResponse:
        scanrelay.refresh_mail_events(hub().db)
        scan_rows = scans.library_rows(hub().db)
        people = []
        seen_people: set[str] = set()
        for row in scan_rows:
            name = str(row.get("person") or "")
            if name and name not in seen_people:
                seen_people.add(name)
                people.append(name)
        counts = {
            "all": len(scan_rows),
            "sending": sum(1 for row in scan_rows if row["status_key"] == "sending"),
            "sent": sum(1 for row in scan_rows if row["status_key"] in {"sent", "delivered", "delayed"}),
            "failed": sum(1 for row in scan_rows if row["status_key"] in {"failed", "bounced", "spam"}),
        }
        try:
            import fitz  # noqa: F401
            previews = True
        except ImportError:
            previews = False
        return templates.TemplateResponse(request, "scans.html", {
            "status": hub().status(),
            "scan_rows": scan_rows,
            "scan_people": people,
            "scan_counts": counts,
            "logs": hub().db.scan_logs(12),
            "failed_mail": hub().db.failed_scan_mail(),
            "mail_provider": hub().db.setting("mail_provider") or "none",
            "mail_host": hub().db.setting("smtp_host") or "",
            "mail_port": hub().db.setting("smtp_port") or "587",
            "mail_user": hub().db.setting("smtp_user") or "",
            "mail_from": hub().db.setting("mail_from") or "",
            "mail_saved": bool(hub().db.setting("smtp_password") or hub().db.setting("m365_secret") or hub().db.setting("gmail_refresh")),
            "previews": previews,
            "copiers": hub().db.printers(),
            "admin_user": hub().db.setting("copier_admin_user") or "admin",
            "copier_smtp_host": hub().db.setting("copier_smtp_host") or "",
            "copier_smtp_port": hub().db.setting("copier_smtp_port") or "",
            "copier_smtp_user": hub().db.setting("copier_smtp_user") or "",
            "copier_smtp_reply": hub().db.setting("copier_smtp_reply") or "",
            "copier_smtp_security": hub().db.setting("copier_smtp_security") or "",
            "copier_smtp_auth": hub().db.setting("copier_smtp_auth") or "",
            "copier_smtp_certificate": hub().db.setting("copier_smtp_certificate") or "",
            "copier_certificates": kyocera_certificates(),
            "copier_smtp_password": hub().db.setting("copier_smtp_password") or "",
            "copier_smtp_password_set": hub().db.setting("copier_smtp_password_set") == "1",
            "scan_mode": scanmode.scan_mode(hub().db),
            "scan_port": str(scanmode.chosen_port(hub().db)),
            "scan_port_active": str(scanmode.active_port(hub().db)) if scanmode.listening(hub().db) else "",
            "scan_server": scanmode.scan_server(hub().db, str(hub().ip or "")),
            "scan_user": "trakori",
            "scan_sender": scanmode.mailbox_address(hub().db),
            "scan_mail": scanrelay.refresh_sender(hub().db),
            "scan_on_network": scanmode.copiers_on_this_network(hub().db),
            "scan_listen_error": hub().db.setting("scan_listen_error") or "",
            "scan_firewall_error": hub().db.setting("scan_firewall_error") or "",
            "office_kind": scanmode.office_kind(hub().db),
            "recipient_policy": scanmode.recipient_policy(hub().db),
            "office_domains": hub().db.setting("office_domains") or "",
            "approved_outside": hub().db.setting("approved_outside") or "",
            "scan_block": hub().db.setting("scan_block") or "",
            "outside_daily_cap": str(scanmode.daily_cap(hub().db)),
            "accept_known_copier_ip": scanmode.known_copier_open(hub().db),
            "scan_defender_note": hub().db.setting("scan_defender_note") or "",
            "notice": notice,
            "notice_bad": bool(bad),
            "page_tab": tab if tab in ("inbox", "open", "closed") else "inbox",
            "typed_from": typed_from,
            "typed_display": typed_display,
        })

    def _scans_redirect(note: str, bad: bool = False, tab: str = "", typed_from: str = "", typed_display: str = "") -> RedirectResponse:
        extra = f"&tab={quote(tab)}" if tab in ("inbox", "open", "closed") else ""
        if typed_from:
            extra += f"&typed_from={quote(typed_from)}"
        if typed_display:
            extra += f"&typed_display={quote(typed_display)}"
        return RedirectResponse(f"/scans?notice={quote(note)}&bad={1 if bad else 0}{extra}", status_code=303)

    def _signed_in(response: Response, db) -> Response:
        response.set_cookie(
            gate.COOKIE, gate.start_session(db),
            max_age=gate.SESSION_SECONDS, httponly=True, samesite="lax", path="/",
        )
        return response

    def _recovery_page(request: Request, code: str, next_path: str) -> HTMLResponse:
        response = templates.TemplateResponse(request, "recovery_code.html", {
            "status": hub().status(),
            "code": code,
            "next": next_path,
        })
        return _signed_in(response, hub().db)

    @app.get("/setup", response_class=HTMLResponse)
    def setup_page(request: Request, notice: str = "", bad: int = 0, next: str = "") -> HTMLResponse:
        if gate.password_set(hub().db):
            return RedirectResponse(f"/scans/unlock?next={quote(_safe_next(next))}", status_code=303)
        return templates.TemplateResponse(request, "setup.html", {
            "status": hub().status(),
            "notice": notice,
            "notice_bad": bool(bad),
            "next": _safe_next(next),
        })

    @app.post("/setup")
    def setup_post(request: Request, username: str = Form(""), password: str = Form(""),
                   confirm: str = Form(""), next: str = Form("")) -> Response:
        db = hub().db
        try:
            if password != confirm:
                raise ValueError("Type the same password twice.")
            code = gate.create_account(db, username, password)
        except ValueError as exc:
            return RedirectResponse(f"/setup?notice={quote(str(exc))}&bad=1", status_code=303)
        return _recovery_page(request, code, _safe_next(next))

    @app.get("/scans/unlock", response_class=HTMLResponse)
    def scans_unlock(request: Request, notice: str = "", bad: int = 0, next: str = "") -> HTMLResponse:
        if not gate.password_set(hub().db):
            return RedirectResponse(f"/setup?next={quote(_safe_next(next))}", status_code=303)
        if gate.allowed(request.cookies, hub().db):
            return RedirectResponse(_safe_next(next), status_code=303)
        return templates.TemplateResponse(request, "unlock.html", {
            "status": hub().status(),
            "account_ready": gate.account_ready(hub().db),
            "notice": notice,
            "notice_bad": bool(bad),
            "next": _safe_next(next),
        })

    @app.post("/scans/unlock")
    def scans_unlock_post(
        request: Request, username: str = Form(""), password: str = Form(""), next: str = Form(""),
    ) -> Response:
        db = hub().db
        try:
            locked = gate.lock_message(db)
            if locked:
                raise ValueError(locked)
            if not gate.password_set(db):
                return RedirectResponse("/setup", status_code=303)
            if not gate.username(db):
                code = gate.adopt_username(db, username, password)
                gate.note_success(db)
                return _recovery_page(request, code, _safe_next(next))
            if not gate.sign_in_matches(db, username, password):
                raise ValueError("That username or password does not match.")
        except ValueError as exc:
            return RedirectResponse(
                f"/scans/unlock?notice={quote(gate.failure_message(db, exc))}&bad=1", status_code=303,
            )
        gate.note_success(db)
        response = RedirectResponse(_safe_next(next), status_code=303)
        return _signed_in(response, db)

    @app.get("/recover", response_class=HTMLResponse)
    def recover_page(request: Request, notice: str = "", bad: int = 0) -> HTMLResponse:
        if not gate.account_ready(hub().db):
            return RedirectResponse("/scans/unlock", status_code=303)
        return templates.TemplateResponse(request, "recover.html", {
            "status": hub().status(),
            "notice": notice,
            "notice_bad": bool(bad),
        })

    @app.post("/recover")
    def recover_post(request: Request, username: str = Form(""), recovery: str = Form(""),
                     password: str = Form(""), confirm: str = Form("")) -> Response:
        db = hub().db
        try:
            locked = gate.lock_message(db)
            if locked:
                raise ValueError(locked)
            if password != confirm:
                raise ValueError("Type the same password twice.")
            code = gate.reset_with_recovery(db, username, recovery, password)
        except ValueError as exc:
            return RedirectResponse(
                f"/recover?notice={quote(gate.failure_message(db, exc))}&bad=1", status_code=303,
            )
        gate.note_success(db)
        return _recovery_page(request, code, "/")

    @app.post("/sign-out")
    def sign_out() -> RedirectResponse:
        response = RedirectResponse("/scans/unlock", status_code=303)
        response.delete_cookie(gate.COOKIE, path="/")
        return response

    def _account_page(request: Request, notice: str = "", bad: bool = False) -> HTMLResponse:
        status = hub().status()
        db = hub().db
        covered = cloud.connected(db)
        view = license.access(db, dealer_connected=covered)
        paused = view.get("mode") == "paused"
        return templates.TemplateResponse(request, "account.html", {
            "status": status,
            "username": gate.username(db),
            "computer": str(status.get("host_name") or ""),
            "recovery_ready": bool(db.setting("host_recovery_hash")),
            "notice": notice,
            "notice_bad": bad,
            "view": view,
            "covered": covered,
            "shared": len(db.printers()),
            "pricing_url": license.pricing_url(),
            "printers": db.printers() if paused else [],
            "kept_printer": _kept_printer(db) if paused else "",
            "company": str(db.setting(license.COMPANY, "") or ""),
        })

    @app.get("/start", response_class=HTMLResponse)
    def start_page(request: Request, notice: str = "") -> HTMLResponse:
        if cloud.connected(hub().db) or not license.needs_choice(hub().db):
            return RedirectResponse("/", status_code=303)
        return templates.TemplateResponse(request, "start.html", {
            "status": hub().status(),
            "trial_days": license.trial_length(hub().db),
            "notice": notice,
        })

    @app.post("/start")
    def start_choice(choice: str = Form("")) -> RedirectResponse:
        try:
            license.choose(hub().db, choice)
        except license.LicenseError as exc:
            return RedirectResponse(f"/start?notice={quote(str(exc))}", status_code=303)
        if choice == "dealer":
            return RedirectResponse("/settings/dealer", status_code=303)
        if choice == "license":
            return RedirectResponse("/settings/license", status_code=303)
        return RedirectResponse("/", status_code=303)

    @app.get("/settings/license", response_class=HTMLResponse)
    def license_page(request: Request, notice: str = "", bad: int = 0, move: int = 0, key: str = "") -> HTMLResponse:
        db = hub().db
        view = license.access(db, dealer_connected=cloud.connected(db))
        claims = license.read_key(str(db.setting(license.KEY, "") or ""))
        return templates.TemplateResponse(request, "license.html", {
            "status": hub().status(),
            "view": view,
            "notice": notice,
            "notice_bad": bool(bad) or bool(move),
            "move": bool(move),
            "key": key,
            "shared": len(db.printers()),
            "claims": claims or {},
            "pricing_url": license.pricing_url(),
            "covered": cloud.connected(db),
        })

    @app.post("/settings/license/activate")
    def license_activate(token: str = Form(""), move: str = Form("")) -> RedirectResponse:
        try:
            message = license.activate(hub().db, token, move == "1")
        except license.LicenseError as exc:
            text = str(exc)
            move_flag = "&move=1" if "another PC" in text else ""
            return RedirectResponse(
                f"/settings/license?bad=1{move_flag}&key={quote(token[:4000])}&notice={quote(text)}",
                status_code=303,
            )
        return RedirectResponse(f"/settings/license?notice={quote(message)}", status_code=303)

    @app.post("/settings/license/remove")
    def license_remove() -> RedirectResponse:
        license.remove_local(hub().db)
        return RedirectResponse("/settings/license?notice=The%20license%20was%20removed%20from%20this%20PC.", status_code=303)

    def _dealer_back(message: str, bad: bool = False) -> RedirectResponse:
        flag = "&bad=1" if bad else ""
        return RedirectResponse(f"/settings/dealer?notice={quote(message)}{flag}", status_code=303)

    @app.get("/settings/dealer", response_class=HTMLResponse)
    def dealer_page(request: Request, notice: str = "", bad: int = 0) -> HTMLResponse:
        return templates.TemplateResponse(request, "dealer.html", {
            "status": hub().status(),
            "cloud": cloud.state(hub().db),
            "notice": notice,
            "notice_bad": bool(bad),
        })

    @app.post("/settings/dealer/connect")
    def dealer_connect(code: str = Form("")) -> RedirectResponse:
        try:
            return _dealer_back(cloud.pair(hub().db, code))
        except cloud.CloudError as exc:
            return _dealer_back(str(exc), True)

    @app.post("/settings/dealer/check")
    def dealer_check() -> RedirectResponse:
        db = hub().db
        if not cloud.connected(db):
            return _dealer_back("This PC is not connected to a dealer.", True)
        try:
            printers = hub().report_printers()
        except Exception:
            printers = db.printers()
        result = cloud.check_in(db, printers)
        if result == "ok":
            return _dealer_back("Sent. Your dealer sees the copiers as they are now.")
        if result == "disconnected":
            return _dealer_back(db.setting(cloud.LAST_ERROR, "") or "The dealer connection was ended.", True)
        return _dealer_back(db.setting(cloud.LAST_ERROR, "") or "TraKoRi Cloud was not reached. TraKoRi tries again on its own.", True)

    @app.post("/settings/dealer/disconnect")
    def dealer_disconnect() -> RedirectResponse:
        return _dealer_back(cloud.unpair(hub().db))

    @app.get("/settings/account", response_class=HTMLResponse)
    def account_page(request: Request, notice: str = "", bad: int = 0) -> HTMLResponse:
        return _account_page(request, notice, bool(bad))

    @app.post("/settings/account/company")
    def account_company(company: str = Form("")) -> RedirectResponse:
        db = hub().db
        try:
            license.set_company(db, company)
            license.publish_trial(db)
        except license.LicenseError as exc:
            return RedirectResponse(f"/settings/account?notice={quote(str(exc))}&bad=1", status_code=303)
        return RedirectResponse("/settings/account?notice=Company%20name%20saved.", status_code=303)

    @app.post("/settings/account/copier")
    def keep_copier(printer_id: str = Form("")) -> RedirectResponse:
        db = hub().db
        known = {str(row.get("id") or "") for row in db.printers()}
        if printer_id not in known:
            return RedirectResponse("/settings/account?notice=That%20copier%20is%20not%20on%20this%20PC.&bad=1", status_code=303)
        if cloud.connected(db) or license.features_on(db):
            return RedirectResponse("/?notice=This%20office%20can%20use%20every%20copier.", status_code=303)
        db.set_setting(license.KEPT, printer_id)
        return RedirectResponse(f"/printers/{quote(printer_id)}?notice=This%20is%20the%20one%20copier%20this%20office%20will%20use.", status_code=303)

    @app.post("/settings/account/name")
    def account_name(password: str = Form(""), username: str = Form("")) -> RedirectResponse:
        db = hub().db
        try:
            locked = gate.lock_message(db)
            if locked:
                raise ValueError(locked)
            gate.rename_account(db, password, username)
        except ValueError as exc:
            return RedirectResponse(
                f"/settings/account?notice={quote(gate.failure_message(db, exc))}&bad=1", status_code=303,
            )
        gate.note_success(db)
        return RedirectResponse(f"/settings/account?notice={quote('Username saved.')}", status_code=303)

    @app.post("/settings/account/password")
    def account_password(request: Request, password: str = Form(""), new_password: str = Form(""),
                         confirm: str = Form("")) -> Response:
        db = hub().db
        try:
            locked = gate.lock_message(db)
            if locked:
                raise ValueError(locked)
            if new_password != confirm:
                raise ValueError("Type the same password twice.")
            gate.change_password(db, password, new_password)
        except ValueError as exc:
            return RedirectResponse(
                f"/settings/account?notice={quote(gate.failure_message(db, exc))}&bad=1", status_code=303,
            )
        gate.note_success(db)
        response = RedirectResponse(
            f"/settings/account?notice={quote('Password saved. This browser stays signed in. Other browsers must sign in again.')}",
            status_code=303,
        )
        return _signed_in(response, db)

    @app.post("/settings/account/recovery")
    def account_recovery(request: Request, password: str = Form("")) -> Response:
        db = hub().db
        try:
            locked = gate.lock_message(db)
            if locked:
                raise ValueError(locked)
            code = gate.replace_recovery(db, password)
        except ValueError as exc:
            return RedirectResponse(
                f"/settings/account?notice={quote(gate.failure_message(db, exc))}&bad=1", status_code=303,
            )
        gate.note_success(db)
        return _recovery_page(request, code, "/settings/account")

    @app.post("/settings/account/reach")
    def account_reach(local_only: str = Form(""), password: str = Form("")) -> RedirectResponse:
        db = hub().db
        try:
            locked = gate.lock_message(db)
            if locked:
                raise ValueError(locked)
            if not gate.password_matches(db, password):
                raise ValueError("That password does not match.")
            gate.set_admin_local_only(db, True)
        except ValueError as exc:
            return RedirectResponse(
                f"/settings/account?notice={quote(gate.failure_message(db, exc))}&bad=1", status_code=303,
            )
        gate.note_success(db)
        if local_only == "1":
            note = "The admin site opens only on this PC."
        else:
            note = "The admin site stays on this PC. The connection is not encrypted, so the password is not sent to other computers."
        return RedirectResponse(f"/settings/account?notice={quote(note)}", status_code=303)

    @app.post("/scans/setup")
    def scans_setup(request: Request, scan_host: str = Form(""), scan_share: str = Form("Scans"),
                    scan_username: str = Form("trakori_scan"), scan_password: str = Form("")) -> RedirectResponse:
        peer = request.client.host if request.client else ""
        if not config.simulate() and not gate.from_this_pc(peer, hub().status()["ip_address"]):
            return _scans_redirect("Open Scans on this PC to change the share.", True)
        try:
            scans.save_scan_setup(hub().db, scan_host, scan_share, scan_username, scan_password)
            note = scans.allow_copiers(hub().db)
            bad = bool(hub().db.setting("scan_share_error")) or note.startswith("The Windows prompt") or note.startswith("Windows did not")
        except ValueError as exc:
            note, bad = str(exc), True
        return _scans_redirect(note, bad)

    @app.post("/scans/share")
    def scans_share(request: Request) -> RedirectResponse:
        peer = request.client.host if request.client else ""
        if not config.simulate() and not gate.from_this_pc(peer, hub().status()["ip_address"]):
            return _scans_redirect("Open Scans on this PC to allow the share.", True)
        note = scans.allow_copiers(hub().db)
        bad = bool(hub().db.setting("scan_share_error")) or note.startswith("The Windows prompt") or note.startswith("Windows did not")
        return _scans_redirect(note, bad)

    @app.post("/scans/mail")
    def scans_mail(provider: str = Form("none"), smtp_host: str = Form(""), smtp_port: str = Form("587"),
                   smtp_user: str = Form(""), smtp_password: str = Form(""), mail_from: str = Form(""),
                   m365_tenant: str = Form(""), m365_client: str = Form(""), m365_secret: str = Form(""),
                   gmail_client: str = Form(""), gmail_secret: str = Form(""), gmail_refresh: str = Form("")) -> RedirectResponse:
        try:
            note = smtprelay.configure_mail(hub().db, {
                "provider": provider, "smtp_host": smtp_host, "smtp_port": smtp_port,
                "smtp_user": smtp_user, "smtp_password": smtp_password, "mail_from": mail_from,
                "m365_tenant": m365_tenant, "m365_client": m365_client, "m365_secret": m365_secret,
                "gmail_client": gmail_client, "gmail_secret": gmail_secret, "gmail_refresh": gmail_refresh,
            })
            bad = False
        except Exception as exc:
            note, bad = str(exc) or "Mail could not be saved.", True
        return _scans_redirect(note, bad)

    @app.post("/scans/scanning")
    def scans_scanning(scan_mode: str = Form("relay"), scan_port: str = Form("2525"),
                       office_kind: str = Form("general"), recipient_policy: str = Form("book"),
                       office_domains: str = Form(""), approved_outside: str = Form(""),
                       scan_block: str = Form(""), outside_daily_cap: str = Form("100"),
                       accept_known_copier_ip: str = Form("")) -> RedirectResponse:
        try:
            note = scanmode.save_scanning(hub().db, {
                "scan_mode": scan_mode, "scan_port": scan_port, "office_kind": office_kind,
                "recipient_policy": recipient_policy, "office_domains": office_domains,
                "approved_outside": approved_outside, "scan_block": scan_block,
                "outside_daily_cap": outside_daily_cap,
                "accept_known_copier_ip": "1" if accept_known_copier_ip == "1" else "",
            })
            smtprelay.start(hub().db)
            bad = False
        except ValueError as exc:
            note, bad = str(exc), True
        return _scans_redirect(note, bad, "closed")

    @app.post("/scans/scanning/check")
    def scans_scanning_check() -> RedirectResponse:
        note, bad = scanmode.self_test(hub().db)
        return _scans_redirect(note, bad, "closed")

    @app.post("/scans/closed/test")
    def scans_closed_test(test_email: str = Form("")) -> RedirectResponse:
        from .scanrelay import ScanRelayError, send_test_scan
        try:
            note, bad = send_test_scan(hub().db, test_email), False
        except ScanRelayError as exc:
            note, bad = str(exc), True
        return _scans_redirect(note, bad, "closed")

    @app.post("/scans/mail/resend")
    def scans_mail_resend() -> RedirectResponse:
        count = hub().db.retry_failed_scan_mail()
        if count:
            smtprelay.wake()
            note, bad = f"Sending {count} scan{'s' if count != 1 else ''} again.", False
        else:
            note, bad = "There is no failed scan to send again.", True
        return _scans_redirect(note, bad)

    @app.post("/scans/domain")
    def scans_domain(domain: str = Form("")) -> RedirectResponse:
        from .scanrelay import ScanRelayError, domain_action
        try:
            domain_action(hub().db, "start", domain)
            note, bad = "Add the DNS records, then check again. Scans keep going out from the TraKoRi address until this domain is verified.", False
        except ScanRelayError as exc:
            note, bad = str(exc), True
        return _scans_redirect(note, bad, "closed")

    @app.post("/scans/domain/check")
    def scans_domain_check() -> RedirectResponse:
        from .scanrelay import ScanRelayError, domain_action
        try:
            sender = domain_action(hub().db, "check")
            if sender.get("sendMode") == "native":
                note, bad = "This office domain is verified. Scans now go out from that domain.", False
            else:
                note, bad = "The DNS records are not verified yet. Scans still go out from the TraKoRi address.", False
        except ScanRelayError as exc:
            note, bad = str(exc), True
        return _scans_redirect(note, bad, "closed")

    @app.post("/scans/domain/remove")
    def scans_domain_remove() -> RedirectResponse:
        from .scanrelay import ScanRelayError, domain_action
        try:
            domain_action(hub().db, "remove")
            note, bad = "Scans go out from the TraKoRi address again.", False
        except ScanRelayError as exc:
            note, bad = str(exc), True
        return _scans_redirect(note, bad, "closed")

    @app.post("/scans/managed-from")
    def scans_managed_from(managed_from: str = Form(""), from_display: str = Form("")) -> RedirectResponse:
        from .scanrelay import ScanRelayError, domain_action
        if "@" in managed_from:
            return _scans_redirect(
                "Enter only the name before @, using letters, numbers, dots, or hyphens, such as frontdesk.",
                True, "closed", managed_from, from_display,
            )
        try:
            sender = domain_action(hub().db, "managed-from", local=managed_from, display=from_display)
            address = str(sender.get("fromAddress") or sender.get("managedAddress") or "the TraKoRi address")
            shown = str(sender.get("fromDisplay") or from_display or "this office")
            note, bad = f"Scans now go out as {shown} <{address}>.", False
            return _scans_redirect(note, bad, "closed")
        except ScanRelayError as exc:
            return _scans_redirect(str(exc), True, "closed", managed_from, from_display)

    @app.post("/scans/from-name")
    def scans_from_name(from_display: str = Form("")) -> RedirectResponse:
        from .scanrelay import ScanRelayError, domain_action
        try:
            sender = domain_action(hub().db, "from-display", display=from_display)
            shown = str(sender.get("fromDisplay") or from_display or "this office")
            note, bad = f"Recipients now see {shown}.", False
        except ScanRelayError as exc:
            note, bad = str(exc), True
        return _scans_redirect(note, bad, "closed")

    @app.post("/scans/managed-from/check")
    def scans_managed_from_check(managed_from: str = Form(""), from_display: str = Form("")) -> RedirectResponse:
        from .scanrelay import ScanRelayError, check_managed_from
        if "@" in managed_from:
            return _scans_redirect(
                "Enter only the name before @, using letters, numbers, dots, or hyphens, such as frontdesk.",
                True, "closed", managed_from, from_display,
            )
        try:
            checked = check_managed_from(hub().db, managed_from)
            note, bad = str(checked.get("message") or "That TraKoRi address could not be checked."), not bool(checked.get("available"))
        except ScanRelayError as exc:
            note, bad = str(exc), True
        return _scans_redirect(note, bad, "closed", managed_from, from_display)

    def _accept_cert(printer: dict, accept: str) -> None:
        if str(accept or "") in {"1", "on", "true"}:
            from .copierbook import allow_new_certificate
            allow_new_certificate(str(printer.get("ip_address") or ""))

    def _copier_login(user: str, password: str) -> tuple[str, str]:
        """The copier's own account. A blank password stays blank and is not saved.

        A username with no password is how some copiers sign in. Both blank means
        this copier asks for nothing.
        """
        account = str(user or "").strip()
        secret = str(password or "")
        if not account:
            return "", ""
        hub().db.set_setting("copier_admin_user", account)
        return account, secret

    def _remember_copier_login(user: str, password: str) -> None:
        """Keep the copier login the hourly integration check uses. A blank password leaves the saved one."""
        account = str(user or "").strip()
        secret = str(password or "")
        if account:
            hub().db.set_setting("copier_admin_user", account)
        if secret:
            hub().db.set_setting("copier_admin_password", secret)

    def _copier_for_smtp(printer_id: str) -> dict | None:
        return next((item for item in hub().db.printers() if item["id"] == printer_id.strip()), None)

    def _keep_mail_password(typed: str) -> str:
        """A password typed on this page is saved. A blank box keeps the saved one."""
        entered = str(typed or "").strip()
        if entered:
            hub().db.set_setting("copier_smtp_password", entered)
            hub().db.set_setting("copier_smtp_password_set", "1")
            return entered
        return hub().db.setting("copier_smtp_password") or ""

    @app.post("/scans/copier-smtp/pull")
    def copier_smtp_pull(admin_user: str = Form("admin"), admin_password: str = Form(""),
                         printer_id: str = Form(""), accept_cert: str = Form(""),
                         smtp_password: str = Form("")) -> RedirectResponse:
        printer = _copier_for_smtp(printer_id)
        if printer is None:
            return _scans_redirect("Choose the copier to read SMTP from.", True, "open")
        label = f"{printer['brand']} {printer['model']}".strip()
        _accept_cert(printer, accept_cert)
        _keep_mail_password(smtp_password)
        try:
            account, secret = _copier_login(admin_user, admin_password)
            view = copiersmtp.pull_smtp(printer, account, secret)
            copiersmtp.remember(hub().db, view)
            _remember_copier_login(account, secret)
            note, bad = f"{label}: {copiersmtp.describe(view, pulled=True)}", False
        except (ValueError, OSError) as exc:
            note, bad = f"{label}: {exc}", True
        return _scans_redirect(note, bad, "open")

    @app.post("/scans/copier-smtp")
    def copier_smtp_push(admin_user: str = Form("admin"), admin_password: str = Form(""),
                         printer_id: str = Form(""), accept_cert: str = Form(""),
                         smtp_host: str = Form(""), smtp_port: str = Form(""),
                         smtp_security: str = Form(""), smtp_reply: str = Form(""), smtp_user: str = Form(""),
                         smtp_password: str = Form(""), smtp_auth: str = Form(""),
                         smtp_certificate: str = Form("")) -> RedirectResponse:
        printer = _copier_for_smtp(printer_id)
        if printer is None:
            return _scans_redirect("Choose the copier that should receive the SMTP settings.", True, "open")
        label = f"{printer['brand']} {printer['model']}".strip()
        _accept_cert(printer, accept_cert)
        mail_secret = _keep_mail_password(smtp_password)
        changes = {
            "host": smtp_host, "port": smtp_port, "security": smtp_security,
            "reply": smtp_reply, "user": smtp_user, "password": mail_secret, "auth": smtp_auth,
            "certificate": smtp_certificate,
        }
        try:
            account, secret = _copier_login(admin_user, admin_password)
            note = copiersmtp.push_smtp(printer, account, secret, changes)
            copiersmtp.remember(hub().db, {
                "host": smtp_host.strip(),
                "port": smtp_port.strip(),
                "user": smtp_user.strip(),
                "reply": smtp_reply.strip(),
                "security": smtp_security.strip(),
                "auth": smtp_auth.strip(),
                "certificate": smtp_certificate.strip(),
                "certificate_name": next(
                    (item["name"] for item in kyocera_certificates() if item["id"] == smtp_certificate.strip()),
                    "",
                ),
                "password": mail_secret,
                "password_set": bool(mail_secret) or hub().db.setting("copier_smtp_password_set") == "1",
            })
            _remember_copier_login(account, secret)
            bad = False
        except (ValueError, OSError) as exc:
            note, bad = str(exc), True
        return _scans_redirect(f"{label}: {note}", bad, "open")

    @app.post("/scans/copier-smtp/test")
    def copier_smtp_test(smtp_host: str = Form(""), smtp_port: str = Form(""),
                         smtp_security: str = Form(""), smtp_reply: str = Form(""), smtp_user: str = Form(""),
                         smtp_password: str = Form(""), smtp_auth: str = Form("")) -> RedirectResponse:
        secret = _keep_mail_password(smtp_password)
        host = smtp_host.strip()
        try:
            note = copiersmtp.check({
                "host": host,
                "port": smtp_port,
                "security": smtp_security,
                "reply": smtp_reply,
                "user": smtp_user,
                "password": secret,
                "auth": smtp_auth,
            })
            bad = False
        except (ValueError, OSError) as exc:
            note, bad = str(exc) or "The SMTP server did not accept these settings.", True
        if host and secret and secret in note:
            note = "The SMTP server refused the sign-in."
        hub().db.log(f"SMTP check for {host or 'the saved server'}: {'ok' if not bad else 'failed'}")
        return _scans_redirect(note, bad, "open")

    @app.post("/api/smtp/configure")
    async def api_smtp(request: Request) -> dict:
        body = await request.json()
        if not isinstance(body, dict):
            raise HTTPException(400, "Enter the mail settings.")
        mapped = {
            "provider": body.get("provider") or "",
            "m365_tenant": body.get("tenant_id") or "",
            "m365_client": body.get("client_id") or "",
            "m365_secret": body.get("client_secret") or "",
            "mail_from": body.get("sender_account") or "",
            "smtp_host": body.get("smtp_host") or "",
            "smtp_port": str(body.get("smtp_port") or ""),
            "smtp_user": body.get("smtp_user") or "",
            "smtp_password": body.get("smtp_password") or "",
        }
        try:
            note = smtprelay.configure_mail(hub().db, mapped)
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"status": "ok", "message": note}

    @app.get("/api/scans")
    def api_scans(folder: str = "") -> dict:
        if folder:
            return {"folder": folder, "files": scans.list_scans(folder)}
        return {"folders": [
            {"folder": contact["smb_folder_name"], "files": scans.list_scans(str(contact["smb_folder_name"]))}
            for contact in hub().db.contacts()
        ]}

    @app.get("/api/scans/download/{folder}/{filename}")
    def scan_download(folder: str, filename: str) -> FileResponse:
        try:
            path = scans.resolve_scan(folder, filename)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc
        kinds = {".pdf": "application/pdf", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                 ".tif": "image/tiff", ".tiff": "image/tiff"}
        return FileResponse(path, media_type=kinds.get(path.suffix.lower(), "application/octet-stream"), filename=filename)

    @app.get("/api/scans/thumbnail/{folder}/{filename}")
    def scan_thumbnail(folder: str, filename: str) -> Response:
        try:
            image = scans.thumbnail(folder, filename)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc
        if not image:
            raise HTTPException(404, "No preview for that scan.")
        return Response(image, media_type="image/jpeg")

    @app.get("/discovery", response_class=HTMLResponse)
    def discovery_page(request: Request, job: str = "", notice: str = "") -> HTMLResponse:
        return templates.TemplateResponse(request, "discovery.html", {
            "status": hub().status(),
            "job": hub().jobs.get(job) if job else None,
            "job_id": job,
            "printers": hub().shown_printers(),
            "removed": hub().db.removed_copiers(),
            "notice": notice,
        })

    @app.get("/printers/{printer_id}", response_class=HTMLResponse)
    def printer_page(request: Request, printer_id: str, notice: str = "", bad: int = 0, tab: str = "") -> HTMLResponse:
        printer = hub().shown_printer(printer_id)
        if not printer:
            raise HTTPException(404, "That copier is not on this host.")
        view = _printer_view(printer, notice, bool(bad), request)
        view["page_tab"] = tab if tab in {"scans", "notices", "machine"} else "printers"
        if view["page_tab"] == "machine":
            view["page_tab"] = "notices"
        return templates.TemplateResponse(request, "printer_detail.html", view)

    @app.post("/printers/{printer_id}/prediction", response_class=HTMLResponse)
    async def save_prediction(request: Request, printer_id: str) -> HTMLResponse:
        printer = hub().shown_printer(printer_id)
        if not printer:
            raise HTTPException(404, "That copier is not on this host.")
        form = await request.form()
        which = str(form.get("which") or "")
        try:
            if which == "dates":
                hub().db.set_copier_dates(
                    printer_id,
                    predict.parse_date(form.get("in_service")),
                    predict.parse_date(form.get("lease_end")),
                )
                note = "Saved the dates."
            elif which == "specs":
                hub().db.save_model_spec(
                    str(printer.get("brand") or ""),
                    str(printer.get("model") or ""),
                    predict.spec_from_form(form),
                )
                note = "Saved the rated figures for this model. They apply to every copier of this model."
            else:
                note = "Nothing to save."
            bad = False
        except ValueError as exc:
            note = str(exc)
            bad = True
        fresh = hub().shown_printer(printer_id) or printer
        view = _printer_view(fresh, note, bad, request)
        view["open_panel"] = "predict"
        view["page_tab"] = "notices"
        return templates.TemplateResponse(request, "printer_detail.html", view)

    @app.post("/printers/{printer_id}/driver")
    async def upload_copier_driver(printer_id: str, file: UploadFile = File(...)) -> RedirectResponse:
        printer = hub().db.printer(printer_id)
        if not printer:
            raise HTTPException(404, "That copier is not on this host.")
        payload = await file.read()
        try:
            driverstore.stage_copier(printer_id, str(printer.get("brand") or ""), file.filename or "driver.zip", payload)
        except driverstore.DriverError as exc:
            return RedirectResponse(f"/printers/{printer_id}?notice={quote(str(exc))}&bad=1", status_code=303)
        hub().db.set_driver_file(printer_id, driverstore.copier_folder(printer_id, str(printer.get("brand") or "")))
        hub().db.log(f"Saved a driver for {printer.get('brand')} {printer.get('model')} only")
        note = "Saved for this copier. Create the shared printer when employees should use this file."
        return RedirectResponse(f"/printers/{printer_id}?notice={quote(note)}", status_code=303)

    @app.post("/printers/{printer_id}/driver/remove")
    def remove_copier_driver(printer_id: str) -> RedirectResponse:
        printer = hub().db.printer(printer_id)
        if not printer:
            raise HTTPException(404, "That copier is not on this host.")
        folder = str(printer.get("driver_file") or "")
        if folder:
            try:
                driverstore.discard_package(folder)
            except driverstore.DriverError:
                pass
        hub().db.set_driver_file(printer_id, "")
        hub().db.log(f"Removed the driver uploaded for {printer.get('brand')} {printer.get('model')}")
        return RedirectResponse(
            f"/printers/{printer_id}?notice={quote('Removed the file uploaded for this copier.')}",
            status_code=303,
        )

    def _connect_copier(printer_id: str, admin_user: str, admin_password: str, restore: bool) -> RedirectResponse:
        printer = hub().shown_printer(printer_id)
        if not printer:
            raise HTTPException(404, "That copier is not on this host.")
        label = f"{printer['brand']} {printer['model']}".strip()
        back = f"/printers/{printer_id}"
        if not restore and not scanmode.listening(hub().db):
            return RedirectResponse(f"{back}?notice={quote('Save the closed relay on the Scans page first.')}&bad=1&tab=scans", status_code=303)
        try:
            account, secret = _copier_login(admin_user, admin_password)
            if restore:
                changes = scanmode.undo_changes(hub().db, printer_id)
                if not changes or not changes.get("host"):
                    raise ValueError("There is no previous mail server to put back.")
                note = copiersmtp.push_smtp(printer, account, secret, changes)
                scanmode.clear_undo(hub().db, printer_id)
                note = f"Put the previous mail server back. {note}"
            else:
                current = copiersmtp.pull_smtp(printer, account, secret)
                scanmode.remember_undo(hub().db, printer_id, current)
                changes = scanmode.relay_changes(hub().db, hub().ip)
                try:
                    note = copiersmtp.push_smtp(printer, account, secret, changes)
                except ValueError as exc:
                    if "choices" not in str(exc).lower():
                        raise
                    relaxed = dict(changes)
                    relaxed["security"] = ""
                    relaxed["auth"] = ""
                    note = copiersmtp.push_smtp(printer, account, secret, relaxed)
                    note += " The copier kept its own security and sign-in words. If a scan does not arrive, set those on the copier to no encryption and sign-in."
                note = f"This copier now sends scans to TraKoRi. {note}"
            bad = False
        except (ValueError, OSError) as exc:
            note, bad = str(exc), True
        return RedirectResponse(f"{back}?notice={quote(f'{label}: {note}')}&bad={1 if bad else 0}&tab=scans", status_code=303)

    @app.post("/printers/{printer_id}/one-touch")
    def printer_one_touch(printer_id: str, one_touch: str = Form("")) -> RedirectResponse:
        """Older copier pages posted here. One Touch is chosen on the address book."""
        return RedirectResponse(
            "/address-book?notice=" + quote("Choose One Touch on the address book.") + "&bad=0",
            status_code=303,
        )

    @app.post("/printers/{printer_id}/scan-connect")
    def printer_scan_connect(printer_id: str, admin_user: str = Form("admin"),
                             admin_password: str = Form("")) -> RedirectResponse:
        return _connect_copier(printer_id, admin_user, admin_password, False)

    @app.post("/printers/{printer_id}/scan-connect/undo")
    def printer_scan_undo(printer_id: str, admin_user: str = Form("admin"),
                          admin_password: str = Form("")) -> RedirectResponse:
        return _connect_copier(printer_id, admin_user, admin_password, True)

    def _job_source(printer: dict, requested: str) -> str:
        names = _share_names(printer)
        if requested and requested in names:
            return requested
        return str(printer.get("shared_name") or "")

    def _job_drivers(printer: dict) -> list[dict]:
        saved = {str(row["share_name"]): row for row in hub().db.queue_profiles(str(printer["id"]))}
        drivers = []
        for name in _share_names(printer):
            row = saved.get(name) or {"share_name": name, "devmode_blob": b""}
            shown = _show_profile(row)
            shown["original"] = name == printer.get("shared_name")
            drivers.append(shown)
        return drivers

    def _job_context(printer: dict, notice: str = "", bad: bool = False, prompt: str = "",
                     queue_name: str = "", proposal: dict | None = None, source: str = "") -> dict:
        source = _job_source(printer, source)
        load_error = ""
        currents: dict[str, str] = {}
        try:
            capability = printticket.read_capabilities(source)
            shown = printticket.present(capability)
            currents = printticket.current_labels(source, capability)
        except printticket.PrintTicketError as exc:
            shown = {"primary": [], "more": [], "more_hidden": 0, "groups": []}
            load_error = str(exc)
        main = str(printer.get("shared_name") or "")
        preset = bool(source) and source != main
        chosen = {}
        if proposal:
            for item in proposal.get("selected") or []:
                chosen[item["feature"]] = item["option"]
        elif preset:
            for item in aijobs.saved_choices(hub().db, source):
                chosen[item["feature"]] = item["option"]
        return {
            "status": hub().status(),
            "printer": printer,
            "choices": shown,
            "chosen": chosen,
            "currents": currents,
            "proposal": proposal,
            "prompt": prompt,
            "queue_name": queue_name,
            "shares": _share_names(printer),
            "drivers": _job_drivers(printer),
            "source": source,
            "preset": preset,
            "load_error": load_error,
            "notice": notice,
            "notice_bad": bad,
        }

    def _job_printer(printer_id: str) -> dict:
        printer = hub().shown_printer(printer_id)
        if not printer:
            raise HTTPException(404, "That copier is not on this host.")
        return printer

    @app.get("/printers/{printer_id}/job", response_class=HTMLResponse)
    def job_page(request: Request, printer_id: str, notice: str = "", bad: int = 0, driver: str = "") -> HTMLResponse:
        printer = _job_printer(printer_id)
        return templates.TemplateResponse(request, "job.html", _job_context(printer, notice, bool(bad), source=driver))

    @app.post("/printers/{printer_id}/job/apply", response_class=HTMLResponse)
    async def job_apply(request: Request, printer_id: str, queue_name: str = Form(""), prompt: str = Form(""),
                        source: str = Form(""), picture: UploadFile | None = File(None)) -> HTMLResponse:
        printer = _job_printer(printer_id)
        image = b""
        if picture is not None and picture.filename:
            image = await picture.read()
        driver = _job_source(printer, source)
        try:
            proposal = aijobs.apply_described(hub(), printer_id, driver, prompt, image or None, queue_name)
            done = proposal.get("done") or []
            missing = proposal.get("warnings") or []
            if done and missing:
                note = f"Applied {len(done)} setting{'s' if len(done) != 1 else ''} on {driver}. {len(missing)} could not be applied."
                bad = False
            elif done:
                note = f"Applied {len(done)} setting{'s' if len(done) != 1 else ''} on {driver}."
                bad = False
            else:
                note = "Nothing was changed."
                bad = True
        except aijobs.JobError as exc:
            proposal, note, bad = None, str(exc), True
        fresh = _job_printer(printer_id)
        return templates.TemplateResponse(
            request, "job.html", _job_context(fresh, note, bad, prompt, queue_name, proposal, driver),
        )

    @app.post("/printers/{printer_id}/job/create", response_class=HTMLResponse)
    def job_create(request: Request, printer_id: str, queue_name: str = Form(""), source: str = Form(""),
                   choice: list[str] = Form(default=[])) -> HTMLResponse:
        printer = _job_printer(printer_id)
        driver = _job_source(printer, source)
        selected = []
        for item in choice:
            feature, _, option = str(item).partition("|")
            if feature and option:
                selected.append({"feature": feature, "option": option})
        try:
            result = aijobs.create(hub(), printer_id, driver, queue_name, selected)
            note, bad = f"Added {result['shared_name']}. {result['summary']}", False
            queue_name = ""
            driver = str(result.get("shared_name") or driver)
        except aijobs.JobError as exc:
            note, bad = str(exc), True
        fresh = _job_printer(printer_id)
        return templates.TemplateResponse(request, "job.html", _job_context(fresh, note, bad, "", queue_name, source=driver))

    @app.post("/printers/{printer_id}/job/update", response_class=HTMLResponse)
    def job_update(request: Request, printer_id: str, source: str = Form(""),
                   choice: list[str] = Form(default=[])) -> HTMLResponse:
        printer = _job_printer(printer_id)
        driver = _job_source(printer, source)
        selected = []
        for item in choice:
            feature, _, option = str(item).partition("|")
            if feature and option:
                selected.append({"feature": feature, "option": option})
        try:
            result = aijobs.update(hub(), printer_id, driver, selected)
            note, bad = f"Updated {result['shared_name']}. {result['summary']}", False
        except aijobs.JobError as exc:
            note, bad = str(exc), True
        fresh = _job_printer(printer_id)
        return templates.TemplateResponse(request, "job.html", _job_context(fresh, note, bad, source=driver))

    @app.post("/printers/{printer_id}/job/sample", response_class=HTMLResponse)
    def job_sample(request: Request, printer_id: str, source: str = Form(""), share: str = Form("")) -> HTMLResponse:
        printer = _job_printer(printer_id)
        driver = _job_source(printer, source or share)
        try:
            outcome = aijobs.sample(hub(), printer_id, driver)
            if outcome["sent"]:
                note, bad = f"Printed 4 pages on {outcome['share']}.", False
            else:
                note, bad = "Test mode: nothing was printed.", False
        except aijobs.JobError as exc:
            note, bad = str(exc), True
        return templates.TemplateResponse(request, "job.html", _job_context(printer, note, bad, source=driver))

    @app.get("/settings/ai", response_class=HTMLResponse)
    def ai_settings_page(request: Request, notice: str = "", bad: int = 0) -> HTMLResponse:
        return templates.TemplateResponse(request, "ai_settings.html", {
            "status": hub().status(),
            "config": aijobs.public_config(hub().db),
            "notice": notice,
            "notice_bad": bool(bad),
        })

    @app.post("/settings/ai")
    def ai_settings_save(mode: str = Form("BYOK"), provider_name: str = Form("openai"), base_url: str = Form(""),
                         api_key: str = Form(""), text_model: str = Form(""), vision_model: str = Form(""),
                         use_preset: str = Form("")) -> RedirectResponse:
        try:
            note = aijobs.save_connection(hub().db, {
                "mode": mode, "provider_name": provider_name, "base_url": base_url,
                "api_key": api_key, "text_model": text_model, "vision_model": vision_model,
                "use_preset": use_preset,
            })
            return RedirectResponse(f"/settings/ai?notice={quote(note)}", status_code=303)
        except aijobs.JobError as exc:
            return RedirectResponse(f"/settings/ai?notice={quote(str(exc))}&bad=1", status_code=303)
        except Exception:
            return RedirectResponse(
                f"/settings/ai?notice={quote('The connection could not be checked. Try again.')}&bad=1",
                status_code=303,
            )

    def _monitor_for(printer: dict) -> dict:
        try:
            view = monitor.for_page(hub().db, printer, fresh=False)
        except Exception:
            view = {}
        return view if isinstance(view, dict) else {}

    def _supply_rows(printer: dict) -> list:
        rows = _monitor_for(printer).get("supply_rows") or []
        return rows if isinstance(rows, list) else []

    def _copier_notices(printer: dict, view: dict, supplies: list) -> list[dict[str, str]]:
        """Warnings, errors, and other facts the office should see for this copier."""
        notices: list[dict[str, str]] = []

        def add(level: str, title: str, text: str) -> None:
            message = " ".join(str(text or "").split())
            if not message:
                return
            if any(row["text"] == message for row in notices):
                return
            notices.append({"level": level, "title": title, "text": message})

        add("error", "Error", str(printer.get("last_error") or ""))
        add("warning", "Address", str(printer.get("address_warning") or ""))
        status = " ".join(str(printer.get("status") or "").split())
        short = status.upper() in {"ONLINE", "PROVISIONED", "OFFLINE", "ERROR", "SLEEPING", "PRINTING", "READY", "DISCOVERED"} or status.lower() in {"printing", "warming up", "ready"}
        if status and not short:
            add("error", "Copier", status)
        elif status.upper() == "OFFLINE":
            add("error", "Offline", "This copier cannot be reached right now.")
        if not printer.get("driver_installed"):
            add("warning", "Driver", "The driver is not saved on this PC.")
        elif not printer.get("queue_ready"):
            add("warning", "Shared printer", "The shared printer has not been created yet.")
        for alert in view.get("alerts") or []:
            if isinstance(alert, dict):
                level = "error" if str(alert.get("severity") or "") == "critical" else "warning"
                add(level, "Alert", str(alert.get("text") or ""))
            else:
                add("warning", "Alert", str(alert))
        for row in supplies or []:
            if not isinstance(row, dict):
                continue
            percent = row.get("percent")
            label = str(row.get("label") or "Supply")
            note = str(row.get("note") or "")
            if isinstance(percent, int) and percent <= 10:
                add("warning", "Supply", f"{label} is at {percent}%.")
            elif note and any(word in note.lower() for word in ("low", "empty", "replace", "missing")):
                add("warning", "Supply", f"{label}: {note}")
        for tray in view.get("paper") or []:
            if not isinstance(tray, dict):
                continue
            label = str(tray.get("label") or "").strip()
            name = str(tray.get("name") or "Tray").strip() or "Tray"
            if label and any(word in label.lower() for word in ("empty", "low", "out", "missing")):
                add("warning", "Paper", f"{name}: {label}")
        for line in view.get("security") or []:
            text = str(line or "")
            if any(word in text.lower() for word in ("factory password", "public", "telnet is open", "ftp is open", "tls 1.0", "only on http")):
                add("warning", "Security", text)
        prediction = view.get("prediction") if isinstance(view.get("prediction"), dict) else {}
        for key, title in (("toner", "Toner"), ("parts", "Parts"), ("life", "Life"), ("size", "Volume"), ("lease", "Lease")):
            rows = prediction.get(key)
            if isinstance(rows, dict):
                rows = [rows]
            if not isinstance(rows, list):
                continue
            for row in rows:
                if isinstance(row, dict) and row.get("act"):
                    add("warning", title, str(row.get("text") or ""))
        scans = view.get("scans") if isinstance(view.get("scans"), dict) else {}
        failed = scans.get("failed")
        if isinstance(failed, int) and failed:
            add("error", "Scans", f"{failed} scan{'s' if failed != 1 else ''} did not send.")
        return notices

    def _home_note(printer: dict) -> str:
        last = " ".join(str(printer.get("last_error") or "").split())
        if last:
            return last
        warning = " ".join(str(printer.get("address_warning") or "").split())
        if warning:
            return warning
        status = " ".join(str(printer.get("status") or "").split())
        short = status.upper() in {"ONLINE", "PROVISIONED", "OFFLINE", "ERROR", "SLEEPING", "PRINTING", "READY", "DISCOVERED"} or status.lower() in {"printing", "warming up", "ready"}
        if status and not short:
            return status
        if status.upper() == "OFFLINE":
            return "This copier cannot be reached right now."
        if not printer.get("driver_installed"):
            return "The driver is not saved on this PC."
        return ""

    def _printer_view(printer: dict, notice: str = "", bad: bool = False, request: Request | None = None) -> dict:
        if "driver_installed" not in printer:
            fresh = hub().shown_printer(str(printer.get("id") or ""))
            if fresh:
                printer = fresh
        shown = dict(printer)
        monitor_view = _monitor_for(shown)
        supply_rows = monitor_view.get("supply_rows") if isinstance(monitor_view.get("supply_rows"), list) else []
        if not config.simulate():
            chosen = driverstore.choose_ppd(printer) if not config.is_windows() else driverstore.choose(printer)
            if chosen:
                shown["driver_name"] = str(chosen["driver_name"])
        saved = hub().db.queue_profiles(str(printer["id"]))
        profiles = [_show_profile(row) for row in saved]
        if not any(row["share_name"] == printer.get("shared_name") for row in saved):
            profiles.insert(0, _show_profile({
                "id": 0,
                "share_name": printer.get("shared_name") or "",
                "devmode_blob": b"",
                "default_color_mode": "",
                "default_duplex": "",
                "paper_size": "",
            }, virtual=True))
        if not config.simulate():
            for profile in profiles:
                if profile.get("captured"):
                    continue
                live = spooler.queue_settings(str(profile.get("share_name") or ""))
                for key in ("color_label", "sides_label", "paper_label"):
                    if live.get(key) and not profile.get(key):
                        profile[key] = live[key]
        for profile in profiles:
            profile["access"] = hub().db.access_names(str(profile.get("share_name") or ""))
        original_name = str(printer.get("shared_name") or "")
        profiles.sort(key=lambda row: (0 if row.get("share_name") == original_name else 1, str(row.get("share_name") or "").lower()))
        return {
            "status": hub().status(),
            "printer": shown,
            "profiles": profiles,
            "notice": notice,
            "notice_bad": bad,
            "groups_on": hub().db.groups_enabled(),
            "on_office_pc": bool(request and _on_office_pc(request)),
            "scan_undo": scanmode.has_undo(hub().db, str(printer.get("id") or "")),
            "scan_listening": scanmode.listening(hub().db),
            "scan_port": scanmode.active_port(hub().db),
            "scan_server": scanmode.scan_server(hub().db, str(hub().ip or "")),
            "scan_sender": scanmode.mailbox_address(hub().db),
            "scan_mail": scanrelay.refresh_sender(hub().db),
            "scan_on_network": scanmode.copiers_on_this_network(hub().db),
            "relay_user": "trakori",
            "relay_password": scans.inbound_password(hub().db) if scanmode.listening(hub().db) else "",
            "admin_user": hub().db.setting("copier_admin_user") or "admin",
            "monitor": monitor_view,
            "supplies": supply_rows,
            "notices": _copier_notices(shown, monitor_view, supply_rows),
            "open_panel": "",
        }

    def _driver_row(printer: dict, profile_id: int) -> dict | None:
        if profile_id == 0:
            saved = hub().db.queue_profiles(str(printer["id"]))
            match = next((row for row in saved if row["share_name"] == printer.get("shared_name")), None)
            if match:
                return match
            return {
                "id": 0,
                "printer_id": printer["id"],
                "share_name": printer.get("shared_name") or "",
            }
        row = hub().db.queue_profile(profile_id)
        if not row or row["printer_id"] != printer["id"]:
            return None
        return row

    def _render_printer(request: Request, printer_id: str, note: str, bad: bool) -> HTMLResponse:
        printer = hub().shown_printer(printer_id)
        if not printer:
            raise HTTPException(404, "That copier is not on this host.")
        return templates.TemplateResponse(request, "printer_detail.html", _printer_view(printer, note, bad, request))

    def _share_names(printer: dict) -> list[str]:
        names = [str(printer.get("shared_name") or "")]
        for row in hub().db.queue_profiles(str(printer.get("id") or "")):
            share = str(row.get("share_name") or "")
            if share and share not in names:
                names.append(share)
        return [name for name in names if name]

    def _note_reported_account(request: Request, computer: str, user: str) -> None:
        """Remember the computer and Windows account TraKoRi-Connect reported.

        The name is not trusted with a printer. With groups on, it waits until
        an administrator adds it to a group.
        """
        account = " ".join(str(user or "").split())
        if not computers.keep_account(account):
            return
        ip = _peer(request)
        db = hub().db
        if ip in {"127.0.0.1", "::1", "localhost", "testclient", ""}:
            name = " ".join(str(computer or "").split())
            if not name:
                name = str(hub().status().get("host_name") or "").split(".")[0]
            if not name:
                return
            computer_id = db.remember_computer(name, "")
        else:
            db.claim_computer(computer, ip)
            row = db.computer_by_ip(ip)
            computer_id = int(row["id"]) if row else 0
        if computer_id:
            db.remember_account(computer_id, account)

    def _client_may_use(request: Request, share: str, computer: str = "", user: str = "") -> bool:
        """The office PC can fetch a setup script. A Windows account only gets its groups' drivers."""
        if not hub().db.groups_enabled():
            return True
        ip = _peer(request)
        account = " ".join(str(user or "").split())
        caller = " ".join(str(computer or "").split())
        office = ip in {"127.0.0.1", "::1", "localhost", "testclient"} or _on_office_pc(request)
        if office and not account:
            return True
        if not caller and office:
            caller = str(hub().status().get("host_name") or "").split(".")[0]
        if not share or not caller or not account:
            return False
        return hub().db.computer_can_use(share, caller, "" if ip == "testclient" else ip, account)

    def _peer(request: Request) -> str:
        return request.client.host if request.client else ""

    def _on_office_pc(request: Request) -> bool:
        if config.simulate():
            return True
        return gate.from_this_pc(_peer(request), hub().status()["ip_address"])

    def _install_computer(request: Request) -> tuple[str, str]:
        """The computer and the Windows account opening Add printer."""
        host = _peer(request)
        if host in {"127.0.0.1", "::1", "localhost"} or _on_office_pc(request):
            if host == "testclient":
                return "", ""
            name = str(hub().status().get("host_name") or "").split(".")[0]
            if name:
                hub().db.remember_computer(
                    name, "" if host == "testclient" else hub().status().get("ip_address") or "",
                    adopt_address=True,
                )
            return name, computers.signed_in_account()
        return hub().db.claim_computer("", host), ""

    @app.get("/install", response_class=HTMLResponse)
    def install_page(request: Request, notice: str = "") -> HTMLResponse:
        computer, person = _install_computer(request)
        groups_on = hub().db.groups_enabled()
        holdout = ""
        shown = []
        if not groups_on:
            for printer in hub().shown_printers():
                if printer["status"] != "ONLINE" or not printer.get("queue_ready"):
                    continue
                names = _share_names(printer)
                if not names:
                    continue
                row = dict(printer)
                row["shared_name"] = ", ".join(names)
                shown.append(row)
        elif computer and person:
            for printer in hub().shown_printers():
                allowed = [
                    share for share in _share_names(printer)
                    if hub().db.computer_can_use(share, computer, _peer(request), person)
                ]
                if not allowed:
                    continue
                row = dict(printer)
                row["shared_name"] = ", ".join(allowed)
                shown.append(row)
            if not shown:
                holdout = (
                    f"{person} on {computer} is not in a group that has a driver. "
                    "On the office PC, open Users, add that account to a group, and add a driver to the group."
                )
        else:
            holdout = "TraKoRi-Connect adds the drivers for the Windows account that is signed in on this computer."
        kind = client_platform(request.headers.get("user-agent", ""))
        guest = bool(getattr(request.state, "guest", False))
        if not guest:
            kind = "both"
        return templates.TemplateResponse(request, "install.html", {
            "status": hub().status(), "printers": shown, "holdout": holdout,
            "computer": computer, "person": person, "groups_on": groups_on,
            "sign_code": "" if guest else clientsign.short_code(),
            "point_and_print": hub().db.setting("point_and_print") == "1",
            "guest": guest,
            "notice": notice,
            "client_os": kind,
        })

    @app.post("/install/point-and-print")
    def point_and_print_post(enabled: str = Form("")) -> RedirectResponse:
        hub().db.set_setting("point_and_print", "1" if enabled in {"1", "on"} else "0")
        note = (
            "Windows may install this office's driver without an administrator prompt."
            if enabled in {"1", "on"}
            else "Driver installs keep the normal Windows administrator prompt."
        )
        return RedirectResponse(f"/install?notice={quote(note)}", status_code=303)

    def _users_only_here(request: Request) -> RedirectResponse | None:
        if _on_office_pc(request):
            return None
        return RedirectResponse(
            "/users?notice=Open%20Users%20on%20the%20office%20PC.%20Another%20computer%20cannot%20change%20this.&bad=1",
            status_code=303,
        )

    @app.get("/users", response_class=HTMLResponse)
    def users_page(request: Request, notice: str = "", bad: int = 0) -> HTMLResponse:
        db = hub().db
        office = _on_office_pc(request)
        if office and not config.simulate():
            host_name = str(hub().status().get("host_name") or "").split(".")[0]
            if host_name:
                computer_id = db.remember_computer(
                    host_name, hub().status().get("ip_address") or "", adopt_address=True,
                )
                read, names = computers.accounts_on("")
                if read and computer_id:
                    db.replace_accounts(computer_id, names)
                    db.mark_accounts_seen(computer_id)
        listed = []
        for account in db.accounts():
            row = dict(account)
            row["groups"] = []
            row["drivers"] = []
            listed.append(row)
        shares = []
        for share in computers.shares_for(db):
            rules = db.share_access(share["share"])
            shares.append({
                **share,
                "group_ids": {int(rule["target_id"]) for rule in rules if rule["kind"] == "group"},
            })
        groups = []
        by_id = {int(account["id"]): account for account in listed}
        for group in db.groups():
            member_ids = set(db.group_member_ids(int(group["id"])))
            members = [by_id[item] for item in sorted(member_ids) if item in by_id]
            assigned = [share for share in shares if int(group["id"]) in share["group_ids"]]
            driver_names = [share["share"] for share in assigned]
            for member in members:
                if group["name"] not in member["groups"]:
                    member["groups"].append(group["name"])
                for name in driver_names:
                    if name not in member["drivers"]:
                        member["drivers"].append(name)
            groups.append({
                **group,
                "member_ids": member_ids,
                "members": members,
                "drivers": driver_names,
                "assigned": assigned,
                "open_shares": [share for share in shares if int(group["id"]) not in share["group_ids"]],
            })
        machines = []
        for computer in db.computers():
            row = dict(computer)
            row["seen"] = _clock(str(computer.get("last_seen") or ""))
            row["accounts"] = [account for account in listed if int(account["computer_id"]) == int(computer["id"])]
            machines.append(row)
        return templates.TemplateResponse(request, "users.html", {
            "status": hub().status(),
            "computers": machines,
            "accounts": listed,
            "groups": groups,
            "shares": shares,
            "notice": notice,
            "notice_bad": bool(bad),
            "office": office,
            "groups_on": db.groups_enabled(),
        })

    @app.post("/users/scan")
    def users_scan(request: Request) -> RedirectResponse:
        refused = _users_only_here(request)
        if refused:
            return refused
        db = hub().db
        skip = {str(printer.get("ip_address") or "") for printer in db.printers()}
        try:
            result = computers.scan_network(skip)
        except OSError as exc:
            return RedirectResponse(f"/users?notice={quote(str(exc))}&bad=1", status_code=303)
        found = result.get("computers") or []
        for gateway in computers.gateways():
            row = db.computer_by_ip(gateway)
            if row and str(row["name"]) == gateway:
                db.delete_computer(int(row["id"]))
        printer_ips = {str(printer.get("ip_address") or "") for printer in db.printers()}
        saved = []
        for item in found:
            if item.get("ip") in printer_ips:
                continue
            if not item.get("local") and not (item.get("accounts_read") and item.get("accounts")):
                continue
            saved.append(item)
        users = 0
        count = 0
        host_name = str(hub().status().get("host_name") or "").split(".")[0].lower()
        for item in saved:
            found_name = str(item.get("name") or "").split(".")[0].lower()
            computer_id = db.remember_computer(
                item["name"], item.get("ip") or "", item.get("mac") or "",
                adopt_address=bool(item.get("local")) or bool(host_name and found_name == host_name),
            )
            if item.get("accounts_read") and computer_id:
                names = [name for name in item.get("accounts") or [] if computers.keep_account(name)]
                db.replace_accounts(computer_id, names)
                db.mark_accounts_seen(computer_id)
                if names:
                    count += 1
                    users += len(names)
        answered = int(result.get("answered") or 0)
        timed_out = int(result.get("timed_out") or 0)
        unfinished = int(result.get("unfinished") or 0)
        address_word = "address" if answered == 1 else "addresses"
        computer_word = "computer" if count == 1 else "computers"
        user_word = "user" if users == 1 else "users"
        notice = (
            f"{answered} {address_word} answered. {timed_out} addresses timed out. "
            f"Found {count} {computer_word} with {users} {user_word}. "
            "A device with no accounts is left off this list."
        )
        if unfinished:
            notice += f" {unfinished} that answered did not finish."
        return RedirectResponse(f"/users?notice={quote(notice)}", status_code=303)

    @app.post("/users/computers")
    def users_add(request: Request, user: str = Form(""), name: str = Form(""), ip: str = Form("")) -> RedirectResponse:
        refused = _users_only_here(request)
        if refused:
            return refused
        try:
            account = " ".join(user.split())
            computer_name = " ".join(name.split())
            if not account or not computer_name:
                raise ValueError("Type the Windows user and the computer it is on.")
            if not computers.keep_account(account):
                raise ValueError("That is a built-in Windows account, not a person who signs in.")
            computer_id = hub().db.remember_computer(computer_name, ip.strip())
            if not computer_id:
                raise ValueError("Type the computer's Windows name.")
            hub().db.remember_account(computer_id, account)
        except ValueError as exc:
            return RedirectResponse(f"/users?notice={quote(str(exc))}&bad=1", status_code=303)
        return RedirectResponse(f"/users?notice={quote(f'Added {account} on {computer_name}.')}", status_code=303)

    @app.post("/users/accounts/{account_id}/group")
    def users_account_group(account_id: int, request: Request, group: str = Form("")) -> RedirectResponse:
        refused = _users_only_here(request)
        if refused:
            return refused
        if not str(group).isdigit():
            return RedirectResponse("/users?notice=Choose%20a%20group.&bad=1", status_code=303)
        try:
            hub().db.add_group_member(int(group), account_id)
        except ValueError as exc:
            return RedirectResponse(f"/users?notice={quote(str(exc))}&bad=1", status_code=303)
        return RedirectResponse("/users?notice=Added%20that%20user%20to%20the%20group.", status_code=303)

    @app.post("/users/groups/activation")
    def users_groups_activation(request: Request, enabled: str = Form("0")) -> RedirectResponse:
        refused = _users_only_here(request)
        if refused:
            return refused
        on = enabled == "1"
        hub().db.set_groups_enabled(on)
        if on:
            note = "Groups are on. A Windows account only receives the printers in its groups."
        else:
            note = "Groups are off. Every shared driver is available."
        hub().db.log(note)
        return RedirectResponse(f"/users?notice={quote(note)}", status_code=303)

    @app.post("/users/groups")
    def users_group(request: Request, name: str = Form("")) -> RedirectResponse:
        refused = _users_only_here(request)
        if refused:
            return refused
        try:
            hub().db.create_group(name)
        except ValueError as exc:
            return RedirectResponse(f"/users?notice={quote(str(exc))}&bad=1", status_code=303)
        return RedirectResponse(
            f"/users?notice={quote(f'Added {name.strip()}. It has no drivers until you add them.')}",
            status_code=303,
        )

    @app.post("/users/groups/{group_id}/members")
    async def users_members(group_id: int, request: Request) -> RedirectResponse:
        refused = _users_only_here(request)
        if refused:
            return refused
        form = await request.form()
        chosen = str(form.get("account") or "")
        if not chosen.isdigit():
            return RedirectResponse("/users?notice=Choose%20a%20user%20to%20add.&bad=1", status_code=303)
        try:
            hub().db.add_group_member(group_id, int(chosen))
        except ValueError as exc:
            return RedirectResponse(f"/users?notice={quote(str(exc))}&bad=1", status_code=303)
        return RedirectResponse("/users?notice=Added%20that%20user%20to%20the%20group.", status_code=303)

    @app.post("/users/groups/{group_id}/members/{computer_id}/remove")
    def users_member_remove(group_id: int, computer_id: int, request: Request) -> RedirectResponse:
        refused = _users_only_here(request)
        if refused:
            return refused
        hub().db.remove_group_member(group_id, computer_id)
        return RedirectResponse("/users?notice=Removed%20that%20user%20from%20the%20group.", status_code=303)

    @app.post("/users/groups/{group_id}/drivers/add")
    async def users_group_driver_add(group_id: int, request: Request) -> RedirectResponse:
        refused = _users_only_here(request)
        if refused:
            return refused
        group = hub().db.one("SELECT name FROM groups WHERE id=?", (group_id,))
        if not group:
            return RedirectResponse("/users?notice=That%20group%20is%20not%20here.&bad=1", status_code=303)
        form = await request.form()
        share = str(form.get("share") or "")
        known = {item["share"] for item in computers.shares_for(hub().db)}
        if share not in known:
            return RedirectResponse("/users?notice=Choose%20a%20driver%20to%20add.&bad=1", status_code=303)
        try:
            hub().db.add_group_share(group_id, share)
        except ValueError as exc:
            return RedirectResponse(f"/users?notice={quote(str(exc))}&bad=1", status_code=303)
        return RedirectResponse(f"/users?notice={quote(f'Added {share} to {group["name"]}.')}", status_code=303)

    @app.post("/users/groups/{group_id}/drivers/remove")
    async def users_group_driver_remove(group_id: int, request: Request) -> RedirectResponse:
        refused = _users_only_here(request)
        if refused:
            return refused
        form = await request.form()
        hub().db.remove_group_share(group_id, str(form.get("share") or ""))
        return RedirectResponse("/users?notice=Removed%20that%20driver%20from%20the%20group.", status_code=303)

    @app.post("/users/groups/{group_id}/drivers")
    async def users_group_drivers(group_id: int, request: Request) -> RedirectResponse:
        refused = _users_only_here(request)
        if refused:
            return refused
        group = hub().db.one("SELECT name FROM groups WHERE id=?", (group_id,))
        if not group:
            return RedirectResponse("/users?notice=That%20group%20is%20not%20here.&bad=1", status_code=303)
        form = await request.form()
        known = {item["share"] for item in computers.shares_for(hub().db)}
        chosen = [str(item) for item in form.getlist("share") if str(item) in known]
        hub().db.set_group_shares(group_id, chosen)
        if chosen:
            note = f"Saved the printers for {group['name']}."
        else:
            note = f"Nobody in {group['name']} receives a printer until you check one."
        return RedirectResponse(f"/users?notice={quote(note)}", status_code=303)

    @app.post("/users/groups/{group_id}/remove")
    def users_group_remove(group_id: int, request: Request) -> RedirectResponse:
        refused = _users_only_here(request)
        if refused:
            return refused
        hub().db.delete_group(group_id)
        return RedirectResponse("/users?notice=Removed%20the%20group.", status_code=303)

    @app.post("/users/computers/{computer_id}/remove")
    def users_computer_remove(computer_id: int, request: Request) -> RedirectResponse:
        refused = _users_only_here(request)
        if refused:
            return refused
        hub().db.delete_computer(computer_id)
        return RedirectResponse(
            "/users?notice=Removed%20that%20computer%20and%20its%20users.%20TraKoRi-Connect%20takes%20away%20their%20printers%20at%20the%20next%20sign-in.",
            status_code=303,
        )

    @app.post("/users/accounts/{account_id}/remove")
    def users_account_remove(account_id: int, request: Request) -> RedirectResponse:
        refused = _users_only_here(request)
        if refused:
            return refused
        hub().db.delete_account(account_id)
        return RedirectResponse(
            "/users?notice=Removed%20that%20user.%20TraKoRi-Connect%20takes%20away%20their%20printers%20at%20the%20next%20sign-in.",
            status_code=303,
        )

    @app.post("/users/access")
    async def users_access(request: Request) -> RedirectResponse:
        refused = _users_only_here(request)
        if refused:
            return refused
        form = await request.form()
        share = str(form.get("share") or "")
        known = {item["share"] for item in computers.shares_for(hub().db)}
        if share not in known:
            return RedirectResponse("/users?notice=That%20driver%20is%20not%20on%20this%20computer.&bad=1", status_code=303)
        groups = [int(item) for item in form.getlist("group") if str(item).isdigit()]
        chosen = [int(item) for item in form.getlist("computer") if str(item).isdigit()]
        everyone = str(form.get("everyone") or "") == "1"
        hub().db.set_share_access(share, group_ids=groups, computer_ids=chosen, everyone=everyone)
        if everyone:
            note = f"Every computer can use {share}."
        elif groups or chosen:
            note = f"Saved who can use {share}."
        else:
            note = f"Nobody can use {share} until you assign a computer or a group."
        return RedirectResponse(f"/users?notice={quote(note)}", status_code=303)

    @app.get("/api/status")
    def api_status() -> dict:
        return hub().status()

    @app.get("/api/copiers/status")
    def api_copier_status() -> dict:
        shown = {str(printer.get("id") or ""): printer for printer in hub().shown_printers()}
        rows = []
        attention = 0
        for row in hub().copier_status():
            printer = dict(shown.get(str(row.get("id") or "")) or {})
            status = str(row.get("status") or printer.get("status") or "")
            if status:
                printer["status"] = status
            note = _home_note(printer)
            needs = bool(note) or status.upper() in {"OFFLINE", "ERROR"} or not printer.get("driver_installed")
            if needs:
                attention += 1
            rows.append({
                "id": str(row.get("id") or ""),
                "status": status,
                "tone": str(row.get("tone") or printer.get("status_tone") or ""),
                "note": note,
                "attention": needs,
                "brand": str(printer.get("brand") or ""),
                "model": str(printer.get("model") or ""),
                "driver_installed": bool(printer.get("driver_installed")),
                "last_error": str(printer.get("last_error") or ""),
                "address_warning": str(printer.get("address_warning") or ""),
            })
        return {"copiers": rows, "attention": attention}

    @app.get("/api/printers/{printer_id}/notices")
    def api_printer_notices(printer_id: str) -> dict:
        printer = hub().shown_printer(printer_id)
        if not printer:
            raise HTTPException(404, "That copier is not on this host.")
        view = _monitor_for(printer)
        supplies = view.get("supply_rows") if isinstance(view.get("supply_rows"), list) else []
        return {
            "id": printer_id,
            "status": str(printer.get("status") or ""),
            "tone": str(printer.get("status_tone") or ""),
            "notices": _copier_notices(printer, view, supplies),
        }

    @app.post("/api/discover")
    async def api_discover(request: Request) -> dict:
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}
        cidr = (body.get("subnet_override") or "").strip() or None
        communities = body.get("snmp_communities") or ["public"]
        if isinstance(communities, str):
            communities = [communities]
        try:
            return hub().start_discovery(cidr, [str(c) for c in communities if str(c).strip()])
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/discover/{job_id}")
    def api_discover_status(job_id: str) -> dict:
        job = hub().jobs.get(job_id)
        if not job:
            raise HTTPException(404, "That discovery job has finished or expired.")
        return job

    @app.get("/api/printers")
    def api_printers(request: Request, computer: str = "", user: str = "") -> list[dict]:
        _note_reported_account(request, computer, user)
        ip = _peer(request)
        caller = computer.strip()
        account = user.strip()
        if ip in {"127.0.0.1", "::1", "localhost"} or (ip != "testclient" and _on_office_pc(request)):
            caller = str(hub().status().get("host_name") or "").split(".")[0]
            if caller:
                hub().db.remember_computer(
                    caller, hub().status().get("ip_address") or "", adopt_address=True,
                )
            if not account:
                account = computers.signed_in_account()
        elif caller:
            caller = hub().db.claim_computer(caller, ip)
        elif ip != "testclient":
            return []
        rows = []
        for printer in hub().shown_printers():
            if _withheld(hub().db, str(printer.get("id") or "")):
                continue
            profiles = {row["share_name"]: row for row in hub().db.queue_profiles(str(printer["id"]))}
            shares = [str(printer.get("shared_name") or "")]
            for name in profiles:
                if name not in shares:
                    shares.append(name)
            stored = hub().db.printer(str(printer.get("id") or "")) or printer
            base = driverstore.revision_for_printer(stored)
            for share in shares:
                if not share:
                    continue
                if caller and not hub().db.computer_can_use(
                    share, caller, "" if ip == "testclient" else ip, account,
                ):
                    continue
                stamp = str((profiles.get(share) or {}).get("devmode_hash") or "")
                rows.append({
                    "id": printer["id"],
                    "brand": printer["brand"],
                    "model": printer["model"],
                    "serial_number": printer["serial_number"],
                    "ip_address": printer["ip_address"],
                    "mac_address": printer["mac_address"],
                    "status": printer["status"],
                    "supplies": printer["supplies"] if isinstance(printer["supplies"], dict) else {},
                    "finishers": printer["finisher_capabilities"] if isinstance(printer["finisher_capabilities"], list) else [],
                    "shared_name": share,
                    "driver_name": printer["driver_name"],
                    "driver_revision": f"{base}-{stamp[:12]}" if stamp else base,
                })
        return rows

    @app.post("/api/printers/provision")
    async def api_provision(request: Request) -> dict:
        body = await request.json()
        try:
            return hub().provision(str(body.get("printer_id") or ""), body.get("target_share_name") or None,
                                   bool(body.get("enable_airprint", True)))
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.post("/printers/{printer_id}/share", response_class=HTMLResponse)
    def save_share(request: Request, printer_id: str, share: str = Form("")) -> HTMLResponse:
        printer = hub().db.printer(printer_id)
        if not printer:
            raise HTTPException(404, "That copier is not on this host.")
        try:
            name = hub().save_share_name(printer_id, share)
            note, bad = f"Saved the share name {name}.", False
        except ValueError as exc:
            note, bad = str(exc), True
        fresh = hub().db.printer(printer_id) or printer
        return templates.TemplateResponse(request, "printer_detail.html", _printer_view(fresh, note, bad, request))

    @app.post("/printers/{printer_id}/provision")
    def provision_form(request: Request, printer_id: str, share: str = Form(""), airprint: str = Form("1")) -> HTMLResponse:
        try:
            result = hub().provision(printer_id, share.strip() or None, airprint == "1")
        except ValueError as exc:
            printer = hub().db.printer(printer_id)
            if not printer:
                raise HTTPException(404, str(exc)) from exc
            return templates.TemplateResponse(request, "printer_detail.html", _printer_view(printer, str(exc), True, request))
        printer = hub().shown_printer(printer_id)
        driver = str((printer or {}).get("driver_name") or "")
        if result["status"] == "SUCCESS":
            note, bad = f"Shared on this host. Printers and scanners shows this printer. The driver file is {driver}.", False
        else:
            note, bad = result["error"], True
        if not printer:
            return HTMLResponse(html.escape(note))
        return templates.TemplateResponse(request, "printer_detail.html", _printer_view(printer, note, bad, request))

    def _driver_overrides(color_mode: str, duplex: str, paper_size: str) -> dict[str, str]:
        chosen: dict[str, str] = {}
        if color_mode and color_mode != "KEEP":
            chosen["color_mode"] = color_mode
        if duplex and duplex != "KEEP":
            chosen["duplex"] = duplex
        if paper_size and paper_size != "KEEP":
            chosen["paper_size"] = paper_size
        return chosen

    def _choice_phrase(overrides: dict[str, str]) -> str:
        parts = []
        color = {"COLOR": "color", "MONOCHROME": "black and white"}.get(overrides.get("color_mode") or "")
        sides = {
            "SIMPLEX": "one side",
            "DUPLEX_LONG_EDGE": "both sides, long edge",
            "DUPLEX_SHORT_EDGE": "both sides, short edge",
        }.get(overrides.get("duplex") or "")
        paper = {"LETTER": "Letter", "LEGAL": "Legal", "A4": "A4"}.get(overrides.get("paper_size") or "")
        for part in (color, sides, paper):
            if part:
                parts.append(part)
        return ", ".join(parts)

    def _api_error(exc: ValueError) -> HTTPException:
        missing = "not on this host" in str(exc)
        return HTTPException(404 if missing else 400, str(exc))

    @app.post("/api/printers/{printer_id}/configure-defaults")
    async def api_configure_defaults(printer_id: str, request: Request) -> dict:
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}
        overrides = body.get("overrides") if isinstance(body.get("overrides"), dict) else None
        try:
            return hub().configure_defaults(
                printer_id, launch_ui=bool(body.get("launch_ui")), overrides=overrides,
                share=str(body.get("share") or "") or None,
            )
        except ValueError as exc:
            raise _api_error(exc) from exc

    @app.post("/api/printers/{printer_id}/push-defaults")
    def api_push_defaults(printer_id: str) -> dict:
        try:
            return hub().push_defaults(printer_id)
        except ValueError as exc:
            raise _api_error(exc) from exc

    @app.post("/api/printers/{printer_id}/duplicate")
    async def api_duplicate_queue(printer_id: str, request: Request) -> JSONResponse:
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}
        overrides = body.get("overrides") if isinstance(body.get("overrides"), dict) else None
        try:
            result = hub().duplicate_queue(
                printer_id, str(body.get("new_shared_name") or ""), overrides,
                source_share=str(body.get("source_share") or "") or None,
            )
        except ValueError as exc:
            raise _api_error(exc) from exc
        return JSONResponse(result, status_code=201)

    def _ai_public() -> dict:
        view = aijobs.public_config(hub().db)
        view["status"] = "healthy" if view.get("ready") else "not connected"
        view.pop("providers", None)
        view.pop("ready", None)
        return view

    @app.get("/api/settings/ai")
    def api_ai_settings() -> dict:
        return _ai_public()

    @app.post("/api/settings/ai")
    async def api_ai_save(request: Request) -> dict:
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}
        try:
            aijobs.save_connection(hub().db, {key: str(body.get(key) or "") for key in (
                "mode", "provider_name", "base_url", "api_key", "text_model", "vision_model",
            )})
        except aijobs.JobError as exc:
            raise HTTPException(400, str(exc)) from exc
        saved = _ai_public()
        saved["status"] = "healthy"
        return saved

    @app.post("/api/printers/{printer_id}/ai-preview")
    async def api_ai_preview(printer_id: str, request: Request) -> dict:
        import base64
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}
        image = None
        raw = body.get("screenshot_base64")
        if raw:
            try:
                image = base64.b64decode(str(raw), validate=True)
            except Exception as exc:
                raise HTTPException(400, "That picture could not be read.") from exc
        try:
            proposal = aijobs.suggest(
                hub(), printer_id, str(body.get("source_share") or ""),
                str(body.get("prompt") or ""), image, str(body.get("target_queue_name") or ""),
            )
        except aijobs.JobError as exc:
            raise _api_error(exc) from exc
        return {
            "queue_name": proposal["queue_name"],
            "human_summary": proposal["summary"],
            "selected_features": proposal["selected"],
            "unsupported_requests": proposal["warnings"],
            "applied": False,
        }

    @app.post("/api/printers/{printer_id}/ai-apply")
    async def api_ai_apply(printer_id: str, request: Request) -> JSONResponse:
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}
        selected = body.get("selected_features") if isinstance(body.get("selected_features"), list) else []
        try:
            result = aijobs.create(
                hub(), printer_id, str(body.get("source_share") or ""),
                str(body.get("queue_name") or ""), selected,
            )
        except aijobs.JobError as exc:
            raise _api_error(exc) from exc
        return JSONResponse({
            "status": "CREATED",
            "shared_name": result["shared_name"],
            "summary": result["summary"],
            "warnings": result["warnings"],
            "selected_features": result["selected"],
            "mdns_announced": result.get("mdns_announced", False),
        }, status_code=201)

    @app.post("/api/printers/{printer_id}/print-sample")
    async def api_print_sample(printer_id: str, request: Request) -> dict:
        try:
            body = await request.json()
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}
        try:
            return aijobs.sample(hub(), printer_id, str(body.get("share") or ""))
        except aijobs.JobError as exc:
            raise _api_error(exc) from exc

    @app.post("/printers/{printer_id}/remove")
    def remove_copier(request: Request, printer_id: str) -> Response:
        try:
            label = hub().remove_copier(printer_id)
        except ValueError as exc:
            if not hub().db.printer(printer_id):
                raise HTTPException(404, str(exc)) from exc
            return _render_printer(request, printer_id, str(exc), True)
        return RedirectResponse(f"/?notice={quote(f'Removed {label}. It stays off this computer until you add it again.')}", status_code=303)

    @app.post("/printers/{printer_id}/drivers/{profile_id}/remove", response_class=HTMLResponse)
    def remove_driver(request: Request, printer_id: str, profile_id: int) -> HTMLResponse:
        printer = hub().db.printer(printer_id)
        if not printer:
            raise HTTPException(404, "That copier is not on this host.")
        try:
            share = hub().remove_driver(printer_id, profile_id)
            note, bad = f"Removed {share} from this computer.", False
        except ValueError as exc:
            note, bad = str(exc), True
        return _render_printer(request, printer_id, note, bad)

    @app.post("/discovery/restore")
    def restore_copier(removed_id: int = Form(0)) -> RedirectResponse:
        row = hub().db.forget_removed(removed_id)
        label = str((row or {}).get("label") or "That copier")
        if not row:
            return RedirectResponse("/discovery", status_code=303)
        return RedirectResponse(f"/discovery?notice={quote(f'{label} returns on the next scan.')}", status_code=303)

    @app.post("/drivers/package/remove")
    def remove_package(package: str = Form("")) -> RedirectResponse:
        try:
            label = driverstore.discard_package(package)
        except driverstore.DriverError as exc:
            return RedirectResponse(f"/drivers?notice={quote(str(exc))}&bad=1", status_code=303)
        hub().db.log(f"Removed driver package {label}")
        return RedirectResponse(f"/drivers?notice={quote(f'Removed the {label} driver package from this computer.')}", status_code=303)

    @app.post("/printers/{printer_id}/drivers/{profile_id}/defaults", response_class=HTMLResponse)
    def edit_defaults(request: Request, printer_id: str, profile_id: int,
                      color_mode: str = Form("KEEP"), duplex: str = Form("KEEP"),
                      paper_size: str = Form("KEEP"), open_window: str = Form("")) -> HTMLResponse:
        printer = hub().db.printer(printer_id)
        if not printer:
            raise HTTPException(404, "That copier is not on this host.")
        existing = _driver_row(printer, profile_id)
        if not existing:
            raise HTTPException(404, "That driver is not on this copier.")
        share = str(existing.get("share_name") or "")
        try:
            del open_window
            overrides = _driver_overrides(color_mode, duplex, paper_size)
            saved = hub().configure_defaults(printer_id, overrides=overrides, share=share)
            phrase = _choice_phrase(overrides)
            if not phrase:
                summary = saved.get("summary") if isinstance(saved, dict) else {}
                phrase = ", ".join(
                    part for part in (
                        str((summary or {}).get("color_label") or ""),
                        str((summary or {}).get("sides_label") or ""),
                        str((summary or {}).get("paper_label") or ""),
                    ) if part
                )
            note, bad = (f"Saved {share}. Everyone who prints through this printer starts from {phrase}.", False)
        except ValueError as exc:
            note, bad = str(exc), True
        except Exception as exc:
            hub().db.log(f"Edit defaults failed for {existing.get('share_name')}: {exc}", level="error")
            note, bad = (
                "The default settings were not saved. Create the shared printer, then try Edit default settings again.",
                True,
            )
        return _render_printer(request, printer_id, note, bad)

    @app.post("/printers/{printer_id}/drivers/{profile_id}/duplicate", response_class=HTMLResponse)
    def duplicate_driver(request: Request, printer_id: str, profile_id: int, new_shared_name: str = Form(""),
                         color_mode: str = Form("KEEP"), duplex: str = Form("KEEP"),
                         paper_size: str = Form("KEEP")) -> HTMLResponse:
        printer = hub().db.printer(printer_id)
        if not printer:
            raise HTTPException(404, "That copier is not on this host.")
        existing = _driver_row(printer, profile_id)
        if not existing:
            raise HTTPException(404, "That driver is not on this copier.")
        try:
            overrides = _driver_overrides(color_mode, duplex, paper_size)
            result = hub().duplicate_queue(
                printer_id, new_shared_name, overrides,
                source_share=str(existing.get("share_name") or ""),
            )
            phrase = _choice_phrase(overrides)
            if phrase:
                note = f"Added {result['shared_name']}. Everyone printing through this printer gets {phrase}."
            else:
                note = (
                    f"Added {result['shared_name']}. "
                    "It uses the same settings as the main printer."
                )
            note, bad = note, False
        except ValueError as exc:
            note, bad = str(exc), True
        except Exception as exc:
            hub().db.log(f"Duplicate failed for {existing.get('share_name')}: {exc}", level="error")
            note, bad = "That printer was not added. The main printer is unchanged.", True
        return _render_printer(request, printer_id, note, bad)

    @app.post("/discover")
    def discover_form(subnet: str = Form(""), community: str = Form("public")) -> RedirectResponse:
        try:
            job = hub().start_discovery(subnet.strip() or None, [c.strip() for c in community.split(",") if c.strip()])
        except ValueError as exc:
            return RedirectResponse(f"/discovery?notice={quote(str(exc))}", status_code=303)
        return RedirectResponse(f"/discovery?job={job['job_id']}", status_code=303)

    @app.post("/discovery/add")
    def discovery_add(job: str = Form(""), pick: list[str] = Form(default=[])) -> RedirectResponse:
        db = hub().db
        if not cloud.connected(db):
            block = license.add_block(db, len(db.printers()), len(pick) or 1)
            if block:
                return RedirectResponse(f"/discovery?job={quote(job)}&notice={quote(block)}", status_code=303)
        try:
            note = hub().add_discovered(job, pick)
        except ValueError as exc:
            note = str(exc)
        return RedirectResponse(f"/discovery?job={quote(job)}&notice={quote(note)}", status_code=303)

    @app.get("/discover/job/{job_id}", response_class=HTMLResponse)
    def discover_job(request: Request, job_id: str) -> HTMLResponse:
        job = hub().jobs.get(job_id)
        if not job:
            return HTMLResponse("<p>That scan is no longer available.</p>")
        return templates.TemplateResponse(request, "discovery_live.html", {
            "job": job,
            "job_id": job_id,
            "prime": False,
        })

    @app.post("/drivers/upload")
    async def upload_driver(request: Request, file: UploadFile = File(...)) -> HTMLResponse:
        payload = await file.read()
        try:
            info = driverstore.stage_upload(file.filename or "driver.zip", payload)
        except driverstore.DriverError as exc:
            return templates.TemplateResponse(
                request, "driver_error.html",
                {"status": hub().status(), "message": str(exc)},
                status_code=400,
            )
        hub().db.log(f"Cached driver {info.get('package')}")
        brand = str(info.get("brand") or "")
        note, note_bad = update_saved_driver(hub().db, str(info.get("cached") or ""), brand)
        message = " ".join(part for part in (str(info.get("message") or ""), note) if part)
        printers = hub().shown_printers()
        matched = [p for p in printers if str(p.get("brand") or "").lower() == brand.lower()]
        targets = []
        for printer in matched or printers:
            row = dict(printer)
            row["shares"] = _share_names(printer)
            targets.append(row)
        return templates.TemplateResponse(request, "driver_saved.html", {
            "status": hub().status(),
            "package": info.get("package") or "Driver",
            "message": message,
            "message_bad": note_bad,
            "printers": targets,
        })

    @app.post("/printers/{printer_id}/test", response_class=HTMLResponse)
    def test_print_form(request: Request, printer_id: str, driver: str = Form("")) -> HTMLResponse:
        printer = hub().db.printer(printer_id)
        if not printer:
            raise HTTPException(404, "That copier is not on this host.")
        try:
            note = hub().test_print(printer_id, driver)
            bad = False
        except (ValueError, OSError, RuntimeError) as exc:
            note = str(exc) or "The test page could not be sent."
            bad = True
        fresh = hub().db.printer(printer_id) or printer
        return templates.TemplateResponse(request, "printer_detail.html", _printer_view(fresh, note, bad, request))

    def _client_host() -> str:
        return config.host_name()

    def _signed_body(body: bytes, media: str, filename: str) -> Response:
        return Response(body, media_type=media, headers={
            "Content-Disposition": f"attachment; filename={filename}",
            "X-TraKoRi-Signature": clientsign.sign(body),
        })

    @app.get("/api/client/TraKoRi-Connect.ps1")
    def windows_connect_all() -> Response:
        host = _client_host()
        body = connect_all_script(host, hub().db.groups_enabled()).encode("utf-8")
        return _signed_body(body, "text/plain; charset=utf-8", "TraKoRi-Connect.ps1")

    @app.get("/api/client/TraKoRi-Connect.exe")
    def windows_connect_exe() -> Response:
        host = _client_host()
        try:
            payload = build_connect_exe(host, config.port())
        except Exception as exc:
            raise HTTPException(500, str(exc)) from exc
        return Response(payload, media_type="application/octet-stream", headers={
            "Content-Disposition": "attachment; filename=TraKoRi-Connect.exe",
        })

    def _mac_packages() -> tuple[bytes, bytes]:
        host = _client_host()
        pkg, image = build_pkg_and_dmg(host, config.port(), hub().shown_printers())
        return pkg, image

    @app.get("/api/client/TraKoRi-Connect-mac.sh")
    def mac_connect_script() -> Response:
        host = _client_host()
        script, _launcher = connect_files(host, config.port(), hub().shown_printers())
        return _signed_body(script.encode("utf-8"), "text/plain; charset=utf-8", "TraKoRi-Connect-mac.sh")

    @app.get("/api/client/TraKoRi-Connect.pkg")
    def mac_connect_pkg() -> Response:
        pkg, _image = _mac_packages()
        return Response(pkg, media_type="application/octet-stream", headers={
            "Content-Disposition": "attachment; filename=TraKoRi-Connect.pkg",
        })

    @app.get("/api/client/TraKoRi-Connect.dmg")
    def mac_connect_dmg() -> Response:
        _pkg, image = _mac_packages()
        return Response(image, media_type="application/octet-stream", headers={
            "Content-Disposition": "attachment; filename=TraKoRi-Connect.dmg",
        })

    @app.get("/api/client/TraKoRi-Connect.bat")
    def windows_connect_bat() -> Response:
        host = _client_host()
        url = f"http://{host}:{config.port()}/api/client/TraKoRi-Connect.ps1"
        body = double_click_bat(url).encode("utf-8")
        return _signed_body(body, "application/octet-stream", "TraKoRi-Connect.bat")

    @app.get("/api/client/windows-connect/{queue_id}")
    def windows_connect(request: Request, queue_id: str, policy: int = 0, computer: str = "", user: str = "") -> Response:
        _note_reported_account(request, computer, user)
        as_bat = queue_id.endswith(".bat")
        if as_bat:
            queue_id = queue_id[:-4]
        printer = hub().db.printer_by_share(queue_id) or hub().db.printer(queue_id)
        if not printer:
            raise HTTPException(404, "That printer is not shared from this host.")
        if _withheld(hub().db, str(printer.get("id") or "")):
            raise HTTPException(403, license.PAUSED)
        share = str(printer.get("shared_name") or "")
        if not _client_may_use(request, share, computer, user):
            raise HTTPException(404, "That driver is not assigned to this Windows account.")
        host = _client_host()
        if as_bat:
            url = f"http://{host}:{config.port()}/api/client/windows-connect/{printer['id']}"
            body = double_click_bat(url).encode("utf-8")
            return _signed_body(body, "application/octet-stream", f"TraKoRi-Connect-{printer['shared_name']}.bat")
        del policy  # The link cannot turn off Windows' driver-install check. Only this PC's setting can.
        script = connect_script(
            host, printer["shared_name"], printer["id"],
            point_and_print=hub().db.setting("point_and_print") == "1",
        )
        body = script.encode("utf-8")
        return _signed_body(body, "text/plain; charset=utf-8", f"TraKoRi-Connect-{printer['shared_name']}.ps1")

    @app.get("/api/client/driver/{printer_id}")
    def driver_download(request: Request, printer_id: str, computer: str = "", user: str = "") -> Response:
        _note_reported_account(request, computer, user)
        printer = hub().db.printer(printer_id)
        if not printer:
            raise HTTPException(404, "Unknown printer.")
        if _withheld(hub().db, printer_id):
            raise HTTPException(403, license.PAUSED)
        allowed = [
            share for share in _share_names(printer)
            if _client_may_use(request, share, computer, user)
        ]
        if not allowed:
            raise HTTPException(404, "That driver is not assigned to this Windows account.")
        found = driverstore.client_package(printer)
        if not found:
            return _signed_body(b"", "application/zip", "driver.zip")
        folder, relative = found
        import io
        import zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            archive.writestr("trakori-driver.txt", relative)
            for path in folder.rglob("*"):
                if path.is_file():
                    archive.write(path, path.relative_to(folder).as_posix())
        return _signed_body(buf.getvalue(), "application/zip", "driver.zip")

    @app.websocket("/api/ws/discovery/{job_id}")
    async def discovery_ws(socket: WebSocket, job_id: str) -> None:
        peer = socket.client.host if socket.client else ""
        if gate.admin_local_only(hub().db) and not _from_this_pc(peer, str(hub().ip or ""), config.simulate()):
            await socket.close(code=1008)
            return
        await socket.accept()
        try:
            sent = 0
            while True:
                job = hub().jobs.get(job_id)
                if not job:
                    await socket.send_text(json.dumps({"status": "MISSING"}))
                    break
                events = job["events"][sent:]
                sent = len(job["events"])
                await socket.send_text(json.dumps({"status": job["status"], "events": events, "found": job.get("found", 0)}))
                if job["status"] in ("DONE", "ERROR"):
                    break
                import asyncio
                await asyncio.sleep(1)
        except WebSocketDisconnect:
            return

    return app
