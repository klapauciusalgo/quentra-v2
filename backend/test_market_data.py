"""Markets/Screener feed: parsing, RSI, scan, caches, failure paths and the HTTP contract.
Binance is replaced by an in-memory fake behind httpx.MockTransport: no network."""
import asyncio
import gzip
import json
import logging
import math
import random
import time

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import market_data as md

NOW = 1_800_000_000 + 1800  # half past an hour (1.8e9 is a multiple of 3600, not of 4 h)
HOUR = 3600
DAY = 86400
STEPS = md.INTERVALS


def info_row(symbol, tick="0.01000000", status="TRADING", quote="USDT", base=None, spot=True):
    return {"symbol": symbol, "status": status, "baseAsset": base or symbol[:-len(quote)], "quoteAsset": quote,
            "isSpotTradingAllowed": spot,
            "filters": [{"filterType": "LOT_SIZE", "stepSize": "1"},
                        {"filterType": "PRICE_FILTER", "minPrice": tick, "tickSize": tick}]}


def ticker_row(symbol, last="110", opened="100", high="120", low="90", quote="1000000.123"):
    return {"symbol": symbol, "lastPrice": last, "openPrice": opened, "highPrice": high, "lowPrice": low,
            "volume": "5", "quoteVolume": quote}


class FakeBinance:
    """Candles come from a formula, so every page of a series is consistent with the others."""

    def __init__(self, symbols=("BTCUSDT", "ETHUSDT", "SOLUSDT")):
        self.now = NOW
        self.info = [info_row(s) for s in symbols]
        self.ticker = [ticker_row(s, quote=str(10 ** (9 - i))) for i, s in enumerate(symbols)]
        self.calls = []
        self.listed = {}      # symbol -> first bar time
        self.fail = set()     # symbols or paths answered with HTTP 500
        self.answers = []     # queued (status, headers, body) for the next requests
        self.headers = {}
        self.revision = 0     # changes the running bar
        self.missing = set()  # hourly bars Binance does not have
        self.day_open = {}    # symbol -> open of the running UTC day ("0.000" = not traded yet)
        self.day_lag = 0      # Binance still answers with an earlier day
        self.delay = 0
        self.active = self.peak = 0

    def close(self, symbol, t):
        base = 100 + sum(map(ord, symbol)) % 50 + 10 * math.sin(t / 50_000) + 3 * math.sin(t / 7_000)
        return round(base + (self.revision if t + HOUR > self.now else 0), 4)

    def bars(self, q):
        symbol, step = q["symbol"], STEPS[q["interval"]]
        offset = md.WEEK_OFFSET if q["interval"] == "1w" else 0
        limit = int(q.get("limit", 500))
        last = (int(self.now) - offset) // step * step + offset
        if "endTime" in q:
            last = min(last, (int(q["endTime"]) // 1000 - offset) // step * step + offset)
        first = max(last - (limit - 1) * step, 0)
        if "startTime" in q:
            first = max(-(-int(q["startTime"]) // 1000 // step) * step, 0)
            last = min(last, first + (limit - 1) * step)
        first = max(first, self.listed.get(symbol, 0))
        return [[t * 1000, "100", "200", "50", str(self.close(symbol, t)), "7.5", (t + step) * 1000 - 1, "1", 1, "1", "1", "0"]
                for t in range(first, last + 1, step) if t not in self.missing]

    def trading_day(self, q):
        names = json.loads(q["symbols"])
        assert 0 < len(names) <= 100 and q["type"] == "MINI"
        start = int(self.now) // DAY * DAY
        return [{"symbol": s, "openTime": (start - self.day_lag) * 1000,
                 "openPrice": self.day_open.get(s, "88")} for s in names]

    async def __call__(self, request):
        path, q = request.url.path.removeprefix("/api/v3/"), dict(request.url.params)
        self.calls.append((request.url.host, path, q))
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            await asyncio.sleep(self.delay)
        finally:
            self.active -= 1
        if self.answers:
            status, headers, body = self.answers.pop(0)
            return httpx.Response(status, headers=headers, content=body)
        if path in self.fail or q.get("symbol") in self.fail:
            return httpx.Response(500)
        body = {"exchangeInfo": lambda: {"symbols": self.info}, "ticker/24hr": lambda: self.ticker,
                "ticker/tradingDay": lambda: self.trading_day(q),
                "klines": lambda: self.bars(q)}[path]()
        return httpx.Response(200, json=body, headers=self.headers)

    def count(self, path):
        return sum(c[1] == path for c in self.calls)


@pytest.fixture
def fake():
    return FakeBinance()


def service(fake):
    async def sleep(seconds):  # waiting moves the fake clock instead of the real one
        fake.now += max(seconds, 0)
        await asyncio.sleep(0)
    now = lambda: fake.now
    return md.MarketData(md.BinanceClient(httpx.MockTransport(fake), now), now, sleep)


@pytest.fixture
def web(fake, monkeypatch):
    svc = service(fake)
    monkeypatch.setattr(md, "service", svc)
    app = FastAPI()
    app.include_router(md.router)
    with TestClient(app) as client:  # one event loop for the whole test
        client.svc = svc
        yield client


def unpack(body):
    return json.loads(gzip.decompress(body))


def reference_rsi(closes, period=14):
    """calculateRsiData of TradingChart.jsx, written out as in the original; last value."""
    if len(closes) <= period:
        return None
    gain = loss = 0.0
    value = None
    for i in range(1, len(closes)):
        delta = closes[i] - closes[i - 1]
        g, l = max(delta, 0), max(-delta, 0)
        if i <= period:
            gain += g / period
            loss += l / period
            if i < period:
                continue
        else:
            gain = (gain * (period - 1) + g) / period
            loss = (loss * (period - 1) + l) / period
        value = 100 if loss == 0 else 100 - 100 / (1 + gain / loss)
    return round(value, 4)


def scan_of(closes, first_hour=0, at=0.0):
    return md.merge_hourly(None, [(first_hour + i, c) for i, c in enumerate(closes)], at)


def rsi_of(closes):
    """RSI through the scan code, one close per 4H bar."""
    scan = md.merge_hourly(None, [(4 * i, c) for i, c in enumerate(closes)], 0.0)
    return md.rsi_value(md.rsi_step(scan.before, closes[-1])) if scan.before else None


# ----------------------------------------------------------------------- RSI
def test_rsi_matches_published_wilder_example():
    closes = [44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42, 45.84, 46.08, 45.89, 46.03, 45.61, 46.28,
              46.28, 46.00, 46.03, 46.41, 46.22, 45.64]
    assert rsi_of(closes[:15]) == pytest.approx(70.46, abs=0.01)
    assert rsi_of(closes[:16]) == pytest.approx(66.25, abs=0.01)
    assert rsi_of(closes) == pytest.approx(57.92, abs=0.01)


def test_rsi_equals_chart_formula_for_every_length():
    rnd = random.Random(5)
    closes = [100.0]
    while len(closes) < 170:
        closes.append(closes[-1] * (1 + rnd.uniform(-0.03, 0.03)))
    for n in range(1, len(closes) + 1):
        assert rsi_of(closes[:n]) == reference_rsi(closes[:n]), n


def test_rsi_needs_fifteen_bars_and_handles_one_sided_series():
    assert rsi_of([float(i + 1) for i in range(14)]) is None
    assert rsi_of([float(i + 1) for i in range(15)]) == 100
    assert rsi_of([float(40 - i) for i in range(15)]) == 0
    assert rsi_of([5.0] * 30) == 100  # no loss at all: the chart shows 100 as well


def test_window_is_long_enough_that_the_rsi_equals_a_1000_bar_chart():
    rnd = random.Random(9)
    closes = [50.0]
    while len(closes) < 4000:
        closes.append(closes[-1] * (1 + rnd.uniform(-0.02, 0.02)))
    scan = scan_of(closes)
    assert len(scan.hours) == md.SCAN_BARS
    ours = md.rsi_value(md.rsi_step(scan.before, closes[-1]))
    assert ours == pytest.approx(reference_rsi(closes[3::4]), abs=0.001)


# --------------------------------------------------------- aggregation, merge
def test_4h_bars_are_utc_aligned_and_take_the_last_hour():
    # starts at 03:00: that hour alone is the 00:00 bar
    assert md.four_hour_closes([3, 4, 5, 6, 7, 8], [1, 2, 3, 4, 5, 6]) == [(0, 1), (1, 5), (2, 6)]
    # hours 5..12 missing: bar 2 does not exist, nothing is invented
    assert md.four_hour_closes([4, 13, 14], [1, 2, 3]) == [(1, 1), (3, 3)]


def test_merge_replaces_running_bar_and_appends():
    scan = md.merge_hourly(None, [(10, 1.0), (11, 2.0), (12, 3.0)], 0)
    merged = md.merge_hourly(scan, [(12, 3.5), (13, 4.0)], 1)
    assert list(merged.hours) == [10, 11, 12, 13] and list(merged.closes) == [1.0, 2.0, 3.5, 4.0]
    assert list(scan.closes) == [1.0, 2.0, 3.0]  # snapshots held by a worker thread do not change
    assert md.merge_hourly(scan, [], 1) is scan and md.merge_hourly(None, [], 1) is None


def test_incremental_merge_equals_full_load():
    rnd = random.Random(2)
    closes = [rnd.uniform(90, 110) for _ in range(900)]
    scan = scan_of(closes[:600])
    for upto in (601, 602, 650, 900):
        have = scan.hours[-1]
        scan = md.merge_hourly(scan, [(h, closes[h]) for h in range(have - 1, upto)], 0)
    full = scan_of(closes)
    assert list(scan.hours) == list(full.hours) and list(scan.closes) == list(full.closes)
    assert scan.before == full.before and scan.bucket == full.bucket


def test_live_price_moves_the_running_bar_only():
    closes = [100 + math.sin(i) * 5 for i in range(200)]  # last hour 199 = last hour of 4H bar 49
    scan = scan_of(closes, at=199.5 * HOUR)
    four = [c for _, c in md.four_hour_closes(range(200), closes)]

    rsi, spark = md.live_indicators(scan, 123.0, 199.6 * HOUR)
    assert rsi == reference_rsi(four[:-1] + [123.0]) and spark == closes[-24:-1] + [123.0]
    # next hour, new 4H bar: the last known close finishes the old one
    rsi, spark = md.live_indicators(scan, 123.0, 200.1 * HOUR)
    assert rsi == reference_rsi(four + [123.0]) and spark == closes[-23:] + [123.0]
    # a price much older or newer than the scan is not mixed in
    for t in (190 * HOUR, 230 * HOUR):
        rsi, spark = md.live_indicators(scan, 123.0, t)
        assert rsi == reference_rsi(four) and spark == closes[-24:]


# ------------------------------------------------------------------- parsing
def test_universe_filter():
    rows = [info_row("SOLUSDT"), info_row("PEPEUSDT", "0.00000001"), info_row("1INCHUSDT", "0.00010000"),
            info_row("BIGUSDT", "1.00000000"), info_row("USTCUSDT"), info_row("PAXGUSDT"),
            info_row("OLDUSDT", status="BREAK"), info_row("SOLBTC", quote="BTC"), info_row("NOSPOTUSDT", spot=False),
            info_row("币安人生USDT"), info_row("A-BUSDT"), info_row("solUSDT")]
    rows += [info_row(b + "USDT") for b in ("USDC", "FDUSD", "TUSD", "EUR", "EURI", "USD1", "USDE", "USDS", "XUSD",
                                            "BFUSD", "RWUSD", "U", "RLUSD", "KGST", "TRY", "BRL")]
    out = md.parse_universe(json.dumps({"rateLimits": [{"limit": 1}], "symbols": rows}).encode())
    assert {s: v[:2] for s, v in out.items()} == {"SOLUSDT": ("SOL", 2), "PEPEUSDT": ("PEPE", 8), "1INCHUSDT": ("1INCH", 4), "BIGUSDT": ("BIG", 0),
                   "USTCUSDT": ("USTC", 2), "PAXGUSDT": ("PAXG", 2)}
    with pytest.raises(ValueError):
        md.parse_universe(b'{"symbols": []}')


def test_prices_survive_new_listings_and_garbage():
    names = ["OK", "NOOPEN", "ZERO", "NAN", "INF", "EMPTY", "NOHIGH"]
    rows = [ticker_row("OK"), ticker_row("NOOPEN", opened="0.00000000"), ticker_row("ZERO", last="0.00000000"),
            ticker_row("NAN", last="NaN"), ticker_row("INF", last="Infinity"), {"symbol": "EMPTY"},
            ticker_row("NOHIGH", high="0", low="NaN", quote="NaN"), ticker_row("OTHER")]
    out = md.parse_prices(json.dumps(rows).encode(), frozenset(names))
    assert set(out) == {"OK", "NOOPEN", "NOHIGH"}
    assert out["NOHIGH"][1:] == (110, 110, 0)
    body = md.build_coins({n: md.Listing(n, 2) for n in names}, out, {}, 1.0, False, None)
    json.loads(gzip.decompress(body), parse_constant=lambda c: pytest.fail(c))


# ------------------------------------------------------------ /coins contract
def test_coins_contract(fake, web):
    web.portal.call(web.svc.scan)
    res = web.get("/api/markets/coins")
    assert res.status_code == 200 and res.headers["cache-control"] == "no-store"
    assert res.headers["content-encoding"] == "gzip" and "Accept-Encoding" in res.headers["vary"]
    doc = res.json()
    assert set(doc) == {"as_of", "stale", "rsi_as_of", "count", "coins"}
    assert doc["stale"] is False and doc["as_of"] == int(web.svc.prices_at) and doc["rsi_as_of"] >= NOW
    assert doc["count"] == 3 and [c["symbol"] for c in doc["coins"]] == ["BTCUSDT", "ETHUSDT", "SOLUSDT"]
    sol = doc["coins"][2]
    before_midnight = fake.close("SOLUSDT", NOW // DAY * DAY - HOUR)
    assert {k: sol[k] for k in ("symbol", "base", "price", "change", "high", "low", "volume", "decimals")} == {
        "symbol": "SOLUSDT", "base": "SOL", "price": 110, "change": round((110 / before_midnight - 1) * 100, 2), "high": 120, "low": 90,
        "volume": 10 ** 7, "decimals": 2}
    assert set(sol) == {"symbol", "base", "price", "change", "high", "low", "volume", "decimals", "rsi", "spark"}
    assert len(sol["spark"]) == 24 and sol["spark"][-1] == 110
    hour = NOW // HOUR
    closes = [fake.close("SOLUSDT", h * HOUR) for h in range(hour - md.SCAN_BARS + 1, hour + 1)]
    four = [c for _, c in md.four_hour_closes(range(hour - md.SCAN_BARS + 1, hour + 1), closes)]
    assert sol["rsi"] == round(reference_rsi(four[:-1] + [110.0]), 1)
    assert sol["spark"][:-1] == [round(c, 2) for c in closes[-24:-1]]


def test_coins_before_the_first_scan_and_for_a_new_listing(fake, web):
    doc = web.get("/api/markets/coins").json()
    assert doc["rsi_as_of"] is None and all(c["rsi"] is None and c["spark"] is None for c in doc["coins"])
    fake.listed = {"SOLUSDT": (NOW // HOUR - 9) * HOUR, "ETHUSDT": NOW // HOUR * HOUR}
    web.portal.call(web.svc.scan)
    by = {c["symbol"]: c for c in web.get("/api/markets/coins").json()["coins"]}
    assert by["SOLUSDT"]["rsi"] is None and len(by["SOLUSDT"]["spark"]) == 10
    assert by["ETHUSDT"]["rsi"] is None and by["ETHUSDT"]["spark"] is None
    assert by["BTCUSDT"]["rsi"] is not None


# ------------------------------------------------------------- change today
def changes(web):
    return {c["base"]: c["change"] for c in web.get("/api/markets/coins").json()["coins"]}


def test_change_counts_from_midnight_utc_before_any_scan(fake, web):
    fake.day_open = {"BTCUSDT": "100", "ETHUSDT": "0.00000000"}  # ETH has not traded today
    assert changes(web) == {"BTC": 10, "ETH": None, "SOL": 25}
    fake.now += md.PRICE_TTL
    changes(web)
    assert fake.count("ticker/tradingDay") == 1  # once a day, not with every price refresh
    fake.day_open["ETHUSDT"] = "220"
    fake.now += md.DAY_RETRY
    assert changes(web)["ETH"] == -50
    assert json.loads(fake.calls[-1][2]["symbols"]) == ["ETHUSDT"]  # only the missing one is asked again


def test_a_new_day_starts_over_and_never_uses_yesterdays_open(fake, web):
    midnight = (NOW // DAY + 1) * DAY
    fake.now = midnight - 20
    assert changes(web)["BTC"] == 25
    fake.now, fake.day_lag = midnight + 11, DAY  # Binance still sends the old day
    assert changes(web) == {"BTC": None, "ETH": None, "SOL": None}
    assert web.svc.day_open("BTCUSDT") is None
    fake.now, fake.day_lag, fake.day_open = midnight + 45, 0, {"BTCUSDT": "110"}
    assert changes(web)["BTC"] == 0 and web.svc.day_open("BTCUSDT") == 110


def test_last_close_before_midnight_wins_once_it_has_settled(fake, web):
    midnight = (NOW // DAY + 1) * DAY
    fake.now = midnight - 100
    web.portal.call(web.svc.scan)            # holds a 23:00 bar that is still running
    fake.now = midnight + 1
    assert web.svc.day_open("BTCUSDT") is None
    changes(web)
    assert web.svc.day_open("BTCUSDT") in (None, 88)
    fake.now = midnight + 40
    changes(web)
    web.portal.call(web.svc.scan)
    close = fake.close("BTCUSDT", midnight - HOUR)
    assert web.svc.day_open("BTCUSDT") == close
    assert changes(web)["BTC"] == round((110 / close - 1) * 100, 2)


def test_missing_daily_opens_do_not_hide_the_prices(fake, web):
    fake.fail.add("ticker/tradingDay")
    doc = web.get("/api/markets/coins").json()
    assert doc["count"] == 3 and all(c["change"] is None and c["price"] == 110 for c in doc["coins"])


def test_daily_opens_are_read_in_batches():
    fake = FakeBinance([f"C{i}USDT" for i in range(250)])
    svc = service(fake)

    async def go():
        await svc.coins()
        await svc.stop()
    asyncio.run(go())
    assert fake.count("ticker/tradingDay") == 3 and len(svc.day_opens) == 250


def test_plain_body_for_clients_without_gzip(web):
    for header in ("identity", "gzip;q=0", "br"):
        res = web.get("/api/markets/coins", headers={"Accept-Encoding": header})
        assert "content-encoding" not in res.headers and res.json()["count"] == 3


def test_app_gzip_middleware_does_not_encode_twice(fake, monkeypatch):
    from fastapi.middleware.gzip import GZipMiddleware
    monkeypatch.setattr(md, "service", service(fake))
    app = FastAPI()
    app.add_middleware(GZipMiddleware, minimum_size=10)
    app.include_router(md.router)
    with TestClient(app) as c:
        res = c.get("/api/markets/klines?symbol=SOLUSDT&interval=1h")
        assert res.headers["content-encoding"] == "gzip" and len(res.json()["candles"]) == 1000


def test_prices_are_shared_then_refreshed(fake, web):
    web.get("/api/markets/coins")
    web.get("/api/markets/coins")
    assert fake.count("ticker/24hr") == 1 and fake.count("exchangeInfo") == 1
    fake.now += md.PRICE_TTL
    fake.ticker[2]["lastPrice"] = "111"
    assert web.get("/api/markets/coins").json()["coins"][2]["price"] == 111
    assert fake.count("ticker/24hr") == 2


def test_stale_prices_and_recovery(fake, web):
    first = web.get("/api/markets/coins").json()
    fake.fail.add("ticker/24hr")
    fake.now += 30
    doc = web.get("/api/markets/coins").json()
    assert doc["stale"] is False and doc["as_of"] == first["as_of"]
    calls = len(fake.calls)
    web.get("/api/markets/coins")
    assert len(fake.calls) == calls  # cooling down, not hammering
    fake.now += 31
    doc = web.get("/api/markets/coins").json()
    assert doc["stale"] is True and doc["as_of"] == first["as_of"] and doc["count"] == 3
    fake.fail.clear()
    fake.now += 10
    doc = web.get("/api/markets/coins").json()
    assert doc["stale"] is False and doc["as_of"] == int(fake.now)


def test_garbage_from_upstream_keeps_the_last_prices(fake, web):
    web.get("/api/markets/coins")
    fake.now += 100
    fake.answers = [(200, {}, b"<html>")]
    doc = web.get("/api/markets/coins").json()
    assert doc["stale"] is True and doc["count"] == 3


@pytest.mark.parametrize("path", ["exchangeInfo", "ticker/24hr"])
def test_503_only_without_any_data(fake, web, path):
    fake.fail.add(path)
    for _ in range(2):  # the second one is answered from the cool-down
        res = web.get("/api/markets/coins")
        assert res.status_code == 503 and res.json() == {"detail": md.UNAVAILABLE}
    fake.fail.clear()
    fake.now += md.FAILURE_COOLDOWN
    assert web.get("/api/markets/coins").status_code == 200


def test_slow_refresh_serves_the_old_prices(fake, web, monkeypatch):
    web.get("/api/markets/coins")
    monkeypatch.setattr(md, "MAX_WAIT_WITH_OLD_DATA", 0.01)
    fake.delay, fake.now = 0.3, fake.now + 20
    assert web.get("/api/markets/coins").json()["as_of"] == NOW


# --------------------------------------------------------------------- klines
def test_klines_contract_and_paging(fake, web):
    fake.listed["SOLUSDT"] = first = (NOW // 14400 - 2499) * 14400  # 2500 4H bars
    times, end, more = [], None, []
    while True:
        url = "/api/markets/klines?symbol=SOLUSDT&interval=4h" + (f"&end_time={end}" if end else "")
        doc = web.get(url).json()
        assert set(doc) == {"symbol", "interval", "as_of", "has_more", "candles"}
        times = [c["time"] for c in doc["candles"]] + times
        more.append(doc["has_more"])
        if not doc["has_more"]:
            break
        end = doc["candles"][0]["time"]
    assert more == [True, True, False]
    assert times == list(range(first, NOW, 14400))
    assert doc["symbol"] == "SOLUSDT" and doc["interval"] == "4h" and doc["as_of"] == NOW
    assert doc["candles"][0] == {"time": first, "open": 100, "high": 200, "low": 50,
                                 "close": fake.close("SOLUSDT", first), "volume": 7.5}


@pytest.mark.parametrize("interval", list(md.INTERVALS))
def test_end_time_is_exclusive_for_every_interval(web, interval):
    latest = web.get(f"/api/markets/klines?symbol=BTCUSDT&interval={interval}&limit=20").json()["candles"]
    assert len(latest) == 20 and latest[-1]["time"] + STEPS[interval] > NOW
    t = latest[10]["time"]
    for end, last in ((t, 9), (t + 1, 10), (t - 1, 9), (t + STEPS[interval], 10)):
        doc = web.get(f"/api/markets/klines?symbol=BTCUSDT&interval={interval}&limit=5&end_time={end}").json()
        assert doc["candles"] == latest[last - 4:last + 1] and doc["has_more"] is True


def test_weekly_bars_open_on_monday(web):
    import datetime as dt
    for c in web.get("/api/markets/klines?symbol=ETHUSDT&interval=1w&limit=3").json()["candles"]:
        assert dt.datetime.fromtimestamp(c["time"], dt.timezone.utc).strftime("%a %H:%M") == "Mon 00:00"


def test_has_more_is_exact_below_the_maximum(fake, web):
    fake.listed["SOLUSDT"] = (NOW // HOUR - 9) * HOUR
    for limit, more in ((9, True), (10, False), (1000, False)):
        doc = web.get(f"/api/markets/klines?symbol=SOLUSDT&interval=1h&limit={limit}").json()
        assert doc["has_more"] is more and len(doc["candles"]) == min(limit, 10)
    before = web.get(f"/api/markets/klines?symbol=SOLUSDT&interval=1h&end_time={NOW - 86400}").json()
    assert before["candles"] == [] and before["has_more"] is False


@pytest.mark.parametrize("query,status,word", [
    ("symbol=NOPEUSDT&interval=1h", 404, "symbol"),
    ("symbol=USDCUSDT&interval=1h", 404, "symbol"),
    ("symbol=SOL&interval=1h", 404, "symbol"),
    ("symbol=SOLUSDT%26x%3D1&interval=1h", 404, "symbol"),
    ("symbol=" + "A" * 3000 + "USDT&interval=1h", 404, "symbol"),
    ("interval=1h", 422, "symbol"),
    ("symbol=SOLUSDT", 422, "interval"),
    ("symbol=SOLUSDT&interval=5m", 422, "interval"),
    ("symbol=SOLUSDT&interval=1M", 422, "interval"),
    ("symbol=SOLUSDT&interval=1h&limit=0", 422, "limit"),
    ("symbol=SOLUSDT&interval=1h&limit=1001", 422, "limit"),
    ("symbol=SOLUSDT&interval=1h&limit=abc", 422, "limit"),
    ("symbol=SOLUSDT&interval=1h&limit=-5", 422, "limit"),
    ("symbol=SOLUSDT&interval=1h&end_time=abc", 422, "end_time"),
    ("symbol=SOLUSDT&interval=1h&end_time=0", 422, "end_time"),
    ("symbol=SOLUSDT&interval=1h&end_time=1.5e9", 422, "end_time"),
    (f"symbol=SOLUSDT&interval=1h&end_time={NOW * 1000}", 422, "end_time"),
])
def test_klines_validation(fake, web, query, status, word):
    res = web.get("/api/markets/klines?" + query)
    assert res.status_code == status
    assert isinstance(res.json()["detail"], str) and word in res.json()["detail"]
    assert fake.count("klines") == 0


def test_symbol_delisted_since_the_last_refresh_is_404(fake, web):
    web.get("/api/markets/coins")
    fake.answers = [(400, {}, b'{"code":-1121,"msg":"Invalid symbol."}')]
    assert web.get("/api/markets/klines?symbol=SOLUSDT&interval=1h").status_code == 404
    fake.answers = [(400, {}, b'{"code":-1100,"msg":"Illegal characters"}')]
    assert web.get("/api/markets/klines?symbol=SOLUSDT&interval=1h").status_code == 503


def test_klines_cache_lifetimes(fake, web):
    latest = "/api/markets/klines?symbol=SOLUSDT&interval=1h"
    old = latest + f"&end_time={NOW - 10 * HOUR}"
    for url, ttl in ((latest, md.LATEST_TTL), (old, md.HISTORY_TTL)):
        n = fake.count("klines")
        web.get(url)
        fake.now += ttl - 1
        web.get(url)
        assert fake.count("klines") == n + 1
        fake.now += 1
        web.get(url)
        assert fake.count("klines") == n + 2
    # any end_time inside one bar is the same page, one beyond the running bar is the latest page
    n = fake.count("klines")
    web.get(old + "")
    base = (int(fake.now) // HOUR - 50) * HOUR
    for end in (base + 1, base + 100, base + HOUR):
        web.get(latest + f"&end_time={end}")
    assert fake.count("klines") == n + 1
    assert web.get(latest + f"&end_time={int(fake.now) + HOUR}").json()["candles"][-1]["time"] == fake.now // HOUR * HOUR


def test_page_ending_with_a_just_closed_bar_is_kept_briefly(fake, web):
    fake.now = NOW // HOUR * HOUR + 5
    end = NOW // HOUR * HOUR
    web.get(f"/api/markets/klines?symbol=SOLUSDT&interval=1h&end_time={end}")
    assert [p.ttl for p in web.svc.pages.values()] == [md.LATEST_TTL]


def test_klines_when_upstream_fails(fake, web):
    latest = "/api/markets/klines?symbol=SOLUSDT&interval=1h"
    old = latest + f"&end_time={NOW - 10 * HOUR}"
    assert web.get(latest).status_code == web.get(old).status_code == 200
    fake.fail.add("klines")
    fake.now += 290
    res = web.get(latest)
    assert res.status_code == 200 and res.json()["as_of"] == NOW
    fake.now += 11
    res = web.get(latest)
    assert res.status_code == 503 and res.json() == {"detail": md.UNAVAILABLE}
    fake.now += 3600
    assert web.get(old).status_code == 200  # closed bars do not age
    assert web.get("/api/markets/klines?symbol=BTCUSDT&interval=1h").status_code == 503


def test_page_cache_is_capped_and_drops_the_least_recent(fake):
    async def go():
        svc = service(fake)
        await svc.klines("SOLUSDT", "1h", 1, None)
        for limit in range(2, md.MAX_PAGES + 20):
            await svc.klines("SOLUSDT", "1h", 1, None)
            await svc.klines("SOLUSDT", "1h", limit, None)
        assert len(svc.pages) == md.MAX_PAGES
        assert ("SOLUSDT", "1h", 1, None) in svc.pages and ("SOLUSDT", "1h", 2, None) not in svc.pages
        assert fake.count("klines") == md.MAX_PAGES + 19
        await svc.stop()
    asyncio.run(go())


def test_malformed_candles_are_dropped():
    good = [HOUR * 1000, "1", "2", "0.5", "1.5", "3"]
    rows = [[2 * HOUR * 1000, "1", "NaN", "1", "1", "1"], good, [3 * HOUR * 1000, "0", "1", "1", "1", "1"],
            [4 * HOUR * 1000, "1", "1", "1", "1", "Infinity"]]
    candles, received = md.parse_candles(json.dumps(rows).encode(), None)
    assert [c["time"] for c in candles] == [HOUR, 4 * HOUR] and candles[1]["volume"] == 0 and received == 4
    assert md.parse_hourly(json.dumps(rows).encode()) == [(1, 1.5), (2, 1.0), (3, 1.0), (4, 1.0)]


# ------------------------------------------------------------- single-flight
def test_concurrent_readers_share_one_request(fake):
    async def go():
        svc = service(fake)
        fake.delay = 0.02
        bodies = await asyncio.gather(*(svc.coins() for _ in range(20)))
        assert len(set(bodies)) == 1
        await asyncio.gather(*(svc.klines("SOLUSDT", "4h", 1000, None) for _ in range(20)))
        assert [fake.count(p) for p in ("exchangeInfo", "ticker/24hr", "klines")] == [1, 1, 1]
        # one caller giving up does not break the others
        fake.now += 20
        gone, stays = (asyncio.ensure_future(svc.klines("BTCUSDT", "4h", 1000, None)) for _ in range(2))
        await asyncio.sleep(0.005)
        gone.cancel()
        assert unpack(await stays)["symbol"] == "BTCUSDT" and fake.count("klines") == 2
        assert not svc._flights
        await svc.stop()
    asyncio.run(go())


# ------------------------------------------------------- hosts, rate limits
def test_falls_back_to_the_second_host_and_remembers(fake):
    async def go():
        client = service(fake).client
        fake.answers = [(502, {}, b"")]
        await client.get("ticker/24hr", {})
        await client.get("ticker/24hr", {})
        fake.now += md.FALLBACK_HOLD
        await client.get("ticker/24hr", {})
        first, second = "data-api.binance.vision", "api.binance.com"
        assert [c[0] for c in fake.calls] == [first, second, second, first]
        await client.close()
    asyncio.run(go())


def test_connection_errors_are_upstream_errors():
    def refuse(request):
        raise httpx.ConnectError("no route")
    async def go():
        client = md.BinanceClient(httpx.MockTransport(refuse))
        with pytest.raises(md.UpstreamError):
            await client.get("klines", {})
        assert client.requests == 2
        await client.close()
    asyncio.run(go())


@pytest.mark.parametrize("status,header,seconds", [(429, "17", 17), (418, "900", 900), (429, None, 60), (418, "x", 300),
                                                   (429, "nan", 60), (429, "0", 1), (418, "99999999", md.MAX_BACKOFF)])
def test_rate_limit_pauses_everything(fake, web, status, header, seconds):
    web.get("/api/markets/coins")
    fake.answers = [(status, {"Retry-After": header} if header else {}, b"")]
    calls = len(fake.calls)
    assert web.get("/api/markets/klines?symbol=SOLUSDT&interval=1h").status_code == 503
    assert len(fake.calls) == calls + 1  # the other host shares the limit: not tried
    assert web.svc.client.pause_left() == seconds
    fake.now += seconds - 0.5
    assert web.get("/api/markets/coins").json()["count"] == 3  # old prices still served
    assert web.get("/api/markets/klines?symbol=BTCUSDT&interval=1h").status_code == 503
    assert len(fake.calls) == calls + 1
    fake.now += 6
    assert web.get("/api/markets/klines?symbol=SOLUSDT&interval=1h").status_code == 200


def test_pauses_before_binance_has_to_refuse(fake):
    async def go():
        svc = service(fake)
        fake.now = NOW + 20
        fake.headers = {"x-mbx-used-weight-1m": str(md.WEIGHT_SOFT_LIMIT)}
        await svc.client.get("ticker/24hr", {})
        assert svc.client.pause_left() == 41  # until the next minute
        with pytest.raises(md.UpstreamPaused):
            await svc.client.get("ticker/24hr", {})
        await svc.stop()
    asyncio.run(go())


# ----------------------------------------------------------------------- scan
def many(n):
    return FakeBinance([f"C{i:03d}USDT" for i in range(n)])


def hourly(fake):
    return [c[2] for c in fake.calls if c[1] == "klines" and c[2]["interval"] == "1h"]


def test_first_scan_loads_everything_then_only_new_bars():
    async def go():
        fake = many(40)
        svc = service(fake)
        fake.delay = 0.001
        assert await svc.scan() is True
        first = hourly(fake)
        assert len(first) == 40 and all(q["limit"] == str(md.SCAN_BARS) and "startTime" not in q for q in first)
        assert [q["symbol"] for q in first[:3]] == ["C000USDT", "C001USDT", "C002USDT"]  # most traded first
        assert 1 < fake.peak <= md.SCAN_CONCURRENCY <= 6
        assert svc.rsi_as_of and all(len(s.hours) == md.SCAN_BARS for s in svc.scans.values())

        fake.calls.clear()
        fake.now, fake.revision = NOW + 2 * HOUR, 4
        await svc.scan()
        later = hourly(fake)
        assert len(later) == 40 and all(int(q["limit"]) <= 6 for q in later)
        hour = int(fake.now) // HOUR
        for symbol, scan in svc.scans.items():
            assert list(scan.hours) == list(range(hour - md.SCAN_BARS + 1, hour + 1))
            assert list(scan.closes) == [fake.close(symbol, h * HOUR) for h in scan.hours]
        assert svc.memory_bytes() < 40 * md.SCAN_BARS * 12 + 50_000
        await svc.stop()
    asyncio.run(go())


@pytest.mark.parametrize("hours,full", [(1, False), (30, False), (300, False), (400, True), (2000, True)])
def test_scan_catches_up_after_a_gap(fake, hours, full):
    async def go():
        svc = service(fake)
        await svc.scan()
        fake.calls.clear()
        fake.now = NOW + hours * HOUR
        fake.missing = {(NOW // HOUR - 3) * HOUR}
        await svc.scan()
        q = next(c[2] for c in fake.calls if c[1] == "klines")
        assert ("startTime" not in q) is full
        hour = int(fake.now) // HOUR
        scan = svc.scans["SOLUSDT"]
        assert scan.hours[-1] == hour and len(scan.hours) >= md.SCAN_BARS - 1
        for h, c in zip(scan.hours, scan.closes):
            assert c == fake.close("SOLUSDT", h * HOUR)
        await svc.stop()
    asyncio.run(go())


def test_one_failing_coin_does_not_stop_the_scan(caplog):
    async def go():
        fake = many(30)
        fake.fail.add("C007USDT")
        svc = service(fake)
        assert await svc.scan() is True
        assert len(svc.scans) == 29 and "C007USDT" not in svc.scans and svc.rsi_as_of
        doc = unpack(await svc.coins())
        assert next(c for c in doc["coins"] if c["symbol"] == "C007USDT")["rsi"] is None
        fake.fail.clear()
        await svc.scan()
        assert len(svc.scans["C007USDT"].hours) == md.SCAN_BARS
        await svc.stop()
    with caplog.at_level(logging.WARNING):
        asyncio.run(go())
    assert "C007USDT" in caplog.text


def test_scan_gives_up_when_binance_is_down_and_retries_soon():
    async def go():
        fake = many(100)
        fake.fail.add("klines")
        svc = service(fake)
        assert await svc.scan() is False
        assert fake.count("klines") <= 2 * (md.SCAN_OUTAGE + md.SCAN_CONCURRENCY)
        assert svc.rsi_as_of is None and svc.scan_due() == pytest.approx(fake.now + md.SCAN_RETRY)
        fake.fail = {"exchangeInfo"}
        fresh = service(fake)
        assert await fresh.scan() is False and fresh.scan_due() == fake.now + md.SCAN_RETRY
        await svc.stop()
        await fresh.stop()
    asyncio.run(go())


def test_scan_waits_out_a_rate_limit_and_finishes():
    async def go():
        fake = many(20)
        svc = service(fake)
        await svc.ensure_prices()
        fake.answers = [(429, {"Retry-After": "30"}, b"")]
        assert await svc.scan() is True
        assert len(svc.scans) == 20 and fake.now >= NOW + 30
        await svc.stop()
    asyncio.run(go())


def test_scan_requests_are_spaced():
    async def go():
        fake = many(20)
        svc = service(fake)
        svc.sleep = asyncio.sleep
        await svc.ensure_prices()
        started = time.monotonic()
        await svc.scan()
        assert time.monotonic() - started >= 19 * md.SCAN_SPACING  # not one burst
        await svc.stop()
    asyncio.run(go())


def test_scan_pacing(fake):
    svc = service(fake)
    start = svc._scan_started = NOW + 60
    assert svc.scan_due() == start + 1800  # nobody looks
    svc.last_read = NOW
    assert svc.scan_due() == start + 300
    fake.now = NOW + 899
    assert svc.scan_due() == start + 300
    svc._scan_started = NOW + 1700  # a 30m bar closes before the next regular scan
    assert svc.scan_due() == NOW + 1800 + md.FRAME_SETTLE
    fake.now = NOW + 900
    svc._scan_started = start
    assert svc.scan_due() == start + 1800


def test_background_loop_starts_late_and_speeds_up_for_readers(fake):
    async def go():
        svc = service(fake)
        starts = []
        async def scan():
            starts.append(fake.now - NOW)
            svc._scan_started = fake.now
            if len(starts) == 2:
                raise RuntimeError("boom")  # must not end the loop
            svc._scan_due_at = None
        svc.scan = scan
        svc.start()
        svc.start()  # a second start is harmless
        while len(starts) < 3:
            await asyncio.sleep(0)
        assert starts[0] == md.SCAN_START_DELAY
        assert starts[1] == starts[0] + 1800 and starts[2] == starts[1] + md.SCAN_RETRY
        svc.last_read = fake.now
        while len(starts) < 4:
            await asyncio.sleep(0)
        assert starts[3] == starts[2] + 300
        await svc.stop()
        assert svc._task is None
    asyncio.run(go())


def test_delisted_coins_leave_and_failed_universe_refresh_keeps_the_list(fake):
    async def go():
        svc = service(fake)
        await svc.scan()
        fake.now += md.UNIVERSE_TTL
        fake.fail.add("exchangeInfo")
        await svc.ensure_universe()
        assert len(svc.universe) == 3
        await svc.ensure_universe()
        n = fake.count("exchangeInfo")
        fake.fail.clear()
        fake.info[2]["status"] = "BREAK"
        fake.now += md.UNIVERSE_RETRY
        await svc.ensure_universe()
        assert fake.count("exchangeInfo") == n + 1
        assert set(svc.universe) == set(svc.scans) == {"BTCUSDT", "ETHUSDT"}
        assert unpack(await svc.coins())["count"] == 2
        await svc.stop()
    asyncio.run(go())


# ------------------------------------------------------------------- app wiring
def test_app_includes_the_routes_and_never_scans_under_pytest():
    import main
    client = TestClient(main.app)
    res = client.get("/api/markets/klines?symbol=SOLUSDT&interval=7m")
    assert res.status_code == 422 and "interval" in res.json()["detail"]
    md.start()
    assert md.service._task is None


def test_httpx_does_not_log_every_scan_request(fake, caplog):
    async def go():
        svc = service(fake)
        await svc.scan()
        await svc.stop()
    with caplog.at_level(logging.INFO):
        asyncio.run(go())
    assert not [r for r in caplog.records if r.name == "httpx"]
    assert "Market scan: 3 coins" in caplog.text
