"""SQLite store for the designated host. config.db holds printers and settings."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS printers (
    id TEXT PRIMARY KEY,
    brand TEXT NOT NULL,
    model TEXT NOT NULL,
    serial_number TEXT UNIQUE NOT NULL,
    mac_address TEXT UNIQUE NOT NULL,
    ip_address TEXT NOT NULL,
    port_number INTEGER DEFAULT 9100,
    driver_name TEXT NOT NULL,
    shared_name TEXT NOT NULL,
    finisher_capabilities TEXT,
    supplies TEXT,
    is_shared INTEGER DEFAULT 1,
    status TEXT DEFAULT 'ONLINE',
    queue_name TEXT,
    port_name TEXT,
    airprint INTEGER DEFAULT 1,
    last_error TEXT,
    reachable INTEGER DEFAULT 1,
    device_uuid TEXT NOT NULL DEFAULT '',
    snmp_community TEXT NOT NULL DEFAULT '',
    address_warning TEXT NOT NULL DEFAULT '',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS system_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    level TEXT NOT NULL DEFAULT 'info',
    message TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS address_book (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name TEXT NOT NULL,
    email TEXT NOT NULL,
    smb_folder_name TEXT NOT NULL UNIQUE,
    pin_code TEXT DEFAULT NULL,
    destination TEXT NOT NULL DEFAULT 'email',
    smb_host TEXT NOT NULL DEFAULT '',
    smb_path TEXT NOT NULL DEFAULT '',
    smb_username TEXT NOT NULL DEFAULT '',
    smb_password TEXT NOT NULL DEFAULT '',
    synced_to_copiers INTEGER DEFAULT 0,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS queue_profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    printer_id TEXT NOT NULL,
    share_name TEXT NOT NULL UNIQUE,
    color_mode TEXT NOT NULL DEFAULT 'color',
    sides TEXT NOT NULL DEFAULT 'two',
    paper TEXT NOT NULL DEFAULT 'letter',
    auth_mode TEXT NOT NULL DEFAULT 'none',
    auth_code TEXT NOT NULL DEFAULT '',
    devmode_blob BLOB,
    driver_data_json TEXT NOT NULL DEFAULT '',
    default_color_mode TEXT NOT NULL DEFAULT '',
    default_duplex TEXT NOT NULL DEFAULT '',
    paper_size TEXT NOT NULL DEFAULT '',
    devmode_hash TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS removed_copiers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    serial_number TEXT NOT NULL DEFAULT '',
    mac_address TEXT NOT NULL DEFAULT '',
    label TEXT NOT NULL DEFAULT '',
    removed_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS computers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    ip_address TEXT NOT NULL DEFAULT '',
    mac_address TEXT NOT NULL DEFAULT '',
    last_seen TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS groups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE
);
CREATE TABLE IF NOT EXISTS group_members (
    group_id INTEGER NOT NULL,
    computer_id INTEGER NOT NULL,
    PRIMARY KEY (group_id, computer_id)
);
CREATE TABLE IF NOT EXISTS driver_access (
    share_name TEXT NOT NULL,
    kind TEXT NOT NULL,
    target_id INTEGER NOT NULL,
    PRIMARY KEY (share_name, kind, target_id)
);
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    computer_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    last_seen TEXT NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS accounts_one_name ON accounts(computer_id, name COLLATE NOCASE);
CREATE TABLE IF NOT EXISTS ai_provider_config (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    mode TEXT NOT NULL,
    provider_name TEXT NOT NULL,
    base_url TEXT,
    encrypted_api_key BLOB,
    text_model TEXT NOT NULL,
    vision_model TEXT,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS ai_configuration_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_printer_id TEXT NOT NULL,
    target_share TEXT,
    user_prompt TEXT,
    has_screenshot INTEGER DEFAULT 0,
    resolved_features_json TEXT NOT NULL,
    warnings_json TEXT,
    applied INTEGER DEFAULT 0,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS scan_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    printer_id TEXT NOT NULL,
    recipient_name TEXT NOT NULL,
    delivery_method TEXT NOT NULL,
    file_path TEXT NOT NULL,
    file_size_bytes INTEGER,
    status TEXT NOT NULL,
    error_message TEXT DEFAULT NULL,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS monitor_samples (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    printer_id TEXT NOT NULL,
    ts REAL NOT NULL,
    toner_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS model_specs (
    brand TEXT NOT NULL,
    model TEXT NOT NULL,
    lifetime_pages INTEGER,
    monthly_pages INTEGER,
    parts_json TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (brand, model)
);
CREATE TABLE IF NOT EXISTS scan_outside (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    copier_ip TEXT NOT NULL,
    recipient TEXT NOT NULL,
    day TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS scan_mail (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    raw_path TEXT NOT NULL,
    recipients TEXT NOT NULL,
    names TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    next_try REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    error_message TEXT,
    log_id INTEGER,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
"""


# Passwords and the sign-in cookie key. Hashes stay as hashes.
SECRET_KEYS = frozenset({
    "smtp_password",
    "copier_smtp_password",
    "copier_admin_password",
    "scan_account_password",
    "scan_smtp_password",
    "resend_smtp_password",
    "host_lock_secret",
    "m365_secret",
    "gmail_secret",
    "gmail_refresh",
    "cloud_token",
})


def strong_serial(value: str) -> str:
    """A serial that belongs to one copier. Placeholders built from an address are not one."""
    text = str(value or "").strip()
    low = text.lower()
    if not text or low.startswith(("unknown-", "unread-", "uuid:", "pending-")):
        return ""
    return text


def strong_mac(value: str) -> str:
    text = str(value or "").strip().lower()
    if not text or text.startswith("pending-"):
        return ""
    return text


def _vague_model(model: str) -> bool:
    """A stand-in name. A later scan must not wipe a model the copier already sent."""
    return (model or "").strip().lower() in {"", "copier", "unknown printer", "unknown", "printer"}


