"""Push the office address book to a copier's one-touch destinations."""
from __future__ import annotations

import base64
import csv
import io
import ipaddress
import json
import re
import ssl
import unicodedata
import xml.etree.ElementTree as ET
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .db import DB
from .scans import unc_path


def office_address(ip: str) -> bool:
    """Copier admin passwords stay on the office network."""
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return (addr.is_private or addr.is_link_local) and not addr.is_loopback and not addr.is_unspecified


def normalize_share(host: str, path: str) -> tuple[str, str]:
    """A folder on a server or on an employee's own computer."""
    raw_host = (host or "").strip().replace("/", "\\").strip("\\")
    raw_path = (path or "").strip().replace("/", "\\")
    if raw_path.startswith("\\\\"):
        parts = [part for part in raw_path.split("\\") if part]
        if parts:
            raw_host = raw_host or parts[0]
            raw_path = "\\".join(parts[1:])
    raw_host = raw_host.strip("\\")
    raw_path = raw_path.strip("\\")
    if not raw_host:
        raise ValueError("Enter the computer name or address. It can be an employee's own PC, not only a server.")
    if not raw_path:
        raise ValueError("Enter the folder path on that computer, such as Scans or Users\\Jane\\Scans.")
    if any(char in raw_host for char in '\\/:*?"<>|') or any(char.isspace() for char in raw_host):
        raise ValueError('Use a computer name or address, without spaces or \\ / : * ? " < > |.')
    if any(char in raw_path for char in ':*?"<>|'):
        raise ValueError('The folder path cannot include : * ? " < > |.')
    return raw_host, raw_path


EMAIL_PATTERNS = ("initial_last", "first_dot_last", "initial_dot_last")


def clean_email_domain(value: str) -> str:
    """The shared ending, stored without the @."""
    text = (value or "").strip().lower()
    if text.startswith("@"):
        text = text[1:].strip()
    if not text:
        return ""
    labels = text.split(".")
    if (
        "@" in text or " " in text or "/" in text or "\\" in text
        or len(labels) < 2
        or any(
            not label or label.startswith("-") or label.endswith("-") or not re.fullmatch(r"[a-z0-9-]+", label)
            for label in labels
        )
    ):
        raise ValueError("Enter only the ending, such as trakori.com.")
    return text


def _name_piece(word: str) -> str:
    plain = unicodedata.normalize("NFKD", word or "").encode("ascii", "ignore").decode("ascii")
    plain = plain.lower().replace("'", "").replace("`", "")
    return re.sub(r"[^a-z0-9-]+", "", plain)


def local_from_name(full_name: str, pattern: str) -> str:
    """The part before @, from the first word and the last word of the name."""
    if pattern not in EMAIL_PATTERNS:
        return ""
    parts = [part for part in (full_name or "").split() if part]
    if len(parts) < 2:
        return ""
    first, last = _name_piece(parts[0]), _name_piece(parts[-1])
    if not first or not last:
        return ""
    if pattern == "initial_last":
        return first[0] + last
    if pattern == "first_dot_last":
        return f"{first}.{last}"
    return f"{first[0]}.{last}"


def finish_email(full_name: str, email: str, domain: str, pattern: str, *, from_name: bool) -> str:
    """Keep a typed address. Otherwise add the shared ending, and build the name when asked."""
    typed = (email or "").strip()
    if "@" in typed:
        return typed
    local = typed
    ending = (domain or "").strip().lstrip("@").lower()
    if not local and from_name:
        local = local_from_name(full_name, pattern)
    if local and ending:
        return f"{local}@{ending}"
    return typed


def person_fields(full_name: str, destination: str, email: str = "", host: str = "", path: str = "",
                  username: str = "", password: str = "", *, password_required: bool = True) -> dict[str, str]:
    name = " ".join((full_name or "").split())
    if not name:
        raise ValueError("Enter a name.")
    kind = (destination or "email").strip().lower()
    if kind not in ("email", "smb", "both"):
        raise ValueError("Choose email, a network folder, or both.")
    mail = ""
    share_host, share_path, account, secret = "", "", "", ""
    if kind in ("email", "both"):
        mail = (email or "").strip()
        if "@" not in mail:
            raise ValueError("Enter an email address.")
    if kind in ("smb", "both"):
        share_host, share_path = normalize_share(host, path)
        account = (username or "").strip()
        if not account:
            raise ValueError("Enter the user name for that computer.")
        secret = password or ""
        if password_required and not secret:
            raise ValueError("Enter the password for that computer.")
    return {
        "destination": kind, "full_name": name, "email": mail,
        "smb_host": share_host, "smb_path": share_path, "smb_username": account, "smb_password": secret,
    }


def network_path(contact: dict[str, Any]) -> str:
    return f"\\\\{contact.get('smb_host') or ''}\\{contact.get('smb_path') or ''}"


