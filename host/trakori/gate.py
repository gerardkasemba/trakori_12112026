"""Password gate for scans, the address book, and mail settings."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time

from .db import DB

COOKIE = "trakori_host"
SESSION_SECONDS = 12 * 60 * 60


def password_set(db: DB) -> bool:
    return bool(db.setting("host_lock_hash"))


def username(db: DB) -> str:
    return (db.setting("host_user") or "").strip()


def account_ready(db: DB) -> bool:
    return password_set(db) and bool(username(db))


def check_username(name: str) -> str:
    cleaned = " ".join(str(name or "").split())
    if len(cleaned) < 2 or len(cleaned) > 40:
        raise ValueError("Use a username of 2 to 40 characters.")
    return cleaned


def check_password(password: str) -> str:
    if len(password) < 8:
        raise ValueError("Use a password of at least 8 characters.")
    return password


def set_password(db: DB, password: str) -> None:
    check_password(password)
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 120000)
    db.set_setting("host_lock_salt", salt.hex())
    db.set_setting("host_lock_hash", digest.hex())
    db.set_setting("host_lock_secret", secrets.token_hex(32))


def issue_recovery(db: DB) -> str:
    """A code shown once. Only its hash is kept."""
    raw = secrets.token_hex(8).upper()
    code = "-".join(raw[i:i + 4] for i in range(0, 16, 4))
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", code.encode("utf-8"), salt, 120000)
    db.set_setting("host_recovery_salt", salt.hex())
    db.set_setting("host_recovery_hash", digest.hex())
    return code


def _recovery_key(code: str) -> str:
    return "".join(ch for ch in str(code or "").upper() if ch.isalnum())


def recovery_matches(db: DB, code: str) -> bool:
    salt_hex = db.setting("host_recovery_salt") or ""
    saved = db.setting("host_recovery_hash") or ""
    key = _recovery_key(code)
    if not salt_hex or not saved or len(key) < 8:
        return False
    try:
        salt = bytes.fromhex(salt_hex)
    except ValueError:
        return False
    digest = hashlib.pbkdf2_hmac("sha256", key.encode("utf-8"), salt, 120000).hex()
    grouped = "-".join(key[i:i + 4] for i in range(0, len(key), 4))
    issued = hashlib.pbkdf2_hmac("sha256", grouped.encode("utf-8"), salt, 120000).hex()
    return hmac.compare_digest(digest, saved) or hmac.compare_digest(issued, saved)


def create_account(db: DB, name: str, password: str) -> str:
    if password_set(db):
        raise ValueError("This office host already has a sign-in.")
    db.set_setting("host_user", check_username(name))
    set_password(db, password)
    return issue_recovery(db)


def rename_account(db: DB, password: str, name: str) -> None:
    if not password_matches(db, password):
        raise ValueError("That password does not match.")
    db.set_setting("host_user", check_username(name))


def change_password(db: DB, current: str, password: str) -> None:
    if not password_matches(db, current):
        raise ValueError("That password does not match.")
    set_password(db, password)


def replace_recovery(db: DB, password: str) -> str:
    if not password_matches(db, password):
        raise ValueError("That password does not match.")
    return issue_recovery(db)


def adopt_username(db: DB, name: str, password: str) -> str:
    """The host already has a password. Name the sign-in and make a recovery code."""
    if not password_matches(db, password):
        raise ValueError("That password does not match.")
    if username(db):
        raise ValueError("This sign-in already has a username.")
    db.set_setting("host_user", check_username(name))
    return issue_recovery(db)


def sign_in_matches(db: DB, name: str, password: str) -> bool:
    saved = username(db)
    if not saved or saved.casefold() != str(name or "").strip().casefold():
        return False
    return password_matches(db, password)


def reset_with_recovery(db: DB, name: str, code: str, password: str) -> str:
    saved = username(db)
    if not saved or saved.casefold() != str(name or "").strip().casefold() or not recovery_matches(db, code):
        raise ValueError("That username and recovery code do not match.")
    set_password(db, password)
    return issue_recovery(db)


def password_matches(db: DB, password: str) -> bool:
    salt_hex = db.setting("host_lock_salt") or ""
    saved = db.setting("host_lock_hash") or ""
    if not salt_hex or not saved:
        return False
    try:
        salt = bytes.fromhex(salt_hex)
    except ValueError:
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 120000).hex()
    return hmac.compare_digest(digest, saved)


def end_session(db: DB) -> None:
    """Forget every signed-in browser. A copied cookie stops working."""
    db.set_setting("host_lock_secret", secrets.token_hex(32))


def start_session(db: DB, now: float | None = None) -> str:
    """A signed session for one work day. Changing the password ends it."""
    secret = db.setting("host_lock_secret") or ""
    if not secret:
        secret = secrets.token_hex(32)
        db.set_setting("host_lock_secret", secret)
    expires = int((time.time() if now is None else now) + SESSION_SECONDS)
    mac = hmac.new(secret.encode("utf-8"), f"trakori-host|{expires}".encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{expires}.{mac}"


def allowed(cookies: dict[str, str], db: DB, now: float | None = None) -> bool:
    if not password_set(db):
        return False
    presented = cookies.get(COOKIE) or ""
    secret = db.setting("host_lock_secret") or ""
    if not presented or not secret or "." not in presented:
        return False
    expires_text, mac = presented.split(".", 1)
    if not expires_text.isdigit() or not mac:
        return False
    expires = int(expires_text)
    if expires < int(time.time() if now is None else now):
        return False
    expected = hmac.new(secret.encode("utf-8"), f"trakori-host|{expires}".encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(mac, expected)


def from_this_pc(peer: str, host_ip: str) -> bool:
    return peer in {"127.0.0.1", "::1", host_ip}


def admin_local_only(db: DB) -> bool:
    """The admin site opens on this PC unless that choice is turned off."""
    return (db.setting("admin_local_only", "1") or "1") != "0"


def set_admin_local_only(db: DB, enabled: bool) -> None:
    db.set_setting("admin_local_only", "1" if enabled else "0")


FAILS_BEFORE_LOCK = 5
LOCK_CAP_SECONDS = 15 * 60


def _delay_seconds(count: int) -> int:
    """No wait for the first four misses. The fifth waits 30 seconds, then longer."""
    if count < FAILS_BEFORE_LOCK:
        return 0
    return min(LOCK_CAP_SECONDS, 30 * (2 ** min(count - FAILS_BEFORE_LOCK, 5)))


def lock_remaining(db: DB, now: float | None = None) -> int:
    raw = db.setting("host_lock_until") or "0"
    try:
        until = float(raw)
    except ValueError:
        until = 0
    moment = time.time() if now is None else now
    remaining = int(until - moment + 0.999)
    return remaining if remaining > 0 else 0


def lock_message(db: DB, now: float | None = None) -> str:
    wait = lock_remaining(db, now)
    if wait <= 0:
        return ""
    return f"Too many tries. Wait {wait} seconds, then try again."


def note_failure(db: DB, now: float | None = None) -> int:
    try:
        count = int(db.setting("host_lock_failures") or "0")
    except ValueError:
        count = 0
    count += 1
    db.set_setting("host_lock_failures", str(count))
    delay = _delay_seconds(count)
    if delay:
        moment = time.time() if now is None else now
        db.set_setting("host_lock_until", str(moment + delay))
    return delay


def note_success(db: DB) -> None:
    db.set_setting("host_lock_failures", "0")
    db.set_setting("host_lock_until", "0")


def failure_message(db: DB, exc: ValueError) -> str:
    """Count a wrong password. A mismatched confirmation is not a guess."""
    text = str(exc)
    if "does not match" in text or "do not match" in text:
        note_failure(db)
        locked = lock_message(db)
        if locked:
            return locked
    return text
