"""Chart drawings (trend lines, boxes, Fibonacci levels...) per account and coin.

GET  /api/wallet/markets/drawings?symbol=BTCUSDT   {symbol, drawings}
POST /api/wallet/markets/drawings                  {symbol, put, del}: only what changed, so that two
                                                   devices drawing at the same time keep both results

Ids are random and made by the browser, so repeating a request changes nothing. Every answer is the
full list of that coin. Like favorites, view-only sessions may write here. Stored in wallet.db.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

import wallet_api

MAX_PER_COIN = 100      # as in frontend/src/utils/drawings.js
MAX_PER_ACCOUNT = 2000
POINTS = {"trend": 2, "ray": 2, "hline": 1, "vline": 1, "rect": 2, "fib": 2}

SCHEMA = """
CREATE TABLE IF NOT EXISTS market_drawings (
    owner TEXT NOT NULL,
    symbol TEXT NOT NULL,
    id TEXT NOT NULL,
    body TEXT NOT NULL,
    updated_at REAL NOT NULL,
    UNIQUE (owner, symbol, id)
);
"""

Coin = Annotated[str, StringConstraints(pattern=r"^[A-Z0-9]{1,30}$")]
DrawingId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9]{8,24}$")]


class Point(BaseModel):
    model_config = ConfigDict(extra="forbid")
    t: Annotated[int, Field(ge=0, le=10_000_000_000)]  # UTC seconds
    p: Annotated[float, Field(ge=-1e12, le=1e12, allow_inf_nan=False)]


class Drawing(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: DrawingId
    tool: Literal["trend", "ray", "hline", "vline", "rect", "fib"]
    points: list[Point] = Field(min_length=1, max_length=2)
    color: Literal["blue", "green", "red", "orange", "purple", "cyan", "yellow", "ink"]
    width: Literal[1, 2, 3, 4]
    dash: bool = False
    locked: bool = False

    @model_validator(mode="after")
    def enough_points(self):
        if len(self.points) != POINTS[self.tool]:
            raise ValueError(f"{self.tool} needs {POINTS[self.tool]} point(s)")
        return self


class ChangeIn(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    symbol: Coin
    put: list[Drawing] = Field(default=[], max_length=MAX_PER_COIN)
    delete: list[DrawingId] = Field(default=[], alias="del", max_length=2 * MAX_PER_COIN)


class TooMany(Exception):
    pass


class MarketDrawings:
    def __init__(self, db_path: Path | str):
        self.path = Path(db_path)
        self._lock = threading.Lock()
        with self._conn() as c:
            c.executescript(SCHEMA)

    def _conn(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=10)

    @staticmethod
    def _read(c: sqlite3.Connection, owner: str, symbol: str) -> list[dict]:
        # rowid: the order they were made in, which is also what lies on top.
        rows = c.execute("SELECT body FROM market_drawings WHERE owner = ? AND symbol = ? ORDER BY rowid", (owner, symbol))
        return [json.loads(body) for (body,) in rows]

    def get(self, owner: str, symbol: str) -> list[dict]:
        with self._conn() as c:
            return self._read(c, owner, symbol)

    def change(self, owner: str, body: ChangeIn) -> list[dict]:
        def count(where: str, *args) -> int:
            return c.execute(f"SELECT COUNT(*) FROM market_drawings WHERE {where}", args).fetchone()[0]

        with self._lock, self._conn() as c:  # an exception rolls everything back
            before = count("owner = ? AND symbol = ?", owner, body.symbol)
            c.executemany("DELETE FROM market_drawings WHERE owner = ? AND symbol = ? AND id = ?",
                          [(owner, body.symbol, i) for i in body.delete])
            c.executemany("INSERT INTO market_drawings VALUES (?, ?, ?, ?, ?) ON CONFLICT(owner, symbol, id) "
                          "DO UPDATE SET body = excluded.body, updated_at = excluded.updated_at",
                          [(owner, body.symbol, d.id, json.dumps(d.model_dump()), time.time()) for d in body.put])
            after = count("owner = ? AND symbol = ?", owner, body.symbol)
            if after > before:  # a list that is already too long may still be edited and shortened
                if after > MAX_PER_COIN:
                    raise TooMany(f"One coin can hold {MAX_PER_COIN} drawings. Delete some first.")
                if count("owner = ?", owner) > MAX_PER_ACCOUNT:
                    raise TooMany(f"Your account can hold {MAX_PER_ACCOUNT} drawings. Delete some first.")
            return self._read(c, owner, body.symbol)

    def move(self, old: str, new: str) -> None:
        """An email account got a wallet: its drawings join the wallet's."""
        with self._lock, self._conn() as c:
            c.execute("INSERT OR IGNORE INTO market_drawings SELECT ?, symbol, id, body, updated_at "
                      "FROM market_drawings WHERE owner = ? ORDER BY rowid", (new, old))
            c.execute("DELETE FROM market_drawings WHERE owner = ?", (old,))


_drawings: Optional[MarketDrawings] = None


def drawings() -> MarketDrawings:
    global _drawings
    path = wallet_api.store().path
    if _drawings is None or _drawings.path != path:
        _drawings = MarketDrawings(path)
    return _drawings


wallet_api.link_hooks.append(lambda account_id, address: drawings().move(account_id, address))

router = APIRouter(prefix="/api/wallet/markets/drawings", tags=["wallet"])


def _owner(request: Request) -> str:
    owner = wallet_api.require_session(request)
    wallet_api.rate_limit(request, "drawings")
    return owner


@router.get("")
async def get_drawings(request: Request, symbol: Annotated[str, Query(pattern=r"^[A-Z0-9]{1,30}$")]):
    return {"symbol": symbol, "drawings": drawings().get(_owner(request), symbol)}


@router.post("")
async def change_drawings(body: ChangeIn, request: Request):
    owner = _owner(request)
    try:
        return {"symbol": body.symbol, "drawings": drawings().change(owner, body)}
    except TooMany as err:
        raise HTTPException(status_code=409, detail=str(err)) from None