def address_csv(contacts: list[dict[str, Any]], host: str, username: str = "", password: str = "",
                share: str = "Scans") -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["Name", "Email", "Folder", "Host", "Username", "Password"])
    for contact in contacts:
        kind = str(contact.get("destination") or "email")
        if kind == "smb":
            writer.writerow([
                contact["full_name"],
                "",
                network_path(contact),
                contact.get("smb_host") or "",
                contact.get("smb_username") or "",
                "",
            ])
            continue
        if kind == "both":
            writer.writerow([
                contact["full_name"],
                contact.get("email") or "",
                network_path(contact),
                contact.get("smb_host") or "",
                contact.get("smb_username") or "",
                "",
            ])
            continue
        writer.writerow([
            contact["full_name"],
            contact["email"],
            unc_path(str(contact["smb_folder_name"]), host, share),
            host,
            username,
            password,
        ])
    return buffer.getvalue().encode("utf-8")


def _toshiba_accepted(text: str) -> bool:
    upper = text.upper()
    if any(token in upper for token in (
        "STATUS_FAILED", "STATUS_NG", "STATUS_AUTH_FAILED", "UNAUTHORIZED", "MODULE_ERROR", "AUTH_FAILED",
    )):
        return False
    return "STATUS_OK" in upper


def push(printer: dict[str, Any], contacts: list[dict[str, Any]], host: str,
         user: str, password: str, scan_user: str = "", scan_password: str = "", share: str = "Scans") -> str:
    if not contacts:
        raise ValueError("Add a person before sending the address book.")
    ip = str(printer.get("ip_address") or "")
    if not office_address(ip):
        raise ValueError("That copier address is outside the office network.")
    if _speaks_lexmark(printer):
        return _push_lexmark(ip, contacts, user, password)
    if _print_only(printer):
        model = str(printer.get("model") or "This printer").strip()
        raise ValueError(f"{model} has no address book. It can print, and it cannot keep scan contacts.")
    from .copierbook import family, push_people
    message = push_people(printer, contacts, user, password)
    if any(_is_smb(contact) for contact in contacts) and family(printer) not in {"kyocera", "canon", "ricoh", "hp", "xerox"}:
        message += " A network folder is sent only to a Kyocera, a Canon, a Ricoh, an HP, or a Lexmark."
    return message


def sync_all(db: DB, host: str, printer_ids: list[str] | None = None,
             contact_ids: list[str] | None = None, user: str | None = None,
             password: str | None = None, one_touch: bool = False,
             start_key: str = "") -> list[dict[str, str]]:
    from .scans import account_name, account_password, share_name
    contacts = db.contacts()
    if contact_ids is not None:
        wanted = {str(item) for item in contact_ids if str(item).strip()}
        contacts = [contact for contact in contacts if str(contact["id"]) in wanted]
        if not contacts:
            return [{"name": "Copier", "message": "Choose who to send."}]
    if user is None:
        user = ""
    if password is None:
        password = ""
    printers = db.printers()
    if printer_ids and printer_ids != ["all"]:
        chosen = {item for item in printer_ids if item}
        printers = [printer for printer in printers if printer["id"] in chosen]
        if not printers:
            return [{"name": "Copier", "message": "Choose a copier on this host."}]
    results = []
    sent = False
    typed_key = str(start_key or "").strip()
    for printer in printers:
        label = f"{printer['brand']} {printer['model']}".strip()
        row = dict(printer)
        row["one_touch"] = 1 if one_touch else 0
        if typed_key:
            row["one_touch_start_key"] = typed_key
            if typed_key.isdigit():
                db.set_one_touch_start(str(printer["id"]), typed_key)
        try:
            message = push(
                row, contacts, host, user, password,
                account_name(db), account_password(db), share_name(db),
            )
            if message.startswith("Sent"):
                sent = True
        except (ValueError, OSError) as exc:
            message = str(exc)
        results.append({"name": label, "message": message})
        db.log(f"Address book: {label}: {message}", level="info" if message.startswith("Sent") else "error")
    db.mark_contacts_synced(sent)
    return results


def import_directory(db: DB, server: str, user: str, password: str, base: str) -> int:
    try:
        import ldap3
    except ImportError as exc:
        raise ValueError("Directory import needs the ldap3 package on this host.") from exc
    connection = ldap3.Connection(ldap3.Server(server, connect_timeout=8), user=user, password=password, auto_bind=True)
    try:
        connection.search(base, "(&(objectClass=user)(mail=*))", attributes=["displayName", "mail", "cn"])
        added = 0
        from .scans import ensure_person_folder, unique_folder
        for entry in connection.entries:
            mail = str(entry.mail)
            name = str(entry.displayName or entry.cn or mail)
            if not mail or db.contact_by_email(mail):
                continue
            folder = unique_folder(db, name)
            db.add_contact(name, mail, folder, None)
            ensure_person_folder(folder)
            added += 1
        return added
    finally:
        connection.unbind()


def _speaks_lexmark(printer: dict[str, Any]) -> bool:
    text = f"{printer.get('brand') or ''} {printer.get('model') or ''}".lower()
    return "lexmark" in text


