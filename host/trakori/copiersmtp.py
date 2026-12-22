"""Read and write the SMTP server stored on a copier."""
from __future__ import annotations

import json
import re
import smtplib
import ssl
import xml.etree.ElementTree as ET
from email.message import EmailMessage
from typing import Any

from .copiersync import (
    _blank_error,
    _device_url,
    _form_get,
    _form_post,
    _json_object,
    _lexmark_login,
    _print_only,
    _session_headers,
    _speaks_lexmark,
    _speaks_toshiba,
    _toshiba_posts,
    office_address,
)
from .db import DB

_PAGES = (
    "Settings/Email/EmailSetup",
    "Settings/Email/SMTPSetup",
    "Settings/Email/EmailSmtpSettings",
    "Email/EmailSmtpSettings",
    "Email/EmailSetup",
    "Email",
)


def pull_smtp(printer: dict[str, Any], user: str, password: str) -> dict[str, Any]:
    if _speaks_toshiba(printer):
        return _toshiba_smtp(_gate(printer, user, password), user, password)
    if not _speaks_lexmark(printer):
        from .copierbook import read_smtp
        _gate(printer, user, password)
        return read_smtp(printer, user, password)
    page, fields = _load(printer, user, password)
    return _view(page, fields)


def push_smtp(printer: dict[str, Any], user: str, password: str, changes: dict[str, str]) -> str:
    host = str(changes.get("host") or "").strip()
    if not host:
        raise ValueError("Type the SMTP server.")
    port = str(changes.get("port") or "").strip()
    if port and (not port.isdigit() or not 1 <= int(port) <= 65535):
        raise ValueError("Use a port from 1 to 65535.")
    if _speaks_toshiba(printer):
        return _push_toshiba(printer, user, password, changes, host, port)
    if not _speaks_lexmark(printer):
        from .copierbook import write_smtp
        _gate(printer, user, password)
        return describe(write_smtp(printer, user, password, changes), pulled=False)
    page, fields = _load(printer, user, password)
    payload = _payload(fields, changes)
    if not payload:
        raise ValueError("This copier did not show an SMTP server to change.")
    _save(printer, user, password, page, payload)
    checked = pull_smtp(printer, user, password)
    from .copierbook import confirm_written
    confirm_written(checked, changes)
    return describe(checked, pulled=False)


def remember(db: DB, view: dict[str, Any]) -> None:
    from .copierbook import kept_password
    db.set_setting("copier_smtp_host", str(view.get("host") or ""))
    db.set_setting("copier_smtp_port", str(view.get("port") or ""))
    db.set_setting("copier_smtp_user", str(view.get("user") or ""))
    reply = str(view.get("reply") or "").strip()
    if reply or not (db.setting("copier_smtp_reply") or "").strip():
        db.set_setting("copier_smtp_reply", reply)
    db.set_setting("copier_smtp_security", str(view.get("security") or ""))
    db.set_setting("copier_smtp_auth", str(view.get("auth") or ""))
    db.set_setting("copier_smtp_certificate", str(view.get("certificate") or ""))
    secret = kept_password(str(view.get("password") or ""))
    if secret:
        db.set_setting("copier_smtp_password", secret)
        db.set_setting("copier_smtp_password_set", "1")
    elif view.get("password_set") or db.setting("copier_smtp_password"):
        # The copier hid its password. Keep the one typed here so Send can write it.
        db.set_setting("copier_smtp_password_set", "1")
    else:
        db.set_setting("copier_smtp_password", "")
        db.set_setting("copier_smtp_password_set", "0")


def describe(view: dict[str, Any], *, pulled: bool) -> str:
    parts = ["Pulled the SMTP settings." if pulled else "Sent the SMTP settings to the copier."]
    if view.get("host"):
        parts.append(f"Server {view['host']}.")
    else:
        parts.append("No SMTP server is saved on the copier.")
    if view.get("port"):
        parts.append(f"Port {view['port']}.")
    if view.get("security"):
        parts.append(f"Security {view['security']}.")
    if view.get("certificate_name"):
        parts.append(f"Certificate verification is {view['certificate_name']}.")
    if view.get("user"):
        parts.append(f"User {view['user']}.")
    if view.get("reply"):
        parts.append(f"Sender {view['reply']}.")
    if view.get("auth"):
        parts.append(f"Sign-in {view['auth']}.")
    if view.get("password"):
        parts.append("Password read." if pulled else "Password saved.")
    elif view.get("password_set"):
        parts.append("A password is already on the copier.")
    elif view.get("host") and str(view.get("auth") or "").strip().lower() in {"on", "1", "true", "yes"}:
        parts.append("The copier does not send its mail password. Type it in the password box.")
    if view.get("detail"):
        parts.append(str(view["detail"]))
    return " ".join(parts)


