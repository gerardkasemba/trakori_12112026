"""Address book and SMTP for copiers other than the Lexmark and Toshiba paths.

Each family is read through the management page that brand publishes: a CSV or XML
export, Command Center, OpenAPI, or the embedded web form. A real SMTP or folder
password that the copier returns is kept. A blank box or a mask of dots is not.
"""
from __future__ import annotations

import ast
import base64
import csv
import hashlib
import hmac
import html
import http.cookiejar
import io
import json
import re
import secrets
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any, Callable

_FAMILIES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("toshiba", ("toshiba", "e-studio", "estudio")),
    ("ricoh", ("ricoh", "savin", "lanier", "aficio", "gestetner", "nashuatec", "rex-rotary", "rex rotary", "infotec")),
    ("canon", ("canon", "imagerunner", "imagepress")),
    ("kyocera", ("kyocera", "ecosys", "taskalfa", "copystar", "utax", "triumph-adler", "triumph adler")),
    ("xerox", ("xerox", "altalink", "versalink", "fujifilm", "fuji xerox", "fuji-xerox", "apeos")),
    ("konica", ("konica", "minolta", "bizhub")),
    ("hp", ("hp ", "hp,", "hewlett", "laserjet", "hp laser", "color laserjet")),
    ("brother", ("brother",)),
    ("sharp", ("sharp", "mx-")),
)

_LABELS = {
    "toshiba": "Toshiba",
    "ricoh": "Ricoh",
    "canon": "Canon",
    "kyocera": "Kyocera",
    "xerox": "Xerox",
    "konica": "Konica Minolta",
    "hp": "HP",
    "brother": "Brother",
    "sharp": "Sharp",
}

_BOOKS = {
    "ricoh": (
        "/web/entry/en/address/adrsList.cgi",
        "/web/entry/en/address/adrsGetUser.cgi",
        "/web/guest/en/address/adrsList.cgi",
        "/web/guest/en/address/adrsGetUser.cgi",
    ),
    "canon": ("/rps/asublist.cgi?CorePGTAG=24&AMOD=0", "/rps/asublist.cgi", "/address"),
    "xerox": ("/addressbook", "/stat/addressbook", "/properties/addressBook"),
    "hp": ("/hp/device/AddressBook/Index", "/hp/device/AddressBook"),
    "kyocera": ("/form/d_addr_book", "/startwlm/AddressBook.htm"),
    "konica": ("/wcd/addressbook.csv", "/wcd/addressbook"),
    "brother": ("/address/address.html", "/general/address.html"),
    "sharp": ("/addressbook.csv", "/addressbook"),
    "other": ("/addressbook", "/addressbook.csv", "/address"),
}

_SMTP_PAGES = {
    "ricoh": (
        "/web/entry/en/websys/deliMail/mailConfGet.cgi",
        "/web/guest/en/websys/deliMail/mailConfGet.cgi",
        "/web/entry/en/config/getSmtp.cgi",
        "/rws/config/email",
    ),
    "canon": (
        "/rps/cdcommail.cgi?Flag=Init_Data&PageFlag=c_srml.tpl&FuncTypeFlag=IFAXMAIL_Page",
        "/rps/cdcommail.cgi",
    ),
    "xerox": ("/properties/protocols/smtp", "/stat/smtp"),
    "hp": ("/hp/device/BasicSend/Index", "/hp/device/QuickSetsEmail/Index"),
    "kyocera": ("/startwlm/Hme_Email.htm", "/ws/km-wsdl/setting/smtp"),
    "konica": ("/wcd/system_email.xml", "/wcd/email"),
    "brother": ("/net/net/smtp.html", "/general/smtp.html"),
    "sharp": ("/smtp.html", "/email/smtp"),
    "other": ("/smtp", "/email", "/config/smtp"),
}

_LOGIN = {
    "ricoh": ("/web/guest/en/websys/webArch/login.cgi", ("userid", "password")),
    "canon": ("/login", ("user", "password")),
    "xerox": ("/login", ("username", "password")),
    "hp": ("/hp/device/SignIn/Index", ("agentId", "Password")),
    "kyocera": ("/startwlm/login.cgi", ("user", "password")),
    "konica": ("/wcd/login.cgi", ("username", "password")),
    "brother": ("/general/status.html", ("username", "password")),
    "sharp": ("/login.html", ("username", "password")),
    "other": ("/", ("username", "password")),
}

_NAME_KEYS = ("display name", "displayname", "full name", "fullname", "name", "common name", "cn")
_EMAIL_KEYS = ("email address", "e-mail address", "emailaddress", "mail address", "mailaddress", "email", "e-mail", "mail")


def family(printer: dict[str, Any]) -> str:
    text = f" {printer.get('brand') or ''} {printer.get('model') or ''} ".lower()
    for name, tokens in _FAMILIES:
        if any(token in text for token in tokens):
            return name
    return "other"


def label(printer: dict[str, Any]) -> str:
    kind = family(printer)
    if kind in _LABELS:
        return _LABELS[kind]
    brand = str(printer.get("brand") or "").strip()
    if brand and brand.lower() != "universal":
        return brand
    return "copier"


def pull_people(printer: dict[str, Any], user: str, password: str) -> list[dict[str, str]]:
    kind = family(printer)
    ip = str(printer.get("ip_address") or "")
    if kind == "toshiba":
        from .copiersync import _toshiba_rows
        return _toshiba_rows(ip, user, password)
    if kind == "ricoh":
        return _ricoh_web_people(ip, user, password)
    if kind == "canon":
        return _canon_people(ip, user, password)
    if kind == "hp":
        return _hp_web_people(ip, user, password)
    if kind == "kyocera":
        try:
            listed = _kyocera_people(ip, user, password)
        except ValueError:
            listed = []
        if listed:
            return listed
        return _kyocera_web_people(ip, user, password)
    if kind == "konica":
        try:
            return _konica_people(ip, user, password)
        except ValueError:
            pass
    if kind == "xerox":
        return _xerox_people(ip)
    pages = _pages(ip, user, password, _BOOKS.get(kind, _BOOKS["other"]), kind, people_from_document)
    if not pages:
        raise ValueError("The copier answered, but did not show an address book TraKoRi could read.")
    people = people_from_document(pages[-1][1])
    if people is None:
        raise ValueError("The copier did not show an address book TraKoRi could read.")
    return people


_RICOH_MAIL = (
    "The Ricoh mail settings are locked. An administrator has to allow mail access on the copier, then try again."
)
_HP_MAIL = (
    "This HP mail page is locked. An administrator has to allow mail access on the copier, then try again."
)
_HP_NEWER = (
    "This HP uses HP's newer web page, which TraKoRi cannot read yet. "
    "Add the contacts on the copier's own web page for now."
)
_FACTORY = {
    "ricoh": ("admin", ""),
    "hp": ("admin", ""),
    "kyocera": ("Admin", "Admin"),
}
_FACTORY_MISSED: dict[str, float] = {}
_FACTORY_OPEN: set[str] = set()
_KYOCERA_ORIGIN: dict[str, tuple[float, str]] = {}
_COPIER_ORIGIN: dict[str, tuple[float, str]] = {}
_CANON_MAIL = "/rps/cdntwkem.cgi?Flag=Init_Data&PageFlag=c_rnet.tpl&FuncTypeFlag=EmailAdrs_Page"


def read_smtp(printer: dict[str, Any], user: str, password: str) -> dict[str, Any]:
    kind = family(printer)
    ip = str(printer.get("ip_address") or "")
    if kind == "ricoh":
        return _ricoh_smtp(ip, user, password)
    if kind == "canon":
        return _canon_smtp(ip, user, password)
    if kind == "hp":
        return _hp_smtp(ip, user, password)
    if kind == "kyocera":
        return _kyocera_smtp(ip, user, password)
    if kind == "xerox":
        return _xerox_smtp(ip, user, password)
    pages = _pages(ip, user, password, _SMTP_PAGES.get(kind, _SMTP_PAGES["other"]), kind, smtp_from_document)
    if not pages:
        raise ValueError("The copier answered, but did not show its SMTP settings.")
    view = smtp_from_document(pages[-1][1])
    if view is None:
        raise ValueError("The copier did not show its SMTP settings.")
    return view


def write_smtp(printer: dict[str, Any], user: str, password: str, changes: dict[str, str]) -> dict[str, Any]:
    kind = family(printer)
    ip = str(printer.get("ip_address") or "")
    if kind == "ricoh":
        return _ricoh_smtp_write(ip, user, password, changes, printer)
    if kind == "hp":
        return _hp_smtp_write(ip, user, password, changes, printer)
    if kind == "canon":
        return _canon_smtp_write(ip, changes, user, password)
    if kind == "kyocera":
        return _kyocera_smtp_write(ip, changes, printer, user, password)
    if kind == "xerox":
        return _xerox_smtp_write(ip, user, password, changes)
    pages = _pages(ip, user, password, _SMTP_PAGES.get(kind, _SMTP_PAGES["other"]), kind, smtp_from_document)
    if not pages:
        raise ValueError("The copier answered, but did not show its SMTP settings.")
    url, body = pages[-1]
    if smtp_from_document(body) is None:
        raise ValueError("This copier did not show an SMTP server to change.")
    form = _form(body)
    payload = dict(form["inputs"])
    roles = dict(form["roles"])
    for role, field in (("host", "smtpServer"), ("port", "smtpPort"), ("user", "smtpUser"),
                        ("reply", "fromAddress"), ("security", "smtpSecurity"), ("auth", "smtpAuth"),
                        ("password", "smtpPassword")):
        roles.setdefault(role, field)
    _apply(payload, roles, changes)
    action = _join(url, form["action"])
    _post_form(action, payload, user, password)
    checked = read_smtp(printer, user, password)
    confirm_written(checked, changes)
    return checked


_IMPORTS = {
    "ricoh": (
        "/web/entry/en/address/adrsUploadFile.cgi",
        "/web/entry/en/address/adrsSetUser.cgi",
        "/web/guest/en/address/adrsUploadFile.cgi",
        "/web/guest/en/address/adrsSetUser.cgi",
    ),
    "canon": ("/import/address.csv", "/abook.csv", "/rps/cadrs.cgi"),
    "xerox": ("/addressbook/import", "/addressbook"),
    "hp": ("/hp/device/AddressBook/Import", "/hp/device/AddressBook/Contacts"),
    "kyocera": ("/form/d_addr_book",),
    "konica": ("/wcd/addressbook.csv", "/wcd/addressbook"),
    "brother": ("/address/address.html",),
    "sharp": ("/addressbook.csv", "/addressbook"),
    "other": ("/addressbook/import", "/addressbook.csv", "/addressbook"),
}


def confirm_written(checked: dict[str, Any], changes: dict[str, str]) -> None:
    host = str(changes.get("host") or "").strip()
    if str(checked.get("host") or "").lower() != host.lower():
        raise ValueError("The copier did not keep the SMTP server.")
    port = str(changes.get("port") or "").strip()
    if port and str(checked.get("port") or "") != port:
        raise ValueError("The copier did not keep the SMTP port.")
    wanted = str(changes.get("password") or "").strip()
    if not wanted:
        return
    got = str(checked.get("password") or "")
    if got and got != wanted:
        raise ValueError("The copier did not keep the SMTP password.")
    if not got and not checked.get("password_set"):
        raise ValueError("The copier did not keep the SMTP password.")


def push_people(printer: dict[str, Any], contacts: list[dict[str, Any]], user: str, password: str) -> str:
    """Write TraKoRi email contacts into the copier's address book, then read them back."""
    kind = family(printer)
    ip = str(printer.get("ip_address") or "")
    wanted = _kyocera_contacts(contacts) if kind in {"kyocera", "canon", "ricoh", "hp", "xerox"} else _email_contacts(contacts)
    if not wanted:
        folders = [
            contact for contact in contacts
            if str(contact.get("destination") or "") in {"smb", "both"}
        ]
        if folders and kind not in {"kyocera", "canon", "ricoh", "hp", "xerox"}:
            raise ValueError(
                "This copier cannot store a network folder from here. Send that person to a Kyocera, a Canon, a Ricoh, an HP, a Xerox, or a Lexmark."
            )
        if folders:
            raise ValueError("That network folder needs a computer name before it can be sent.")
        raise ValueError("Add an email address before sending the address book.")
    note = ""
    if kind == "toshiba":
        _toshiba_add(ip, user, password, wanted)
    elif kind == "canon":
        _canon_store(ip, wanted, user, password)
        if _one_touch_names(printer, wanted):
            note = (
                " One Touch keys are created on a Kyocera. This Canon received the address book."
            )
    elif kind == "kyocera":
        names = _one_touch_names(printer, wanted)
        note = _kyocera_store(
            ip, wanted, user, password,
            one_touch=bool(names),
            start_key=str(printer.get("one_touch_start_key") or ""),
            touch_names=names,
        )
    elif kind == "hp":
        _hp_store(ip, wanted, user, password)
    elif kind == "ricoh":
        _ricoh_store(ip, wanted, user, password)
    elif kind == "xerox":
        _xerox_store(ip, wanted, user, password)
    else:
        _deliver_book(ip, user, password, kind, _import_csv(kind, wanted))
    if kind in {"kyocera", "canon", "xerox"}:
        count = len(wanted)
        noun = "person" if count == 1 else "people"
        extra = note
        return f"Sent {count} {noun} to the {label(printer)} address book.{extra}"
    listed = pull_people(printer, user, password)
    missing = [contact for contact in wanted if not _seen_on_copier(kind, contact, listed)]
    if missing:
        raise ValueError(f"The copier did not store {missing[0]['full_name']}.")
    count = len(wanted)
    noun = "person" if count == 1 else "people"
    extra = note if kind == "ricoh" else ""
    return f"Sent {count} {noun} to the {label(printer)} address book.{extra}"


def _seen_on_copier(kind: str, contact: dict[str, Any], listed: list[dict[str, str]]) -> bool:
    """The address book read-back shows this person. A folder has to be in the folder column."""
    email = str(contact.get("email") or "").lower()
    full = str(contact.get("full_name") or "")
    if kind == "hp":
        folder = _hp_unc(contact)
        if folder:
            sent = _hp_copier_unc(folder)
            if _hp_folder_on(listed, email, full, sent):
                return True
            return sent != folder and _hp_folder_on(listed, email, full, folder)
    found = {str(person.get("email") or "").lower() for person in listed if person.get("email")}
    if email and email in found:
        return True
    names = {str(person.get("name") or "").lower() for person in listed if person.get("name")}
    if kind == "ricoh" and (full.lower() in names or full[:20].lower() in names):
        return True
    if kind == "hp" and not email and full.lower() in names:
        return True
    return False


def _email_contacts(contacts: list[dict[str, Any]]) -> list[dict[str, str]]:
    found = []
    seen = set()
    for contact in contacts:
        if str(contact.get("destination") or "email") == "smb":
            continue
        email = str(contact.get("email") or "").strip()
        if "@" not in email or email.lower() in seen:
            continue
        seen.add(email.lower())
        found.append({"full_name": str(contact.get("full_name") or "").strip() or email.split("@", 1)[0], "email": email})
    return found


