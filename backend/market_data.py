"""Market data for the Markets and Screener pages (public, read-only, Binance spot).

GET /api/markets/coins    every crypto USDT pair: price, change today, 24h high/low/volume, RSI 14 (4H), 24h sparkline;
                          with signals=1 also EMA 25/50/111 and RSI on 30m, 1h, 4h, 1d, 1w and 7/30 day changes
GET /api/markets/klines   candles of one coin, paged backwards with end_time

"Today" starts at 00:00 UTC (07:00 in Jakarta), when Binance opens the daily candle; the change is
measured from the close before it, as TradingView does.

Prices are fetched on demand and shared for a few seconds. RSI and sparklines come from a
background scan that keeps the last 31 days of hourly closes per coin in memory and derives
UTC-aligned 4H closes from them. The same scan keeps a small EMA/RSI state per timeframe
(market_indicators.py) and asks for new candles only when a bar has closed. Nothing is written to disk. This module is independent of
the BTC/ETH signal engine and of /api/klines.

All state is touched on the event loop only; parsing, RSI and gzip run in two worker threads
on immutable snapshots.
"""
from __future__ import annotations

import asyncio
import gzip
import json
import logging
import math
import os
import re
import time
from array import array
from bisect import bisect_right
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Awaitable, Callable, NamedTuple, Optional

import httpx
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response

import market_indicators as mi
from market_indicators import RSI_PERIOD, RsiState, rsi_step, rsi_value

logger = logging.getLogger(__name__)

HOSTS = ("https://data-api.binance.vision/api/v3", "https://api.binance.com/api/v3")
FALLBACK_HOLD = 300          # after the first host fails, start with the second for this long
# Binance allows 6000 weight a minute per IP. Stop well below: the signal engine shares the IP.
WEIGHT_SOFT_LIMIT = 4000
MAX_BACKOFF = 3 * 86400      # longest ban Binance documents

UNIVERSE_TTL = 6 * 3600
UNIVERSE_RETRY = 300
PRICE_TTL = 8
PRICE_STALE_AFTER = 60
DAY = 86400
DAY_RETRY = 30               # seconds between tries for daily opens that are still missing
DAY_BATCH = 100              # symbols per tradingDay request (Binance maximum; 200 weight)
FAILURE_COOLDOWN = 5         # do not hammer a failing upstream
MAX_WAIT_WITH_OLD_DATA = 3   # seconds a request waits for a refresh when older data can be served

SCAN_START_DELAY = 20
SCAN_ACTIVE_EVERY = 300
SCAN_IDLE_EVERY = 1800
SCAN_ACTIVE_WINDOW = 900     # "someone is looking": /coins was read this recently
SCAN_RETRY = 60
SCAN_TICK = 15
SCAN_CONCURRENCY = 5
SCAN_SPACING = 0.05          # seconds between request starts: at most 20 requests (40 weight) a second
SCAN_OUTAGE = 25             # consecutive failures that mean "upstream is down", not "one bad coin"
SCAN_BARS = 744              # 31 days of 1h bars = 186 4H bars; the RSI seed has faded by then
SPARK_BARS = 24
HOUR = 3600
FOUR_HOURS = 4 * HOUR

INTERVALS = {"30m": 1800, "1h": HOUR, "4h": FOUR_HOURS, "1d": 86400, "1w": 7 * 86400}
WEEK_OFFSET = 4 * 86400      # weekly bars open on Monday; the epoch was a Thursday
FRAME_FETCH_ORDER = ("4h", "1d", "30m", "1w")  # 1h comes from the hourly closes
FRAME_SETTLE = 20            # seconds after a bar closes before it is read
FRAME_MAX_BEHIND = 3         # bars; an older state is not shown
MAX_LIMIT = 1000
MIN_END_TIME = 1483228800    # 2017-01-01, before the first Binance candle
LATEST_TTL = 8
LATEST_MAX_AGE = 300
HISTORY_TTL = 600
MAX_PAGES = 60

SYMBOL_RE = re.compile(r"[A-Z0-9]+USDT")
# Stablecoins and fiat: their chart against USDT is a flat line.
EXCLUDED_BASES = frozenset("""
    USDC FDUSD TUSD BUSD USDP PAX DAI SUSD USDS USDSB USD1 USDE XUSD BFUSD RWUSD U RLUSD PYUSD GUSD
    USDD USDG USDF USD0 UST FRXUSD CRVUSD GHO
    EUR EURI EURC AEUR EURT GBP TRY BRL ARS AUD JPY UAH RUB NGN ZAR PLN RON CZK MXN COP IDRT BIDR BKRW
    BVND BRZ TRYB KGST
""".split())

UNAVAILABLE = "Market data is temporarily unavailable. Please try again in a moment."


# ------------------------------------------------------------------ upstream
class UpstreamError(Exception):
    """Binance could not be reached or gave an unusable answer."""


class UpstreamPaused(UpstreamError):
    """No request was sent, or it was refused: we are inside a rate-limit pause."""


class UpstreamRejected(UpstreamError):
    """Binance does not know the symbol (it was delisted after our last universe refresh)."""


class UnknownSymbol(Exception):
    """Not an active USDT pair of our universe."""