def _speaks_toshiba(printer: dict[str, Any]) -> bool:
    text = f"{printer.get('brand') or ''} {printer.get('model') or ''}".lower()
    return "toshiba" in text or "e-studio" in text


def _print_only(printer: dict[str, Any]) -> bool:
    model = str(printer.get("model") or "").lower().replace(" ", "")
    if "m253" in model or "m254" in model:
        return True
    return "hl-l" in model and "mfc" not in model


def _device_url(ip: str, path: str, scheme: str = "http") -> str:
    return f"{scheme}://{ip}{path}"


def _is_smb(contact: dict[str, Any]) -> bool:
    return str(contact.get("destination") or "") in {"smb", "both"}


def _has_email(contact: dict[str, Any]) -> bool:
    return str(contact.get("destination") or "email") in {"email", "both"}


def _push_lexmark(ip: str, contacts: list[dict[str, Any]], user: str, password: str) -> str:
    session_id, session_key, scheme = _lexmark_login(ip, user, password)
    headers = _session_headers(session_id, session_key)
    known = _lexmark_email_rows(ip, scheme, headers)
    folders = _lexmark_shortcut_rows(ip, scheme, headers) if any(_is_smb(contact) for contact in contacts) else []
    for contact in contacts:
        if _is_smb(contact):
            _lexmark_save_folder(ip, contact, scheme, headers, folders)
        if not _has_email(contact):
            continue
        email = str(contact.get("email") or "").strip().lower()
        existing = known.get(email)
        edit_id = _row_id(existing) if existing else ""
        if existing and not edit_id:
            continue
        _lexmark_save(ip, contact, scheme, headers, edit_id or "new")
    found = _lexmark_emails(ip, scheme, headers)
    found_folders = {
        _shortcut_name(row).lower()
        for row in (_lexmark_shortcut_rows(ip, scheme, headers) if any(_is_smb(contact) for contact in contacts) else [])
    }
    missing = []
    for contact in contacts:
        name = str(contact.get("full_name") or "A person").strip() or "A person"
        missed = False
        if _is_smb(contact) and name.lower() not in found_folders:
            missed = True
        if _has_email(contact):
            email = str(contact.get("email") or "").strip().lower()
            if not email or email not in found:
                missed = True
        if missed:
            missing.append(name)
    if missing:
        listed = ", ".join(missing)
        raise ValueError(f"The copier did not list {listed} in its address book.")
    count = len(contacts)
    noun = "person" if count == 1 else "people"
    return f"Sent {count} {noun} to the Lexmark address book."


def _lexmark_login(ip: str, user: str, password: str) -> tuple[str, str, str]:
    payload = json.dumps({
        "authtype": 0,
        "authId": -1,
        "creds": {"username": user, "password": password},
    })
    last = "The copier did not accept the sign-in."
    for scheme in ("http", "https"):
        try:
            status, body = _form_post(
                _device_url(ip, "/webglue/session/create", scheme),
                {"data": payload},
            )
        except OSError as exc:
            last = str(exc) or last
            continue
        if status >= 400:
            raise ValueError("The copier refused the sign-in.")
        try:
            data = json.loads(body.decode("utf-8", "replace"))
        except json.JSONDecodeError as exc:
            raise ValueError("The copier did not accept the sign-in.") from exc
        if str(data.get("status")) != "0":
            message = str(data.get("error") or "").strip()
            if not message or (password and password in message):
                message = "The copier refused that admin user or password."
            raise ValueError(message)
        session_id = str(data.get("sessionId") or "")
        session_key = str(data.get("sessionKey") or "")
        if not session_id or not session_key:
            raise ValueError("The copier signed in without a session.")
        return session_id, session_key, scheme
    raise OSError(last)


def _session_headers(session_id: str, session_key: str) -> dict[str, str]:
    return {
        "X-Csrf-Token": session_key,
        "X-Requested-With": "XMLHttpRequest",
        "Accept": "application/json, text/javascript, */*; q=0.01",
        "Cookie": f"sessionId={session_id}; sessionKey={session_key}",
    }


def _lexmark_save(ip: str, contact: dict[str, Any], scheme: str, headers: dict[str, str],
                  table_edit_id: str = "new") -> None:
    name = " ".join(str(contact.get("full_name") or "").split()) or "that person"
    parts = name.split(" ", 1)
    fields = {
        "FirstName": parts[0] if parts else "",
        "LastName": parts[1] if len(parts) > 1 else "",
        "ContactEmail": str(contact.get("email") or "").strip(),
    }
    _lexmark_commit(ip, scheme, headers, "EditContactContainer", table_edit_id, fields, name, creating=table_edit_id == "new")


_FOLDER_PAGE = "ShortcutsManagement/ShortcutList/EditShortcutNetworkFolder"