def _kyocera_contacts(contacts: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Email, a network folder, or both. A folder-only person does not need an email."""
    found = []
    seen = set()
    for contact in contacts:
        destination = str(contact.get("destination") or "email")
        email = str(contact.get("email") or "").strip()
        host = str(contact.get("smb_host") or "").strip()
        has_mail = "@" in email and destination != "smb"
        has_folder = bool(host) and destination in {"smb", "both"}
        if not has_mail and not has_folder:
            continue
        name = str(contact.get("full_name") or "").strip() or (email.split("@", 1)[0] if email else host)
        path = str(contact.get("smb_path") or "").strip() if has_folder else ""
        key = (email.lower() if has_mail else "", host.lower(), path.lower(), name.lower())
        if key in seen:
            continue
        seen.add(key)
        item = {
            "full_name": name,
            "email": email if has_mail else "",
            "smb_host": host if has_folder else "",
            "smb_path": path,
            "smb_username": str(contact.get("smb_username") or "").strip() if has_folder else "",
            "smb_password": str(contact.get("smb_password") or "") if has_folder else "",
        }
        if contact.get("one_touch") in {1, True, "1", "on", "true"}:
            item["one_touch"] = "1"
        found.append(item)
    return found


def _import_csv(kind: str, contacts: list[dict[str, str]]) -> bytes:
    buffer = io.StringIO()
    if kind == "ricoh":
        buffer.write("# Format Version: 5.1.1.0\n")
        buffer.write("# Authentication Method (0=none or user code/1=others): 0\n")
        writer = csv.writer(buffer)
        writer.writerow(["Name", "Set General Settings", "Display Name", "Set Email/Fax Settings", "Email Address"])
        for contact in contacts:
            writer.writerow([contact["full_name"], "1", contact["full_name"], "1", contact["email"]])
    else:
        writer = csv.writer(buffer)
        writer.writerow(["Name", "Display Name", "Email Address", "E-mail Address"])
        for contact in contacts:
            writer.writerow([contact["full_name"], contact["full_name"], contact["email"], contact["email"]])
    return buffer.getvalue().encode("utf-8")


def _toshiba_add(ip: str, user: str, password: str, contacts: list[dict[str, str]]) -> None:
    from .copiersync import _toshiba_posts
    present = {person["email"].lower() for person in pull_people({"brand": "Toshiba", "model": "e-STUDIO", "ip_address": ip}, user, password) if person.get("email")}
    for contact in contacts:
        if contact["email"].lower() in present:
            continue
        first, last = _split_name(contact["full_name"])
        contact_xml = (
            "<AddressBook><View><New><Contact><MetaData>"
            f"<firstName>{_xml(first)}</firstName><furigana></furigana><lastName>{_xml(last)}</lastName>"
            "<faxNo></faxNo><secondFaxNo></secondFaxNo><corporation></corporation><department></department><keyWord></keyWord>"
            f"<eMailAddress>{_xml(contact['email'])}</eMailAddress><favoritemail>true</favoritemail><favoritefax>false</favoritefax>"
            "</MetaData><FaxOptions><sid></sid><sub></sub><sep></sep><password></password><ecm></ecm>"
            "<lineSelect></lineSelect><qualityTx></qualityTx><txType></txType></FaxOptions></Contact></New></View></AddressBook>"
        )
        command = (
            "<CreateContact><commandNode>AddressBook/ContactList</commandNode><Params>"
            "<selectedContactId contentType='Value'></selectedContactId>"
            "<newContactXpath contentType='XPath'>AddressBook/View/New/Contact</newContactXpath>"
            "<client contentType='Value'>TopAccess</client></Params></CreateContact>"
        )
        body = "<DeviceInformationModel><SetValue>" + contact_xml + "</SetValue><Command>" + command + "</Command></DeviceInformationModel>"
        _toshiba_posts(ip, [body], f"The copier did not store {contact['full_name']}.", user=user, password=password)


def _split_name(full: str) -> tuple[str, str]:
    parts = [part for part in full.split(" ") if part]
    if len(parts) >= 2:
        return parts[0], " ".join(parts[1:])
    return (parts[0] if parts else "Contact"), ""


def _origins(ip: str, kind: str) -> tuple[str, ...]:
    """Where that brand publishes its web pages. Canon Remote UI is on port 8000.

    The address that answered last is tried first, so a later pull or send does
    not wait on the other scheme. The other scheme is still tried if that fails.
    """
    if kind == "canon":
        return (f"http://{ip}:8000",)
    choices = (f"https://{ip}", f"http://{ip}")
    cached = _COPIER_ORIGIN.get(ip)
    if cached and time.monotonic() - cached[0] < 600 and cached[1] in choices:
        return (cached[1],) + tuple(origin for origin in choices if origin != cached[1])
    return choices


def _remember_origin(url: str) -> None:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.port == 8000:
        return
    _COPIER_ORIGIN[parts.hostname] = (time.monotonic(), f"{parts.scheme}://{parts.hostname}")


_RICOH_LOCK = (
    "The Ricoh address book is locked. An administrator has to allow address book access on the copier, then try again."
)
_HP_LOCK = (
    "This HP address book is locked. An administrator has to allow address book access on the copier, then try again."
)
_CANON_ENTRY = re.compile(
    r'\{\s*id\s*:\s*(\d+)\s*,\s*tp\s*:\s*(\d+)\s*,\s*nm\s*:\s*"((?:\\.|[^"\\])*)"\s*,\s*ad\s*:\s*"((?:\\.|[^"\\])*)"\s*\}'
)


def _ricoh_locked(body: bytes) -> bool:
    text = body.decode("utf-8", "replace").lower()
    return "do not have privileges" in text or "authform.cgi" in text


def _ricoh_sides(opener: Any) -> tuple[str, ...]:
    """A signed-in Ricoh serves the real pages under /web/entry/. /web/guest/ stays a guest."""
    if getattr(opener, "trakori_signed_in", False):
        return ("entry", "guest")
    return ("guest",)


def _ricoh_guard(ip: str, user: str = "", password: str = "", opener: Any = None) -> None:
    """The IM series address book answers, then says a guest is not allowed to change it."""
    opener = opener or _signed_opener(ip, user, password, "ricoh")
    last_exc: BaseException | None = None
    saw_lock = False
    saw_reply = False
    for origin in _origins(ip, "ricoh"):
        for side in _ricoh_sides(opener):
            try:
                _request(opener, f"{origin}/web/{side}/en/websys/webArch/mainFrame.cgi", "", "", basic=False)
                status, body = _request(opener, f"{origin}/web/{side}/en/address/adrsList.cgi", "", "", basic=False)
            except OSError as exc:
                last_exc = exc
                continue
            saw_reply = True
            if _ricoh_locked(body):
                saw_lock = True
                continue
            if status < 400 and body:
                return
    if saw_lock:
        raise ValueError(_locked_message("ricoh", "address", opener, ip))
    if not saw_reply:
        raise ValueError(_no_answer(last_exc))
    raise ValueError("The copier answered, but did not show an address book TraKoRi could read.")


def _canon_entries(text: str) -> list[dict[str, str]]:
    """Remote UI keeps the address list in a script, one object per person."""
    found = []
    for _number, _kind, name, email in _CANON_ENTRY.findall(text):
        if "@" not in email:
            continue
        found.append({"name": name.replace(r"\"", '"').replace(r"\\", "\\"), "email": email})
    return _unique(found)


def _canon_people(ip: str, user: str = "", password: str = "") -> list[dict[str, str]]:
    _session, text = _canon_list(ip, user, password)
    return _canon_entries(text)


def _canon_list(ip: str, user: str = "", password: str = "") -> tuple[Any, str]:
    """Open the address list the way the Remote UI frames do. A bare request is refused."""
    opener = _signed_opener(ip, user, password, "canon")
    base = f"http://{ip}:8000"
    try:
        _request(opener, f"{base}/rps/", "", "", basic=False)
        _status, portal = _request(opener, f"{base}/address", "", "", basic=False)
        _canon_busy(portal)
        _request(
            opener, f"{base}/rps/asublist.cgi?CorePGTAG=24&AMOD=0", "", "",
            basic=False, referer=f"{base}/rps/nativetop.cgi",
        )
        status, body = _request(
            opener, f"{base}/rps/albody.cgi", "", "", b"",
            "application/x-www-form-urlencoded", basic=False, referer=f"{base}/rps/alframe.cgi",
        )
    except OSError as exc:
        raise ValueError("The copier did not answer.") from exc
    _canon_busy(body)
    text = body.decode("utf-8", "replace")
    if status >= 400 or "cannot open this page" in text.lower():
        raise ValueError("The copier did not show an address book TraKoRi could read.")
    if "address book" not in text.lower() and not _CANON_ENTRY.search(text):
        raise ValueError("The copier did not show an address book TraKoRi could read.")
    return opener, text


def _canon_busy(body: bytes) -> None:
    if b"server is busy" in body.lower():
        raise ValueError("The copier is busy. Try again in a few minutes.")


def _canon_open_book(opener: Any, base: str, book: str = "1") -> str:
    """Open one address list. Register is refused until Address List 01 is selected."""
    index = f"{base}/rps/asublist.cgi?CorePGTAG=24&AMOD=0"
    _status, index_body = _request(opener, index, "", "", basic=False, referer=f"{base}/rps/nativetop.cgi")
    choose = _form_inputs(_form_named(index_body.decode("utf-8", "replace"), "SUBMIT_FORM"))
    choose["AID"] = book
    choose["Dummy"] = str(int(time.time() * 1000))
    _request(
        opener, f"{base}/rps/alframe.cgi", "", "", urllib.parse.urlencode(choose).encode(),
        "application/x-www-form-urlencoded", basic=False, referer=index,
    )
    _status, body = _request(
        opener, f"{base}/rps/albody.cgi", "", "", b"",
        "application/x-www-form-urlencoded", basic=False, referer=f"{base}/rps/alframe.cgi",
    )
    _canon_busy(body)
    return body.decode("utf-8", "replace")


def _canon_names(text: str) -> set[str]:
    found = set()
    for _number, _kind, name, _email in _CANON_ENTRY.findall(text):
        clean = name.replace(r"\"", '"').replace(r"\\", "\\").strip().lower()
        if clean:
            found.add(clean)
    return found


def _canon_apply(payload: dict[str, str], contact: dict[str, str]) -> None:
    """An e-mail destination. A network folder uses the file form instead."""
    email = str(contact.get("email") or "")
    name = (str(contact.get("full_name") or "")[:24] or email[:24])
    payload["ANAME"] = name
    payload["AREAD"] = name
    payload["AAD1"] = email[:128]
    payload["DATADIV"] = "0"


def _canon_folder_body(form: str, contact: dict[str, str]) -> bytes:
    """The file-destination save this copier posts from the new-address page.

    The computer name is AAD1, the folder is APATH, and the password is APWORD.
    ACLS 7 and APRTCL 7 are the file and Windows folder choices on this model.
    """
    name = (str(contact.get("full_name") or "")[:24] or "Folder")
    aid = _input_value(form, "AID")
    if aid in {"", "0"}:
        aid = "1"
    pairs = [
        ("AID", aid),
        ("PageFlag", ""),
        ("AIDX", "0"),
        ("ANAME", name),
        ("ANAMEONE", ""),
        ("AREAD", name),
        ("APNO", "0"),
        ("AAD1", _hp_share_host(str(contact.get("smb_host") or ""))[:128]),
        ("ACLS", "7"),
        ("APRTCL", "7"),
        ("APATH", str(contact.get("smb_path") or "")[:223]),
        ("AUSER", str(contact.get("smb_username") or "")[:128]),
        ("INPUT_PSWD", "0"),
        ("APWORD", str(contact.get("smb_password") or "")),
        ("PASSCHK", "1"),
        ("PASSCHK", "1"),
        ("AdrAction", "./aprop.cgi?"),
        ("AMOD", "1"),
        ("Dummy", str(int(time.time() * 1000))),
        ("AFCLS", "0"),
        ("AFINT", "0"),
        ("APNOL", "0"),
        ("AFION", ""),
        ("AUUID", ""),
        ("Token", _input_value(form, "Token")),
    ]
    return urllib.parse.urlencode(pairs).encode()


def _canon_store(ip: str, contacts: list[dict[str, str]], user: str = "", password: str = "") -> None:
    opener, text = _canon_list(ip, user, password)
    base = f"http://{ip}:8000"
    present = {person["email"].lower() for person in _canon_entries(text)}
    known = _canon_names(text)
    pending = []
    for contact in contacts:
        host = str(contact.get("smb_host") or "").strip()
        email = str(contact.get("email") or "").strip().lower()
        name = str(contact.get("full_name") or "").strip().lower()
        if host:
            if name and name in known:
                continue
        elif email in present:
            continue
        pending.append(contact)
    if not pending:
        return
    try:
        text = _canon_open_book(opener, base)
    except OSError as exc:
        raise ValueError(f"The copier did not store {pending[0]['full_name']}.") from exc
    for contact in pending:
        host = str(contact.get("smb_host") or "").strip()
        opened = _form_inputs(_form_named(text, "SUBMIT_FORM"))
        opened.update({
            "AIDX": "0", "AMOD": "1", "ACLS": "7" if host else "2",
            "AdrAction": "./alframe.cgi?", "PageFlag": "",
            "Dummy": str(int(time.time() * 1000)),
        })
        try:
            _status, form_body = _request(
                opener, f"{base}/rps/aprop.cgi", "", "",
                urllib.parse.urlencode(opened).encode(),
                "application/x-www-form-urlencoded", basic=False, referer=f"{base}/rps/albody.cgi",
            )
        except OSError as exc:
            raise ValueError(f"The copier did not store {contact['full_name']}.") from exc
        _canon_busy(form_body)
        form = form_body.decode("utf-8", "replace")
        if host:
            # OK on the file form submits SUBMIT_FORM. On this model that action is anewadrs.cgi.
            if "ERR_SUBMIT_FORM" in form or not _input_value(form, "Token"):
                raise ValueError(f"The copier did not store {contact['full_name']}.")
            action = _form_action(form)
            if "albody.cgi" in action:
                save_url = f"{base}/rps/albody.cgi"
                save_referer = f"{base}/rps/anewadrs.cgi"
            else:
                save_url = f"{base}/rps/anewadrs.cgi"
                save_referer = f"{base}/rps/aprop.cgi"
            save_body = _canon_folder_body(form, contact)
        else:
            if "anewadrs.cgi" not in form:
                raise ValueError(f"The copier did not store {contact['full_name']}.")
            payload = _form_inputs(_form_named(form, "SUBMIT_FORM"))
            _canon_apply(payload, contact)
            payload["AdrAction"] = "./aprop.cgi?"
            payload["AMOD"] = "1"
            payload["ACLS"] = "2"
            payload["AIDX"] = payload.get("AIDX") or "0"
            payload["Dummy"] = str(int(time.time() * 1000))
            save_url = f"{base}/rps/anewadrs.cgi"
            save_body = urllib.parse.urlencode(payload).encode()
            save_referer = f"{base}/rps/aprop.cgi"
        try:
            _status, saved = _request(
                opener, save_url, "", "", save_body,
                "application/x-www-form-urlencoded", basic=False, referer=save_referer,
            )
        except OSError as exc:
            raise ValueError(f"The copier did not store {contact['full_name']}.") from exc
        _canon_busy(saved)
        saved_text = saved.decode("utf-8", "replace")
        if "ERR_SUBMIT_FORM" in saved_text:
            raise ValueError(f"The copier did not store {contact['full_name']}.")
        wanted = str(contact.get("email") or "").strip().lower()
        stored = (str(contact.get("full_name") or "")[:24] or "Folder").strip().lower()
        if host:
            if stored not in _canon_names(saved_text) and "albody.cgi" in _form_action(saved_text) and _input_value(saved_text, "Token"):
                try:
                    _status, saved = _request(
                        opener, f"{base}/rps/albody.cgi", "", "",
                        _canon_folder_body(saved_text, contact),
                        "application/x-www-form-urlencoded", basic=False,
                        referer=f"{base}/rps/anewadrs.cgi",
                    )
                except OSError as exc:
                    raise ValueError(f"The copier did not store {contact['full_name']}.") from exc
                _canon_busy(saved)
                saved_text = saved.decode("utf-8", "replace")
                if "ERR_SUBMIT_FORM" in saved_text:
                    raise ValueError(f"The copier did not store {contact['full_name']}.")
            if stored not in _canon_names(saved_text):
                try:
                    saved_text = _canon_open_book(opener, base)
                except OSError:
                    saved_text = saved_text
            if stored not in _canon_names(saved_text):
                raise ValueError(f"The copier did not store {contact['full_name']}.")
            text = saved_text
            known.add(stored)
            continue
        if wanted and wanted in {person["email"].lower() for person in _canon_entries(saved_text)}:
            text = saved_text
        else:
            try:
                text = _canon_open_book(opener, base)
            except OSError:
                text = saved_text
        if wanted:
            present.add(wanted)
        if stored:
            known.add(stored)


def _hp_locked(body: bytes) -> bool:
    """The response is the HP sign-in form, or the copier refuses this account.

    A signed-in address book still links to Sign In. A contact can also have a
    password field. Neither of those is a locked book.
    """
    text = body.decode("utf-8", "replace").lower()
    if any(phrase in text for phrase in (
        "do not have permission",
        "do not have privileges",
        "access denied",
        "insufficient privileges",
        "administrator access is required",
    )):
        return True
    return "passwordtextbox" in text and ("signinok" in text or "pindropdown" in text)


def _hp_guard(ip: str, user: str = "", password: str = "") -> None:
    """An open HP book can be read. One that redirects to Sign In cannot be changed from here."""
    _hp_open(ip, user, password)


def _hp_open(ip: str, user: str = "", password: str = "") -> tuple[Any, str, bytes]:
    """The signed-in Address Book page. A password field on that page is a contact, not a lock."""
    opener = _signed_opener(ip, user, password, "hp")
    last_exc: BaseException | None = None
    saw_lock = False
    saw_missing = False
    saw_reply = False
    for origin in _origins(ip, "hp"):
        try:
            status, body = _request(opener, f"{origin}/hp/device/AddressBook/Index", "", "", basic=False)
        except OSError as exc:
            last_exc = exc
            continue
        saw_reply = True
        if status == 404:
            saw_missing = True
            continue
        if _hp_locked(body) or status in (301, 302, 303, 307, 308):
            saw_lock = True
            continue
        if status < 400 and body and (_hp_book_page(body) or not _login_page(body)):
            return opener, origin, body
    if saw_lock:
        raise ValueError(_locked_message("hp", "address", opener, ip))
    if saw_missing:
        raise ValueError(_HP_NEWER)
    if not saw_reply:
        raise ValueError(_no_answer(last_exc))
    raise ValueError("The copier answered, but did not show an address book TraKoRi could read.")


def _hp_book_page(body: bytes) -> bool:
    """The Address Book page, including one that still has a contact password field."""
    if _hp_locked(body):
        return False
    text = body.decode("utf-8", "replace").lower()
    if "address book" in text or 'id="pageaddressbook"' in text or ">contacts<" in text:
        return True
    return "addressbook" in text and "signinok" not in text


_HP_LINK = re.compile(
    r"/hp/device/[A-Za-z0-9_./?-]*(?:AddressBook|Contact)[A-Za-z0-9_./?-]*",
    re.I,
)


def _hp_web_people(ip: str, user: str = "", password: str = "") -> list[dict[str, str]]:
    """Read the contacts on the Address Book page, or the list that page asks for."""
    opener, origin, page = _hp_open(ip, user, password)
    if _hp_has_table(page):
        return _hp_folder_logins(opener, origin, _hp_read_book(opener, origin, page))
    found = _hp_collect(opener, origin, page)
    if found is not None:
        return _hp_folder_logins(opener, origin, found)
    raise ValueError("The copier answered, but did not show an address book TraKoRi could read.")


def _hp_folder_logins(opener: Any, origin: str, people: list[dict[str, str]]) -> list[dict[str, str]]:
    """The list shows the folder path. The edit page holds the username and a real password."""
    referer = f"{origin}/hp/device/AddressBook/Index"
    for person in people:
        record = str(person.get("id") or "").strip()
        if not record or not person.get("smb_host"):
            continue
        if person.get("smb_username") and person.get("smb_password"):
            continue
        try:
            status, body = _request(
                opener,
                f"{origin}/hp/device/AddressBook/Edit?id={urllib.parse.quote(record)}",
                "", "", basic=False, referer=referer,
            )
        except OSError:
            continue
        if status >= 400 or not body or _hp_locked(body):
            continue
        text = body.decode("utf-8", "replace")
        user = _field(text, "UNCUsername")
        secret = folder_secret(_field(text, "UNCPassword"))
        if user and not person.get("smb_username"):
            person["smb_username"] = user
        if secret:
            person["smb_password"] = secret
    return people


def _hp_collect(opener: Any, origin: str, page: bytes) -> list[dict[str, str]] | None:
    listed = _hp_listed(page)
    if listed:
        return listed
    referer = f"{origin}/hp/device/AddressBook/Index"
    seen = {referer[len(origin):]}
    waiting = _hp_links(page)
    looked = 0
    while waiting and looked < 6:
        path = waiting.pop(0)
        if path in seen:
            continue
        seen.add(path)
        looked += 1
        try:
            status, body = _request(
                opener, f"{origin}{path}", "", "", basic=False, referer=referer,
                extra={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json, text/csv, text/html"},
            )
        except OSError:
            continue
        if status >= 400 or not body or _hp_locked(body):
            continue
        listed = _hp_listed(body)
        if listed:
            return listed
        if _hp_empty_export(body):
            return []
        if looked <= 3 and (path.lower().endswith(".js") or b"function" in body[:800]):
            for link in _hp_links(body):
                if link not in seen:
                    waiting.append(link)
    exported = _hp_export_book(opener, origin, page)
    if exported is not None:
        return exported
    return None


def _hp_links(body: bytes) -> list[str]:
    text = body.decode("utf-8", "replace")
    found: list[str] = []
    for match in _HP_LINK.findall(text):
        path = html.unescape(match).split("#", 1)[0]
        lowered = path.lower()
        if lowered.rstrip("/") in {"/hp/device/addressbook/index", "/hp/device/addressbook"}:
            continue
        if any(skip in lowered for skip in ("signin", "theme", "jquery", ".css", ".png", ".ico", ".gif")):
            continue
        if path not in found:
            found.append(path)
    return found


def _hp_listed(body: bytes) -> list[dict[str, str]] | None:
    """Contacts in this reply. An HTML shell with no rows is not an empty book."""
    text = _text(body)
    if not text:
        return None
    if text.startswith("<"):
        rows = _hp_html_people(text)
        if rows:
            return rows
        embedded = _hp_embedded_people(text)
        if embedded:
            return embedded
        return None
    if text.startswith("{") or text.startswith("[") or _looks_like_csv(text):
        return people_from_document(body)
    return None


def _hp_html_people(text: str) -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    for row in re.findall(r"<tr[\s\S]*?</tr>", text, re.I):
        cells = [_plain(cell) for cell in re.findall(r"<t[dh][^>]*>([\s\S]*?)</t[dh]>", row, re.I)]
        email = next((cell for cell in cells if "@" in cell and " " not in cell), "")
        folder = next((cell for cell in cells if cell.startswith("\\")), "")
        name = next(
            (
                cell for cell in cells
                if cell and "@" not in cell and not cell.startswith("\\")
                and cell.lower() not in {"name", "email", "e-mail", "email address", "e-mail address"}
            ),
            "",
        )
        if not email and not folder:
            continue
        person = {"name": name, "email": email}
        if folder:
            host, path = _hp_folder(folder)
            if host and path:
                person["smb_host"] = host
                person["smb_path"] = path
        found.append(person)
    return _unique(found)


def _hp_folder(folder: str) -> tuple[str, str]:
    parts = [part for part in folder.replace("/", "\\").split("\\") if part]
    if len(parts) < 2:
        return "", ""
    return parts[0], "\\".join(parts[1:])


def _hp_embedded_people(text: str) -> list[dict[str, str]]:
    """A contact object written into the page script, name beside an email."""
    found: list[dict[str, str]] = []
    pair = re.compile(
        r'"(?:name|displayname|contactname|fullname)"\s*:\s*"([^"\\]{1,80})"'
        r'[\s\S]{0,240}?'
        r'"(?:email|emailaddress|e-mail|mail|address)"\s*:\s*"([^"\\]*@[^"\\]+)"',
        re.I,
    )
    reverse = re.compile(
        r'"(?:email|emailaddress|e-mail|mail|address)"\s*:\s*"([^"\\]*@[^"\\]+)"'
        r'[\s\S]{0,240}?'
        r'"(?:name|displayname|contactname|fullname)"\s*:\s*"([^"\\]{1,80})"',
        re.I,
    )
    for name, email in pair.findall(text):
        found.append({"name": html.unescape(name).strip(), "email": html.unescape(email).strip()})
    for email, name in reverse.findall(text):
        found.append({"name": html.unescape(name).strip(), "email": html.unescape(email).strip()})
    return _unique(found)


def _hp_empty_export(body: bytes) -> bool:
    text = _text(body)
    if not _looks_like_csv(text):
        return False
    return _people_csv(text) == []


def _hp_export_book(opener: Any, origin: str, page: bytes) -> list[dict[str, str]] | None:
    """Submit the Export form when the Address Book page includes one."""
    text = page.decode("utf-8", "replace")
    referer = f"{origin}/hp/device/AddressBook/Index"
    for form in re.findall(r"<form\b[\s\S]*?</form>", text, re.I):
        opening = re.search(r"<form\b[^>]*>", form, re.I)
        action = _attr(opening.group(0), "action") if opening else ""
        if "export" not in form.lower() and "export" not in action.lower():
            continue
        fields: list[tuple[str, str]] = []
        token = _field(form, "CSRFToken") or _field(text, "CSRFToken")
        if token:
            fields.append(("CSRFToken", token))
        saw_export = False
        for tag in re.findall(r"<input\b[^>]*>", form, re.I):
            name = _attr(tag, "name")
            if not name or name.lower() == "csrftoken":
                continue
            kind = _attr(tag, "type").lower()
            value = _attr(tag, "value")
            label = f"{name} {_attr(tag, 'id')} {value}".lower()
            if kind == "checkbox":
                if any(word in label for word in ("address", "contact", "email")):
                    fields.append((name, value or "true"))
                continue
            if kind == "password":
                continue
            if kind == "submit":
                if "export" in label:
                    fields.append((name, value or "Export"))
                    saw_export = True
                continue
            if kind in {"", "hidden", "text"} and "password" not in name.lower():
                fields.append((name, value))
        if not saw_export:
            fields.append(("Export", "Export"))
        url = urllib.parse.urljoin(referer, html.unescape(action) or "/hp/device/AddressBook/Export")
        try:
            status, body = _request(
                opener, url, "", "", urllib.parse.urlencode(fields).encode(),
                "application/x-www-form-urlencoded", basic=False, referer=referer,
            )
        except OSError:
            continue
        if status >= 400 or not body or _hp_locked(body):
            continue
        listed = _hp_listed(body)
        if listed:
            return listed
        if _hp_empty_export(body):
            return []
    return None


def _hp_store(ip: str, contacts: list[dict[str, str]], user: str = "", password: str = "") -> None:
    """Add or update each person with EditContact/Save, the form this HP copier posts."""
    opener, origin, page = _hp_open(ip, user, password)
    text = page.decode("utf-8", "replace")
    token = _field(text, "CSRFToken")
    if not token:
        raise ValueError("This HP address book page did not show a save form TraKoRi can use.")
    listed_now = _hp_read_book(opener, origin, page) if _hp_has_table(page) else (_hp_listed(page) or [])
    present = {person["email"].lower() for person in listed_now if person.get("email")}
    index_url = f"{origin}/hp/device/AddressBook/Index"
    save_url = f"{origin}/hp/device/EditContact/Save"
    for contact in contacts:
        email = str(contact.get("email") or "").strip()
        name = str(contact.get("full_name") or contact.get("name") or email or _hp_unc(contact)).strip()
        folder = _hp_copier_unc(_hp_unc(contact))
        match = _hp_match(listed_now, email, name)
        if folder and match and _hp_same_folder(folder, _hp_row_unc(match)):
            continue
        if not folder and email.lower() in present:
            continue
        record_id = str(match.get("id") or "") if match else ""
        first, last = _hp_split_name(name)
        if folder:
            net = "SharedFolder"
            domain, unc_user = _hp_login(contact)
            unc_pass = _hp_folder_password(contact)
        else:
            net, domain, unc_user, unc_pass = "NA", "", "", ""
        fields = [
            ("CSRFToken", token),
            ("DisplayName", name), ("LastName", last), ("FirstName", first),
            ("Email", email), ("FaxNumber", ""), ("Notes", ""),
            ("NetworkFolder", net),
            ("UNCFolderPath", folder), ("Domain", domain),
            ("UNCUsername", unc_user), ("UNCPassword", unc_pass),
            ("FTPServer", ""), ("FTPPort", "21"), ("FTPFolderPath", ""),
            ("FTPUsername", ""), ("FTPPassword", ""),
            ("SelectedAddressBook", "Local0"),
            ("Id", record_id),
            ("FormButtonSubmit", "OK"),
        ]
        try:
            status, reply = _request(
                opener, save_url, "", "", urllib.parse.urlencode(fields).encode(),
                "application/x-www-form-urlencoded", basic=False, referer=index_url,
                timeout=20, extra={"Origin": origin},
            )
        except OSError as exc:
            raise ValueError(f"The copier did not store {name}.") from exc
        if _hp_locked(reply):
            raise ValueError(_locked_message("hp", "address", opener, ip))
        reply_text = reply.decode("utf-8", "replace")
        if folder:
            try:
                fresh_status, fresh = _request(opener, index_url, "", "", basic=False, referer=index_url)
            except OSError as exc:
                raise ValueError(f"The copier did not store the network folder for {name}.") from exc
            seen = _hp_read_book(opener, origin, fresh) if fresh_status < 400 and fresh else []
            if _hp_folder_on(seen, email, name, folder):
                listed_now = seen
                if email:
                    present.add(email.lower())
                continue
            problem = _hp_folder_problem(reply_text)
            if problem:
                raise ValueError(problem)
            raise ValueError(f"The copier did not store the network folder for {name}.")
        if status < 400 and _hp_save_ok(reply_text):
            if email:
                present.add(email.lower())
            continue
        try:
            _status, fresh = _request(opener, index_url, "", "", basic=False, referer=index_url)
        except OSError as exc:
            raise ValueError(f"The copier did not store {name}.") from exc
        listed = _hp_people_on(fresh)
        if _hp_landed(listed, name, email, ""):
            if email:
                present.add(email.lower())
            continue
        raise ValueError(f"The copier did not store {name}.")


def _hp_split_name(name: str) -> tuple[str, str]:
    """First and last the way the HP form fills them. One word is used for both."""
    parts = name.split()
    if len(parts) >= 2:
        return parts[0], " ".join(parts[1:])
    return name, name


def _hp_save_ok(text: str) -> bool:
    """The green Summary banner. Every HP page also names message-error in a script."""
    summary = re.search(r"<[^>]*\bid=[\"']Summary[\"'][^>]*>", text, re.I)
    if summary:
        kind = re.search(r"message-(\w+)", summary.group(0), re.I)
        return bool(kind and kind.group(1).lower() == "success")
    return "completed successfully" in text.lower()


def _hp_login(contact: dict[str, Any]) -> tuple[str, str]:
    """Domain and user for HP. A sign-in written as COMPUTER\\user is split."""
    domain = str(contact.get("domain") or contact.get("smb_domain") or "").strip()
    user = str(contact.get("folder_user") or contact.get("smb_username") or contact.get("username") or "").strip()
    if not domain:
        for mark in ("\\", "/"):
            if mark in user:
                domain, user = (part.strip() for part in user.split(mark, 1))
                break
    return domain, user


def _hp_ipv4(host: str) -> bool:
    parts = host.split(".")
    return len(parts) == 4 and all(part.isdigit() and 0 <= int(part) <= 255 for part in parts)


def _hp_share_host(host: str) -> str:
    """The address HP can open. A workgroup name is not in DNS, so the copier says the folder is missing."""
    text = (host or "").strip().strip("\\")
    if not text or _hp_ipv4(text):
        return text
    found: list[str] = []
    try:
        for item in socket.getaddrinfo(text, None, socket.AF_INET, socket.SOCK_STREAM):
            ip = str(item[4][0])
            if ip and not ip.startswith("127.") and ip not in found:
                found.append(ip)
    except OSError:
        found = []
    if _hp_names_this_pc(text):
        mine = _hp_office_ip()
        if mine:
            return mine
    return found[0] if found else text


def _hp_names_this_pc(host: str) -> bool:
    label = host.split(".")[0].lower()
    names: set[str] = set()
    for reader in (socket.gethostname, socket.getfqdn):
        try:
            names.add(reader().split(".")[0].lower())
        except OSError:
            continue
    return bool(label) and label in names


def _hp_office_ip() -> str:
    try:
        from printhub.netinfo import local_ip
        ip = local_ip() or ""
    except OSError:
        return ""
    if not ip or ip.startswith("127.") or ip == "0.0.0.0":
        return ""
    return ip


def _hp_copier_unc(folder: str) -> str:
    """\\\\name\\share becomes \\\\<ipv4>\\share so HP's folder check can open it."""
    text = (folder or "").strip()
    if not text.startswith("\\\\"):
        return text
    host, sep, tail = text[2:].partition("\\")
    if not sep or not host:
        return text
    ip = _hp_share_host(host)
    if not ip or ip == host:
        return text
    return f"\\\\{ip}\\{tail}"


def _hp_folder_problem(text: str) -> str:
    """HP's own sentence when it refuses the folder, such as the path does not exist."""
    visible = re.sub(r"<script[\s\S]*?</script>", " ", text, flags=re.I)
    for match in re.finditer(
        r"""<[^>]*class=["'][^"']*message-error[^"']*["'][^>]*>([\s\S]*?)</""",
        visible, re.I,
    ):
        message = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", match.group(1))).split())
        if message and len(message) < 300:
            return message
    plain = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", visible)).split())
    sentence = "The network folder path specified does not exist."
    if sentence.lower() in plain.lower():
        return sentence
    return ""


def _hp_unc(contact: dict[str, Any]) -> str:
    """The shared-folder path HP stores, \\\\computer\\share."""
    raw = str(contact.get("folder") or contact.get("unc") or contact.get("folder_path") or "").strip()
    if raw:
        return raw.replace("/", "\\")
    host = str(contact.get("smb_host") or "").strip().strip("\\")
    path = str(contact.get("smb_path") or "").replace("/", "\\").strip()
    if path.startswith("\\"):
        return path
    if not host:
        return ""
    path = path.strip("\\")
    return f"\\\\{host}\\{path}" if path else f"\\\\{host}"


def _hp_row_unc(person: dict[str, str]) -> str:
    raw = str(person.get("folder") or "").strip()
    if raw:
        return raw.replace("/", "\\")
    return _hp_unc(person)


def _hp_same_folder(left: str, right: str) -> bool:
    def flat(value: str) -> str:
        return value.replace("/", "").replace("\\", "").strip().lower()
    return bool(left and right and flat(left) == flat(right))


def _hp_folder_password(contact: dict[str, Any]) -> str:
    for key in ("folder_password", "smb_password", "password"):
        if key in contact and contact.get(key) is not None:
            return str(contact.get(key) or "")
    return ""


def _hp_landed(rows: list[dict[str, str]], name: str, email: str, folder: str) -> bool:
    """The book shows this email, this folder path, or this name."""
    wanted = name.strip().lower()
    for person in rows:
        if email and str(person.get("email") or "").lower() == email.lower():
            return True
        if folder and _hp_same_folder(folder, _hp_row_unc(person)):
            return True
        got = str(person.get("name") or "").strip().lower()
        if wanted and got == wanted and (folder or not email):
            return True
    return False


def _hp_has_table(body: bytes) -> bool:
    return b"devicecontactstable" in body.lower()


def _hp_cell_text(cell: str) -> str:
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", cell))).strip()


def _hp_table_people(text: str) -> list[dict[str, str]] | None:
    """Rows in DeviceContactsTable: the record id, then name, email, fax, and folder path."""
    match = re.search(r"""id=["']DeviceContactsTable["'][\s\S]*?</table>""", text, re.I)
    if not match:
        return None
    table = match.group(0)
    chunks = re.findall(
        r"""<tr[^>]*class="[^"]*contact[^"]*"[^>]*>([\s\S]*?)</tr>""", table, re.I,
    )
    if not chunks:
        chunks = re.findall(r"<tr[\s\S]*?</tr>", table, re.I)
    rows: list[dict[str, str]] = []
    for tr in chunks:
        if re.search(r"<th\b", tr, re.I):
            continue
        record = (
            re.search(r"""name=["']DeviceContactRecord["'][^>]*value=["']([^"']*)["']""", tr, re.I)
            or re.search(r"""value=["']([^"']*)["'][^>]*name=["']DeviceContactRecord["']""", tr, re.I)
        )
        cid = html.unescape(record.group(1)).strip() if record else ""
        cells = [_hp_cell_text(cell) for cell in re.findall(r"<td[^>]*>([\s\S]*?)</td>", tr, re.I)]
        if cells and (cid or "checkbox" in tr.lower() or "devicecontactrecord" in tr.lower()):
            cells = cells[1:]
        name = cells[0] if cells else ""
        email = cells[1] if len(cells) > 1 else ""
        fax = cells[2] if len(cells) > 2 else ""
        folder = cells[3] if len(cells) > 3 else ""
        if "@" not in email:
            email = next((cell for cell in cells if "@" in cell and " " not in cell), "")
        if not str(folder).startswith("\\"):
            folder = next((cell for cell in cells if cell.startswith("\\")), folder)
        if name.lower() in {"name", "display name"} and "@" not in email:
            continue
        if not name and not email and not folder:
            continue
        person = {
            "id": cid,
            "name": name,
            "email": email if "@" in email else "",
            "fax": fax,
            "folder": folder,
        }
        if folder:
            host, path = _hp_folder(folder)
            if host and path:
                person["smb_host"] = host
                person["smb_path"] = path
        rows.append(person)
    return rows


def _hp_people_on(body: bytes) -> list[dict[str, str]]:
    text = body.decode("utf-8", "replace")
    table = _hp_table_people(text)
    if table is not None:
        return table
    return _hp_html_people(text)


def _hp_number(text: str, name: str) -> int:
    raw = _field(text, name)
    return int(raw) if raw.isdigit() else 0


def _hp_page_targets(origin: str, text: str, have: int) -> list[str]:
    """Later address-book pages named on this page. The first page holds 25 rows."""
    total = _hp_number(text, "AddressBookPagination__totalNumberOfItems")
    per = _hp_number(text, "AddressBookPagination__itemsPerPage") or 25
    if total and have >= total:
        return []
    index = f"{origin}/hp/device/AddressBook/Index"
    urls: list[str] = []
    for href in re.findall(r"""href\s*=\s*["']([^"']+)["']""", text, re.I):
        href = html.unescape(href)
        if "addressbook" not in href.lower():
            continue
        if not re.search(
            r"(?:[?&](?:page|pagenumber|pageindex|start|startindex|pi|index)=\d+)|/index/\d+/?$",
            href, re.I,
        ):
            continue
        url = urllib.parse.urljoin(index, href)
        if url.rstrip("/") == index.rstrip("/") or url in urls:
            continue
        urls.append(url)
    field = ""
    for name in re.findall(r"""name\s*=\s*["'](AddressBookPagination__[^"']+)["']""", text, re.I):
        low = name.lower()
        if "itemsper" in low or "total" in low:
            continue
        if any(word in low for word in ("page", "index", "start")):
            field = name
            break
    if field and total > have:
        pages = min(40, (total + per - 1) // per)
        for number in range(2, pages + 1):
            url = f"{index}?{urllib.parse.urlencode({field: str(number)})}"
            if url not in urls:
                urls.append(url)
    return urls[:40]


def _hp_keep(current: list[dict[str, str]], extra: list[dict[str, str]]) -> list[dict[str, str]]:
    """Join pages. A later row that has the folder replaces an earlier row for the same person."""
    merged = [dict(person) for person in current]

    def key(person: dict[str, str]) -> tuple[str, str]:
        ident = str(person.get("id") or "")
        if ident:
            return ("id", ident)
        return (
            "row",
            f"{str(person.get('email') or '').lower()}|{str(person.get('name') or '').lower()}",
        )

    index = {key(person): slot for slot, person in enumerate(merged)}
    for person in extra:
        slot = index.get(key(person))
        if slot is None:
            index[key(person)] = len(merged)
            merged.append(dict(person))
            continue
        old = merged[slot]
        if _hp_row_unc(person) and not _hp_row_unc(old):
            merged[slot] = {**old, **{item: value for item, value in person.items() if value}}
        elif person.get("id") and not old.get("id"):
            merged[slot]["id"] = person["id"]
    return merged


def _hp_read_book(opener: Any, origin: str, page: bytes) -> list[dict[str, str]]:
    """Every contact on the address book, including pages after the first 25."""
    rows = _hp_people_on(page)
    text = page.decode("utf-8", "replace")
    index = f"{origin}/hp/device/AddressBook/Index"
    seen = {index}
    for url in _hp_page_targets(origin, text, len(rows)):
        if url in seen:
            continue
        seen.add(url)
        try:
            status, body = _request(opener, url, "", "", basic=False, referer=index)
        except OSError:
            continue
        if status >= 400 or not body or _hp_locked(body):
            continue
        rows = _hp_keep(rows, _hp_people_on(body))
        total = _hp_number(text, "AddressBookPagination__totalNumberOfItems")
        if total and len(rows) >= total:
            break
    return rows


def _hp_match(rows: list[dict[str, str]], email: str, name: str) -> dict[str, str] | None:
    """The contact already on the book, so a save updates that row instead of adding another."""
    if email:
        for person in rows:
            if str(person.get("email") or "").lower() == email.lower():
                return person
    wanted = name.strip().lower()
    if wanted:
        for person in rows:
            if str(person.get("name") or "").strip().lower() == wanted:
                return person
    return None


def _hp_folder_on(rows: list[dict[str, str]], email: str, name: str, folder: str) -> bool:
    """The network-folder column contains this share. An email on its own does not count."""
    del email, name
    return any(_hp_same_folder(folder, _hp_row_unc(person)) for person in rows)


def _ricoh_mail_locked(body: bytes) -> bool:
    """The mail script is present, and the server fields were not included for this guest."""
    text = body.decode("utf-8", "replace").lower()
    if "smtp" not in text:
        return False
    for name in ("smtpsendport", "smtpportno", "smtpport", "smtpservername", "smtpserver", "smtpsendserver"):
        if f'name="{name}' in text or f"name='{name}" in text:
            return False
    return True


def _ricoh_mail_page(ip: str, user: str = "", password: str = "",
                     opener: Any = None) -> tuple[Any, str, bytes]:
    """The SMTP form. A session-limit page is the copier's own sentence, not a missing form."""
    opener = opener or _signed_opener(ip, user, password, "ricoh")
    last_exc: BaseException | None = None
    saw_lock = False
    saw_reply = False
    busy = ""
    pinned = str(getattr(opener, "trakori_ricoh_origin", "") or "")
    origins = ((pinned,) if pinned else ()) + tuple(
        origin for origin in _origins(ip, "ricoh") if origin != pinned
    )
    for origin in origins:
        for side in _ricoh_sides(opener):
            frame = f"{origin}/web/{side}/en/websys/webArch/mainFrame.cgi"
            url = f"{origin}/web/{side}/en/websys/deliMail/mailConfGet.cgi"
            # The password dialog leaves this session on another screen.
            # Opening the frame again brings the mail form back.
            for warm in (False, True):
                if warm:
                    try:
                        _request(opener, frame, "", "", basic=False)
                    except OSError:
                        continue
                try:
                    status, body = _request(opener, url, "", "", basic=False, referer=frame)
                except OSError as exc:
                    last_exc = exc
                    continue
                saw_reply = True
                if _ricoh_mail_view(body) or smtp_from_document(body):
                    opener.trakori_ricoh_origin = origin
                    return opener, url, body
                text = body.decode("utf-8", "replace")
                if _ricoh_busy(text):
                    busy = _ricoh_notice(text) or (
                        "No. of users accessing the server exceeds the maximum allowable limit. "
                        "Please try again later."
                    )
                    continue
                notice = _ricoh_notice(text)
                if notice:
                    busy = notice
                    continue
                if _ricoh_mail_locked(body):
                    saw_lock = True
                    continue
                if status >= 400:
                    continue
    if busy:
        raise ValueError(busy)
    if saw_lock:
        raise ValueError(_locked_message("ricoh", "mail", opener, ip))
    if not saw_reply:
        raise ValueError(_no_answer(last_exc))
    raise ValueError("The copier answered, but did not show its SMTP settings.")


def _ricoh_smtp(ip: str, user: str = "", password: str = "") -> dict[str, Any]:
    opener = _signed_opener(ip, user, password, "ricoh")
    origin = str(getattr(opener, "trakori_ricoh_origin", "") or f"http://{ip}")
    try:
        _session, url, body = _ricoh_mail_page(ip, user, password, opener)
        parts = urllib.parse.urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        view = _ricoh_mail_view(body) or smtp_from_document(body)
        if view is None:
            raise ValueError("The copier did not show its SMTP settings.")
        return view
    finally:
        _ricoh_logout(opener, origin)


_RICOH_MAIL_FIELDS = {
    "host": ("smtpServerNameIn", "smtpServerName", "smtpServer", "smtpSendServer", "smtpSvrName"),
    "port": ("smtpPortNoIn", "smtpPortNo", "smtpPort", "smtpSendPort", "smtpSvrPort"),
    "user": ("smtpAccountName", "smtpAuthUser", "smtpUserName", "smtpUser"),
    "password": ("smtpAccountPasswd", "smtpAuthPassword", "smtpAuthPasswd", "smtpPassword", "smtpPasswd"),
    "reply": ("adminMailAddress", "adminEmailAddr", "adminMailAddr", "mailAddress", "senderAddress"),
    "auth": ("smtpAuth", "smtpAuthentication"),
    "security": ("smtpOverSSL", "smtpEncryption", "smtpAuthEncryption", "smtpUseSsl", "smtpSsl", "useSecureConnection"),
}


def _ricoh_fold(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _ricoh_bool(wanted: str) -> str | None:
    """smtpOverSSL and smtpAuth are true or false on this mail form."""
    text = _norm(wanted)
    if text in {"1", "true", "on", "yes", "ssl", "tls", "starttls"}:
        return "true"
    if text in {"0", "false", "off", "no", "none"}:
        return "false"
    return None


def _ricoh_password_field(inputs: dict[str, str]) -> str:
    found = _ricoh_pick(inputs, _RICOH_MAIL_FIELDS["password"])
    if found:
        return found
    for name in inputs:
        folded = _ricoh_fold(name)
        if any(skip in folded for skip in ("pop", "fax", "imap", "mirs", "confirm")):
            continue
        if folded.endswith("2"):
            continue
        if "smtp" in folded and any(word in folded for word in ("pass", "pwd", "secret")):
            return name
    return ""


def _ricoh_password_confirm(inputs: dict[str, str], field: str) -> str:
    folded = {_ricoh_fold(name): name for name in inputs}
    for suffix in ("2", "confirm", "Confirm"):
        found = folded.get(_ricoh_fold(field + suffix))
        if found:
            return found
    return ""


def _ricoh_pick(inputs: dict[str, str], names: tuple[str, ...]) -> str:
    folded: dict[str, str] = {}
    for key in inputs:
        folded.setdefault(_ricoh_fold(key), key)
    for name in names:
        found = folded.get(_ricoh_fold(name))
        if found:
            return found
    return ""


def _ricoh_fill(inputs: dict[str, str], names: tuple[str, ...], value: str) -> None:
    wanted = {_ricoh_fold(name) for name in names}
    for key in list(inputs):
        if _ricoh_fold(key) in wanted:
            inputs[key] = value


def _ricoh_mail_inputs(text: str) -> tuple[dict[str, str], str]:
    """The mail form. A generic server field is not the SMTP server."""
    form = _form(text)
    inputs = dict(form["inputs"])
    for name, value in form["passwords"]:
        inputs.setdefault(name, value)
    for names in _RICOH_MAIL_FIELDS.values():
        for name in names:
            if inputs.get(name):
                continue
            match = re.search(rf"""\b{re.escape(name)}\b\s*[:=]\s*["']([^"']*)["']""", text)
            if match and match.group(1):
                inputs[name] = match.group(1)
    return inputs, form["action"]


def _ricoh_mail_view(body: bytes) -> dict[str, Any] | None:
    text = _text(body)
    if not text or "smtp" not in text.lower():
        return None
    inputs, _action = _ricoh_mail_inputs(text)
    host_field = _ricoh_pick(inputs, _RICOH_MAIL_FIELDS["host"])
    if not host_field:
        return None
    view = {
        "host": inputs.get(host_field, ""),
        "port": "", "user": "", "reply": "", "security": "", "auth": "",
        "password": "", "password_set": False,
    }
    for role in ("port", "user", "reply", "security", "auth"):
        field = _ricoh_pick(inputs, _RICOH_MAIL_FIELDS[role])
        if field:
            view[role] = inputs.get(field, "")
    view["security"] = _ricoh_security_name(str(view.get("security") or ""))
    view["auth"] = _ricoh_auth_name(str(view.get("auth") or ""))
    secret_field = _ricoh_password_field(inputs)
    if secret_field:
        view["password"] = kept_password(inputs.get(secret_field, ""))
        # This page leaves the password box blank after a save.
        view["password_set"] = True
    elif str(view.get("auth") or "").lower() in {"true", "on", "1", "yes"}:
        view["password_set"] = True
    return view


def _ricoh_security_name(value: str) -> str:
    """smtpOverSSL is true or false. The Scans form uses Off and TLS."""
    text = str(value or "").strip()
    flag = _ricoh_bool(text)
    if flag == "true":
        return "TLS"
    if flag == "false":
        return "Off"
    return text


def _ricoh_auth_name(value: str) -> str:
    text = str(value or "").strip()
    flag = _ricoh_bool(text)
    if flag == "true":
        return "On"
    if flag == "false":
        return "Off"
    return text


def _ricoh_choice(text: str, field: str, wanted: str) -> str | None:
    """A select keeps its own option value. STARTTLS stays the copier's code for it."""
    match = re.search(
        rf"""<select\b[^>]*name=["']{re.escape(field)}["'][^>]*>[\s\S]*?</select>""",
        text, re.I,
    )
    if not match:
        return None
    options = []
    for option in re.findall(r"<option\b[\s\S]*?</option>", match.group(0), re.I):
        options.append((_attr(option, "value"), _plain(option)))
    wanted_norm = _norm(wanted)
    for value, label in options:
        if _norm(value) == wanted_norm or _norm(label) == wanted_norm:
            return value
    aliases = {
        "off": ("0", "off", "none", "inactive"),
        "none": ("0", "off", "none", "inactive"),
        "on": ("1", "on", "active"),
        "starttls": ("1", "starttls", "tls"),
        "tls": ("1", "starttls", "tls"),
        "ssl": ("2", "ssl"),
    }
    for value, label in options:
        if _norm(value) in aliases.get(wanted_norm, ()) or _norm(label) in aliases.get(wanted_norm, ()):
            return value
    return None


def _ricoh_mail_fill(text: str, changes: dict[str, str]) -> tuple[dict[str, str], str]:
    """Put the typed server, port, account, and security onto this mail form."""
    inputs, action = _ricoh_mail_inputs(text)
    host_field = _ricoh_pick(inputs, _RICOH_MAIL_FIELDS["host"])
    if not host_field:
        raise ValueError("This Ricoh mail page did not show an SMTP server field.")
    host = str(changes.get("host") or "").strip()
    if host:
        _ricoh_fill(inputs, _RICOH_MAIL_FIELDS["host"], host)
    for role in ("port", "user", "reply"):
        raw = str(changes.get(role) or "").strip()
        if raw:
            _ricoh_fill(inputs, _RICOH_MAIL_FIELDS[role], raw)
    for role in ("auth", "security"):
        raw = str(changes.get(role) or "").strip()
        field = _ricoh_pick(inputs, _RICOH_MAIL_FIELDS[role])
        if not raw or not field:
            continue
        choice = _ricoh_choice(text, field, raw)
        if choice is not None:
            inputs[field] = choice
        else:
            flag = _ricoh_bool(raw)
            if flag is not None:
                inputs[field] = flag
    if str(changes.get("user") or "").strip() and _ricoh_pick(inputs, _RICOH_MAIL_FIELDS["auth"]):
        auth_field = _ricoh_pick(inputs, _RICOH_MAIL_FIELDS["auth"])
        if not str(changes.get("auth") or "").strip():
            inputs[auth_field] = "true"
    return inputs, action


def _ricoh_drop_mail_password(inputs: dict[str, str], secret: str) -> None:
    """The main save never carries the password. The dialog already sent it."""
    secret_field = _ricoh_password_field(inputs)
    if secret:
        kind = _ricoh_pick(inputs, ("passwdKind",))
        if kind:
            inputs[kind] = "SMTP"
        else:
            inputs["passwdKind"] = "SMTP"
    if not secret_field:
        return
    inputs.pop(secret_field, None)
    confirm = _ricoh_password_confirm(inputs, secret_field)
    if confirm:
        inputs.pop(confirm, None)
    for name in list(inputs):
        if name.lower() == f"wk_{secret_field.lower()}":
            inputs.pop(name, None)


def _ricoh_smtp_write(ip: str, user: str, password: str, changes: dict[str, str],
                      printer: dict[str, Any]) -> dict[str, Any]:
    """Save SMTP on the Ricoh mail form, then read that same session back."""
    del printer
    opener = _signed_opener(ip, user, password, "ricoh")
    origin = str(getattr(opener, "trakori_ricoh_origin", "") or f"http://{ip}")
    try:
        _opener, url, body = _ricoh_mail_page(ip, user, password, opener)
        parts = urllib.parse.urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        text = body.decode("utf-8", "replace")
        inputs, action = _ricoh_mail_fill(text, changes)
        secret = str(changes.get("password") or "").strip()
        if secret:
            # The password is a separate dialog. The main save has no password field.
            _ricoh_smtp_password(opener, url, str(inputs.get("wimToken") or ""), secret)
            try:
                _opener, fresh_url, fresh_body = _ricoh_mail_page(ip, user, password, opener)
            except ValueError:
                fresh_url, fresh_body = "", b""
            if fresh_body:
                url = fresh_url
                text = fresh_body.decode("utf-8", "replace")
                inputs, action = _ricoh_mail_fill(text, changes)
        _ricoh_drop_mail_password(inputs, secret)
        target = urllib.parse.urljoin(url, action) if action else url
        if "mailConfGet.cgi" in target:
            target = target.replace("mailConfGet.cgi", "mailConfSet.cgi")
        try:
            status, _reply = _request(
                opener, target, "", "", urllib.parse.urlencode(inputs).encode(),
                "application/x-www-form-urlencoded", basic=False, referer=url,
            )
        except OSError as exc:
            raise ValueError("The copier did not keep the SMTP server.") from exc
        if status >= 400:
            raise ValueError("The copier did not keep the SMTP server.")
        _opener, _url, checked_body = _ricoh_mail_page(ip, user, password, opener)
        checked = _ricoh_mail_view(checked_body) or smtp_from_document(checked_body)
        if checked is None:
            raise ValueError("The copier answered, but did not show its SMTP settings.")
        if secret:
            # The mail page does not send the password back. The server and port are the check.
            checked["password"] = ""
            checked["password_set"] = True
        confirm_written(checked, changes)
        return checked
    finally:
        _ricoh_logout(opener, origin)


def _ricoh_smtp_password(opener: Any, page_url: str, wim_token: str, password: str) -> None:
    """The SMTP password dialog. passwd1 and passwd2 are the same Base64 value."""
    base = page_url.rsplit("/", 1)[0] + "/"
    target = urllib.parse.urljoin(base, "mailConfSetPasswd.cgi")
    referer = urllib.parse.urljoin(base, "mailConfGetPasswd.cgi")
    token = wim_token
    try:
        status, dialog = _request(opener, referer, "", "", basic=False, referer=page_url, timeout=15)
    except OSError:
        status, dialog = 0, b""
    if status and status < 400 and dialog:
        fresh = _field(dialog.decode("utf-8", "replace"), "wimToken")
        if fresh:
            token = fresh
    coded = base64.b64encode(password.encode("utf-8")).decode("ascii")
    fields = [
        ("wimToken", token),
        ("title", "PASSWD_CHANGE"),
        ("passwdKind", "SMTP"),
        ("guidance", "SSL_G"),
        ("paramControl", ""),
        ("sessionControl", ""),
        ("methodName", "mailConfGetPasswd"),
        ("passwd1wk", ""),
        ("passwd1", coded),
        ("passwd2wk", ""),
        ("passwd2", coded),
    ]
    parts = urllib.parse.urlsplit(page_url)
    try:
        status, _body = _request(
            opener, target, "", "", urllib.parse.urlencode(fields).encode(),
            "application/x-www-form-urlencoded", basic=False, referer=referer, timeout=15,
            extra={"Origin": f"{parts.scheme}://{parts.netloc}"},
        )
    except OSError as exc:
        raise ValueError("The copier did not keep the SMTP password.") from exc
    if status >= 400:
        raise ValueError("The copier did not keep the SMTP password.")


def _hp_mail_page(ip: str, user: str = "", password: str = "") -> tuple[Any, str, bytes]:
    opener = _signed_opener(ip, user, password, "hp")
    last_exc: BaseException | None = None
    saw_lock = False
    saw_missing = False
    saw_reply = False
    for origin in _origins(ip, "hp"):
        url = f"{origin}/hp/device/BasicSend/Index"
        try:
            status, body = _request(opener, url, "", "", basic=False)
        except OSError as exc:
            last_exc = exc
            continue
        saw_reply = True
        if status == 404:
            saw_missing = True
            continue
        if _hp_locked(body) or status in (301, 302, 303, 307, 308):
            saw_lock = True
            continue
        if smtp_from_document(body):
            return opener, url, body
    if saw_lock:
        raise ValueError(_locked_message("hp", "mail", opener, ip))
    if saw_missing:
        raise ValueError(_HP_NEWER)
    if not saw_reply:
        raise ValueError(_no_answer(last_exc))
    raise ValueError("The copier answered, but did not show its SMTP settings.")


def _hp_smtp(ip: str, user: str = "", password: str = "") -> dict[str, Any]:
    """The Scan to Email server, plus the wizard fields the table leaves out."""
    opener, url, body = _hp_smtp_edit(ip, user, password)
    text = body.decode("utf-8", "replace")
    servers = _hp_smtp_servers(text)
    first = servers[0] if servers else {}
    view = {
        "host": first.get("name", ""),
        "port": first.get("port", ""),
        "user": "",
        "reply": "",
        "security": "",
        "auth": "",
        "password": "",
        "password_set": False,
    }
    if first.get("id") and "FormButtonEditSmtpServer" in text:
        found = _hp_smtp_wizard_view(opener, url, text, first["id"])
        for role in ("host", "port", "user", "security", "auth", "password"):
            if found.get(role):
                view[role] = found[role]
        if found.get("password_set"):
            view["password_set"] = True
        if found.get("reply"):
            view["reply"] = str(found.get("reply") or "")
        try:
            _fresh_url, text = _hp_smtp_edit_page(opener, url)
        except ValueError:
            pass
    view["reply"] = _hp_sender(text, str(view.get("user") or ""))
    return view


def _hp_from_address(text: str) -> str:
    """Default From on the Scan to Email page. That is the sender email."""
    value = _field(text, "EmailFromAddress").strip()
    return value if "@" in value else ""


def _hp_sender_mode(text: str) -> str:
    """True when Scan to Email sends as the signed-in user. False is Default From."""
    match = re.search(
        r'<select\b[^>]*(?:name|id)=["\']UseSignedInUserAsSender["\'][\s\S]*?</select>',
        text or "", re.I,
    )
    if not match:
        return ""
    chosen = ""
    for option in re.findall(r"<option\b[^>]*>", match.group(0), re.I):
        if not chosen or re.search(r"\bselected\b", option, re.I):
            chosen = _attr(option, "value")
            if re.search(r"\bselected\b", option, re.I):
                break
    return chosen


def _hp_sender(text: str, user: str = "") -> str:
    """The address the HP puts on the scan. Default From wins when that box is filled."""
    found = _hp_from_address(text)
    if found:
        return found
    account = str(user or "").strip()
    if "@" in account:
        return account
    return ""


def _hp_save_sender(opener: Any, url: str, text: str, sender: str) -> None:
    """Write Default From on the Scan to Email page. The SMTP wizard does not carry it."""
    address = str(sender or "").strip()
    if "@" not in address or "EmailFromAddress" not in text:
        return
    if _hp_from_address(text).lower() == address.lower() and _hp_sender_mode(text).lower() != "true":
        return
    fields = _hp_wizard_pairs(text)
    _hp_pair_set(fields, "EmailFromAddress", address)
    if "FromEditable" in text:
        _hp_pair_set(fields, "FromEditable", "on")
    if "UseSignedInUserAsSender" in text:
        _hp_pair_set(fields, "UseSignedInUserAsSender", "False")
    _hp_pair_pop(fields, "FormButtonAddSmtpServer", "FormButtonEditSmtpServer", "FormButtonDeleteSmtpServer")
    fields.append(("FormButtonSubmit", _hp_button(text, "FormButtonSubmit", "Apply")))
    _page_url, page = _hp_wizard_post(opener, url, text, fields)
    saved = page.decode("utf-8", "replace")
    bad = _hp_summary_bad(saved)
    if bad:
        raise ValueError(bad)
    if _hp_from_address(saved).lower() != address.lower():
        _opener, _url, fresh = _hp_smtp_edit_page(opener, url)
        if _hp_from_address(fresh).lower() != address.lower():
            raise ValueError("The copier did not keep the sender email.")


def _hp_smtp_edit_page(opener: Any, url: str) -> tuple[Any, str]:
    status, body = _request(opener, url, "", "", basic=False)
    if status >= 400 or not body or _hp_locked(body):
        raise ValueError("The copier answered, but did not show its SMTP settings.")
    return url, body.decode("utf-8", "replace")


def _hp_checked(text: str, name: str) -> bool | None:
    """True or false when the box is on the page. None when this step has no such box."""
    wanted = name.lower()
    seen = False
    checked = False
    for tag in re.findall(r"<input\b[^>]*>", text or "", re.I):
        if (_attr(tag, "name") or "").lower() != wanted:
            continue
        seen = True
        if re.search(r"\bchecked\b", tag, re.I):
            checked = True
    if not seen:
        return None
    return checked


def _hp_smtp_take_step(view: dict[str, Any], text: str) -> None:
    """Copy the server, security, sign-in, and mail account from one wizard step."""
    form = _hp_mail_form(text)
    pairs = _hp_wizard_pairs(text)
    for name, value in pairs:
        folded = _hp_fold(name)
        raw = str(value or "").strip()
        if not raw:
            continue
        if folded in _HP_SMTP_HOST and not view.get("host"):
            view["host"] = raw
        elif folded in _HP_SMTP_PORT and not view.get("port"):
            view["port"] = raw
        elif folded in {"credentialusername", "smtpusername", "smtpuser"}:
            view["user"] = raw
        elif folded == "emailfromaddress" and "@" in raw:
            view["reply"] = raw
    ssl = _hp_checked(form, "UseSsl")
    if ssl is True:
        view["security"] = "TLS"
    elif ssl is False:
        view["security"] = "Off"
    auth = _hp_pair_get(pairs, "SmtpAuthentication")
    if auth == "1":
        view["auth"] = "On"
    elif auth == "0":
        view["auth"] = "Off"
    if "CredentialPassword" in form or "CredentialUserName" in form:
        secret = kept_password(_hp_pair_get(pairs, "CredentialPassword"))
        if secret:
            view["password"] = secret
        view["password_set"] = True
        if view.get("user") and not view.get("auth"):
            view["auth"] = "On"


def _hp_smtp_wizard_cancel(opener: Any, page_url: str, page: bytes) -> None:
    """Leave the wizard without Finish, so a pull does not save the server."""
    text = page.decode("utf-8", "replace")
    form = _hp_mail_form(text)
    if 'id="SmtpTable"' in form or "FormButtonEditSmtpServer" in form:
        return
    button = ""
    if "FormButtonWizardCancel" in form:
        button = "FormButtonWizardCancel"
    elif "FormButtonCancel" in form:
        button = "FormButtonCancel"
    if not button:
        return
    fields = _hp_wizard_pairs(text)
    _hp_pair_pop(fields, "FormButtonNext", "FormButtonFinish", "SmtpSendTestEmail")
    fields.append((button, _hp_button(form, button, "Cancel")))
    try:
        _hp_wizard_post(opener, page_url, text, fields)
    except ValueError:
        return


def _hp_smtp_wizard_view(opener: Any, url: str, text: str, server_id: str) -> dict[str, Any]:
    """Open the saved server, read each step, then cancel. Finish is not pressed."""
    fields = _hp_wizard_fields(text)
    fields["FilterUsage"] = fields.get("FilterUsage") or "SendToEmail"
    fields["SmtpServerContractId"] = server_id
    fields["FormButtonEditSmtpServer"] = _hp_button(text, "FormButtonEditSmtpServer", "Edit...")
    page_url, page = _hp_wizard_post(opener, url, text, fields)
    view: dict[str, Any] = {
        "host": "", "port": "", "user": "", "reply": "", "security": "", "auth": "",
        "password": "", "password_set": False,
    }
    try:
        for _step in range(12):
            page_text = page.decode("utf-8", "replace")
            bad = _hp_summary_bad(page_text)
            if bad:
                raise ValueError(bad)
            _hp_smtp_take_step(view, page_text)
            form = _hp_mail_form(page_text)
            if 'id="SmtpTable"' in form and "FormButtonEditSmtpServer" in form:
                break
            if _hp_terminal_step(form) or not _hp_visible_next(form):
                break
            step_fields = _hp_wizard_pairs(page_text)
            _hp_pair_pop(step_fields, "SmtpSendTestEmail", "FormButtonPrevious", "FormButtonWizardCancel", "FormButtonFinish")
            step_fields.append(("FormButtonNext", "Next"))
            page_url, page = _hp_wizard_post(opener, page_url, page_text, step_fields)
        else:
            raise ValueError("The copier did not show its SMTP settings.")
    finally:
        _hp_smtp_wizard_cancel(opener, page_url, page)
    return view


def _hp_smtp_servers(text: str) -> list[dict[str, str]]:
    """Rows of the Outgoing Email Servers table on BasicSend/Edit."""
    rows: list[dict[str, str]] = []
    match = re.search(r'id="SmtpTable".*?</table>', text, re.S)
    if not match:
        return rows
    for row in re.findall(r"<tr>(.*?)</tr>", match.group(0), re.S):
        if "SmtpServerName_" not in row:
            continue
        found = (
            re.search(r'name="SmtpServerContractId"[^>]*value="([^"]*)"', row)
            or re.search(r'value="([^"]*)"[^>]*name="SmtpServerContractId"', row)
        )
        rows.append({
            "id": found.group(1) if found else "",
            "name": _hp_smtp_cell(row, "SmtpServerName"),
            "port": _hp_smtp_cell(row, "SmtpPort"),
            "usage": _hp_smtp_cell(row, "SmtpUsage"),
        })
    return rows


def _hp_smtp_cell(row: str, prefix: str) -> str:
    item = re.search(rf'id="{prefix}_\d+"[^>]*>(.*?)</td>', row, re.S)
    if not item:
        return ""
    return html.unescape(re.sub(r"<[^>]+>", "", item.group(1)).strip())


_HP_SMTP_HOST = {"smtpservername", "servername", "smtpserveraddress", "serveraddress"}
_HP_SMTP_PORT = {"smtpport", "smtpserverport", "serverport", "port", "portnumber", "smtpportnumber", "smtpportno"}


def _hp_smtp_write(ip: str, user: str, password: str, changes: dict[str, str],
                   printer: dict[str, Any]) -> dict[str, Any]:
    """Save SMTP through the Scan to Email wizard, then read the server table."""
    opener, url, body = _hp_smtp_edit(ip, user, password)
    text = body.decode("utf-8", "replace")
    host = str(changes.get("host") or "").strip()
    if not host:
        raise ValueError("The copier did not keep the SMTP server.")
    servers = _hp_smtp_servers(text)
    fields = _hp_wizard_fields(text)
    fields["FilterUsage"] = fields.get("FilterUsage") or "SendToEmail"
    same = next((row for row in servers if row["name"].lower() == host.lower() and row["id"]), None)
    current = same or next((row for row in servers if row["id"]), None)
    if current:
        fields["SmtpServerContractId"] = current["id"]
        fields["FormButtonEditSmtpServer"] = _hp_button(text, "FormButtonEditSmtpServer", "Edit...")
    else:
        fields["FormButtonAddSmtpServer"] = _hp_button(text, "FormButtonAddSmtpServer", "Add...")
    page_url, page = _hp_wizard_post(opener, url, text, fields)
    saw_name = False
    finished = False
    last_step = ""
    for _step in range(12):
        page_text = page.decode("utf-8", "replace")
        bad = _hp_summary_bad(page_text)
        if bad:
            raise ValueError(bad)
        form = _hp_mail_form(page_text)
        if "id=\"SmtpTable\"" in form and "FormButtonEditSmtpServer" in form:
            break
        if "SmtpWizard" not in form and "FormButtonFinish" not in form and not _hp_visible_next(form):
            finished = True
            break
        step_fields = _hp_wizard_pairs(page_text)
        last_step = _hp_pair_get(step_fields, "StepId") or last_step
        if _hp_smtp_fill(step_fields, page_text, changes):
            saw_name = True
        _hp_wizard_tune(step_fields, form, changes)
        # The last step greys out Next. Finish is the commit, including when that
        # greyed Next is still on the page. Earlier steps keep Next.
        if _hp_visible_next(form) and not _hp_terminal_step(form):
            step_fields.append(("FormButtonNext", "Next"))
            page_url, page = _hp_wizard_post(opener, page_url, page_text, step_fields)
            continue
        if "FormButtonFinish" not in form:
            break
        _hp_pair_pop(step_fields, "SmtpSendTestEmail", "FormButtonPrevious", "FormButtonWizardCancel")
        if not _hp_pair_get(step_fields, "FilterUsage"):
            step_fields.append(("FilterUsage", "SendToEmail"))
        if not _hp_pair_get(step_fields, "StepBackController"):
            step_fields.append(("StepBackController", "BasicSend"))
        if not _hp_pair_get(step_fields, "StepBackAction"):
            step_fields.append(("StepBackAction", "Edit"))
        if not _hp_pair_get(step_fields, "StepBackAnchor"):
            step_fields.append(("StepBackAnchor", "SmtpListSectionId"))
        if any(name == "SmtpTestEmailTo" for name, _value in step_fields):
            _hp_pair_set(step_fields, "SmtpTestEmailTo", "")
        step_fields.append(("FormButtonFinish", _hp_button(form, "FormButtonFinish", "Finish")))
        page_url, page = _hp_wizard_post(opener, page_url, page_text, step_fields)
        finished = True
        break
    else:
        raise ValueError(_hp_wizard_stuck(last_step))
    if not saw_name:
        raise ValueError("This HP mail page did not show an SMTP server field.")
    if not finished:
        raise ValueError(_hp_wizard_stuck(last_step))
    result_text = page.decode("utf-8", "replace")
    bad = _hp_summary_bad(result_text)
    if bad:
        raise ValueError(bad)
    kept = _hp_smtp_kept(result_text, host) if _hp_smtp_saved(result_text, host) else None
    if kept is None:
        _opener, _url, body = _hp_smtp_edit(ip, user, password)
        kept = _hp_smtp_kept(body.decode("utf-8", "replace"), host)
    if kept is None:
        raise ValueError("The copier did not keep the SMTP server.")
    sender = str(changes.get("reply") or "").strip()
    reply = ""
    if sender:
        _opener, edit_url, edit_body = _hp_smtp_edit(ip, user, password)
        edit_text = edit_body.decode("utf-8", "replace")
        _hp_save_sender(_opener, edit_url, edit_text, sender)
        _edit_url, fresh = _hp_smtp_edit_page(_opener, edit_url)
        reply = _hp_sender(fresh, str(changes.get("user") or ""))
        if reply.lower() != sender.lower():
            raise ValueError("The copier did not keep the sender email.")
    checked = {
        "host": kept["name"],
        "port": kept["port"],
        "user": "", "reply": reply, "security": "", "auth": "",
        "password": "",
        "password_set": bool(str(changes.get("password") or "").strip()),
    }
    confirm_written(checked, changes)
    return checked


def _hp_smtp_edit(ip: str, user: str, password: str) -> tuple[Any, str, bytes]:
    opener = _signed_opener(ip, user, password, "hp")
    last_exc: BaseException | None = None
    saw_lock = False
    saw_missing = False
    saw_reply = False
    for origin in _origins(ip, "hp"):
        url = f"{origin}/hp/device/BasicSend/Edit?jsAnchor=SmtpListSectionId"
        try:
            status, body = _request(opener, url, "", "", basic=False)
        except OSError as exc:
            last_exc = exc
            continue
        saw_reply = True
        if status == 404:
            saw_missing = True
            continue
        if _hp_locked(body) or status in (301, 302, 303, 307, 308):
            saw_lock = True
            continue
        text = body.decode("utf-8", "replace")
        if 'id="SmtpTable"' in text or "FormButtonAddSmtpServer" in text:
            return opener, url, body
    if saw_lock:
        raise ValueError(_locked_message("hp", "mail", opener, ip))
    if saw_missing:
        raise ValueError(_HP_NEWER)
    if not saw_reply:
        raise ValueError(_no_answer(last_exc))
    raise ValueError("The copier answered, but did not show its SMTP settings.")


def _hp_mail_form(text: str) -> str:
    """The Scan to Email form. The page header has a search form in front of it."""
    forms = re.findall(r"<form\b[\s\S]*?</form>", text, re.I)
    for form in forms:
        if "SmtpWizard" in form:
            return form
    for form in forms:
        if any(mark in form for mark in (
            "FormButtonAddSmtpServer", "FormButtonEditSmtpServer", "FormButtonNext",
            "FormButtonFinish", 'id="SmtpTable"', "SmtpServerName", "SmtpServerAddress",
        )):
            return form
    return forms[-1] if forms else text


def _hp_wizard_fields(text: str) -> dict[str, str]:
    """List-page fields. The wizard itself is replayed as ordered pairs."""
    fields: dict[str, str] = {}
    for name, value in _hp_wizard_pairs(text):
        fields[name] = value
    return fields


def _hp_wizard_pairs(text: str) -> list[tuple[str, str]]:
    """Fields the browser would submit, in order. Shared checkbox names stay separate."""
    form = _hp_mail_form(text)
    pairs: list[tuple[str, str]] = []
    for tag in re.findall(r"<input\b[^>]*>", form, re.I):
        name = _attr(tag, "name")
        kind = (_attr(tag, "type") or "text").lower()
        if not name or name.startswith("FormButton") or kind in {"submit", "button", "image", "reset"}:
            continue
        if _hp_disabled(tag):
            continue
        if kind in {"checkbox", "radio"}:
            if not re.search(r"\bchecked\b", tag, re.I):
                continue
            pairs.append((name, _attr(tag, "value") or "on"))
            continue
        if kind == "file":
            continue
        pairs.append((name, _attr(tag, "value")))
    seen = {name for name, _value in pairs}
    for select in re.findall(r"<select\b[\s\S]*?</select>", form, re.I):
        open_tag = re.search(r"<select\b[^>]*>", select, re.I)
        name = _attr(open_tag.group(0), "name") if open_tag else ""
        if not name or name in seen or (open_tag and _hp_disabled(open_tag.group(0))):
            continue
        chosen = ""
        first = ""
        for option in re.findall(r"<option\b[^>]*>", select, re.I):
            value = _attr(option, "value")
            if not first:
                first = value
            if not chosen or re.search(r"\bselected\b", option, re.I):
                chosen = value
                if re.search(r"\bselected\b", option, re.I):
                    break
        pairs.append((name, chosen or first))
        seen.add(name)
    return pairs


def _hp_pair_get(pairs: list[tuple[str, str]], name: str, default: str = "") -> str:
    for key, value in pairs:
        if key == name:
            return value
    return default


def _hp_pair_set(pairs: list[tuple[str, str]], name: str, value: str) -> None:
    kept: list[tuple[str, str]] = []
    placed = False
    for key, old in pairs:
        if key != name:
            kept.append((key, old))
            continue
        if not placed:
            kept.append((name, value))
            placed = True
    if not placed:
        kept.append((name, value))
    pairs[:] = kept


def _hp_pair_pop(pairs: list[tuple[str, str]], *names: str) -> None:
    drop = set(names)
    pairs[:] = [(key, value) for key, value in pairs if key not in drop]


def _hp_button(text: str, name: str, default: str) -> str:
    tag = re.search(rf"<input\b[^>]*name=[\"']{re.escape(name)}[\"'][^>]*>", text, re.I)
    if tag is None:
        tag = re.search(rf"<input\b[^>]*id=[\"']{re.escape(name)}[\"'][^>]*>", text, re.I)
    if tag is None:
        return default
    return _attr(tag.group(0), "value") or default


def _hp_disabled(tag: str) -> bool:
    """A browser leaves disabled controls out of the post."""
    if re.search(r"\bdisabled\b", tag, re.I):
        return True
    return "disabled" in _attr(tag, "class").lower().split()


def _hp_visible_next(form: str) -> bool:
    """True when the page has an enabled Next button. Apply and a greyed Next do not count."""
    for tag in re.findall(r"<input\b[^>]*>", form, re.I):
        if (_attr(tag, "name") or _attr(tag, "id")) != "FormButtonNext":
            continue
        if _hp_disabled(tag):
            continue
        if (_attr(tag, "value") or "").strip().lower() == "next":
            return True
    return False


def _hp_terminal_step(form: str) -> bool:
    """The summary step carries the test address and the credential boxes."""
    return "CredentialPassword" in form or "SmtpTestEmailTo" in form


def _hp_smtp_kept(text: str, host: str) -> dict[str, str] | None:
    return next(
        (row for row in _hp_smtp_servers(text) if row["name"].lower() == host.lower()),
        None,
    )


def _hp_smtp_saved(text: str, host: str) -> bool:
    """The result page shows the success banner and the server in the table."""
    return "message-success" in text and _hp_smtp_kept(text, host) is not None


def _hp_wizard_stuck(step: str) -> str:
    if step:
        return f"The copier did not keep the SMTP server. The wizard stopped on step {step}."
    return "The copier did not keep the SMTP server."


def _hp_fold(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _hp_smtp_fill(fields: list[tuple[str, str]], text: str, changes: dict[str, str]) -> bool:
    """Put the server and port into the wizard step that actually has those boxes."""
    host = str(changes.get("host") or "").strip()
    port = str(changes.get("port") or "").strip()
    filled = False
    form = _hp_mail_form(text)
    for tag in re.findall(r"<input\b[^>]*>", form, re.I):
        name = _attr(tag, "name") or _attr(tag, "id")
        if not name or name.startswith("FormButton") or _hp_disabled(tag):
            continue
        folded = _hp_fold(name)
        ident = _hp_fold(_attr(tag, "id"))
        if host and (folded in _HP_SMTP_HOST or ident in _HP_SMTP_HOST):
            _hp_pair_set(fields, name, host)
            filled = True
        elif port and (folded in _HP_SMTP_PORT or ident in _HP_SMTP_PORT):
            _hp_pair_set(fields, name, port)
            filled = True
    if port:
        for select in re.findall(r"<select\b[\s\S]*?</select>", form, re.I):
            open_tag = re.search(r"<select\b[^>]*>", select, re.I)
            name = _attr(open_tag.group(0), "name") if open_tag else ""
            if name and _hp_fold(name) in _HP_SMTP_PORT:
                _hp_pair_set(fields, name, port)
                filled = True
    account = str(changes.get("user") or "").strip()
    secret = str(changes.get("password") or "").strip()
    auth = str(changes.get("auth") or "").strip().lower()
    wants_stored = auth in {"on", "yes", "true", "1", "smtp"}
    user_fields = {"smtpusername", "smtpuser"}
    password_fields = {"smtppassword", "smtppasswd"}
    if wants_stored:
        user_fields.add("credentialusername")
        password_fields.add("credentialpassword")
    names = [name for name, _value in fields]
    if account and any(_hp_fold(name) in user_fields for name in names):
        for name in names:
            if _hp_fold(name) in user_fields:
                _hp_pair_set(fields, name, account)
    elif account:
        for tag in re.findall(r"<input\b[^>]*>", text, re.I):
            name = _attr(tag, "name") or _attr(tag, "id")
            if name and not _hp_disabled(tag) and _hp_fold(name) in user_fields:
                _hp_pair_set(fields, name, account)
    if secret:
        for tag in re.findall(r"<input\b[^>]*>", text, re.I):
            name = _attr(tag, "name") or _attr(tag, "id")
            if name and not _hp_disabled(tag) and _hp_fold(name) in password_fields:
                _hp_pair_set(fields, name, secret)
    _hp_choose_known_server(fields, text)
    return filled


def _hp_wizard_tune(fields: list[tuple[str, str]], form: str, changes: dict[str, str]) -> None:
    """Keep the pre-filled wizard choices, and answer the authentication step."""
    if any(name == "SmtpSelection" for name, _value in fields) and not _hp_pair_get(fields, "SmtpSelection"):
        _hp_pair_set(fields, "SmtpSelection", "1")
    auth = str(changes.get("auth") or "").strip().lower()
    wants_sign_in = auth in {"on", "yes", "true", "1", "smtp"}
    phrase = "requires authentication" if wants_sign_in else "does not require"
    _hp_choose_label(fields, form, phrase)
    if "SmtpAuthentication" in form and not any(name == "SmtpAuthentication" for name, _value in fields):
        _hp_pair_set(fields, "SmtpAuthentication", "1" if wants_sign_in else "0")
    if wants_sign_in and (str(changes.get("user") or "").strip() or str(changes.get("password") or "").strip()):
        _hp_choose_option(fields, form, "SmtpCredentials", "always use these credentials")
    for tag in re.findall(r"<input\b[^>]*>", form, re.I):
        name = _attr(tag, "name") or _attr(tag, "id")
        if not name or _hp_fold(name) != "verifyaccess":
            continue
        if re.search(r"\bchecked\b", tag, re.I):
            continue
        _hp_pair_set(fields, name, _attr(tag, "value") or "on")
    security = str(changes.get("security") or "").strip().lower()
    wants_ssl = security in {"tls", "ssl", "ssl/tls", "overssl", "starttls", "start tls", "on", "yes", "true", "1"}
    for tag in re.findall(r"<input\b[^>]*>", form, re.I):
        name = _attr(tag, "name") or _attr(tag, "id")
        if not name or _hp_fold(name) != "usessl":
            continue
        if wants_ssl:
            _hp_pair_set(fields, name, _attr(tag, "value") or "on")
        else:
            _hp_pair_pop(fields, name)
    _hp_pair_pop(fields, "SmtpSendTestEmail", "FormButtonBack", "FormButtonPrevious", "FormButtonWizardCancel")


def _hp_choose_label(fields: list[tuple[str, str]], form: str, phrase: str) -> None:
    wanted = phrase.lower()
    for label in re.findall(r"<label\b[^>]*>[\s\S]*?</label>", form, re.I):
        if wanted not in _plain(label).lower():
            continue
        target = _attr(label, "for")
        if not target:
            continue
        tag = re.search(rf"<input\b[^>]*id=[\"']{re.escape(target)}[\"'][^>]*>", form, re.I)
        if tag is None:
            continue
        name = _attr(tag.group(0), "name")
        if name:
            _hp_pair_set(fields, name, _attr(tag.group(0), "value"))
            return


def _hp_choose_option(fields: list[tuple[str, str]], form: str, name: str, phrase: str) -> None:
    for select in re.findall(r"<select\b[\s\S]*?</select>", form, re.I):
        open_tag = re.search(r"<select\b[^>]*>", select, re.I)
        if open_tag is None or _attr(open_tag.group(0), "name") != name:
            continue
        wanted = phrase.lower()
        for option in re.findall(r"<option\b[^>]*>[\s\S]*?</option>", select, re.I):
            if wanted not in _plain(option).lower():
                continue
            open_option = re.search(r"<option\b[^>]*>", option, re.I)
            if open_option is None:
                continue
            _hp_pair_set(fields, name, _attr(open_option.group(0), "value"))
            return


def _hp_choose_known_server(fields: list[tuple[str, str]], text: str) -> None:
    """The first wizard screen asks whether the address is already known."""
    for label in re.findall(r"<label\b[^>]*>[\s\S]*?</label>", text, re.I):
        words = _plain(label).lower()
        if "know" not in words or "not know" in words or "don't know" in words:
            continue
        if "server" not in words and "address" not in words and "smtp" not in words:
            continue
        target = _attr(label, "for")
        if not target:
            continue
        tag = re.search(rf"<input\b[^>]*id=[\"']{re.escape(target)}[\"'][^>]*>", text, re.I)
        if tag is None:
            continue
        name = _attr(tag.group(0), "name")
        if name:
            _hp_pair_set(fields, name, _attr(tag.group(0), "value"))
            return


def _hp_summary_bad(text: str) -> str:
    match = re.search(r'<div\b[^>]*id=["\']Summary["\'][^>]*>', text, re.I)
    if match is None or "message-error" not in match.group(0).lower():
        return ""
    block = text[match.start():match.start() + 600]
    title = re.search(r"<h2>(.*?)</h2>", block, re.S)
    return _plain(title.group(1)) if title else "The copier did not keep the SMTP server."


def _hp_wizard_post(opener: Any, page_url: str, text: str, fields: dict[str, str] | list[tuple[str, str]]) -> tuple[str, bytes]:
    form = _hp_mail_form(text)
    match = re.search(r"action=[\"']([^\"']*)", form, re.I)
    action = html.unescape(match.group(1)) if match else ""
    target = urllib.parse.urljoin(page_url, action) if action else page_url
    parts = urllib.parse.urlsplit(target)
    if isinstance(fields, dict):
        token = str(fields.get("CSRFToken") or _field(text, "CSRFToken") or "")
        if token:
            fields["CSRFToken"] = token
    else:
        token = _hp_pair_get(fields, "CSRFToken") or _field(text, "CSRFToken") or ""
        if token:
            _hp_pair_set(fields, "CSRFToken", token)
    extra = {"Origin": f"{parts.scheme}://{parts.netloc}"}
    if token:
        extra["CSRFToken"] = token
    try:
        opener.trakori_last_url = ""
        status, body = _request(
            opener, target, "", "", urllib.parse.urlencode(fields).encode(),
            "application/x-www-form-urlencoded", basic=False, referer=page_url, timeout=20,
            extra=extra,
        )
    except OSError as exc:
        raise ValueError("The copier did not keep the SMTP server.") from exc
    if status >= 400 or not body:
        raise ValueError("The copier did not keep the SMTP server.")
    landed = str(getattr(opener, "trakori_last_url", "") or "") or target
    return landed, body


def _kyocera_mail_links(text: str) -> list[str]:
    """Pages the Command Center menu opens for mail. Newer menus use a click, not a link."""
    found = []
    for href in re.findall(r"""[\w./~-]+\.htm""", text, re.I):
        if not re.search(r"smtp|email|e-mail", href, re.I):
            continue
        if href not in found:
            found.append(href)
    return found


def _kyocera_logged_out(body: bytes) -> bool:
    text = body.decode("utf-8", "replace").lower()
    return "forced to logout" in text or "<title>logout</title>" in text


def _kyocera_mail_bodies(opener: Any, url: str, body: bytes) -> list[bytes]:
    """The mail page, plus the model file it loads. The server name lives in that model."""
    pages = [body]
    text = body.decode("utf-8", "replace")
    here = urllib.parse.urlparse(url)
    for src in re.findall(r"""src=["']([^"']+\.model\.htm[^"']*)["']""", text, re.I):
        target = urllib.parse.urljoin(url, src)
        other = urllib.parse.urlparse(target)
        if other.netloc != here.netloc:
            continue
        try:
            status, extra = _request(opener, target, "", "", basic=False, referer=url)
        except OSError:
            continue
        if status < 400 and extra and not _kyocera_logged_out(extra):
            pages.append(extra)
    return pages


def _hostish(value: str) -> bool:
    text = (value or "").strip()
    return bool(text) and "." in text and "@" not in text and " " not in text


def _kyocera_plain(view: dict[str, Any] | None) -> dict[str, Any] | None:
    """Command Center stores On and STARTTLS as its own codes."""
    if not view:
        return view
    security = {
        "_smtp_tls": "STARTTLS",
        "_smtp_overssl": "SSL",
        "_mode_on": "On",
        "_mode_off": "Off",
    }
    auth = {"_mode_on": "On", "_mode_off": "Off"}
    if view.get("security") in security:
        view["security"] = security[view["security"]]
    if view.get("auth") in auth:
        view["auth"] = auth[view["auth"]]
    return view


def _kyocera_smtp_secret(text: str) -> tuple[str, bool]:
    """The SMTP login password only. POP and proxy passwords are other boxes."""
    found = False
    best = ""
    pairs = list(_js_values(text))
    form = _form(text)
    pairs.extend(form["passwords"])
    for name, value in form["inputs"].items():
        if _secret(name):
            pairs.append((name, value))
    for name, value in pairs:
        folded = re.sub(r"[^a-z0-9]", "", name.lower())
        if "pop" in folded or "proxy" in folded or "fax" in folded:
            continue
        if folded not in {"smtploginpassword", "smtploginpwd"} and not folded.endswith("smtploginpwd"):
            continue
        found = True
        kept = kept_password(value)
        if len(kept) > len(best):
            best = kept
    return best, found


def _kyocera_view(body: bytes) -> dict[str, Any] | None:
    """Read the mail server from the page, or from a model value whose name says SMTP."""
    view = smtp_from_document(body)
    if view and view.get("host"):
        secret, marked = _kyocera_smtp_secret(_text(body))
        view["password"] = secret
        view["password_set"] = marked or bool(secret)
        return _kyocera_plain(view)
    for role, key, value, secret in _fields(_text(body)):
        if role or secret or "smtp" not in key.lower() or not _hostish(value):
            continue
        if view is None:
            view = {
                "host": "", "port": "", "user": "", "reply": "", "security": "", "auth": "",
                "password": "", "password_set": False,
            }
        view["host"] = value.strip()
        return _kyocera_plain(view)
    return _kyocera_plain(view)


def _best_smtp(opener: Any, url: str, body: bytes) -> dict[str, Any] | None:
    """Prefer the page that names the mail server, and keep the longest mail password."""
    chosen = None
    secret = ""
    marked = False
    for piece in _kyocera_mail_bodies(opener, url, body):
        view = _kyocera_view(piece)
        if not view:
            continue
        kept = kept_password(str(view.get("password") or ""))
        if len(kept) > len(secret):
            secret = kept
        if view.get("password_set"):
            marked = True
        if chosen is None or (view.get("host") and not chosen.get("host")):
            chosen = view
    if chosen is None:
        return None
    if secret:
        chosen["password"] = secret
        chosen["password_set"] = True
    elif marked:
        chosen["password_set"] = True
    return chosen


def _js_string(text: str, index: int, quote: str) -> tuple[str, int]:
    """The characters inside one JavaScript quote, including an apostrophe written as \\'."""
    chars: list[str] = []
    while index < len(text):
        char = text[index]
        if char == "\\":
            if index + 1 >= len(text):
                break
            nxt = text[index + 1]
            mapped = {"n": "\n", "r": "\r", "t": "\t", "\\": "\\", "'": "'", '"': '"', "/": "/"}.get(nxt)
            if mapped is not None:
                chars.append(mapped)
                index += 2
                continue
            if nxt in {"u", "x"}:
                width = 4 if nxt == "u" else 2
                piece = text[index + 2:index + 2 + width]
                if len(piece) == width and all(item in "0123456789abcdefABCDEF" for item in piece):
                    chars.append(chr(int(piece, 16)))
                    index += 2 + width
                    continue
            chars.append(nxt)
            index += 2
            continue
        if char == quote:
            return "".join(chars), index + 1
        chars.append(char)
        index += 1
    return "".join(chars), index


def _js_values(text: str) -> list[tuple[str, str]]:
    """Values a Command Center model assigns, such as _pp.smtp_server_name = '...'."""
    found = []
    for match in re.finditer(r"_pp\.([A-Za-z0-9_]+)\s*=\s*(?:parseInt\(\s*)?", text):
        index = match.end()
        if index >= len(text) or text[index] not in {"'", '"'}:
            continue
        value, _end = _js_string(text, index + 1, text[index])
        found.append((match.group(1), value))
    return found


def _kyocera_mail_page(ip: str, user: str = "", password: str = "",
                       opener: Any = None) -> tuple[Any, str, bytes]:
    """Open the copier's own menu and follow its mail page. A guessed address stalls this web server."""
    opener = opener or _signed_opener(ip, user, password, "kyocera")
    origin = _kyocera_origin(opener, ip)
    menus: list[str] = []
    last_exc: BaseException | None = None
    for path in ("/startwlm/Start_Wlm.htm?arg11=", "/startwlm/Start_Wlm.htm", "/basic/Start.htm", "/"):
        try:
            status, body = _request(opener, f"{origin}{path}", "", "", basic=False, referer=f"{origin}/")
        except OSError as exc:
            last_exc = exc
            continue
        if status >= 400 or not body:
            continue
        menus.append(body.decode("utf-8", "replace"))
    if not menus:
        raise ValueError(_no_answer(last_exc))
    links: list[str] = []
    for menu in menus:
        for href in _kyocera_mail_links(menu):
            if href not in links:
                links.append(href)
    if not links:
        raise ValueError("The copier did not show its SMTP settings.")
    saw_logout = False
    menu_url = f"{origin}/startwlm/Start_Wlm.htm"
    for href in links:
        url = urllib.parse.urljoin(menu_url, href)
        try:
            status, body = _request(opener, url, "", "", basic=False, referer=menu_url)
        except OSError:
            continue
        if status in (301, 302, 303, 307, 308) or status >= 400 or not body:
            continue
        if _kyocera_logged_out(body):
            saw_logout = True
            continue
        if _best_smtp(opener, url, body):
            return opener, url, body
    if saw_logout:
        raise ValueError("Sign in with the copier's admin name and password, then try again.")
    raise ValueError("The copier did not show its SMTP settings.")


def _kyocera_protocol_state(opener: Any, origin: str) -> tuple[str, str, dict[str, str]]:
    """Certificate check, SMTP security code, and the page's security list."""
    page_url = f"{origin}/nwkset/proset/NwkSet_ProSet_ProSet.htm"
    try:
        status, body = _request(opener, page_url, "", "", basic=False, referer=f"{origin}/")
    except OSError:
        return "", "", dict(_KYO_SMTP_SECURITY)
    if status >= 400 or not body:
        return "", "", dict(_KYO_SMTP_SECURITY)
    pieces = _kyocera_mail_bodies(opener, page_url, body)
    values = _kyocera_model_values(pieces)
    codes = _kyocera_security_table(opener, page_url, body, pieces)
    return (
        values.get("arg105_SMTPAutoCert", ""),
        values.get("arg20_SMTPSecurity", ""),
        codes,
    )


def _kyocera_smtp(ip: str, user: str = "", password: str = "") -> dict[str, Any]:
    opener, url, body = _kyocera_mail_page(ip, user, password)
    view = _best_smtp(opener, url, body)
    if view is None:
        raise ValueError("The copier did not show its SMTP settings.")
    parts = urllib.parse.urlsplit(url)
    packed, arg20, codes = _kyocera_protocol_state(opener, f"{parts.scheme}://{parts.netloc}")
    code = packed.split("/", 1)[0] if packed else ""
    view["certificate"] = code
    view["certificate_name"] = _kyocera_certificate_label(code)
    label = _kyocera_security_label(arg20, codes)
    if label:
        view["security"] = label
    return view


_KYO_PW_MASK = "*" * 16


def _kyocera_smtp_fields(token: str, server: str, port: str, account: str,
                         smtp_password: str | None, sender: str,
                         auth_protocol: str = "0", auth_as: str = "3",
                         timeout: str = "10", signature: str = "") -> list[tuple[str, str]]:
    """The E-mail save. The login password goes in both fields, in plaintext.

    The 16-character mask means leave that password unchanged. One field, a missing
    field, or the mask leaves the old password in place. smtp_password None keeps
    the current login password. The proxy password stays the mask.
    """
    pw = _KYO_PW_MASK if smtp_password is None else smtp_password
    return [
        ("okhtmfile", "/funcset/email/FuncSet_Email_Rslt.htm"),
        ("failhtmfile", "/funcset/email/FuncSet_Email_Err.htm"),
        ("func", "setEmailSettings"),
        ("arg07_SMTPLoginPwd", pw),
        ("arg09_SMTPDomRestrict", "0"),
        ("arg11_POP3DomRestrict", "0"),
        ("hidden", token),
        ("arg01_SMTPSrvName", server),
        ("arg02_SMTPPortNum", str(port)),
        ("arg03_SMTPTimeout", str(timeout)),
        ("arg04_SMTPAuthProtocol", str(auth_protocol)),
        ("arg05_SMTPAuthAs", str(auth_as)),
        ("arg06_SMTPUserName", account),
        ("SMTPLoginPwd", pw),
        ("arg36_SMTPProxyUserName", ""),
        ("SMTPProxyLoginPwd ", _KYO_PW_MASK),
        ("arg08_POPSMTPTimeout", "0"),
        ("arg10_POP3ChkInterval", "15"),
        ("arg12_EmailSize", "0"),
        ("arg13_SenderAddress", sender),
        ("arg14_Signature", signature),
        ("arg27_EmailSendMode", "0"),
        ("submit001", "Submit"),
    ]


def _kyocera_smtp_email(token: str, server: str, port: str, *, auth: bool,
                        account: str = "", smtp_password: str | None = None,
                        sender: str = "", timeout: str = "10", signature: str = "") -> list[tuple[str, str]]:
    """E-mail page for both relay modes.

    auth True is the captured sign-in (auth_as 3): the password goes in both fields.
    auth False is the open relay: SMTP authentication off, no user, password left as the mask.
    auth_as 0 for off is the assumed value until an off-page capture confirms it.
    """
    if auth:
        return _kyocera_smtp_fields(
            token, server, port, account, smtp_password, sender,
            auth_protocol="0", auth_as="3", timeout=timeout, signature=signature,
        )
    return _kyocera_smtp_fields(
        token, server, port, "", None, sender,
        auth_protocol="0", auth_as="0", timeout=timeout, signature=signature,
    )


# arg20_SMTPSecurity on the TASKalfa Protocol page:
# <option value="0">STARTTLS</option><option value="1">TLS</option><option value="2">Off</option>
# A page that prints different option values replaces this list.
_KYO_SMTP_SECURITY = {"off": "2", "starttls": "0", "tls": "1"}
_KYO_SECURITY_LABELS = {"off": "Off", "starttls": "STARTTLS", "tls": "TLS"}


def _kyocera_protocol_set_smtp(current_form: list[tuple[str, str]],
                               on: bool = True, security: str = "off",
                               keep_security: bool = False) -> list[tuple[str, str]]:
    """The live Protocol Settings form with only the SMTP on/off and encryption keys changed."""
    sec = _KYO_SMTP_SECURITY.get(security.lower(), _KYO_SMTP_SECURITY["off"])
    found_on = False
    found_security = False
    changed: list[tuple[str, str]] = []
    seen_on: set[str] = set()
    for name, value in current_form:
        if name == "arg19_SMTPEmail":
            if name in seen_on:
                continue
            value = "1" if on else "0"
            found_on = True
            seen_on.add(name)
        elif name == "arg20_SMTPSecurity" and not keep_security:
            value = sec
            found_security = True
        changed.append((name, value))
    if not found_on:
        changed.append(("arg19_SMTPEmail", "1" if on else "0"))
    if not found_security and not keep_security:
        changed.append(("arg20_SMTPSecurity", sec))
    return changed


def _kyocera_security_name(changes: dict[str, str]) -> str:
    text = str(changes.get("security") or "").strip().lower().replace(" ", "")
    if text in {"starttls"}:
        return "starttls"
    if text in {"tls", "ssl", "ssl/tls", "ssltls", "overssl"}:
        return "tls"
    return "off"


def _kyocera_security_codes(text: str) -> dict[str, str]:
    """arg20 values taken from the Protocol page, beside STARTTLS, TLS, and Off."""
    marker = text.find("arg20_SMTPSecurity")
    if marker < 0:
        return {}
    region = text[max(0, marker - 400): marker + 5000]
    options: dict[str, str] = {}
    option = re.compile(
        r"""<option[^>]*\bvalue=["'](\d+)["'][^>]*>\s*(STARTTLS|SSL/TLS|TLS|Off)\s*</option>""",
        re.I,
    )
    for match in option.finditer(region):
        label = match.group(2).lower().replace(" ", "")
        if label == "starttls":
            options["starttls"] = match.group(1)
        elif label in {"tls", "ssl/tls"}:
            options["tls"] = match.group(1)
        elif label == "off":
            options["off"] = match.group(1)
    if options:
        return options
    found: dict[str, str] = {}
    pair = re.compile(
        r"""value\s*:\s*["'](\d+)["'][^}]{0,200}?mes\(\)\s*\[\s*(870|871)\s*\]"""
        r"""|mes\(\)\s*\[\s*(870|871)\s*\][^}]{0,200}?value\s*:\s*["'](\d+)["']"""
    )
    for match in pair.finditer(region):
        if match.group(1):
            value, mes = match.group(1), match.group(2)
        else:
            mes, value = match.group(3), match.group(4)
        found["starttls" if mes == "870" else "tls"] = value
    if found and "off" not in found:
        used = set(found.values())
        for candidate in ("2", "0", "1", "3"):
            if candidate not in used:
                found["off"] = candidate
                break
    return found


def _kyocera_security_label(code: str, codes: dict[str, str]) -> str:
    reverse = {value: name for name, value in codes.items()}
    return _KYO_SECURITY_LABELS.get(reverse.get(str(code).strip(), ""), "")


def _kyocera_security_table(opener: Any, page_url: str, page: bytes, pieces: list[bytes]) -> dict[str, str]:
    """The Protocol page's SMTP security list. The fallback stays until that list is readable."""
    table = dict(_KYO_SMTP_SECURITY)
    texts = [page.decode("utf-8", "replace")]
    texts.extend(piece.decode("utf-8", "replace") for piece in pieces)
    for src in re.findall(r"""src=["']([^"']+)["']""", texts[0], re.I):
        if "viewmodel" not in src.lower():
            continue
        target = urllib.parse.urljoin(page_url, src)
        try:
            status, body = _request(opener, target, "", "", basic=False, referer=page_url)
        except OSError:
            continue
        if status >= 400 or not body or b"forced to logout" in body[:400].lower():
            continue
        texts.append(body.decode("utf-8", "replace"))
    page_codes = _kyocera_security_codes(texts[0])
    if page_codes.get("starttls") and page_codes.get("tls") and page_codes.get("off"):
        table.update(page_codes)
        return table
    for text in texts:
        table.update(_kyocera_security_codes(text))
    return table


def _kyocera_wants_auth(changes: dict[str, str]) -> bool:
    """Closed relay when this send signs in. Open relay when authentication is off."""
    auth = str(changes.get("auth") or "").strip().lower()
    if auth in {"off", "none", "no", "false", "0", "no authentication"}:
        return False
    if auth in {"on", "yes", "true", "1", "smtp", "authenticate"}:
        return True
    return bool(str(changes.get("password") or "").strip() or str(changes.get("user") or "").strip())


def _kyocera_form_pairs(text: str) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    radio_name = ""
    radio_options: list[tuple[str, bool]] = []

    def flush_radios() -> None:
        nonlocal radio_name, radio_options
        if not radio_name:
            return
        chosen = next((value for value, checked in radio_options if checked), "")
        pairs.append((radio_name, chosen))
        radio_name = ""
        radio_options = []

    for tag in re.findall(r"<input\b[^>]*>", text, re.I):
        name = _attr(tag, "name")
        if not name:
            continue
        kind = _attr(tag, "type").lower()
        if kind in {"button", "image"}:
            continue
        if kind == "submit" and not name.lower().startswith("submit"):
            continue
        if kind == "radio":
            if name != radio_name:
                flush_radios()
                radio_name = name
            radio_options.append((_attr(tag, "value"), bool(re.search(r"\bchecked\b", tag, re.I))))
            continue
        flush_radios()
        if kind == "checkbox" and not re.search(r"\bchecked\b", tag, re.I):
            continue
        pairs.append((name, _attr(tag, "value")))
    flush_radios()
    for select in re.findall(r"<select\b[\s\S]*?</select>", text, re.I):
        open_tag = re.search(r"<select\b[^>]*>", select, re.I)
        name = _attr(open_tag.group(0), "name") if open_tag else ""
        if not name:
            continue
        chosen = ""
        for option in re.findall(r"<option\b[^>]*>", select, re.I):
            if not chosen or re.search(r"\bselected\b", option, re.I):
                chosen = _attr(option, "value")
                if re.search(r"\bselected\b", option, re.I):
                    break
        pairs.append((name, chosen))
    return pairs


def _kyocera_protocol_links(text: str) -> list[str]:
    found = []
    for href in re.findall(r"""[\w./~-]+\.htm""", text, re.I):
        if not re.search(r"proset|protocol", href, re.I):
            continue
        if href not in found:
            found.append(href)
    return found


def _kyocera_protocol_rejected(body: bytes) -> bool:
    """The Protocol save missed. A form that only names the result template is still the settings page."""
    raw = body.decode("utf-8", "replace")
    text = raw.lower()
    stripped = re.sub(r"<input\b[^>]*(?:okhtmfile|failhtmfile)[^>]*>", " ", text, flags=re.I)
    stripped = re.sub(r"name\s*=\s*['\"]?(?:okhtmfile|failhtmfile)['\"]?[^<\n]{0,200}", " ", stripped, flags=re.I)
    if "proset_rslt" in stripped or "_rslt.htm" in stripped:
        return False
    jump = re.search(r"(?:location(?:\.href)?|url)\s*=\s*['\"]([^'\"]+)", text)
    if jump:
        target = jump.group(1).lower()
        if "rslt" in target:
            return False
        if "err" in target:
            return True
    if "setprotocolsettings" in text and "arg19_smtpemail" in text:
        smtp = [value for name, value in _kyocera_form_pairs(raw) if name == "arg19_SMTPEmail"]
        if not smtp:
            smtp = [value for key, value in _js_values(raw) if key in {"arg19_SMTPEmail", "SMTPEmail"}]
        if smtp:
            return smtp[0] != "1"
        return True
    return "proset_err" in stripped or "mngset_err" in stripped


def _kyocera_model_values(pieces: list[bytes]) -> dict[str, str]:
    """Live protocol values from the page model, including toggles that are off."""
    values: dict[str, str] = {}
    for piece in pieces:
        text = piece.decode("utf-8", "replace")
        for key, value in _js_values(text):
            values[key] = value
        for match in re.finditer(r"""_pp\[\s*['"]([A-Za-z0-9_]+)['"]\s*\]\s*=\s*['"]([^'"]*)['"]""", text):
            values.setdefault(match.group(1), match.group(2))
        for match in re.finditer(r"_pp\.([A-Za-z0-9_]+)\s*=\s*(\d+)\s*;", text):
            values.setdefault(match.group(1), match.group(2))
    for key, value in list(values.items()):
        bare = re.sub(r"^arg\d+_", "", key)
        if bare != key:
            values.setdefault(bare, value)
    return values


def _kyocera_protocol_fields(pieces: list[bytes]) -> list[tuple[str, str]]:
    """The protocol form as the page has it. Model values fill controls the HTML leaves blank."""
    values = _kyocera_model_values(pieces)
    pairs: list[tuple[str, str]] = []
    seen: set[str] = set()
    combined = ""
    for piece in pieces:
        text = piece.decode("utf-8", "replace")
        combined += text
        for name, value in _kyocera_form_pairs(text):
            if name in seen:
                continue
            pairs.append((name, value))
            seen.add(name)
        for src in re.findall(r"""<(?:frame|iframe)\b[^>]*\bsrc=["']([^"']+)["']""", text, re.I):
            if src not in seen:
                pairs.append(("__frame__", src))
    frames = [value for name, value in pairs if name == "__frame__"]
    pairs = [(name, value) for name, value in pairs if name != "__frame__"]
    seen.discard("__frame__")
    for key, value in values.items():
        if not re.fullmatch(r"arg\d+_[A-Za-z0-9_]+", key) or key in seen:
            continue
        pairs.append((key, value))
        seen.add(key)
    if "arg19_SMTPEmail" not in seen and values.get("SMTPEmail", "") != "":
        pairs.append(("arg19_SMTPEmail", values["SMTPEmail"]))
        seen.add("arg19_SMTPEmail")
    if "arg20_SMTPSecurity" not in seen and "SMTPSecurity" in values:
        pairs.append(("arg20_SMTPSecurity", values["SMTPSecurity"]))
        seen.add("arg20_SMTPSecurity")
    token = _kyocera_mail_token(pieces)
    filled: list[tuple[str, str]] = []
    for name, value in pairs:
        if re.fullmatch(r"arg\d+_[A-Za-z0-9_]+", name) and name in values:
            value = values[name]
        elif not value:
            bare = re.sub(r"^arg\d+_", "", name)
            value = values.get(name) or values.get(bare) or ""
        if name == "hidden" and token:
            value = token
        filled.append((name, value))
    if token and "hidden" not in seen:
        filled.append(("hidden", token))
    if "func" not in seen and "setProtocolSettings" in combined and "arg19_SMTPEmail" in {name for name, _value in filled}:
        filled.insert(0, ("func", "setProtocolSettings"))
    for name, pattern in (
        ("okhtmfile", r"(/nwkset/proset/[^\"'\s>]*rslt\.htm)"),
        ("failhtmfile", r"(/nwkset/proset/[^\"'\s>]*err\.htm)"),
    ):
        if any(item == name for item, _value in filled):
            continue
        match = re.search(pattern, combined, re.I)
        if match:
            filled.append((name, match.group(1)))
    return filled, frames


# The Protocol Settings POST, captured from a live TASKalfa 4054ci. Every field except
# the one-time `hidden` token and arg19/arg20 is sent exactly as the copier's own page
# sends it, so the other protocol toggles (LPD, FTP, SMB, SNMP...) stay as they were.
# arg19_SMTPEmail = SMTP on/off. arg20_SMTPSecurity: 0 Off, 1 TLS, 2 STARTTLS.
_KYO_PROTOCOL_TEMPLATE: list[tuple[str, str]] = [
    ("okhtmfile", "/nwkset/proset/MngSet_Rslt.htm"),
    ("failhtmfile", "/nwkset/proset/MngSet_Err.htm"),
    ("func", "setProtocolSettings"),
    ("arg47", ""), ("arg48", ""), ("arg49", ""), ("arg50", ""),
    ("arg73_NetBEUIAdditionalNetwork", "1/1/1"),
    ("arg74_LPRAdditionalNetwork", "1/1/1"),
    ("arg75_FTPReceptionAdditionalNetwork", "1/1/1"),
    ("arg76_IPPAdditionalNetwork", "1/1/1"),
    ("arg77_IPPoverSSLAdditionalNetwork", "1/1/1"),
    ("arg78_RawAdditionalNetwork", "1/1/1"),
    ("arg80_WSDAdditionalNetwork", "1/1/1"),
    ("arg81_eSCLAdditionalNetwork", "1/1/1"),
    ("arg82_eSCLOverSSLAdditionalNetwork", "1/1/1"),
    ("arg83_SNMPAdditionalNetwork", "1/1/1"),
    ("arg84_HttpAdditionalNetwork", "1/1/1"),
    ("arg85_EnhancedWSDAdditionalNetwork", "1/1/1"),
    ("arg86_EnhancedWSDoverSSLAdditionalNetwork", "1/1/1"),
    ("arg87_LLTDAdditionalNetwork", "1/1/1"),
    ("arg88_RESTAdditionalNetwork", "1/1/1"),
    ("arg89_RESToverSSLAdditionalNetwork", "1/1/1"),
    ("arg93_RFBoverSSLAdditionalNetwork", "1/1/1"),
    ("arg99_RFBAdditionalNetwork", "1/1/1"),
    ("arg100_EnhancedRFBoverSSLAdditionalNetwork", "1/1/1"),
    ("arg104_LDAPAutoCert", "1/0/2"),
    ("arg105_SMTPAutoCert", "1/0/2"),
    ("arg106_FTPAutoCert", "1/0/2"),
    ("arg51_HTTPClientAutoCert", "1/0/2"),
    ("arg52_RmtSvcAutoCert", "1/1/0/2"),
    ("arg53_GCPAutoCert", "1/1/0/2"),
    ("arg107_UPAutoCert", "1/1/0/2"),
    ("arg54_SOAPAutoCert", "1/1/0/2"),
    ("arg108_OAuthAutoCert", "1/1/0/2"),
    ("arg110_OAuthAutoCertTrans", "1/1/0/2"),
    ("arg120", "0"),
    ("hidden", ""),  # replaced with the live one-time token
    ("arg05_NetBEUI", "1"),
    ("arg06_WorkGroup", "KM-NetPrinters"),
    ("arg07_Comment", ""),
    ("arg08_LPD", "1"),
    ("arg09_FTP", "1"),
    ("arg10_IPP", "1"),
    ("arg11_PortNum", "631"),
    ("arg12_IPPoverSSL", "1"),
    ("arg13_PortNum1", "443"),
    ("arg58_LoginUserName", ""),
    ("arg14_rad_Raw", "1"),
    ("arg18_WSDPrint", "1"),
    ("arg21_Pop3Email", "0"),
    ("arg22_Pop3User1", "2"),
    ("arg23_Pop3User2", "2"),
    ("arg24_Pop3User3", "2"),
    ("arg19_SMTPEmail", "1"),
    ("arg20_SMTPSecurity", "0"),
    ("arg114_SMIME", "0"),
    ("arg25_FtpTransmit", "1"),
    ("arg26_PortNum3", "21"),
    ("arg27_FTPEncryption", "0"),
    ("arg28_SMB", "1"),
    ("arg29_PortNum4", "445"),
    ("arg94_SMBDirectMode", "1"),
    ("arg123_AuthenticationType", "0"),
    ("arg126_Fallback", "0"),
    ("arg118_DefaultDomainName", ""),
    ("arg31_WsdScan", "1"),
    ("arg32_DSM", "0"),
    ("arg33_DSMSecurity", "2"),
    ("arg60_eSCL", "1"),
    ("arg61_eSCLOverSSL", "1"),
    ("arg34_Snmpv1_v2", "1"),
    ("arg35_Snmpv3", "0"),
    ("arg36_Http", "1"),
    ("arg37_Https", "1"),
    ("RmtSvcAutoCertVerfctn", "1"),
    ("GCPAutoCertVerfctn", "1"),
    ("UPAutoCertVerfctn", "1"),
    ("OAuthAutoCertVerfctn", "1"),
    ("OAuthAutoCertVerfctnTrans", "1"),
    ("SOAPAutoCertVerfctn", "1"),
    ("arg38_EnhancedWSD", "1"),
    ("arg39_EnhancedWSD_SSL", "1"),
    ("arg40_LDAP", "0"),
    ("arg41_ExternalAddrBook", "2"),
    ("arg44_ExternalAddrBook", "2"),
    ("arg45_ExternalAddrBook", "2"),
    ("arg46_ExternalAddrBook", "2"),
    ("arg69_ExternalAddrBook", "2"),
    ("arg70_ExternalAddrBook", "2"),
    ("arg71_ExternalAddrBook", "2"),
    ("arg72_ExternalAddrBook", "2"),
    ("arg42_NetworkAuthentication", "2"),
    ("arg43_IEEE", "0"),
    ("arg59_LLTD", "0"),
    ("arg63_REST", "1"),
    ("arg64_PortNum5", "9080"),
    ("arg65_RESToverSSL", "1"),
    ("arg66_PortNum6", "9081"),
    ("arg90_RFB", "0"),
    ("arg91_PortNum7", "9062"),
    ("arg95_RFBoverSSL", "0"),
    ("arg96_PortNum8", "9063"),
    ("arg97_EnhancedRFBoverSSL", "1"),
    ("arg98_PortNum9", "9061"),
    ("arg115_RemoteSyslogMode", "0"),
    ("arg116_ProtocolType", "1"),
    ("arg117_SyslogSecurity", "0"),
    ("submit001", "Submit"),
]


# arg105_SMTPAutoCert is Certificate Auto Verification. The first number is a bitmask:
# 1 validity period, 2 server identity, 4 chain, 8 revocation. The other two numbers
# are the revocation check and the hash, and those stay as the copier has them.
_KYO_CERTIFICATES: tuple[tuple[str, str], ...] = (
    ("0", "No verification"),
    ("1", "Validity period"),
    ("3", "Validity period and server identity"),
    ("5", "Validity period and chain"),
    ("13", "Validity period, chain, and revocation"),
    ("15", "Validity period, server identity, chain, and revocation"),
)


def kyocera_certificates() -> list[dict[str, str]]:
    """The Certificate Auto Verification choices on the Kyocera Protocol page."""
    return [{"id": code, "name": name} for code, name in _KYO_CERTIFICATES]


def _kyocera_certificate_label(code: str) -> str:
    return dict(_KYO_CERTIFICATES).get(str(code).strip(), "")


def _kyocera_certificate_value(current: str, choice: str) -> str:
    """The protocol certificate field. A blank choice keeps the copier's current value."""
    choice = str(choice or "").strip()
    current = str(current or "").strip()
    if not choice:
        return current if "/" in current else ""
    if "/" in choice:
        return choice
    if not choice.isdigit() or not 0 <= int(choice) <= 15:
        return current if "/" in current else ""
    parts = current.split("/") if "/" in current else ["1", "0", "2"]
    parts[0] = str(int(choice))
    return "/".join(parts)


def _kyocera_protocol_body(token: str, on: bool = True, security: str = "off",
                           certificate: str = "", codes: dict[str, str] | None = None) -> bytes:
    """The captured Protocol save, with a fresh token and the SMTP switch set."""
    table = dict(_KYO_SMTP_SECURITY)
    if codes:
        table.update({key: value for key, value in codes.items() if value})
    sec = table.get(security.lower(), table.get("off", "0"))
    pairs = []
    for name, value in _KYO_PROTOCOL_TEMPLATE:
        if name == "hidden":
            value = token
        elif name == "arg19_SMTPEmail":
            value = "1" if on else "0"
        elif name == "arg20_SMTPSecurity":
            value = sec
        elif name == "arg105_SMTPAutoCert" and certificate:
            value = certificate
        pairs.append((name, value))
    return urllib.parse.urlencode(pairs).encode()


def _kyocera_protocol_apply(opener: Any, origin: str, changes: dict[str, str]) -> None:
    """Turn SMTP on by posting the captured Protocol Settings field set with a fresh token."""
    page_url = f"{origin}/nwkset/proset/NwkSet_ProSet_ProSet.htm"
    try:
        status, body = _request(opener, page_url, "", "", basic=False, referer=f"{origin}/")
    except OSError as exc:
        raise ValueError(_no_answer(exc)) from exc
    if status >= 400 or not body:
        raise ValueError("The copier did not show its protocol page.")
    pieces = _kyocera_mail_bodies(opener, page_url, body)
    token = _kyocera_mail_token(pieces)
    if not token:
        raise ValueError("The copier did not show a protocol token TraKoRi could use.")
    current = _kyocera_model_values(pieces).get("arg105_SMTPAutoCert", "")
    certificate = _kyocera_certificate_value(current, str(changes.get("certificate") or ""))
    codes = _kyocera_security_table(opener, page_url, body, pieces)
    data = _kyocera_protocol_body(
        token, on=True, security=_kyocera_security_name(changes),
        certificate=certificate, codes=codes,
    )
    try:
        status, answer = _request(
            opener, f"{origin}/nwkset/proset/set.cgi", "", "", data,
            "application/x-www-form-urlencoded", basic=False, referer=page_url,
            timeout=20, extra={"Origin": origin},
        )
    except OSError as exc:
        raise ValueError(_no_answer(exc)) from exc
    if status >= 400 or _kyocera_protocol_rejected(answer):
        raise ValueError("The copier did not turn SMTP on.")


def _kyocera_piece_value(pieces: list[bytes], name: str) -> str:
    for piece in pieces:
        for key, value in _js_values(piece.decode("utf-8", "replace")):
            if key == name and value:
                return value
    return ""


def _kyocera_mail_token(pieces: list[bytes]) -> str:
    """The one-time hidden value. The model has it; the page input is the fallback."""
    for piece in reversed(pieces):
        token = _kyocera_token(piece.decode("utf-8", "replace"))
        if token:
            return token
    for piece in pieces:
        found = _field(piece.decode("utf-8", "replace"), "hidden")
        if found.isdigit():
            return found
    return ""


def _kyocera_mail_rejected(body: bytes) -> bool:
    """The copier opened the E-mail error page. The result page names that template too."""
    text = body.decode("utf-8", "replace").lower()
    if "funcset_email_rslt" in text or "email_rslt" in text:
        return False
    return "funcset_email_err" in text or "_err.htm" in text


def _kyocera_smtp_write(ip: str, changes: dict[str, str], printer: dict[str, Any],
                        user: str = "", password: str = "") -> dict[str, Any]:
    """Save the server on the E-mail page, then turn SMTP on. The server page is the one that keeps the name."""
    opener = _signed_opener(ip, user, password, "kyocera")
    origin = _kyocera_origin(opener, ip)
    opener, url, body = _kyocera_mail_page(ip, user, password, opener)
    pieces = _kyocera_mail_bodies(opener, url, body)
    token = _kyocera_mail_token(pieces)
    if not token:
        raise ValueError("The copier did not show its SMTP settings.")
    host = str(changes.get("host") or "").strip() or _kyocera_piece_value(pieces, "smtp_server_name")
    port = str(changes.get("port") or "").strip() or _kyocera_piece_value(pieces, "smtp_port_number") or "25"
    account = str(changes.get("user") or "").strip() or _kyocera_piece_value(pieces, "smtp_login_user_name")
    sender = str(changes.get("reply") or "").strip() or _kyocera_piece_value(pieces, "sender_address")
    timeout = _kyocera_piece_value(pieces, "smtp_server_timeout") or "10"
    secret = str(changes.get("password") or "").strip()
    if _kyocera_wants_auth(changes):
        fields = _kyocera_smtp_email(
            token, host, port, auth=True, account=account, smtp_password=secret or None,
            sender=sender, timeout=timeout,
        )
    else:
        fields = _kyocera_smtp_email(
            token, host, port, auth=False, sender=sender, timeout=timeout,
        )
    parts = urllib.parse.urlsplit(url)
    origin = f"{parts.scheme}://{parts.netloc}"
    try:
        status, saved = _request(
            opener, f"{origin}/funcset/email/set.cgi", "", "",
            urllib.parse.urlencode(fields).encode(),
            "application/x-www-form-urlencoded", basic=False,
            referer=f"{origin}/funcset/email/FuncSet_Email_EmailSet.htm",
            timeout=20, extra={"Origin": origin},
        )
    except OSError as exc:
        sentence = "The copier did not keep the SMTP password." if secret else "The copier did not keep the SMTP server."
        raise ValueError(sentence) from exc
    if status >= 400 or _kyocera_mail_rejected(saved):
        sentence = "The copier did not keep the SMTP password." if secret else "The copier did not keep the SMTP server."
        raise ValueError(sentence)
    _kyocera_protocol_apply(opener, origin, changes)
    checked = read_smtp(printer, user, password)
    if secret and not kept_password(str(checked.get("password") or "")):
        # The login box comes back blank or as the unchanged mask.
        checked["password"] = ""
        checked["password_set"] = True
    confirm_written(checked, changes)
    return checked


def _canon_mail(ip: str, user: str = "", password: str = "") -> tuple[Any, str]:
    opener = _signed_opener(ip, user, password, "canon")
    base = f"http://{ip}:8000"
    referer = f"{base}/rps/nativetop.cgi?CorePGTAG=PGTAG_ROOT"
    try:
        _request(opener, f"{base}/rps/", "", "", basic=False)
        _status, portal = _request(opener, referer, "", "", basic=False)
        _canon_busy(portal)
        status, body = _request(
            opener, f"{base}{_CANON_MAIL}", "", "", basic=False, referer=referer,
        )
    except OSError as exc:
        raise ValueError("The copier did not answer.") from exc
    _canon_busy(body)
    text = body.decode("utf-8", "replace")
    if status >= 400 or "cannot open this page" in text.lower():
        raise ValueError("The copier did not show its SMTP settings.")
    return opener, text


def _canon_smtp_view(text: str) -> dict[str, Any]:
    """Network Settings names the mail server SMTP and the reply address EMAIL."""
    host = _input_value(text, "SMTP")
    if "." not in host or "@" in host:
        raise ValueError("The copier did not show its SMTP settings.")
    auth = _input_value(text, "SmtpAuthUse")
    security = _input_value(text, "SmtpAuthEncryp")
    return {
        "host": host,
        "port": "",
        "user": _input_value(text, "SmtpAuthUrName"),
        "reply": _input_value(text, "EMAIL"),
        "security": "TLS" if security in {"1", "on", "true"} else "Off" if security in {"0", "off", "false"} else "",
        "auth": "On" if auth in {"1", "on", "true"} else "Off",
        "password": "",
        "password_set": 'name="smtpauthpasswd"' in text.lower(),
    }


def _canon_smtp(ip: str, user: str = "", password: str = "") -> dict[str, Any]:
    _session, text = _canon_mail(ip, user, password)
    return _canon_smtp_view(text)


def _canon_smtp_write(ip: str, changes: dict[str, str], user: str = "", password: str = "") -> dict[str, Any]:
    opener, text = _canon_mail(ip, user, password)
    payload = _form_inputs(_form_named(text, "SUBMIT_FORM"))
    host = str(changes.get("host") or "").strip() or _input_value(text, "SMTP")
    payload["SMTP"] = host
    payload["EMAIL"] = str(changes.get("reply") or "").strip() or _input_value(text, "EMAIL")
    payload["SmtpAuthUrName"] = str(changes.get("user") or "").strip() or _input_value(text, "SmtpAuthUrName")
    secret = str(changes.get("password") or "").strip()
    if secret and len(secret) > 32:
        raise ValueError("This Canon accepts a mail password of up to 32 characters.")
    if secret:
        payload["SmtpAuthPasswd"] = secret
        payload["SmtpAuthPasswd_Re"] = secret
        payload["SmtpAuthPasswd_Chk"] = "1"
    else:
        payload["SmtpAuthPasswd"] = ""
        payload["SmtpAuthPasswd_Re"] = ""
        payload["SmtpAuthPasswd_Chk"] = "0"
    auth = str(changes.get("auth") or "").strip().lower()
    if auth:
        payload["SmtpAuthUse"] = "0" if auth in {"off", "no", "none", "no authentication"} else "1"
    security = str(changes.get("security") or "").strip().lower()
    if security:
        payload["SmtpAuthEncryp"] = "0" if security in {"none", "off", "no", "0"} else "1"
    payload["Flag"] = "Exec_Data"
    payload["PageFlag"] = "c_d_body.tpl"
    payload["CoreNXAction"] = "./cdntwkem.cgi"
    payload["CoreNXPage"] = "c_rnet.tpl"
    payload["Dummy"] = str(int(time.time() * 1000))
    base = f"http://{ip}:8000"
    try:
        status, saved = _request(
            opener, f"{base}/rps/cdntwkem.cgi", "", "",
            urllib.parse.urlencode(payload).encode(),
            "application/x-www-form-urlencoded", basic=False,
            referer=f"{base}{_CANON_MAIL}",
        )
    except OSError as exc:
        raise ValueError("The copier did not keep the SMTP server.") from exc
    _canon_busy(saved)
    if status >= 400 or b"ERR_SUBMIT_FORM" in saved:
        raise ValueError("The copier did not keep the SMTP server.")
    checked = _canon_smtp(ip, user, password)
    confirm_written(checked, {"host": host})
    port = str(changes.get("port") or "").strip()
    if port and port != "25":
        checked["detail"] = (
            f"This Canon sends mail on port 25. TraKoRi is listening on port {port}. "
            "Set the scan port to 25 on the Scans page, then connect this copier again."
        )
    return checked


_KYOCERA_WRITE_PAUSE = 1.5


def _one_touch_on(printer: dict[str, Any]) -> bool:
    """True when this send asked for One Touch keys."""
    return printer.get("one_touch") in {1, True, "1", "on", "true"}


def _person_one_touch(contact: dict[str, Any]) -> bool:
    return contact.get("one_touch") in {1, True, "1", "on", "true"}


def _one_touch_names(printer: dict[str, Any], contacts: list[dict[str, Any]]) -> list[str]:
    """People who should get a key: everyone on this send, or only those marked One Touch."""
    send_all = _one_touch_on(printer)
    names = []
    for contact in contacts:
        if send_all or _person_one_touch(contact):
            names.append(str(contact.get("full_name") or ""))
    return names


def _kyocera_store(ip: str, contacts: list[dict[str, str]], user: str = "", password: str = "",
                   one_touch: bool = False, start_key: str = "",
                   touch_names: list[str] | None = None) -> str:
    """Command Center adds one person at a time. The old import address only redirects.

    Each save spends the one-time token and the free address number. The next person
    needs a new New Contact form, or the copier faults and asks for a restart.
    """
    opener = _signed_opener(ip, user, password, "kyocera")
    origin = _kyocera_origin(opener, ip)
    referer = f"{origin}/basic/AddrBook_Addr.htm"
    try:
        _request(opener, f"{origin}/", "", "", basic=False)
        _request(opener, f"{referer}?arg1=1", "", "", basic=False, referer=f"{origin}/")
    except OSError as exc:
        raise ValueError(_no_answer(exc)) from exc
    placed: list[tuple[str, str]] = []
    for index, contact in enumerate(contacts):
        if index:
            time.sleep(_KYOCERA_WRITE_PAUSE)
        form, slot, token = _kyocera_fresh(opener, origin)
        name = contact["full_name"][:32]
        if not slot:
            raise ValueError(f"The copier did not store {contact['full_name']}.")
        payload = _kyocera_add_fields(form, contact, slot)
        if token and not payload.get("hidden"):
            payload["hidden"] = token
        try:
            status, saved = _request(
                opener, f"{origin}/basic/set.cgi", "", "",
                urllib.parse.urlencode(payload).encode(),
                "application/x-www-form-urlencoded", basic=False,
                referer=f"{origin}/basic/AddrBook_Addr_NewCntct_Prpty.htm",
                timeout=30,
            )
        except OSError as exc:
            if _kyocera_named(opener, origin, name):
                placed.append((name, slot))
                continue
            raise ValueError(f"The copier did not store {contact['full_name']}.") from exc
        problem = _kyocera_outcome(status, saved, require_result=True)
        if problem == "system":
            raise ValueError(
                f"The copier reported a system error and did not store {contact['full_name']}. "
                "Turn the main power off and on before sending again."
            )
        if problem:
            raise ValueError(f"The copier did not store {contact['full_name']}.")
        placed.append((name, slot))
    if not one_touch:
        return ""
    if touch_names is not None:
        wanted_names = {item.strip().lower() for item in touch_names}
        placed = [item for item in placed if item[0].strip().lower() in wanted_names]
    if not placed:
        return ""
    start = str(start_key or "").strip()
    if not start.isdigit() or int(start) < 1:
        return " One Touch keys were not created. Type the first empty key."
    return _kyocera_one_touch(opener, origin, placed, int(start))


def _kyocera_fresh(opener: Any, origin: str) -> tuple[str, str, str]:
    """The New Contact page, its free address number, and its one-time token."""
    referer = f"{origin}/basic/AddrBook_Addr.htm"
    page_url = (
        f"{origin}/basic/AddrBook_Addr_NewCntct_Prpty.htm"
        "?arg1=1&arg2=0&arg3=&arg4=0&arg5=&arg6=&arg50=0"
    )
    try:
        status, body = _request(opener, page_url, "", "", basic=False, referer=referer)
    except OSError as exc:
        raise ValueError(_no_answer(exc)) from exc
    if status >= 400 or not body:
        raise ValueError("The copier did not show an address book TraKoRi could read.")
    form = body.decode("utf-8", "replace")
    model = ""
    try:
        _status, model_body = _request(
            opener,
            f"{origin}/js/jssrc/model/basic/AddrBook_Addr_NewCntct_Prpty.model.htm"
            "?arg1=1&arg2=0&arg3=&arg4=0&arg5=&arg6=&arg50=0",
            "", "", basic=False, referer=page_url,
        )
        model = model_body.decode("utf-8", "replace")
    except OSError:
        model = ""
    slots = _kyocera_slots(model or form)
    return form, (slots[0] if slots else ""), _kyocera_token(model)


def _kyocera_outcome(status: int, saved: bytes, *, require_result: bool) -> str:
    """'' when the save landed, 'system' when the copier faulted, otherwise 'failed'."""
    text = saved.decode("utf-8", "replace").lower()
    if "system error" in text:
        return "system"
    if _kyocera_failed(saved) or status in (301, 302, 303, 307, 308) or status >= 400 or not saved:
        return "failed"
    if "basicrslt" in text or "registered" in text or "success" in text:
        return ""
    if require_result:
        return "failed"
    return ""


def _kyocera_one_touch(opener: Any, origin: str, placed: list[tuple[str, str]], start: int) -> str:
    """Assign consecutive keys from the first empty one. A fault stops the pass."""
    if placed:
        time.sleep(_KYOCERA_WRITE_PAUSE)
    written = 0
    for index, (name, slot) in enumerate(placed):
        if index:
            time.sleep(_KYOCERA_WRITE_PAUSE)
        key = start + index
        try:
            token = _kyocera_one_touch_token(opener, origin, key)
        except ValueError as exc:
            return _one_touch_note(written, str(exc))
        if not token:
            return _one_touch_note(written, "The copier did not show a One Touch key.")
        address = _kyocera_address_number(opener, origin, name, slot)
        if str(address).isdigit():
            address = str(int(address))
        payload = _kyocera_one_touch_fields(key, address, name, token)
        page = (
            f"{origin}/adbk/otkset/Adbk_OtkSet_OtkSetPrty.htm"
            f"?arg1=1&arg2={key}&arg4=1"
        )
        try:
            status, saved = _request(
                opener, f"{origin}/adbk/otkset/set.cgi", "", "",
                urllib.parse.urlencode(payload).encode(),
                "application/x-www-form-urlencoded", basic=False,
                referer=page, timeout=30,
            )
        except OSError:
            return _one_touch_note(written, "The copier did not answer while writing One Touch keys.")
        problem = _one_touch_problem(status, saved)
        if problem == "system":
            return _one_touch_note(written, "The copier reported a system error. One Touch keys stopped.")
        if problem:
            return _one_touch_note(written, "The copier did not store a One Touch key.")
        written += 1
    return _one_touch_note(written, "")


def _one_touch_note(written: int, why: str) -> str:
    note = f" One Touch keys written: {written}."
    return f"{note} {why}" if why else note


def _one_touch_problem(status: int, saved: bytes) -> str:
    text = saved.decode("utf-8", "replace").lower()
    if "system error" in text or "turn the main power" in text:
        return "system"
    if status >= 400 or "adbk_extabk_err" in text:
        return "failed"
    return ""


def _kyocera_one_touch_token(opener: Any, origin: str, key: int) -> str:
    """A fresh one-time token for this key. Each key spends its own token."""
    query = f"?arg1=1&arg2={key}&arg4=1"
    page = f"{origin}/adbk/otkset/Adbk_OtkSet_OtkSetPrty.htm{query}"
    try:
        status, body = _request(opener, page, "", "", basic=False, referer=f"{origin}/adbk/otkset/")
    except OSError as exc:
        raise ValueError(_no_answer(exc)) from exc
    if status >= 400 or not body:
        raise ValueError("The copier did not show a One Touch key.")
    form = body.decode("utf-8", "replace")
    model = ""
    try:
        _status, model_body = _request(
            opener,
            f"{origin}/js/jssrc/model/adbk/otkset/Adbk_OtkSet_OtkSetPrty.model.htm{query}",
            "", "", basic=False, referer=page,
        )
        model = model_body.decode("utf-8", "replace")
    except OSError:
        model = ""
    return _kyocera_token(model) or _kyocera_token(form)


def _kyocera_one_touch_fields(key: int, address: str, name: str, token: str) -> list[tuple[str, str]]:
    """The captured One Touch save. Field order matches the working request."""
    return [
        ("okhtmfile", "/adbk/otkset/Adbk_ExtAbk_Rslt.htm"),
        ("failhtmfile", "/adbk/otkset/Adbk_ExtAbk_Err.htm"),
        ("func", "setOneTouchKeyProperty"),
        ("arg01", "1"),
        ("arg02", str(key)),
        ("arg04", "2"),
        ("arg05", address),
        ("tmpvalue", ""),
        ("hidden", token),
        ("arg03_OneTouchName", name),
        ("submit001", "Submit"),
    ]


def _kyocera_address_number(opener: Any, origin: str, name: str, fallback: str) -> str:
    """The address number the copier lists for this person. The saved slot is the fallback.

    Command Center may show 20 where the new-contact form issued 0020. The list wins when it has one.
    """
    wanted = name.strip().lower()
    if not wanted:
        return fallback
    referer = f"{origin}/basic/AddrBook_Addr.htm?arg1=1&arg2=0&arg3=&arg4=0&arg50=0"
    try:
        for page in range(1, 201):
            status, body = _request(
                opener,
                f"{origin}/js/jssrc/model/basic/AddrBook_Addr.jsonmodel.htm"
                f"?arg1={page}&arg2=0&arg3=&arg4=0&arg50=0",
                "", "", basic=False, referer=referer,
            )
            if status >= 400:
                return fallback
            rows = _kyocera_rows(body)
            if not rows:
                return fallback
            for row in rows:
                number = row["number"]
                if number.isdigit() and int(number) > 0 and row["name"].strip().lower() == wanted:
                    return number
            if len(rows) < 10:
                return fallback
    except OSError:
        return fallback
    return fallback


def _kyocera_named(opener: Any, origin: str, name: str) -> bool:
    """The save can outlast the request. The address list shows whether it landed."""
    wanted = name.strip().lower()
    if not wanted:
        return False
    referer = f"{origin}/basic/AddrBook_Addr.htm?arg1=1&arg2=0&arg3=&arg4=0&arg50=0"
    try:
        for page in range(1, 201):
            status, body = _request(
                opener,
                f"{origin}/js/jssrc/model/basic/AddrBook_Addr.jsonmodel.htm"
                f"?arg1={page}&arg2=0&arg3=&arg4=0&arg50=0",
                "", "", basic=False, referer=referer,
            )
            if status >= 400:
                return False
            rows = _kyocera_rows(body)
            if not rows:
                return False
            if any(row["name"].strip().lower() == wanted for row in rows):
                return True
            if len(rows) < 10:
                return False
    except OSError:
        return False
    return False


def _kyocera_failed(body: bytes) -> bool:
    text = body.decode("utf-8", "replace").lower()
    return "contact_basicerr" in text or "mes()[681]" in text


def _kyocera_slots(form: str) -> list[str]:
    """Free address numbers from this form. A missing list is not slot 0001."""
    match = re.search(r"emptyMemoryId\s*[:=]\s*['\"]([0-9/]+)", form)
    if not match:
        return []
    return [part for part in match.group(1).split("/") if part.isdigit()]


def _kyocera_slot(form: str) -> str:
    return _kyocera_slots(form)[0]


def _kyocera_token(text: str) -> str:
    """The form's hidden check, which the page keeps in its model rather than the input."""
    for name, value in _js_values(text):
        if name == "hiddenvalue" and value.isdigit():
            return value
    return ""


def _kyocera_add_fields(form: str, contact: dict[str, str], slot: str) -> dict[str, str]:
    """Build the exact New Contact POST that Command Center RX sends for an email contact.

    Matched field-for-field to a working manual "Add Contact" captured from the device,
    including the SMB/FTP placeholder fields and the 16-character "password unchanged"
    mask the page sends back. Earlier versions scraped the form and blanked values with a
    broad rule, which dropped or altered fields the firmware requires and faulted the
    machine (an F-code asking for a restart). `form` is no longer read; `_kyocera_store`
    still fills "hidden" with the live one-time token, and `slot` is the free address id.
    """
    mask = "*" * 16  # the copier's "leave this password unchanged" sentinel; echoed as-is
    name = contact["full_name"][:32] or contact["email"][:32]
    payload = {
        "okhtmfile": "/basic/Contact_BasicRslt.htm",
        "failhtmfile": "/basic/Contact_BasicErr.htm",
        "func": "addAbpPersonal",
        "arg01_PageNum": "1",
        "arg02_Sort": "0",
        "arg03_Search": "",
        "arg04_pageType": "0",
        "arg05_MemoryID": "",
        "arg12_SMBPassword": mask,
        "arg16_FTPPassword": mask,
        "arg50": "0",
        "arg25_furi": "",
        "arg51": "0",
        "arg35": "1",
        "hidden": "",  # _kyocera_store replaces this with the form's one-time token
        "arg06_sID": slot,
        "arg07_Name": name,
        "arg08_Email": contact["email"],
        "arg09_SMBAddress": "",
        "arg38": "445",
        "arg10_SMBPathName": "",
        "arg11_SMBLoginName": "",
        "SMBPassword": mask,
        "arg13_FTPAddress": "",
        "arg39": "21",
        "arg14_FTPPathName": "",
        "arg15_FTPLoginName": "",
        "FTPPassword": mask,
        "arg17_FAXNumber": "",
        "submit001": "Submit",
    }
    host = str(contact.get("smb_host") or "").strip()
    if host:
        payload["arg09_SMBAddress"] = host
        payload["arg10_SMBPathName"] = str(contact.get("smb_path") or "")
        payload["arg11_SMBLoginName"] = str(contact.get("smb_username") or "")
        secret = str(contact.get("smb_password") or "")
        if secret:
            payload["arg12_SMBPassword"] = secret
            payload["SMBPassword"] = secret
    return payload


def _rtl_opener(ip: str) -> Any:
    """Kyocera Command Center answers with a server error unless this cookie is already set."""
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(jar),
        urllib.request.HTTPSHandler(context=pinned_context(ip)),
    )
    jar.set_cookie(http.cookiejar.Cookie(
        version=0, name="rtl", value="0", port=None, port_specified=False,
        domain=ip, domain_specified=True, domain_initial_dot=False,
        path="/", path_specified=True, secure=False, expires=None,
        discard=True, comment=None, comment_url=None, rest={},
    ))
    return opener


def _input_value(text: str, name: str) -> str:
    for tag in re.findall(r"<input\b[\s\S]*?>", text, re.I):
        if _attr(tag, "name") == name:
            return _attr(tag, "value")
    return ""


def _form_named(text: str, name: str) -> str:
    match = re.search(rf'<form\b[^>]*name="{re.escape(name)}"[\s\S]*?</form>', text, re.I)
    return match.group(0) if match else ""


def _form_action(text: str) -> str:
    match = re.search(r'<form\b[^>]*name="SUBMIT_FORM"[^>]*>', text, re.I)
    if not match:
        return ""
    found = re.search(r'action="([^"]*)"', match.group(0), re.I)
    return found.group(1) if found else ""


def _first_form(text: str) -> str:
    match = re.search(r"<form\b[\s\S]*?</form>", text, re.I)
    return match.group(0) if match else ""


def _form_inputs(form: str) -> dict[str, str]:
    payload: dict[str, str] = {}
    for tag in re.findall(r"<input\b[\s\S]*?>", form, re.I):
        name = _attr(tag, "name")
        if not name or name in {"SUBMIT_FORM", "OK_Button"}:
            continue
        payload[name] = _attr(tag, "value")
    return payload


def _ricoh_wizard_steps(token: str, name: str, email: str, index: str) -> list[list[tuple[str, str]]]:
    """BASE, MAIL, then CONFIRM. BASE carries a free registration number and the name."""
    return [
        [
            ("mode", "ADDUSER"),
            ("step", "BASE"),
            ("wimToken", token),
            ("entryIndexIn", index),
            ("entryNameIn", name),
            ("entryDisplayNameIn", ""),
            ("entryTagInfoIn", "1"),
            ("entryTagInfoIn", "1"),
            ("entryTagInfoIn", "1"),
            ("entryTagInfoIn", "1"),
        ],
        [("mode", "ADDUSER"), ("step", "MAIL"), ("wimToken", token), ("mailAddressIn", email)],
        [
            ("wimToken", token),
            ("stepListIn", "BASE"),
            ("stepListIn", "MAIL"),
            ("mode", "ADDUSER"),
            ("step", "CONFIRM"),
        ],
    ]


def _ricoh_used_indexes(text: str) -> set[int]:
    """Registration numbers already on the address list."""
    used: set[int] = set()
    for raw in re.findall(r"""name=["']entryIndex["'][^>]*value=["'](\d+)""", text, re.I):
        used.add(int(raw))
    for raw in re.findall(r"""value=["'](\d+)["'][^>]*name=["']entryIndex["']""", text, re.I):
        used.add(int(raw))
    for raw in re.findall(r"""name=["'](\d{5})["']""", text):
        used.add(int(raw))
    return used


def _ricoh_free_index(used: set[int]) -> str:
    """The next free 5-digit registration number. The capture used 00002."""
    number = 1
    while number in used:
        number += 1
        if number > 99999:
            raise ValueError("The Ricoh address book has no free registration number.")
    used.add(number)
    return f"{number:05d}"


def _ricoh_send(ip: str, user: str, password: str, contacts: list[dict[str, str]]) -> str:
    """Each person goes through the address wizard. The CSV upload is not used."""
    _ricoh_store(ip, contacts, user, password)
    return ""


def _ricoh_busy(text: str) -> bool:
    low = text.lower()
    return "maximum allowable limit" in low or "exceeds the maximum" in low


def _ricoh_logout(opener: Any, origin: str) -> None:
    """Release this web session. Ricoh allows only a few signed-in users at once."""
    if not origin:
        return
    for path in (
        "/web/entry/en/websys/webArch/logout.cgi",
        "/web/guest/en/websys/webArch/logout.cgi",
    ):
        try:
            _request(opener, origin + path, "", "", basic=False, timeout=4)
            return
        except OSError:
            continue


def _ricoh_store(ip: str, contacts: list[dict[str, str]], user: str = "", password: str = "") -> None:
    """Add contacts through the MP-series wizard.

    Each entry opens the wizard, then posts BASE, MAIL, and CONFIRM. The CSV upload is not used.
    """
    opener = _signed_opener(ip, user, password, "ricoh")
    origin_used = str(getattr(opener, "trakori_ricoh_origin", "") or "")
    try:
        last = "The copier did not take the address book."
        pinned = origin_used
        origins = ((pinned,) if pinned else ()) + tuple(
            origin for origin in _origins(ip, "ricoh") if origin != pinned
        )
        for origin in origins:
            for side in _ricoh_sides(opener):
                base = f"{origin}/web/{side}/en/address"
                try:
                    status, body = _request(opener, f"{base}/adrsList.cgi", "", "", basic=False)
                except OSError as exc:
                    last = _no_answer(exc)
                    continue
                if status >= 400 or not body:
                    continue
                if _ricoh_locked(body):
                    raise ValueError(_RICOH_LOCK)
                text = body.decode("utf-8", "replace")
                if _ricoh_busy(text):
                    raise ValueError(
                        _ricoh_notice(text)
                        or "No. of users accessing the server exceeds the maximum allowable limit. Please try again later."
                    )
                token = _ricoh_wim(text)
                if not token:
                    last = "The copier did not show the address wizard."
                    continue
                origin_used = origin
                wizard = f"{base}/adrsSetUserWizard.cgi"
                ref = f"{base}/adrsList.cgi"
                used = {person["index"] for person in _ricoh_loaded_people(opener, base, ref) if person.get("index")}
                used.update(_ricoh_used_numbers(text))
                number = 1
                for contact in contacts:
                    while f"{number:05d}" in used:
                        number += 1
                    index = f"{number:05d}"
                    used.add(index)
                    number += 1
                    if not _ricoh_wizard_add(opener, wizard, ref, token, index, contact):
                        raise ValueError(f"The copier did not store {contact['full_name']}.")
                return
        raise ValueError(last)
    finally:
        _ricoh_logout(opener, origin_used or f"http://{ip}")


def _ricoh_wizard_add(opener: Any, wizard: str, ref: str, token: str,
                      index: str, contact: dict[str, str]) -> bool:
    """Open the Add User wizard, then BASE, MAIL, and CONFIRM.

    adrsGetUserWizard.cgi starts the wizard on the copier. Without that call the
    later steps never commit. BASE and MAIL answer [14]. CONFIRM answers with the
    stored row, and that row has to contain this registration number.
    """
    opened = wizard.replace("adrsSetUserWizard.cgi", "adrsGetUserWizard.cgi")
    try:
        status, body = _ricoh_post(
            opener, opened,
            [("mode", "ADDUSER"), ("outputSpecifyModeIn", "DEFAULT"), ("wimToken", token)],
            ref,
        )
    except OSError:
        return False
    if status >= 400 or not body:
        return False
    if _ricoh_locked(body):
        raise ValueError(_RICOH_LOCK)
    token = _ricoh_wim(body.decode("utf-8", "replace")) or token
    name = (contact.get("full_name") or contact.get("email") or contact.get("smb_host") or "Folder")[:20]
    email = str(contact.get("email") or "").strip()
    folder = _ricoh_unc(contact)
    steps_sent = ["BASE"]
    posts = [[
        ("mode", "ADDUSER"), ("step", "BASE"), ("wimToken", token),
        ("entryIndexIn", index), ("entryNameIn", name), ("entryDisplayNameIn", ""),
        ("entryTagInfoIn", "1"), ("entryTagInfoIn", "1"),
        ("entryTagInfoIn", "1"), ("entryTagInfoIn", "1"),
    ]]
    if "@" in email:
        steps_sent.append("MAIL")
        posts.append([
            ("mode", "ADDUSER"), ("step", "MAIL"), ("wimToken", token),
            ("mailAddressIn", email),
        ])
    if folder:
        steps_sent.append("FOLDER")
        posts.append(_ricoh_folder_fields(token, contact, folder))
    confirm = [("wimToken", token)]
    confirm.extend(("stepListIn", step) for step in steps_sent)
    confirm.extend([("mode", "ADDUSER"), ("step", "CONFIRM")])
    for fields in posts:
        try:
            status, body = _ricoh_post(opener, wizard, fields, ref)
        except OSError:
            return False
        if status >= 400 or not body or not _ricoh_step_accepted(body):
            return False
        if _ricoh_locked(body):
            raise ValueError(_RICOH_LOCK)
    try:
        status, body = _ricoh_post(opener, wizard, confirm, ref)
    except OSError:
        return False
    if status >= 400 or not body:
        return False
    if _ricoh_locked(body):
        raise ValueError(_RICOH_LOCK)
    return _ricoh_confirmed(body, index)


def _ricoh_unc(contact: dict[str, str]) -> str:
    """The shared-folder path the Ricoh wizard stores, \\\\computer\\share."""
    raw = str(contact.get("folder") or contact.get("unc") or contact.get("folder_path") or "").strip()
    if raw:
        return _hp_copier_unc(raw.replace("/", "\\"))
    host = str(contact.get("smb_host") or "").strip().strip("\\")
    path = str(contact.get("smb_path") or "").replace("/", "\\").strip()
    if path.startswith("\\"):
        return _hp_copier_unc(path)
    if not host:
        return ""
    path = path.strip("\\")
    built = f"\\\\{host}\\{path}" if path else f"\\\\{host}"
    return _hp_copier_unc(built)


def _ricoh_folder_secret(contact: dict[str, str]) -> str:
    for key in ("folder_password", "smb_password", "password"):
        value = contact.get(key)
        if value:
            return str(value)
    return ""


def _ricoh_folder_fields(token: str, contact: dict[str, str], unc: str) -> list[tuple[str, str]]:
    """FOLDER step. The copier reads the hidden Base64 password, not the visible box."""
    account = str(contact.get("folder_user") or contact.get("smb_username") or contact.get("username") or "")
    secret = _ricoh_folder_secret(contact)
    coded = base64.b64encode(secret.encode("utf-8")).decode("ascii") if secret else ""
    return [
        ("mode", "ADDUSER"), ("step", "FOLDER"), ("wimToken", token),
        ("folderProtocolIn", "SMB_O"),
        ("folderPortNoIn", "445"),
        ("folderServerNameIn", ""),
        ("folderPathNameIn", unc),
        ("folderAuthUserNameIn", account),
        ("folderPasswordUpdateIn", "ACCOUNTPWD_ON_RB" if secret else "ACCOUNTPWD_OFF_RB"),
        ("wk_folderPasswordIn", ""),
        ("folderPasswordIn", coded),
        ("wk_folderPasswordConfirmIn", ""),
        ("folderPasswordConfirmIn", coded),
    ]


def _ricoh_step_accepted(body: bytes) -> bool:
    """BASE and MAIL answer [14] when the copier accepts the step."""
    return body.decode("utf-8", "replace").strip() == "[14]"


def _ricoh_confirmed(body: bytes, index: str) -> bool:
    """CONFIRM returns the stored rows. This registration number has to be one of them."""
    text = body.decode("utf-8", "replace").strip()
    if not text.startswith("["):
        start = text.find("[")
        text = text[start:] if start >= 0 else ""
    rows = _ricoh_entry_rows(text) or []
    return any(_ricoh_row_person(row).get("index") == index for row in rows)


def _ricoh_get(opener: Any, url: str, referer: str = "") -> tuple[int, bytes]:
    """GET with the XHR header the address list uses. A cache-buster is added when missing."""
    if "_=" not in url:
        url = f"{url}{'&' if '?' in url else '?'}_={int(time.time() * 1000)}"
    headers = {"X-Requested-With": "XMLHttpRequest"}
    if referer:
        headers["Referer"] = referer
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with opener.open(request, timeout=15) as response:
            return response.status, response.read(1_000_000)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(1_000_000)


def _ricoh_post(opener: Any, url: str, fields: list[tuple[str, str]], referer: str) -> tuple[int, bytes]:
    """POST the wizard step with the XHR header the page requires."""
    data = urllib.parse.urlencode(fields).encode()
    headers = {
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "X-Requested-With": "XMLHttpRequest",
        "Referer": referer,
    }
    request = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with opener.open(request, timeout=15) as response:
            return response.status, response.read(1_000_000)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(1_000_000)


def _ricoh_wim(text: str) -> str:
    """The session's wimToken, from a hidden input or a script value on adrsList."""
    token = _field(text, "wimToken")
    if token.isdigit():
        return token
    match = re.search(r"wimToken['\"]?\s*[:=]\s*['\"]?(\d{4,})", text)
    return match.group(1) if match else ""


def _ricoh_entry_rows(text: str) -> list[list] | None:
    """adrsListLoadEntry.cgi returns a JavaScript array, one row per person."""
    raw = text.strip()
    if not raw.startswith("["):
        return None
    raw = re.sub(r"\btrue\b", "True", raw)
    raw = re.sub(r"\bfalse\b", "False", raw)
    raw = re.sub(r"\bnull\b", "None", raw)
    try:
        data = ast.literal_eval(raw)
    except (SyntaxError, ValueError):
        return None
    if not isinstance(data, list):
        return None
    return [row for row in data if isinstance(row, list)]


def _ricoh_row_person(row: list) -> dict[str, str]:
    """One loader row. Email is the field with @. A folder path starts with a backslash."""
    cells = [html.unescape(str(cell)).strip() for cell in row]
    index = ""
    if len(cells) > 2 and cells[2].isdigit():
        index = f"{int(cells[2]):05d}"
    name = cells[3] if len(cells) > 3 else ""
    email = next((cell for cell in cells if "@" in cell and " " not in cell), "")
    folder = next((cell for cell in cells if cell.startswith("\\")), "")
    return {"name": name, "email": email, "index": index, "folder": folder}


def _ricoh_loaded_people(opener: Any, base: str, referer: str) -> list[dict[str, str]]:
    """People from adrsListLoadEntry.cgi, 50 at a time, until a short page."""
    found: list[dict[str, str]] = []
    for page in range(1, 41):
        url = f"{base}/adrsListLoadEntry.cgi?listCountIn=50&getCountIn={page}"
        try:
            status, body = _ricoh_get(opener, url, referer)
        except OSError:
            break
        rows = _ricoh_entry_rows(body.decode("utf-8", "replace")) if status < 400 else None
        if not rows:
            break
        for row in rows:
            person = _ricoh_row_person(row)
            if person["name"] or person["email"] or person["index"]:
                found.append(person)
        if len(rows) < 50:
            break
    return found


def _ricoh_used_numbers(text: str) -> set[str]:
    """Registration numbers already in use, so a free entryIndexIn can be chosen.

    The list page marks each person with a radio named entryIndex. The capture used 00002.
    """
    used: set[str] = set()
    for value in re.findall(r"entryIndex\w*['\"]?\s*[:=]\s*['\"]?0*(\d{1,5})", text):
        used.add(f"{int(value):05d}")
    for value in re.findall(r"""name=["']entryIndex["'][^>]*value=["']0*(\d{1,5})""", text, re.I):
        used.add(f"{int(value):05d}")
    if not used:
        for value in re.findall(r"\b(\d{5})\b", text):
            used.add(value)
    return used


def _ricoh_wizard_store(ip: str, user: str, password: str, contacts: list[dict[str, str]]) -> str:
    _ricoh_store(ip, contacts, user, password)
    return ""


def _ricoh_notice(text: str) -> str:
    """The sentence this address page is showing in place of the list."""
    found = ""
    for row in re.findall(r'<tr[^>]*class="[^"]*responseMessage[^"]*"[\s\S]*?</tr>', text, re.I):
        cells = [_plain(cell) for cell in re.findall(r"<td\b[^>]*>([\s\S]*?)</td>", row, re.I)]
        sentence = " ".join(cell for cell in cells if cell and cell.lower() != "error").strip()
        if sentence:
            found = sentence
    return found


def _ricoh_entries(text: str) -> list[dict[str, str]]:
    """People on the address list. A row's radio carries the registration number and name."""
    people: dict[str, dict[str, str]] = {}
    order: list[str] = []

    def keep(name: str, email: str) -> None:
        name = html.unescape(name or "").strip()
        email = html.unescape(email or "").strip()
        if email and "@" not in email:
            email = ""
        if not name and not email:
            return
        key = (email or name).lower()
        person = people.get(key)
        if person is None:
            people[key] = {"name": name, "email": email}
            order.append(key)
            return
        if name and not person["name"]:
            person["name"] = name
        if email and not person["email"]:
            person["email"] = email

    for row in re.findall(r"<tr\b[\s\S]*?</tr>", text, re.I):
        match = re.search(r"""name=["']entryIndex["'][^>]*value=["']([^"']*)["']""", row, re.I)
        if not match and "@" not in row:
            continue
        cells = [_plain(cell) for cell in re.findall(r"<t[dh]\b[^>]*>([\s\S]*?)</t[dh]>", row, re.I)]
        email = next((cell for cell in cells if "@" in cell and " " not in cell), "")
        name = ""
        if match and "," in match.group(1):
            name = match.group(1).split(",", 1)[1]
        if not name:
            name = next((cell for cell in cells if cell and "@" not in cell and not cell.isdigit()), "")
        keep(name, email)
    return [people[key] for key in order]


def _ricoh_web_people(ip: str, user: str, password: str) -> list[dict[str, str]]:
    """Read the MP address book from adrsListLoadEntry.cgi, then log out."""
    opener = _signed_opener(ip, user, password, "ricoh")
    origin = str(getattr(opener, "trakori_ricoh_origin", "") or f"http://{ip}")
    try:
        home, side = _ricoh_address_home(opener, ip)
        base = f"{home}/web/{side}/en/address"
        _status, body = _request(opener, f"{base}/adrsList.cgi", "", "", basic=False)
        text = body.decode("utf-8", "replace")
        if _ricoh_busy(text):
            raise ValueError(_ricoh_notice(text))
        loaded = _ricoh_loaded_people(opener, base, f"{base}/adrsList.cgi")
        entries = loaded or _ricoh_entries(text)
        notice = _ricoh_notice(text)
        if notice and not entries:
            raise ValueError(notice)
        found = []
        token = _wim_token(text)
        for person in entries:
            item = {"name": person.get("name", ""), "email": person.get("email", "")}
            folder = str(person.get("folder") or "")
            if folder.startswith("\\"):
                host, path = _hp_folder(folder)
                if host and path:
                    item["smb_host"] = host
                    item["smb_path"] = path
            user = str(person.get("smb_username") or "").strip()
            if user:
                item["smb_username"] = user
            secret = kept_password(str(person.get("smb_password") or ""))
            if secret:
                item["smb_password"] = secret
            index = str(person.get("index") or "").strip()
            if item.get("smb_host") and index and token:
                login = _ricoh_entry_login(opener, base, token, index)
                if login.get("smb_username") and not item.get("smb_username"):
                    item["smb_username"] = login["smb_username"]
                if login.get("smb_password"):
                    item["smb_password"] = login["smb_password"]
                token = login.get("token") or token
            found.append(item)
        return found
    finally:
        _ricoh_logout(opener, origin)


def folder_secret(value: str) -> str:
    """A real folder password. Page text and a box longer than a password are left out."""
    text = kept_password(value)
    if not text or len(text) > 256 or "<" in text or ">" in text:
        return ""
    return text


def _ricoh_shown_secret(value: str) -> str:
    """A folder password from the change page. The hidden box is Base64 when the copier fills it."""
    kept = folder_secret(value)
    if not kept:
        return ""
    if re.fullmatch(r"[A-Za-z0-9+/]+={0,2}", kept) and len(kept) % 4 == 0 and len(kept) >= 4:
        try:
            decoded = base64.b64decode(kept, validate=True).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            decoded = ""
        if decoded and decoded.isprintable() and folder_secret(decoded):
            return decoded
    return kept


def _ricoh_entry_login(opener: Any, base: str, token: str, index: str) -> dict[str, str]:
    """Open one address entry the way Change does. This reads the form and does not save it."""
    fields = [
        ("mode", "MODUSER"),
        ("outputSpecifyModeIn", "PROGRAMMED"),
        ("entryIndexIn", index),
        ("wimToken", token),
    ]
    referer = f"{base}/adrsList.cgi"
    for cgi in ("adrsGetUserWizard.cgi", "adrsGetUser.cgi"):
        try:
            status, body = _ricoh_post(opener, f"{base}/{cgi}", fields, referer)
        except OSError:
            continue
        if status >= 400 or not body or _ricoh_locked(body):
            continue
        page = body.decode("utf-8", "replace")
        user = _field(page, "folderAuthUserNameIn")
        visible = folder_secret(_field(page, "wk_folderPasswordIn"))
        hidden = _ricoh_shown_secret(_field(page, "folderPasswordIn"))
        secret = visible or hidden
        if not user and not secret and "folderPathNameIn" not in page and "folderAuthUserNameIn" not in page:
            continue
        found = {"token": _wim_token(page) or token}
        if user:
            found["smb_username"] = user
        if secret:
            found["smb_password"] = secret
        return found
    return {}


def _ricoh_people(ip: str, user: str, password: str) -> list[dict[str, str]]:
    return _ricoh_web_people(ip, user, password)


def _wim_token(text: str) -> str:
    """The address-list token, from a field or from the page script."""
    token = _field(text, "wimToken")
    if token.isdigit():
        return token
    match = re.search(
        r"""wimToken(?:%3[Dd]|=|['"]\s*[:=]\s*['"]|\s*[:=]\s*['"]?)(\d{3,})""",
        text,
        re.I,
    )
    return match.group(1) if match else ""


def _ricoh_address_home(opener: Any, ip: str) -> tuple[str, str]:
    """The list page that carries wimToken. No CSV address-book check."""
    last_exc: BaseException | None = None
    saw_lock = False
    saw_login = False
    saw_notice = ""
    pinned = str(getattr(opener, "trakori_ricoh_origin", "") or "")
    origins = (pinned,) if pinned else _origins(ip, "ricoh")
    for origin in origins:
        for side in _ricoh_sides(opener):
            try:
                status, body = _request(
                    opener, f"{origin}/web/{side}/en/address/adrsList.cgi", "", "", basic=False,
                )
            except OSError as exc:
                last_exc = exc
                continue
            text = body.decode("utf-8", "replace")
            if _ricoh_busy(text):
                raise ValueError(
                    _ricoh_notice(text)
                    or "No. of users accessing the server exceeds the maximum allowable limit. Please try again later."
                )
            if "do not have privileges" in text.lower():
                saw_lock = True
                continue
            notice = _ricoh_notice(text)
            entries = _ricoh_entries(text)
            if status < 400 and _wim_token(text) and (entries or not notice):
                return origin, side
            if notice:
                saw_notice = notice
                continue
            if _login_page(body):
                saw_login = True
    if saw_notice:
        raise ValueError(saw_notice)
    if saw_lock:
        raise ValueError(_locked_message("ricoh", "address", opener, ip))
    if saw_login:
        raise ValueError(
            "The address list is still on the sign-in page. Enter the copier username. "
            "Leave the password blank when this copier does not use one."
        )
    if isinstance(last_exc, OSError):
        raise ValueError(_no_answer(last_exc)) from last_exc
    raise ValueError("The address list did not include a wimToken.")


def _ricoh_list_token(opener: Any, origin: str, side: str) -> str:
    status, body = _request(opener, f"{origin}/web/{side}/en/address/adrsList.cgi", "", "", basic=False)
    text = body.decode("utf-8", "replace")
    token = _wim_token(text)
    if "do not have privileges" in text.lower():
        raise ValueError(_RICOH_LOCK)
    notice = _ricoh_notice(text)
    if notice and not _ricoh_entries(text):
        raise ValueError(notice)
    if _login_page(body):
        raise ValueError(
            "The address list is still on the sign-in page. Enter the copier username. "
            "Leave the password blank when this copier does not use one."
        )
    if status >= 400 or not token:
        raise ValueError("The address list did not include a wimToken.")
    return token


def _ricoh_wizard_one(opener: Any, origin: str, side: str, name: str, email: str, index: str) -> None:
    """BASE, then MAIL, then CONFIRM, for one free registration number."""
    token = _ricoh_list_token(opener, origin, side)
    url = f"{origin}/web/{side}/en/address/adrsSetUserWizard.cgi"
    referer = f"{origin}/web/{side}/en/address/adrsList.cgi"
    steps = _ricoh_wizard_steps(token, name or email, email, index)
    for pairs in steps:
        status, body = _ricoh_wizard_post(opener, url, _token_pairs(pairs, token), referer)
        text = body.decode("utf-8", "replace")
        if _ricoh_locked(body):
            raise ValueError(_RICOH_LOCK)
        notice = _ricoh_notice(text)
        refused = notice and any(
            word in notice.lower()
            for word in ("exceed", "privilege", "fail", "cannot", "unable", "denied", "try again")
        )
        if status >= 400 or _login_page(body) or refused:
            detail = notice or f"The copier answered HTTP {status}."
            raise ValueError(f"The copier did not store {name or email}. {detail}")
        token = _wim_token(text) or token


def _token_pairs(pairs: list[tuple[str, str]], token: str) -> list[tuple[str, str]]:
    return [(key, token if key == "wimToken" else value) for key, value in pairs]


def _ricoh_wizard_post(opener: Any, url: str, pairs: list[tuple[str, str]], referer: str) -> tuple[int, bytes]:
    data = urllib.parse.urlencode(pairs).encode()
    return _request(
        opener, url, "", "", data, "application/x-www-form-urlencoded",
        basic=False, referer=referer, extra={"X-Requested-With": "XMLHttpRequest"},
    )


def _deliver_book(ip: str, user: str, password: str, kind: str, payload: bytes) -> None:
    opener = _signed_opener(ip, user, password, kind)
    if kind == "ricoh":
        _ricoh_guard(ip, opener=opener)
    last = "The copier did not take the address book."
    for origin in _origins(ip, kind):
        for path in _IMPORTS.get(kind, _IMPORTS["other"]):
            url = f"{origin}{path}"
            try:
                status, body = _post_file(opener, url, user, password, payload)
            except OSError as exc:
                last = str(exc) or last
                continue
            if _ricoh_locked(body):
                raise ValueError(_RICOH_LOCK)
            if status < 400 and body and not _login_page(body):
                return
            last = f"The copier answered HTTP {status}."
    raise ValueError(last)


def _post_file(opener: Any, url: str, user: str, password: str, payload: bytes) -> tuple[int, bytes]:
    boundary = "trakori-address"
    body = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="address-book.csv"\r\n'
        "Content-Type: text/csv\r\n\r\n"
    ).encode() + payload + f"\r\n--{boundary}--\r\n".encode()
    return _request(opener, url, user, password, body, f"multipart/form-data; boundary={boundary}", basic=False)


def people_from_document(body: bytes) -> list[dict[str, str]] | None:
    text = _text(body)
    if not text:
        return None
    if text.startswith("<"):
        return _people_xml(text)
    if text.startswith("{") or text.startswith("["):
        return _people_json(text)
    if _looks_like_csv(text):
        return _people_csv(text)
    return _people_html(text)


def kept_password(value: str) -> str:
    """A real SMTP password. A blank or a mask of dots is not one."""
    text = (value or "").strip()
    if not text or set(text) <= set("*•●·"):
        return ""
    if text.lower() in {"password", "secret", "hidden", "not displayed", "(hidden)", "saved"}:
        return ""
    return text


def smtp_from_document(body: bytes) -> dict[str, Any] | None:
    text = _text(body)
    if not text or not re.search(r"smtp", text, re.I):
        return None
    rows = _fields(text)
    if not any(role == "host" for role, _key, _value, _secret in rows):
        return None
    view = {
        "host": "", "port": "", "user": "", "reply": "", "security": "", "auth": "",
        "password": "", "password_set": False,
    }
    for role, _key, value, secret in rows:
        if secret or role == "password":
            kept = kept_password(value)
            if len(kept) > len(view["password"]):
                view["password"] = kept
            view["password_set"] = view["password_set"] or bool(kept) or secret
            continue
        if not role or view.get(role):
            continue
        view[role] = value
    return view


def _kyocera_rows(body: bytes) -> list[dict[str, str]]:
    """One page of the address list. A repeated placeholder row is not a person."""
    text = body.decode("utf-8", "replace").replace("\\'", "'")
    text = re.sub(r",(\s*[\]}])", r"\1", text)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return []
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return []
    rows = data.get("dataList") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return []
    found: list[dict[str, str]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        number = str(row.get("AddrNumber") or "").strip()
        if not number.isdigit():
            continue
        found.append({"number": number, "name": str(row.get("AddrType") or "").strip()})
    numbers = {row["number"] for row in found}
    if len(found) > 1 and len(numbers) == 1:
        return []
    return found


def _kyocera_contact(text: str) -> dict[str, str]:
    values = dict(_js_values(text))
    email = str(values.get("emailAddress") or "").strip()
    if "@" not in email:
        email = ""
    person = {"name": str(values.get("name") or "").strip(), "email": email}
    host = str(values.get("smbHostName") or values.get("smbAddress") or "").strip()
    path = str(values.get("smbPathName") or values.get("smbShareName") or "").strip()
    user = str(values.get("smbLoginName") or values.get("smbLoginUserName") or "").strip()
    secret = kept_password(str(
        values.get("smbPassword") or values.get("smbLoginPassword") or values.get("SMBPassword") or ""
    ))
    if host:
        person["smb_host"] = host
    if path:
        person["smb_path"] = path
    if user:
        person["smb_username"] = user
    if secret:
        person["smb_password"] = secret
    return person


def _kyocera_web_people(ip: str, user: str, password: str) -> list[dict[str, str]]:
    """Command Center keeps each person's email on that person's own page."""
    opener = _signed_opener(ip, user, password, "kyocera")
    try:
        origin = _kyocera_origin(opener, ip)
        referer = f"{origin}/basic/AddrBook_Addr.htm?arg1=1&arg2=0&arg3=&arg4=0&arg50=0"
        _request(opener, referer, "", "", basic=False, referer=f"{origin}/")
    except OSError as exc:
        raise ValueError(_no_answer(exc)) from exc
    people: list[dict[str, str]] = []
    seen: set[str] = set()
    for page in range(1, 201):
        try:
            status, body = _request(
                opener,
                f"{origin}/js/jssrc/model/basic/AddrBook_Addr.jsonmodel.htm"
                f"?arg1={page}&arg2=0&arg3=&arg4=0&arg50=0",
                "", "", basic=False, referer=referer,
            )
        except OSError as exc:
            raise ValueError(_no_answer(exc)) from exc
        if status >= 400:
            if page == 1 and not people:
                raise ValueError("The copier could not open its address book.")
            break
        rows = [row for row in _kyocera_rows(body) if row["number"] not in seen]
        if not rows:
            break
        for row in rows:
            seen.add(row["number"])
            person = _kyocera_one(opener, origin, referer, row["number"])
            if not person["name"]:
                person["name"] = row["name"]
            people.append(person)
        if len(rows) < 10:
            break
    return people


def _kyocera_one(opener: Any, origin: str, referer: str, number: str) -> dict[str, str]:
    query = f"arg1=1&arg2=0&arg3=&arg4=1&arg5={urllib.parse.quote(number)}&arg6=0&arg50=0"
    page = f"{origin}/basic/AddrBook_Addr_NewCntct_Prpty.htm?{query}"
    model = f"{origin}/js/jssrc/model/basic/AddrBook_Addr_NewCntct_Prpty.model.htm?{query}"
    try:
        _status, body = _request(opener, model, "", "", basic=False, referer=referer)
        person = _kyocera_contact(body.decode("utf-8", "replace"))
        if person.get("name") or person.get("email") or person.get("smb_host"):
            return person
        _request(opener, page, "", "", basic=False, referer=referer)
        _status, body = _request(opener, model, "", "", basic=False, referer=page)
    except OSError as exc:
        raise ValueError(_no_answer(exc)) from exc
    return _kyocera_contact(body.decode("utf-8", "replace"))


def _kyocera_people(ip: str, user: str, password: str) -> list[dict[str, str]]:
    create = _soap(
        "http://www.kyoceramita.com/ws/km-wsdl/setting/address_book/create_personal_address_enumeration",
        "<ns1:create_personal_address_enumerationRequest>25</ns1:create_personal_address_enumerationRequest>",
    )
    last = "The copier did not show an address book TraKoRi could read."
    for scheme in ("https", "http"):
        url = f"{scheme}://{ip}:9091/ws/km-wsdl/setting/address_book"
        try:
            status, body = _request(_opener(), url, user, password, create, "application/soap+xml")
        except OSError as exc:
            last = str(exc) or last
            continue
        if status >= 400:
            continue
        number = _tag_text(body, "enumeration")
        if not number:
            continue
        listed = _soap(
            "http://www.kyoceramita.com/ws/km-wsdl/setting/address_book/get_personal_address_list",
            f"<ns1:get_personal_address_listRequest>{_xml(number)}</ns1:get_personal_address_listRequest>",
        )
        status, body = _request(_opener(), url, user, password, listed, "application/soap+xml")
        people = people_from_document(body)
        if people is not None:
            return people
    raise ValueError(last)


def _konica_people(ip: str, user: str, password: str) -> list[dict[str, str]]:
    versions = (("6", "7"), ("5", "7"), ("4", "7"), ("3", "7"))
    targets = (f"http://{ip}:50001/OpenAPI", f"https://{ip}:50003/OpenAPI")
    last = "The copier did not show an address book TraKoRi could read."
    for url in targets:
        opener = _opener()
        for major, minor in versions:
            login = _konica_envelope(major, minor, "AppReqLogin", f"""
                <OperatorInfo><UserType>{_xml(user)}</UserType><UserName>{_xml(user)}</UserName>
                <Password>{_xml(password)}</Password></OperatorInfo><TimeOut>60</TimeOut>""")
            try:
                status, body = _request(opener, url, user, password, login, "text/xml")
            except OSError as exc:
                last = str(exc) or last
                break
            if status >= 400:
                continue
            key = _tag_text(body, "AuthKey")
            if not key:
                continue
            people: list[dict[str, str]] = []
            start = 1
            while start < 2000:
                query = _konica_envelope(major, minor, "AppReqGetAbbr", f"""
                    <OperatorInfo><AuthKey>{_xml(key)}</AuthKey></OperatorInfo>
                    <AbbrListCondition><SearchKey>None</SearchKey><WellUse>false</WellUse>
                    <ObtainCondition><Type>OffsetList</Type><OffsetRange>
                    <Start>{start}</Start><Length>100</Length></OffsetRange></ObtainCondition>
                    </AbbrListCondition>""")
                status, body = _request(opener, url, user, password, query, "text/xml")
                page = people_from_document(body) or []
                if not page:
                    break
                people.extend(page)
                if len(page) < 100:
                    break
                start += 100
            _request(opener, url, user, password, _konica_envelope(
                major, minor, "AppReqLogout", f"<OperatorInfo><AuthKey>{_xml(key)}</AuthKey></OperatorInfo>",
            ), "text/xml")
            return people
    raise ValueError(last)


def _soap(action: str, inner: str) -> bytes:
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<env:Envelope xmlns:env="http://www.w3.org/2003/05/soap-envelope" '
        'xmlns:ns1="http://www.kyoceramita.com/ws/km-wsdl/setting/address_book">'
        f'<env:Header><wsa:Action xmlns:wsa="http://www.w3.org/2005/08/addressing">{action}</wsa:Action></env:Header>'
        f"<env:Body>{inner}</env:Body></env:Envelope>"
    ).encode()


def _konica_envelope(major: str, minor: str, call: str, inner: str) -> bytes:
    space = f"http://www.konicaminolta.com/service/OpenAPI-{major}-{minor}"
    header = f"http://www.konicaminolta.com/Header/OpenAPI-{major}-{minor}"
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<SOAP-ENV:Envelope xmlns:SOAP-ENV="http://schemas.xmlsoap.org/soap/envelope/">'
        "<SOAP-ENV:Header>"
        f'<me:AppReqHeader xmlns:me="{header}">'
        '<ApplicationID xmlns="">0</ApplicationID><UserName xmlns=""></UserName><Password xmlns=""></Password>'
        f'<Version xmlns=""><Major>{major}</Major><Minor>{minor}</Minor></Version>'
        '<AppManagementID xmlns="">0</AppManagementID></me:AppReqHeader></SOAP-ENV:Header>'
        f'<SOAP-ENV:Body><{call} xmlns="{space}">{inner}</{call}></SOAP-ENV:Body></SOAP-ENV:Envelope>'
    ).encode()


_XEROX_NS = "http://www.fujixerox.co.jp"
_XEROX_BOOK = "/ssm/Management/Anonymous/AddressBook"
_XEROX_BOOK_ACTION = _XEROX_NS + "/2003/12/ssm/management/addressBook#GetAddress"
_XEROX_CONFIG = "/ssm/Management/StatusConfig"
_XEROX_CONFIG_ACTION = _XEROX_NS + "/2003/12/ssm/management/statusConfig#GetAttribute"
_XEROX_SET_ACTION = _XEROX_NS + "/2003/12/ssm/management/statusConfig#SetAttribute"
_XEROX_RESOURCE = "/ssm/Management/SystemResource"
_XEROX_RESOURCE_ACTION = _XEROX_NS + "/2014/08/ssm/management/systemresource#GetSystemResource"
_XEROX_CONTACT = _XEROX_NS + "/2014/08/ssm/management/contact"
_XEROX_CONTACT_MSG = _XEROX_NS + "/2014/08/ssm/management/message"
_XEROX_CONTACT_CLIENT = _XEROX_NS + "/2014/08/ssm/management/soap/epr/client"
_XEROX_CONTACT_PATH = "/ssm/Management/Contact"
_XEROX_MSG = _XEROX_NS + "/2014/08/ssm/management/message"
_XEROX_MAIL = "urn:fujixerox:names:ssm:1.0:management:mailProtocol"


def _xerox_local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _xerox_text(node: ET.Element) -> str:
    return "".join(node.itertext()).strip()


def _xerox_child(node: ET.Element, name: str) -> ET.Element | None:
    for child in list(node):
        if _xerox_local(child.tag) == name:
            return child
    return None


def _xerox_soap(opener: Any, url: str, action: str, body: str,
               extra: dict[str, str] | None = None) -> tuple[int, bytes]:
    headers = {"SOAPAction": f'"{action}"'}
    if extra:
        headers.update(extra)
    return _request(
        opener, url, "", "", body.encode(), "text/xml; charset=utf-8",
        basic=False, extra=headers, timeout=20,
    )


def _xerox_addresses(body: bytes) -> list[dict[str, str]] | None:
    """Local address-book entries. Mail and SMB contacts are the rows TraKoRi can use."""
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        return None
    if not any(_xerox_local(node.tag) == "GetAddressResponse" for node in root.iter()):
        return None
    people: list[dict[str, str]] = []
    for entry in root.iter():
        if _xerox_local(entry.tag) != "Address" or _xerox_child(entry, "Identifier") is None:
            continue
        name_node = _xerox_child(entry, "Name")
        name = _xerox_text(name_node) if name_node is not None else ""
        email = ""
        mail = _xerox_child(entry, "Mail")
        if mail is not None:
            box = _xerox_child(mail, "Address")
            email = _xerox_text(box) if box is not None else ""
            if "@" not in email:
                email = ""
            if not name:
                given = _xerox_child(mail, "GivenName")
                surname = _xerox_child(mail, "Surname")
                name = " ".join(
                    part for part in (
                        _xerox_text(given) if given is not None else "",
                        _xerox_text(surname) if surname is not None else "",
                    ) if part
                )
        person = {"name": name, "email": email}
        server = _xerox_child(entry, "Server")
        if server is not None:
            kind = _xerox_child(server, "Type")
            host = _xerox_child(server, "Address")
            volume = _xerox_child(server, "Volume")
            account = _xerox_child(server, "UserName")
            if kind is not None and _xerox_text(kind).upper() == "SMB":
                if host is not None and _xerox_text(host):
                    person["smb_host"] = _xerox_text(host)
                if volume is not None and _xerox_text(volume):
                    person["smb_path"] = _xerox_text(volume)
                if account is not None and _xerox_text(account):
                    person["smb_username"] = _xerox_text(account)
                secret = _xerox_child(server, "Password")
                kept = kept_password(_xerox_text(secret) if secret is not None else "")
                if kept:
                    person["smb_password"] = kept
        if person["name"] or person["email"] or person.get("smb_host"):
            people.append(person)
    return people


def _xerox_people(ip: str) -> list[dict[str, str]]:
    """The VersaLink address book is the management service, not the web shell."""
    opener = _opener()
    envelope = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">'
        "<soap:Body>"
        f'<adrs:GetAddress xmlns:adrs="{_XEROX_NS}/2003/12/ssm/management/addressBook">'
        "</adrs:GetAddress></soap:Body></soap:Envelope>"
    )
    last_exc: BaseException | None = None
    for origin in _origins(ip, "xerox"):
        try:
            status, body = _xerox_soap(opener, f"{origin}{_XEROX_BOOK}", _XEROX_BOOK_ACTION, envelope)
        except OSError as exc:
            last_exc = exc
            continue
        people = _xerox_addresses(body)
        if status < 400 and people is not None:
            return people
    if last_exc:
        raise ValueError(_no_answer(last_exc))
    raise ValueError("The copier answered, but did not show an address book TraKoRi could read.")


