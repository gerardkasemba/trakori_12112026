"""Address book and SMTP for copiers other than the Lexmark and Toshiba paths.

Each family is read through the management page that brand publishes: a CSV or XML
export, Command Center, OpenAPI, or the embedded web form. Passwords stored on the
copier are never copied into TraKoRi.
"""
from __future__ import annotations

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
    ("ricoh", ("ricoh", "savin", "lanier", "aficio")),
    ("canon", ("canon", "imagerunner", "imagepress")),
    ("kyocera", ("kyocera", "ecosys", "taskalfa")),
    ("xerox", ("xerox", "altalink", "versalink")),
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
        _ricoh_guard(ip, user, password)
    if kind == "canon":
        return _canon_people(ip, user, password)
    if kind == "hp":
        _hp_guard(ip, user, password)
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
        opener, url, body = _ricoh_mail_page(ip, user, password)
        return _save_opened_form(opener, url, body, changes, printer, user, password)
    if kind == "hp":
        opener, url, body = _hp_mail_page(ip, user, password)
        return _save_opened_form(opener, url, body, changes, printer, user, password)
    if kind == "canon":
        return _canon_smtp_write(ip, changes, user, password)
    if kind == "kyocera":
        opener, url, body = _kyocera_mail_page(ip, user, password)
        return _save_opened_form(opener, url, body, changes, printer, user, password)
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
    wanted = _email_contacts(contacts)
    if not wanted:
        raise ValueError("Add an email address before sending the address book.")
    if kind == "toshiba":
        _toshiba_add(ip, user, password, wanted)
    elif kind == "canon":
        _canon_store(ip, wanted, user, password)
    elif kind == "kyocera":
        _kyocera_store(ip, wanted, user, password)
    elif kind == "hp":
        _hp_guard(ip, user, password)
        _deliver_book(ip, user, password, kind, _import_csv(kind, wanted))
    else:
        _deliver_book(ip, user, password, kind, _import_csv(kind, wanted))
    if kind in {"kyocera", "canon"}:
        count = len(wanted)
        noun = "person" if count == 1 else "people"
        return f"Sent {count} {noun} to the {label(printer)} address book."
    found = {person["email"].lower() for person in pull_people(printer, user, password) if person.get("email")}
    missing = [contact for contact in wanted if contact["email"].lower() not in found]
    if missing:
        raise ValueError(f"The copier did not store {missing[0]['full_name']}.")
    count = len(wanted)
    noun = "person" if count == 1 else "people"
    return f"Sent {count} {noun} to the {label(printer)} address book."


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
    """Where that brand publishes its web pages. Canon Remote UI is on port 8000."""
    if kind == "canon":
        return (f"http://{ip}:8000",)
    return (f"https://{ip}", f"http://{ip}")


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


