"""
The technician's local web interface (http://trakori.local).

A thin layer over Hub: every action here is a method call on the agent.
"""
from __future__ import annotations

import secrets
import time
from datetime import timedelta
from functools import wraps
from pathlib import Path
from typing import Any, Callable

from flask import (Flask, Response, abort, flash, jsonify, redirect, render_template, request, send_file,
                   session, url_for)
from flask.sessions import SecureCookieSessionInterface
from werkzeug.security import check_password_hash, generate_password_hash

from . import monitor, netinfo, updates
from .backup import BackupError
from .config import VERSION
from .cups import DRIVER_LABELS, CupsError, protocol_label
from .hub import Hub, device_key, model_key, reason_text
from .windriver import inspect_driver_zip


_RECOVERY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def make_recovery_password() -> str:
    """A code the technician can write down. Ambiguous characters are left out."""
    return "-".join(
        "".join(secrets.choice(_RECOVERY_ALPHABET) for _ in range(4))
        for _ in range(4)
    )


def store_recovery_password(hub: Hub, plain: str) -> None:
    hub.db.set_setting("recovery_hash", generate_password_hash(plain))
    hub.db.set_setting("recovery_set_at", str(time.time()))


class HubSessionInterface(SecureCookieSessionInterface):
    """Keep the login cookie when the page is opened over http, and mark it Secure on https."""

    def get_cookie_secure(self, app: Flask) -> bool:
        try:
            return bool(request.is_secure)
        except RuntimeError:
            return False