def _xerox_xml(value: Any) -> str:
    return html.escape(str(value or ""), quote=False)


def _xerox_name_parts(full: str, email: str) -> tuple[str, str, str]:
    display = (full or "").strip() or (email.split("@", 1)[0] if email else "")
    parts = display.split()
    if len(parts) >= 2:
        given, sur = parts[0], " ".join(parts[1:])
    else:
        given, sur = display, ""
    return display, given, sur


def _xerox_smb_volume_path(contact: dict[str, Any]) -> tuple[str, str]:
    """Volume is //server and Path is /share. Both use the computer entered for this person."""
    raw = str(contact.get("folder") or contact.get("unc") or "").strip()
    host = str(contact.get("smb_host") or "").strip().strip("\\/")
    path = str(contact.get("smb_path") or "").strip()
    if raw:
        parts = [part for part in raw.replace("\\", "/").split("/") if part]
        if parts:
            host = host or parts[0]
            path = path or "/".join(parts[1:])
    path = path.replace("\\", "/").strip("/")
    host = _hp_share_host(host)
    volume = f"//{host}" if host else ""
    return volume, (f"/{path}" if path else "")


def _xerox_destinations(contact: dict[str, Any]) -> str:
    out = ""
    email = str(contact.get("email") or "").strip()
    if "@" in email:
        out += (
            "<ct:Destination><ct:Type>Mail</ct:Type><ct:Favorite>false</ct:Favorite>"
            f'<ct:Mail><ct:Address xml:space="preserve">{_xerox_xml(email)}</ct:Address></ct:Mail>'
            "</ct:Destination>"
        )
    host = _hp_share_host(str(contact.get("smb_host") or "").strip())
    volume, path = _xerox_smb_volume_path(contact)
    if host or volume:
        port = str(contact.get("smb_port") or "445")
        user = str(contact.get("smb_username") or contact.get("username") or "")
        secret = str(contact.get("smb_password") or contact.get("password") or "")
        out += (
            "<ct:Destination><ct:Type>Server</ct:Type><ct:Favorite>false</ct:Favorite>"
            "<ct:Server><ct:Type>SMB</ct:Type><ct:Alias xml:space=\"preserve\"></ct:Alias>"
            f'<ct:Address xml:space="preserve">{_xerox_xml(host)}</ct:Address>'
            f"<ct:Port>{_xerox_xml(port)}</ct:Port>"
            f'<ct:UserName xml:space="preserve">{_xerox_xml(user)}</ct:UserName>'
            f'<ct:Password xml:space="preserve">{_xerox_xml(secret)}</ct:Password>'
            f'<ct:Volume xml:space="preserve">{_xerox_xml(volume)}</ct:Volume>'
            f'<ct:Path xml:space="preserve">{_xerox_xml(path)}</ct:Path>'
            "</ct:Server></ct:Destination>"
        )
    return out