def _canon_store(ip: str, contacts: list[dict[str, str]], user: str = "", password: str = "") -> None:
    opener, text = _canon_list(ip, user, password)
    base = f"http://{ip}:8000"
    present = {person["email"].lower() for person in _canon_entries(text)}
    pending = [contact for contact in contacts if contact["email"].lower() not in present]
    if not pending:
        return
    try:
        text = _canon_open_book(opener, base)
    except OSError as exc:
        raise ValueError(f"The copier did not store {pending[0]['full_name']}.") from exc
    for contact in pending:
        opened = _form_inputs(_form_named(text, "SUBMIT_FORM"))
        opened.update({
            "AIDX": "0", "AMOD": "1", "ACLS": "2",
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
        if "anewadrs.cgi" not in form:
            raise ValueError(f"The copier did not store {contact['full_name']}.")
        payload = _form_inputs(_form_named(form, "SUBMIT_FORM"))
        name = contact["full_name"][:24] or contact["email"][:24]
        payload["ANAME"] = name
        payload["AREAD"] = name
        payload["AAD1"] = contact["email"][:128]
        payload["DATADIV"] = "0"
        payload["AdrAction"] = "./aprop.cgi?"
        payload["AMOD"] = "1"
        payload["ACLS"] = "2"
        payload["AIDX"] = payload.get("AIDX") or "0"
        payload["Dummy"] = str(int(time.time() * 1000))
        try:
            _status, saved = _request(
                opener, f"{base}/rps/anewadrs.cgi", "", "",
                urllib.parse.urlencode(payload).encode(),
                "application/x-www-form-urlencoded", basic=False, referer=f"{base}/rps/aprop.cgi",
            )
        except OSError as exc:
            raise ValueError(f"The copier did not store {contact['full_name']}.") from exc
        _canon_busy(saved)
        saved_text = saved.decode("utf-8", "replace")
        if "ERR_SUBMIT_FORM" in saved_text:
            raise ValueError(f"The copier did not store {contact['full_name']}.")
        wanted = contact["email"].lower()
        if wanted in {person["email"].lower() for person in _canon_entries(saved_text)}:
            text = saved_text
        else:
            try:
                text = _canon_open_book(opener, base)
            except OSError:
                text = saved_text
        present.add(wanted)


def _hp_locked(body: bytes) -> bool:
    text = body.decode("utf-8", "replace").lower()
    return "passwordtextbox" in text or "/hp/device/signin" in text


def _hp_guard(ip: str, user: str = "", password: str = "") -> None:
    """An open HP book can be read. One that redirects to Sign In cannot be changed from here."""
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
        if status < 400 and body and not _login_page(body):
            return
    if saw_lock:
        raise ValueError(_locked_message("hp", "address", opener, ip))
    if saw_missing:
        raise ValueError(_HP_NEWER)
    if not saw_reply:
        raise ValueError(_no_answer(last_exc))
    raise ValueError("The copier answered, but did not show an address book TraKoRi could read.")


def _ricoh_mail_locked(body: bytes) -> bool:
    """The mail script is present, and the server fields were not included for this guest."""
    text = body.decode("utf-8", "replace")
    lowered = text.lower()
    if "smtp" not in lowered:
        return False
    return 'name="smtpsendport' not in lowered and "name='smtpsendport" not in lowered


def _ricoh_mail_page(ip: str, user: str = "", password: str = "") -> tuple[Any, str, bytes]:
    opener = _signed_opener(ip, user, password, "ricoh")
    last_exc: BaseException | None = None
    saw_lock = False
    saw_reply = False
    for origin in _origins(ip, "ricoh"):
        for side in _ricoh_sides(opener):
            url = f"{origin}/web/{side}/en/websys/deliMail/mailConfGet.cgi"
            try:
                status, body = _request(opener, url, "", "", basic=False)
            except OSError as exc:
                last_exc = exc
                continue
            saw_reply = True
            if _ricoh_mail_locked(body):
                saw_lock = True
                continue
            if smtp_from_document(body):
                return opener, url, body
            if status >= 400:
                continue
    if saw_lock:
        raise ValueError(_locked_message("ricoh", "mail", opener, ip))
    if not saw_reply:
        raise ValueError(_no_answer(last_exc))
    raise ValueError("The copier answered, but did not show its SMTP settings.")


def _ricoh_smtp(ip: str, user: str = "", password: str = "") -> dict[str, Any]:
    _session, _url, body = _ricoh_mail_page(ip, user, password)
    view = smtp_from_document(body)
    if view is None:
        raise ValueError("The copier did not show its SMTP settings.")
    return view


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
    _session, _url, body = _hp_mail_page(ip, user, password)
    view = smtp_from_document(body)
    if view is None:
        raise ValueError("The copier did not show its SMTP settings.")
    return view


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


def _kyocera_view(body: bytes) -> dict[str, Any] | None:
    """Read the mail server from the page, or from a model value whose name says SMTP."""
    view = smtp_from_document(body)
    if view and view.get("host"):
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


def _kyocera_mail_page(ip: str, user: str = "", password: str = "") -> tuple[Any, str, bytes]:
    """Open the copier's own menu and follow its mail page. A guessed address stalls this web server."""
    opener = _signed_opener(ip, user, password, "kyocera")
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


def _kyocera_smtp(ip: str, user: str = "", password: str = "") -> dict[str, Any]:
    opener, url, body = _kyocera_mail_page(ip, user, password)
    view = _best_smtp(opener, url, body)
    if view is None:
        raise ValueError("The copier did not show its SMTP settings.")
    return view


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
    return {
        "host": host,
        "port": "",
        "user": _input_value(text, "SmtpAuthUrName"),
        "reply": _input_value(text, "EMAIL"),
        "security": "",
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
    if secret:
        payload["SmtpAuthPasswd"] = secret
        payload["SmtpAuthPasswd_Re"] = secret
    auth = str(changes.get("auth") or "").strip().lower()
    if auth:
        payload["SmtpAuthUse"] = "0" if auth in {"off", "no", "none", "no authentication"} else "1"
    payload["Flag"] = "Exec_Data"
    payload["PageFlag"] = "c_d_body.tpl"
    payload["CoreNXAction"] = "./cdntwkem.cgi"
    payload["CoreNXPage"] = "c_rnet.tpl"
    payload["FuncTypeFlag"] = "EmailAdrs_Page"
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
    return checked


def _kyocera_store(ip: str, contacts: list[dict[str, str]], user: str = "", password: str = "") -> None:
    """Command Center adds one person at a time. The old import address only redirects."""
    opener = _signed_opener(ip, user, password, "kyocera")
    origin = _kyocera_origin(opener, ip)
    referer = f"{origin}/basic/AddrBook_Addr.htm"
    page_url = f"{origin}/basic/AddrBook_Addr_NewCntct_Prpty.htm?arg1=1&arg2=0&arg3=&arg4=0&arg5=&arg6=&arg50=0"
    try:
        _request(opener, f"{origin}/", "", "", basic=False)
        _request(opener, f"{referer}?arg1=1", "", "", basic=False, referer=f"{origin}/")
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
    token = _kyocera_token(model)
    for contact in contacts:
        if not slots:
            raise ValueError(f"The copier did not store {contact['full_name']}.")
        slot = slots.pop(0)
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
            if _kyocera_named(opener, origin, contact["full_name"][:32]):
                continue
            raise ValueError(f"The copier did not store {contact['full_name']}.") from exc
        saved_text = saved.decode("utf-8", "replace").lower()
        if status in (301, 302, 303, 307, 308) or _kyocera_failed(saved) or "basicrslt" not in saved_text:
            raise ValueError(f"The copier did not store {contact['full_name']}.")
        if status >= 400 or not saved:
            raise ValueError(f"The copier did not store {contact['full_name']}.")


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
    """Free address numbers. The first one in the form is often already taken."""
    match = re.search(r"emptyMemoryId\s*[:=]\s*['\"]([0-9/]+)", form)
    if not match:
        return ["0001"]
    slots = [part for part in match.group(1).split("/") if part.isdigit()]
    return slots or ["0001"]


def _kyocera_slot(form: str) -> str:
    return _kyocera_slots(form)[0]


def _kyocera_token(text: str) -> str:
    """The form's hidden check, which the page keeps in its model rather than the input."""
    for name, value in _js_values(text):
        if name == "hiddenvalue" and value.isdigit():
            return value
    return ""


def _kyocera_add_fields(form: str, contact: dict[str, str], slot: str) -> dict[str, str]:
    """Fill the new-contact form. Knockout placeholders are not values the copier accepts."""
    messages = {"1": "1", "2": "0", "3": "", "4": "0", "5": "", "6": "", "50": "0"}
    chunk = _first_form(form) or form
    payload: dict[str, str] = {}
    for tag in re.findall(r"<input\b[\s\S]*?>", chunk, re.I):
        name = _attr(tag, "name")
        if not name or name in payload:
            continue
        kind = _attr(tag, "type").lower()
        if kind == "radio" and "checked" not in tag.lower():
            continue
        if kind in {"submit", "button", "image"}:
            continue
        value = _attr(tag, "value")
        message = re.fullmatch(r"msg\[(\d+)\]", value)
        if message:
            value = messages.get(message.group(1), "")
        if value in {"hiddenvalue", "name", "emailAddress", "number"}:
            value = ""
        payload[name] = value
    payload["func"] = "addAbpPersonal"
    payload["okhtmfile"] = "/basic/Contact_BasicRslt.htm"
    payload["failhtmfile"] = "/basic/Contact_BasicErr.htm"
    payload["arg06_sID"] = slot
    payload["arg07_Name"] = contact["full_name"][:32] or contact["email"][:32]
    payload["arg08_Email"] = contact["email"]
    payload.setdefault("arg01_PageNum", "1")
    payload.setdefault("arg02_Sort", "0")
    payload.setdefault("arg04_pageType", "0")
    payload.setdefault("arg50", "0")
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
    return {"name": str(values.get("name") or "").strip(), "email": email}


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
    try:
        _request(opener, page, "", "", basic=False, referer=referer)
        _status, body = _request(
            opener,
            f"{origin}/js/jssrc/model/basic/AddrBook_Addr_NewCntct_Prpty.model.htm?{query}",
            "", "", basic=False, referer=page,
        )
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
    """Use the copier account when one was typed. A blank password tries the factory account."""
    opener = _rtl_opener(ip) if kind == "kyocera" else _opener()
    opener.trakori_signed_in = False
    opener.trakori_typed_password = False
    secret = str(password or "")
    if not secret.strip():
        _factory_sign_in(opener, ip, kind)
        return opener
    account = str(user or "").strip() or "admin"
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
    if not account or (kind not in {"ricoh", "hp"} and not secret.strip()):
        raise ValueError(
            "Enter the copier admin user and password. Nothing is read or sent until the copier accepts them."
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
    """HP shows a password box for the Administrator account, plus a token from that page."""
    url = f"https://{ip}/hp/device/SignIn/Index"
    try:
        status, body = _request(opener, url, "", "", basic=False)
    except OSError as exc:
        raise ValueError("The copier did not accept the sign-in.") from exc
    text = body.decode("utf-8", "replace")
    token = _field(text, "CSRFToken")
    if status >= 400 or not token:
        raise ValueError("This copier did not show a sign-in page.")
    status, body = _post_form(url, {
        "CSRFToken": token,
        "agentIdSelect": "hp_EmbeddedPin_v1",
        "PinDropDown": "AdminItem",
        "PasswordTextBox": password,
        "signInOk": "Sign In",
    }, "", "", opener, basic=False)
    if "PasswordTextBox" in body.decode("utf-8", "replace") or _login_failure(status, body):
        raise ValueError("The copier refused that admin user or password.")


def _ricoh_sign_in(opener: Any, ip: str, user: str, password: str) -> None:
    """Ricoh stores the name and password as base64, with a token from the login form."""
    last: BaseException | None = None
    for scheme in ("https", "http"):
        base = f"{scheme}://{ip}/web/guest/en/websys/webArch/"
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
            raise ValueError("The copier refused that admin user or password.")
        failure = _login_failure(status, body)
        if failure:
            if "refused" in failure:
                raise ValueError(failure)
            last = ValueError(failure)
            continue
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
    match = re.search(
        rf'name\s*=\s*["\']{re.escape(name)}["\'][^>]*value\s*=\s*["\'](.*?)["\']',
        text, re.I | re.S,
    )
    if not match:
        match = re.search(
            rf'value\s*=\s*["\'](.*?)["\'][^>]*name\s*=\s*["\']{re.escape(name)}["\']',
            text, re.I | re.S,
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
             timeout: int = 8) -> tuple[int, bytes]:
    headers = {}
    if basic and user:
        token = base64.b64encode(f"{user}:{password}".encode()).decode()
        headers["Authorization"] = f"Basic {token}"
    if referer:
        headers["Referer"] = referer
    if content_type:
        headers["Content-Type"] = content_type
    request = urllib.request.Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
    try:
        with opener.open(request, timeout=timeout) as response:
            return response.status, response.read(2_000_000)
    except urllib.error.HTTPError as exc:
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
        for child in list(parent):
            tag = _local(child.tag)
            if _secret(tag):
                saw_book = saw_book or "address" in tag or "contact" in tag
                continue
            value = (child.text or "").strip()
            if _email_key(tag) and "@" in value:
                email = value
            elif _name_key(tag) and value and "@" not in value:
                name = name or value
        if email or (name and _bookish(_local(parent.tag))):
            saw_book = True
        if email or name:
            found.append({"name": name, "email": email})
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
            for key, value in node.items():
                if _secret(str(key)):
                    continue
                if isinstance(value, str) and _email_key(str(key)) and "@" in value:
                    email = value.strip()
                elif isinstance(value, str) and _name_key(str(key)) and "@" not in value:
                    name = name or value.strip()
                else:
                    walk(value)
            if email or name:
                found.append({"name": name, "email": email})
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
        for key, value in row.items():
            if not key or _secret(key):
                continue
            cell = (value or "").strip()
            if _email_key(key) and "@" in cell:
                email = cell
            elif _name_key(key) and cell and "@" not in cell:
                name = name or cell
        if email or name:
            found.append({"name": name, "email": email})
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
        found.append({"name": name, "email": email})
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