def _lexmark_save_folder(ip: str, contact: dict[str, Any], scheme: str, headers: dict[str, str],
                         existing: list[dict[str, Any]]) -> None:
    name = " ".join(str(contact.get("full_name") or "").split()) or "that person"
    query = urllib.parse.urlencode({"c": _FOLDER_PAGE, "tableEditId": "new"})
    status, body = _form_get(_device_url(ip, f"/webglue/content?{query}", scheme), headers)
    if status >= 400:
        raise ValueError("The copier did not show a network folder form.")
    data = _json_object(body, "The copier did not show a network folder form.")
    container, roles = _network_form(str(data.get("html") or ""))
    for role in ("name", "host", "path"):
        if role not in roles:
            raise ValueError("The copier did not show a network folder form.")
    username = str(contact.get("smb_username") or "")
    secret = str(contact.get("smb_password") or "")
    if username and "user" not in roles:
        raise ValueError("The copier did not show a user name for the network folder.")
    if secret and "password" not in roles:
        raise ValueError("The copier did not show a password for the network folder.")
    fields = {
        roles["name"]: name,
        roles["host"]: str(contact.get("smb_host") or ""),
        roles["path"]: str(contact.get("smb_path") or ""),
    }
    if "user" in roles:
        fields[roles["user"]] = username
    if secret and "password" in roles:
        fields[roles["password"]] = secret
    match = next((row for row in existing if _shortcut_name(row).lower() == name.lower()), None)
    edit_id = _row_id(match) or "new"
    _lexmark_commit(ip, scheme, headers, container, edit_id, fields, name, creating=edit_id == "new")


def _network_form(html: str) -> tuple[str, dict[str, str]]:
    panel = re.search(r'panel-data-node="([^"]+)"', html)
    container = panel.group(1) if panel else "EditShortcutNetworkFolder"
    roles: dict[str, str] = {}
    for node, label in _form_nodes(html):
        role = _folder_role(label, node)
        if role and role not in roles:
            roles[role] = node
    return container, roles


def _form_nodes(html: str) -> list[tuple[str, str]]:
    found = []
    for match in re.finditer(r'(?<![\w-])data-node="([^"]+)"([\s\S]{0,800}?)class="translated"[^>]*>([^<]*)', html):
        found.append((match.group(1), match.group(3)))
    return found


def _folder_role(label: str, node: str) -> str:
    text = f"{label} {node}".lower()
    if "password" in text or "secret" in text:
        return "password"
    if "user" in text or "login" in text:
        return "user"
    if any(word in text for word in ("path", "share", "directory")) and not any(
            word in text for word in ("address", "server", "host")):
        return "path"
    if any(word in text for word in ("address", "server", "host", "location")):
        return "host"
    if "name" in text:
        return "name"
    return ""


def _lexmark_commit(ip: str, scheme: str, headers: dict[str, str], container: str, table_edit_id: str,
                    fields: dict[str, str], name: str, *, creating: bool) -> None:
    status, body = _form_post(
        _device_url(ip, "/webglue/content", scheme),
        {"c": container, "tableEditId": table_edit_id, "data": json.dumps(fields)},
        headers,
    )
    if status >= 400:
        raise ValueError(f"The copier answered HTTP {status} and did not store {name}.")
    data = _json_object(body, f"The copier did not confirm that {name} was stored.")
    report = data.get("RC")
    if not isinstance(report, dict) or str(report.get("status")) != "0":
        raise ValueError(f"The copier did not store {name}.")
    error = _blank_error(report.get("error"))
    if error:
        raise ValueError(error)
    if not creating:
        return
    edit_id = (data.get("QueryParams") or {}).get("tableEditId") if isinstance(data.get("QueryParams"), dict) else None
    try:
        created = int(edit_id)
    except (TypeError, ValueError):
        created = 0
    if created <= 0:
        raise ValueError(f"The copier did not store {name}.")


def pull(printer: dict[str, Any], db: DB, user: str, password: str) -> str:
    """Copy the copier's address book into TraKoRi."""
    ip = str(printer.get("ip_address") or "")
    if not office_address(ip):
        raise ValueError("That copier address is outside the office network.")
    if _print_only(printer):
        model = str(printer.get("model") or "This printer").strip()
        raise ValueError(f"{model} has no address book. It can print, and it cannot keep scan contacts.")
    if _speaks_toshiba(printer):
        message = _pull_toshiba(ip, db, user, password)
        db.log(f"Address book pull: {message}")
        return message
    if not _speaks_lexmark(printer):
        from .copierbook import label as book_label, pull_people
        message = _remember_rows(db, pull_people(printer, user, password), book_label(printer))
        db.log(f"Address book pull: {message}")
        return message
    message = _pull_lexmark(ip, db, user, password)
    db.log(f"Address book pull: {message}")
    return message


