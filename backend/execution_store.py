"""Execution settings, per-algo positions and the decision log (same SQLite file
as wallet sessions). One row per (wallet, network, algo, coin)."""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from pathlib import Path
from typing import Optional

from wallet_store import DEFAULT_DB

logger = logging.getLogger("quentra_executor")

SCHEMA = """
CREATE TABLE IF NOT EXISTS exec_settings (
    address TEXT NOT NULL,
    network TEXT NOT NULL,
    trading_enabled INTEGER NOT NULL DEFAULT 0,
    max_slippage_bps INTEGER NOT NULL DEFAULT 100,
    updated_at REAL NOT NULL,
    PRIMARY KEY (address, network)
);
CREATE TABLE IF NOT EXISTS algo_settings (
    address TEXT NOT NULL,
    network TEXT NOT NULL,
    strategy_id TEXT NOT NULL,
    coin TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 0,
    alloc_usd REAL NOT NULL DEFAULT 0,
    leverage INTEGER NOT NULL DEFAULT 1,
    updated_at REAL NOT NULL,
    PRIMARY KEY (address, network, strategy_id, coin)
);
CREATE TABLE IF NOT EXISTS algo_positions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    address TEXT NOT NULL,
    network TEXT NOT NULL,
    strategy_id TEXT NOT NULL,
    coin TEXT NOT NULL,
    side TEXT NOT NULL,
    size REAL NOT NULL,
    entry_px REAL NOT NULL,
    engine_entry REAL NOT NULL,
    sl_oid INTEGER,
    sl_px REAL,
    open_key TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    opened_at REAL NOT NULL,
    closed_at REAL,
    exit_px REAL,
    UNIQUE (address, network, strategy_id, coin, open_key)
);
CREATE INDEX IF NOT EXISTS algo_positions_open ON algo_positions (address, network, status);
CREATE TABLE IF NOT EXISTS exec_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    address TEXT NOT NULL,
    network TEXT NOT NULL,
    strategy_id TEXT,
    coin TEXT,
    action TEXT NOT NULL,
    ok INTEGER NOT NULL,
    detail TEXT NOT NULL,
    data TEXT,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS exec_log_owner ON exec_log (address, network, id);
"""