class DB:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = str(path)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.executescript(SCHEMA)
        self._separate_computer_names()
        # Older rows pointed a group at a computer. A group now holds Windows accounts.
        self._conn.execute(
            "DELETE FROM group_members WHERE computer_id NOT IN (SELECT id FROM accounts)"
        )
        columns = {row[1] for row in self._conn.execute("PRAGMA table_info(printers)")}
        if "features" not in columns:
            self._conn.execute("ALTER TABLE printers ADD COLUMN features TEXT")
        if "reachable" not in columns:
            self._conn.execute("ALTER TABLE printers ADD COLUMN reachable INTEGER DEFAULT 1")
        for name, kind in (
            ("device_uuid", "TEXT NOT NULL DEFAULT ''"),
            ("snmp_community", "TEXT NOT NULL DEFAULT ''"),
            ("address_warning", "TEXT NOT NULL DEFAULT ''"),
            ("monitor", "TEXT NOT NULL DEFAULT ''"),
            ("in_service", "TEXT NOT NULL DEFAULT ''"),
            ("lease_end", "TEXT NOT NULL DEFAULT ''"),
            ("driver_file", "TEXT NOT NULL DEFAULT ''"),
            ("one_touch", "INTEGER NOT NULL DEFAULT 0"),
            ("one_touch_start_key", "TEXT NOT NULL DEFAULT ''"),
        ):
            if name not in columns:
                self._conn.execute(f"ALTER TABLE printers ADD COLUMN {name} {kind}")
        computers = {row[1] for row in self._conn.execute("PRAGMA table_info(computers)")}
        if "accounts_seen" not in computers:
            self._conn.execute("ALTER TABLE computers ADD COLUMN accounts_seen INTEGER DEFAULT 0")
        profiles = {row[1] for row in self._conn.execute("PRAGMA table_info(queue_profiles)")}
        for name, kind in (
            ("devmode_blob", "BLOB"),
            ("driver_data_json", "TEXT NOT NULL DEFAULT ''"),
            ("default_color_mode", "TEXT NOT NULL DEFAULT ''"),
            ("default_duplex", "TEXT NOT NULL DEFAULT ''"),
            ("paper_size", "TEXT NOT NULL DEFAULT ''"),
            ("devmode_hash", "TEXT NOT NULL DEFAULT ''"),
        ):
            if name not in profiles:
                self._conn.execute(f"ALTER TABLE queue_profiles ADD COLUMN {name} {kind}")
        book = {row[1] for row in self._conn.execute("PRAGMA table_info(address_book)")}
        for name, kind in (
            ("destination", "TEXT NOT NULL DEFAULT 'email'"),
            ("smb_host", "TEXT NOT NULL DEFAULT ''"),
            ("smb_path", "TEXT NOT NULL DEFAULT ''"),
            ("smb_username", "TEXT NOT NULL DEFAULT ''"),
            ("smb_password", "TEXT NOT NULL DEFAULT ''"),
            ("one_touch", "INTEGER NOT NULL DEFAULT 0"),
        ):
            if name not in book:
                self._conn.execute(f"ALTER TABLE address_book ADD COLUMN {name} {kind}")
        mail = {row[1] for row in self._conn.execute("PRAGMA table_info(scan_mail)")}
        for name, kind in (
            ("cloud_id", "TEXT NOT NULL DEFAULT ''"),
            ("mail_event", "TEXT NOT NULL DEFAULT ''"),
        ):
            if name not in mail:
                self._conn.execute(f"ALTER TABLE scan_mail ADD COLUMN {name} {kind}")
        self._seal_secrets()

    def _seal_secrets(self) -> None:
        """Encrypt passwords that were saved as readable text. Leave hashes alone."""
        from .secretsbox import PREFIX, SecretError, is_sealed, open_text, reseal_key, seal_text
        changed = False
        for key, value in self._conn.execute("SELECT key, value FROM system_settings"):
            if key not in SECRET_KEYS or not value:
                continue
            text = str(value)
            if text.startswith(PREFIX):
                continue
            try:
                plain = open_text(text) if is_sealed(text) else text
                sealed = seal_text(plain)
            except SecretError:
                continue
            if sealed == text:
                continue
            self._conn.execute("UPDATE system_settings SET value=? WHERE key=?", (sealed, key))
            changed = True
        try:
            row = self._conn.execute(
                "SELECT encrypted_api_key FROM ai_provider_config WHERE id=1"
            ).fetchone()
        except sqlite3.OperationalError:
            row = None
        if row and row[0]:
            try:
                fresh = reseal_key(bytes(row[0]))
            except SecretError:
                fresh = bytes(row[0])
            if fresh != bytes(row[0]):
                self._conn.execute(
                    "UPDATE ai_provider_config SET encrypted_api_key=? WHERE id=1", (fresh,),
                )
                changed = True
        for row_id, secret in self._conn.execute("SELECT id, smb_password FROM address_book"):
            if not secret or is_sealed(str(secret)):
                continue
            try:
                sealed = seal_text(str(secret))
            except SecretError:
                continue
            if sealed == secret:
                continue
            self._conn.execute("UPDATE address_book SET smb_password=? WHERE id=?", (sealed, row_id))
            changed = True
        if changed:
            self._conn.execute("VACUUM")

    def _separate_computer_names(self) -> None:
        """Two PCs can share a Windows name. The address is what tells them apart."""
        row = self._conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='computers'"
        ).fetchone()
        statement = str(row[0] if row else "")
        if "UNIQUE" not in statement.upper():
            return
        self._conn.executescript(
            """
            CREATE TABLE computers_next (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                ip_address TEXT NOT NULL DEFAULT '',
                mac_address TEXT NOT NULL DEFAULT '',
                last_seen TEXT NOT NULL DEFAULT ''
            );
            INSERT INTO computers_next (id, name, ip_address, mac_address, last_seen)
                SELECT id, name, ip_address, mac_address, last_seen FROM computers;
            DROP TABLE computers;
            ALTER TABLE computers_next RENAME TO computers;
            """
        )

    def close(self) -> None:
        self._conn.close()

    def q(self, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, args).fetchall()]

    def one(self, sql: str, args: tuple = ()) -> dict[str, Any] | None:
        rows = self.q(sql, args)
        return rows[0] if rows else None

    def x(self, sql: str, args: tuple = ()) -> int:
        with self._lock:
            cur = self._conn.execute(sql, args)
            return cur.lastrowid or cur.rowcount

    def setting(self, key: str, default: str | None = None) -> str | None:
        row = self.one("SELECT value FROM system_settings WHERE key=?", (key,))
        if not row:
            return default
        value = str(row["value"])
        if key not in SECRET_KEYS:
            return value
        from .secretsbox import open_text
        return open_text(value)

    def set_setting(self, key: str, value: str) -> None:
        stored = value
        if key in SECRET_KEYS and value:
            from .secretsbox import seal_text
            stored = seal_text(value)
        self.x("INSERT INTO system_settings(key,value) VALUES(?,?) "
               "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, stored))

    def groups_enabled(self) -> bool:
        """Groups limit who receives a driver only after they are turned on."""
        return self.setting("groups_enabled", "0") == "1"

    def set_groups_enabled(self, enabled: bool) -> None:
        self.set_setting("groups_enabled", "1" if enabled else "0")

    def log(self, message: str, level: str = "info") -> None:
        self.x("INSERT INTO events(ts,level,message) VALUES(?,?,?)", (time.time(), level, message))
        self.x("DELETE FROM events WHERE id NOT IN (SELECT id FROM events ORDER BY id DESC LIMIT 2000)")

    def event_count(self) -> int:
        row = self.one("SELECT COUNT(*) AS n FROM events")
        return int(row["n"]) if row else 0

    def events(self, limit: int = 40, offset: int = 0) -> list[dict[str, Any]]:
        return self.q("SELECT * FROM events ORDER BY id DESC LIMIT ? OFFSET ?", (limit, max(0, offset)))

    def printers(self) -> list[dict[str, Any]]:
        rows = self.q("SELECT * FROM printers ORDER BY brand, model")
        for row in rows:
            row["finisher_capabilities"] = _json(row.get("finisher_capabilities"))
            row["supplies"] = _json(row.get("supplies"))
            row["features"] = _json(row.get("features")) if row.get("features") else {}
            row["monitor"] = _json(row.get("monitor")) if row.get("monitor") else {}
        return rows

    def printer(self, pid: str) -> dict[str, Any] | None:
        return next((p for p in self.printers() if p["id"] == pid), None)

    def printer_by_share(self, share: str) -> dict[str, Any] | None:
        printer = next((p for p in self.printers() if p["shared_name"] == share or p["id"] == share), None)
        profile = self.one("SELECT * FROM queue_profiles WHERE share_name=?", (share,))
        if printer is None and profile:
            parent = self.printer(str(profile["printer_id"]))
            printer = dict(parent) if parent else None
            if printer:
                printer["shared_name"] = share
                printer["queue_name"] = share
        if printer and profile:
            printer = dict(printer)
            printer["shared_name"] = share
            printer["default_color_mode"] = str(profile.get("default_color_mode") or "")
            printer["default_duplex"] = str(profile.get("default_duplex") or "")
            printer["paper_size"] = str(profile.get("paper_size") or "")
        return printer

    def find_existing_printer(self, row: dict[str, Any]) -> str | None:
        """The copier already on this host, matched by UUID, then a real serial, then a real MAC."""
        uuid = str(row.get("device_uuid") or "").strip().lower()
        if uuid:
            existing = self.one("SELECT id FROM printers WHERE device_uuid=? AND device_uuid<>''", (uuid,))
            if existing:
                return str(existing["id"])
        serial = strong_serial(str(row.get("serial_number") or ""))
        if serial:
            existing = self.one("SELECT id FROM printers WHERE serial_number=?", (serial,))
            if existing:
                return str(existing["id"])
        mac = strong_mac(str(row.get("mac_address") or ""))
        if mac:
            existing = self.one("SELECT id FROM printers WHERE mac_address=?", (mac,))
            if existing:
                return str(existing["id"])
        return None

    def upsert_printer(self, row: dict[str, Any]) -> str:
        """Insert or refresh a copier. Identity is serial, then MAC, then the current IP."""
        if self.is_removed(str(row.get("serial_number") or ""), str(row.get("mac_address") or "")):
            return str(row.get("id") or "")
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        finishers = json.dumps(row.get("finisher_capabilities") or [])
        supplies = json.dumps(row.get("supplies") or {})
        features = json.dumps(row.get("features") or {})
        existing_id = self.find_existing_printer(row)
        if existing_id:
            pid = existing_id
            current = self.one("SELECT * FROM printers WHERE id=?", (pid,))
            row = dict(row)
            if current and _vague_model(str(row.get("model") or "")) and not _vague_model(str(current.get("model") or "")):
                row["brand"] = current["brand"]
                row["model"] = current["model"]
                row["driver_name"] = current["driver_name"] or row["driver_name"]
            if current and not strong_serial(str(row.get("serial_number") or "")) and strong_serial(str(current.get("serial_number") or "")):
                row["serial_number"] = current["serial_number"]
            if current and not strong_mac(str(row.get("mac_address") or "")) and strong_mac(str(current.get("mac_address") or "")):
                row["mac_address"] = current["mac_address"]
            if current and not str(row.get("device_uuid") or "").strip():
                row["device_uuid"] = current.get("device_uuid") or ""
            if current and not str(row.get("snmp_community") or "").strip():
                row["snmp_community"] = current.get("snmp_community") or ""
            self.x(
                "UPDATE printers SET brand=?, model=?, serial_number=?, mac_address=?, ip_address=?, "
                "port_number=?, driver_name=CASE WHEN status IN ('ONLINE','PROVISIONED') AND driver_name<>'' "
                "THEN driver_name ELSE ? END, finisher_capabilities=?, supplies=?, features=?, device_uuid=?, "
                "snmp_community=?, status=CASE WHEN status IN ('ONLINE','PROVISIONED') THEN status ELSE ? END, "
                "updated_at=? WHERE id=?",
                (row["brand"], row["model"], row["serial_number"], row["mac_address"], row["ip_address"],
                 row.get("port_number") or 9100, row["driver_name"], finishers, supplies, features,
                 str(row.get("device_uuid") or ""), str(row.get("snmp_community") or ""),
                 row.get("status") or "DISCOVERED", now, pid),
            )
            if isinstance(row.get("monitor"), dict):
                self.save_monitor(pid, row["monitor"])
            return pid
        pid = row["id"]
        self.x(
            "INSERT INTO printers(id,brand,model,serial_number,mac_address,ip_address,port_number,"
            "driver_name,shared_name,finisher_capabilities,supplies,features,is_shared,status,airprint,"
            "device_uuid,snmp_community,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (pid, row["brand"], row["model"], row["serial_number"], row["mac_address"], row["ip_address"],
             row.get("port_number") or 9100, row["driver_name"], row["shared_name"], finishers, supplies, features,
             1, row.get("status") or "DISCOVERED", 1 if row.get("airprint", True) else 0,
             str(row.get("device_uuid") or ""), str(row.get("snmp_community") or ""), now, now),
        )
        if isinstance(row.get("monitor"), dict):
            self.save_monitor(pid, row["monitor"])
        return pid

    def set_driver_file(self, pid: str, folder: str) -> None:
        """Remember a driver uploaded for this copier. Empty uses the TraKoRi driver."""
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        self.x("UPDATE printers SET driver_file=?, updated_at=? WHERE id=?", (folder, now, pid))

    def rename_identity(self, pid: str, brand: str, model: str, driver_name: str) -> None:
        """Correct a copier that was saved under the wrong brand. The share name stays."""
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        self.x(
            "UPDATE printers SET brand=?, model=?, driver_name=CASE WHEN status IN ('ONLINE','PROVISIONED') "
            "AND driver_name<>'' THEN driver_name ELSE ? END, updated_at=? WHERE id=?",
            (brand, model, driver_name, now, pid),
        )

    def is_removed(self, serial: str, mac: str) -> bool:
        if strong_serial(serial) and self.one("SELECT id FROM removed_copiers WHERE serial_number=?", (strong_serial(serial),)):
            return True
        kept = strong_mac(mac)
        return bool(kept and self.one("SELECT id FROM removed_copiers WHERE mac_address=? AND mac_address<>''", (kept,)))

    def removed_copiers(self) -> list[dict[str, Any]]:
        return self.q("SELECT * FROM removed_copiers ORDER BY label")

    def remember_removed(self, serial: str, mac: str, label: str) -> None:
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        if serial:
            self.x("DELETE FROM removed_copiers WHERE serial_number=?", (serial,))
        elif mac:
            self.x("DELETE FROM removed_copiers WHERE mac_address=?", (mac,))
        self.x(
            "INSERT INTO removed_copiers(serial_number,mac_address,label,removed_at) VALUES(?,?,?,?)",
            (serial, mac, label, now),
        )

    def forget_removed_match(self, serial: str, mac: str) -> None:
        """A scan found this copier again, so it is no longer hidden."""
        serial = strong_serial(serial)
        mac = strong_mac(mac)
        if serial:
            self.x("DELETE FROM removed_copiers WHERE serial_number=?", (serial,))
        if mac:
            self.x("DELETE FROM removed_copiers WHERE mac_address=?", (mac,))

    def forget_removed(self, row_id: int) -> dict[str, Any] | None:
        row = self.one("SELECT * FROM removed_copiers WHERE id=?", (row_id,))
        if row:
            self.x("DELETE FROM removed_copiers WHERE id=?", (row_id,))
        return row

    def delete_queue_profile(self, profile_id: int) -> None:
        self.x("DELETE FROM queue_profiles WHERE id=?", (profile_id,))

    def delete_printer(self, pid: str) -> None:
        self.x("DELETE FROM queue_profiles WHERE printer_id=?", (pid,))
        self.x("DELETE FROM printers WHERE id=?", (pid,))

    def queue_profiles(self, printer_id: str) -> list[dict[str, Any]]:
        return self.q("SELECT * FROM queue_profiles WHERE printer_id=? ORDER BY share_name", (printer_id,))

    def queue_profile(self, profile_id: int) -> dict[str, Any] | None:
        return self.one("SELECT * FROM queue_profiles WHERE id=?", (profile_id,))

    def queue_profile_by_share(self, share: str) -> dict[str, Any] | None:
        return self.one("SELECT * FROM queue_profiles WHERE share_name=?", (share,))

    def save_golden(self, printer_id: str, share_name: str, *, blob: bytes, driver_data_json: str,
                    color_mode: str, duplex: str, paper: str, profile_id: int | None = None) -> int:
        import hashlib
        digest = hashlib.sha256(blob).hexdigest()
        legacy_color = "mono" if color_mode == "MONOCHROME" else "color"
        legacy_sides = "one" if duplex == "SIMPLEX" else "two"
        legacy_paper = {"LETTER": "letter", "LEGAL": "legal", "A4": "a4"}.get(paper, "letter")
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        if profile_id:
            self.x(
                "UPDATE queue_profiles SET share_name=?, color_mode=?, sides=?, paper=?, devmode_blob=?, "
                "driver_data_json=?, default_color_mode=?, default_duplex=?, paper_size=?, devmode_hash=?, "
                "updated_at=? WHERE id=? AND printer_id=?",
                (share_name, legacy_color, legacy_sides, legacy_paper, blob, driver_data_json, color_mode,
                 duplex, paper, digest, now, profile_id, printer_id),
            )
            return profile_id
        return self.x(
            "INSERT INTO queue_profiles(printer_id,share_name,color_mode,sides,paper,devmode_blob,"
            "driver_data_json,default_color_mode,default_duplex,paper_size,devmode_hash,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (printer_id, share_name, legacy_color, legacy_sides, legacy_paper, blob, driver_data_json,
             color_mode, duplex, paper, digest, now),
        )

    def share_taken(self, name: str, *, except_printer: str | None = None, except_profile: int | None = None) -> bool:
        owner = self.one("SELECT id FROM printers WHERE shared_name=?", (name,))
        if owner and owner["id"] != except_printer:
            return True
        row = self.one("SELECT id FROM queue_profiles WHERE share_name=?", (name,))
        return bool(row and row["id"] != except_profile)

    def save_queue_profile(self, printer_id: str, share_name: str, *, color_mode: str, sides: str,
                           paper: str, auth_mode: str, auth_code: str, profile_id: int | None = None) -> int:
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        if profile_id:
            self.x(
                "UPDATE queue_profiles SET share_name=?, color_mode=?, sides=?, paper=?, auth_mode=?, "
                "auth_code=?, updated_at=? WHERE id=? AND printer_id=?",
                (share_name, color_mode, sides, paper, auth_mode, auth_code, now, profile_id, printer_id),
            )
            return profile_id
        return self.x(
            "INSERT INTO queue_profiles(printer_id,share_name,color_mode,sides,paper,auth_mode,auth_code,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (printer_id, share_name, color_mode, sides, paper, auth_mode, auth_code, now),
        )

    def set_share_name(self, pid: str, name: str) -> None:
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        self.x(
            "UPDATE printers SET shared_name=?, queue_name=?, updated_at=? WHERE id=?",
            (name, name, now, pid),
        )

    def mark_provisioned(self, pid: str, *, queue_name: str, port_name: str, driver_name: str,
                         shared_name: str, error: str = "") -> None:
        status = "ONLINE" if not error else "ERROR"
        self.x(
            "UPDATE printers SET queue_name=?, port_name=?, driver_name=?, shared_name=?, is_shared=1, "
            "status=?, last_error=?, updated_at=? WHERE id=?",
            (queue_name, port_name, driver_name, shared_name, status, error,
             time.strftime("%Y-%m-%d %H:%M:%S"), pid),
        )

    def _open_contact(self, row: dict[str, Any] | None) -> dict[str, Any] | None:
        if not row:
            return None
        from .secretsbox import open_text
        item = dict(row)
        item["smb_password"] = open_text(str(item.get("smb_password") or ""))
        return item

    def contacts(self) -> list[dict[str, Any]]:
        return [self._open_contact(row) or row for row in self.q("SELECT * FROM address_book ORDER BY full_name")]

    def contact(self, contact_id: int) -> dict[str, Any] | None:
        return self._open_contact(self.one("SELECT * FROM address_book WHERE id=?", (contact_id,)))

    def contact_by_email(self, email: str) -> dict[str, Any] | None:
        if "@" not in (email or ""):
            return None
        return self._open_contact(self.one("SELECT * FROM address_book WHERE lower(email)=lower(?)", (email.strip(),)))

    def contacts_named(self, name: str) -> list[dict[str, Any]]:
        clean = " ".join(str(name or "").split())
        if not clean:
            return []
        return [self._open_contact(row) or row for row in self.q(
            "SELECT * FROM address_book WHERE lower(full_name)=lower(?)", (clean,),
        )]

    def contact_by_folder(self, folder: str) -> dict[str, Any] | None:
        return self._open_contact(self.one("SELECT * FROM address_book WHERE smb_folder_name=?", (folder,)))

    def add_contact(self, full_name: str, email: str, folder: str, pin_code: str | None,
                    destination: str = "email", smb_host: str = "", smb_path: str = "",
                    smb_username: str = "", smb_password: str = "", one_touch: int = 0) -> int:
        from .secretsbox import seal_text
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        return self.x(
            "INSERT INTO address_book(full_name,email,smb_folder_name,pin_code,destination,"
            "smb_host,smb_path,smb_username,smb_password,one_touch,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (full_name.strip(), email.strip(), folder, pin_code or None, destination or "email",
             smb_host, smb_path, smb_username, seal_text(smb_password), 1 if one_touch else 0, now, now),
        )

    def update_contact(self, contact_id: int, full_name: str, email: str, pin_code: str | None, *,
                       destination: str, smb_host: str, smb_path: str, smb_username: str,
                       smb_password: str, one_touch: int | None = None) -> None:
        from .secretsbox import seal_text
        if one_touch is None:
            current = self.contact(contact_id) or {}
            one_touch = 1 if current.get("one_touch") else 0
        self.x(
            "UPDATE address_book SET full_name=?, email=?, pin_code=?, destination=?, smb_host=?, "
            "smb_path=?, smb_username=?, smb_password=?, one_touch=?, updated_at=? WHERE id=?",
            (full_name.strip(), email.strip(), pin_code or None, destination, smb_host, smb_path,
             smb_username, seal_text(smb_password), 1 if one_touch else 0,
             time.strftime("%Y-%m-%d %H:%M:%S"), contact_id),
        )

    def delete_contact(self, contact_id: int) -> None:
        self.x("DELETE FROM address_book WHERE id=?", (contact_id,))

    def mark_contacts_synced(self, ok: bool) -> None:
        self.x("UPDATE address_book SET synced_to_copiers=?, updated_at=?",
               (1 if ok else 0, time.strftime("%Y-%m-%d %H:%M:%S")))

    def add_scan_log(self, *, printer_id: str, recipient_name: str, delivery_method: str,
                     file_path: str, file_size_bytes: int, status: str, error_message: str = "") -> int:
        return self.x(
            "INSERT INTO scan_logs(printer_id,recipient_name,delivery_method,file_path,file_size_bytes,status,error_message) "
            "VALUES(?,?,?,?,?,?,?)",
            (printer_id, recipient_name, delivery_method, file_path, file_size_bytes, status, error_message or None),
        )

    def queue_scan_mail(self, *, raw_path: str, recipients: str, names: str, log_id: int) -> int:
        return self.x(
            "INSERT INTO scan_mail(raw_path,recipients,names,status,log_id) VALUES(?,?,?,'QUEUED',?)",
            (raw_path, recipients, names, log_id),
        )

    def due_scan_mail(self, now: float) -> list[dict[str, Any]]:
        self.x("UPDATE scan_mail SET status='QUEUED' WHERE status='SENDING'")
        return self.q(
            "SELECT * FROM scan_mail WHERE status!='SUCCESS' AND next_try<=? ORDER BY id",
            (now,),
        )

    def failed_scan_mail(self) -> list[dict[str, Any]]:
        return self.q(
            "SELECT names, attempts, error_message FROM scan_mail WHERE status='FAILED' ORDER BY id DESC LIMIT 20"
        )

    def retry_failed_scan_mail(self) -> int:
        rows = self.q("SELECT id, log_id FROM scan_mail WHERE status='FAILED'")
        if not rows:
            return 0
        ids = [int(row["id"]) for row in rows]
        marks = ",".join("?" for _ in ids)
        self.x(f"UPDATE scan_mail SET status='QUEUED', next_try=0, error_message=NULL WHERE id IN ({marks})", tuple(ids))
        logs = [int(row["log_id"]) for row in rows if row.get("log_id")]
        if logs:
            marks = ",".join("?" for _ in logs)
            self.x(
                f"UPDATE scan_logs SET status='QUEUED', error_message=NULL WHERE id IN ({marks})",
                tuple(logs),
            )
        return len(rows)

    def scan_logs(self, limit: int = 40) -> list[dict[str, Any]]:
        return self.q("SELECT * FROM scan_logs ORDER BY id DESC LIMIT ?", (limit,))

    def scan_logged(self, file_path: str) -> bool:
        wanted = str(file_path or "").replace("/", "\\").lower()
        if not wanted:
            return False
        for row in self.q("SELECT file_path FROM scan_logs"):
            if str(row.get("file_path") or "").replace("/", "\\").lower() == wanted:
                return True
        return False

    def scan_mail_rows(self, limit: int = 400) -> list[dict[str, Any]]:
        return self.q("SELECT * FROM scan_mail ORDER BY id DESC LIMIT ?", (limit,))

    def remember_scan_mail_cloud(self, mail_id: int, cloud_id: str, mail_event: str = "") -> None:
        self.x(
            "UPDATE scan_mail SET cloud_id=?, mail_event=? WHERE id=?",
            (cloud_id, mail_event, mail_id),
        )

    def remember_scan_mail_event(self, mail_id: int, mail_event: str, cloud_id: str = "") -> None:
        if cloud_id:
            self.x(
                "UPDATE scan_mail SET mail_event=?, cloud_id=? WHERE id=?",
                (mail_event, cloud_id, mail_id),
            )
            return
        self.x("UPDATE scan_mail SET mail_event=? WHERE id=?", (mail_event, mail_id))

    def save_monitor(self, pid: str, view: dict[str, Any]) -> None:
        self.x("UPDATE printers SET monitor=? WHERE id=?", (json.dumps(view, separators=(",", ":")), pid))

    def scan_logs_for(self, printer_id: str) -> list[dict[str, Any]]:
        return self.q(
            "SELECT recipient_name, delivery_method, status, created_at FROM scan_logs "
            "WHERE printer_id=? OR printer_id='' ORDER BY id DESC LIMIT 200",
            (printer_id,),
        )

    def scan_mail_for(self, printer_id: str) -> list[dict[str, Any]]:
        return self.q(
            "SELECT scan_mail.status, scan_mail.created_at FROM scan_mail "
            "JOIN scan_logs ON scan_logs.id = scan_mail.log_id "
            "WHERE scan_logs.printer_id=? OR scan_logs.printer_id='' "
            "ORDER BY scan_mail.id DESC LIMIT 200",
            (printer_id,),
        )

    def set_features(self, pid: str, features: dict[str, Any]) -> None:
        self.x("UPDATE printers SET features=? WHERE id=?", (json.dumps(features), pid))

    def toner_samples(self, printer_id: str) -> list[dict[str, Any]]:
        rows = self.q(
            "SELECT ts, toner_json FROM monitor_samples WHERE printer_id=? ORDER BY id DESC LIMIT 120",
            (printer_id,),
        )
        found = []
        for row in rows:
            try:
                toner = json.loads(row.get("toner_json") or "{}")
            except json.JSONDecodeError:
                toner = {}
            if isinstance(toner, dict):
                found.append({"ts": row["ts"], "toner": toner})
        return found

    def add_toner_sample(self, printer_id: str, ts: float, toner: dict[str, int]) -> None:
        """One reading per calendar day. A later read the same day replaces it."""
        day = time.strftime("%Y-%m-%d", time.localtime(ts))
        payload = json.dumps(toner, separators=(",", ":"))
        recent = self.q(
            "SELECT id, ts FROM monitor_samples WHERE printer_id=? ORDER BY id DESC LIMIT 14",
            (printer_id,),
        )
        for row in recent:
            if time.strftime("%Y-%m-%d", time.localtime(float(row["ts"]))) == day:
                self.x("UPDATE monitor_samples SET ts=?, toner_json=? WHERE id=?", (ts, payload, row["id"]))
                return
        self.x(
            "INSERT INTO monitor_samples(printer_id, ts, toner_json) VALUES(?,?,?)",
            (printer_id, ts, payload),
        )
        self.x(
            "DELETE FROM monitor_samples WHERE printer_id=? AND id NOT IN "
            "(SELECT id FROM monitor_samples WHERE printer_id=? ORDER BY id DESC LIMIT 120)",
            (printer_id, printer_id),
        )

    def model_spec(self, brand: str, model: str) -> dict[str, Any]:
        from .predict import blank_spec

        found = blank_spec()
        row = self.one("SELECT * FROM model_specs WHERE brand=? AND model=?", (brand, model))
        if not row:
            return found
        found["lifetime_pages"] = row["lifetime_pages"]
        found["monthly_pages"] = row["monthly_pages"]
        try:
            parts = json.loads(row["parts_json"] or "{}")
        except json.JSONDecodeError:
            parts = {}
        if isinstance(parts, dict):
            for key, value in parts.items():
                if key in found and isinstance(value, int) and value > 0:
                    found[key] = value
        return found

    def save_model_spec(self, brand: str, model: str, spec: dict[str, Any]) -> None:
        parts = {
            key: value for key, value in spec.items()
            if key not in {"lifetime_pages", "monthly_pages"} and isinstance(value, int) and value > 0
        }
        self.x(
            "INSERT INTO model_specs(brand, model, lifetime_pages, monthly_pages, parts_json) VALUES(?,?,?,?,?) "
            "ON CONFLICT(brand, model) DO UPDATE SET lifetime_pages=excluded.lifetime_pages, "
            "monthly_pages=excluded.monthly_pages, parts_json=excluded.parts_json",
            (
                brand,
                model,
                spec.get("lifetime_pages"),
                spec.get("monthly_pages"),
                json.dumps(parts, separators=(",", ":")),
            ),
        )

    def set_copier_dates(self, pid: str, in_service: str, lease_end: str) -> None:
        self.x("UPDATE printers SET in_service=?, lease_end=? WHERE id=?", (in_service, lease_end, pid))

    def set_reachable(self, pid: str, reachable: bool) -> None:
        self.x("UPDATE printers SET reachable=? WHERE id=?", (1 if reachable else 0, pid))

    def update_ip(self, pid: str, ip: str, port_name: str) -> None:
        self.x(
            "UPDATE printers SET ip_address=?, port_name=?, address_warning='', updated_at=? WHERE id=?",
            (ip, port_name, time.strftime("%Y-%m-%d %H:%M:%S"), pid),
        )

    def set_address_warning(self, pid: str, warning: str) -> None:
        self.x("UPDATE printers SET address_warning=? WHERE id=?", (warning, pid))

    def set_one_touch(self, pid: str, enabled: bool) -> None:
        """Kept for older saves. The address book chooses One Touch when it sends."""
        self.x("UPDATE printers SET one_touch=? WHERE id=?", (1 if enabled else 0, pid))

    def set_one_touch_start(self, pid: str, key: str) -> None:
        """The first empty One Touch key this copier should fill from."""
        self.x("UPDATE printers SET one_touch_start_key=? WHERE id=?", (str(key or "").strip(), pid))

    def remember_scan(self, pid: str, community: str = "", device_uuid: str = "") -> None:
        """Keep the SNMP password and UUID a later scan learned, without touching the address."""
        if str(community or "").strip():
            self.x("UPDATE printers SET snmp_community=? WHERE id=?", (str(community).strip(), pid))
        if str(device_uuid or "").strip():
            self.x(
                "UPDATE printers SET device_uuid=? WHERE id=? AND device_uuid=''",
                (str(device_uuid).strip().lower(), pid),
            )

    def computers(self) -> list[dict[str, Any]]:
        return self.q("SELECT * FROM computers ORDER BY name")

    def computer(self, computer_id: int) -> dict[str, Any] | None:
        return self.one("SELECT * FROM computers WHERE id=?", (computer_id,))

    def computers_named(self, name: str) -> list[dict[str, Any]]:
        clean = _computer_label(name)
        if not clean:
            return []
        return self.q("SELECT * FROM computers WHERE name=? COLLATE NOCASE ORDER BY id", (clean,))

    def computer_by_name(self, name: str) -> dict[str, Any] | None:
        rows = self.computers_named(name)
        return rows[0] if len(rows) == 1 else None

    def computer_by_ip(self, ip: str) -> dict[str, Any] | None:
        if not ip:
            return None
        return self.one("SELECT * FROM computers WHERE ip_address=? ORDER BY id DESC", (ip,))

    def remember_computer(self, name: str, ip: str = "", mac: str = "", adopt_address: bool = False) -> int:
        clean = _computer_label(name, ip)
        if not clean:
            return 0
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        mac = str(mac or "").lower()
        address = str(ip or "").strip()
        row = None
        if mac:
            row = self.one(
                "SELECT * FROM computers WHERE mac_address=? AND mac_address<>'' ORDER BY id DESC",
                (mac,),
            )
        if row is None and address:
            row = self.computer_by_ip(address)
        if row is None:
            same = self.computers_named(clean)
            if address:
                open_rows = [item for item in same if not item["ip_address"] or item["ip_address"] == address]
                if len(open_rows) == 1 and not any(
                    item["ip_address"] and item["ip_address"] != address for item in same
                ):
                    row = open_rows[0]
            elif len(same) == 1:
                row = same[0]
        if row is None and adopt_address:
            same = self.computers_named(clean)
            if same:
                row = max(same, key=lambda item: (str(item.get("last_seen") or ""), int(item["id"])))
        if row:
            self.x(
                "UPDATE computers SET name=?, ip_address=?, "
                "mac_address=CASE WHEN ?<>'' THEN ? ELSE mac_address END, last_seen=? WHERE id=?",
                (clean, address or row["ip_address"], mac, mac, now, row["id"]),
            )
            kept = int(row["id"])
        else:
            kept = self.x(
                "INSERT INTO computers(name,ip_address,mac_address,last_seen) VALUES(?,?,?,?)",
                (clean, address, mac, now),
            )
        if address:
            self.x("UPDATE computers SET ip_address='' WHERE ip_address=? AND id<>?", (address, kept))
        if adopt_address and kept:
            self._fold_same_computer(kept, clean)
        return kept

    def _fold_same_computer(self, keep_id: int, name: str) -> None:
        """This office PC keeps one user list when its address changes."""
        for other in self.computers_named(name):
            other_id = int(other["id"])
            if other_id == keep_id:
                continue
            kept_row = self.computer(keep_id)
            if kept_row and not kept_row.get("mac_address") and other.get("mac_address"):
                self.x("UPDATE computers SET mac_address=? WHERE id=?", (other["mac_address"], keep_id))
            for account in self.accounts_for(other_id):
                kept_account = self.account_on(keep_id, str(account["name"]))
                if kept_account:
                    self.x(
                        "INSERT OR IGNORE INTO group_members(group_id, computer_id) "
                        "SELECT group_id, ? FROM group_members WHERE computer_id=?",
                        (int(kept_account["id"]), int(account["id"])),
                    )
                    self.delete_account(int(account["id"]))
                else:
                    self.x(
                        "UPDATE accounts SET computer_id=? WHERE id=?",
                        (keep_id, int(account["id"])),
                    )
            self.x(
                "INSERT OR IGNORE INTO driver_access(share_name, kind, target_id) "
                "SELECT share_name, kind, ? FROM driver_access WHERE kind='computer' AND target_id=?",
                (keep_id, other_id),
            )
            self.x("DELETE FROM driver_access WHERE kind='computer' AND target_id=?", (other_id,))
            self.x("DELETE FROM computers WHERE id=?", (other_id,))

    def mark_accounts_seen(self, computer_id: int) -> None:
        if computer_id:
            self.x("UPDATE computers SET accounts_seen=1 WHERE id=?", (computer_id,))

    def claim_computer(self, name: str, ip: str) -> str:
        """Who this request is. A name that belongs to another address is refused."""
        address = str(ip or "").strip()
        if address in {"127.0.0.1", "::1", "localhost", "testclient", ""}:
            clean = _computer_label(name)
            if not clean:
                return ""
            self.remember_computer(clean, "")
            return clean
        known = self.computer_by_ip(address)
        if known:
            self.remember_computer(str(known["name"]), address, str(known.get("mac_address") or ""))
            return str(known["name"])
        clean = _computer_label(name, address)
        if not clean:
            return ""
        owners = [
            row for row in self.computers_named(clean)
            if row["ip_address"] and row["ip_address"] != address
        ]
        if owners:
            self.remember_computer(address, address)
            return address
        self.remember_computer(clean, address)
        return clean

    def delete_computer(self, computer_id: int) -> None:
        for row in self.accounts_for(computer_id):
            self.delete_account(int(row["id"]))
        self.x("DELETE FROM driver_access WHERE kind='computer' AND target_id=?", (computer_id,))
        self.x("DELETE FROM computers WHERE id=?", (computer_id,))

    def accounts(self) -> list[dict[str, Any]]:
        return self.q(
            "SELECT accounts.*, computers.name AS computer_name, computers.ip_address "
            "FROM accounts JOIN computers ON computers.id = accounts.computer_id "
            "ORDER BY computers.name, accounts.name"
        )

    def accounts_for(self, computer_id: int) -> list[dict[str, Any]]:
        return self.q(
            "SELECT * FROM accounts WHERE computer_id=? ORDER BY name COLLATE NOCASE",
            (computer_id,),
        )

    def account(self, account_id: int) -> dict[str, Any] | None:
        return self.one(
            "SELECT accounts.*, computers.name AS computer_name, computers.ip_address "
            "FROM accounts JOIN computers ON computers.id = accounts.computer_id WHERE accounts.id=?",
            (account_id,),
        )

    def account_on(self, computer_id: int, name: str) -> dict[str, Any] | None:
        clean = " ".join(str(name or "").split())
        if not clean:
            return None
        return self.one(
            "SELECT * FROM accounts WHERE computer_id=? AND name=? COLLATE NOCASE",
            (computer_id, clean),
        )

    def remember_account(self, computer_id: int, name: str) -> int:
        clean = " ".join(str(name or "").split())
        if not clean or not self.computer(computer_id):
            return 0
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        row = self.account_on(computer_id, clean)
        if row:
            self.x("UPDATE accounts SET last_seen=? WHERE id=?", (now, row["id"]))
            return int(row["id"])
        return self.x(
            "INSERT INTO accounts(computer_id,name,last_seen) VALUES(?,?,?)",
            (computer_id, clean, now),
        )

    def replace_accounts(self, computer_id: int, names: list[str]) -> None:
        """The computer answered with this account list. Accounts Windows no longer has are removed."""
        wanted: list[str] = []
        seen: set[str] = set()
        for name in names:
            clean = " ".join(str(name or "").split())
            key = clean.lower()
            if not clean or key in seen:
                continue
            seen.add(key)
            wanted.append(clean)
        for row in self.accounts_for(computer_id):
            stored = str(row["name"])
            # A company or Microsoft 365 sign-in is not in that PC's local list.
            if "\\" in stored:
                continue
            if stored.lower() not in seen:
                self.delete_account(int(row["id"]))
        for name in wanted:
            self.remember_account(computer_id, name)

    def delete_account(self, account_id: int) -> None:
        self.x("DELETE FROM group_members WHERE computer_id=?", (account_id,))
        self.x("DELETE FROM accounts WHERE id=?", (account_id,))

    def groups(self) -> list[dict[str, Any]]:
        return self.q("SELECT * FROM groups ORDER BY name")

    def create_group(self, name: str) -> int:
        clean = " ".join(str(name or "").split())
        if not clean:
            raise ValueError("Type a group name.")
        if len(clean) > 40:
            raise ValueError("Use 40 characters or fewer.")
        existing = self.one("SELECT id FROM groups WHERE name=? COLLATE NOCASE", (clean,))
        if existing:
            raise ValueError("That group already exists.")
        return self.x("INSERT INTO groups(name) VALUES(?)", (clean,))

    def add_group_share(self, group_id: int, share: str) -> None:
        if not self.one("SELECT id FROM groups WHERE id=?", (group_id,)):
            raise ValueError("That group is not here.")
        clean = str(share or "").strip()
        if not clean:
            raise ValueError("Choose a driver.")
        self.x(
            "INSERT OR IGNORE INTO driver_access(share_name,kind,target_id) VALUES(?,?,?)",
            (clean, "group", group_id),
        )

    def remove_group_share(self, group_id: int, share: str) -> None:
        clean = str(share or "").strip()
        if clean:
            self.x(
                "DELETE FROM driver_access WHERE share_name=? AND kind='group' AND target_id=?",
                (clean, group_id),
            )

    def delete_group(self, group_id: int) -> None:
        self.x("DELETE FROM group_members WHERE group_id=?", (group_id,))
        self.x("DELETE FROM driver_access WHERE kind='group' AND target_id=?", (group_id,))
        self.x("DELETE FROM groups WHERE id=?", (group_id,))

    def group_member_ids(self, group_id: int) -> list[int]:
        return [int(row["computer_id"]) for row in self.q(
            "SELECT computer_id FROM group_members WHERE group_id=? ORDER BY computer_id", (group_id,)
        )]

    def set_group_members(self, group_id: int, account_ids: list[int]) -> None:
        self.x("DELETE FROM group_members WHERE group_id=?", (group_id,))
        for account_id in account_ids:
            if self.account(account_id):
                self.x("INSERT INTO group_members(group_id,computer_id) VALUES(?,?)", (group_id, account_id))

    def add_group_member(self, group_id: int, account_id: int) -> None:
        if not self.one("SELECT id FROM groups WHERE id=?", (group_id,)):
            raise ValueError("That group is not here.")
        if not self.account(account_id):
            raise ValueError("That user is not here.")
        self.x(
            "INSERT OR IGNORE INTO group_members(group_id,computer_id) VALUES(?,?)",
            (group_id, account_id),
        )

    def remove_group_member(self, group_id: int, computer_id: int) -> None:
        self.x("DELETE FROM group_members WHERE group_id=? AND computer_id=?", (group_id, computer_id))

    def set_group_shares(self, group_id: int, shares: list[str]) -> None:
        self.x("DELETE FROM driver_access WHERE kind='group' AND target_id=?", (group_id,))
        for share in shares:
            if share:
                self.x(
                    "INSERT INTO driver_access(share_name,kind,target_id) VALUES(?,?,?)",
                    (share, "group", group_id),
                )

    def share_access(self, share: str) -> list[dict[str, Any]]:
        return self.q("SELECT kind, target_id FROM driver_access WHERE share_name=?", (share,))

    def set_share_access(
        self, share: str, *, group_ids: list[int], computer_ids: list[int], everyone: bool = False,
    ) -> None:
        self.x("DELETE FROM driver_access WHERE share_name=?", (share,))
        if everyone:
            self.x(
                "INSERT INTO driver_access(share_name,kind,target_id) VALUES(?,?,?)",
                (share, "everyone", 0),
            )
        for group_id in group_ids:
            self.x("INSERT INTO driver_access(share_name,kind,target_id) VALUES(?,?,?)", (share, "group", group_id))
        for computer_id in computer_ids:
            self.x(
                "INSERT INTO driver_access(share_name,kind,target_id) VALUES(?,?,?)",
                (share, "computer", computer_id),
            )

    def copy_share_access(self, source: str, dest: str) -> None:
        if not source or not dest or source == dest:
            return
        self.x("DELETE FROM driver_access WHERE share_name=?", (dest,))
        for rule in self.share_access(source):
            self.x(
                "INSERT INTO driver_access(share_name,kind,target_id) VALUES(?,?,?)",
                (dest, rule["kind"], rule["target_id"]),
            )

    def access_names(self, share: str) -> list[str]:
        names: list[str] = []
        for rule in self.share_access(share):
            if rule["kind"] != "group":
                continue
            row = self.one("SELECT name FROM groups WHERE id=?", (rule["target_id"],))
            if row:
                names.append(str(row["name"]))
        return sorted(names, key=str.lower)

    def computer_can_use(self, share: str, computer_name: str, ip: str = "", user: str = "") -> bool:
        """True when that Windows account is in a group that has this driver.

        While groups are off, every shared driver is available.
        """
        if not self.groups_enabled():
            return True
        account_name = " ".join(str(user or "").split())
        if not account_name:
            return False
        address = str(ip or "").strip()
        local = address in {"", "127.0.0.1", "::1", "localhost", "testclient"}
        if local:
            computer = self.computer_by_name(computer_name)
        else:
            # The address is the computer. A blank stored address does not match every caller,
            # and a name from the query string does not stand in for a different address.
            computer = self.computer_by_ip(address)
            if computer is None or str(computer.get("ip_address") or "") != address:
                return False
        if not computer:
            return False
        account = self.account_on(int(computer["id"]), account_name)
        if not account:
            return False
        rules = self.share_access(share)
        if not rules:
            return False
        group_ids = {int(row["group_id"]) for row in self.q(
            "SELECT group_id FROM group_members WHERE computer_id=?", (int(account["id"]),)
        )}
        return any(
            rule["kind"] == "group" and int(rule["target_id"]) in group_ids
            for rule in rules
        )

    def rename_share_access(self, previous: str, name: str) -> None:
        if previous and name and previous != name:
            self.x("UPDATE driver_access SET share_name=? WHERE share_name=?", (name, previous))

    def clear_share_access(self, share: str) -> None:
        if share:
            self.x("DELETE FROM driver_access WHERE share_name=?", (share,))

    def ai_config(self) -> dict[str, Any] | None:
        return self.one("SELECT * FROM ai_provider_config WHERE id=1")

    def save_ai_config(self, mode: str, provider_name: str, base_url: str, encrypted_api_key: bytes | None,
                       text_model: str, vision_model: str) -> None:
        self.x(
            "INSERT INTO ai_provider_config(id, mode, provider_name, base_url, encrypted_api_key, text_model, vision_model, updated_at) "
            "VALUES (1, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET mode=excluded.mode, provider_name=excluded.provider_name, "
            "base_url=excluded.base_url, encrypted_api_key=excluded.encrypted_api_key, "
            "text_model=excluded.text_model, vision_model=excluded.vision_model, updated_at=excluded.updated_at",
            (mode, provider_name, base_url, encrypted_api_key, text_model, vision_model, time.strftime("%Y-%m-%d %H:%M:%S")),
        )

    def add_ai_log(self, printer_id: str, prompt: str, features: list, warnings: list, *,
                   has_screenshot: bool = False, applied: bool = False, target_share: str = "") -> int:
        self.x(
            "INSERT INTO ai_configuration_logs(source_printer_id, target_share, user_prompt, has_screenshot, "
            "resolved_features_json, warnings_json, applied, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                printer_id, target_share, prompt, 1 if has_screenshot else 0,
                json.dumps(features, separators=(",", ":")), json.dumps(warnings, separators=(",", ":")),
                1 if applied else 0, time.strftime("%Y-%m-%d %H:%M:%S"),
            ),
        )
        return int(self._conn.execute("SELECT last_insert_rowid()").fetchone()[0])


def _computer_label(name: str, ip: str = "") -> str:
    """Keep a computer name. An address stays whole so 172.18.0.5 is not stored as 172."""
    raw = " ".join(str(name or "").split())
    address = str(ip or "").strip()
    parts = raw.split(".")
    if len(parts) == 4 and all(part.isdigit() for part in parts):
        return raw
    short = parts[0].strip() if raw else ""
    if short and not short.isdigit():
        return short
    return address or short


def _json(value: str | None) -> Any:
    if not value:
        return [] if value == "[]" else {}
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return {}
