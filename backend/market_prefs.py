"""Favorite coins, saved Screener filters and the algo on the Markets chart, kept per account (wallet or email).

GET  /api/wallet/markets          {favorites, saved, algo}
POST /api/wallet/markets          {add, remove, save, unsave, algo}: small changes, so that two devices
                                  editing at the same time do not undo each other
POST /api/wallet/markets/import   {favorites, saved, algo}: what a browser had collected before its user
                                  signed in; merged, never replacing what the account has

Every answer is the full state. View-only sessions (linked phone, email) may write here: it is
their owner's own list and moves no money. Stored in wallet.db.
"""
from __future__ import annotations

import json
import math
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Annotated, Literal, Optional, Union

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

import wallet_api

DEFAULT_FAVORITES = ["BTCUSDT", "ETHUSDT", "SOLUSDT"]  # as in frontend/src/utils/markets.js
MAX_FAVORITES = 500
MAX_SAVED = 50        # as in ScreenerConditions.js
MAX_CONDITIONS = 12

SCHEMA = """
CREATE TABLE IF NOT EXISTS market_prefs (
    owner TEXT PRIMARY KEY,
    favorites TEXT,
    saved TEXT NOT NULL DEFAULT '[]',
    updated_at REAL NOT NULL,
    algo TEXT
);
"""

Coin = Annotated[str, StringConstraints(pattern=r"^[A-Z0-9]{1,30}$")]
Name = Annotated[str, StringConstraints(min_length=1, max_length=40)]
Algo = Annotated[str, StringConstraints(pattern=r"^[a-z0-9-]{0,40}$")]  # id of the algo; "" = none
Timeframe = Literal["30m", "1h", "4h", "1d", "1w"]


class Condition(BaseModel):
    """One Screener condition; which fields matter depends on `kind` (ScreenerConditions.js)."""
    model_config = ConfigDict(extra="forbid")
    kind: Literal["ema", "rsi", "stack", "btc"]
    op: Literal["above", "below", "crossUp", "crossDown", "up", "down"]
    tf: Optional[Timeframe] = None
    ema: Optional[Literal[25, 50, 111]] = None
    within: Optional[Annotated[int, Field(ge=1, le=100)]] = None
    days: Optional[Literal[7, 30]] = None
    value: Optional[Union[Annotated[float, Field(ge=-100, le=10000, allow_inf_nan=False)], Literal[""]]] = None

    @field_validator("value", mode="before")
    @classmethod
    def finite(cls, value):
        """NaN and Infinity, which Python reads from JSON, count as "not filled in"."""
        return "" if isinstance(value, float) and not math.isfinite(value) else value