def _xerox_add_soap(contact: dict[str, Any]) -> str:
    email = str(contact.get("email") or "").strip()
    display, given, sur = _xerox_name_parts(str(contact.get("full_name") or contact.get("name") or ""), email)
    action = f"{_XEROX_CONTACT}#AddContact"
    return (
        '<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"><soap:Header>'
        f'<msg:MessageInformation xmlns:msg="{_XEROX_CONTACT_MSG}">'
        "<msg:MessageExchangeType>RequestResponse</msg:MessageExchangeType>"
        "<msg:MessageType>Request</msg:MessageType>"
        f"<msg:Action>{action}</msg:Action>"
        f"<msg:From><msg:Address>{_XEROX_CONTACT_CLIENT}</msg:Address><msg:ReferenceParameters/></msg:From>"
        "</msg:MessageInformation></soap:Header><soap:Body>"
        f'<ct:AddContact xmlns:ct="{_XEROX_CONTACT}"><ct:DataSource>Local</ct:DataSource><ct:Contacts>'
        "<ct:Contact><ct:Type>Destination</ct:Type><ct:Favorite>false</ct:Favorite>"
        f'<ct:DisplayName xml:space="preserve">{_xerox_xml(display)}</ct:DisplayName>'
        f'<ct:SurName xml:space="preserve">{_xerox_xml(sur)}</ct:SurName>'
        f'<ct:GivenName xml:space="preserve">{_xerox_xml(given)}</ct:GivenName>'
        '<ct:CompanyName xml:space="preserve"></ct:CompanyName>'
        f"{_xerox_destinations(contact)}"
        "</ct:Contact></ct:Contacts>"
        '<ct:Responds><cmn:Respond xmlns:cmn="http://www.fujixerox.co.jp/2012/07/ssm/management/common">'
        "#DESCENDANT</cmn:Respond></ct:Responds></ct:AddContact></soap:Body></soap:Envelope>"
    )


