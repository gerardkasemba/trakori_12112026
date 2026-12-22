"""Whether TraKoRi receives scans, and which recipients it will accept."""
from __future__ import annotations

import json
import logging
from typing import Any

from .db import DB

log = logging.getLogger("trakori.scanmode")

MODES = ("own", "folder", "relay")
POLICIES = ("book", "domain", "domain_plus")
PORTS = (2525, 25)
HEALTHCARE = {"dental", "medical", "legal"}
_UNDO = "scan_smtp_undo"


def scan_mode(db: DB) -> str:
    """TraKoRi is the closed relay. The copier sends the scan to this PC."""
    return "relay"


def chosen_port(db: DB) -> int:
    raw = (db.setting("scan_port") or "2525").strip()
    if raw.isdigit() and int(raw) in PORTS:
        return int(raw)
    return 2525


def active_port(db: DB) -> int:
    raw = (db.setting("scan_port_active") or "").strip()
    if raw.isdigit() and int(raw) in PORTS:
        return int(raw)
    return chosen_port(db)


def port_order(preferred: int) -> list[int]:
    other = 25 if preferred == 2525 else 2525
    return [preferred, other]


def office_kind(db: DB) -> str:
    kind = (db.setting("office_kind") or "general").strip().lower()
    if kind in HEALTHCARE or kind == "general":
        return kind
    return "general"


def recipient_policy(db: DB) -> str:
    saved = (db.setting("recipient_policy") or "").strip()
    if saved in POLICIES:
        return saved
    if office_kind(db) in HEALTHCARE:
        return "domain"
    return "book"


def office_domains(db: DB) -> list[str]:
    return _domains(db.setting("office_domains") or "")


def approved_outside(db: DB) -> set[str]:
    return set(_emails(db.setting("approved_outside") or ""))


def blocked_addresses(db: DB) -> set[str]:
    return set(_emails(db.setting("scan_block") or ""))


def daily_cap(db: DB) -> int:
    raw = (db.setting("outside_daily_cap") or "100").strip()
    if raw.isdigit() and 1 <= int(raw) <= 10000:
        return int(raw)
    return 100


def known_copier_open(db: DB) -> bool:
    return (db.setting("accept_known_copier_ip") or "") == "1"


def peer_allowed(ip: str) -> bool:
    """This PC and the office network. An internet address is refused."""
    host = _clean_ip(ip)
    if host in {"127.0.0.1", "::1"}:
        return True
    from .copiersync import office_address
    return office_address(host)


def known_copier(db: DB, ip: str) -> bool:
    host = _clean_ip(ip)
    if not host or not peer_allowed(host):
        return False
    for printer in db.printers():
        if _clean_ip(str(printer.get("ip_address") or "")) == host:
            return True
    return False


def copier_may_send(db: DB, peer: str, signed_in: bool) -> bool:
    if not peer_allowed(peer):
        return False
    if signed_in:
        return True
    return known_copier_open(db) and known_copier(db, peer)


def listening(db: DB) -> bool:
    return True


def mailbox_address(db: DB) -> str:
    """The sender TraKoRi gives the copier. Closed relay stays on this PC."""
    from .config import host_name
    name = "".join(ch if ch.isalnum() or ch in "-." else "-" for ch in host_name()).strip(".-")
    return f"scans@{(name or 'trakori').lower()}.local"


