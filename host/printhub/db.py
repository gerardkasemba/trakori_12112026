"""
SQLite storage. The core idea of TrakoRi lives in the `printers` table:

    logical printer ("Main Copier", CUPS queue Main_Copier)
        -> physical device (identified by uuid / serial / mac)
            -> current address (host, port, path)

Employees' computers only know the logical printer. Everything below it can change.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS printers (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,          -- friendly name employees see
    queue       TEXT NOT NULL UNIQUE,          -- CUPS queue name (no spaces)
    location    TEXT DEFAULT '',
    host        TEXT NOT NULL,                 -- current IP address
    port        INTEGER NOT NULL DEFAULT 631,
    protocol    TEXT NOT NULL DEFAULT 'ipp',   -- ipp | ipps | socket | lpd
    ipp_path    TEXT DEFAULT 'ipp/print',
    make_model  TEXT DEFAULT '',
    uuid        TEXT,                          -- permanent device identity (IPP)
    serial      TEXT,                          -- secondary identity (SNMP)
    mac         TEXT,                          -- tertiary identity (ARP)
    driver      TEXT NOT NULL DEFAULT 'everywhere', -- everywhere | ppd | generic-ps | generic-pcl
    ppd_path    TEXT,
    online      INTEGER DEFAULT 0,
    status_json TEXT DEFAULT '{}',
    last_seen   REAL,
    created_at  REAL NOT NULL,
    updated_at  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          REAL NOT NULL,
    printer_id  INTEGER,
    level       TEXT NOT NULL DEFAULT 'info',  -- info | warn | error
    kind        TEXT NOT NULL,
    message     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS events_ts ON events(ts DESC);
CREATE TABLE IF NOT EXISTS drivers (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    name             TEXT NOT NULL,              -- e.g. "Kyocera TASKalfa MZ5001ci (KPDL)"
    manufacturer     TEXT DEFAULT '',
    kind             TEXT NOT NULL,              -- ppd (file on the hub) | model (installed in CUPS)
    ref              TEXT NOT NULL,              -- file path or CUPS model name
    source           TEXT DEFAULT '',            -- upload file name, download URL, or "Built-in"
    missing_filters  TEXT DEFAULT '[]',          -- manufacturer programs this driver needs but are absent
    created_at       REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS model_notes (
    model_key      TEXT PRIMARY KEY,         -- e.g. "kyocera 3554ci"
    client_mode    TEXT NOT NULL DEFAULT 'simple',
    windows_driver TEXT DEFAULT '',
    note           TEXT DEFAULT '',
    updated_at     REAL NOT NULL
);
"""


