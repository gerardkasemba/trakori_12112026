"""Free Field Tool: pull one copier, save a .trakori profile, push it to another.

The profile is the neutral record. It holds the address book and the scan-to-email
settings, and never a password. The copier does not give passwords back, so a push
asks for the secrets the file cannot carry. Dealer sync can store this same record
later. This module only reads and writes the copier and the file.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import socket
from datetime import date
from pathlib import Path
from typing import Any

from . import __version__
from .addressfmt import finish_email, office_address, person_fields
from .brands import family, label

SCHEMA = 1
BRANDS = ("Kyocera", "Canon", "Ricoh", "HP", "Xerox", "Lexmark", "Toshiba")
SUPPORTED_BRANDS = (
    "Kyocera", "Canon", "Ricoh", "HP", "Xerox", "Lexmark", "Toshiba",
    "Copystar", "UTAX", "Triumph-Adler", "Savin", "Lanier", "Gestetner",
    "Nashuatec", "Rex-Rotary", "Infotec", "FUJIFILM",
)
PASSWORD_NOTE = "not stored by copier — re-enter on push"


class FieldError(Exception):
    """A message for the technician."""


def simulate() -> bool:
    from . import config
    return config.simulate()


def thin() -> bool:
    """The shipped Field Tool relays copier pages. Brand parsers stay on the server."""
    return (os.environ.get("TRAKORI_FIELD_THIN") or "").strip() == "1"


def clean_ip(value: str) -> str:
    ip = str(value or "").strip()
    if not office_address(ip):
        raise FieldError("Enter the copier's address on this network, such as 10.2.10.20.")
    return ip


def brand_name(value: str) -> str:
    text = " ".join(str(value or "").split())
    if not text or text.lower() in {"auto-detect", "auto", "detect"}:
        return ""
    for brand in BRANDS:
        if text.lower() == brand.lower():
            return brand
    raise FieldError("Choose the copier brand, or leave Auto-detect.")


def profile_bytes(profile: dict[str, Any]) -> bytes:
    clean = public_profile(profile)
    return (json.dumps(clean, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def profile_name(profile: dict[str, Any]) -> str:
    source = profile.get("source") if isinstance(profile.get("source"), dict) else {}
    brand = re.sub(r"[^A-Za-z0-9]+", "-", str(source.get("brand") or "copier")).strip("-").lower() or "copier"
    model = re.sub(r"[^A-Za-z0-9]+", "-", str(source.get("model") or "")).strip("-").lower()
    day = str(profile.get("pulled_at") or date.today().isoformat())
    stem = "-".join(part for part in (brand, model, day) if part)
    return f"{stem}.trakori"


def safe_profile_name(name: str, profile: dict[str, Any] | None = None) -> str:
    raw = Path(str(name or "")).name.strip()
    if raw.lower().endswith(".trakori"):
        raw = raw[: -len(".trakori")]
    elif raw.lower().endswith(".json"):
        raw = raw[: -len(".json")]
    stem = re.sub(r"[^A-Za-z0-9._ -]+", "", raw)
    stem = re.sub(r"\s+", " ", stem).strip(" .")
    if not stem:
        if profile:
            return profile_name(profile)
        raise FieldError("Name the file before you save it.")
    return f"{stem}.trakori"


def load_profile(raw: bytes | str) -> dict[str, Any]:
    try:
        text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw)
        data = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FieldError("That file is not a TraKoRi profile.") from exc
    if not isinstance(data, dict):
        raise FieldError("That file is not a TraKoRi profile.")
    try:
        schema = int(data.get("schema"))
    except (TypeError, ValueError) as exc:
        raise FieldError("That profile has no schema version.") from exc
    if schema > SCHEMA:
        raise FieldError("That profile was saved by a newer Field Tool. Update this tool, then open it again.")
    if schema < 1:
        raise FieldError("That profile is not a version this tool can open.")
    return public_profile(data)


def public_profile(data: dict[str, Any]) -> dict[str, Any]:
    """The profile with every secret removed. Safe to save, show, or send later."""
    source_in = data.get("source") if isinstance(data.get("source"), dict) else {}
    smtp_in = data.get("smtp") if isinstance(data.get("smtp"), dict) else {}
    contacts = []
    for row in data.get("contacts") or []:
        if isinstance(row, dict):
            contacts.append(_public_contact(row))
    smtp = {
        "server": _text(smtp_in.get("server") or smtp_in.get("host")),
        "port": _text(smtp_in.get("port")),
        "encryption": _text(smtp_in.get("encryption") or smtp_in.get("security")),
        "auth": _text(smtp_in.get("auth")),
        "username": _text(smtp_in.get("username") or smtp_in.get("user")),
        "from_address": _text(smtp_in.get("from_address") or smtp_in.get("reply")),
        "certificate": _text(smtp_in.get("certificate")),
        "password_set": bool(smtp_in.get("password_set") or smtp_in.get("password")),
    }
    settings_in = data.get("settings") if isinstance(data.get("settings"), dict) else {}
    closed_in = data.get("closed") if isinstance(data.get("closed"), dict) else {}
    source = {
        "brand": _text(source_in.get("brand")),
        "model": _text(source_in.get("model")),
        "serial": _text(source_in.get("serial")),
    }
    ip = _text(source_in.get("ip"))
    if ip:
        source["ip"] = ip
    return {
        "schema": SCHEMA,
        "tool": "TraKoRi Field Tool",
        "tool_version": _text(data.get("tool_version")) or __version__,
        "pulled_at": _text(data.get("pulled_at")) or date.today().isoformat(),
        "source": source,
        "contacts": contacts,
        "smtp": smtp,
        "settings": {
            "email_domain": _text(settings_in.get("email_domain")).lstrip("@"),
            "email_pattern": _text(settings_in.get("email_pattern")),
        },
        "closed": _closed_settings(closed_in),
    }


def _closed_settings(raw: dict[str, Any]) -> dict[str, str]:
    receive = _text(raw.get("receive") or "resend").lower()
    if receive == "laptop":
        receive = "resend"
    if receive not in {"resend", "office"}:
        receive = "resend"
    port = _text(raw.get("port") or ("587" if receive == "resend" else "2525"))
    if receive == "resend":
        if port not in {"465", "587"}:
            port = "587"
    elif port not in {"25", "2525"}:
        port = "2525"
    kind = _text(raw.get("office_kind") or "general").lower()
    if kind not in {"general", "dental", "medical", "legal"}:
        kind = "general"
    policy = _text(raw.get("recipient_policy") or "")
    if policy not in {"book", "domain", "domain_plus"}:
        policy = "domain" if kind in {"dental", "medical", "legal"} else "book"
    return {
        "receive": receive,
        "host": _text(raw.get("host")),
        "port": port,
        "office_kind": kind,
        "recipient_policy": policy,
        "office_domains": _text(raw.get("office_domains")),
        "approved_outside": _text(raw.get("approved_outside")),
        "scan_block": _text(raw.get("scan_block")),
        "outside_daily_cap": _text(raw.get("outside_daily_cap") or "100") or "100",
        "accept_known_copier_ip": "1" if str(raw.get("accept_known_copier_ip") or "") in {"1", "on", "true"} else "0",
    }


def needs_smtp_password(profile: dict[str, Any]) -> bool:
    smtp = profile.get("smtp") if isinstance(profile.get("smtp"), dict) else {}
    auth = str(smtp.get("auth") or "").strip().lower()
    user = str(smtp.get("username") or "").strip()
    if auth in {"off", "none", "no", "disabled", "no authentication"}:
        return False
    return bool(user) or bool(auth)


def has_folders(profile: dict[str, Any]) -> bool:
    for row in profile.get("contacts") or []:
        folder = row.get("folder") if isinstance(row, dict) else None
        if isinstance(folder, dict) and str(folder.get("host") or "").strip():
            return True
    return False


def pull(ip: str, brand: str, user: str, password: str) -> dict[str, Any]:
    """Read the address book and SMTP settings. Passwords stay out of the result."""
    ip = clean_ip(ip)
    chosen = brand_name(brand)
    user = str(user or "").strip() or "admin"
    password = str(password or "")
    if simulate():
        return _simulated_profile(ip, chosen or "Canon")
    if not _reachable(ip):
        raise FieldError("This computer cannot reach that copier. Check the address and the network.")
    found = detect(ip)
    brand_used = chosen or found["brand"]
    if not brand_used or brand_used.lower() in {"universal", "unknown", "copier"}:
        raise FieldError("Choose the brand. This copier did not say what it is.")
    printer = {
        "brand": brand_used,
        "model": found["model"] or brand_used,
        "ip_address": ip,
        "serial_number": found["serial"],
    }
    if thin():
        from . import fieldlink
        answer = fieldlink.run("pull", {"printer": printer, "user": user, "password": password}, ip)
        profile = answer.get("profile") if isinstance(answer.get("profile"), dict) else None
        if not profile:
            raise FieldError("TraKoRi did not return the copier profile.")
        return public_profile(profile)
    return pull_known(printer, user, password)


def pull_known(printer: dict[str, Any], user: str, password: str) -> dict[str, Any]:
    """Read a copier the laptop has already found. The server uses this with the relay."""
    user = str(user or "").strip() or "admin"
    password = str(password or "")
    brand_used = str(printer.get("brand") or "")
    found = {
        "model": str(printer.get("model") or ""),
        "serial": str(printer.get("serial_number") or ""),
    }
    ip = str(printer.get("ip_address") or "")
    try:
        people = _pull_people(printer, user, password)
        smtp = _pull_smtp(printer, user, password)
    except FieldError:
        raise
    except ValueError as exc:
        raise FieldError(_plain_error(str(exc), password)) from exc
    except OSError as exc:
        raise FieldError("This computer cannot reach that copier. Check the address and the network.") from exc
    profile = public_profile({
        "schema": SCHEMA,
        "tool_version": __version__,
        "pulled_at": date.today().isoformat(),
        "source": {
            "brand": label(printer) if label(printer) != "copier" else brand_used,
            "model": found["model"] or str(printer.get("model") or ""),
            "serial": found["serial"],
            "ip": ip,
        },
        "contacts": [_contact_from_row(row) for row in people],
        "smtp": {
            "server": smtp.get("host"),
            "port": smtp.get("port"),
            "encryption": smtp.get("security"),
            "auth": smtp.get("auth"),
            "username": smtp.get("user"),
            "from_address": smtp.get("reply"),
            "certificate": smtp.get("certificate"),
            "password_set": bool(smtp.get("password_set") or smtp.get("password")),
        },
    })
    if not profile["contacts"] and not profile["smtp"]["server"]:
        raise FieldError("The copier answered, but it did not show an address book or scan-to-email settings.")
    return profile


def push(
    profile: dict[str, Any],
    ip: str,
    brand: str,
    user: str,
    password: str,
    *,
    smtp_password: str = "",
    folder_password: str = "",
    move_book: bool = True,
    move_smtp: bool = True,
) -> dict[str, Any]:
    """Write the profile to another copier of the same brand, then read it back."""
    profile = public_profile(profile)
    ip = clean_ip(ip)
    chosen = brand_name(brand)
    user = str(user or "").strip() or "admin"
    password = str(password or "")
    smtp_password = str(smtp_password or "")
    folder_password = str(folder_password or "")
    if not move_book and not move_smtp:
        raise FieldError("Choose the address book, scan-to-email, or both.")
    if move_smtp and needs_smtp_password(profile) and not smtp_password.strip():
        raise FieldError("Enter the SMTP password to carry scan-to-email over.")
    if simulate():
        return _simulated_push(profile, ip, chosen or profile["source"]["brand"], move_book, move_smtp)
    if not _reachable(ip):
        raise FieldError("This computer cannot reach that copier. Check the address and the network.")
    found = detect(ip)
    brand_used = chosen or found["brand"]
    if not brand_used or brand_used.lower() in {"universal", "unknown", "copier"}:
        raise FieldError("Choose the brand of the new copier.")
    source_brand = str(profile.get("source", {}).get("brand") or "")
    if _family_of(source_brand) != _family_of(brand_used):
        raise FieldError(
            f"This profile came from a {source_brand or 'copier'}. "
            f"The new copier is a {brand_used}. This version moves a profile to the same brand."
        )
    printer = {
        "brand": brand_used,
        "model": found["model"] or brand_used,
        "ip_address": ip,
    }
    if thin():
        from . import fieldlink
        answer = fieldlink.run("push", {
            "profile": profile,
            "printer": printer,
            "user": user,
            "password": password,
            "smtp_password": smtp_password,
            "folder_password": folder_password,
            "move_book": move_book,
            "move_smtp": move_smtp,
        }, ip)
        result = answer.get("result") if isinstance(answer.get("result"), dict) else None
        if not result:
            raise FieldError("TraKoRi did not return the push result.")
        return result
    return push_known(
        profile, printer, user, password,
        smtp_password=smtp_password,
        folder_password=folder_password,
        move_book=move_book,
        move_smtp=move_smtp,
    )


def push_known(
    profile: dict[str, Any],
    printer: dict[str, Any],
    user: str,
    password: str,
    *,
    smtp_password: str = "",
    folder_password: str = "",
    move_book: bool = True,
    move_smtp: bool = True,
) -> dict[str, Any]:
    """Write a profile to a copier the laptop has already found."""
    profile = public_profile(profile)
    user = str(user or "").strip() or "admin"
    password = str(password or "")
    smtp_password = str(smtp_password or "")
    folder_password = str(folder_password or "")
    ip = str(printer.get("ip_address") or "")
    notes: list[str] = []
    try:
        if move_book:
            contacts = _contacts_for_push(profile, folder_password)
            if not contacts:
                raise FieldError("This profile has no contacts to move.")
            from .copiersync import _speaks_lexmark, push as push_book
            if _speaks_lexmark(printer):
                notes.append(push_book(printer, contacts, "", user, password))
            else:
                from .copierbook import push_people
                notes.append(push_people(printer, contacts, user, password))
        if move_smtp:
            smtp = profile.get("smtp") or {}
            if not str(smtp.get("server") or "").strip():
                raise FieldError("This profile has no scan-to-email server to move.")
            from . import copiersmtp
            notes.append(copiersmtp.push_smtp(printer, user, password, {
                "host": str(smtp.get("server") or ""),
                "port": str(smtp.get("port") or ""),
                "security": str(smtp.get("encryption") or ""),
                "auth": str(smtp.get("auth") or ""),
                "user": str(smtp.get("username") or ""),
                "reply": str(smtp.get("from_address") or ""),
                "password": smtp_password,
            }))
        checked = verify(printer, profile, user, password, move_book=move_book, move_smtp=move_smtp, smtp_password=smtp_password)
    except FieldError:
        raise
    except ValueError as exc:
        raise FieldError(_plain_error(str(exc), password, smtp_password, folder_password)) from exc
    except OSError as exc:
        raise FieldError("This computer cannot reach that copier. Check the address and the network.") from exc
    checked["message"] = " ".join(part for part in notes if part)
    return checked


def verify(
    printer: dict[str, Any],
    profile: dict[str, Any],
    user: str,
    password: str,
    *,
    move_book: bool,
    move_smtp: bool,
    smtp_password: str = "",
) -> dict[str, Any]:
    """Read the new copier back. A matching read is the check the tech can leave with."""
    missing: list[str] = []
    smtp_ok = True
    smtp_test = ""
    if move_book:
        listed = _pull_people(printer, user, password)
        have = {_contact_key(_contact_from_row(row)) for row in listed}
        for contact in profile.get("contacts") or []:
            if _contact_key(contact) not in have and not _contact_seen(contact, listed):
                missing.append(str(contact.get("name") or contact.get("email") or "a contact"))
        if missing:
            raise FieldError(f"The new copier did not keep {missing[0]}.")
    if move_smtp:
        seen = _pull_smtp(printer, user, password)
        want = profile.get("smtp") or {}
        if str(seen.get("host") or "").strip().lower() != str(want.get("server") or "").strip().lower():
            smtp_ok = False
            raise FieldError("The new copier did not keep the SMTP server.")
        want_port = str(want.get("port") or "").strip()
        if want_port and str(seen.get("port") or "").strip() and str(seen.get("port") or "").strip() != want_port:
            raise FieldError("The new copier did not keep the SMTP port.")
        if smtp_password:
            from . import copiersmtp
            try:
                smtp_test = copiersmtp.check({
                    "host": want.get("server"),
                    "port": want.get("port"),
                    "security": want.get("encryption"),
                    "auth": want.get("auth"),
                    "user": want.get("username"),
                    "reply": want.get("from_address"),
                    "password": smtp_password,
                })
            except ValueError as exc:
                smtp_test = str(exc)
    book_count = len(profile.get("contacts") or []) if move_book else 0
    parts = []
    if move_book:
        parts.append(f"The address book read back with {book_count} contact{'s' if book_count != 1 else ''}.")
    if move_smtp:
        parts.append("The scan-to-email settings read back.")
    if smtp_test:
        parts.append(smtp_test)
    parts.append("Send a test scan from the copier to finish the check.")
    return {
        "ok": True,
        "missing": missing,
        "smtp_ok": smtp_ok,
        "verify": " ".join(parts),
    }


def find_copiers() -> list[dict[str, str]]:
    if simulate():
        return [
            {"ip": "10.2.10.20", "brand": "Canon", "model": "iR-ADV C355"},
            {"ip": "10.2.10.75", "brand": "Ricoh", "model": "MP 5055"},
        ]
    from . import discover
    found = []
    for row in discover.scan(None, ["public"]):
        ip = str(row.get("ip_address") or "")
        if not ip:
            continue
        found.append({
            "ip": ip,
            "brand": str(row.get("brand") or ""),
            "model": str(row.get("model") or ""),
        })
    return found


def detect(ip: str) -> dict[str, str]:
    """Best-effort brand, model, and serial. Empty brand means the tech should choose."""
    from printhub import snmp
    from . import fingerprint, winnet
    facts = snmp.identify(ip)
    text = ""
    for key in ("printer_name", "device_descr", "sys_descr", "sys_name"):
        value = str(facts.get(key) or "").strip()
        if value:
            text = value
            break
    mac = ""
    try:
        mac = winnet.mac_for(ip) or ""
    except Exception:
        mac = ""
    info = fingerprint.identify(text, mac)
    brand = str(info.get("brand") or "")
    if brand.lower() == "universal":
        brand = ""
    serial = str(facts.get("serial") or "").strip()
    model = str(info.get("model") or text or "")
    return {"brand": brand, "model": model, "serial": serial}


def _pull_people(printer: dict[str, Any], user: str, password: str) -> list[dict[str, Any]]:
    from .copiersync import _lexmark_login, _lexmark_rows, _lexmark_shortcut_rows, _session_headers, _shortcut_name, _shortcut_place, _speaks_lexmark
    if _speaks_lexmark(printer):
        ip = str(printer.get("ip_address") or "")
        session_id, session_key, scheme = _lexmark_login(ip, user, password)
        headers = _session_headers(session_id, session_key)
        rows: list[dict[str, Any]] = []
        for row in _lexmark_rows(ip, scheme, headers):
            email = str(row.get("email") or row.get("primaryEmail") or "").strip()
            name = str(row.get("name") or row.get("displayName") or "").strip()
            if name or email:
                rows.append({"name": name, "email": email})
        for row in _lexmark_shortcut_rows(ip, scheme, headers):
            host, path, username = _shortcut_place(row)
            name = _shortcut_name(row)
            if host and path:
                rows.append({"name": name, "email": "", "smb_host": host, "smb_path": path, "smb_username": username})
        return rows
    from .copierbook import pull_people
    return pull_people(printer, user, password)


def _pull_smtp(printer: dict[str, Any], user: str, password: str) -> dict[str, Any]:
    from . import copiersmtp
    view = copiersmtp.pull_smtp(printer, user, password)
    if view.get("password"):
        view["password_set"] = True
    view["password"] = ""
    return view


def _contacts_for_push(profile: dict[str, Any], folder_password: str) -> list[dict[str, Any]]:
    contacts = []
    for row in profile.get("contacts") or []:
        folder = row.get("folder") if isinstance(row.get("folder"), dict) else {}
        host = str(folder.get("host") or "").strip()
        path = str(folder.get("path") or "").strip()
        email = str(row.get("email") or "").strip()
        if host and path and email:
            destination = "both"
        elif host and path:
            destination = "smb"
        else:
            destination = "email"
        item = {
            "full_name": str(row.get("name") or "").strip(),
            "email": email,
            "destination": str(row.get("destination") or destination),
            "smb_host": host,
            "smb_path": path,
            "smb_username": str(folder.get("username") or "").strip(),
            "smb_password": str(folder.get("password") or folder_password or "") if host else "",
            "pin_code": str(row.get("pin") or row.get("pin_code") or "").strip(),
        }
        if row.get("one_touch"):
            item["one_touch"] = True
        contacts.append(item)
    return contacts


def _public_contact(row: dict[str, Any]) -> dict[str, Any]:
    folder_in = row.get("folder") if isinstance(row.get("folder"), dict) else {}
    host = _text(folder_in.get("host") or row.get("smb_host"))
    path = _text(folder_in.get("path") or row.get("smb_path"))
    username = _text(folder_in.get("username") or row.get("smb_username"))
    email = _text(row.get("email"))
    destination = _text(row.get("destination")).lower()
    if destination not in {"email", "smb", "both"}:
        if (host or path) and email:
            destination = "both"
        elif host or path:
            destination = "smb"
        else:
            destination = "email"
    contact = {
        "name": _text(row.get("name") or row.get("full_name")),
        "email": email,
        "pin": _text(row.get("pin") or row.get("pin_code")),
        "destination": destination,
        "one_touch": bool(row.get("one_touch")),
    }
    if host or path or username:
        contact["folder"] = {"host": host, "path": path, "username": username}
    return contact


def _contact_from_row(row: dict[str, Any]) -> dict[str, Any]:
    return _public_contact(row)


def _contact_key(contact: dict[str, Any]) -> tuple[str, str, str, str]:
    folder = contact.get("folder") if isinstance(contact.get("folder"), dict) else {}
    return (
        str(contact.get("name") or "").strip().lower(),
        str(contact.get("email") or "").strip().lower(),
        str(folder.get("host") or "").strip().lower(),
        str(folder.get("path") or "").strip().lower(),
    )


def _contact_seen(contact: dict[str, Any], listed: list[dict[str, Any]]) -> bool:
    want_email = str(contact.get("email") or "").strip().lower()
    want_name = str(contact.get("name") or "").strip().lower()
    folder = contact.get("folder") if isinstance(contact.get("folder"), dict) else {}
    want_host = str(folder.get("host") or "").strip().lower()
    for row in listed:
        email = str(row.get("email") or "").strip().lower()
        name = str(row.get("name") or row.get("full_name") or "").strip().lower()
        host = str(row.get("smb_host") or "").strip().lower()
        if want_email and email == want_email:
            return True
        if want_host and host == want_host and (not want_name or name == want_name):
            return True
        if not want_email and not want_host and want_name and name == want_name:
            return True
    return False


def _family_of(brand: str) -> str:
    return family({"brand": brand, "model": brand})


def _reachable(ip: str) -> bool:
    for port in (80, 443, 161):
        try:
            with socket.create_connection((ip, port), timeout=1.2):
                return True
        except OSError:
            continue
    return False


def _plain_error(message: str, *secrets: str) -> str:
    text = message or "The copier did not finish that."
    for secret in secrets:
        if secret:
            text = text.replace(secret, "")
    lowered = text.lower()
    if any(word in lowered for word in ("password", "login", "sign in", "unauthorized", "401", "403", "refused")):
        if "smtp" not in lowered:
            return "The copier did not accept that admin username or password."
    if any(word in lowered for word in ("timed out", "timeout", "unreachable", "no route", "failed to establish")):
        return "This computer cannot reach that copier. Check the address and the network."
    return text[:240]


def _text(value: object) -> str:
    return " ".join(str(value or "").split()) if not isinstance(value, (dict, list)) else ""


def _simulated_profile(ip: str, brand: str) -> dict[str, Any]:
    return public_profile({
        "schema": SCHEMA,
        "tool_version": __version__,
        "pulled_at": date.today().isoformat(),
        "source": {"brand": brand or "Canon", "model": "iR-ADV C355", "serial": "SIM123", "ip": ip},
        "contacts": [
            {"name": "Ben Franklin", "email": "ben@example.com"},
            {"name": "Scan Folder", "email": "", "folder": {"host": "10.2.10.10", "path": "scans", "username": "scan"}},
        ],
        "smtp": {
            "server": "smtp.example.com",
            "port": "587",
            "encryption": "STARTTLS",
            "auth": "On",
            "username": "scans@example.com",
            "from_address": "scans@example.com",
            "password": "must-not-be-saved",
        },
    })


def _simulated_push(profile: dict[str, Any], ip: str, brand: str, move_book: bool, move_smtp: bool) -> dict[str, Any]:
    source = str(profile.get("source", {}).get("brand") or "")
    if brand and source and _family_of(source) != _family_of(brand):
        raise FieldError(
            f"This profile came from a {source}. The new copier is a {brand}. This version moves a profile to the same brand."
        )
    count = len(profile.get("contacts") or [])
    parts = [f"Pushed to {ip}."]
    if move_book:
        parts.append(f"The address book read back with {count} contacts.")
    if move_smtp:
        parts.append("The scan-to-email settings read back.")
    parts.append("Send a test scan from the copier to finish the check.")
    return {"ok": True, "missing": [], "smtp_ok": True, "message": f"Sent the profile to {ip}.", "verify": " ".join(parts)}


def data_dir() -> Path | None:
    root = (os.environ.get("TRAKORI_DATA_DIR") or "").strip()
    return Path(root) if root else None


def last_profile_path() -> Path | None:
    root = data_dir()
    return None if root is None else root / "field-last.trakori"


def save_last(profile: dict[str, Any] | None) -> None:
    path = last_profile_path()
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    if not profile:
        if path.is_file():
            path.unlink()
        return
    path.write_bytes(profile_bytes(profile))


def load_last() -> dict[str, Any] | None:
    path = last_profile_path()
    if path is None or not path.is_file():
        return None
    try:
        return load_profile(path.read_bytes())
    except FieldError:
        return None


def saved_profiles() -> list[dict[str, str]]:
    root = data_dir()
    found: list[dict[str, str]] = []
    if root is None or not root.is_dir():
        return found
    for path in sorted(root.glob("*.trakori"), key=lambda item: item.stat().st_mtime, reverse=True):
        try:
            profile = load_profile(path.read_bytes())
        except (OSError, FieldError):
            continue
        source = profile.get("source") if isinstance(profile.get("source"), dict) else {}
        found.append({
            "name": path.name,
            "brand": str(source.get("brand") or ""),
            "model": str(source.get("model") or ""),
            "pulled_at": str(profile.get("pulled_at") or ""),
            "contacts": str(len(profile.get("contacts") or [])),
        })
    return found


def load_saved(name: str) -> dict[str, Any]:
    root = data_dir()
    safe = Path(str(name or "")).name
    if root is None or not safe.endswith(".trakori"):
        raise FieldError("That saved profile is not on this laptop.")
    path = root / safe
    if not path.is_file():
        raise FieldError("That saved profile is not on this laptop.")
    return load_profile(path.read_bytes())


def apply_settings(profile: dict[str, Any], domain: str, pattern: str) -> dict[str, Any]:
    from .addressfmt import EMAIL_PATTERNS, clean_email_domain
    profile = public_profile(profile)
    try:
        ending = clean_email_domain(domain)
    except ValueError as exc:
        raise FieldError(str(exc)) from exc
    chosen = str(pattern or "").strip()
    if chosen and chosen not in EMAIL_PATTERNS:
        raise FieldError("Choose how new email addresses are built.")
    profile["settings"] = {"email_domain": ending, "email_pattern": chosen}
    return profile


def upsert_contact(profile: dict[str, Any], fields: dict[str, Any], index: int | None = None) -> dict[str, Any]:
    profile = public_profile(profile)
    settings = profile.get("settings") or {}
    destination = str(fields.get("destination") or "email")
    email = finish_email(
        str(fields.get("name") or fields.get("full_name") or ""),
        str(fields.get("email") or ""),
        str(settings.get("email_domain") or ""),
        str(settings.get("email_pattern") or ""),
        from_name=True,
    )
    folder = fields.get("folder") if isinstance(fields.get("folder"), dict) else {}
    password = str(fields.get("smb_password") or folder.get("password") or "")
    editing = index is not None
    try:
        person = person_fields(
            str(fields.get("name") or fields.get("full_name") or ""),
            destination,
            email,
            str(fields.get("smb_host") or folder.get("host") or ""),
            str(fields.get("smb_path") or folder.get("path") or ""),
            str(fields.get("smb_username") or folder.get("username") or ""),
            password,
            password_required=destination in {"smb", "both"} and not editing,
        )
    except ValueError as exc:
        raise FieldError(str(exc)) from exc
    contact = _public_contact({
        "name": person["full_name"],
        "email": person["email"],
        "destination": person["destination"],
        "pin": fields.get("pin") or fields.get("pin_code"),
        "one_touch": bool(fields.get("one_touch")),
        "smb_host": person["smb_host"],
        "smb_path": person["smb_path"],
        "smb_username": person["smb_username"],
    })
    contacts = list(profile.get("contacts") or [])
    if editing:
        if index < 0 or index >= len(contacts):
            raise FieldError("That person is not in this address book.")
        contacts[index] = contact
    else:
        contacts.append(contact)
    profile["contacts"] = contacts
    return public_profile(profile)


def remove_contacts(profile: dict[str, Any], indexes: list[int]) -> dict[str, Any]:
    profile = public_profile(profile)
    drop = {int(item) for item in indexes}
    profile["contacts"] = [row for i, row in enumerate(profile.get("contacts") or []) if i not in drop]
    return profile


def address_csv(profile: dict[str, Any]) -> str:
    profile = public_profile(profile)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Name", "Email", "PIN", "Destination", "Folder", "Host", "Username", "One Touch"])
    for row in profile.get("contacts") or []:
        folder = row.get("folder") if isinstance(row.get("folder"), dict) else {}
        host = str(folder.get("host") or "")
        path = str(folder.get("path") or "")
        writer.writerow([
            row.get("name") or "",
            row.get("email") or "",
            row.get("pin") or "",
            row.get("destination") or "",
            f"\\\\{host}\\{path}" if host else "",
            host,
            folder.get("username") or "",
            "yes" if row.get("one_touch") else "",
        ])
    return buf.getvalue()


def apply_smtp(profile: dict[str, Any], fields: dict[str, Any]) -> dict[str, Any]:
    profile = public_profile(profile)
    smtp = dict(profile.get("smtp") or {})
    smtp["server"] = _text(fields.get("server") or fields.get("host") or smtp.get("server"))
    smtp["port"] = _text(fields.get("port") or smtp.get("port"))
    smtp["encryption"] = _text(fields.get("encryption") or fields.get("security") or smtp.get("encryption"))
    smtp["auth"] = _text(fields.get("auth") or smtp.get("auth"))
    smtp["username"] = _text(fields.get("username") or fields.get("user") or smtp.get("username"))
    smtp["from_address"] = _text(fields.get("from_address") or fields.get("reply") or smtp.get("from_address"))
    smtp["certificate"] = _text(fields.get("certificate") or smtp.get("certificate"))
    if fields.get("password"):
        smtp["password_set"] = True
    profile["smtp"] = smtp
    return public_profile(profile)


def smtp_view(profile: dict[str, Any], password: str = "") -> dict[str, str]:
    smtp = profile.get("smtp") if isinstance(profile.get("smtp"), dict) else {}
    return {
        "host": str(smtp.get("server") or ""),
        "port": str(smtp.get("port") or ""),
        "security": str(smtp.get("encryption") or ""),
        "auth": str(smtp.get("auth") or ""),
        "user": str(smtp.get("username") or ""),
        "reply": str(smtp.get("from_address") or ""),
        "password": password,
        "certificate": str(smtp.get("certificate") or ""),
    }


def test_smtp(profile: dict[str, Any], password: str) -> str:
    if simulate():
        if not str((profile.get("smtp") or {}).get("server") or "").strip():
            raise FieldError("Type the SMTP server first.")
        return "The mail server accepted the sign-in. A test message was sent to the sender email."
    from .smtpcheck import check
    try:
        return check(smtp_view(profile, password))
    except ValueError as exc:
        raise FieldError(_plain_error(str(exc), password)) from exc


def write_smtp(profile: dict[str, Any], ip: str, brand: str, user: str, password: str, smtp_password: str) -> str:
    profile = public_profile(profile)
    ip = clean_ip(ip)
    chosen = brand_name(brand)
    if simulate():
        return "The scan-to-email settings were written to the copier."
    if not _reachable(ip):
        raise FieldError("This computer cannot reach that copier. Check the address and the network.")
    found = detect(ip)
    brand_used = chosen or found["brand"] or str(profile.get("source", {}).get("brand") or "")
    printer = {"brand": brand_used, "model": found["model"] or brand_used, "ip_address": ip}
    if thin():
        from . import fieldlink
        answer = fieldlink.run("write_smtp", {
            "profile": profile,
            "printer": printer,
            "user": user or "admin",
            "password": password,
            "smtp_password": smtp_password,
        }, ip)
        message = str(answer.get("message") or "")
        if not message:
            raise FieldError("TraKoRi did not return the scan-to-email result.")
        return message
    return write_smtp_known(profile, printer, user, password, smtp_password)


def write_smtp_known(profile: dict[str, Any], printer: dict[str, Any], user: str, password: str, smtp_password: str) -> str:
    from . import copiersmtp
    try:
        return copiersmtp.push_smtp(printer, user or "admin", password, smtp_view(profile, smtp_password))
    except ValueError as exc:
        raise FieldError(_plain_error(str(exc), password, smtp_password)) from exc


def pull_book_only(ip: str, brand: str, user: str, password: str) -> dict[str, Any]:
    """Read the address book. Passwords stay out of the result."""
    ip = clean_ip(ip)
    chosen = brand_name(brand)
    user = str(user or "").strip() or "admin"
    password = str(password or "")
    if simulate():
        profile = _simulated_profile(ip, chosen or "Canon")
        return {"source": profile["source"], "contacts": profile["contacts"]}
    if not _reachable(ip):
        raise FieldError("This computer cannot reach that copier. Check the address and the network.")
    found = detect(ip)
    brand_used = chosen or found["brand"]
    if not brand_used or brand_used.lower() in {"universal", "unknown", "copier"}:
        raise FieldError("Choose the brand. This copier did not say what it is.")
    printer = {
        "brand": brand_used,
        "model": found["model"] or brand_used,
        "ip_address": ip,
        "serial_number": found["serial"],
    }
    if thin():
        from . import fieldlink
        answer = fieldlink.run("pull_book", {"printer": printer, "user": user, "password": password}, ip)
        book = answer.get("book") if isinstance(answer.get("book"), dict) else None
        if not book:
            raise FieldError("TraKoRi did not return the address book.")
        return book
    return pull_book_known(printer, user, password)


def pull_book_known(printer: dict[str, Any], user: str, password: str) -> dict[str, Any]:
    user = str(user or "").strip() or "admin"
    password = str(password or "")
    brand_used = str(printer.get("brand") or "")
    found = {
        "model": str(printer.get("model") or ""),
        "serial": str(printer.get("serial_number") or ""),
    }
    ip = str(printer.get("ip_address") or "")
    try:
        people = _pull_people(printer, user, password)
    except FieldError:
        raise
    except ValueError as exc:
        raise FieldError(_plain_error(str(exc), password)) from exc
    except OSError as exc:
        raise FieldError("This computer cannot reach that copier. Check the address and the network.") from exc
    return {
        "source": {
            "brand": label(printer) if label(printer) != "copier" else brand_used,
            "model": found["model"] or str(printer.get("model") or ""),
            "serial": found["serial"],
            "ip": ip,
        },
        "contacts": [_contact_from_row(row) for row in people],
    }


def pull_smtp_only(ip: str, brand: str, user: str, password: str) -> dict[str, Any]:
    ip = clean_ip(ip)
    chosen = brand_name(brand)
    if simulate():
        return {
            "server": "smtp.example.com",
            "port": "587",
            "encryption": "STARTTLS",
            "auth": "On",
            "username": "scans@example.com",
            "from_address": "scans@example.com",
            "certificate": "",
            "password_set": True,
        }
    if not _reachable(ip):
        raise FieldError("This computer cannot reach that copier. Check the address and the network.")
    found = detect(ip)
    brand_used = chosen or found["brand"]
    printer = {"brand": brand_used, "model": found["model"] or brand_used, "ip_address": ip}
    if thin():
        from . import fieldlink
        answer = fieldlink.run("pull_smtp", {"printer": printer, "user": user or "admin", "password": password}, ip)
        smtp = answer.get("smtp") if isinstance(answer.get("smtp"), dict) else None
        if not smtp:
            raise FieldError("TraKoRi did not return the scan-to-email settings.")
        return smtp
    return pull_smtp_known(printer, user, password)


def pull_smtp_known(printer: dict[str, Any], user: str, password: str) -> dict[str, Any]:
    try:
        smtp = _pull_smtp(printer, user or "admin", password)
    except ValueError as exc:
        raise FieldError(_plain_error(str(exc), password)) from exc
    return {
        "server": smtp.get("host"),
        "port": smtp.get("port"),
        "encryption": smtp.get("security"),
        "auth": smtp.get("auth"),
        "username": smtp.get("user"),
        "from_address": smtp.get("reply"),
        "certificate": smtp.get("certificate"),
        "password_set": bool(smtp.get("password_set")),
    }


def test_folder(host: str, path: str, username: str, password: str) -> str:
    from . import scans
    try:
        return scans.test_share(host, path, username, password)
    except ValueError as exc:
        raise FieldError(str(exc)) from exc


def certificates() -> list[dict[str, str]]:
    from .brands import kyocera_certificates
    return kyocera_certificates()


def apply_closed(profile: dict[str, Any], fields: dict[str, Any]) -> dict[str, Any]:
    profile = public_profile(profile)
    closed = _closed_settings({**(profile.get("closed") or {}), **fields})
    if closed["receive"] == "office":
        host = closed["host"]
        if not host or not office_address(host):
            raise FieldError("Enter the office TraKoRi PC address, such as 10.2.10.8.")
    if closed["recipient_policy"] in {"domain", "domain_plus"} and not closed["office_domains"].strip():
        raise FieldError("Type the office email domain, such as @smithdental.com.")
    cap = closed["outside_daily_cap"]
    if not cap.isdigit() or not 1 <= int(cap) <= 10000:
        raise FieldError("Use a daily limit from 1 to 10000.")
    profile["closed"] = closed
    return public_profile(profile)


def laptop_address(copier_ip: str = "") -> str:
    import ipaddress
    from .reach import local_endpoints

    wanted = None
    if copier_ip:
        try:
            wanted = ipaddress.IPv4Address(copier_ip)
        except ValueError:
            wanted = None
    fallback = ""
    for ip, net in local_endpoints():
        fallback = fallback or ip
        if wanted is not None and wanted in net:
            return ip
    return fallback or "127.0.0.1"


def closed_smtp(profile: dict[str, Any], db: Any, copier_ip: str = "") -> dict[str, str]:
    from .scanmode import mailbox_address
    from .scanrelay import SMTP_PASSWORD, cached
    from .scans import inbound_password

    closed = _closed_settings(profile.get("closed") if isinstance(profile.get("closed"), dict) else {})
    if closed["receive"] != "office":
        mail = cached(db)
        port = closed["port"] if closed["port"] in {"465", "587"} else "587"
        return {
            "host": "smtp.resend.com",
            "port": port,
            "security": "TLS" if port == "465" else "STARTTLS",
            "user": "resend",
            "password": str(db.setting(SMTP_PASSWORD, "") or ""),
            "auth": "SMTP",
            "reply": str(mail.get("fromAddress") or mail.get("managedAddress") or mailbox_address(db)),
        }
    host = closed["host"]
    return {
        "host": host,
        "port": closed["port"],
        "security": "none",
        "user": "trakori",
        "password": inbound_password(db),
        "auth": "SMTP",
        "reply": mailbox_address(db),
    }


def write_closed(profile: dict[str, Any], ip: str, brand: str, user: str, password: str, db: Any) -> str:
    profile = public_profile(profile)
    ip = clean_ip(ip)
    chosen = brand_name(brand)
    changes = closed_smtp(profile, db, ip)
    if not changes["host"]:
        raise FieldError("Save TraKoRi SMTP first.")
    if changes.get("user") == "resend" and not changes.get("password"):
        raise FieldError("TraKoRi Cloud did not give the Resend SMTP password yet. Check the sending address, then try again.")
    if simulate():
        return "The TraKoRi SMTP settings were written to the copier."
    if not _reachable(ip):
        raise FieldError("This computer cannot reach that copier. Check the address and the network.")
    found = detect(ip)
    brand_used = chosen or found["brand"] or str(profile.get("source", {}).get("brand") or "")
    printer = {"brand": brand_used, "model": found["model"] or brand_used, "ip_address": ip}
    if thin():
        from . import fieldlink
        answer = fieldlink.run("write_closed", {
            "printer": printer,
            "user": user or "admin",
            "password": password,
            "changes": changes,
        }, ip)
        message = str(answer.get("message") or "")
        if not message:
            raise FieldError("TraKoRi did not return the TraKoRi SMTP result.")
        return message
    return write_closed_known(printer, user, password, changes)


def write_closed_known(printer: dict[str, Any], user: str, password: str, changes: dict[str, str]) -> str:
    from . import copiersmtp
    try:
        return copiersmtp.push_smtp(printer, user or "admin", password, changes)
    except ValueError as exc:
        raise FieldError(_plain_error(str(exc), password, changes.get("password") or "")) from exc