class ExecutionStore:
    def __init__(self, db_path: Path | str = DEFAULT_DB):
        self.listeners: list = []  # called with every new log row (push notifications)
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._conn() as c:
            c.executescript(SCHEMA)
            cols = {r["name"] for r in c.execute("PRAGMA table_info(algo_settings)")}
            # Sizing mode: 'usd' = fixed margin (alloc_usd); 'pct' = alloc_pct % of available equity at entry.
            if "alloc_mode" not in cols:
                c.execute("ALTER TABLE algo_settings ADD COLUMN alloc_mode TEXT NOT NULL DEFAULT 'usd'")
            if "alloc_pct" not in cols:
                c.execute("ALTER TABLE algo_settings ADD COLUMN alloc_pct REAL NOT NULL DEFAULT 0")

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    # ------------------------------------------------------------ settings
    def settings(self, address: str, network: str) -> dict:
        with self._conn() as c:
            row = c.execute("SELECT * FROM exec_settings WHERE address = ? AND network = ?", (address, network)).fetchone()
        if not row:
            return {"trading_enabled": False, "max_slippage_bps": 100}
        return {"trading_enabled": bool(row["trading_enabled"]), "max_slippage_bps": int(row["max_slippage_bps"])}

    def set_settings(self, address: str, network: str, *, trading_enabled: Optional[bool] = None,
                     max_slippage_bps: Optional[int] = None) -> dict:
        cur = self.settings(address, network)
        if trading_enabled is not None:
            cur["trading_enabled"] = bool(trading_enabled)
        if max_slippage_bps is not None:
            cur["max_slippage_bps"] = int(max_slippage_bps)
        with self._lock, self._conn() as c:
            c.execute("INSERT INTO exec_settings VALUES (?, ?, ?, ?, ?) ON CONFLICT(address, network) DO UPDATE SET "
                      "trading_enabled = excluded.trading_enabled, max_slippage_bps = excluded.max_slippage_bps, updated_at = excluded.updated_at",
                      (address, network, int(cur["trading_enabled"]), cur["max_slippage_bps"], time.time()))
        return cur

    def algo_settings(self, address: str, network: str) -> list[dict]:
        with self._conn() as c:
            rows = c.execute("SELECT * FROM algo_settings WHERE address = ? AND network = ?", (address, network)).fetchall()
        return [dict(r, enabled=bool(r["enabled"])) for r in rows]

    def set_algo(self, address: str, network: str, strategy_id: str, coin: str, *, enabled: bool, alloc_usd: float, leverage: int,
                 alloc_mode: str = "usd", alloc_pct: float = 0.0) -> None:
        mode = "pct" if alloc_mode == "pct" else "usd"
        with self._lock, self._conn() as c:
            c.execute("INSERT INTO algo_settings (address, network, strategy_id, coin, enabled, alloc_usd, leverage, updated_at, "
                      "alloc_mode, alloc_pct) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(address, network, strategy_id, coin) "
                      "DO UPDATE SET enabled = excluded.enabled, alloc_usd = excluded.alloc_usd, leverage = excluded.leverage, "
                      "updated_at = excluded.updated_at, alloc_mode = excluded.alloc_mode, alloc_pct = excluded.alloc_pct",
                      (address, network, strategy_id, coin, int(enabled), float(alloc_usd), int(leverage), time.time(),
                       mode, float(alloc_pct) if mode == "pct" else 0.0))

    def subscribers(self, network: str, strategy_id: str, coin: str) -> list[dict]:
        """Wallets with trading on and this algo enabled."""
        with self._conn() as c:
            rows = c.execute(
                "SELECT a.* , s.max_slippage_bps FROM algo_settings a JOIN exec_settings s "
                "ON s.address = a.address AND s.network = a.network "
                "WHERE a.network = ? AND a.strategy_id = ? AND a.coin = ? AND a.enabled = 1 AND s.trading_enabled = 1 AND (a.alloc_usd > 0 OR (a.alloc_mode = 'pct' AND a.alloc_pct > 0))",
                (network, strategy_id, coin)).fetchall()
        return [dict(r) for r in rows]

    def idle_subscribers(self, network: str, strategy_id: str, coin: str) -> list[dict]:
        """Wallets that enabled this algo but have the master switch off: signals reach them but place no orders."""
        with self._conn() as c:
            rows = c.execute(
                "SELECT a.* FROM algo_settings a LEFT JOIN exec_settings s ON s.address = a.address AND s.network = a.network "
                "WHERE a.network = ? AND a.strategy_id = ? AND a.coin = ? AND a.enabled = 1 AND (a.alloc_usd > 0 OR (a.alloc_mode = 'pct' AND a.alloc_pct > 0)) "
                "AND COALESCE(s.trading_enabled, 0) = 0",
                (network, strategy_id, coin)).fetchall()
        return [dict(r) for r in rows]

    # ----------------------------------------------------------- positions
    def open_position(self, address: str, network: str, strategy_id: str, coin: str) -> Optional[dict]:
        with self._conn() as c:
            row = c.execute("SELECT * FROM algo_positions WHERE address = ? AND network = ? AND strategy_id = ? AND coin = ? "
                            "AND status = 'open' ORDER BY id DESC LIMIT 1", (address, network, strategy_id, coin)).fetchone()
        return dict(row) if row else None

    def open_positions(self, address: str, network: str) -> list[dict]:
        with self._conn() as c:
            rows = c.execute("SELECT * FROM algo_positions WHERE address = ? AND network = ? AND status = 'open'", (address, network)).fetchall()
        return [dict(r) for r in rows]

    def all_open_positions(self, network: str) -> list[dict]:
        with self._conn() as c:
            rows = c.execute("SELECT * FROM algo_positions WHERE network = ? AND status = 'open'", (network,)).fetchall()
        return [dict(r) for r in rows]

    def has_open_key(self, address: str, network: str, strategy_id: str, coin: str, open_key: str) -> bool:
        with self._conn() as c:
            return c.execute("SELECT 1 FROM algo_positions WHERE address = ? AND network = ? AND strategy_id = ? AND coin = ? AND open_key = ?",
                             (address, network, strategy_id, coin, open_key)).fetchone() is not None

    def record_open(self, address: str, network: str, strategy_id: str, coin: str, *, side: str, size: float, entry_px: float,
                    engine_entry: float, open_key: str) -> int:
        with self._lock, self._conn() as c:
            cur = c.execute("INSERT INTO algo_positions (address, network, strategy_id, coin, side, size, entry_px, engine_entry, open_key, opened_at) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (address, network, strategy_id, coin, side, size, entry_px, engine_entry, open_key, time.time()))
            return int(cur.lastrowid)

    def update_position(self, pos_id: int, **fields) -> None:
        if not fields:
            return
        cols = ", ".join(f"{k} = ?" for k in fields)
        with self._lock, self._conn() as c:
            c.execute(f"UPDATE algo_positions SET {cols} WHERE id = ?", (*fields.values(), pos_id))

    def close_position(self, pos_id: int, exit_px: Optional[float]) -> None:
        self.update_position(pos_id, status="closed", closed_at=time.time(), exit_px=exit_px, sl_oid=None)

    # ------------------------------------------------------------------ log
    def log(self, address: str, network: str, action: str, detail: str, *, ok: bool = True, strategy_id: Optional[str] = None,
            coin: Optional[str] = None, data: Optional[dict] = None) -> None:
        now = time.time()
        with self._lock, self._conn() as c:
            cur = c.execute("INSERT INTO exec_log (address, network, strategy_id, coin, action, ok, detail, data, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (address, network, strategy_id, coin, action, int(ok), detail, json.dumps(data) if data else None, now))
        row = {"id": cur.lastrowid, "address": address, "network": network, "strategy_id": strategy_id, "coin": coin,
               "action": action, "ok": ok, "detail": detail, "data": data, "created_at": now}
        for listener in self.listeners:
            try:
                listener(row)
            except Exception:  # a notification problem must never interrupt an order flow
                logger.exception("Execution-log listener failed")

    def order_log(self, address: str, limit: int = 200) -> list[dict]:
        """Automation results on every network, newest first (manual actions and settings left out)."""
        with self._conn() as c:
            rows = c.execute("SELECT * FROM exec_log WHERE address = ? AND action IN ('open', 'close', 'partial', 'skip', 'error', 'stop') "
                             "ORDER BY id DESC LIMIT ?", (address, limit)).fetchall()
        return [dict(r, ok=bool(r["ok"]), data=json.loads(r["data"]) if r["data"] else None) for r in rows]

    def missed_signals(self, address: str, network: str, since: float, limit: int = 10) -> list[dict]:
        """Algo signals this wallet did not act on because automated trading was off (newest first)."""
        with self._conn() as c:
            rows = c.execute("SELECT * FROM exec_log WHERE address = ? AND network = ? AND action = 'skip' AND created_at >= ? "
                             "AND data LIKE '%\"reason\": \"trading_off\"%' ORDER BY id DESC LIMIT ?",
                             (address, network, since, limit)).fetchall()
        return [dict(r, ok=bool(r["ok"]), data=json.loads(r["data"]) if r["data"] else None) for r in rows]

    def algo_order_ids(self, address: str, network: str) -> dict[int, str]:
        """Exchange order id -> strategy id for every order Quentra placed for this wallet (entries, exits, stops)."""
        out: dict[int, str] = {}
        with self._conn() as c:
            rows = c.execute("SELECT strategy_id, data FROM exec_log WHERE address = ? AND network = ? AND strategy_id IS NOT NULL "
                             "AND data LIKE '%\"oid\"%'", (address, network)).fetchall()
            stops = c.execute("SELECT strategy_id, sl_oid FROM algo_positions WHERE address = ? AND network = ? AND sl_oid IS NOT NULL",
                              (address, network)).fetchall()
        for r in rows:
            try:
                oid = json.loads(r["data"]).get("oid")
            except (TypeError, ValueError):
                continue
            if oid is not None:
                out[int(oid)] = r["strategy_id"]
        for r in stops:
            out[int(r["sl_oid"])] = r["strategy_id"]
        return out

    def algo_order_events(self, address: str, network: str) -> list[dict]:
        """Successful algo entries/exits (time, strategy, coin, action) plus algo position lifetimes.

        Used to attribute fills whose exchange order id was not recorded (exits logged before
        order ids were stored, and exchange-side stop fills)."""
        with self._conn() as c:
            events = c.execute("SELECT created_at, strategy_id, coin, action FROM exec_log WHERE address = ? AND network = ? "
                               "AND ok = 1 AND strategy_id IS NOT NULL AND action IN ('open', 'close', 'partial')",
                               (address, network)).fetchall()
            spans = c.execute("SELECT strategy_id, coin, side, opened_at, closed_at FROM algo_positions WHERE address = ? AND network = ?",
                              (address, network)).fetchall()
        return [dict(r, kind="event") for r in events] + [dict(r, kind="span") for r in spans]

    def recent_log(self, address: str, network: str, limit: int = 30) -> list[dict]:
        with self._conn() as c:
            rows = c.execute("SELECT * FROM exec_log WHERE address = ? AND network = ? ORDER BY id DESC LIMIT ?",
                             (address, network, limit)).fetchall()
        out = []
        for r in rows:
            d = dict(r, ok=bool(r["ok"]))
            d["data"] = json.loads(d["data"]) if d.get("data") else None
            out.append(d)
        return out
