"""Local Field Tool pages. The browser, this agent, and the copier stay on the laptop."""
from __future__ import annotations

import os
import socket
import threading
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import cloud, field
from .field_feedback import FeedbackError, send_feedback
from .field_notices import field_notices

ROOT = Path(__file__).resolve().parent
_LOCK = threading.Lock()
_PROFILE: dict[str, Any] | None = None
_SMTP_PASSWORD = ""
_LINK: dict[str, str] | None = None
_LINK_PASSWORD = ""
_AGREED = False
_DB = None
_DB_PATH = ""


def field_port() -> int:
    """Use 8080 when it is free. If office TraKoRi already has it, take the next free port."""
    raw = (os.environ.get("TRAKORI_FIELD_PORT") or "").strip()
    if raw:
        return int(raw)
    for port in range(8080, 8100):
        if not _port_taken(port):
            return port
    raise RuntimeError("No free local port is available for the Field Tool.")


def _port_taken(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return True
    return False


def agreement_text() -> str:
    for path in (ROOT / "field_eula.txt", ROOT.parent.parent / "installer" / "FIELD-EULA.txt"):
        if path.is_file():
            return path.read_text(encoding="utf-8")
    return "TraKoRi Field Tool Agreement\n\nUse this tool only on copiers you are authorized to service. Passwords stay on this laptop."


def _agree_file() -> Path | None:
    root = os.environ.get("TRAKORI_DATA_DIR")
    if not root:
        return None
    return Path(root) / "field-agreed"


def is_agreed() -> bool:
    global _AGREED
    if _AGREED:
        return True
    path = _agree_file()
    if path is not None and path.is_file():
        _AGREED = True
    return _AGREED


def accept_agreement() -> None:
    global _AGREED
    _AGREED = True
    path = _agree_file()
    if path is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("agreed\n", encoding="utf-8")


def reset_agreement() -> None:
    global _AGREED
    _AGREED = False
    path = _agree_file()
    if path is not None and path.is_file():
        path.unlink()


def create_app() -> FastAPI:
    app = FastAPI(title="TraKoRi Field Tool", docs_url=None, redoc_url=None)
    static = ROOT / "static"
    app.mount("/static", StaticFiles(directory=str(static)), name="static")

    @app.get("/", response_class=HTMLResponse)
    def home() -> HTMLResponse:
        page = (ROOT / "templates" / "field.html").read_text(encoding="utf-8")
        dealer = ""
        try:
            dealer = cloud.base_url() + "/join"
        except Exception:
            dealer = cloud.DEFAULT_URL + "/join"
        page = page.replace("{{DEALER_URL}}", dealer)
        page = page.replace("{{AGREEMENT}}", agreement_text().replace("&", "&amp;").replace("<", "&lt;"))
        agreed = is_agreed()
        page = page.replace("{{AGREED}}", "1" if agreed else "0")
        page = page.replace("{{GATE_HIDE}}", "hide" if agreed else "")
        page = page.replace("{{APP_HIDE}}", "" if agreed else "hide")
        chips = "".join(
            f'<span class="chip"><span class="chip-mark">{brand[:1]}</span>{brand}</span>'
            for brand in field.SUPPORTED_BRANDS
        )
        page = page.replace("{{BRANDS}}", chips)
        return HTMLResponse(page)

    @app.get("/api/state")
    def state() -> JSONResponse:
        with _LOCK:
            profile = _PROFILE
        view = _view(profile)
        view["agreed"] = is_agreed()
        view["needs_key"] = _needs_key()
        view["license"] = _license()
        view["saved"] = field.saved_profiles()
        view["certificates"] = field.certificates()
        view["notices"] = field_notices()
        return JSONResponse(view)

    @app.post("/api/agree")
    def agree() -> JSONResponse:
        accept_agreement()
        return JSONResponse({"ok": True, "agreed": True, "needs_key": _needs_key()})

    @app.post("/api/key")
    def save_key(key: str = Form("")) -> JSONResponse:
        blocked = _need_agreement()
        if blocked:
            return blocked
        from . import fieldlink
        try:
            fieldlink.check_key(key)
        except field.FieldError as exc:
            return _bad(str(exc))
        return JSONResponse({"ok": True, "needs_key": False, "license": _license()})

    @app.post("/api/signin")
    def signin(email: str = Form("")) -> JSONResponse:
        blocked = _need_agreement()
        if blocked:
            return blocked
        from . import fieldlink
        try:
            message = fieldlink.request_code(email)
        except field.FieldError as exc:
            return _bad(str(exc))
        return JSONResponse({"ok": True, "message": message})

    @app.post("/api/signin/code")
    def signin_code(email: str = Form(""), code: str = Form("")) -> JSONResponse:
        blocked = _need_agreement()
        if blocked:
            return blocked
        from . import fieldlink
        try:
            fieldlink.sign_in(email, code)
        except field.FieldError as exc:
            return _bad(str(exc))
        return JSONResponse({"ok": True, "needs_key": False, "license": _license()})

    @app.get("/api/license")
    def license_state(refresh: str = "") -> JSONResponse:
        blocked = _need_agreement()
        if blocked:
            return blocked
        if refresh == "1" and not field.simulate() and field.thin():
            from . import fieldlink
            return JSONResponse({"ok": True, "license": fieldlink.refresh_license()})
        return JSONResponse({"ok": True, "license": _license()})

    @app.post("/api/feedback")
    def feedback(
        name: str = Form(""),
        email: str = Form(""),
        message: str = Form(""),
    ) -> JSONResponse:
        blocked = _need_agreement()
        if blocked:
            return blocked
        try:
            note = send_feedback(name, email, message)
        except FeedbackError as exc:
            return _bad(str(exc))
        return JSONResponse({"ok": True, "message": note})

    @app.post("/api/find")
    def find() -> JSONResponse:
        blocked = _need_key()
        if blocked:
            return blocked
        try:
            found = field.find_copiers()
        except Exception:
            return _bad("The scan did not finish. Enter the copier address instead.")
        return JSONResponse({"ok": True, "copiers": found})

    @app.post("/api/connect")
    def connect(
        ip: str = Form(""),
        brand: str = Form(""),
        username: str = Form("admin"),
        password: str = Form(""),
    ) -> JSONResponse:
        global _PROFILE
        blocked = _need_key()
        if blocked:
            return blocked
        try:
            profile = field.pull(ip, brand, username, password)
        except field.FieldError as exc:
            return _bad(str(exc))
        with _LOCK:
            _PROFILE = profile
        _remember_link(ip, brand, username, password, profile)
        field.save_last(profile)
        return JSONResponse(_view(profile))

    @app.post("/api/open")
    async def open_profile(upload: UploadFile = File(...)) -> JSONResponse:
        global _PROFILE
        blocked = _need_agreement()
        if blocked:
            return blocked
        raw = await upload.read(2_000_000)
        try:
            profile = field.load_profile(raw)
        except field.FieldError as exc:
            return _bad(str(exc))
        with _LOCK:
            _PROFILE = profile
        field.save_last(profile)
        return JSONResponse(_view(profile))

    @app.post("/api/recover")
    def recover(name: str = Form("")) -> JSONResponse:
        global _PROFILE
        blocked = _need_agreement()
        if blocked:
            return blocked
        try:
            profile = field.load_saved(name) if name else field.load_last()
        except field.FieldError as exc:
            return _bad(str(exc))
        if not profile:
            return _bad("There is no saved Field Tool data on this laptop.")
        with _LOCK:
            _PROFILE = profile
        field.save_last(profile)
        return JSONResponse(_view(profile))

    @app.get("/api/save")
    def save(name: str = "") -> Response:
        blocked = _need_agreement()
        if blocked:
            return blocked
        with _LOCK:
            profile = _PROFILE
        if not profile:
            return _bad("Add a person, set scan-to-email, or open a profile first.")
        try:
            filename = field.safe_profile_name(name, profile)
        except field.FieldError as exc:
            return _bad(str(exc))
        return Response(
            field.profile_bytes(profile),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.post("/api/push")
    def push_profile(
        ip: str = Form(""),
        brand: str = Form(""),
        username: str = Form("admin"),
        password: str = Form(""),
        smtp_password: str = Form(""),
        folder_password: str = Form(""),
        move_book: str = Form(""),
        move_smtp: str = Form(""),
    ) -> JSONResponse:
        blocked = _need_key()
        if blocked:
            return blocked
        with _LOCK:
            profile = _PROFILE
        if not profile:
            return _bad("Add a person, set scan-to-email, or open a profile first.")
        try:
            result = field.push(
                profile, ip, brand, username, password,
                smtp_password=smtp_password,
                folder_password=folder_password,
                move_book=move_book == "1",
                move_smtp=move_smtp == "1",
            )
        except field.FieldError as exc:
            return _bad(str(exc))
        return JSONResponse({"ok": True, **result})

    @app.post("/api/clear")
    def clear() -> JSONResponse:
        global _PROFILE, _SMTP_PASSWORD, _LINK, _LINK_PASSWORD
        with _LOCK:
            _PROFILE = None
            _SMTP_PASSWORD = ""
            _LINK = None
            _LINK_PASSWORD = ""
        return JSONResponse({"ok": True})

    @app.post("/api/disconnect")
    def disconnect() -> JSONResponse:
        global _LINK, _LINK_PASSWORD
        with _LOCK:
            _LINK = None
            _LINK_PASSWORD = ""
            profile = _PROFILE
        return JSONResponse(_view(profile))

    @app.post("/api/contacts")
    def add_contact(
        name: str = Form(""),
        email: str = Form(""),
        pin: str = Form(""),
        destination: str = Form("email"),
        smb_host: str = Form(""),
        smb_path: str = Form(""),
        smb_username: str = Form(""),
        smb_password: str = Form(""),
        one_touch: str = Form(""),
    ) -> JSONResponse:
        return _change_book(lambda profile: field.upsert_contact(profile, {
            "name": name, "email": email, "pin": pin, "destination": destination,
            "smb_host": smb_host, "smb_path": smb_path, "smb_username": smb_username,
            "smb_password": smb_password, "one_touch": one_touch == "1",
        }))

    @app.post("/api/contacts/{index}/edit")
    def edit_contact(
        index: int,
        name: str = Form(""),
        email: str = Form(""),
        pin: str = Form(""),
        destination: str = Form("email"),
        smb_host: str = Form(""),
        smb_path: str = Form(""),
        smb_username: str = Form(""),
        smb_password: str = Form(""),
        one_touch: str = Form(""),
    ) -> JSONResponse:
        return _change_book(lambda profile: field.upsert_contact(profile, {
            "name": name, "email": email, "pin": pin, "destination": destination,
            "smb_host": smb_host, "smb_path": smb_path, "smb_username": smb_username,
            "smb_password": smb_password, "one_touch": one_touch == "1",
        }, index))

    @app.post("/api/contacts/remove")
    def remove_contact(index: str = Form("")) -> JSONResponse:
        indexes = [int(part) for part in str(index or "").split(",") if part.strip().isdigit()]
        return _change_book(lambda profile: field.remove_contacts(profile, indexes))

    @app.get("/api/contacts.csv")
    def contacts_csv() -> Response:
        blocked = _need_agreement()
        if blocked:
            return blocked
        with _LOCK:
            profile = _PROFILE
        if not profile:
            profile = field.public_profile({"schema": 1, "contacts": [], "smtp": {}})
        return Response(
            field.address_csv(profile),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="address-book.csv"'},
        )

    @app.post("/api/settings")
    def save_settings(email_domain: str = Form(""), email_pattern: str = Form("")) -> JSONResponse:
        return _change_book(lambda profile: field.apply_settings(profile, email_domain, email_pattern))

    @app.post("/api/test-smb")
    def test_smb(
        smb_host: str = Form(""),
        smb_path: str = Form(""),
        smb_username: str = Form(""),
        smb_password: str = Form(""),
    ) -> JSONResponse:
        blocked = _need_agreement()
        if blocked:
            return blocked
        try:
            message = field.test_folder(smb_host, smb_path, smb_username, smb_password)
        except field.FieldError as exc:
            return _bad(str(exc))
        return JSONResponse({"ok": True, "message": message})

    @app.post("/api/smtp")
    def save_smtp(
        server: str = Form(""),
        port: str = Form(""),
        encryption: str = Form(""),
        auth: str = Form(""),
        username: str = Form(""),
        from_address: str = Form(""),
        certificate: str = Form(""),
        password: str = Form(""),
    ) -> JSONResponse:
        global _SMTP_PASSWORD
        if password:
            _SMTP_PASSWORD = password
        return _change_book(lambda profile: field.apply_smtp(profile, {
            "server": server, "port": port, "encryption": encryption, "auth": auth,
            "username": username, "from_address": from_address, "certificate": certificate,
            "password": password,
        }))

    @app.post("/api/smtp/pull")
    def pull_smtp(
        ip: str = Form(""),
        brand: str = Form(""),
        username: str = Form("admin"),
        password: str = Form(""),
    ) -> JSONResponse:
        blocked = _need_key()
        if blocked:
            return blocked
        link = _current_link()
        with _LOCK:
            profile = _PROFILE
        source = profile.get("source") if isinstance(profile, dict) and isinstance(profile.get("source"), dict) else {}
        target_ip = ip or str((link or {}).get("ip") or "")
        target_brand = brand or str((link or {}).get("brand") or source.get("brand") or "")
        target_user = username if username and username != "admin" else str((link or {}).get("user") or username or "admin")
        target_pass = password or _LINK_PASSWORD
        if not target_ip:
            return _bad("Find a copier first.")
        try:
            smtp = field.pull_smtp_only(target_ip, target_brand, target_user, target_pass)
        except field.FieldError as exc:
            return _bad(str(exc))
        return _change_book(lambda current: field.apply_smtp(current, smtp))

    @app.post("/api/smtp/push")
    def push_smtp(
        ip: str = Form(""),
        brand: str = Form(""),
        username: str = Form("admin"),
        password: str = Form(""),
        smtp_password: str = Form(""),
    ) -> JSONResponse:
        blocked = _need_key()
        if blocked:
            return blocked
        link = _current_link()
        with _LOCK:
            profile = _PROFILE
        if not profile:
            return _bad("Set the scan-to-email settings first.")
        source = profile.get("source") if isinstance(profile.get("source"), dict) else {}
        target_ip = ip or str((link or {}).get("ip") or "")
        target_brand = brand or str((link or {}).get("brand") or source.get("brand") or "")
        target_user = username if username and username != "admin" else str((link or {}).get("user") or username or "admin")
        target_pass = password or _LINK_PASSWORD
        if not target_ip:
            return _bad("Find a copier first.")
        secret = smtp_password or _SMTP_PASSWORD
        try:
            message = field.write_smtp(
                profile,
                target_ip,
                target_brand,
                target_user,
                target_pass,
                secret,
            )
        except field.FieldError as exc:
            return _bad(str(exc))
        return JSONResponse({"ok": True, "message": message})

    @app.post("/api/closed")
    def save_closed(
        receive: str = Form("resend"),
        host: str = Form(""),
        port: str = Form("587"),
        office_kind: str = Form("general"),
        recipient_policy: str = Form("book"),
        office_domains: str = Form(""),
        approved_outside: str = Form(""),
        scan_block: str = Form(""),
        outside_daily_cap: str = Form("100"),
        accept_known_copier_ip: str = Form(""),
    ) -> JSONResponse:
        def keep(profile: dict[str, Any]) -> dict[str, Any]:
            return field.apply_closed(profile, {
                "receive": receive, "host": host, "port": port, "office_kind": office_kind,
                "recipient_policy": recipient_policy, "office_domains": office_domains,
                "approved_outside": approved_outside, "scan_block": scan_block,
                "outside_daily_cap": outside_daily_cap, "accept_known_copier_ip": accept_known_copier_ip,
            })

        answer = _change_book(keep)
        if answer.status_code == 200:
            _prepare_closed()
        return answer

    @app.post("/api/closed/check")
    def check_closed() -> JSONResponse:
        blocked = _need_key()
        if blocked:
            return blocked
        _prepare_closed()
        profile = _current_profile()
        closed = field.public_profile(profile or {"schema": 1}).get("closed") or {}
        if str(closed.get("receive") or "resend") != "office":
            from .config import simulate
            if simulate():
                return JSONResponse({"ok": True, "message": "This preview does not check Resend SMTP.", **_view(profile)})
            from .scanrelay import ScanRelayError, office_smtp
            try:
                smtp = office_smtp(_mail_db())
            except ScanRelayError as exc:
                return _bad(str(exc))
            from .smtpcheck import check
            try:
                note = check({**smtp, "reply": ""})
            except ValueError as exc:
                return _bad(str(exc))
            return JSONResponse({"ok": True, "message": note, **_view(profile)})
        host = str(closed.get("host") or "")
        port = str(closed.get("port") or "2525")
        if not host:
            return _bad("Enter the office TraKoRi PC address, such as 10.2.10.8.")
        return JSONResponse({
            "ok": True,
            "message": f"The copier will send to the office TraKoRi PC at {host} on port {port}. That PC must stay on.",
            **_view(profile),
        })

    @app.post("/api/closed/push")
    def push_closed(
        ip: str = Form(""),
        brand: str = Form(""),
        username: str = Form("admin"),
        password: str = Form(""),
    ) -> JSONResponse:
        blocked = _need_key()
        if blocked:
            return blocked
        link = _current_link()
        profile = _current_profile()
        if not profile:
            return _bad("Save TraKoRi SMTP first.")
        source = profile.get("source") if isinstance(profile.get("source"), dict) else {}
        target_ip = ip or str((link or {}).get("ip") or "")
        target_brand = brand or str((link or {}).get("brand") or source.get("brand") or "")
        target_user = username if username and username != "admin" else str((link or {}).get("user") or username or "admin")
        target_pass = password or _LINK_PASSWORD
        if not target_ip:
            return _bad("Find a copier first.")
        _prepare_closed()
        try:
            message = field.write_closed(profile, target_ip, target_brand, target_user, target_pass, _field_db())
        except field.FieldError as exc:
            return _bad(str(exc))
        return JSONResponse({"ok": True, "message": message})

    @app.post("/api/closed/test")
    def test_closed(test_email: str = Form("")) -> JSONResponse:
        blocked = _need_key()
        if blocked:
            return blocked
        from .scanrelay import ScanRelayError, send_test_scan
        _prepare_closed()
        try:
            message = send_test_scan(_mail_db(), test_email)
        except ScanRelayError as exc:
            return _bad(str(exc))
        return JSONResponse({"ok": True, "message": message})

    @app.post("/api/closed/mail")
    def closed_mail() -> JSONResponse:
        blocked = _need_agreement()
        if blocked:
            return blocked
        from .config import simulate
        from .scanrelay import ScanRelayError, office_smtp, refresh_sender
        try:
            refresh_sender(_mail_db())
            if not simulate():
                office_smtp(_mail_db())
        except ScanRelayError:
            pass
        return JSONResponse(_view(_current_profile()))

    @app.post("/api/closed/from")
    def closed_from(managed_from: str = Form(""), from_display: str = Form("")) -> JSONResponse:
        blocked = _need_agreement()
        if blocked:
            return blocked
        preview = _preview_mail_write()
        if preview:
            return preview
        if "@" in managed_from:
            return _bad("Enter only the name before @, using letters, numbers, dots, or hyphens, such as frontdesk.")
        from .scanrelay import ScanRelayError, domain_action
        try:
            sender = domain_action(_mail_db(), "managed-from", local=managed_from, display=from_display)
        except ScanRelayError as exc:
            return _bad(str(exc))
        address = str(sender.get("fromAddress") or sender.get("managedAddress") or "the TraKoRi address")
        shown = str(sender.get("fromDisplay") or from_display or "this office")
        return JSONResponse({"ok": True, "message": f"Scans now go out as {shown} <{address}>.", **_view(_current_profile())})

    @app.post("/api/closed/from/check")
    def closed_from_check(managed_from: str = Form(""), from_display: str = Form("")) -> JSONResponse:
        blocked = _need_agreement()
        if blocked:
            return blocked
        if "@" in managed_from:
            return _bad("Enter only the name before @, using letters, numbers, dots, or hyphens, such as frontdesk.")
        from .scanrelay import ScanRelayError, check_managed_from
        try:
            checked = check_managed_from(_mail_db(), managed_from)
        except ScanRelayError as exc:
            return _bad(str(exc))
        message = str(checked.get("message") or "That TraKoRi address could not be checked.")
        if not checked.get("available"):
            return JSONResponse({"ok": False, "message": message, "available": False}, status_code=400)
        return JSONResponse({"ok": True, "message": message, "available": True, **_view(_current_profile())})

    @app.post("/api/closed/from-name")
    def closed_from_name(from_display: str = Form("")) -> JSONResponse:
        blocked = _need_agreement()
        if blocked:
            return blocked
        preview = _preview_mail_write()
        if preview:
            return preview
        from .scanrelay import ScanRelayError, domain_action
        try:
            sender = domain_action(_mail_db(), "from-display", display=from_display)
        except ScanRelayError as exc:
            return _bad(str(exc))
        shown = str(sender.get("fromDisplay") or from_display or "this office")
        return JSONResponse({"ok": True, "message": f"Recipients now see {shown}.", **_view(_current_profile())})

    @app.post("/api/closed/domain")
    def closed_domain(domain: str = Form("")) -> JSONResponse:
        blocked = _need_agreement()
        if blocked:
            return blocked
        preview = _preview_mail_write()
        if preview:
            return preview
        from .scanrelay import ScanRelayError, domain_action
        try:
            domain_action(_mail_db(), "start", domain)
        except ScanRelayError as exc:
            return _bad(str(exc))
        return JSONResponse({
            "ok": True,
            "message": "Add the DNS records, then check again. Scans keep going out from the TraKoRi address until this domain is verified.",
            **_view(_current_profile()),
        })

    @app.post("/api/closed/domain/check")
    def closed_domain_check() -> JSONResponse:
        blocked = _need_agreement()
        if blocked:
            return blocked
        from .scanrelay import ScanRelayError, domain_action
        try:
            sender = domain_action(_mail_db(), "check")
        except ScanRelayError as exc:
            return _bad(str(exc))
        if sender.get("sendMode") == "native":
            message = "This office domain is verified. Scans now go out from that domain."
        else:
            message = "The DNS records are not verified yet. Scans still go out from the TraKoRi address."
        return JSONResponse({"ok": True, "message": message, **_view(_current_profile())})

    @app.post("/api/closed/domain/remove")
    def closed_domain_remove() -> JSONResponse:
        blocked = _need_agreement()
        if blocked:
            return blocked
        preview = _preview_mail_write()
        if preview:
            return preview
        from .scanrelay import ScanRelayError, domain_action
        try:
            domain_action(_mail_db(), "remove")
        except ScanRelayError as exc:
            return _bad(str(exc))
        return JSONResponse({"ok": True, "message": "Scans go out from the TraKoRi address again.", **_view(_current_profile())})

    @app.post("/api/smtp/test")
    def test_smtp(password: str = Form("")) -> JSONResponse:
        blocked = _need_key()
        if blocked:
            return blocked
        with _LOCK:
            profile = _PROFILE
        if not profile:
            return _bad("Set the scan-to-email settings first.")
        try:
            message = field.test_smtp(profile, password or _SMTP_PASSWORD)
        except field.FieldError as exc:
            return _bad(str(exc))
        return JSONResponse({"ok": True, "message": message})

    @app.post("/api/book/pull")
    def pull_book(
        ip: str = Form(""),
        brand: str = Form(""),
        username: str = Form("admin"),
        password: str = Form(""),
    ) -> JSONResponse:
        blocked = _need_key()
        if blocked:
            return blocked
        link = _current_link()
        target_ip = ip or str((link or {}).get("ip") or "")
        target_brand = brand or str((link or {}).get("brand") or "")
        target_user = username if username and username != "admin" else str((link or {}).get("user") or username or "admin")
        target_pass = password or _LINK_PASSWORD
        if not target_ip:
            return _bad("Find a copier first.")
        try:
            pulled = field.pull_book_only(target_ip, target_brand, target_user, target_pass)
        except field.FieldError as exc:
            return _bad(str(exc))

        def keep_mail(current: dict[str, Any]) -> dict[str, Any]:
            current = field.public_profile(current)
            current["source"] = pulled.get("source") or current.get("source") or {}
            current["contacts"] = pulled.get("contacts") or []
            current["pulled_at"] = field.public_profile({"schema": 1}).get("pulled_at")
            return field.public_profile(current)

        return _change_book(keep_mail)

    @app.post("/api/book/push")
    def push_book(
        ip: str = Form(""),
        brand: str = Form(""),
        username: str = Form("admin"),
        password: str = Form(""),
        folder_password: str = Form(""),
    ) -> JSONResponse:
        blocked = _need_key()
        if blocked:
            return blocked
        link = _current_link()
        with _LOCK:
            profile = _PROFILE
        if not profile or not (profile.get("contacts") or []):
            return _bad("Add a person first.")
        target_ip = ip or str((link or {}).get("ip") or "")
        target_brand = brand or str((link or {}).get("brand") or "")
        target_user = username if username and username != "admin" else str((link or {}).get("user") or username or "admin")
        target_pass = password or _LINK_PASSWORD
        if not target_ip:
            return _bad("Find a copier first.")
        try:
            result = field.push(
                profile, target_ip, target_brand, target_user, target_pass,
                folder_password=folder_password,
                move_book=True,
                move_smtp=False,
            )
        except field.FieldError as exc:
            return _bad(str(exc))
        return JSONResponse({"ok": True, **result})

    return app


def _field_db():
    global _DB, _DB_PATH
    from .config import data_dir
    from .db import DB
    root = field.data_dir() or data_dir()
    root.mkdir(parents=True, exist_ok=True)
    path = str(root / "config.db")
    if _DB is None or _DB_PATH != path:
        _DB = DB(root / "config.db")
        _DB_PATH = path
    return _DB


def close_db() -> None:
    global _DB, _DB_PATH
    if _DB is not None:
        _DB.close()
    _DB = None
    _DB_PATH = ""


def _current_profile() -> dict[str, Any] | None:
    with _LOCK:
        return _PROFILE


def _folder_name(name: str, email: str) -> str:
    raw = "".join(ch if ch.isalnum() else "-" for ch in (name or email.split("@")[0] or "scan"))
    return (raw.strip("-") or "scan")[:40]


def _sync_closed_db(profile: dict[str, Any] | None) -> None:
    db = _field_db()
    closed = field.public_profile(profile or {"schema": 1}).get("closed") or {}
    db.set_setting("scan_mode", "relay")
    db.set_setting("scan_port", str(closed.get("port") or "2525"))
    db.set_setting("office_kind", str(closed.get("office_kind") or "general"))
    db.set_setting("recipient_policy", str(closed.get("recipient_policy") or "book"))
    db.set_setting("office_domains", str(closed.get("office_domains") or ""))
    db.set_setting("approved_outside", str(closed.get("approved_outside") or ""))
    db.set_setting("scan_block", str(closed.get("scan_block") or ""))
    db.set_setting("outside_daily_cap", str(closed.get("outside_daily_cap") or "100"))
    db.set_setting("accept_known_copier_ip", str(closed.get("accept_known_copier_ip") or "0"))
    wanted = {}
    for row in (profile or {}).get("contacts") or []:
        email = str(row.get("email") or "").strip()
        if email:
            wanted[email.lower()] = row
    for contact in db.contacts():
        email = str(contact.get("email") or "").strip().lower()
        if email not in wanted:
            db.delete_contact(int(contact["id"]))
    have = {str(contact.get("email") or "").strip().lower(): contact for contact in db.contacts()}
    for email, row in wanted.items():
        folder = row.get("folder") if isinstance(row.get("folder"), dict) else {}
        name = str(row.get("name") or email)
        if email in have:
            db.update_contact(
                int(have[email]["id"]), name, str(row.get("email") or ""), str(row.get("pin") or "") or None,
                destination=str(row.get("destination") or "email"),
                smb_host=str(folder.get("host") or ""), smb_path=str(folder.get("path") or ""),
                smb_username=str(folder.get("username") or ""), smb_password=str(folder.get("password") or ""),
                one_touch=1 if row.get("one_touch") else 0,
            )
        else:
            db.add_contact(
                name, str(row.get("email") or ""), _folder_name(name, email), str(row.get("pin") or "") or None,
                destination=str(row.get("destination") or "email"),
                smb_host=str(folder.get("host") or ""), smb_path=str(folder.get("path") or ""),
                smb_username=str(folder.get("username") or ""), smb_password=str(folder.get("password") or ""),
                one_touch=1 if row.get("one_touch") else 0,
            )
    link = _current_link() or {}
    source = (profile or {}).get("source") if isinstance((profile or {}).get("source"), dict) else {}
    ip = str(link.get("ip") or source.get("ip") or "")
    if ip:
        db.upsert_printer({
            "id": f"field-{ip}",
            "brand": str(link.get("brand") or source.get("brand") or "Copier"),
            "model": str(link.get("model") or source.get("model") or "Copier"),
            "serial_number": str(source.get("serial") or f"field-{ip}"),
            "mac_address": f"field-{ip}",
            "ip_address": ip,
            "driver_name": "Field",
            "shared_name": "Field",
        })


def _office_db_path() -> Path | None:
    """Office TraKoRi files on this PC, kept apart from the Field Tool folder."""
    import sys
    from .config import is_windows

    if is_windows():
        root = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "TraKoRi"
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Application Support" / "TraKoRi"
    else:
        root = Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local" / "share"))) / "TraKoRi"
    path = root / "config" / "config.db"
    return path if path.is_file() else None


def _read_office_setting(key: str) -> str:
    path = _office_db_path()
    if path is None:
        return ""
    import sqlite3

    try:
        con = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            row = con.execute("SELECT value FROM system_settings WHERE key=?", (key,)).fetchone()
        finally:
            con.close()
    except sqlite3.Error:
        return ""
    if not row:
        return ""
    value = str(row[0] or "")
    if key == cloud.TOKEN and value:
        from .secretsbox import SecretError, open_text
        try:
            return open_text(value)
        except SecretError:
            return ""
    return value


def _borrow_office_cloud() -> None:
    """On the office PC, Field can send as that office. Tests and preview stay on their own files."""
    from .config import simulate
    from .license import KEY
    from .scanrelay import VIEW

    if simulate():
        return
    db = _field_db()
    if str(db.setting(cloud.TOKEN, "") or "") or str(db.setting(KEY, "") or ""):
        if not str(db.setting(VIEW, "") or ""):
            view = _read_office_setting(VIEW)
            if view:
                db.set_setting(VIEW, view)
        return
    token = _read_office_setting(cloud.TOKEN)
    key = _read_office_setting(KEY)
    view = _read_office_setting(VIEW)
    if token:
        db.set_setting(cloud.TOKEN, token)
    if key:
        db.set_setting(KEY, key)
    if view:
        db.set_setting(VIEW, view)


def _mail_db():
    _borrow_office_cloud()
    return _field_db()


def _preview_mail_write() -> JSONResponse | None:
    from .config import simulate

    if simulate():
        return _bad("This preview does not change the sending address.")
    return None


def _prepare_closed() -> None:
    profile = _current_profile()
    _sync_closed_db(profile)
    _borrow_office_cloud()
    closed = field.public_profile(profile or {"schema": 1}).get("closed") or {}
    if str(closed.get("receive") or "resend") == "office":
        return
    from .config import simulate
    if simulate():
        return
    from .scanrelay import ScanRelayError, office_smtp
    try:
        office_smtp(_mail_db())
    except ScanRelayError:
        pass


def _closed_view(profile: dict[str, Any] | None) -> dict[str, Any]:
    from .scanrelay import cached

    db = _field_db()
    _sync_closed_db(profile)
    _borrow_office_cloud()
    closed = field.public_profile(profile or {"schema": 1}).get("closed") or {}
    link = _current_link() or {}
    smtp = field.closed_smtp(profile or {"schema": 1, "closed": closed}, db, str(link.get("ip") or ""))
    return {
        **closed,
        "server": smtp["host"],
        "user": smtp["user"],
        "reply": smtp["reply"],
        "password": smtp["password"],
        "listening": str(db.setting("scan_port_active") or ""),
        "listen_error": str(db.setting("scan_listen_error") or ""),
        "laptop": field.laptop_address(str(link.get("ip") or "")),
        "scan_mail": cached(db),
    }


def _change_book(change) -> JSONResponse:
    global _PROFILE
    blocked = _need_agreement()
    if blocked:
        return blocked
    with _LOCK:
        profile = _PROFILE
    if not profile:
        profile = field.public_profile({"schema": 1, "contacts": [], "smtp": {}})
    try:
        profile = change(profile)
    except field.FieldError as exc:
        return _bad(str(exc))
    with _LOCK:
        _PROFILE = profile
    field.save_last(profile)
    _sync_closed_db(profile)
    return JSONResponse(_view(profile))


def _view(profile: dict[str, Any] | None) -> dict[str, Any]:
    saved = field.saved_profiles()
    view = {
        "ok": True,
        "profile": profile,
        "saved": saved,
        "certificates": field.certificates(),
        **_link_view(),
    }
    if profile:
        view["needs_smtp_password"] = field.needs_smtp_password(profile)
        view["has_folders"] = field.has_folders(profile)
        view["password_note"] = field.PASSWORD_NOTE
        view["suggested_name"] = field.profile_name(profile)
    view["closed"] = _closed_view(profile)
    return view


def _remember_link(ip: str, brand: str, username: str, password: str, profile: dict[str, Any]) -> None:
    global _LINK, _LINK_PASSWORD
    source = profile.get("source") if isinstance(profile.get("source"), dict) else {}
    with _LOCK:
        _LINK = {
            "ip": str(source.get("ip") or ip or ""),
            "brand": str(source.get("brand") or brand or ""),
            "model": str(source.get("model") or ""),
            "user": str(username or "").strip() or "admin",
        }
        _LINK_PASSWORD = str(password or "")


def _current_link() -> dict[str, str] | None:
    with _LOCK:
        return dict(_LINK) if _LINK else None


def _link_view() -> dict[str, Any]:
    link = _current_link()
    return {"connected": bool(link), "link": link or {}}


def _needs_key() -> bool:
    if field.simulate() or not field.thin():
        return False
    from . import fieldlink
    return not fieldlink.saved_key()


def _license() -> dict[str, str]:
    """The last known license for this laptop. Revoked and refused show the dashboard warning."""
    if field.simulate() or not field.thin():
        return {}
    from . import fieldlink
    return fieldlink.license_view()


def _need_agreement() -> JSONResponse | None:
    if not is_agreed():
        return JSONResponse({"ok": False, "message": "Read and accept the Field Tool agreement first."}, status_code=403)
    return None


def _need_key() -> JSONResponse | None:
    blocked = _need_agreement()
    if blocked:
        return blocked
    if _needs_key():
        return JSONResponse({"ok": False, "message": "Sign in before you connect to a copier."}, status_code=403)
    if _license().get("state") in {"revoked", "refused"}:
        return JSONResponse({
            "ok": False,
            "message": "This laptop's license is not active. Enter a new key at the top of the page to do this.",
        }, status_code=403)
    return None


def _bad(message: str) -> JSONResponse:
    return JSONResponse({"ok": False, "message": message}, status_code=400)