def _xerox_fault(body: bytes) -> bool:
    text = body.decode("utf-8", "replace").lower()
    return "<soap:fault" in text or "<fault" in text or "faultstring" in text


def _xerox_store(ip: str, contacts: list[dict[str, Any]], user: str, password: str) -> None:
    """Add each person with AddContact. The session is the same sign-in the mail settings use."""
    opener = _opener()
    origin = _xerox_login(opener, ip, user, password)
    action = f"{_XEROX_CONTACT}#AddContact"
    for contact in contacts:
        name = str(contact.get("full_name") or contact.get("name") or contact.get("email") or "")
        try:
            status, body = _request(
                opener, f"{origin}{_XEROX_CONTACT_PATH}", "", "",
                _xerox_add_soap(contact).encode(), "text/xml; charset=UTF-8",
                basic=False, referer=f"{origin}/addressbook/index.html", timeout=20,
                extra={
                    "Origin": origin,
                    "X-Requested-With": "XMLHttpRequest",
                    "SOAPAction": f'"{action}"',
                },
            )
        except OSError as exc:
            raise ValueError(_no_answer(exc)) from exc
        if status >= 400 or _xerox_fault(body):
            raise ValueError(f"The copier did not store {name}.")


def _xerox_login(opener: Any, ip: str, user: str, password: str) -> str:
    """Sign in the way the Embedded Web Server does, then keep that session."""
    account = str(user or "").strip()
    if not account:
        raise ValueError(
            "Enter the copier username. Leave the password blank when this copier does not use one."
        )
    data = urllib.parse.urlencode({
        "NAME": base64.b64encode(account.encode()).decode(),
        "PSW": base64.b64encode(str(password or "").encode()).decode(),
    }).encode()
    last_exc: BaseException | None = None
    for origin in _origins(ip, "xerox"):
        try:
            status, body = _request(
                opener, f"{origin}/LOGIN.cmd", "", "", data,
                "application/x-www-form-urlencoded", basic=False,
                referer=f"{origin}/wuilib/login.html",
            )
        except OSError as exc:
            last_exc = exc
            continue
        try:
            payload = json.loads(body.decode("utf-8", "replace") or "null")
        except json.JSONDecodeError:
            payload = None
        if isinstance(payload, dict) and str(payload.get("result")) == "0":
            return origin
        if status < 400 and payload is None:
            continue
        raise ValueError("The copier refused that admin user or password.")
    if last_exc:
        raise ValueError(_no_answer(last_exc))
    raise ValueError("This copier did not show a sign-in page.")


