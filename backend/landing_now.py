"""Current market readings for the landing page: a few counts, small enough to poll.

Everything here is already public in full (Signal Radar, Screener, Altseason); this only adds it
up. A part that cannot be read right now is null, so one missing source never hides the others.
"""
from __future__ import annotations

import logging
import time
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)

NEAR_ATR = 2.0   # same limit as "Near entry" in the Signal Radar
CACHE_S = 10.0


def radar_counts(radar: dict) -> Optional[dict]:
    """Setups near an entry and open positions per coin. Algorithms that wait for the same level
    are one setup, exactly as groupEntries/isNear in frontend/src/utils/radar.js."""
    near, positions, nearest = {}, {}, None
    for symbol, asset in radar.get("assets", {}).items():
        if not asset.get("price"):
            return None  # prices have not arrived yet: every count would read as zero
        groups: dict[tuple, dict] = {}
        for row in asset["entries"]:
            if row.get("state") not in ("armed", "blocked", "watching"):
                continue
            level = row.get("level")
            key = (row["direction"], row.get("kind"), round(level, 2)) if level else (row["strategy_id"],)
            group = groups.setdefault(key, {"atr": None, "pct": None, "live": False})
            group["live"] |= row["state"] != "watching"
            atr = row.get("distance_atr")
            if atr is not None and (group["atr"] is None or atr < group["atr"]):
                group.update(atr=atr, pct=row.get("distance_pct"))
        close = [g for g in groups.values() if g["live"] and g["atr"] is not None and g["atr"] <= NEAR_ATR]
        coin = symbol.removesuffix("USDT")
        near[coin], positions[coin] = len(close), len(asset["exits"])
        for group in close:
            if group["pct"] is not None and (nearest is None or abs(group["pct"]) < nearest):
                nearest = abs(group["pct"])
    if not near:
        return None
    return {"near": near, "nearest_pct": None if nearest is None else round(nearest, 2), "positions": positions}


def altseason_status(doc: dict) -> dict:
    conditions = doc["watch"]["conditions"]
    return {"state": doc["state"], "met": sum(bool(c.get("met")) for c in conditions),
            "conditions": len(conditions), "date": doc.get("last_date")}


class LandingNow:
    """Builds the answer at most every CACHE_S seconds, whatever the number of visitors."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._built_at: Optional[float] = None
        self._doc: dict = {}

    async def read(self, radar: Callable[[], dict], altseason: Callable[[], dict], market: Any) -> dict:
        if self._built_at is None or self._clock() - self._built_at >= CACHE_S:
            self._built_at = self._clock()  # set first: visitors arriving meanwhile get the last answer
            doc = {"as_of": int(time.time()), "radar": self._part("radar", lambda: radar_counts(radar())),
                   "altseason": self._part("altseason", lambda: altseason_status(altseason())),
                   "breadth": None, "coins": None}
            try:
                doc["breadth"] = await market.breadth("1d", 50)
                doc["coins"] = len(market.universe) or None
            except Exception as exc:
                logger.info("Landing readings: no breadth (%s)", exc or type(exc).__name__)
            self._doc = doc
        return self._doc

    @staticmethod
    def _part(name: str, build: Callable[[], Optional[dict]]) -> Optional[dict]:
        try:
            return build()
        except Exception as exc:
            logger.warning("Landing readings: no %s (%s)", name, exc or type(exc).__name__)
            return None


landing_now = LandingNow()