def check(view: dict[str, Any]) -> str:
    """Connect with the SMTP settings on the page. This does not change the copier."""
    host = str(view.get("host") or "").strip()
    if not host:
        raise ValueError("Type the SMTP server first.")
    port_text = str(view.get("port") or "").strip() or "587"
    if not port_text.isdigit() or not 1 <= int(port_text) <= 65535:
        raise ValueError("Use a port from 1 to 65535.")
    port = int(port_text)
    user = str(view.get("user") or "").strip()
    password = str(view.get("password") or "")
    auth = str(view.get("auth") or "").strip().lower()
    reply = str(view.get("reply") or "").strip()
    sign_in = bool(user) and auth not in {"none", "no authentication", "disabled", "off"}
    if sign_in and not password:
        raise ValueError("Type the SMTP password, or pull it from the copier first.")
    mode = _tls_mode(str(view.get("security") or ""), port)
    try:
        if mode == "ssl":
            client = smtplib.SMTP_SSL(host, port, timeout=20, context=ssl.create_default_context())
        else:
            client = smtplib.SMTP(host, port, timeout=20)
        with client:
            client.ehlo()
            if mode == "starttls":
                client.starttls(context=ssl.create_default_context())
                client.ehlo()
            if sign_in:
                client.login(user, password)
            if "@" in reply:
                sender = reply if "@" in reply else user
                message = EmailMessage()
                message["To"] = reply
                message["From"] = sender
                message["Subject"] = "TraKoRi SMTP check"
                message.set_content("TraKoRi connected to this SMTP server and sent this check.")
                client.send_message(message, from_addr=sender)
                return f"The SMTP server {host} accepted a test message to {reply}."
            if sign_in:
                return f"The SMTP server {host} accepted the sign-in for {user}."
            return f"The SMTP server {host} answered on port {port}."
    except ValueError:
        raise
    except (OSError, smtplib.SMTPException) as exc:
        raise ValueError(_smtp_failure(exc, password)) from exc


def _tls_mode(security: str, port: int) -> str:
    text = security.strip().lower()
    if "start" in text or text in {"required", "tls", "starttls"}:
        return "starttls"
    if any(word in text for word in ("ssl", "smtps", "implicit")):
        return "ssl"
    if text in {"none", "disabled", "off", "no", "plain"}:
        return "plain"
    if port == 465:
        return "ssl"
    if port == 25:
        return "plain"
    return "starttls"


def _smtp_failure(exc: BaseException, password: str) -> str:
    text = str(exc) or ""
    if password:
        text = text.replace(password, "")
    lowered = text.lower()
    if isinstance(exc, TimeoutError) or "timed out" in lowered:
        return "The SMTP server did not answer in time."
    if isinstance(exc, smtplib.SMTPAuthenticationError) or "535" in text or "authentication" in lowered or "username and password" in lowered or "badcredentials" in lowered:
        return "The SMTP server refused that username or password."
    if isinstance(exc, smtplib.SMTPServerDisconnected) or "unexpectedly closed" in lowered:
        return "The SMTP server closed the connection."
    return text[:240] or "The SMTP server did not accept these settings."


def _load(printer: dict[str, Any], user: str, password: str) -> tuple[str, list[dict[str, Any]]]:
    ip, scheme, headers = _session(printer, user, password)
    payload = _fetch(ip, scheme, headers)
    return _parse(payload)


def _gate(printer: dict[str, Any], user: str, password: str) -> str:
    ip = str(printer.get("ip_address") or "")
    if not office_address(ip):
        raise ValueError("That copier address is outside the office network.")
    if _print_only(printer):
        model = str(printer.get("model") or "This printer").strip()
        raise ValueError(f"{model} has no SMTP settings. It can print, and it does not send mail.")
    return ip