def create_app(hub: Hub) -> Flask:
    app = Flask(__name__)
    secret = hub.db.get_setting("secret_key")
    if not secret:
        secret = secrets.token_hex(32)
        hub.db.set_setting("secret_key", secret)
    app.session_interface = HubSessionInterface()
    app.config.update(
        SECRET_KEY=secret,
        TEMPLATES_AUTO_RELOAD=True,
        MAX_CONTENT_LENGTH=400 * 1024 * 1024,  # manufacturer driver packages can be large
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=False,
        SESSION_REFRESH_EACH_REQUEST=True,
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
    )

    # ------------------------------------------------------------------ helpers
    def csrf_token() -> str:
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(24)
        return session["csrf"]

    @app.context_processor
    def inject() -> dict[str, Any]:
        return {
            "csrf_token": csrf_token,
            "hub": hub,
            "version": VERSION,
            "status": hub.hub_status(),
            "driver_labels": DRIVER_LABELS,
            "protocol_label": protocol_label,
            "device_key": device_key,
            "reason_text": reason_text,
            "ago": ago,
        }

    @app.before_request
    def protect() -> Any:
        open_endpoints = ("login", "login_recover", "first_run", "welcome_restore",
                          "windows_driver_download", "windows_printers",
                          "windows_driver_package_download", "windows_driver_package_upload")
        if request.endpoint in ("static", "health"):
            return None
        has_password = bool(hub.db.get_setting("password_hash"))
        if not has_password and request.endpoint not in ("first_run", "welcome_restore"):
            return redirect(url_for("first_run"))
        if has_password and not session.get("auth") and request.endpoint not in open_endpoints:
            return redirect(url_for("login", next=request.path))
        if session.get("auth"):
            session.permanent = True
        if (session.get("auth") and has_password and not hub.db.get_setting("recovery_hash")
                and request.endpoint not in ("recovery_create", "logout")):
            return redirect(url_for("recovery_create"))
        if request.method == "POST" and request.endpoint not in open_endpoints:
            sent = request.form.get("csrf") or request.headers.get("X-CSRF-Token")
            if not sent or not secrets.compare_digest(sent, session.get("csrf", "")):
                abort(400, "Your session expired. Reload the page and try again.")
        return None

    def form_connection(dev: dict[str, Any]) -> dict[str, Any]:
        f = request.form
        return hub.connection_for(dev, f.get("connection") or None, f.get("raw_port"), f.get("lpd_queue"))

    def form_driver() -> dict[str, Any]:
        f = request.form
        upload = None
        up = request.files.get("ppd")
        if f.get("driver") == "upload" and up and up.filename:
            upload = (up.filename, up.read())
        return hub.driver_choice(f.get("driver", ""), f.get("driver_id"), f.get("builtin_ref"), upload)

    def form_setup(dev: dict[str, Any], listen_port: int | None = None, make_model: str | None = None):
        conn = form_connection(dev)
        mode = request.form.get("client_mode") or "simple"
        drv = hub.passthrough_driver() if mode == "full" else form_driver()
        return hub.client_settings(
            mode, conn, drv,
            windows_driver=request.form.get("windows_driver", ""),
            note=request.form.get("model_note", ""),
            make_model=make_model or dev.get("make_model", ""),
            listen_port=listen_port if mode == "full" else None,
        )

    def action(fn: Callable) -> Callable:
        """Run a technician action; show its error as a message instead of a crash page."""
        @wraps(fn)
        def wrapper(*a: Any, **kw: Any) -> Any:
            try:
                return fn(*a, **kw)
            except (CupsError, ValueError, BackupError) as e:
                flash(str(e), "error")
                return redirect(request.referrer or url_for("dashboard"))
        return wrapper

    # ------------------------------------------------------------------ auth
    @app.route("/welcome", methods=["GET", "POST"])
    def first_run() -> Any:
        if hub.db.get_setting("password_hash"):
            return redirect(url_for("dashboard"))
        if request.method == "POST":
            pw, again = request.form.get("password", ""), request.form.get("confirm", "")
            if len(pw) < 8:
                flash("Use at least 8 characters.", "error")
            elif pw != again:
                flash("The passwords don't match.", "error")
            else:
                hub.db.set_setting("password_hash", generate_password_hash(pw))
                plain = make_recovery_password()
                store_recovery_password(hub, plain)
                session.clear()
                session["auth"] = True
                session.permanent = True
                session["show_recovery"] = plain
                hub.db.log("hub", "Technician password created")
                return redirect(url_for("recovery_show"))
        return render_template("auth.html", mode="welcome")

    @app.route("/welcome/recovery", methods=["GET", "POST"])
    def recovery_create() -> Any:
        if hub.db.get_setting("recovery_hash"):
            return redirect(url_for("recovery_show") if session.get("show_recovery") else url_for("dashboard"))
        if request.method == "POST":
            plain = make_recovery_password()
            store_recovery_password(hub, plain)
            session["show_recovery"] = plain
            hub.db.log("hub", "Recovery password created")
            return redirect(url_for("recovery_show"))
        return render_template("recovery.html", mode="create", code="")

    @app.route("/welcome/recovery/show", methods=["GET", "POST"])
    def recovery_show() -> Any:
        if request.method == "POST":
            session.pop("show_recovery", None)
            return redirect(url_for("dashboard") if hub.printers() else url_for("add"))
        code = session.get("show_recovery", "")
        if not code and not hub.db.get_setting("recovery_hash"):
            return redirect(url_for("recovery_create"))
        return render_template("recovery.html", mode="show", code=code)

    @app.post("/welcome/restore")
    @action
    def welcome_restore() -> Any:
        if hub.db.get_setting("password_hash"):
            return redirect(url_for("dashboard"))
        upload = request.files.get("backup")
        if not upload or not upload.filename:
            raise ValueError("Choose the backup file from the old hub.")
        count = hub.restore_backup(upload.read())
        session.clear()
        flash(f"Restored {count} printer{'s' if count != 1 else ''}. Sign in with the password from that hub.", "ok")
        return redirect(url_for("login"))

    @app.route("/login", methods=["GET", "POST"])
    def login() -> Any:
        if request.method == "POST":
            locked = float(hub.db.get_setting("login_locked_until") or 0)
            if time.time() < locked:
                minutes = max(1, int((locked - time.time() + 59) // 60))
                flash(f"Too many attempts. Try again in {minutes} minute{'s' if minutes != 1 else ''}.", "error")
                return render_template("auth.html", mode="login")
            time.sleep(0.5)  # slow down guessing
            if check_password_hash(hub.db.get_setting("password_hash") or "", request.form.get("password", "")):
                hub.db.set_setting("login_fails", "0")
                hub.db.set_setting("login_locked_until", "0")
                session.clear()
                session["auth"] = True
                session.permanent = True
                nxt = request.args.get("next", "")
                return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("dashboard"))
            fails = int(hub.db.get_setting("login_fails") or 0) + 1
            if fails >= 5:
                hub.db.set_setting("login_fails", "0")
                hub.db.set_setting("login_locked_until", str(time.time() + 15 * 60))
                flash("Too many attempts. Try again in 15 minutes.", "error")
            else:
                hub.db.set_setting("login_fails", str(fails))
                flash("That password isn't right.", "error")
        return render_template("auth.html", mode="login")

    @app.route("/login/recover", methods=["GET", "POST"])
    def login_recover() -> Any:
        if not hub.db.get_setting("recovery_hash"):
            return render_template("auth.html", mode="recover", recovery_missing=True)
        if request.method == "POST":
            locked = float(hub.db.get_setting("login_locked_until") or 0)
            if time.time() < locked:
                minutes = max(1, int((locked - time.time() + 59) // 60))
                flash(f"Too many attempts. Try again in {minutes} minute{'s' if minutes != 1 else ''}.", "error")
                return render_template("auth.html", mode="recover", recovery_missing=False)
            time.sleep(0.5)
            new, again = request.form.get("password", ""), request.form.get("confirm", "")
            if not check_password_hash(hub.db.get_setting("recovery_hash") or "",
                                       request.form.get("recovery", "").strip()):
                fails = int(hub.db.get_setting("login_fails") or 0) + 1
                if fails >= 5:
                    hub.db.set_setting("login_fails", "0")
                    hub.db.set_setting("login_locked_until", str(time.time() + 15 * 60))
                    flash("Too many attempts. Try again in 15 minutes.", "error")
                else:
                    hub.db.set_setting("login_fails", str(fails))
                    flash("That recovery password isn't right.", "error")
            elif len(new) < 8:
                flash("Use at least 8 characters.", "error")
            elif new != again:
                flash("The passwords don't match.", "error")
            else:
                hub.db.set_setting("password_hash", generate_password_hash(new))
                hub.db.set_setting("login_fails", "0")
                hub.db.set_setting("login_locked_until", "0")
                hub.db.log("hub", "Technician password reset with the recovery password")
                session.clear()
                session["auth"] = True
                session.permanent = True
                flash("Password changed.", "ok")
                return redirect(url_for("dashboard"))
        return render_template("auth.html", mode="recover", recovery_missing=False)

    @app.post("/logout")
    def logout() -> Any:
        session.clear()
        return redirect(url_for("login"))

    # ------------------------------------------------------------------ printers
    @app.route("/")
    def dashboard() -> Any:
        return render_template("dashboard.html", printers=hub.printers(),
                               alerts=[e for e in hub.db.events(8) if e["level"] != "info"][:4])

    @app.route("/fragment/printers")
    def printers_fragment() -> Any:
        return render_template("_printer_list.html", printers=hub.printers())

    @app.route("/printers/<int:pid>")
    def printer(pid: int) -> Any:
        p = hub.printer(pid)
        if not p:
            abort(404)
        learned = hub.db.model_note(model_key(p["make_model"])) or {}
        kind = "library" if p.get("driver_id") else p["driver"]
        if kind == "raw":
            kind = "generic-ps"
        current = {"kind": kind,
                   "library_id": p.get("driver_id"),
                   "builtin": hub.suggest_builtin(p["make_model"]),
                   "connection": "ipp" if p["protocol"] in ("ipp", "ipps") else p["protocol"],
                   "raw_port": p["port"] if p["protocol"] == "socket" else 9100,
                   "lpd_queue": p.get("lpd_queue") or "lp",
                   "client_mode": p.get("client_mode") or "simple",
                   "windows_driver": p.get("windows_driver") or "",
                   "model_note": learned.get("note") or ""}
        return render_template("printer.html", p=p, events=hub.db.events(25, pid), jobs=hub.cups.jobs(p["queue"]),
                               setup=current, library=hub.db.drivers(), dev=hub.as_device(p))

    @app.post("/printers/<int:pid>/details")
    @action
    def printer_details(pid: int) -> Any:
        hub.update_details(pid, request.form.get("name", ""), request.form.get("location", ""))
        flash("Saved.", "ok")
        return redirect(url_for("printer", pid=pid))

    @app.post("/printers/<int:pid>/test")
    @action
    def printer_test(pid: int) -> Any:
        job = hub.test_print(pid)
        flash(f"Test page sent (job {job}). Check the printer's output tray.", "ok")
        return redirect(url_for("printer", pid=pid))

    @app.post("/printers/<int:pid>/check")
    @action
    def printer_check(pid: int) -> Any:
        p = hub.check(pid, allow_relocate=False)
        if p and p["online"]:
            flash(f"{p['name']} is responding.", "ok")
        else:
            moved = hub.relocate_missing(force=True)
            if moved:
                flash(f"Found {', '.join(moved)} at a new address and updated it.", "ok")
            else:
                flash("The printer isn't responding. Check its power and network cable.", "error")
        return redirect(url_for("printer", pid=pid))

    @app.post("/printers/<int:pid>/setup")
    @action
    def printer_setup(pid: int) -> Any:
        p = hub.printer(pid) or abort(404)
        keep = p.get("listen_port") if request.form.get("client_mode") == "full" else None
        conn, drv, meta = form_setup(hub.as_device(p), listen_port=keep, make_model=p["make_model"])
        hub.reconfigure(pid, conn, drv, meta)
        p = hub.printer(pid)
        flash(f"{p['name']} now prints over {p['protocol_label']} using {p['driver_label']}. "
              f"Print a test page to confirm.", "ok")
        return redirect(url_for("printer", pid=pid))

    @app.post("/printers/<int:pid>/clear")
    @action
    def printer_clear(pid: int) -> Any:
        p = hub.printer(pid) or abort(404)
        hub.cups.cancel_all(p["queue"])
        hub.db.log("queue", f"Cleared waiting jobs on {p['name']}", printer_id=pid)
        flash("Waiting jobs cleared.", "ok")
        return redirect(url_for("printer", pid=pid))

    @app.post("/printers/<int:pid>/remove")
    @action
    def printer_remove(pid: int) -> Any:
        p = hub.printer(pid) or abort(404)
        hub.remove_printer(pid)
        flash(f"Removed {p['name']}. Computers that used it will show it as offline.", "ok")
        return redirect(url_for("dashboard"))

    @app.route("/printers/<int:pid>/replace")
    def replace(pid: int) -> Any:
        p = hub.printer(pid) or abort(404)
        def defaults_for(dev: dict[str, Any]) -> dict[str, Any]:
            return hub.driver_form_defaults(dev, {"client_mode": p.get("client_mode") or "simple",
                                                   "windows_driver": p.get("windows_driver") or ""})
        return render_template("replace.html", p=p, scan=hub.scan, library=hub.db.drivers(),
                               defaults_for=defaults_for)

    @app.post("/printers/<int:pid>/replace/<key>")
    @action
    def replace_do(pid: int, key: str) -> Any:
        dev = hub.scanned_device(key)
        if not dev:
            raise ValueError("That device is no longer in the scan results. Scan again.")
        current = hub.printer(pid) or abort(404)
        keep = current.get("listen_port") if request.form.get("client_mode") == "full" else None
        conn, drv, meta = form_setup(dev, listen_port=keep)
        hub.replace_device(pid, dev, conn=conn, drv=drv, meta=meta)
        p = hub.printer(pid)
        flash(f"{p['name']} now prints to the {p['make_model']}. No computers need changes. "
              f"Print a test page to confirm.", "ok")
        return redirect(url_for("printer", pid=pid))

    # ------------------------------------------------------------------ adding
    @app.route("/add")
    def add() -> Any:
        return render_template("add.html", scan=hub.scan)

    @app.post("/scan")
    def scan() -> Any:
        hub.start_scan()
        if request.headers.get("X-Requested-With") == "fetch":
            return jsonify(state=hub.scan["state"])
        return redirect(request.referrer or url_for("add"))

    @app.route("/api/scan")
    def scan_status() -> Any:
        s = hub.scan
        return jsonify(state=s["state"], count=len(s.get("devices", [])), error=s.get("error"),
                       elapsed=round(time.time() - s["started"]) if s.get("started") else 0)

    @app.post("/add/manual")
    @action
    def add_manual() -> Any:
        addr = request.form.get("address", "").strip()
        if not addr:
            raise ValueError("Enter the printer's IP address, for example 192.168.1.50.")
        dev = hub.probe_address(addr)
        if not dev:
            raise ValueError(f"No printer answered at {addr}. Check the address on the printer's "
                             f"network settings page.")
        return redirect(request.form.get("back") or url_for("add_form", key=device_key(dev)))

    @app.route("/add/<key>", methods=["GET", "POST"])
    @action
    def add_form(key: str) -> Any:
        dev = hub.scanned_device(key)
        if not dev:
            flash("That device is no longer in the scan results. Scan again.", "error")
            return redirect(url_for("add"))
        if request.method == "POST":
            conn, drv, meta = hub.for_computers(dev)
            pid = hub.add_printer(dev, request.form.get("name", ""), request.form.get("location", ""),
                                  conn=conn, drv=drv, meta=meta)
            if request.form.get("test"):
                try:
                    hub.test_print(pid)
                    flash("Printer added and a test page is on its way. Computers find it by this name.", "ok")
                except CupsError as e:
                    flash(f"Printer added, but the test page failed: {e}", "error")
            else:
                flash("Printer added. Computers find it by this name.", "ok")
            return redirect(url_for("printer", pid=pid))
        return render_template("add_form.html", d=dev, defaults=hub.driver_form_defaults(dev),
                               library=hub.db.drivers())

    # ------------------------------------------------------------------ drivers
    @app.route("/drivers")
    def drivers_page() -> Any:
        q = request.args.get("q", "").strip()
        from .winpackages import CATALOG
        return render_template("drivers.html", library=hub.db.drivers(), q=q,
                               results=hub.search_builtin(q) if q else [], builtin_count=len(hub.cups.models()),
                               packages=CATALOG)

    @app.post("/drivers/download")
    @action
    def drivers_download() -> Any:
        url = request.form.get("url", "").strip()
        if not url:
            raise ValueError("Paste the download link for the manufacturer's Windows driver package.")
        return redirect(url_for("driver_import", token=hub.start_driver_import(url=url)))

    @app.post("/drivers/upload")
    @action
    def drivers_upload() -> Any:
        f = request.files.get("file")
        if not f or not f.filename:
            raise ValueError("Choose a driver file to upload.")
        return redirect(url_for("driver_import", token=hub.start_driver_import(upload=(f.filename, f.read()))))

    @app.route("/drivers/import/<token>", methods=["GET", "POST"])
    @action
    def driver_import(token: str) -> Any:
        job = hub.driver_job(token)
        if not job:
            flash("That driver import has expired. Add the driver again.", "error")
            return redirect(url_for("drivers_page"))
        if request.method == "POST":
            ids = hub.add_from_job(token, request.form.getlist("sha"))
            flash(f"Added {len(ids)} driver{'' if len(ids) == 1 else 's'} to the library.", "ok")
            return redirect(url_for("drivers_page"))
        if job["state"] == "added":
            names = [d["name"] for d in hub.db.drivers() if d["id"] in job["added"]]
            flash(f"Added {', '.join(names)} to the library.", "ok")
            return redirect(url_for("drivers_page"))
        return render_template("driver_import.html", job=job, token=token)

    @app.route("/api/drivers/import/<token>")
    def driver_import_status(token: str) -> Any:
        job = hub.driver_job(token) or {"state": "missing"}
        return jsonify(state=job["state"], step=job.get("step"), received=job.get("received", 0),
                       total=job.get("total", 0))

    @app.post("/drivers/builtin")
    @action
    def drivers_builtin() -> Any:
        ref = request.form.get("ref", "")
        match = next((m for m in hub.cups.models() if m["ref"] == ref), None)
        if not match:
            raise ValueError("That built-in driver isn't installed on this hub.")
        hub.add_builtin_driver(match["ref"], match["name"])
        flash(f"Added {match['name']} to the library.", "ok")
        return redirect(url_for("drivers_page", q=request.form.get("q", "")))

    @app.post("/drivers/<int:did>/remove")
    @action
    def drivers_remove(did: int) -> Any:
        hub.delete_driver(did)
        flash("Driver removed.", "ok")
        return redirect(url_for("drivers_page"))

    # ------------------------------------------------------------------ computers
    def client_host() -> str:
        return hub.client_host()

    def windows_package_name() -> str:
        name = hub.db.get_setting("windows_package_name") or ""
        return name if name and (hub.config.data_dir / "windows" / "package").is_file() else ""

    def windows_driver_token() -> str:
        token = hub.db.get_setting("windows_driver_token") or ""
        if not token:
            token = secrets.token_urlsafe(24)
            hub.db.set_setting("windows_driver_token", token)
        return token

    def saved_driver_name() -> str:
        name = hub.db.get_setting("windows_driver_name") or ""
        ready = name and (hub.config.data_dir / "windows" / "driver.zip").is_file()
        return name if ready else ""

    @app.route("/computers")
    def computers() -> Any:
        return render_template("computers.html", printers=hub.printers(), client_host=client_host(),
                               windows_package=windows_package_name(), driver_name=saved_driver_name())

    @app.post("/computers/windows-driver")
    @action
    def windows_driver_upload() -> Any:
        upload = request.files.get("file")
        if not upload or not upload.filename:
            raise ValueError("Choose the manufacturer's Windows driver, usually an .exe.")
        suffix = Path(upload.filename).suffix.lower()
        if suffix not in (".exe", ".msi", ".zip"):
            raise ValueError("Upload the Windows driver file: an .exe, .msi, or .zip. The Linux PPD stays on the Drivers page.")
        folder = hub.config.data_dir / "windows"
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / "package"
        upload.save(target)
        hub.db.set_setting("windows_package_name", Path(upload.filename).name)
        flash("Saved. The first computer can open this installer once, then save the driver for the others.", "ok")
        return redirect(url_for("computers"))

    @app.route("/computers/TrakoRi-Printers.json")
    def windows_printers() -> Any:
        rows = []
        for printer in hub.printers():
            full = (printer.get("client_mode") or "simple") == "full" and printer.get("listen_port")
            rows.append({
                "name": printer["name"],
                "queue": printer["queue"],
                "mode": "full" if full else "simple",
                "port": int(printer["listen_port"]) if full else None,
                "driver": printer.get("windows_driver") or "",
            })
        return jsonify(host=client_host(), package=windows_package_name(),
                       driverPackage=bool(saved_driver_name()), driverName=saved_driver_name(), printers=rows)

    @app.route("/features")
    def features() -> Any:
        from .features import report_for_printer
        return render_template("features.html", reports=[report_for_printer(p) for p in hub.printers()])

    @app.route("/computers/TrakoRi-WindowsDriver")
    def windows_driver_download() -> Response:
        name = windows_package_name()
        path = hub.config.data_dir / "windows" / "package"
        if not name:
            abort(404)
        return send_file(path, as_attachment=True, download_name=name)

    @app.route("/computers/TrakoRi-DriverPackage", methods=["GET"])
    def windows_driver_package_download() -> Response:
        name = saved_driver_name()
        path = hub.config.data_dir / "windows" / "driver.zip"
        if not name:
            abort(404)
        return send_file(path, as_attachment=True, download_name="TrakoRi-Driver.zip")

    @app.post("/computers/TrakoRi-DriverPackage")
    def windows_driver_package_upload() -> Response:
        expected = hub.db.get_setting("windows_driver_token") or ""
        sent = request.headers.get("X-TrakoRi-Token", "")
        if not expected or not sent or not secrets.compare_digest(sent, expected):
            abort(403)
        data = request.get_data() or b""
        try:
            info = inspect_driver_zip(data)
        except ValueError as e:
            return jsonify(ok=False, error=str(e)), 400
        folder = hub.config.data_dir / "windows"
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / "driver.zip"
        temporary = folder / ".driver.zip.tmp"
        temporary.write_bytes(data)
        temporary.replace(target)
        hub.db.set_setting("windows_driver_name", info["name"])
        hub.db.log("update", f"Saved the Windows driver {info['name']} for the other computers.")
        return jsonify(ok=True, name=info["name"])

    @app.route("/computers/TrakoRi-Setup.bat")
    def windows_script() -> Response:
        return Response(windows_setup_script(hub.printers(), client_host(), windows_package_name(),
                                             windows_driver_token()),
                        mimetype="application/octet-stream",
                        headers={"Content-Disposition": "attachment; filename=TrakoRi-Setup.bat"})

    # ------------------------------------------------------------------ activity & settings
    @app.route("/activity")
    def activity() -> Any:
        return render_template("activity.html", events=hub.db.events(200))

    @app.route("/settings", methods=["GET", "POST"])
    @action
    def settings() -> Any:
        if request.method == "POST":
            form = request.form.get("form")
            if form == "password":
                if not check_password_hash(hub.db.get_setting("password_hash") or "",
                                           request.form.get("current", "")):
                    raise ValueError("The current password isn't right.")
                new = request.form.get("password", "")
                if len(new) < 8:
                    raise ValueError("Use at least 8 characters for the new password.")
                hub.db.set_setting("password_hash", generate_password_hash(new))
                flash("Password changed.", "ok")
            elif form == "recovery":
                if not check_password_hash(hub.db.get_setting("password_hash") or "",
                                           request.form.get("current", "")):
                    raise ValueError("The current password isn't right.")
                plain = make_recovery_password()
                store_recovery_password(hub, plain)
                session["show_recovery"] = plain
                hub.db.log("hub", "Recovery password replaced")
                return redirect(url_for("recovery_show"))
            elif form == "computers":
                hub.db.set_setting("client_address", request.form.get("client_address", "").strip() or None)
                flash("Saved. Download the setup file again for computers that are not set up yet.", "ok")
            elif form == "network":
                community = request.form.get("snmp_community", "").strip()
                if community and not all(32 <= ord(c) < 127 for c in community):
                    raise ValueError("The SNMP community can only use plain letters, numbers, and symbols.")
                netinfo.hosts_for_subnets(request.form.get("extra_subnets", ""))
                hub.db.set_setting("snmp_community", community or None)
                hub.db.set_setting("extra_subnets", request.form.get("extra_subnets", "").strip() or None)
                flash("Saved. The next scan uses these settings.", "ok")
            elif form == "notify":
                hub.db.set_setting("notify_url", request.form.get("notify_url", "").strip() or None)
                hub.db.set_setting("notify_email", request.form.get("notify_email", "").strip() or None)
                hub.db.set_setting("smtp_host", request.form.get("smtp_host", "").strip() or None)
                smtp_port = request.form.get("smtp_port", "").strip() or "587"
                if not smtp_port.isdigit() or not 1 <= int(smtp_port) <= 65535:
                    raise ValueError("The mail port must be a number, usually 587.")
                hub.db.set_setting("smtp_port", smtp_port)
                hub.db.set_setting("smtp_user", request.form.get("smtp_user", "").strip() or None)
                hub.db.set_setting("smtp_from", request.form.get("smtp_from", "").strip() or None)
                if request.form.get("smtp_password", "").strip():
                    hub.db.set_setting("smtp_password", request.form.get("smtp_password", "").strip())
                flash("Saved. TrakoRi will send alerts when something needs attention.", "ok")
            elif form == "cloud":
                hub.db.set_setting("cloud_url", request.form.get("cloud_url", "").strip() or None)
                hub.db.set_setting("cloud_token", request.form.get("cloud_token", "").strip() or None)
                ok = monitor.send_heartbeat(hub)
                flash("Connected to the dashboard." if ok else
                      "Saved, but the dashboard didn't respond. Printing is unaffected.", "ok" if ok else "error")
            elif form == "restore":
                if not check_password_hash(hub.db.get_setting("password_hash") or "",
                                           request.form.get("current", "")):
                    raise ValueError("The current password isn't right.")
                upload = request.files.get("backup")
                if not upload or not upload.filename:
                    raise ValueError("Choose a TrakoRi backup file.")
                count = hub.restore_backup(upload.read())
                session.clear()
                flash(f"Restored {count} printer{'s' if count != 1 else ''}. Sign in with the password from that backup.",
                      "ok")
                return redirect(url_for("login"))
            elif form == "update_url":
                address = request.form.get("update_url", "").strip()
                if address and not address.lower().startswith("https://"):
                    raise ValueError("The update address must start with https://.")
                hub.db.set_setting("update_url", address or None)
                flash("Saved. Check for updates to use this address.", "ok")
            elif form == "update_check":
                if not updates.update_url(hub):
                    raise ValueError("Add an update address first, or upload an update file.")
                found = updates.check_software(hub)
                if found.get("state") == "available":
                    flash(f"TrakoRi {found['version']} is available.", "ok")
                else:
                    flash(f"TrakoRi {VERSION} is the latest.", "ok")
            elif form == "update_install":
                updates.stage_from_offer(hub)
                flash(updates.apply_notice(hub), "ok")
            elif form == "update_upload":
                upload = request.files.get("package")
                if not upload or not upload.filename:
                    raise ValueError("Choose the update file (.tar.gz).")
                updates.stage_upload(hub, upload.filename, upload.read())
                flash(updates.apply_notice(hub), "ok")
            elif form == "system_check":
                updates.request_system(hub, "check")
                flash("Checking the Pi. Refresh this page in a moment.", "ok")
            elif form == "system_upgrade":
                updates.request_system(hub, "upgrade")
                flash("Installing Pi updates. The hub may pause for a few minutes.", "ok")
            return redirect(url_for("settings"))
        offer = updates.cached_offer(hub)
        return render_template("settings.html", client_host=client_host(),
                               cloud_url=hub.db.get_setting("cloud_url") or "",
                               cloud_has_token=bool(hub.db.get_setting("cloud_token")),
                               cloud_last_ok=hub.db.get_setting("cloud_last_ok"),
                               snmp_community=hub.db.get_setting("snmp_community") or "",
                               extra_subnets=hub.db.get_setting("extra_subnets") or "",
                               notify_url=hub.db.get_setting("notify_url") or "",
                               notify_email=hub.db.get_setting("notify_email") or "",
                               smtp_host=hub.db.get_setting("smtp_host") or "",
                               smtp_port=hub.db.get_setting("smtp_port") or "587",
                               smtp_user=hub.db.get_setting("smtp_user") or "",
                               smtp_from=hub.db.get_setting("smtp_from") or "",
                               smtp_has_password=bool(hub.db.get_setting("smtp_password")),
                               update_url=updates.update_url(hub),
                               update_offer=offer,
                               update_error=hub.db.get_setting("update_error") or "",
                               update_checked=hub.db.get_setting("update_checked"),
                               update_status=updates.read_status(hub),
                               system_updates=updates.read_system(hub),
                               updates_helper=updates.helper_installed(),
                               recovery_set_at=hub.db.get_setting("recovery_set_at"))

    @app.post("/settings/backup")
    def backup_download() -> Response:
        payload = hub.export_backup()
        name = time.strftime("TrakoRi-backup-%Y%m%d.zip")
        return Response(payload, mimetype="application/zip",
                        headers={"Content-Disposition": f"attachment; filename={name}"})

    @app.route("/api/status")
    def api_status() -> Any:
        return jsonify(monitor.heartbeat_payload(hub))

    @app.route("/healthz")
    def health() -> Any:
        return jsonify(ok=True, version=VERSION)

    return app


def ago(ts: float | None) -> str:
    if not ts:
        return "never"
    s = int(time.time() - ts)
    if s < 60:
        return "just now"
    if s < 3600:
        return f"{s // 60} min ago"
    if s < 86400:
        return f"{s // 3600} h ago"
    return time.strftime("%b %d", time.localtime(ts))


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def windows_setup_script(printers: list[dict[str, Any]], host: str, package_name: str = "",
                         driver_token: str = "") -> str:
    """
    The file the dealer runs once on each computer. The first computer exports the
    installed Windows driver to the hub. Later computers install that package
    silently and add printers that appear afterwards.
    """
    ps = (_SETUP_PS.replace("@@HOST@@", _ps_quote(host))
          .replace("@@PACKAGE@@", _ps_quote(package_name))
          .replace("@@TOKEN@@", _ps_quote(driver_token)))
    header = "\r\n".join([
        "@echo off",
        "rem TrakoRi setup for the dealer. Run this once on each computer.",
        "rem The first computer saves the Windows driver. The others install it silently.",
        "set TRAKORI_SETUP=%~f0",
        "net session >nul 2>&1",
        "if errorlevel 1 (",
        "  echo TrakoRi needs administrator permission to add printers.",
        "  powershell -NoProfile -Command \"Start-Process -FilePath '%~f0' -Verb RunAs\"",
        "  exit /b",
        ")",
        "powershell -NoProfile -ExecutionPolicy Bypass -Command \"$script = Get-Content -LiteralPath '%~f0' -Raw; $mark = $script.IndexOf('#' + ' TrakoRi-Script-Begin'); if ($mark -lt 0) { Write-Host 'This setup file is damaged.'; exit 1 }; Invoke-Expression $script.Substring($mark)\"",
        "echo.",
        "if errorlevel 1 echo The setup did not finish. Read the messages above.",
        "pause",
        "exit /b",
        "",
    ])
    return header + ps.replace("\n", "\r\n")


_SETUP_PS = r"""# TrakoRi-Script-Begin
$ErrorActionPreference = 'Stop'
$Hub = @@HOST@@
$PackageName = @@PACKAGE@@
$DriverToken = @@TOKEN@@

function Test-Existing($Name) {
  return [bool](Get-Printer -Name $Name -ErrorAction SilentlyContinue)
}

function Get-VendorDrivers {
  @(Get-PrinterDriver | Where-Object { $_.Name -notmatch 'Microsoft|Generic|Remote Desktop' })
}

function Find-NamedDriver($Hint) {
  if (-not $Hint) { return $null }
  $exact = Get-PrinterDriver -Name $Hint -ErrorAction SilentlyContinue
  if ($exact) { return $exact }
  return $null
}

function Install-DriverPackage {
  $destDir = Join-Path $env:ProgramData 'TrakoRi\driver-package'
  if (Test-Path $destDir) { Remove-Item -LiteralPath $destDir -Recurse -Force }
  New-Item -ItemType Directory -Force -Path $destDir | Out-Null
  $zip = Join-Path $env:TEMP 'TrakoRi-driver.zip'
  [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
  [Net.ServicePointManager]::ServerCertificateValidationCallback = { $true }
  $client = New-Object System.Net.WebClient
  $done = $false
  foreach ($url in @("https://$Hub/computers/TrakoRi-DriverPackage", "http://$Hub/computers/TrakoRi-DriverPackage")) {
    try { $client.DownloadFile($url, $zip); $done = $true; break } catch { }
  }
  if (-not $done) { return $null }
  Expand-Archive -LiteralPath $zip -DestinationPath $destDir -Force
  $manifestPath = Get-ChildItem -LiteralPath $destDir -Recurse -Filter manifest.json | Select-Object -First 1
  if (-not $manifestPath) { Write-Host "The saved driver has no description."; return $null }
  $manifest = Get-Content -LiteralPath $manifestPath.FullName -Raw | ConvertFrom-Json
  $inf = Get-ChildItem -LiteralPath $destDir -Recurse -Filter ([IO.Path]::GetFileName($manifest.inf)) | Select-Object -First 1
  if (-not $inf) { Write-Host "The saved driver file is missing."; return $null }
  Write-Host "Installing $($manifest.name)"
  & pnputil.exe /add-driver $inf.FullName /install | Out-Null
  try { Add-PrinterDriver -Name $manifest.name -InfPath $inf.FullName } catch { }
  $installed = Find-NamedDriver $manifest.name
  if (-not $installed) { Write-Host "Windows did not accept $($manifest.name)."; return $null }
  $driverFile = Join-Path $env:ProgramData 'TrakoRi\driver.txt'
  Set-Content -LiteralPath $driverFile -Value $manifest.name -Encoding ASCII
  return $manifest.name
}

function Publish-DriverPackage($Name) {
  if ($script:HubHasPackage) { return }
  if (-not $env:TRAKORI_SETUP) { return }
  $drv = Get-PrinterDriver -Name $Name -ErrorAction SilentlyContinue
  if (-not $drv) { return }
  $infPath = $drv.InfPath
  if (-not $infPath -or -not (Test-Path -LiteralPath $infPath)) {
    $leaf = ''
    if ($drv.DriverPath) { $leaf = Split-Path -Leaf $drv.DriverPath }
    if ($leaf) {
      $found = Get-ChildItem -Path "$env:SystemRoot\System32\DriverStore\FileRepository" -Recurse -Filter $leaf -ErrorAction SilentlyContinue | Select-Object -First 1
      if ($found) {
        $inf = Get-ChildItem -LiteralPath $found.DirectoryName -Filter *.inf | Select-Object -First 1
        if ($inf) { $infPath = $inf.FullName }
      }
    }
  }
  if (-not $infPath -or -not (Test-Path -LiteralPath $infPath)) {
    Write-Host "This computer could not save the driver for the others. Run this file again after the driver is installed."
    return
  }
  try {
    $stage = Join-Path $env:TEMP 'TrakoRi-export'
    if (Test-Path $stage) { Remove-Item -LiteralPath $stage -Recurse -Force }
    New-Item -ItemType Directory -Force -Path $stage | Out-Null
    Copy-Item -Path (Join-Path (Split-Path -Parent $infPath) '*') -Destination $stage -Recurse -Force
    $infName = Split-Path -Leaf $infPath
    @{ name = $Name; inf = $infName } | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $stage 'manifest.json') -Encoding UTF8
    $zip = Join-Path $env:TEMP 'TrakoRi-driver.zip'
    if (Test-Path $zip) { Remove-Item -LiteralPath $zip -Force }
    Compress-Archive -Path (Join-Path $stage '*') -DestinationPath $zip -Force
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    [Net.ServicePointManager]::ServerCertificateValidationCallback = { $true }
    $client = New-Object System.Net.WebClient
    $client.Headers['X-TrakoRi-Token'] = $DriverToken
    $client.Headers['Content-Type'] = 'application/octet-stream'
    $uploaded = $false
    foreach ($url in @("https://$Hub/computers/TrakoRi-DriverPackage", "http://$Hub/computers/TrakoRi-DriverPackage")) {
      try { $client.UploadData($url, 'POST', [IO.File]::ReadAllBytes($zip)) | Out-Null; $uploaded = $true; break } catch { }
    }
    if ($uploaded) {
      $script:HubHasPackage = $true
      Write-Host "Saved $Name on the hub for the other computers."
    } else {
      Write-Host "The driver is installed here, but it could not be saved on the hub."
    }
  } catch {
    Write-Host "The driver is installed here, but it could not be saved on the hub."
  }
}

function Ensure-Driver {
  $driverFile = Join-Path $env:ProgramData 'TrakoRi\driver.txt'
  $remembered = ''
  if (Test-Path $driverFile) { $remembered = (Get-Content -LiteralPath $driverFile -Raw).Trim() }
  $hint = $script:HubDriverName
  if (-not $hint) { $hint = $remembered }
  if ($hint -and (Find-NamedDriver $hint)) {
    $script:ChosenDriver = $hint
    Publish-DriverPackage $hint
    return
  }
  if ($script:HubHasPackage -or $script:HubDriverName) {
    $installed = Install-DriverPackage
    if ($installed) { $script:ChosenDriver = $installed; return }
  }
  if (-not $env:TRAKORI_SETUP) {
    Write-Host "Waiting until the dealer has saved the Windows driver from the first computer."
    return
  }
  $drivers = @(Get-VendorDrivers)
  if ($drivers.Count -eq 0) {
    Install-SavedDriver
    $drivers = @(Get-VendorDrivers)
  }
  if ($drivers.Count -eq 0) {
    Write-Host "The manufacturer's Windows driver is still not installed."
    Write-Host "Upload the installer on the hub's Computers page and run this file again on this first computer."
    return
  }
  if ($drivers.Count -eq 1) {
    $pick = $drivers[0].Name
    Write-Host "  Using $pick"
  } else {
    Write-Host ""
    Write-Host "Choose the driver for this copier. The other computers will use the same one."
    for ($i = 0; $i -lt $drivers.Count; $i++) { Write-Host ("  {0}. {1}" -f ($i + 1), $drivers[$i].Name) }
    $answer = Read-Host 'Type the number and press Enter'
    $n = 0
    if (-not [int]::TryParse($answer, [ref]$n) -or $n -lt 1 -or $n -gt $drivers.Count) {
      Write-Host 'That number is not in the list. Run this file again.'
      return
    }
    $pick = $drivers[$n - 1].Name
  }
  New-Item -ItemType Directory -Force -Path (Join-Path $env:ProgramData 'TrakoRi') | Out-Null
  Set-Content -LiteralPath $driverFile -Value $pick -Encoding ASCII
  $script:ChosenDriver = $pick
  Publish-DriverPackage $pick
}

function Install-SavedDriver {
  $folder = $null
  if ($env:TRAKORI_SETUP) { $folder = Split-Path -Parent $env:TRAKORI_SETUP }
  $local = $null
  if ($folder) {
    $local = Get-ChildItem -LiteralPath $folder -File -ErrorAction SilentlyContinue |
      Where-Object { $_.Extension -match '\.(exe|msi|zip)$' } |
      Select-Object -First 1
  }
  $destDir = Join-Path $env:TEMP 'TrakoRi-driver'
  New-Item -ItemType Directory -Force -Path $destDir | Out-Null
  $payload = $null
  if ($local) {
    Write-Host "Using $($local.Name) from the same folder as this setup file."
    $payload = $local.FullName
  } elseif ($PackageName) {
    Write-Host "Downloading $PackageName from the hub."
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    [Net.ServicePointManager]::ServerCertificateValidationCallback = { $true }
    $out = Join-Path $destDir $PackageName
    $client = New-Object System.Net.WebClient
    $done = $false
    foreach ($url in @("https://$Hub/computers/TrakoRi-WindowsDriver", "http://$Hub/computers/TrakoRi-WindowsDriver")) {
      try { $client.DownloadFile($url, $out); $done = $true; break } catch { }
    }
    if (-not $done) {
      Write-Host "The driver could not be downloaded. Copy the driver file into the same folder as this setup file and run it again."
      return
    }
    $payload = $out
  } else {
    return
  }
  $ext = [IO.Path]::GetExtension($payload).ToLower()
  $launch = $payload
  if ($ext -eq '.zip') {
    $unpacked = Join-Path $destDir 'unpacked'
    if (Test-Path $unpacked) { Remove-Item -LiteralPath $unpacked -Recurse -Force }
    Expand-Archive -LiteralPath $payload -DestinationPath $unpacked -Force
    $exe = Get-ChildItem -LiteralPath $unpacked -Recurse -Filter *.exe | Sort-Object Length -Descending | Select-Object -First 1
    if (-not $exe) { Write-Host "That zip has no installer in it."; return }
    $launch = $exe.FullName
  }
  Write-Host ""
  Write-Host "The manufacturer installer is opening. Finish it."
  Write-Host "When it has closed, come back to this window and press Enter."
  if ($ext -eq '.msi') {
    Start-Process -FilePath msiexec.exe -ArgumentList @('/i', $payload)
  } else {
    Start-Process -FilePath $launch
  }
  Read-Host 'Press Enter when the installer has finished'
}

function Add-Simple($Name, $Queue) {
  if (Test-Existing $Name) { Write-Host "Already added: $Name"; return }
  $url = "http://${Hub}:631/printers/$Queue"
  Write-Host "Adding $Name"
  Write-Host "  $url"
  Add-Printer -IppURL $url -Name $Name -DriverName 'Microsoft IPP Class Driver'
  Write-Host "  Added."
}

function Add-FullFeature($Name, $Queue, $Port, $DriverHint) {
  if (Test-Existing $Name) { Write-Host "Already added: $Name"; return }
  $portName = "TrakoRi_$Queue"
  Write-Host "Adding $Name (manufacturer driver, port $Port)"
  if (-not (Get-PrinterPort -Name $portName -ErrorAction SilentlyContinue)) {
    Add-PrinterPort -Name $portName -PrinterHostAddress $Hub -PortNumber $Port
  }
  $use = $DriverHint
  if (-not $use) { $use = $script:ChosenDriver }
  $chosen = Find-NamedDriver $use
  if (-not $chosen -and $script:ChosenDriver) { $chosen = Find-NamedDriver $script:ChosenDriver }
  if (-not $chosen) {
    Write-Host "  Waiting until the Windows driver from the first computer is installed."
    return
  }
  $driverFile = Join-Path $env:ProgramData 'TrakoRi\driver.txt'
  New-Item -ItemType Directory -Force -Path (Join-Path $env:ProgramData 'TrakoRi') | Out-Null
  Set-Content -LiteralPath $driverFile -Value $chosen.Name -Encoding ASCII
  Add-Printer -Name $Name -DriverName $chosen.Name -PortName $portName
  Write-Host "  Added with $($chosen.Name)."
}

function Sync-Printers {
  [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
  [Net.ServicePointManager]::ServerCertificateValidationCallback = { $true }
  $state = $null
  foreach ($url in @("https://$Hub/computers/TrakoRi-Printers.json", "http://$Hub/computers/TrakoRi-Printers.json")) {
    try { $state = Invoke-RestMethod -Uri $url; break } catch { }
  }
  if (-not $state) { Write-Host "Cannot reach $Hub"; return }
  if ($state.package) { $script:PackageName = $state.package }
  $script:HubHasPackage = [bool]$state.driverPackage
  $script:HubDriverName = [string]$state.driverName
  $needsDriver = $false
  foreach ($printer in @($state.printers)) { if ($printer.mode -eq 'full') { $needsDriver = $true } }
  if ($needsDriver) { Ensure-Driver }
  $dir = Join-Path $env:ProgramData 'TrakoRi'
  New-Item -ItemType Directory -Force -Path $dir | Out-Null
  $mapPath = Join-Path $dir 'added.txt'
  $known = @{}
  if (Test-Path $mapPath) {
    foreach ($line in Get-Content -LiteralPath $mapPath) {
      $parts = $line -split '\|', 2
      if ($parts.Count -eq 2) { $known[$parts[0]] = $parts[1] }
    }
  }
  $keep = @{}
  foreach ($printer in @($state.printers)) {
    $keep[$printer.queue] = $printer.name
    $current = $known[$printer.queue]
    if ($current -and $current -ne $printer.name -and (Get-Printer -Name $current -ErrorAction SilentlyContinue)) {
      Rename-Printer -Name $current -NewName $printer.name
    }
    if ($printer.mode -eq 'full') {
      Add-FullFeature $printer.name $printer.queue $printer.port $printer.driver
    } else {
      Add-Simple $printer.name $printer.queue
    }
  }
  foreach ($queue in @($known.Keys)) {
    if ($keep.ContainsKey($queue)) { continue }
    $old = $known[$queue]
    if ($old -and (Get-Printer -Name $old -ErrorAction SilentlyContinue)) { Remove-Printer -Name $old }
    $portName = "TrakoRi_$queue"
    if (Get-PrinterPort -Name $portName -ErrorAction SilentlyContinue) { Remove-PrinterPort -Name $portName }
  }
  $lines = @(foreach ($queue in $keep.Keys) { "$queue|$($keep[$queue])" })
  if ($lines.Count -eq 0) { $lines = @('') }
  Set-Content -LiteralPath $mapPath -Value $lines -Encoding ASCII
}

$dir = Join-Path $env:ProgramData 'TrakoRi'
New-Item -ItemType Directory -Force -Path $dir | Out-Null
if ($env:TRAKORI_SETUP) {
  $raw = Get-Content -LiteralPath $env:TRAKORI_SETUP -Raw
  $mark = $raw.IndexOf('#' + ' TrakoRi-Script-Begin')
  if ($mark -ge 0) {
    Set-Content -LiteralPath (Join-Path $dir 'Connect.ps1') -Value $raw.Substring($mark) -Encoding ASCII
  }
  schtasks.exe /Create /TN TrakoRi /SC MINUTE /MO 15 /RL HIGHEST /F /TR "powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$dir\Connect.ps1`"" | Out-Null
  if ($LASTEXITCODE -ne 0) {
    Write-Host "The connector could not be scheduled. Printers were added this time. Run this file again so later printers are picked up."
  }
}

Write-Host ''
Write-Host "Connecting printers from $Hub"
Write-Host ''
Sync-Printers
Write-Host ''
Write-Host 'Done. People print from the manufacturer dialog. New printers show up on this computer on their own.'
"""
