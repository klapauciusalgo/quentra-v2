"""Push subscriptions (one row per browser/phone) and notification preferences
(one row per wallet), in the same SQLite file as the wallet sessions."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Optional

from wallet_store import DEFAULT_DB

MAX_DEVICES = 10       # per wallet; the device unused for longest is dropped
MAX_FAILURES = 20      # consecutive failed deliveries before a device is removed
KINDS = ("entry", "exit", "protect", "automation", "altseason")
DEFAULT_PREFS = {**{k: True for k in KINDS}, "muted": []}

SCHEMA = """
CREATE TABLE IF NOT EXISTS push_devices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    address TEXT NOT NULL,
    endpoint TEXT NOT NULL UNIQUE,
    p256dh TEXT NOT NULL,
    auth TEXT NOT NULL,
    origin TEXT NOT NULL,
    label TEXT NOT NULL,
    session_hash TEXT,
    failures INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    last_sent_at REAL
);
CREATE INDEX IF NOT EXISTS push_devices_owner ON push_devices (address);
CREATE TABLE IF NOT EXISTS push_prefs (
    address TEXT PRIMARY KEY,
    prefs TEXT NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS push_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


class PushStore:
    def __init__(self, db_path: Path | str = DEFAULT_DB):
        self._db_path = Path(db_path)
        self._lock = threading.Lock()
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            c.executescript(SCHEMA)

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    # -------------------------------------------------------------- devices
    def save_device(self, address: str, endpoint: str, p256dh: str, auth: str, origin: str, label: str,
                    session_hash: Optional[str]) -> int:
        """Add or refresh a device. A browser belongs to the wallet signed in on it last."""
        now = time.time()
        with self._lock, self._conn() as c:
            c.execute("INSERT INTO push_devices (address, endpoint, p256dh, auth, origin, label, session_hash, created_at, updated_at) "
                      "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(endpoint) DO UPDATE SET address = excluded.address, "
                      "p256dh = excluded.p256dh, auth = excluded.auth, origin = excluded.origin, label = excluded.label, "
                      "session_hash = excluded.session_hash, failures = 0, updated_at = excluded.updated_at",
                      (address, endpoint, p256dh, auth, origin, label, session_hash, now, now))
            c.execute("DELETE FROM push_devices WHERE address = ? AND id NOT IN (SELECT id FROM push_devices "
                      "WHERE address = ? ORDER BY updated_at DESC, id DESC LIMIT ?)", (address, address, MAX_DEVICES))
            return int(c.execute("SELECT id FROM push_devices WHERE endpoint = ?", (endpoint,)).fetchone()["id"])

    def devices(self, address: Optional[str] = None) -> list[dict]:
        with self._conn() as c:
            if address is None:
                rows = c.execute("SELECT * FROM push_devices ORDER BY id").fetchall()
            else:
                rows = c.execute("SELECT * FROM push_devices WHERE address = ? ORDER BY id", (address,)).fetchall()
        return [dict(r) for r in rows]

    def device(self, address: str, endpoint: str) -> Optional[dict]:
        return next((d for d in self.devices(address) if d["endpoint"] == endpoint), None)

    def _delete(self, where: str, args: tuple) -> int:
        with self._lock, self._conn() as c:
            return c.execute(f"DELETE FROM push_devices WHERE {where}", args).rowcount

    def delete_endpoint(self, address: str, endpoint: str) -> int:
        return self._delete("address = ? AND endpoint = ?", (address, endpoint))

    def delete_device(self, address: str, device_id: int) -> int:
        return self._delete("address = ? AND id = ?", (address, device_id))

    def delete_for_address(self, address: str) -> int:
        return self._delete("address = ?", (address,))

    def delete_for_session(self, session_hash: str) -> int:
        return self._delete("session_hash = ?", (session_hash,))

    def delivered(self, device_id: int) -> None:
        with self._lock, self._conn() as c:
            c.execute("UPDATE push_devices SET failures = 0, last_sent_at = ? WHERE id = ?", (time.time(), device_id))

    def failed(self, device_id: int, gone: bool = False) -> None:
        """`gone`: the push service says this subscription no longer exists."""
        with self._lock, self._conn() as c:
            c.execute("UPDATE push_devices SET failures = failures + 1 WHERE id = ?", (device_id,))
            c.execute("DELETE FROM push_devices WHERE id = ? AND (? OR failures >= ?)", (device_id, int(gone), MAX_FAILURES))

    # ---------------------------------------------------------- preferences
    def prefs(self, address: str) -> dict:
        with self._conn() as c:
            row = c.execute("SELECT prefs FROM push_prefs WHERE address = ?", (address,)).fetchone()
        try:
            saved = json.loads(row["prefs"]) if row else {}
        except ValueError:
            saved = {}
        return {**DEFAULT_PREFS, "muted": [], **{k: v for k, v in saved.items() if k in DEFAULT_PREFS}}

    def set_prefs(self, address: str, prefs: dict) -> dict:
        merged = {**self.prefs(address), **{k: v for k, v in prefs.items() if k in DEFAULT_PREFS}}
        with self._lock, self._conn() as c:
            c.execute("INSERT INTO push_prefs VALUES (?, ?, ?) ON CONFLICT(address) DO UPDATE SET prefs = excluded.prefs, "
                      "updated_at = excluded.updated_at", (address, json.dumps(merged), time.time()))
        return merged

    def move_prefs(self, old: str, new: str) -> None:
        """An email account got a wallet: its choices apply there, unless the wallet has its own."""
        with self._lock, self._conn() as c:
            c.execute("UPDATE OR IGNORE push_prefs SET address = ? WHERE address = ?", (new, old))
            c.execute("DELETE FROM push_prefs WHERE address = ?", (old,))

    # ----------------------------------------------------------------- meta
    def meta(self, key: str) -> Optional[str]:
        with self._conn() as c:
            row = c.execute("SELECT value FROM push_meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None

    def set_meta(self, key: str, value: str) -> None:
        with self._lock, self._conn() as c:
            c.execute("INSERT INTO push_meta VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))