def save_scanning(db: DB, values: dict[str, str]) -> str:
    mode = "relay"
    port_text = (values.get("scan_port") or "2525").strip()
    if port_text not in {"25", "2525"}:
        raise ValueError("Choose port 2525 or port 25.")
    kind = (values.get("office_kind") or "general").strip().lower()
    if kind not in {"general", "dental", "medical", "legal"}:
        raise ValueError("Choose the kind of office.")
    policy = (values.get("recipient_policy") or "").strip()
    if policy not in POLICIES:
        policy = "domain" if kind in HEALTHCARE else "book"
    domains = _domains(values.get("office_domains") or "")
    if policy in {"domain", "domain_plus"} and not domains:
        raise ValueError("Type the office email domain, such as @smithdental.com.")
    outside = _emails(values.get("approved_outside") or "")
    blocked = _emails(values.get("scan_block") or "")
    cap_text = (values.get("outside_daily_cap") or "100").strip() or "100"
    if not cap_text.isdigit() or not 1 <= int(cap_text) <= 10000:
        raise ValueError("Use a daily limit from 1 to 10000.")
    db.set_setting("scan_mode", mode)
    db.set_setting("scan_port", port_text)
    db.set_setting("office_kind", kind)
    db.set_setting("recipient_policy", policy)
    db.set_setting("office_domains", ", ".join(domains))
    db.set_setting("approved_outside", ", ".join(outside))
    db.set_setting("scan_block", ", ".join(blocked))
    db.set_setting("outside_daily_cap", str(int(cap_text)))
    db.set_setting("accept_known_copier_ip", "1" if values.get("accept_known_copier_ip") == "1" else "0")
    connect = f" On each copier, use Connect this copier so it uses this PC and port {port_text}."
    return "Closed relay is on. TraKoRi receives the scan, saves it here, and emails it." + connect


def classify(db: DB, addresses: list[str], copier_ip: str = "") -> tuple[list[tuple[dict, str]], list[str], list[str]]:
    """People who may receive this scan, addresses left out, and outside addresses to count."""
    policy = recipient_policy(db)
    domains = office_domains(db)
    if policy in {"domain", "domain_plus"} and not domains:
        raise ValueError("Type the office email domain, such as @smithdental.com.")
    approved = approved_outside(db)
    blocked = blocked_addresses(db)
    cap = daily_cap(db)
    used = outside_count(db, copier_ip)
    matched: list[tuple[dict, str]] = []
    skipped: list[str] = []
    outside: list[str] = []
    seen: set[str] = set()
    for email in addresses:
        if email in seen:
            continue
        seen.add(email)
        if email in blocked or db.contact_by_email(email) is None:
            skipped.append(email)
            continue
        contact = db.contact_by_email(email)
        if not _policy_allows(policy, email, domains, approved):
            skipped.append(email)
            continue
        if _counts_outside(policy, email, domains):
            if used >= cap:
                skipped.append(email)
                continue
            used += 1
            outside.append(email)
        key = str(contact.get("id") or email)
        if any(str(item[0].get("id") or "") == key for item in matched):
            continue
        matched.append((contact, email))
    return matched, skipped, outside


def refusal(db: DB, addresses: list[str]) -> str:
    reasons = list(dict.fromkeys(_why(db, email) for email in addresses))
    if len(reasons) == 1:
        text = reasons[0]
        if len(addresses) > 1 and text.startswith("That address is"):
            return "Those addresses are" + text[len("That address is"):]
        return text
    return "Nothing was sent. Skipped " + ", ".join(addresses) + "."


def _why(db: DB, email: str) -> str:
    if email in blocked_addresses(db):
        return "That address is blocked."
    if db.contact_by_email(email) is None:
        return "That recipient is not in the address book."
    if not _policy_allows(recipient_policy(db), email, office_domains(db), approved_outside(db)):
        return "That address is outside the office domain."
    return "That copier has reached today's limit for outside addresses."


def skip_note(sent_names: list[str], skipped: list[str], *, emailed: bool) -> str:
    sent = ", ".join(sent_names)
    left = ", ".join(skipped)
    verb = "Sent to" if emailed else "Saved for"
    if sent and left:
        return f"{verb} {sent}. Skipped {left}."
    if left:
        return f"Skipped {left}."
    return ""


def outside_count(db: DB, copier_ip: str) -> int:
    row = db.one(
        "SELECT COUNT(*) AS n FROM scan_outside WHERE copier_ip=? AND day=?",
        (_clean_ip(copier_ip) or "this-pc", _today()),
    )
    return int(row["n"]) if row else 0


def remember_outside(db: DB, copier_ip: str, recipient: str) -> None:
    db.x(
        "INSERT INTO scan_outside(copier_ip, recipient, day) VALUES(?,?,?)",
        (_clean_ip(copier_ip) or "this-pc", recipient, _today()),
    )