def _take_email(db: DB, name: str, email: str) -> str:
    """Add an email, or attach it to the one folder-only person with this name."""
    from .scans import ensure_person_folder, unique_folder
    if db.contact_by_email(email):
        return "already"
    named = [row for row in db.contacts_named(name) if " ".join(str(row.get("full_name") or "").split()).lower() == " ".join(name.split()).lower()]
    folders = [row for row in named if str(row.get("destination") or "") == "smb"]
    if len(named) == 1 and len(folders) == 1:
        row = folders[0]
        db.update_contact(
            int(row["id"]), str(row["full_name"]), email, row.get("pin_code"),
            destination="both",
            smb_host=str(row.get("smb_host") or ""),
            smb_path=str(row.get("smb_path") or ""),
            smb_username=str(row.get("smb_username") or ""),
            smb_password=str(row.get("smb_password") or ""),
        )
        ensure_person_folder(str(row["smb_folder_name"]))
        return "joined"
    folder = unique_folder(db, name)
    db.add_contact(name, email, folder, None)
    ensure_person_folder(folder)
    return "added"


def _take_folder(db: DB, name: str, host: str, path: str, user: str, password: str = "") -> str:
    """Add a network folder, or attach it to the one email-only person with this name."""
    from .copierbook import folder_secret
    secret = folder_secret(password)
    existing = next((contact for contact in db.contacts() if _same_folder(contact, host, path)), None)
    if existing is not None:
        have_user = str(existing.get("smb_username") or "")
        stored_secret = str(existing.get("smb_password") or "")
        have_secret = folder_secret(stored_secret)
        next_user = have_user or user
        next_secret = have_secret or secret
        if next_user != have_user or next_secret != stored_secret:
            db.update_contact(
                int(existing["id"]), str(existing["full_name"]), str(existing.get("email") or ""),
                existing.get("pin_code"), destination=str(existing.get("destination") or "smb"),
                smb_host=str(existing.get("smb_host") or host), smb_path=str(existing.get("smb_path") or path),
                smb_username=next_user, smb_password=next_secret,
            )
        return "already"
    named = [row for row in db.contacts_named(name) if " ".join(str(row.get("full_name") or "").split()).lower() == " ".join(name.split()).lower()]
    emails = [
        row for row in named
        if str(row.get("destination") or "email") == "email" and "@" in str(row.get("email") or "")
    ]
    if len(named) == 1 and len(emails) == 1:
        row = emails[0]
        db.update_contact(
            int(row["id"]), str(row["full_name"]), str(row.get("email") or ""), row.get("pin_code"),
            destination="both", smb_host=host, smb_path=path, smb_username=user,
            smb_password=folder_secret(str(row.get("smb_password") or "")) or secret,
        )
        return "joined"
    from .scans import unique_folder
    folder = unique_folder(db, name)
    db.add_contact(name, "", folder, None, "smb", host, path, user, secret)
    return "added"


def _remember_rows(db: DB, rows: list[dict[str, str]], name: str) -> str:
    added = 0
    already = 0
    joined = 0
    no_email = 0
    seen: set[str] = set()
    for row in rows:
        email = str(row.get("email") or "").strip()
        person = str(row.get("name") or "").strip() or (email.split("@", 1)[0] if "@" in email else "")
        host = str(row.get("smb_host") or "").strip()
        path = str(row.get("smb_path") or "").strip()
        kept_mail = False
        if "@" in email:
            key = email.lower()
            if key not in seen:
                seen.add(key)
                outcome = _take_email(db, person or email.split("@", 1)[0], email)
                if outcome == "already":
                    already += 1
                elif outcome == "joined":
                    joined += 1
                else:
                    added += 1
            kept_mail = True
        if host and path and person:
            outcome = _take_folder(
                db, person, host, path, str(row.get("smb_username") or ""), str(row.get("smb_password") or ""),
            )
            if outcome == "already":
                already += 1
            elif outcome == "joined":
                joined += 1
            else:
                added += 1
            kept_mail = True
        if not kept_mail and person:
            no_email += 1
    return _pull_message(added, already, no_email, name, joined)


def _pull_lexmark(ip: str, db: DB, user: str, password: str) -> str:
    session_id, session_key, scheme = _lexmark_login(ip, user, password)
    headers = _session_headers(session_id, session_key)
    rows = _lexmark_rows(ip, scheme, headers)
    added = 0
    already = 0
    joined = 0
    no_email = 0
    seen: set[str] = set()
    for row in rows:
        email = str(row.get("email") or row.get("primaryEmail") or "").strip()
        if "@" not in email:
            no_email += 1
            continue
        key = email.lower()
        if key in seen:
            continue
        seen.add(key)
        first = str(row.get("firstname") or "").strip()
        last = str(row.get("lastname") or "").strip()
        name = " ".join(part for part in (first, last) if part) or email.split("@", 1)[0]
        outcome = _take_email(db, name, email)
        if outcome == "already":
            already += 1
        elif outcome == "joined":
            joined += 1
        else:
            added += 1
    for row in _lexmark_shortcut_rows(ip, scheme, headers):
        share_name = _shortcut_name(row)
        share_host, share_path, share_user = _shortcut_place(row)
        if not share_name or not share_host or not share_path:
            continue
        outcome = _take_folder(db, share_name, share_host, share_path, share_user, _shortcut_password(row))
        if outcome == "already":
            already += 1
        elif outcome == "joined":
            joined += 1
        else:
            added += 1
    return _pull_message(added, already, no_email, joined=joined)