def _session(printer: dict[str, Any], user: str, password: str) -> tuple[str, str, dict[str, str]]:
    ip = _gate(printer, user, password)
    if not _speaks_lexmark(printer):
        label = f"{printer.get('brand') or ''} {printer.get('model') or ''}".strip() or "This copier"
        raise ValueError(f"{label} cannot share its SMTP settings with TraKoRi.")
    session_id, session_key, scheme = _lexmark_login(ip, user, password)
    return ip, scheme, _session_headers(session_id, session_key)


def _fetch(ip: str, scheme: str, headers: dict[str, str]) -> dict[str, Any]:
    last = "The copier did not show its SMTP settings."
    for path in _PAGES:
        query = f"/webglue/content?c={path}"
        try:
            status, body = _form_get(_device_url(ip, query, scheme), headers)
        except OSError as exc:
            last = str(exc) or last
            continue
        if status >= 400:
            continue
        try:
            data = _json_object(body, last)
        except ValueError:
            continue
        if _looks_like_smtp(data):
            return data
    raise ValueError(last)


def _looks_like_smtp(data: dict[str, Any]) -> bool:
    html = str(data.get("html") or "")
    if "EmailSmtpSettings" in html or "Primary SMTP" in html:
        return True
    settings = ((data.get("nodes") or {}).get("settings") or {})
    for key, value in settings.items():
        blob = str(key)
        if isinstance(value, dict):
            blob += " " + str(value.get("id") or "")
        if "SMTP" in blob.upper():
            return True
    return False