class SavedFilter(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Name
    match: Literal["all", "any"]
    conditions: list[Condition] = Field(min_length=1, max_length=MAX_CONDITIONS)

    @field_validator("name")
    @classmethod
    def one_line(cls, value: str) -> str:
        value = re.sub(r"\s+", " ", value).strip()
        if not value or not value.isprintable():
            raise ValueError("a filter needs a name")
        return value


class ChangeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    add: list[Coin] = Field(default=[], max_length=MAX_FAVORITES)
    remove: list[Coin] = Field(default=[], max_length=MAX_FAVORITES)
    save: list[SavedFilter] = Field(default=[], max_length=MAX_SAVED)
    unsave: list[Name] = Field(default=[], max_length=MAX_SAVED)
    algo: Optional[Algo] = None  # None: leave as it is


class ImportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    favorites: Optional[list[Coin]] = Field(default=None, max_length=MAX_FAVORITES)
    saved: list[SavedFilter] = Field(default=[], max_length=MAX_SAVED)
    algo: Optional[Algo] = None


def _plain(f: SavedFilter) -> dict:
    return f.model_dump(exclude_none=True)


def _merge_saved(own: list[dict], new: list[dict]) -> list[dict]:
    """Add `new`; one whose name is taken by a different filter gets a number. Safe to repeat."""
    out = list(own)
    for f in new:
        n = 1
        while True:
            name = f["name"] if n == 1 else f"{f['name'][:36].rstrip()} {n}"
            same = next((o for o in out if o["name"].lower() == name.lower()), None)
            if same is None:
                out.append({**f, "name": name})
            elif {**same, "name": ""} != {**f, "name": ""}:
                n += 1
                continue
            break
    return out[:MAX_SAVED]


class MarketPrefs:
    def __init__(self, db_path: Path | str):
        self.path = Path(db_path)
        self._lock = threading.Lock()
        with self._conn() as c:
            c.executescript(SCHEMA)
            if "algo" not in [row["name"] for row in c.execute("PRAGMA table_info(market_prefs)")]:
                c.execute("ALTER TABLE market_prefs ADD COLUMN algo TEXT")  # database from before this column

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    @staticmethod
    def _read(c: sqlite3.Connection, owner: str) -> tuple[Optional[list], list, Optional[str]]:
        """(favorites, saved filters, algo); favorites and algo are None when never chosen"""
        row = c.execute("SELECT favorites, saved, algo FROM market_prefs WHERE owner = ?", (owner,)).fetchone()
        return (json.loads(row["favorites"]) if row["favorites"] else None, json.loads(row["saved"]), row["algo"]) if row else (None, [], None)

    @staticmethod
    def _write(c: sqlite3.Connection, owner: str, favorites: Optional[list], saved: list, algo: Optional[str]) -> None:
        c.execute("INSERT INTO market_prefs (owner, favorites, saved, algo, updated_at) VALUES (?, ?, ?, ?, ?) ON CONFLICT(owner) DO UPDATE SET favorites = excluded.favorites, "
                  "saved = excluded.saved, algo = excluded.algo, updated_at = excluded.updated_at",
                  (owner, None if favorites is None else json.dumps(favorites), json.dumps(saved), algo, time.time()))

    @staticmethod
    def _view(favorites: Optional[list], saved: list, algo: Optional[str]) -> dict:
        return {"favorites": DEFAULT_FAVORITES if favorites is None else favorites, "saved": saved, "algo": algo or None}

    def get(self, owner: str) -> dict:
        with self._conn() as c:
            return self._view(*self._read(c, owner))

    def change(self, owner: str, body: ChangeIn) -> dict:
        with self._lock, self._conn() as c:
            favorites, saved, algo = self._read(c, owner)
            algo = algo if body.algo is None else body.algo
            if body.add or body.remove:
                now = DEFAULT_FAVORITES if favorites is None else favorites
                favorites = [s for s in dict.fromkeys(now + body.add) if s not in body.remove][-MAX_FAVORITES:]
            gone = {n.lower() for n in body.unsave} | {f.name.lower() for f in body.save}
            saved = ([f for f in saved if f["name"].lower() not in gone] + [_plain(f) for f in body.save])[-MAX_SAVED:]
            self._write(c, owner, favorites, saved, algo)
        return self._view(favorites, saved, algo)

    @staticmethod
    def _merged(own: tuple, favorites: Optional[list], saved: list, algo: Optional[str]) -> tuple[Optional[list], list, Optional[str]]:
        mine, filters, chosen = own
        if favorites is not None:
            mine = list(dict.fromkeys((mine or []) + favorites))[:MAX_FAVORITES]
        return mine, _merge_saved(filters, saved), algo if chosen is None else chosen

    def merge(self, owner: str, favorites: Optional[list], saved: list, algo: Optional[str] = None) -> dict:
        with self._lock, self._conn() as c:
            result = self._merged(self._read(c, owner), favorites, saved, algo)
            self._write(c, owner, *result)
        return self._view(*result)

    def move(self, old: str, new: str) -> None:
        """An email account got a wallet: its lists join the wallet's."""
        with self._lock, self._conn() as c:
            favorites, saved, algo = self._read(c, old)
            if favorites is not None or saved or algo is not None:
                self._write(c, new, *self._merged(self._read(c, new), favorites, saved, algo))
            c.execute("DELETE FROM market_prefs WHERE owner = ?", (old,))


_prefs: Optional[MarketPrefs] = None


def prefs() -> MarketPrefs:
    global _prefs
    path = wallet_api.store().path
    if _prefs is None or _prefs.path != path:
        _prefs = MarketPrefs(path)
    return _prefs


wallet_api.link_hooks.append(lambda account_id, address: prefs().move(account_id, address))

router = APIRouter(prefix="/api/wallet/markets", tags=["wallet"])


def _owner(request: Request) -> str:
    owner = wallet_api.require_session(request)
    wallet_api.rate_limit(request, "markets")
    return owner


@router.get("")
async def get_prefs(request: Request):
    return prefs().get(_owner(request))


@router.post("")
async def change_prefs(body: ChangeIn, request: Request):
    return prefs().change(_owner(request), body)


@router.post("/import")
async def import_prefs(body: ImportIn, request: Request):
    return prefs().merge(_owner(request), body.favorites, [_plain(f) for f in body.saved], body.algo)