def _pull_message(added: int, already: int, no_email: int, name: str = "Lexmark", joined: int = 0) -> str:
    if added == 0 and already == 0 and no_email == 0 and joined == 0:
        return "The copier address book is empty."
    parts: list[str] = []
    if added:
        noun = "person" if added == 1 else "people"
        parts.append(f"Pulled {added} {noun} from the {name} address book.")
    elif already and not joined:
        parts.append(f"The {name} address book is already in TraKoRi.")
    elif not joined:
        parts.append(f"The {name} address book has no email addresses to bring over.")
    if added and already:
        verb = "was" if already == 1 else "were"
        parts.append(f"{already} {verb} already here.")
    if joined:
        noun = "person" if joined == 1 else "people"
        parts.append(f"Added the other destination to {joined} {noun} already here.")
    if no_email:
        noun = "person" if no_email == 1 else "people"
        verb = "has" if no_email == 1 else "have"
        parts.append(f"{no_email} {noun} on the copier {verb} no email, so they stayed there.")
    return " ".join(parts)


def _pull_toshiba(ip: str, db: DB, user: str, password: str) -> str:
    added = 0
    already = 0
    joined = 0
    no_email = 0
    seen: set[str] = set()
    for row in _toshiba_rows(ip, user, password):
        email = str(row.get("email") or "").strip()
        if "@" not in email:
            no_email += 1
            continue
        key = email.lower()
        if key in seen:
            continue
        seen.add(key)
        name = str(row.get("name") or "").strip() or email.split("@", 1)[0]
        outcome = _take_email(db, name, email)
        if outcome == "already":
            already += 1
        elif outcome == "joined":
            joined += 1
        else:
            added += 1
    return _pull_message(added, already, no_email, "Toshiba", joined)


def _toshiba_query(page: int) -> str:
    return (
        "<DeviceInformationModel><CommandLib><SearchContact><AddressBook><View><ContactList>"
        "<sortType>NUMERIC</sortType><sortOrder>ASCENDNG</sortOrder><sortKey>ORDERBY_ID</sortKey>"
        f"<curPage>{page}</curPage><pageSize>100</pageSize><client>CONTACTLIST</client>"
        "<listType/><groupId/><locale>en_US</locale>"
        "</ContactList></View></AddressBook></SearchContact></CommandLib></DeviceInformationModel>"
    )


def _xml_escape(value: str) -> str:
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _toshiba_session(ip: str, user: str, password: str) -> tuple[Any, str]:
    """Open TopAccess. A user and password are sent only when both were provided."""
    import http.cookiejar
    account = str(user or "").strip()
    secret = str(password or "")
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    try:
        opener.open(_device_url(ip, "/"), timeout=15).read(500)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ValueError("The Toshiba did not answer.") from exc
    session = next((cookie.value for cookie in jar if cookie.name == "Session"), "")
    if not session:
        raise ValueError("The Toshiba did not start a session.")
    if not account or not secret.strip():
        return opener, session
    body = (
        "<DeviceInformationModel><SetValue><Authentication><UserCredential>"
        f"<userName>{_xml_escape(account)}</userName>"
        f"<passwd>{_xml_escape(secret)}</passwd>"
        "<domainName/><applicationType>TOP_ACCESS</applicationType>"
        "</UserCredential></Authentication></SetValue></DeviceInformationModel>"
    )
    request = urllib.request.Request(
        _device_url(ip, "/contentwebserver"),
        data=body.encode(),
        method="POST",
        headers={"Content-Type": "text/plain; charset=utf-8", "csrfpId": session},
    )
    try:
        with opener.open(request, timeout=20) as response:
            reply = response.read(200_000)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ValueError("The Toshiba did not answer.") from exc
    if not _toshiba_accepted(reply.decode("utf-8", "replace")):
        raise ValueError(_toshiba_refusal(reply.decode("utf-8", "replace")))
    return opener, session


def _toshiba_refusal(text: str) -> str:
    upper = text.upper()
    if "MODULE_ERROR" in upper:
        return "The Toshiba did not understand that sign-in. Nothing was read or sent."
    if any(token in upper for token in (
        "STATUS_FAILED", "STATUS_NG", "STATUS_AUTH_FAILED", "UNAUTHORIZED", "AUTH_FAILED",
    )):
        return "The copier refused that admin user or password."
    return "The copier did not accept the sign-in."