def _xerox_attributes(body: bytes) -> dict[str, str] | None:
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        return None
    if not any(_xerox_local(node.tag) == "GetAttributeResponse" for node in root.iter()):
        return None
    source: ET.Element = root
    for node in root.iter():
        if _xerox_local(node.tag) != "Object":
            continue
        name = node.attrib.get("name") or ""
        if name == "mailProtocol" or name.endswith(":mailProtocol"):
            source = node
            break
    found: dict[str, str] = {}
    for node in source.iter():
        if _xerox_local(node.tag) != "Attribute":
            continue
        name = node.attrib.get("name") or ""
        if not name:
            continue
        found[name] = _xerox_text(node)
    return found


def _xerox_port(body: bytes) -> str:
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        return ""
    for node in root.iter():
        if _xerox_local(node.tag) != "Resource":
            continue
        label = _xerox_child(node, "Label")
        if label is None or _xerox_text(label) != "SmtpInfoPortNum":
            continue
        value = _xerox_child(node, "Value")
        if value is None:
            continue
        text = _xerox_text(value)
        if text.isdigit():
            return text
    return ""


def _xerox_security_name(value: str) -> str:
    text = (value or "").strip().upper()
    if text.startswith("STARTTLS"):
        return "STARTTLS"
    if text in {"ON", "SSL", "TLS", "SSL_TLS", "SSL/TLS"}:
        return "SSL"
    if text in {"OFF", "NONE"}:
        return "Off"
    return ""