def _parse(data: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    html = str(data.get("html") or "")
    settings = ((data.get("nodes") or {}).get("settings") or {})
    page = ""
    found = re.search(r'panel-data-node="([^"]+)"', html)
    if found:
        page = found.group(1)
    fields = []
    seen: set[str] = set()
    for match in re.finditer(r'data-setting="([^"]+)"', html):
        setting_id = match.group(1)
        if setting_id in seen:
            continue
        seen.add(setting_id)
        before = html[max(0, match.start() - 700):match.start()]
        after = html[match.end():match.end() + 900]
        nodes = re.findall(r'data-node="([^"]+)"', before)
        node = nodes[-1] if nodes else setting_id
        kind_match = re.search(r'data-setting-type="([^"]+)"', before[-240:] + after[:240])
        label_match = re.search(r'class="translated"[^>]*>\s*([^<]+)', after) or re.search(
            r'class="translated"[^>]*>\s*([^<]+)', before[-500:])
        info = settings.get(setting_id) if isinstance(settings.get(setting_id), dict) else {}
        choices = []
        for item in info.get("vallist") or []:
            if isinstance(item, dict) and str(item.get("str") or "").strip():
                choices.append({"label": str(item["str"]).strip(), "value": item.get("val")})
        label = " ".join((label_match.group(1) if label_match else node).split())
        kind = kind_match.group(1) if kind_match else ""
        fields.append({
            "node": node,
            "setting": setting_id,
            "kind": kind,
            "label": label,
            "value": info.get("val", ""),
            "choices": choices,
            "password": "password" in kind.lower() or "password" in f"{node} {label}".lower(),
            "role": _role(label, node),
        })
    if not page:
        page = next((field["node"] for field in fields if "smtp" in field["node"].lower()), "EmailSmtpSettings")
    return page, fields


def _role(label: str, node: str) -> str:
    text = f"{label} {node}".lower()
    if "timeout" in text or "secondary" in text:
        return ""
    if "password" in text:
        return "password"
    if "port" in text:
        return "port"
    if any(word in text for word in ("ssl", "tls", "encryption")):
        return "security"
    if "reply" in text:
        return "reply"
    if "authentication" in text:
        return "auth"
    if any(word in text for word in ("user", "userid", "username")):
        return "user"
    if any(word in text for word in ("gateway", "server")):
        return "host"
    return ""


def _view(page: str, fields: list[dict[str, Any]]) -> dict[str, Any]:
    view = {
        "page": page,
        "host": "",
        "port": "",
        "user": "",
        "reply": "",
        "security": "",
        "auth": "",
        "password": "",
        "password_set": False,
    }
    from .copierbook import kept_password
    for field in fields:
        role = field["role"]
        if not role:
            continue
        if role == "password":
            kept = kept_password(str(field.get("value") or ""))
            if kept and not view["password"]:
                view["password"] = kept
            view["password_set"] = view["password_set"] or bool(kept) or bool(str(field.get("value") or "").strip())
            continue
        if view.get(role):
            continue
        view[role] = _shown(field)
    return view


def _shown(field: dict[str, Any]) -> str:
    value = field.get("value")
    for choice in field.get("choices") or []:
        if str(choice.get("value")) == str(value):
            return str(choice.get("label") or "")
    return "" if value is None else str(value).strip()


def _payload(fields: list[dict[str, Any]], changes: dict[str, str]) -> dict[str, Any]:
    by_role: dict[str, dict[str, Any]] = {}
    for field in fields:
        if field["role"] and field["role"] not in by_role:
            by_role[field["role"]] = field
    payload: dict[str, Any] = {}
    for role in ("host", "port", "security", "reply", "user", "auth", "password"):
        raw = str(changes.get(role) or "").strip()
        if not raw:
            continue
        field = by_role.get(role)
        if field is None:
            if role == "host":
                raise ValueError("This copier did not show an SMTP server to change.")
            continue
        payload[field["node"]] = _node_value(field, raw)
    return payload


def _node_value(field: dict[str, Any], text: str) -> Any:
    if field["role"] == "port":
        return int(text)
    choices = field.get("choices") or []
    if choices:
        for choice in choices:
            if str(choice.get("label") or "").lower() == text.lower():
                return choice.get("value")
        names = ", ".join(str(choice.get("label") or "") for choice in choices)
        raise ValueError(f"Use one of the copier's choices: {names}.")
    return text


def _save(printer: dict[str, Any], user: str, password: str, page: str, payload: dict[str, Any]) -> None:
    ip, scheme, headers = _session(printer, user, password)
    status, body = _form_post(
        _device_url(ip, "/webglue/content", scheme),
        {"c": page, "data": json.dumps(payload)},
        headers,
    )
    if status >= 400:
        raise ValueError(f"The copier answered HTTP {status} and did not save the SMTP settings.")
    data = _json_object(body, "The copier did not confirm the SMTP settings.")
    report = data.get("RC")
    if not isinstance(report, dict) or str(report.get("status")) != "0":
        raise ValueError("The copier did not save the SMTP settings.")
    error = _blank_error(report.get("error"))
    if error:
        raise ValueError(error)


_CLIENT_GET = (
    "<DeviceInformationModel><GetValue><Network><Protocols><SMTP><Client/>"
    "</SMTP></Protocols></Network></GetValue></DeviceInformationModel>"
)
_MAIL_GET = (
    "<DeviceInformationModel><GetValue><Controller><Settings><AdminSystemSettings><EMail/>"
    "</AdminSystemSettings></Settings></Controller></GetValue></DeviceInformationModel>"
)
_SECURITY = {
    "starttls": "STARTTLS",
    "required": "STARTTLS",
    "tls": "STARTTLS",
    "ssl": "SSL",
    "none": "None",
    "disabled": "None",
}
_AUTH = {
    "auto": "Auto",
    "none": "None",
    "no authentication": "None",
    "smtp": "SMTP",
    "pop3": "POP3",
    "application": "Application",
}


def _toshiba_smtp(ip: str, user: str = "", password: str = "") -> dict[str, Any]:
    client, mail = _toshiba_posts(
        ip, [_CLIENT_GET, _MAIL_GET], "The Toshiba did not show its SMTP settings.", user=user, password=password,
    )
    return _toshiba_view(client, mail)


def _toshiba_view(client: bytes, mail: bytes) -> dict[str, Any]:
    root = _toshiba_xml(client, "The Toshiba did not show its SMTP settings.")
    server = root.find(".//SMTP/Client/server")
    if server is None:
        raise ValueError("The Toshiba did not show its SMTP settings.")
    password = root.find(".//SMTP/Client/Authentication/password")
    mail_root = _toshiba_xml(mail, "The Toshiba did not show its SMTP settings.")
    from .copierbook import kept_password
    raw = (password.text or "").strip() if password is not None else ""
    kept = kept_password(raw)
    return {
        "page": "SMTP/Client",
        "host": (server.text or "").strip(),
        "port": _leaf(root, ".//SMTP/Client/port"),
        "user": _leaf(root, ".//SMTP/Client/Authentication/userName"),
        "reply": _leaf(mail_root, ".//EMail/fromAddr"),
        "security": _leaf(root, ".//SMTP/Client/sslProtocol"),
        "auth": _leaf(root, ".//SMTP/Client/Authentication/desiredType"),
        "password": kept,
        "password_set": bool(kept or raw),
    }


def _push_toshiba(printer: dict[str, Any], user: str, password: str, changes: dict[str, str], host: str, port: str) -> str:
    ip = _gate(printer, user, password)
    bodies = _toshiba_commands(changes)
    replies = _toshiba_posts(ip, bodies, "The copier did not save the SMTP settings.", user=user, password=password)
    for reply in replies:
        _toshiba_saved(reply)
    checked = _toshiba_smtp(ip, user, password)
    from .copierbook import confirm_written
    confirm_written(checked, changes)
    return describe(checked, pulled=False)


def _toshiba_commands(changes: dict[str, str]) -> list[str]:
    host = _xml_escape(str(changes.get("host") or "").strip())
    pieces = [f"<server>{host}</server>"]
    port = str(changes.get("port") or "").strip()
    if port:
        pieces.append(f"<port>{int(port)}</port>")
    security = str(changes.get("security") or "").strip()
    if security:
        pieces.append(f"<sslProtocol>{_xml_escape(_toshiba_choice(security, _SECURITY))}</sslProtocol>")
    auth_bits = []
    username = str(changes.get("user") or "").strip()
    if username:
        auth_bits.append(f"<userName>{_xml_escape(username)}</userName>")
    secret = str(changes.get("password") or "")
    if secret.strip():
        auth_bits.append(f"<password>{_xml_escape(secret)}</password>")
    auth = str(changes.get("auth") or "").strip()
    if auth:
        auth_bits.append(f"<desiredType>{_xml_escape(_toshiba_choice(auth, _AUTH))}</desiredType>")
    if auth_bits:
        pieces.append("<Authentication>" + "".join(auth_bits) + "</Authentication>")
    client = (
        "<Commit><commandNode>Network</commandNode><SetValue><Network><Protocols><SMTP><Client>"
        + "".join(pieces)
        + "</Client></SMTP></Protocols></Network></SetValue></Commit>"
    )
    commands = [_wrap_command(client)]
    reply = str(changes.get("reply") or "").strip()
    if reply:
        mail = (
            "<Set><commandNode>Controller</commandNode><SetValue><Controller><Settings>"
            "<AdminSystemSettings><EMail><fromAddr>"
            + _xml_escape(reply)
            + "</fromAddr></EMail></AdminSystemSettings></Settings></Controller></SetValue></Set>"
        )
        commands.append(_wrap_command(mail))
    return commands


def _toshiba_choice(text: str, choices: dict[str, str]) -> str:
    found = choices.get(text.lower())
    if found:
        return found
    names = ", ".join(dict.fromkeys(choices.values()))
    raise ValueError(f"Use one of the copier's choices: {names}.")


def _wrap_command(inner: str) -> str:
    return f"<DeviceInformationModel><Command>{inner}</Command></DeviceInformationModel>"


def _toshiba_saved(body: bytes) -> None:
    text = body.decode("utf-8", "replace")
    if "STATUS_OK" in text or ">Normal<" in text:
        return
    raise ValueError("The copier did not save the SMTP settings.")


def _toshiba_xml(body: bytes, failure: str) -> ET.Element:
    try:
        return ET.fromstring(body.decode("utf-8", "replace"))
    except ET.ParseError as exc:
        raise ValueError(failure) from exc


def _leaf(root: ET.Element, path: str) -> str:
    node = root.find(path)
    return (node.text or "").strip() if node is not None else ""


def _xml_escape(value: str) -> str:
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