def scan_server(db: DB, fallback: str) -> str:
    """The address a copier should use. Prefer the address on the copier network."""
    import ipaddress
    from .reach import local_endpoints
    copiers: list[ipaddress.IPv4Address] = []
    for printer in db.printers():
        try:
            copiers.append(ipaddress.IPv4Address(str(printer.get("ip_address") or "")))
        except ValueError:
            continue
    best = ""
    best_count = 0
    for ip, net in local_endpoints():
        count = sum(1 for copier in copiers if copier in net)
        if count > best_count:
            best = ip
            best_count = count
    return best or fallback


def copiers_on_this_network(db: DB) -> bool:
    """True when at least one saved copier shares a network with this PC."""
    import ipaddress
    from .reach import local_endpoints
    nets = [net for _ip, net in local_endpoints()]
    if not nets:
        return False
    for printer in db.printers():
        try:
            addr = ipaddress.IPv4Address(str(printer.get("ip_address") or ""))
        except ValueError:
            continue
        if any(addr in net for net in nets):
            return True
    return False


def relay_changes(db: DB, host_ip: str) -> dict[str, str]:
    """Mail settings that point a copier at this PC. Encryption stays off."""
    from .scans import inbound_password
    return {
        "host": scan_server(db, host_ip),
        "port": str(active_port(db)),
        "security": "none",
        "user": "trakori",
        "password": inbound_password(db),
        "auth": "SMTP",
        "reply": mailbox_address(db),
    }


def remember_undo(db: DB, printer_id: str, view: dict[str, Any]) -> None:
    from .secretsbox import seal_text
    secret = str(view.get("password") or "").strip()
    stored = {
        "host": str(view.get("host") or ""),
        "port": str(view.get("port") or ""),
        "user": str(view.get("user") or ""),
        "reply": str(view.get("reply") or ""),
        "security": str(view.get("security") or ""),
        "auth": str(view.get("auth") or ""),
        "password": seal_text(secret) if secret else "",
    }
    blob = _undo_map(db)
    blob[printer_id] = stored
    db.set_setting(_UNDO, json.dumps(blob))


def undo_changes(db: DB, printer_id: str) -> dict[str, str] | None:
    from .secretsbox import SecretError, open_text
    stored = _undo_map(db).get(printer_id)
    if not stored:
        return None
    secret = str(stored.get("password") or "")
    if secret:
        try:
            secret = open_text(secret)
        except SecretError:
            secret = ""
    return {
        "host": str(stored.get("host") or ""),
        "port": str(stored.get("port") or ""),
        "user": str(stored.get("user") or ""),
        "reply": str(stored.get("reply") or ""),
        "security": str(stored.get("security") or ""),
        "auth": str(stored.get("auth") or ""),
        "password": secret,
    }


def has_undo(db: DB, printer_id: str) -> bool:
    return printer_id in _undo_map(db)


def clear_undo(db: DB, printer_id: str) -> None:
    blob = _undo_map(db)
    blob.pop(printer_id, None)
    db.set_setting(_UNDO, json.dumps(blob))


def firewall_commands(port: int, listen: bool) -> list[str]:
    delete = 'netsh advfirewall firewall delete rule name="TraKoRi Scan SMTP"'
    if not listen:
        return [delete]
    add = (
        f'netsh advfirewall firewall add rule name="TraKoRi Scan SMTP" dir=in action=allow '
        f"protocol=TCP localport={int(port)} profile=any remoteip=10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"
    )
    # One line. A line break makes Windows run only the delete.
    return [f"{delete} & {add}"]


def sync_firewall(db: DB, port: int, listen: bool) -> None:
    from .config import is_windows, simulate
    if simulate() or not is_windows():
        return
    from .hidden import run as hidden_run
    script = "\n".join(firewall_commands(port, listen))
    try:
        done = hidden_run(["cmd", "/c", script], capture_output=True, text=True, timeout=30)
    except (OSError, TimeoutError) as exc:
        db.set_setting("scan_firewall_error", "The scan port could not be changed in the firewall.")
        log.warning("Scan firewall was not changed: %s", exc)
        return
    if done.returncode not in {0, 1}:
        db.set_setting("scan_firewall_error", "The scan port could not be changed in the firewall.")
        return
    db.set_setting("scan_firewall_error", "")