def _xerox_auth_name(value: str) -> str:
    text = (value or "").strip().lower()
    if text in {"smtpauth", "smtp", "on", "1", "true"}:
        return "On"
    if text in {"none", "off", "0", "false"}:
        return "Off"
    return ""


def _xerox_security_code(wanted: str, current: str = "") -> str:
    text = (wanted or "").strip().lower()
    if not text:
        return ""
    if text in {"off", "none", "no", "0"}:
        return "OFF"
    if "starttls" in text:
        return "STARTTLS_REQ" if (current or "").strip().upper() == "STARTTLS_REQ" else "STARTTLS"
    if text in {"tls", "ssl", "ssl/tls", "on"}:
        return "ON"
    return wanted.strip()


def _xerox_auth_code(wanted: str) -> str:
    text = (wanted or "").strip().lower()
    if not text:
        return ""
    if text in {"off", "none", "no", "0", "false"}:
        return "None"
    if text in {"on", "smtp", "smtpauth", "1", "true"}:
        return "SMTPAuth"
    return wanted.strip()


def _xerox_view(attrs: dict[str, str], port: str = "") -> dict[str, Any]:
    host = str(attrs.get("SMTPServerAddress") or "").strip()
    secret = str(attrs.get("SMTPAuthPassword") or "")
    kept = kept_password(secret)
    return {
        "host": host,
        "port": port or "",
        "user": str(attrs.get("SMTPAuthUser") or "").strip(),
        "reply": str(attrs.get("MailAddress") or "").strip(),
        "security": _xerox_security_name(str(attrs.get("SMTPSSLMode") or "")),
        "auth": _xerox_auth_name(str(attrs.get("SMTPAuthMode") or "")),
        "password": kept,
        "password_set": bool(kept or (secret.strip() and set(secret.strip()) <= set("*•●·"))),
    }


def _xerox_config_envelope(action: str, inner: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">'
        "<soap:Header>"
        f'<msg:MessageInformation xmlns:msg="{_XEROX_MSG}">'
        "<msg:MessageExchangeType>RequestResponse</msg:MessageExchangeType>"
        "<msg:MessageType>Request</msg:MessageType>"
        f"<msg:Action>{action}</msg:Action>"
        f"<msg:From><msg:Address>{_XEROX_CONTACT_CLIENT}</msg:Address><msg:ReferenceParameters/></msg:From>"
        "</msg:MessageInformation></soap:Header>"
        f"<soap:Body>{inner}</soap:Body></soap:Envelope>"
    )


def _xerox_config_extra(origin: str) -> dict[str, str]:
    return {
        "Accept": "text/plain, */*; q=0.01",
        "X-Requested-With": "XMLHttpRequest",
        "Origin": origin,
        "Referer": f"{origin}/connectivity/index.html",
    }


def _xerox_mail_attrs(opener: Any, origin: str) -> dict[str, str]:
    config = _xerox_config_envelope(
        _XEROX_CONFIG_ACTION,
        f'<cfg:GetAttribute xmlns:cfg="{_XEROX_NS}/2003/12/ssm/management/statusConfig">'
        f'<cfg:Object name="{_XEROX_MAIL}" offset="0"/>'
        "</cfg:GetAttribute>",
    )
    try:
        status, body = _xerox_soap(
            opener, f"{origin}{_XEROX_CONFIG}", _XEROX_CONFIG_ACTION, config, _xerox_config_extra(origin),
        )
    except OSError as exc:
        raise ValueError(_no_answer(exc)) from exc
    attrs = _xerox_attributes(body)
    if status >= 400 or not attrs or not str(attrs.get("SMTPServerAddress") or "").strip():
        raise ValueError("The copier answered, but did not show its SMTP settings.")
    return attrs


def _xerox_mail_port(opener: Any, origin: str, attrs: dict[str, str]) -> str:
    port = str(attrs.get("SMTPServerPort") or "").strip()
    if port.isdigit():
        return port
    resource = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">'
        "<soap:Body>"
        f'<sr:GetSystemResource xmlns:sr="{_XEROX_NS}/2014/08/ssm/management/systemresource">'
        "<sr:Label>SmtpInfoPortNum</sr:Label><sr:Respond>Value</sr:Respond>"
        "</sr:GetSystemResource></soap:Body></soap:Envelope>"
    )
    try:
        status, body = _xerox_soap(
            opener, f"{origin}{_XEROX_RESOURCE}", _XEROX_RESOURCE_ACTION, resource,
        )
    except OSError:
        return ""
    if status >= 400:
        return ""
    return _xerox_port(body)


def _xerox_smtp(ip: str, user: str, password: str) -> dict[str, Any]:
    """Configured SMTP lives on the mailProtocol object. FindSMTPServer is autodiscover."""
    opener = _opener()
    origin = _xerox_login(opener, ip, user, password)
    attrs = _xerox_mail_attrs(opener, origin)
    return _xerox_view(attrs, _xerox_mail_port(opener, origin, attrs))


def _xerox_set_attribute(name: str, value: str, kind: str) -> str:
    return (
        f'<cfg:Attribute name="{name}" type="{kind}">'
        f"{_xerox_xml(value)}</cfg:Attribute>"
    )


def _xerox_smtp_write(ip: str, user: str, password: str, changes: dict[str, str]) -> dict[str, Any]:
    """Save SMTP on the mailProtocol object, then read that same session back."""
    host = str(changes.get("host") or "").strip()
    if not host:
        raise ValueError("Type the SMTP server.")
    opener = _opener()
    origin = _xerox_login(opener, ip, user, password)
    current: dict[str, str] = {}
    try:
        current = _xerox_mail_attrs(opener, origin)
    except ValueError:
        current = {}
    fields = [
        _xerox_set_attribute("OutgoingStatus", "true", "boolean"),
        _xerox_set_attribute("SMTPServerAddress", host, "string"),
    ]
    port = str(changes.get("port") or "").strip()
    if port:
        fields.append(_xerox_set_attribute("SMTPServerPort", port, "nonNegativeInteger"))
    reply = str(changes.get("reply") or "").strip()
    if reply:
        fields.append(_xerox_set_attribute("MailAddress", reply, "string"))
    security = _xerox_security_code(str(changes.get("security") or ""), str(current.get("SMTPSSLMode") or ""))
    if security:
        fields.append(_xerox_set_attribute("SMTPSSLMode", security, "string"))
    auth = _xerox_auth_code(str(changes.get("auth") or ""))
    if auth:
        fields.append(_xerox_set_attribute("SMTPAuthMode", auth, "string"))
    account = str(changes.get("user") or "").strip()
    if account:
        fields.append(_xerox_set_attribute("SMTPAuthUser", account, "string"))
    secret = str(changes.get("password") or "").strip()
    if secret:
        fields.append(_xerox_set_attribute("SMTPAuthPassword", secret, "string"))
    body = _xerox_config_envelope(
        _XEROX_SET_ACTION,
        f'<cfg:SetAttribute xmlns:cfg="{_XEROX_NS}/2003/12/ssm/management/statusConfig">'
        f'<cfg:Object name="{_XEROX_MAIL}">{"".join(fields)}</cfg:Object>'
        "</cfg:SetAttribute>",
    )
    try:
        status, reply_body = _xerox_soap(
            opener, f"{origin}{_XEROX_CONFIG}", _XEROX_SET_ACTION, body, _xerox_config_extra(origin),
        )
    except OSError as exc:
        raise ValueError(_no_answer(exc)) from exc
    if status >= 400 or _xerox_fault(reply_body):
        raise ValueError("The copier did not keep the SMTP settings.")
    attrs = _xerox_mail_attrs(opener, origin)
    checked = _xerox_view(attrs, _xerox_mail_port(opener, origin, attrs))
    if secret:
        checked["password_set"] = True
    confirm_written(checked, changes)
    return checked


def _pages(ip: str, user: str, password: str, paths: tuple[str, ...], kind: str,
           accept: Callable[[bytes], Any]) -> list[tuple[str, bytes]]:
    opener = _signed_opener(ip, user, password, kind)
    last_exc: BaseException | None = None
    saw_reply = False
    saw_login = False
    if kind == "canon":
        try:
            _request(opener, f"http://{ip}:8000/rps/", "", "", basic=False)
        except OSError:
            pass
    for origin in _origins(ip, kind):
        for path in paths:
            url = f"{origin}{path}"
            try:
                status, body = _request(opener, url, user, password, basic=False)
            except OSError as exc:
                last_exc = exc
                continue
            saw_reply = True
            if status in (401, 403) or _login_page(body):
                saw_login = True
                continue
            if status >= 400 or not body:
                continue
            if accept(body) is not None:
                return [(url, body)]
    if not saw_reply:
        raise ValueError(_no_answer(last_exc))
    if saw_login:
        raise ValueError("The copier asked for its admin sign-in.")
    return []


def copier_tls() -> ssl.SSLContext:
    """Copier web pages from about 2015 still speak TLS 1.0 with short keys.

    The certificate is not checked against a public authority. pinned_context remembers
    the certificate the copier presented and refuses a different one later.
    """
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    context.minimum_version = ssl.TLSVersion.TLSv1
    try:
        context.set_ciphers("DEFAULT:@SECLEVEL=0")
    except ssl.SSLError:
        pass
    return context


_PIN_LOCK = threading.Lock()
_PINS: dict[str, str] = {}


class _PinnedContext:
    """The TLS settings old copiers need, plus a remembered certificate."""

    def __init__(self, host: str) -> None:
        self._ctx = copier_tls()
        self.host = host

    def wrap_socket(self, sock, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003
        wrapped = self._ctx.wrap_socket(sock, *args, **kwargs)
        name = str(kwargs.get("server_hostname") or self.host or "")
        der = wrapped.getpeercert(binary_form=True) or b""
        _require_digest(name, hashlib.sha256(der).hexdigest() if der else "")
        return wrapped

    def __getattr__(self, name: str):  # noqa: ANN201
        return getattr(self._ctx, name)


def pinned_context(host: str = "") -> _PinnedContext:
    return _PinnedContext(host)


def _pin_key(host: str) -> str:
    return str(host or "").strip().lower().split("%")[0]


def _pin_path():
    from .config import data_dir
    return data_dir() / "config" / "copier-certs.json"


def _load_pins() -> dict[str, str]:
    path = _pin_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(key): str(value) for key, value in data.items()}


def _save_pins(pins: dict[str, str]) -> None:
    path = _pin_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(pins, sort_keys=True), encoding="utf-8")
    temporary.replace(path)


def allow_new_certificate(host: str) -> None:
    """Forget the certificate for one copier so the next connection can store a new one."""
    key = _pin_key(host)
    if not key:
        return
    with _PIN_LOCK:
        _PINS.pop(key, None)
        pins = _load_pins()
        pins.pop(key, None)
        _save_pins(pins)