class _QuietScan(logging.Filter):
    """httpx logs every request at INFO: hundreds of journal lines per scan. Drop only ours."""

    def filter(self, record: logging.LogRecord) -> bool:
        return record.levelno > logging.INFO or not any(str(a).startswith(HOSTS) for a in record.args or ())


logging.getLogger("httpx").addFilter(_QuietScan())


class BinanceClient:
    """Keyless GETs with host fallback and one global rate-limit pause."""

    def __init__(self, transport: Optional[httpx.AsyncBaseTransport] = None, now: Callable[[], float] = time.time):
        self._transport = transport
        self._now = now
        self._http: Optional[httpx.AsyncClient] = None
        self.paused_until = 0.0
        self._first_host_down_until = 0.0
        self.requests = 0
        self.used_weight = 0  # as last reported by Binance for the running minute

    def pause_left(self) -> float:
        return max(0.0, self.paused_until - self._now())

    def _pause(self, seconds: float) -> None:
        self.paused_until = max(self.paused_until, self._now() + seconds)

    def _client(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(
                transport=self._transport, timeout=httpx.Timeout(8.0, connect=4.0), follow_redirects=False,
                limits=httpx.Limits(max_connections=12, max_keepalive_connections=6, keepalive_expiry=30),
                headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
        return self._http

    async def get(self, path: str, params: dict[str, Any]) -> bytes:
        if self.pause_left():
            raise UpstreamPaused("rate-limit pause")
        hosts = HOSTS if self._now() >= self._first_host_down_until else HOSTS[::-1]
        error = "no host"
        for host in hosts:
            try:
                self.requests += 1
                res = await self._client().get(f"{host}/{path}", params=params)
            except httpx.HTTPError as exc:
                error = type(exc).__name__
            else:
                self._note_weight(res)
                if res.status_code == 200:
                    return res.content
                if res.status_code in (429, 418):
                    seconds = self._retry_after(res)
                    self._pause(seconds)
                    logger.warning("Binance rate limit (HTTP %s): market data pauses for %.0f s", res.status_code, seconds)
                    raise UpstreamPaused(f"HTTP {res.status_code}")
                if res.status_code == 400:  # our request is wrong: another host would say the same
                    raise (UpstreamRejected if b"-1121" in res.content else UpstreamError)("HTTP 400")
                error = f"HTTP {res.status_code}"
            if host == HOSTS[0]:
                self._first_host_down_until = self._now() + FALLBACK_HOLD
            if self.pause_left():
                break
        raise UpstreamError(error)

    @staticmethod
    def _retry_after(res: httpx.Response) -> float:
        default = 60.0 if res.status_code == 429 else 300.0
        try:
            seconds = float(res.headers.get("retry-after", ""))
        except ValueError:
            return default
        return min(max(seconds, 1.0), MAX_BACKOFF) if math.isfinite(seconds) else default

    def _note_weight(self, res: httpx.Response) -> None:
        used = res.headers.get("x-mbx-used-weight-1m", "")
        if used.isdigit():
            self.used_weight = int(used)
            if self.used_weight >= WEIGHT_SOFT_LIMIT:
                self._pause(61 - self._now() % 60)  # the counter restarts with the minute

    async def close(self) -> None:
        http, self._http = self._http, None
        if http is not None:
            await http.aclose()


# ------------------------------------------------------------------- parsing
def _num(value: Any) -> Optional[float]:
    """A finite number, or None (never NaN/Infinity: they are not valid JSON)."""
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _price(value: Any) -> Optional[float]:
    out = _num(value)
    return out if out is not None and out > 0 else None


def tick_decimals(tick: Any) -> int:
    """Price decimals of a tickSize string: '0.01000000' -> 2, '1.00000000' -> 0."""
    value = _price(tick)
    if value is None:
        return 8
    return len(f"{value:.12f}".rstrip("0").partition(".")[2])


class Listing(NamedTuple):
    base: str
    decimals: int


def is_stock(base: str, band: Optional[tuple]) -> bool:
    """Tokenized shares and funds (NVDAB, SOXLB), which the lists leave out. Binance has no field
    for them: they end in B and trade in a narrower price band than coins (0.8-1.2 instead of
    0.5-2), so BNB, ARB and SHIB stay."""
    return len(base) > 1 and base.endswith("B") and band == (0.8, 1.2)


def parse_universe(raw: bytes) -> dict[str, Listing]:
    """{symbol: Listing} from exchangeInfo. The document is reduced while it is
    being parsed, so its full object tree (~2.6 MB of JSON) never exists in memory."""
    def reduce(obj: dict) -> Any:
        if "filterType" in obj:
            if "bidMultiplierDown" in obj:
                return (_num(obj["bidMultiplierDown"]), _num(obj.get("askMultiplierUp")))
            return obj.get("tickSize")  # None for every other filter but PRICE_FILTER
        if "baseAsset" in obj:
            filters = obj.get("filters") or ()
            tick = next((f for f in filters if isinstance(f, str)), None)
            band = next((f for f in filters if isinstance(f, tuple)), None)
            return (obj.get("symbol"), obj["baseAsset"], obj.get("quoteAsset"), obj.get("status"),
                    obj.get("isSpotTradingAllowed", True), tick, band)
        return obj

    doc = json.loads(raw, object_hook=reduce)
    out = {}
    for row in doc["symbols"]:
        if not isinstance(row, tuple):
            continue
        symbol, base, quote, status, spot, tick, band = row
        if (quote == "USDT" and status == "TRADING" and spot and base not in EXCLUDED_BASES
                and isinstance(symbol, str) and SYMBOL_RE.fullmatch(symbol) and not is_stock(base, band)):
            out[symbol] = Listing(base, tick_decimals(tick))
    if not out:
        raise ValueError("no tradable symbols")
    return out


class PriceRow(NamedTuple):
    price: float
    high: float
    low: float
    volume: float


def parse_prices(raw: bytes, symbols: frozenset) -> dict[str, PriceRow]:
    """24h rows of the known symbols. A coin without a price yet (not traded) is left out."""
    rows: dict[str, PriceRow] = {}

    def reduce(obj: dict) -> None:
        symbol = obj.get("symbol")
        if symbol not in symbols:
            return
        price = _price(obj.get("lastPrice"))
        if price is None:
            return
        rows[symbol] = PriceRow(price, _price(obj.get("highPrice")) or price,
                                _price(obj.get("lowPrice")) or price, max(_num(obj.get("quoteVolume")) or 0.0, 0.0))

    doc = json.loads(raw, object_hook=reduce)
    if not isinstance(doc, list) or not rows:
        raise ValueError("no prices")
    return rows


def parse_day_opens(raw: bytes, day: int) -> dict[str, float]:
    """{symbol: open} of the UTC day `day` (days since the epoch). Rows of another day, which
    Binance may still send right after midnight, and coins not traded yet are left out."""
    out = {}
    for row in json.loads(raw):
        opened = _price(row["openPrice"])
        if opened is not None and int(row["openTime"]) == day * DAY * 1000:
            out[row["symbol"]] = opened
    return out


def parse_hourly(raw: bytes) -> list[tuple[int, float]]:
    """[(hour number since the epoch, close)] ascending, one entry per hour."""
    bars = {}
    for row in json.loads(raw):
        close = _price(row[4])
        if close is not None:
            bars[int(row[0]) // (HOUR * 1000)] = close
    return sorted(bars.items())


def parse_candles(raw: bytes, before: Optional[int]) -> tuple[list[dict], int]:
    """Clean ascending candles plus the number of rows Binance sent."""
    rows = json.loads(raw)
    bars = {}
    for row in rows:
        opened = int(row[0]) // 1000
        o, h, l, c = (_price(v) for v in row[1:5])
        if None in (o, h, l, c) or (before is not None and opened >= before):
            continue
        bars[opened] = {"time": opened, "open": o, "high": h, "low": l, "close": c, "volume": _num(row[5]) or 0.0}
    return [bars[t] for t in sorted(bars)], len(rows)


# ------------------------------------------------------------- hourly closes
def four_hour_closes(hours, closes) -> list[tuple[int, float]]:
    """[(4H bucket number, close)]: the last hourly close inside each UTC 4H bar."""
    out: list[tuple[int, float]] = []
    for hour, close in zip(hours, closes):
        bucket = hour // 4
        if out and out[-1][0] == bucket:
            out[-1] = (bucket, close)
        else:
            out.append((bucket, close))
    return out


class CoinScan(NamedTuple):
    """Everything kept per coin. Immutable: replaced as a whole, so threads can read it."""
    hours: array                 # uint32 hour numbers, ascending
    closes: array                # float64, same length
    before: Optional[RsiState]   # RSI state before the running 4H bar
    bucket: int                  # running 4H bar
    scanned_at: float


def merge_hourly(old: Optional[CoinScan], bars: list[tuple[int, float]], scanned_at: float) -> Optional[CoinScan]:
    """Append new bars; fetched bars replace stored ones from the first fetched hour on."""
    if not bars:
        return old
    hours, closes = array("I"), array("d")
    if old is not None:
        keep = len(old.hours)
        while keep and old.hours[keep - 1] >= bars[0][0]:
            keep -= 1
        hours, closes = old.hours[:keep], old.closes[:keep]
    hours.extend(h for h, _ in bars)
    closes.extend(c for _, c in bars)
    hours, closes = hours[-SCAN_BARS:], closes[-SCAN_BARS:]

    series = four_hour_closes(hours, closes)
    state = None
    for _, close in series[:-1]:
        state = RsiState(0, 0.0, 0.0, close) if state is None else rsi_step(state, close)
    return CoinScan(hours, closes, state, series[-1][0], scanned_at)


def live_indicators(scan: CoinScan, price: float, price_time: float) -> tuple[Optional[float], list[float]]:
    """RSI and sparkline with the current price as the close of the running bars."""
    last_close = scan.closes[-1]
    spark = list(scan.closes[-SPARK_BARS:])
    bucket, hour = int(price_time // FOUR_HOURS), int(price_time // HOUR)
    if price_time < scan.scanned_at - PRICE_STALE_AFTER or bucket not in (scan.bucket, scan.bucket + 1):
        # The price is older than the scan, or the scan is hours behind: do not mix the two.
        state = rsi_step(scan.before, last_close) if scan.before else None
        return rsi_value(state), spark
    state = scan.before
    if bucket > scan.bucket:  # a 4H bar closed since the scan: its last known close stands in
        state = rsi_step(state, last_close) if state else RsiState(0, 0.0, 0.0, last_close)
    state = rsi_step(state, price) if state else None
    if hour > scan.hours[-1]:
        spark = (spark + [price])[-SPARK_BARS:]
    else:
        spark[-1] = price
    return rsi_value(state), spark


def day_reference(scan: Optional[CoinScan], opens: dict[str, float], symbol: str, day: int) -> Optional[float]:
    """The price today's change is measured from: the last close before 00:00 UTC, once a scan
    after midnight has settled it, else today's open."""
    first = day * 24
    if scan is not None and scan.hours[-1] >= first:
        i = bisect_right(scan.hours, first - 1) - 1
        if i >= 0 and scan.hours[i] == first - 1:
            return scan.closes[i]
    return opens.get(symbol)


def change_since(scan: CoinScan, price: float, price_time: float, days: int) -> Optional[float]:
    """Change in % against the price `days` ago; None for a coin that was not trading then."""
    target = int((price_time - days * 86400) // HOUR) - 1  # the last hour that had closed by then
    i = bisect_right(scan.hours, target) - 1
    if i < 0 or target - scan.hours[i] > 24:
        return None
    return round((price / scan.closes[i] - 1) * 100, 2)


def hourly_frame(scan: CoinScan, old: Optional[mi.Frame]) -> Optional[mi.Frame]:
    if old is not None and not scan.hours[0] * HOUR <= old.bar <= scan.hours[-1] * HOUR:
        old = None
    if old is not None and old.bar == scan.hours[-1] * HOUR:
        return old
    return mi.advance(old, [(h * HOUR, c) for h, c in zip(scan.hours, scan.closes)])


# ----------------------------------------------------------------- responses
def _pack(doc: dict) -> bytes:
    return gzip.compress(json.dumps(doc, separators=(",", ":"), allow_nan=False).encode(), 6, mtime=0)


def build_coins(universe: dict, prices: dict[str, PriceRow], scans: dict[str, CoinScan], as_of: float,
                stale: bool, rsi_as_of: Optional[float], frames: Optional[dict] = None,
                signals_as_of: Optional[float] = None, opens: Optional[dict] = None) -> bytes:
    """`opens`: today's opening prices; without one, `change` is null rather than a guess. `frames` ({symbol: {timeframe: Frame}}) adds the Screener's signals."""
    coins = []
    loaded = 0
    for symbol, row in sorted(prices.items(), key=lambda kv: (-kv[1].volume, kv[0])):
        if symbol not in universe:
            continue
        base, decimals = universe[symbol]
        scan = scans.get(symbol)
        since = day_reference(scan, opens or {}, symbol, int(as_of // DAY))
        rsi, spark = live_indicators(scan, row.price, as_of) if scan else (None, [])
        coin = {
            "symbol": symbol, "base": base, "price": round(row.price, decimals), "change": None if since is None else round((row.price / since - 1) * 100, 2),
            "high": round(row.high, decimals), "low": round(row.low, decimals),
            "volume": round(row.volume) if row.volume >= 1000 else round(row.volume, 2), "decimals": decimals,
            "rsi": None if rsi is None else round(rsi, 1),
            "spark": [round(v, decimals) for v in spark] if len(spark) > 1 else None,
        }
        if frames is not None:
            own = frames.get(symbol) or {}
            loaded += len(own)
            coin["change7"] = change_since(scan, row.price, as_of, 7) if scan else None
            coin["change30"] = change_since(scan, row.price, as_of, 30) if scan else None
            coin["tf"] = {}
            for tf in mi.TIMEFRAMES:
                frame = own.get(tf)
                fresh = frame is not None and as_of < frame.bar + FRAME_MAX_BEHIND * INTERVALS[tf]
                coin["tf"][tf] = values = mi.snapshot(frame, row.price) if fresh else None
                if tf == "4h" and values:
                    values[-1] = coin["rsi"]  # one 4H RSI everywhere on the page
        coins.append(coin)
    doc = {"as_of": int(as_of), "stale": stale, "rsi_as_of": None if rsi_as_of is None else int(rsi_as_of),
           "count": len(coins)}
    if frames is not None:
        doc["signals_as_of"] = None if signals_as_of is None else int(signals_as_of)
        doc["signals_loaded"] = int(100 * loaded / (len(coins) * len(mi.TIMEFRAMES))) if coins else 0
    return _pack({**doc, "coins": coins})


class Page(NamedTuple):
    fetched_at: float
    ttl: float
    body: bytes  # gzip


# ------------------------------------------------------------------- service
class MarketData:
    def __init__(self, client: Optional[BinanceClient] = None, now: Callable[[], float] = time.time,
                 sleep: Callable[[float], Awaitable] = asyncio.sleep):
        self.now = now
        self.sleep = sleep
        self.client = client or BinanceClient(now=now)
        self._pool: Optional[ThreadPoolExecutor] = None
        self._flights: dict[Any, asyncio.Task] = {}
        self._failed_at: dict[str, float] = {}

        self.universe: dict[str, Listing] = {}
        self._universe_due = 0.0
        self.prices: dict[str, PriceRow] = {}
        self.prices_at = 0.0
        self.day = 0                          # UTC day of day_opens
        self.day_opens: dict[str, float] = {}
        self._day_tried = 0.0
        self._coins: dict[bool, tuple[Any, bytes]] = {}  # by "with signals": (key, body)
        self.pages: OrderedDict[tuple, Page] = OrderedDict()

        self.scans: dict[str, CoinScan] = {}
        self.frames: dict[str, dict[str, mi.Frame]] = {}
        self.rsi_as_of: Optional[float] = None
        self.signals_as_of: Optional[float] = None
        self.last_read = 0.0
        self._scan_due_at: Optional[float] = None  # set only to retry sooner than usual
        self._scan_started = 0.0
        self._task: Optional[asyncio.Task] = None

    # ---- plumbing
    async def _run(self, fn: Callable, *args) -> Any:
        """CPU work off the event loop, in this module's own two threads."""
        if self._pool is None:
            self._pool = ThreadPoolExecutor(2, thread_name_prefix="market-data")
        return await asyncio.get_running_loop().run_in_executor(self._pool, fn, *args)

    async def _fetch(self, path: str, params: dict, parse: Callable, *args) -> Any:
        raw = await self.client.get(path, params)
        try:
            return await self._run(parse, raw, *args)
        except (ValueError, TypeError, KeyError, IndexError, AttributeError) as exc:
            raise UpstreamError(f"unusable {path} answer: {type(exc).__name__}") from exc

    def _flight(self, key: Any, work: Callable[[], Awaitable]) -> asyncio.Task:
        """The running task for `key`, or a new one: concurrent callers share one fetch."""
        task = self._flights.get(key)
        if task is None or task.done():
            task = asyncio.ensure_future(work())
            self._flights[key] = task

            def finished(t: asyncio.Task) -> None:
                if self._flights.get(key) is t:
                    del self._flights[key]
                if not t.cancelled():
                    t.exception()  # callers may have left; keep asyncio from logging it as lost

            task.add_done_callback(finished)
        return task

    async def _join(self, task: asyncio.Task, have_old: bool) -> bool:
        """Wait for a shared refresh. With older data at hand: only briefly, and failures are
        swallowed. True when the refresh succeeded."""
        if not have_old:
            await asyncio.shield(task)  # one caller leaving must not cancel the others
            return True
        done, _ = await asyncio.wait({task}, timeout=MAX_WAIT_WITH_OLD_DATA)
        return bool(done) and not task.cancelled() and task.exception() is None

    def _cooling(self, key: str) -> bool:
        return self.now() - self._failed_at.get(key, 0.0) < FAILURE_COOLDOWN

    # ---- universe
    async def _load_universe(self) -> None:
        try:
            universe = await self._fetch("exchangeInfo", {
                "symbolStatus": "TRADING", "showPermissionSets": "false", "permissions": "SPOT"}, parse_universe)
        except UpstreamError as exc:
            self._failed_at["universe"] = self.now()
            self._universe_due = self.now() + UNIVERSE_RETRY
            logger.warning("Market universe refresh failed: %s", exc)
            raise
        self.universe = universe
        self._universe_due = self.now() + UNIVERSE_TTL
        for symbol in [s for s in self.scans if s not in universe]:
            del self.scans[symbol]
        for symbol in [s for s in self.frames if s not in universe]:
            del self.frames[symbol]
        self._coins.clear()
        logger.info("Market universe: %d USDT pairs", len(universe))

    async def ensure_universe(self) -> None:
        if self.universe and self.now() < self._universe_due:
            return
        if not self.universe and self._cooling("universe"):
            raise UpstreamError("universe unavailable")
        await self._join(self._flight("universe", self._load_universe), bool(self.universe))

    # ---- prices
    async def _load_prices(self) -> None:
        try:
            prices = await self._fetch("ticker/24hr", {"type": "MINI"}, parse_prices, frozenset(self.universe))
        except UpstreamError as exc:
            self._failed_at["prices"] = self.now()
            logger.warning("Market price refresh failed: %s", exc)
            raise
        self.prices, self.prices_at = prices, self.now()

    async def ensure_prices(self) -> None:
        await self.ensure_universe()
        if self.prices and self.now() - self.prices_at < PRICE_TTL:
            return
        if self._cooling("prices"):
            if self.prices:
                return
            raise UpstreamError("prices unavailable")
        await self._join(self._flight("prices", self._load_prices), bool(self.prices))

    # ---- start of the day
    def _opens_missing(self) -> list[str]:
        if self.day != int(self.now() // DAY):
            return list(self.universe)
        return [s for s in self.universe if s not in self.day_opens]

    async def _load_day(self) -> None:
        day = int(self.now() // DAY)
        self._day_tried = self.now()
        symbols = self._opens_missing()
        try:
            for i in range(0, len(symbols), DAY_BATCH):
                names = json.dumps(symbols[i:i + DAY_BATCH], separators=(",", ":"))
                got = await self._fetch("ticker/tradingDay", {"symbols": names, "type": "MINI"}, parse_day_opens, day)
                if got:
                    self.day_opens = {**(self.day_opens if self.day == day else {}), **got}
                    self.day = day
        except UpstreamRejected:  # one delisted coin fails the whole request: read the list again
            self._universe_due = 0.0
        except UpstreamError as exc:
            logger.warning("Daily opens not loaded: %s", exc)

    async def ensure_day(self) -> None:
        """Never raises for upstream trouble: a change can be missing, the prices still show."""
        if self.now() - self._day_tried >= DAY_RETRY and self._opens_missing():
            await self._join(self._flight("day", self._load_day), True)

    def day_open(self, symbol: str) -> Optional[float]:
        """Reference price for today's change of `symbol`, or None while it is not known."""
        day = int(self.now() // DAY)
        return day_reference(self.scans.get(symbol), self.day_opens if self.day == day else {}, symbol, day)

    async def coins(self, signals: bool = False) -> bytes:
        self.last_read = self.now()
        await self.ensure_prices()
        await self.ensure_day()
        opens = self.day_opens if self.day == int(self.prices_at // DAY) else {}
        stale = self.now() - self.prices_at > PRICE_STALE_AFTER
        key = (self.prices_at, stale, self.rsi_as_of, self.signals_as_of if signals else None, self.day, len(opens))
        cached = self._coins.get(signals)
        if cached is None or cached[0] != key:
            async def build() -> bytes:
                frames = {s: dict(own) for s, own in self.frames.items()} if signals else None
                body = await self._run(build_coins, self.universe, self.prices, dict(self.scans), key[0], stale,
                                       key[2], frames, key[3], opens)
                self._coins[signals] = (key, body)
                return body
            return await asyncio.shield(self._flight(("coins", signals, key), build))
        return cached[1]

    async def breadth(self, tf: str, ema: int) -> Optional[dict]:
        """How many coins trade above their EMA, as on the Screener. Reads only what the scan
        already holds and does not count as someone using the Screener, so it never adds scans."""
        await self.ensure_prices()
        slot, now = mi.EMA_PERIODS.index(ema), self.prices_at
        above = total = 0
        for symbol, row in self.prices.items():
            frame = self.frames.get(symbol, {}).get(tf)
            if symbol not in self.universe or frame is None or now >= frame.bar + FRAME_MAX_BEHIND * INTERVALS[tf]:
                continue
            gap = mi.snapshot(frame, row.price)[slot]
            if gap is not None:
                total += 1
                above += gap > 0
        # Shortly after a start only the biggest coins are in: too few to speak for the market.
        return {"above": above, "total": total} if total and total >= len(self.universe) / 2 else None

    # ---- candles
    async def klines(self, symbol: str, interval: str, limit: int, end_time: Optional[int]) -> bytes:
        await self.ensure_universe()
        if symbol not in self.universe:
            raise UnknownSymbol(symbol)
        step = INTERVALS[interval]
        offset = WEEK_OFFSET if interval == "1w" else 0
        last_open = None
        if end_time is not None:
            # Every end_time inside one bar means the same page: key it by the last bar it includes.
            last_open = (end_time - 1 - offset) // step * step + offset
            if last_open + step > self.now():
                last_open = None  # reaches the running bar: that is the latest page
        key = (symbol, interval, limit, last_open)
        page = self.pages.get(key)
        if page is None or self.now() - page.fetched_at >= page.ttl:
            # A closed bar never changes, so an old historical page is still right.
            usable = page is not None and (last_open is not None or self.now() - page.fetched_at <= LATEST_MAX_AGE)
            try:
                if await self._join(self._flight(key, lambda: self._load_page(key, step)), usable):
                    page = self.pages.get(key) or page
            except UpstreamRejected:
                raise UnknownSymbol(symbol)
        else:
            self.pages.move_to_end(key)
        if page is None:
            raise UpstreamError("page unavailable")
        return page.body

    async def _load_page(self, key: tuple, step: int) -> None:
        symbol, interval, limit, last_open = key
        # One bar more than asked tells whether older bars exist; at the 1000 maximum a full
        # page counts as "more", so the page before the very first bar may come back empty.
        params = {"symbol": symbol, "interval": interval, "limit": min(limit + 1, MAX_LIMIT)}
        if last_open is not None:
            params["endTime"] = last_open * 1000
        before = None if last_open is None else last_open + 1
        candles, received = await self._fetch("klines", params, parse_candles, before)
        now = self.now()
        body = await self._run(_pack, {
            "symbol": symbol, "interval": interval, "as_of": int(now),
            "has_more": received > limit or received >= MAX_LIMIT, "candles": candles[-limit:]})
        # A bar that closed seconds ago may still settle; keep such a page only briefly.
        settled = last_open is not None and now - (last_open + step) > 60
        self.pages[key] = Page(now, HISTORY_TTL if settled else LATEST_TTL, body)
        self.pages.move_to_end(key)
        while len(self.pages) > MAX_PAGES:
            self.pages.popitem(last=False)

    # ---- RSI / sparkline scan
    async def _scan_symbol(self, symbol: str) -> None:
        old = self.scans.get(symbol)
        hour = int(self.now() // HOUR)
        params: dict[str, Any] = {"symbol": symbol, "interval": "1h", "limit": SCAN_BARS}
        if old is not None and hour - old.hours[-1] < SCAN_BARS // 2:
            # From the bar before the last stored one: the last was still running when it was
            # read, and the one before may have settled just after the hour.
            start = old.hours[-1] - 1
            params.update(startTime=start * HOUR * 1000, limit=max(hour - start, 1) + 2)
        else:
            old = None
        bars = await self._fetch("klines", params, parse_hourly)
        scan = await self._run(merge_hourly, old, bars, self.now())
        if scan is not None and symbol in self.universe:
            self.scans[symbol] = scan
            own = self.frames.setdefault(symbol, {})
            frame = await self._run(hourly_frame, scan, own.get("1h"))
            if frame is not None:
                own["1h"] = frame

    # ---- EMA/RSI per timeframe
    def _frames_due(self) -> list[tuple[str, str]]:
        """(symbol, timeframe) pairs whose running bar has closed, the first to read last."""
        now = self.now()
        by_volume = sorted(self.universe, key=lambda s: -self.prices[s].volume if s in self.prices else 0.0)
        due = []
        for tf in FRAME_FETCH_ORDER:
            for symbol in by_volume:
                frame = self.frames.get(symbol, {}).get(tf)
                if frame is None or now >= frame.bar + INTERVALS[tf] + FRAME_SETTLE:
                    due.append((symbol, tf))
        return due[::-1]

    async def _load_frame(self, item: tuple[str, str]) -> None:
        symbol, tf = item
        old = self.frames.get(symbol, {}).get(tf)
        params: dict[str, Any] = {"symbol": symbol, "interval": tf, "limit": mi.SEED_BARS + 1}
        behind = 0 if old is None else int(self.now() - old.bar) // INTERVALS[tf]
        if old is not None and behind < mi.SEED_BARS:
            params.update(startTime=old.bar * 1000, limit=behind + 2)
        else:
            old = None
        frame = await self._fetch("klines", params, lambda raw: mi.advance(old, mi.parse_closes(raw)))
        if frame is not None and symbol in self.universe:
            self.frames.setdefault(symbol, {})[tf] = frame

    async def scan(self) -> bool:
        """Bring every coin up to date. False when the scan was given up (upstream down)."""
        started, requests = time.monotonic(), self.client.requests
        self._scan_started, self._scan_due_at = self.now(), None
        try:
            await self.ensure_prices()  # most traded coins first
        except UpstreamError:
            if not self.universe:
                self._scan_due_at = self.now() + SCAN_RETRY
                return False
        queue = sorted(self.universe, key=lambda s: -self.prices[s].volume if s in self.prices else 0.0)[::-1]
        failed = await self._sweep(queue, self._scan_symbol)
        if failed is None or (self.universe and not self.scans):
            return self._give_up()
        self.rsi_as_of = self.now()
        logger.info("Market scan: %d coins in %.1f s, %d requests, %d failed", len(self.scans),
                    time.monotonic() - started, self.client.requests - requests, failed)

        started, requests = time.monotonic(), self.client.requests
        due = self._frames_due()
        failed = await self._sweep(due, self._load_frame)
        if failed is None:
            return self._give_up()
        self.signals_as_of = self.now()
        if self.client.requests > requests:
            logger.info("Market signals: %d requests in %.1f s, %d failed", self.client.requests - requests,
                        time.monotonic() - started, failed)
        return True

    def _give_up(self) -> bool:
        self._scan_due_at = self.now() + SCAN_RETRY
        logger.warning("Market scan stopped: Binance does not answer. Next try in %d s", SCAN_RETRY)
        return False

    async def _sweep(self, queue: list, work: Callable[[Any], Awaitable]) -> Optional[int]:
        """Run `work` for every item, taken from the end, a few at a time and evenly spaced. Failed
        items get a second try. Returns how many still failed; None when Binance is down."""
        failed: list = []
        streak = 0
        next_start = 0.0

        async def worker(retry: bool) -> None:
            nonlocal streak, next_start
            while queue and streak < SCAN_OUTAGE:
                item = queue.pop()
                clock = time.monotonic()
                next_start = max(next_start + SCAN_SPACING, clock)
                if next_start > clock:
                    await self.sleep(next_start - clock)
                while self.client.pause_left():
                    await self.sleep(self.client.pause_left() + 0.5)
                try:
                    await work(item)
                    streak = 0
                except UpstreamPaused:
                    queue.append(item)
                except UpstreamRejected:
                    streak = 0
                    logger.info("Market scan: %s was refused", item)
                except Exception as exc:
                    streak += 1
                    failed.append(item)
                    if retry:
                        logger.warning("Market scan: %s failed: %s", item, exc or type(exc).__name__)

        async def run(retry: bool) -> None:
            tasks = [asyncio.ensure_future(worker(retry)) for _ in range(SCAN_CONCURRENCY)]
            try:
                await asyncio.gather(*tasks)
            finally:
                for task in tasks:
                    task.cancel()

        await run(False)
        if failed and streak < SCAN_OUTAGE:
            queue, failed = failed, []
            await run(True)
        return None if streak >= SCAN_OUTAGE else len(failed)

    def scan_due(self) -> float:
        """Unix time of the next scan. Moves closer as soon as someone reads /coins."""
        if self._scan_due_at is not None:
            return self._scan_due_at
        active = self.now() - self.last_read < SCAN_ACTIVE_WINDOW
        if not active:
            return self._scan_started + SCAN_IDLE_EVERY
        # Sooner when a 30m bar closes in between, so the signals follow right after the close.
        close = (self._scan_started - FRAME_SETTLE) // 1800 * 1800 + 1800 + FRAME_SETTLE
        return min(self._scan_started + SCAN_ACTIVE_EVERY, close)

    async def run_forever(self) -> None:
        await self._watch_day()
        await self.sleep(SCAN_START_DELAY)
        while True:
            await self._watch_day()
            wait = self.scan_due() - self.now()
            if wait > 0:
                await self.sleep(min(wait, SCAN_TICK))
                continue
            try:
                await self.scan()
            except Exception:
                self._scan_due_at = self.now() + SCAN_RETRY
                logger.exception("Market scan failed")

    async def _watch_day(self) -> None:
        """Keep the start of the day known for the BTC/ETH ticker, also when nobody reads /coins."""
        try:
            await self.ensure_universe()
            await self.ensure_day()
        except UpstreamError:
            pass  # logged where it happened; the next tick tries again

    def memory_bytes(self) -> int:
        """Bytes held by the hourly closes and the cached pages."""
        return (sum(len(s.hours) * s.hours.itemsize + len(s.closes) * s.closes.itemsize for s in self.scans.values())
                + sum(len(p.body) for p in self.pages.values()) + sum(len(body) for _, body in self._coins.values()))

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self.run_forever())

    async def stop(self) -> None:
        tasks = [t for t in (self._task, *self._flights.values()) if t is not None]
        self._task = None
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self.client.close()
        if self._pool is not None:
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._pool = None


service = MarketData()


def start() -> None:
    """Start the background scan (called from the app's lifespan). Tests that boot the whole
    app must not reach the network, so it stays off under pytest."""
    if not os.environ.get("PYTEST_CURRENT_TEST"):
        service.start()


async def stop() -> None:
    await service.stop()


# -------------------------------------------------------------------- routes
router = APIRouter()


def _accepts_gzip(header: str) -> bool:
    for part in header.lower().split(","):
        name, _, params = part.partition(";")
        if name.strip() in ("gzip", "*"):
            quality = params.replace(" ", "").removeprefix("q=")
            return not quality or (_num(quality) or 0) > 0
    return False


async def _respond(request: Request, body: bytes) -> Response:
    """Bodies are kept compressed; the app's gzip middleware leaves encoded responses alone."""
    headers = {"Cache-Control": "no-store", "Vary": "Accept-Encoding"}
    if _accepts_gzip(request.headers.get("accept-encoding", "")):
        headers["Content-Encoding"] = "gzip"
    else:
        body = await asyncio.to_thread(gzip.decompress, body)
    return Response(body, media_type="application/json", headers=headers)


def _unavailable() -> HTTPException:
    return HTTPException(503, UNAVAILABLE, headers={"Cache-Control": "no-store", "Retry-After": "10"})


def _whole(name: str, value: str, low: int, high: int, hint: str) -> int:
    # Parsed here rather than by FastAPI so that `detail` is always one readable string.
    if not re.fullmatch(r"[0-9]{1,15}", value) or not low <= int(value) <= high:
        raise HTTPException(422, f"Invalid {name}: {hint}.")
    return int(value)


@router.get("/api/markets/coins")
async def get_coins(
    request: Request,
    signals: str = Query(default="", description="1 adds EMA 25/50/111 and RSI per timeframe and 7/30 day changes"),
):
    try:
        body = await service.coins(signals == "1")
    except UpstreamError:
        raise _unavailable()
    return await _respond(request, body)


@router.get("/api/markets/klines")
async def get_market_klines(
    request: Request,
    symbol: str = Query(default="", description="USDT pair, e.g. SOLUSDT"),
    interval: str = Query(default="", description="30m, 1h, 4h, 1d or 1w"),
    limit: str = Query(default=str(MAX_LIMIT), description="1 to 1000 candles"),
    end_time: Optional[str] = Query(default=None, description="Unix seconds; only candles that open before it"),
):
    symbol = symbol.strip().upper()
    if not symbol:
        raise HTTPException(422, "Invalid symbol: it is required, e.g. SOLUSDT.")
    if interval not in INTERVALS:
        raise HTTPException(422, f"Unsupported interval. Use one of: {', '.join(INTERVALS)}.")
    count = _whole("limit", limit, 1, MAX_LIMIT, f"use a whole number from 1 to {MAX_LIMIT}")
    end = None
    if end_time is not None:
        end = _whole("end_time", end_time, MIN_END_TIME, int(service.now()) + 14 * 86400,
                     "use a Unix time in seconds between 2017 and now")
    unknown = HTTPException(404, "Unknown symbol. Only active Binance spot USDT pairs are available.",
                            headers={"Cache-Control": "no-store"})
    if len(symbol) > 40 or not SYMBOL_RE.fullmatch(symbol):
        raise unknown
    try:
        body = await service.klines(symbol, interval, count, end)
    except UnknownSymbol:
        raise unknown
    except UpstreamError:
        raise _unavailable()
    return await _respond(request, body)