def _toshiba_rows(ip: str, user: str = "", password: str = "") -> list[dict[str, str]]:
    opener, session = _toshiba_session(ip, user, password)
    found: list[dict[str, str]] = []
    page = 1
    while page <= 50:
        request = urllib.request.Request(
            _device_url(ip, "/contentwebserver"),
            data=_toshiba_query(page).encode(),
            method="POST",
            headers={"Content-Type": "text/plain; charset=utf-8", "csrfpId": session},
        )
        try:
            with opener.open(request, timeout=20) as response:
                body = response.read(2_000_000)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ValueError("The Toshiba did not show its address book.") from exc
        rows, max_page = _toshiba_parse(body)
        found.extend(rows)
        if page >= max_page:
            return found
        page += 1
    return found


def _toshiba_parse(body: bytes) -> tuple[list[dict[str, str]], int]:
    text = body.decode("utf-8", "replace")
    if "MODULE_ERROR" in text or "SendRequest failed" in text:
        raise ValueError("The Toshiba did not show its address book.")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ValueError("The Toshiba did not show its address book.") from exc
    rows: list[dict[str, str]] = []
    for contact in root.iter("Contact"):
        full = _xml_text(contact, "fullName")
        first = _xml_text(contact, "firstName")
        last = _xml_text(contact, "lastName")
        name = full or " ".join(part for part in (first, last) if part)
        rows.append({"name": name, "email": _xml_text(contact, "eMailAddress")})
    max_page = 1
    for node in root.iter("maxPage"):
        try:
            max_page = max(1, int((node.text or "1").strip()))
        except ValueError:
            max_page = 1
    return rows, max_page


def _xml_text(node: ET.Element, tag: str) -> str:
    found = node.find(f".//{tag}")
    return (found.text or "").strip() if found is not None else ""


def _toshiba_posts(ip: str, bodies: list[str], failure: str, *, user: str = "", password: str = "") -> list[bytes]:
    """Sign in, then post each XML body on that same TopAccess session."""
    opener, session = _toshiba_session(ip, user, password)
    found: list[bytes] = []
    for body in bodies:
        request = urllib.request.Request(
            _device_url(ip, "/contentwebserver"),
            data=body.encode(),
            method="POST",
            headers={"Content-Type": "text/plain; charset=utf-8", "csrfpId": session},
        )
        try:
            with opener.open(request, timeout=20) as response:
                payload = response.read(2_000_000)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ValueError(failure) from exc
        text = payload.decode("utf-8", "replace")
        if "MODULE_ERROR" in text or "SendRequest failed" in text or "UNAUTHORIZED" in text:
            raise ValueError(failure)
        found.append(payload)
    return found