class DB:
    def __init__(self, path: Path | str):
        self.path = str(path)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")  # survives power loss better on SD/SSD
        self._conn.executescript(SCHEMA)
        self._migrate()

    # Columns added after the first release. Existing hubs gain them on upgrade; data is kept.
    MIGRATIONS = {
        "printers": [
            ("ipp_port", "INTEGER"),      # IPP port for status/toner, even when printing over TCP/IP
            ("lpd_queue", "TEXT"),        # LPD queue name when protocol is lpd
            ("driver_id", "INTEGER"),     # driver library entry, if any
            ("driver_name", "TEXT"),      # display name of that driver
            ("client_mode", "TEXT"),      # simple (built-in Windows driver) | full (manufacturer driver)
            ("listen_port", "INTEGER"),   # TCP port on the hub for full-feature jobs
            ("windows_driver", "TEXT"),   # driver name to select on the PC, when it is installed
        ],
        "drivers": [
            ("detail", "TEXT"),           # Windows package id, files, and features
        ],
    }

    def _migrate(self) -> None:
        with self._lock:
            for table, cols in self.MIGRATIONS.items():
                have = {r[1] for r in self._conn.execute(f"PRAGMA table_info({table})")}
                for col, decl in cols:
                    if col not in have:
                        self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
            # Before connection choices existed, IPP printers used `port` for both printing and status.
            self._conn.execute("UPDATE printers SET ipp_port=port WHERE ipp_port IS NULL AND protocol IN ('ipp','ipps')")

    # ---- low level ----------------------------------------------------------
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

    # ---- settings -------------------------------------------------------------
    def get_setting(self, key: str, default: str | None = None) -> str | None:
        row = self.one("SELECT value FROM settings WHERE key=?", (key,))
        return row["value"] if row else default

    def set_setting(self, key: str, value: str | None) -> None:
        self.x("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
               (key, value))

    # ---- printers ---------------------------------------------------------------
    def printers(self) -> list[dict[str, Any]]:
        rows = self.q("SELECT * FROM printers ORDER BY name COLLATE NOCASE")
        for r in rows:
            r["status"] = json.loads(r.pop("status_json") or "{}")
        return rows

    def printer(self, pid: int) -> dict[str, Any] | None:
        r = self.one("SELECT * FROM printers WHERE id=?", (pid,))
        if r:
            r["status"] = json.loads(r.pop("status_json") or "{}")
        return r

    def printer_by_queue(self, queue: str) -> dict[str, Any] | None:
        r = self.one("SELECT id FROM printers WHERE queue=?", (queue,))
        return self.printer(r["id"]) if r else None

    def add_printer(self, **f: Any) -> int:
        now = time.time()
        f.setdefault("created_at", now)
        f.setdefault("updated_at", now)
        cols = ",".join(f)
        marks = ",".join("?" for _ in f)
        return self.x(f"INSERT INTO printers({cols}) VALUES({marks})", tuple(f.values()))

    def update_printer(self, pid: int, **f: Any) -> None:
        if "status" in f:
            f["status_json"] = json.dumps(f.pop("status"))
        f["updated_at"] = time.time()
        sets = ",".join(f"{k}=?" for k in f)
        self.x(f"UPDATE printers SET {sets} WHERE id=?", (*f.values(), pid))

    def delete_printer(self, pid: int) -> None:
        self.x("DELETE FROM printers WHERE id=?", (pid,))

    # ---- driver library -----------------------------------------------------------
    def drivers(self) -> list[dict[str, Any]]:
        rows = self.q("SELECT * FROM drivers ORDER BY manufacturer COLLATE NOCASE, name COLLATE NOCASE")
        for r in rows:
            r["missing_filters"] = json.loads(r["missing_filters"] or "[]")
            try:
                detail = json.loads(r.get("detail") or "{}")
            except json.JSONDecodeError:
                detail = {}
            r["detail"] = detail if isinstance(detail, dict) else {}
            r["used_by"] = [p["name"] for p in self.q("SELECT name FROM printers WHERE driver_id=?", (r["id"],))]
        return rows

    def driver(self, did: int) -> dict[str, Any] | None:
        return next((d for d in self.drivers() if d["id"] == did), None)

    def add_driver(self, name: str, manufacturer: str, kind: str, ref: str, source: str,
                   missing_filters: list[str], detail: str = "") -> int:
        existing = self.one("SELECT id FROM drivers WHERE kind=? AND ref=?", (kind, ref))
        if existing:
            return existing["id"]
        return self.x("INSERT INTO drivers(name,manufacturer,kind,ref,source,missing_filters,detail,created_at) "
                      "VALUES(?,?,?,?,?,?,?,?)", (name, manufacturer, kind, ref, source,
                                                  json.dumps(missing_filters), detail or "{}", time.time()))

    def delete_driver(self, did: int) -> None:
        self.x("DELETE FROM drivers WHERE id=?", (did,))

    def set_driver_ref(self, did: int, ref: str) -> None:
        self.x("UPDATE drivers SET ref=? WHERE id=?", (ref, did))

    # ---- what we learned about a model -----------------------------------------------
    def model_note(self, key: str) -> dict[str, Any] | None:
        return self.one("SELECT * FROM model_notes WHERE model_key=?", (key,))

    def save_model_note(self, key: str, client_mode: str, windows_driver: str, note: str) -> None:
        self.x("INSERT INTO model_notes(model_key,client_mode,windows_driver,note,updated_at) VALUES(?,?,?,?,?) "
               "ON CONFLICT(model_key) DO UPDATE SET client_mode=excluded.client_mode, "
               "windows_driver=excluded.windows_driver, note=excluded.note, updated_at=excluded.updated_at",
               (key, client_mode, windows_driver, note, time.time()))

    # ---- consistent copy --------------------------------------------------------------
    def snapshot(self, dest: Path | str) -> None:
        """Write a consistent copy of the database, including transactions still in WAL."""
        with self._lock:
            other = sqlite3.connect(str(dest))
            try:
                self._conn.backup(other)
            finally:
                other.close()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ---- events -------------------------------------------------------------------
    def log(self, kind: str, message: str, level: str = "info", printer_id: int | None = None) -> None:
        self.x("INSERT INTO events(ts,printer_id,level,kind,message) VALUES(?,?,?,?,?)",
               (time.time(), printer_id, level, kind, message))
        # Keep the log bounded so the device never fills its disk.
        self.x("DELETE FROM events WHERE id NOT IN (SELECT id FROM events ORDER BY id DESC LIMIT 5000)")

    def events(self, limit: int = 100, printer_id: int | None = None) -> list[dict[str, Any]]:
        if printer_id is None:
            return self.q("SELECT e.*, p.name AS printer_name FROM events e LEFT JOIN printers p "
                          "ON p.id=e.printer_id ORDER BY e.id DESC LIMIT ?", (limit,))
        return self.q("SELECT e.*, p.name AS printer_name FROM events e LEFT JOIN printers p "
                      "ON p.id=e.printer_id WHERE e.printer_id=? ORDER BY e.id DESC LIMIT ?",
                      (printer_id, limit))
