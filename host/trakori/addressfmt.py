"""Address-book field checks that stay on the laptop. No copier protocol lives here."""
from __future__ import annotations

import ipaddress
import re
import unicodedata

EMAIL_PATTERNS = ("initial_last", "first_dot_last", "initial_dot_last")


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