def _lexmark_rows(ip: str, scheme: str, headers: dict[str, str]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    offset = 0
    while True:
        query = urllib.parse.urlencode({
            "c": "ContactList",
            "offset": str(offset),
            "length": "100",
            "search": "",
            "sortField": "lastname",
            "reverse": "false",
            "type": "None",
        })
        status, body = _form_get(_device_url(ip, f"/webglue/content?{query}", scheme), headers)
        if status >= 400:
            raise ValueError("The copier did not show its address book.")
        data = _json_object(body, "The copier did not show its address book.")
        book = ((data.get("nodes") or {}).get("settings") or {}).get("CONTACT_LIST") or {}
        rows = book.get("data") if isinstance(book, dict) else None
        if not isinstance(rows, list):
            raise ValueError("The copier did not show its address book.")
        found.extend(row for row in rows if isinstance(row, dict))
        try:
            total = int(book.get("total") or len(rows))
        except (TypeError, ValueError):
            total = len(rows)
        offset += len(rows)
        if not rows or offset >= total:
            return found


def _lexmark_email_rows(ip: str, scheme: str, headers: dict[str, str]) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for row in _lexmark_rows(ip, scheme, headers):
        for key in ("email", "primaryEmail"):
            value = str(row.get(key) or "").strip().lower()
            if value and value not in found:
                found[value] = row
    return found


def _lexmark_emails(ip: str, scheme: str, headers: dict[str, str]) -> set[str]:
    return set(_lexmark_email_rows(ip, scheme, headers))


def _lexmark_shortcut_rows(ip: str, scheme: str, headers: dict[str, str]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    offset = 0
    while True:
        query = urllib.parse.urlencode({
            "c": "ShortcutList",
            "offset": str(offset),
            "length": "100",
            "search": "",
            "sortField": "name",
            "reverse": "false",
            "type": "NetworkFolder",
        })
        try:
            status, body = _form_get(_device_url(ip, f"/webglue/content?{query}", scheme), headers)
        except OSError:
            return found
        if status == 404:
            return found
        if status >= 400:
            return found
        try:
            data = _json_object(body, "")
        except ValueError:
            return found
        settings = (data.get("nodes") or {}).get("settings") or {}
        book = {}
        if isinstance(settings, dict):
            book = settings.get("SHORTCUT_LIST") or settings.get("NETWORK_FOLDER_SHORTCUTS") or {}
        rows = book.get("data") if isinstance(book, dict) else None
        if not isinstance(rows, list):
            return found
        found.extend(row for row in rows if isinstance(row, dict))
        try:
            total = int(book.get("total") or len(rows))
        except (TypeError, ValueError):
            total = len(rows)
        offset += len(rows)
        if not rows or offset >= total:
            return found


def _shortcut_name(row: dict[str, Any]) -> str:
    for key in ("name", "shortcutName", "shortcutname", "displayName"):
        value = str(row.get(key) or "").strip()
        if value:
            return value
    return ""


def _shortcut_place(row: dict[str, Any]) -> tuple[str, str, str]:
    host = _row_text(row, ("address", "host", "server", "hostname", "serverAddress", "location"))
    path = _row_text(row, ("path", "share", "sharePath", "folder", "directory", "networkPath"))
    username = _row_text(row, ("username", "user", "login", "userName"))
    if host.startswith("\\\\") or path.startswith("\\\\"):
        try:
            host, path = normalize_share(host, path)
        except ValueError:
            return "", "", username
    return host, path, username


def _shortcut_password(row: dict[str, Any]) -> str:
    from .copierbook import kept_password
    return kept_password(_row_text(row, ("password", "secret", "smbPassword", "folderPassword")))


def _same_folder(contact: dict[str, Any], host: str, path: str) -> bool:
    return (str(contact.get("destination") or "") in {"smb", "both"}
            and str(contact.get("smb_host") or "").lower() == host.lower()
            and str(contact.get("smb_path") or "").lower() == path.lower())


def _row_text(row: dict[str, Any], keys: tuple[str, ...]) -> str:
    for key in keys:
        value = str(row.get(key) or "").strip()
        if value:
            return value
    return ""


def _row_id(row: dict[str, Any] | None) -> str:
    if not isinstance(row, dict):
        return ""
    for key in ("id", "shortcutId", "shortcutid"):
        value = row.get(key)
        if value in (None, ""):
            continue
        try:
            number = int(value)
        except (TypeError, ValueError):
            continue
        if number > 0:
            return str(number)
    return ""


def _blank_error(error: Any) -> str:
    if isinstance(error, list):
        return " ".join(str(item).strip() for item in error if str(item).strip())
    return str(error or "").strip()


def _json_object(body: bytes, failure: str) -> dict[str, Any]:
    text = body.decode("utf-8", "replace")
    lowered = text.lower()
    if 'type="password"' in lowered or "type='password'" in lowered or "loginpassword" in lowered:
        raise ValueError("The copier showed a sign-in page. The names were not stored.")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(failure) from exc
    if not isinstance(data, dict):
        raise ValueError(failure)
    return data


def _form_get(url: str, headers: dict[str, str] | None = None) -> tuple[int, bytes]:
    return _open(urllib.request.Request(url, method="GET"), headers)


def _form_post(url: str, fields: dict[str, str], headers: dict[str, str] | None = None) -> tuple[int, bytes]:
    request = urllib.request.Request(
        url,
        data=urllib.parse.urlencode(fields).encode(),
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded; charset=utf-8"},
    )
    return _open(request, headers)


def _open(request: urllib.request.Request, headers: dict[str, str] | None) -> tuple[int, bytes]:
    for key, value in (headers or {}).items():
        request.add_header(key, value)
    from .copierbook import pinned_context
    context = pinned_context() if request.full_url.startswith("https://") else None
    try:
        with urllib.request.urlopen(request, timeout=20, context=context) as response:
            return response.status, response.read(2_000_000)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(2_000_000)


def _import_path(brand: str) -> str:
    if "ricoh" in brand:
        return "/web/entry/en/address/adrsSetUser.cgi"
    if "canon" in brand:
        return "/sendsupport_login.html"
    if brand == "hp":
        return "/hp/device/AddressBook/Contacts"
    if "kyocera" in brand:
        return "/form/d_addr_book"
    if "xerox" in brand:
        return "/addressbook/import"
    if "konica" in brand or "minolta" in brand:
        return "/wcd/addressbook.csv"
    return ""


def _post(scheme: str, ip: str, path: str, payload: bytes, user: str, password: str) -> tuple[int, bytes]:
    boundary = "trakori-address"
    body = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="address-book.csv"\r\n'
        "Content-Type: text/csv\r\n\r\n"
    ).encode() + payload + f"\r\n--{boundary}--\r\n".encode()
    request = urllib.request.Request(
        f"{scheme}://{ip}{path}",
        data=body,
        method="POST",
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    token = base64.b64encode(f"{user}:{password}".encode()).decode()
    request.add_header("Authorization", f"Basic {token}")
    from .copierbook import pinned_context
    context = pinned_context(ip) if scheme == "https" else None
    try:
        with urllib.request.urlopen(request, timeout=8, context=context) as response:
            return response.status, response.read(8000)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(8000)


def _deliver(ip: str, path: str, payload: bytes, user: str, password: str) -> tuple[str, int, bytes]:
    last = "The copier did not answer."
    for scheme in ("https", "http"):
        try:
            status, body = _post(scheme, ip, path, payload, user, password)
            return scheme, status, body
        except OSError as exc:
            last = str(exc) or last
    raise OSError(last)
