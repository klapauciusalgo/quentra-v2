"""Read-only client for the public Hyperliquid info API.

Everything here is public data keyed by a wallet address: no API key, no
signing, nothing that can move funds. Results are cached briefly so a
dashboard refresh does not hammer Hyperliquid's rate limits.
"""
from __future__ import annotations

import re
import time
from typing import Any, Optional

import httpx

INFO_URL = "https://api.hyperliquid.xyz/info"
TESTNET_INFO_URL = "https://api.hyperliquid-testnet.xyz/info"
ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
PAGE_LIMIT = 2000          # userFillsByTime returns at most 2000 rows per call
FUNDING_PAGE_LIMIT = 500   # userFunding returns at most 500 rows per call
MAX_PAGES = 10             # hard cap per request so one busy account can't stall the server


class HyperliquidError(RuntimeError):
    """Hyperliquid could not be reached or returned an unusable response."""


def normalize_address(address: str) -> str:
    """Validate and lower-case an EVM address; raises ValueError if malformed."""
    addr = (address or "").strip()
    if not ADDRESS_RE.match(addr):
        raise ValueError("Address must be 0x followed by 40 hexadecimal characters")
    return addr.lower()


class HyperliquidInfoClient:
    def __init__(self, url: str = INFO_URL, timeout: float = 10.0, transport: Optional[httpx.AsyncBaseTransport] = None):
        self._url = url
        self._timeout = timeout
        self._transport = transport
        self._cache: dict[str, tuple[float, Any]] = {}

    async def _post(self, body: dict, ttl: float) -> Any:
        key = repr(sorted(body.items()))
        hit = self._cache.get(key)
        now = time.monotonic()
        if hit and now - hit[0] < ttl:
            return hit[1]
        try:
            async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
                res = await client.post(self._url, json=body)
        except httpx.HTTPError as exc:
            raise HyperliquidError(f"Hyperliquid unreachable: {exc.__class__.__name__}") from exc
        if res.status_code == 429:
            raise HyperliquidError("Hyperliquid rate limit reached, try again in a minute")
        if res.status_code != 200:
            raise HyperliquidError(f"Hyperliquid returned HTTP {res.status_code}")
        data = res.json()
        self._cache[key] = (now, data)
        if len(self._cache) > 512:  # keep memory bounded
            for k in sorted(self._cache, key=lambda k: self._cache[k][0])[:256]:
                self._cache.pop(k, None)
        return data

    async def clearinghouse_state(self, user: str) -> dict:
        return await self._post({"type": "clearinghouseState", "user": user}, ttl=5)

    async def spot_state(self, user: str) -> dict:
        return await self._post({"type": "spotClearinghouseState", "user": user}, ttl=5)

    async def portfolio(self, user: str) -> list:
        return await self._post({"type": "portfolio", "user": user}, ttl=30)

    async def open_orders(self, user: str) -> list:
        return await self._post({"type": "frontendOpenOrders", "user": user}, ttl=5)

    async def recent_fills(self, user: str) -> list:
        return await self._post({"type": "userFills", "user": user}, ttl=10)

    async def all_mids(self) -> dict:
        return await self._post({"type": "allMids"}, ttl=3)

    async def candles(self, coin: str, interval: str, start_ms: int, end_ms: int) -> list:
        # Whole minutes, so that repeated requests share one cache entry.
        req = {"coin": coin, "interval": interval, "startTime": start_ms // 60_000 * 60_000, "endTime": end_ms // 60_000 * 60_000}
        return await self._post({"type": "candleSnapshot", "req": req}, ttl=60)

    async def fills_between(self, user: str, start_ms: int, end_ms: int) -> tuple[list, bool]:
        """All fills in [start, end), oldest first. Returns (fills, truncated)."""
        out, cursor = [], start_ms
        for _ in range(MAX_PAGES):
            page = await self._post({"type": "userFillsByTime", "user": user, "startTime": cursor, "endTime": end_ms}, ttl=60)
            page = [f for f in page if start_ms <= int(f["time"]) < end_ms]
            out.extend(page)
            if len(page) < PAGE_LIMIT:
                return _dedupe(out, "tid"), False
            cursor = int(page[-1]["time"]) + 1
        return _dedupe(out, "tid"), True

    async def funding_between(self, user: str, start_ms: int, end_ms: int) -> tuple[list, bool]:
        out, cursor = [], start_ms
        for _ in range(MAX_PAGES):
            page = await self._post({"type": "userFunding", "user": user, "startTime": cursor, "endTime": end_ms}, ttl=60)
            page = [f for f in page if start_ms <= int(f["time"]) < end_ms]
            out.extend(page)
            if len(page) < FUNDING_PAGE_LIMIT:
                return out, False
            cursor = int(page[-1]["time"]) + 1
        return out, True


def _dedupe(rows: list, key: str) -> list:
    seen, out = set(), []
    for r in rows:
        k = r.get(key)
        if k in seen:
            continue
        seen.add(k)
        out.append(r)
    return out