def port_is_open(port: int) -> bool:
    import socket
    try:
        with socket.create_connection(("127.0.0.1", int(port)), 1):
            return True
    except OSError:
        return False


def firewall_rule_present() -> bool | None:
    """True when the allow rule exists. None when Windows could not be asked."""
    from .config import is_windows, simulate
    if simulate() or not is_windows():
        return None
    from .hidden import run as hidden_run
    try:
        done = hidden_run(
            ["netsh", "advfirewall", "firewall", "show", "rule", "name=TraKoRi Scan SMTP"],
            capture_output=True, text=True, timeout=15,
        )
    except (OSError, TimeoutError):
        return None
    text = f"{done.stdout or ''} {done.stderr or ''}"
    if "No rules match" in text:
        return False
    return done.returncode == 0 and "TraKoRi Scan SMTP" in text


def self_test(db: DB) -> tuple[str, bool]:
    """Check the saved setup, the port, and the firewall. This cannot see the office router."""
    from .config import simulate
    lines: list[str] = []
    bad = False
    if not simulate():
        port = active_port(db)
        opened = port_is_open(port)
        rule = firewall_rule_present()
        if opened:
            lines.append(f"Pass: scan mail is listening on port {port}.")
        else:
            lines.append(f"Fail: scan mail is not listening on port {port}.")
            bad = True
        if rule is False:
            lines.append("Fail: the firewall does not allow the scan port.")
            bad = True
        elif rule is True:
            lines.append("Pass: the firewall allows the scan port from private addresses.")
    if peer_allowed("8.8.8.8"):
        lines.append("Fail: an internet address would be accepted.")
        bad = True
    else:
        lines.append("Pass: an internet address is refused.")
    if copier_may_send(db, "10.9.9.9", False):
        lines.append("Fail: a device that does not sign in would be accepted.")
        bad = True
    else:
        lines.append("Pass: a device that does not sign in is refused.")
    try:
        _people, skipped, _outside = classify(db, ["not-allowed@example.invalid"])
    except ValueError:
        lines.append("Fail: the office email domain is missing.")
        bad = True
    else:
        if skipped == ["not-allowed@example.invalid"]:
            lines.append("Pass: an address that is not allowed is refused.")
        else:
            lines.append("Fail: an address that is not allowed would be accepted.")
            bad = True
    lines.append("The router must not forward the scan port. This check cannot see the router.")
    lines.append("TraKoRi is the closed relay for this office.")
    return " ".join(lines), bad


def _policy_allows(policy: str, email: str, domains: list[str], approved: set[str]) -> bool:
    if policy == "book":
        return True
    if _at_office(email, domains):
        return True
    return policy == "domain_plus" and email in approved


def _counts_outside(policy: str, email: str, domains: list[str]) -> bool:
    if policy not in {"book", "domain_plus"} or not domains:
        return False
    return not _at_office(email, domains)


def _at_office(email: str, domains: list[str]) -> bool:
    host = email.rsplit("@", 1)[-1]
    return any(host == item.lstrip("@") or email.endswith(item) for item in domains)


def _domains(text: str) -> list[str]:
    found: list[str] = []
    for part in text.replace(";", ",").replace("\n", ",").split(","):
        item = part.strip().lower()
        if not item:
            continue
        if not item.startswith("@"):
            item = "@" + item
        if item.count("@") == 1 and "." in item and " " not in item and item not in found:
            found.append(item)
    return found


def _emails(text: str) -> list[str]:
    found: list[str] = []
    for part in text.replace(";", ",").replace("\n", ",").split(","):
        item = part.strip().lower()
        if "@" not in item or " " in item or item in found:
            continue
        found.append(item)
    return found


def _undo_map(db: DB) -> dict[str, Any]:
    raw = db.setting(_UNDO) or ""
    if not raw:
        return {}
    try:
        blob = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return blob if isinstance(blob, dict) else {}


def _clean_ip(ip: str) -> str:
    text = (ip or "").strip().lower()
    if text.startswith("::ffff:"):
        return text.split(":")[-1]
    return text


def _today() -> str:
    import time
    return time.strftime("%Y-%m-%d")