def _require_digest(host: str, digest: str) -> None:
    key = _pin_key(host)
    if not key or not digest:
        raise ssl.SSLError("The copier did not present a certificate.")
    with _PIN_LOCK:
        saved = _PINS.get(key)
        if saved is None:
            saved = _load_pins().get(key, "")
            if saved:
                _PINS[key] = saved
        if not saved:
            pins = _load_pins()
            pins[key] = digest
            _PINS[key] = digest
            _save_pins(pins)
            return
        if not hmac.compare_digest(saved, digest):
            raise ssl.SSLError(
                "This copier's certificate changed. Tick \"Accept the copier's new certificate\" and try again."
            )


def why(exc: BaseException | None) -> str:
    return _no_answer(exc)


def _no_answer(exc: BaseException | None) -> str:
    text = str(exc or "").lower()
    if not exc:
        return "The copier did not answer."
    if "certificate changed" in text:
        return "This copier's certificate changed. Tick \"Accept the copier's new certificate\" and try again."
    if any(word in text for word in ("tls", "ssl", "certificate", "handshake", "protocol")):
        return "The copier did not answer. Its secure web page could not be opened."
    if "timed out" in text or "timeout" in text:
        return "The copier did not answer. It did not reply in time."
    if "refused" in text or "10061" in text:
        return "The copier did not answer. Its web page is turned off."
    if any(word in text for word in ("unreachable", "no route", "10051", "10065")):
        return "The copier did not answer. This PC cannot reach that address."
    return "The copier did not answer."


def _locked_message(kind: str, page: str, opener: Any, ip: str) -> str:
    base = {
        ("ricoh", "address"): _RICOH_LOCK,
        ("ricoh", "mail"): _RICOH_MAIL,
        ("hp", "address"): _HP_LOCK,
        ("hp", "mail"): _HP_MAIL,
    }[(kind, page)]
    signed = bool(getattr(opener, "trakori_signed_in", False))
    typed = bool(getattr(opener, "trakori_typed_password", False))
    if signed and typed:
        extra = " That account signed in, but it is not allowed to open this page. Use the main administrator account."
    elif signed:
        extra = " The factory account signed in, but it is not allowed to open this page. Use the main administrator account."
    else:
        extra = " The factory account was tried and refused. Type the copier password and try again."
    return base + extra


def factory_still_open(ip: str) -> bool:
    """True after the factory admin password signed in on this copier."""
    return bool(ip) and ip in _FACTORY_OPEN


def _factory_sign_in(opener: Any, ip: str, kind: str) -> None:
    """Try the brand's factory account once. A refusal is not repeated for an hour."""
    pair = _FACTORY.get(kind)
    if not pair:
        return
    key = f"{kind}:{ip}"
    missed = _FACTORY_MISSED.get(key)
    if missed and time.monotonic() - missed < 3600:
        return
    user, password = pair
    try:
        _confirm_sign_in(opener, ip, user, password, kind)
    except ValueError as exc:
        if "refused" in str(exc):
            _FACTORY_MISSED[key] = time.monotonic()
        return
    opener.trakori_signed_in = True
    opener.trakori_typed_password = False
    _FACTORY_OPEN.add(ip)


def _kyocera_origin(opener: Any, ip: str) -> str:
    """Kyocera answers on HTTPS when it can, and on plain HTTP when its TLS is too old."""
    now = time.monotonic()
    cached = _KYOCERA_ORIGIN.get(ip)
    if cached and now - cached[0] < 600:
        return cached[1]
    last_exc: BaseException | None = None
    for origin in (f"https://{ip}", f"http://{ip}"):
        try:
            status, body = _request(opener, f"{origin}/", "", "", basic=False)
        except OSError as exc:
            last_exc = exc
            continue
        if body and status < 500:
            _KYOCERA_ORIGIN[ip] = (now, origin)
            return origin
    raise ValueError(_no_answer(last_exc))


def _signed_opener(ip: str, user: str, password: str, kind: str) -> Any:
    """Use the username that was typed. A blank password stays blank.

    An empty username is a copier that asks for nothing, so the factory account
    is tried once and the pages are opened either way.
    """
    opener = _rtl_opener(ip) if kind == "kyocera" else _opener()
    opener.trakori_signed_in = False
    opener.trakori_typed_password = False
    account = str(user or "").strip()
    secret = str(password or "")
    if not account:
        _factory_sign_in(opener, ip, kind)
        return opener
    try:
        _confirm_sign_in(opener, ip, account, secret, kind)
    except ValueError as exc:
        if "did not show a sign-in page" not in str(exc):
            raise
        return opener
    opener.trakori_signed_in = True
    opener.trakori_typed_password = True
    return opener


def _save_opened_form(opener: Any, url: str, body: bytes, changes: dict[str, str],
                      printer: dict[str, Any], user: str, password: str) -> dict[str, Any]:
    form = _form(body)
    if not form["inputs"] and not form["roles"]:
        raise ValueError("The copier signed in, but its mail page has no fields TraKoRi can change.")
    payload = dict(form["inputs"])
    roles = dict(form["roles"])
    for role, field in (("host", "smtpServer"), ("port", "smtpPort"), ("user", "smtpUser"),
                        ("reply", "fromAddress"), ("security", "smtpSecurity"), ("auth", "smtpAuth"),
                        ("password", "smtpPassword")):
        roles.setdefault(role, field)
    _apply(payload, roles, changes)
    action = _join(url, form["action"]) if form["action"] else url
    if "mailConfGet.cgi" in action:
        action = action.replace("mailConfGet.cgi", "mailConfSet.cgi")
    _post_form(action, payload, "", "", opener, basic=False)
    checked = read_smtp(printer, user, password)
    confirm_written(checked, changes)
    return checked


def _confirm_sign_in(opener: Any, ip: str, user: str, password: str, kind: str) -> None:
    """The copier must accept this admin account before a page is read or a file is sent."""
    account = str(user or "").strip()
    secret = str(password or "")
    if not account:
        raise ValueError(
            "Enter the copier username. Leave the password blank when this copier does not use one."
        )
    if kind == "hp":
        _hp_sign_in(opener, ip, secret)
        return
    if kind == "ricoh":
        _ricoh_sign_in(opener, ip, account, secret)
        return
    if kind == "canon":
        _canon_sign_in(opener, ip, account, secret)
        return
    if kind == "kyocera":
        _kyocera_sign_in(opener, ip, account, secret)
        return
    path, names = _LOGIN.get(kind, _LOGIN["other"])
    user_field, password_field = names
    reached = False
    for scheme in ("https", "http"):
        try:
            status, body = _post_form(
                f"{scheme}://{ip}{path}",
                {user_field: account, password_field: secret, "login": "Login"},
                account, secret, opener, basic=False,
            )
        except OSError:
            continue
        reached = True
        failure = _login_failure(status, body)
        if failure:
            raise ValueError(failure)
        if status < 400 and body:
            return
    if reached:
        raise ValueError("This copier did not show a sign-in page.")
    raise ValueError("The copier did not accept the sign-in.")


def _login_failure(status: int, body: bytes) -> str:
    """A missing page is not a refused password. A refused password is the copier saying so."""
    if status in (404, 405, 500) or not body:
        return "This copier did not show a sign-in page."
    text = body.decode("utf-8", "replace").lower()
    if status in (401, 403, 409) or "message-error" in text or _rejected_login(body):
        return "The copier refused that admin user or password."
    if status >= 400:
        return "This copier did not show a sign-in page."
    return ""


def _hp_sign_in(opener: Any, ip: str, password: str) -> None:
    """HP FutureSmart admin sign-in.

    The EWS sign-in form submits over AJAX, so the POST needs the
    X-Requested-With header. Without it the device returns the sign-in form
    unprocessed and the login looks refused even with the right password.
    """
    url = f"https://{ip}/hp/device/SignIn/Index"
    try:
        status, body = _request(opener, url, "", "", basic=False)
    except OSError as exc:
        raise ValueError("The copier did not accept the sign-in.") from exc
    text = body.decode("utf-8", "replace")
    token = _field(text, "CSRFToken")
    if status >= 400 or not token:
        raise ValueError("This copier did not show a sign-in page.")
    fields = {
        "CSRFToken": token,
        "agentIdSelect": "hp_EmbeddedPin_v1",
        "PinDropDown": "AdminItem",
        "PasswordTextBox": password,
        "signInOk": "Sign In",
    }
    data = urllib.parse.urlencode(fields).encode()
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "X-Requested-With": "XMLHttpRequest",
        "Referer": url,
    }
    request = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with opener.open(request, timeout=15) as response:
            status, reply = response.status, response.read(1_000_000)
    except urllib.error.HTTPError as exc:
        status, reply = exc.code, exc.read(1_000_000)
    low = reply.decode("utf-8", "replace").lower()
    bad = any(word in low for word in (
        "incorrect", "invalid password", "not correct", "sign-in failed",
        "login failed", "try again", "access denied", "authentication failed",
    ))
    form_again = "passwordtextbox" in low and "signinok" in low
    if bad or form_again or status in (401, 403):
        raise ValueError("The copier refused that admin user or password.")


def _ricoh_sign_in(opener: Any, ip: str, user: str, password: str) -> None:
    """Ricoh stores the name and password as base64, with a token from the login form."""
    last: BaseException | None = None
    for scheme in ("http", "https"):
        origin = f"{scheme}://{ip}"
        base = f"{origin}/web/guest/en/websys/webArch/"
        try:
            _request(opener, base + "mainFrame.cgi", "", "", basic=False)
            status, body = _request(opener, base + "authForm.cgi", "", "", basic=False, referer=base + "mainFrame.cgi")
        except OSError as exc:
            last = exc
            continue
        text = body.decode("utf-8", "replace")
        token = _field(text, "wimToken")
        if status >= 400 or not token or "userid_work" not in text:
            failure = _login_failure(status, body)
            last = ValueError(failure or "This copier did not show a sign-in page.")
            _ricoh_logout(opener, origin)
            continue
        status, body = _post_form(base + "login.cgi", {
            "wimToken": token,
            "userid": base64.b64encode(user.encode()).decode(),
            "password": base64.b64encode(password.encode()).decode(),
            "userid_work": "",
            "password_work": "",
            "open": "",
        }, "", "", opener, basic=False)
        replied = body.decode("utf-8", "replace")
        if "userid_work" in replied and (_rejected_login(body) or "failed" in replied.lower()):
            _ricoh_logout(opener, origin)
            raise ValueError("The copier refused that admin user or password.")
        failure = _login_failure(status, body)
        if failure:
            _ricoh_logout(opener, origin)
            if "refused" in failure:
                raise ValueError(failure)
            last = ValueError(failure)
            continue
        opener.trakori_ricoh_origin = origin
        return
    if isinstance(last, OSError):
        raise ValueError(_no_answer(last)) from last
    if isinstance(last, ValueError):
        raise last
    raise ValueError("The copier did not accept the sign-in.")


def _canon_sign_in(opener: Any, ip: str, user: str, password: str) -> None:
    """Canon Remote UI is on port 8000. Some are already open. Others encrypt the password."""
    try:
        status, body = _request(opener, f"http://{ip}:8000/rps/", "", "", basic=False)
    except OSError as exc:
        raise ValueError("The copier did not accept the sign-in.") from exc
    text = body.decode("utf-8", "replace")
    if "PASSWORD_T" not in text and ("authstate" in text or "/logout" in text.lower()):
        return
    if status >= 400 or "PASSWORD_T" not in text:
        raise ValueError("This copier did not show a sign-in page.")
    challenge = _field(text, "CHALLENGE")
    key = _field(text, "PK")
    domain = _field(text, "domainname")
    option = re.search(r'<option[^>]*value\s*=\s*"([^"]*)"', text, re.I)
    if option and not domain:
        domain = option.group(1)
    if not challenge or not key:
        raise ValueError("This copier did not show a sign-in page.")
    status, body = _post_form(f"http://{ip}:8000/login", {
        "USERNAME": user,
        "PASSWORD": _rsa_encrypt((password + challenge).encode(), key),
        "PASSWORD_T": "",
        "CHALLENGE": challenge,
        "URI": "/rps/",
        "DOMAIN": domain,
        "GUEST": "",
        "admin": "",
        "policy": "",
    }, "", "", opener, basic=False)
    if "PASSWORD_T" in body.decode("utf-8", "replace"):
        raise ValueError("The copier refused that admin user or password.")
    failure = _login_failure(status, body)
    if failure:
        raise ValueError(failure)


def _cookie_value(opener: Any, name: str) -> str:
    for handler in getattr(opener, "handlers", ()):
        jar = getattr(handler, "cookiejar", None)
        if jar is None:
            continue
        for cookie in jar:
            if cookie.name == name:
                return cookie.value
    return ""


def _kyocera_sign_in(opener: Any, ip: str, user: str, password: str) -> None:
    """Command Center posts func=authLogin to login.cgi. A different form never opens a session."""
    origin = _kyocera_origin(opener, ip)
    home = f"{origin}/"
    menu = f"{origin}/startwlm/Start_Wlm.htm"
    try:
        _request(opener, home, "", "", basic=False)
        _request(opener, f"{menu}?arg11=", "", "", basic=False, referer=home)
        _status, model = _request(
            opener, f"{origin}/js/jssrc/model/startwlm/Start_Wlm.model.htm",
            "", "", basic=False, referer=menu,
        )
    except OSError as exc:
        raise ValueError("The copier did not accept the sign-in.") from exc
    text = model.decode("utf-8", "replace")
    match = re.search(r"_pp\.f_getAuthModeIndex\s*=\s*'([^']*)'", text)
    login_type = match.group(1) if match and match.group(1) else "_mode_off"
    try:
        status, body = _request(
            opener, f"{origin}/startwlm/login.cgi", "", "",
            urllib.parse.urlencode({
                "okhtmfile": "/startwlm/Start_Wlm.htm",
                "func": "authLogin",
                "arg03_LoginType": login_type,
                "arg04_LoginFrom": "_wlm_login",
                "arg05_AccountId": "",
                "arg06_DomainName": "",
                "arg01_UserName": user,
                "arg02_Password": password,
                "Login": "Login",
            }).encode(),
            "application/x-www-form-urlencoded",
            basic=False,
            referer=menu,
        )
    except OSError as exc:
        raise ValueError("The copier did not accept the sign-in.") from exc
    if status >= 400:
        raise ValueError("The copier did not accept the sign-in.")
    if _cookie_value(opener, "level") in {"", "0"}:
        raise ValueError("The copier refused that admin user or password.")
    if _rejected_login(body):
        raise ValueError("The copier refused that admin user or password.")


def _field(text: str, name: str) -> str:
    """The value of one named field. An empty box stays empty."""
    wanted = name.lower()
    for tag in re.findall(r"<input\b[^>]*>", text or "", re.I):
        if _attr(tag, "name").lower() == wanted:
            return _attr(tag, "value")
    match = re.search(
        rf'name\s*=\s*["\']{re.escape(name)}["\'][^>]*value\s*=\s*["\']([^"\']*)["\']',
        text or "", re.I,
    )
    if not match:
        match = re.search(
            rf'value\s*=\s*["\']([^"\']*)["\'][^>]*name\s*=\s*["\']{re.escape(name)}["\']',
            text or "", re.I,
        )
    return (match.group(1) if match else "").strip()


def _rsa_encrypt(message: bytes, pem: str) -> str:
    """The encryption Canon's sign-in page uses for the password and its challenge."""
    modulus, exponent = _rsa_public(pem)
    size = (modulus.bit_length() + 7) // 8
    if len(message) > size - 11:
        raise ValueError("This copier did not show a sign-in page.")
    padding = bytearray()
    while len(padding) < size - len(message) - 3:
        piece = secrets.token_bytes(1)
        if piece != b"\x00":
            padding += piece
    block = b"\x00\x02" + bytes(padding) + b"\x00" + message
    cipher = pow(int.from_bytes(block, "big"), exponent, modulus)
    return base64.b64encode(cipher.to_bytes(size, "big")).decode()


def _rsa_public(pem: str) -> tuple[int, int]:
    der = base64.b64decode("".join(line.strip() for line in pem.splitlines() if "-----" not in line))

    def read(data: bytes, index: int) -> tuple[int, bytes, int]:
        tag = data[index]
        index += 1
        length = data[index]
        index += 1
        if length & 0x80:
            count = length & 0x7F
            length = int.from_bytes(data[index:index + count], "big")
            index += count
        return tag, data[index:index + length], index + length

    _, body, _ = read(der, 0)
    _, _, index = read(body, 0)
    _, bit, _ = read(body, index)
    _, numbers, _ = read(bit[1:], 0)
    _, modulus, index = read(numbers, 0)
    _, exponent, _ = read(numbers, index)
    return int.from_bytes(modulus, "big"), int.from_bytes(exponent, "big")


def _rejected_login(body: bytes) -> bool:
    text = body.decode("utf-8", "replace").lower()
    phrases = (
        "invalid password", "incorrect password", "wrong password", "login failed",
        "logon failed", "authentication failed", "authentication error", "access denied",
        "not authorized", "invalid user", "unknown user", "login error",
    )
    return any(phrase in text for phrase in phrases)


def _sign_in(opener: Any, scheme: str, ip: str, user: str, password: str, kind: str) -> None:
    _confirm_sign_in(opener, ip, user, password, kind)


def _post_form(url: str, fields: dict[str, str], user: str, password: str, opener: Any = None,
               basic: bool = True) -> tuple[int, bytes]:
    data = urllib.parse.urlencode(fields).encode()
    return _request(opener or _opener(), url, user, password, data, "application/x-www-form-urlencoded", basic=basic)


def _request(opener: Any, url: str, user: str, password: str, data: bytes | None = None,
             content_type: str | None = None, basic: bool = True, referer: str = "",
             timeout: int = 8, extra: dict[str, str] | None = None) -> tuple[int, bytes]:
    headers = {}
    if basic and user:
        token = base64.b64encode(f"{user}:{password}".encode()).decode()
        headers["Authorization"] = f"Basic {token}"
    if referer:
        headers["Referer"] = referer
    if content_type:
        headers["Content-Type"] = content_type
    if extra:
        headers.update(extra)
    request = urllib.request.Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
    try:
        with opener.open(request, timeout=timeout) as response:
            try:
                opener.trakori_last_url = response.geturl()
            except Exception:
                opener.trakori_last_url = ""
            _remember_origin(opener.trakori_last_url or url)
            return response.status, response.read(2_000_000)
    except urllib.error.HTTPError as exc:
        _remember_origin(url)
        return exc.code, exc.read(2_000_000)


def _opener() -> Any:
    return urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(),
        urllib.request.HTTPSHandler(context=pinned_context()),
    )


def _people_xml(text: str) -> list[dict[str, str]] | None:
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return None
    found: list[dict[str, str]] = []
    saw_book = False
    for parent in root.iter():
        email = ""
        name = ""
        folder: dict[str, str] = {}
        for child in list(parent):
            tag = _local(child.tag)
            value = (child.text or "").strip()
            if _secret(tag):
                saw_book = saw_book or "address" in tag or "contact" in tag
                kept = kept_password(value)
                if kept:
                    folder["smb_password"] = kept
                continue
            if _email_key(tag) and "@" in value:
                email = value
            elif _name_key(tag) and value and "@" not in value:
                name = name or value
            else:
                _keep_folder_field(folder, tag, value)
        if email or (name and _bookish(_local(parent.tag))):
            saw_book = True
        if email or name or folder.get("smb_host"):
            person = {"name": name, "email": email}
            person.update(folder)
            found.append(person)
    if not found and not saw_book and "address" not in text.lower() and "contact" not in text.lower():
        return None
    return _unique(found)


def _people_json(text: str) -> list[dict[str, str]] | None:
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return None
    found: list[dict[str, str]] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            email = ""
            name = ""
            folder: dict[str, str] = {}
            for key, value in node.items():
                if isinstance(value, str) and _secret(str(key)):
                    kept = kept_password(value)
                    if kept:
                        folder["smb_password"] = kept
                    continue
                if isinstance(value, str) and _email_key(str(key)) and "@" in value:
                    email = value.strip()
                elif isinstance(value, str) and _name_key(str(key)) and "@" not in value:
                    name = name or value.strip()
                elif isinstance(value, str):
                    _keep_folder_field(folder, str(key), value)
                else:
                    walk(value)
            if email or name or folder.get("smb_host"):
                person = {"name": name, "email": email}
                person.update(folder)
                found.append(person)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(payload)
    lowered = text.lower()
    if not found and "address" not in lowered and "contact" not in lowered and "email" not in lowered:
        return None
    return _unique(found)


def _people_csv(text: str) -> list[dict[str, str]] | None:
    lines = [line for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]
    if not lines:
        return None
    reader = csv.DictReader(io.StringIO("\n".join(lines)))
    if not reader.fieldnames:
        return None
    headers = [_norm(name) for name in reader.fieldnames if name]
    if not any(_email_key(name) or _name_key(name) for name in headers):
        return None
    found = []
    for row in reader:
        email = ""
        name = ""
        folder: dict[str, str] = {}
        for key, value in row.items():
            if not key:
                continue
            cell = (value or "").strip()
            if _secret(key):
                kept = kept_password(cell)
                if kept:
                    folder["smb_password"] = kept
                continue
            if _email_key(key) and "@" in cell:
                email = cell
            elif _name_key(key) and cell and "@" not in cell:
                name = name or cell
            else:
                _keep_folder_field(folder, key, cell)
        if email or name or folder.get("smb_host"):
            person = {"name": name, "email": email}
            person.update(folder)
            found.append(person)
    return _unique(found)


def _people_html(text: str) -> list[dict[str, str]] | None:
    found: list[dict[str, str]] = []
    for mail in re.findall(r"mailto:([^\"'\s>?]+)", text, re.I):
        if "@" in mail:
            found.append({"name": "", "email": mail.strip()})
    for row in re.findall(r"<tr[\s\S]*?</tr>", text, re.I):
        cells = [_plain(cell) for cell in re.findall(r"<t[dh][^>]*>([\s\S]*?)</t[dh]>", row, re.I)]
        email = next((cell for cell in cells if "@" in cell and " " not in cell), "")
        name = next((cell for cell in cells if cell and "@" not in cell), "")
        if email or name:
            found.append({"name": name, "email": email})
    if not found:
        return None
    if _login_page(text.encode("utf-8", "replace")) and not any("@" in person["email"] for person in found):
        return None
    return _unique(found)


def _fields(text: str) -> list[tuple[str, str, str, bool]]:
    found: list[tuple[str, str, str, bool]] = []
    if text.startswith("<") and "<html" not in text[:300].lower():
        try:
            root = ET.fromstring(text)
        except ET.ParseError:
            root = None
        if root is not None:
            for node in root.iter():
                value = (node.text or "").strip()
                if not value or list(node):
                    continue
                tag = _local(node.tag)
                secret = _secret(tag)
                found.append((_smtp_role(tag), tag, value, secret))
            return found
    if text.startswith("{") or text.startswith("["):
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            payload = None
        if isinstance(payload, (dict, list)):
            def walk(node: Any) -> None:
                if isinstance(node, dict):
                    for key, value in node.items():
                        if isinstance(value, (str, int, float)):
                            secret = _secret(str(key))
                            found.append((_smtp_role(str(key)), str(key), str(value).strip(), secret))
                        else:
                            walk(value)
                elif isinstance(node, list):
                    for item in node:
                        walk(item)
            walk(payload)
            return found
    for name, value in _js_values(text):
        found.append((_smtp_role(name), name, value, _secret(name)))
    form = _form(text)
    for name, value in form["inputs"].items():
        found.append((_smtp_role(name), name, value, False))
    for name, value in form["passwords"]:
        found.append((_smtp_role(name) or "password", name, value, True))
    for row in re.findall(r"<tr[\s\S]*?</tr>", text, re.I):
        cells = [_plain(cell) for cell in re.findall(r"<t[dh][^>]*>([\s\S]*?)</t[dh]>", row, re.I)]
        if len(cells) >= 2 and _smtp_role(cells[0]) and not _secret(cells[0]):
            found.append((_smtp_role(cells[0]), cells[0], cells[1], False))
    found.extend(_smtp_columns(text))
    return found


def _form(body: bytes | str) -> dict[str, Any]:
    text = body.decode("utf-8", "replace") if isinstance(body, bytes) else body
    inputs: dict[str, str] = {}
    roles: dict[str, str] = {}
    password = False
    password_value = ""
    password_name = ""
    passwords: list[tuple[str, str]] = []
    action = ""
    match = re.search(r"<form[^>]*action=[\"']([^\"']*)", text, re.I)
    if match:
        action = match.group(1).strip()
    for tag in re.findall(r"<input\b[^>]*>", text, re.I):
        name = _attr(tag, "name")
        if not name:
            continue
        kind = _attr(tag, "type").lower()
        value = _attr(tag, "value")
        if kind == "password" or _secret(name):
            password = password or bool(value)
            passwords.append((name, value))
            roles.setdefault("password", name)
            if not password_name:
                password_name = name
            if value and not password_value:
                password_value = value
            continue
        inputs[name] = value
        role = _smtp_role(name)
        if role and role not in roles:
            roles[role] = name
    for select in re.findall(r"<select\b[\s\S]*?</select>", text, re.I):
        open_tag = re.search(r"<select\b[^>]*>", select, re.I)
        name = _attr(open_tag.group(0), "name") if open_tag else ""
        if not name or name in inputs or _secret(name):
            continue
        chosen = ""
        for option in re.findall(r"<option\b[^>]*>", select, re.I):
            if not chosen or re.search(r"\bselected\b", option, re.I):
                chosen = _attr(option, "value")
                if re.search(r"\bselected\b", option, re.I):
                    break
        inputs[name] = chosen
        role = _smtp_role(name)
        if role and role not in roles:
            roles[role] = name
    return {
        "inputs": inputs, "roles": roles, "action": action,
        "password": password, "password_value": password_value, "password_name": password_name,
        "passwords": passwords,
    }


def _apply(payload: dict[str, str], roles: dict[str, str], changes: dict[str, str]) -> None:
    for role in ("host", "port", "security", "reply", "user", "auth", "password"):
        raw = str(changes.get(role) or "").strip()
        if not raw:
            continue
        field = roles.get(role)
        if field:
            payload[field] = raw


def _smtp_columns(text: str) -> list[tuple[str, str, str, bool]]:
    """A table whose header row names the server and the port, with the values on the next row."""
    found: list[tuple[str, str, str, bool]] = []
    for table in re.findall(r"<table[\s\S]*?</table>", text, re.I):
        rows = re.findall(r"<tr[\s\S]*?</tr>", table, re.I)
        if len(rows) < 2:
            continue
        headers = [_plain(cell) for cell in re.findall(r"<t[dh][^>]*>([\s\S]*?)</t[dh]>", rows[0], re.I)]
        roles = [_smtp_role(header) for header in headers]
        if "host" not in roles:
            continue
        for row in rows[1:]:
            cells = [_plain(cell) for cell in re.findall(r"<t[dh][^>]*>([\s\S]*?)</t[dh]>", row, re.I)]
            for index, value in enumerate(cells):
                if index >= len(roles) or not roles[index] or not value:
                    continue
                found.append((roles[index], headers[index], value, False))
        if found:
            return found
    return found


def _smtp_role(label: str) -> str:
    text = _norm(label)
    if not text or "timeout" in text or "secondary" in text or "pop" in text:
        return ""
    if "password" in text or "passwd" in text or text.endswith("pwd") or text.endswith("pass") or text in {"secret", "pwd"}:
        return "password"
    if "port" in text:
        return "port"
    if any(word in text for word in ("ssl", "tls", "starttls", "encryption", "security")):
        return "security"
    if "reply" in text or "sender" in text or "from address" in text or "fromaddress" in text or text == "from":
        return "reply"
    if "auth" in text and "account" not in text:
        return "auth"
    if any(word in text for word in ("user", "userid", "username", "login")):
        return "user"
    if any(word in text for word in ("gateway", "server", "host")):
        return "host"
    return ""


def _login_page(body: bytes) -> bool:
    text = body.decode("utf-8", "replace").lower()
    return 'type="password"' in text or "type='password'" in text


def _looks_like_csv(text: str) -> bool:
    lines = [line for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]
    if not lines or "," not in lines[0]:
        return False
    headers = [_norm(part) for part in next(csv.reader([lines[0]]))]
    return any(_email_key(part) or _name_key(part) for part in headers)


def _unique(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    found = []
    seen = set()
    for row in rows:
        email = row.get("email") or ""
        name = row.get("name") or ""
        if not email and not name:
            continue
        key = (email.lower(), name.lower())
        if key in seen:
            continue
        seen.add(key)
        kept = {"name": name, "email": email}
        for extra, value in row.items():
            if extra in kept or not value:
                continue
            kept[extra] = value
        found.append(kept)
    return found


def _tag_text(body: bytes, tag: str) -> str:
    text = body.decode("utf-8", "replace")
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return ""
    for node in root.iter():
        if _local(node.tag).lower() == tag.lower():
            return (node.text or "").strip()
    return ""


def _join(page: str, action: str) -> str:
    if not action:
        return page
    return urllib.parse.urljoin(page, action)


def _text(body: bytes) -> str:
    return body.decode("utf-8", "replace").lstrip("\ufeff").strip()


def _plain(value: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", value)).strip()


def _attr(tag: str, name: str) -> str:
    match = re.search(rf"\b{name}\s*=\s*([\"'])(.*?)\1", tag, re.I | re.S)
    if not match:
        return ""
    return html.unescape(match.group(2)).strip()


def _local(tag: str) -> str:
    return tag.split("}")[-1]


def _norm(value: str) -> str:
    return re.sub(r"[\s_]+", " ", value or "").strip().lower()


def _secret(name: str) -> bool:
    text = _norm(name).replace(" ", "")
    return (
        "password" in text or "passwd" in text or text.endswith("pwd") or text.endswith("pass")
        or text in {"secret", "pwd"}
    )


def _keep_folder_field(folder: dict[str, str], name: str, value: str) -> None:
    """Host, path, and user for a network folder. A blank cell is left out."""
    text = (value or "").strip()
    if not text:
        return
    key = _norm(name).replace(" ", "")
    if key in {"smbhost", "smbaddress", "smbhostname", "hostname", "computer", "server"} or key.endswith("smbaddress"):
        folder.setdefault("smb_host", text.strip("\\"))
    elif key in {"smbpath", "smbpathname", "smbshare", "smbsharename", "folder", "share", "volume", "path"}:
        folder.setdefault("smb_path", text)
    elif key in {"smbusername", "smbloginname", "smbloginusername", "loginname", "folderuser"}:
        folder.setdefault("smb_username", text)


def _email_key(name: str) -> bool:
    text = _norm(name)
    compact = text.replace(" ", "")
    if "password" in compact:
        return False
    if any(word in text for word in ("email", "e-mail", "mail")):
        return True
    return compact in {"address", "sendaddress", "destination"}


def _name_key(name: str) -> bool:
    text = _norm(name)
    return any(text == key or text.endswith(key) for key in _NAME_KEYS)


def _bookish(tag: str) -> bool:
    text = tag.lower()
    return any(word in text for word in ("contact", "address", "entry", "destination", "person", "user"))


def _xml(value: str) -> str:
    return (value or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
