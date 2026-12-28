"""Screener signals: EMA 25/50/111 and RSI per timeframe, crosses, 7/30 day changes, scheduling."""
import asyncio
import json
import random

import pytest

import market_data as md
import market_indicators as mi
from test_market_data import HOUR, NOW, FakeBinance, info_row, many, reference_rsi, service, unpack

DAY = 86400


@pytest.fixture
def fake():
    return FakeBinance()


def reference_ema(closes, period):
    """Whole EMA series written out plainly; None until there are enough bars."""
    out = [None] * len(closes)
    if len(closes) >= period:
        out[period - 1] = sum(closes[:period]) / period
        for i in range(period, len(closes)):
            out[i] = out[i - 1] + 2 / (period + 1) * (closes[i] - out[i - 1])
    return out


def walk(n, seed=1, step=0.03):
    rnd, out = random.Random(seed), [100.0]
    while len(out) < n:
        out.append(out[-1] * (1 + rnd.uniform(-step, step)))
    return out


def frame_of(closes, bar=60):
    return mi.advance(None, [(i * bar, c) for i, c in enumerate(closes)])


# ---------------------------------------------------------------- indicators
@pytest.mark.parametrize("seed", range(6))
def test_snapshot_matches_the_reference_for_every_length(seed):
    closes = walk(300, seed)
    for n in range(2, 301, 1 if seed == 0 else 7):
        row = mi.snapshot(frame_of(closes[:n]), closes[n - 1])
        for k, period in enumerate(mi.EMA_PERIODS):
            series = reference_ema(closes[:n], period)
            if n < period:
                assert row[k] is row[3 + k] is None
                continue
            assert row[k] == pytest.approx((closes[n - 1] / series[-1] - 1) * 100, abs=0.00051)
            above = [c > e for c, e in zip(closes, series) if e is not None]
            flips = [i for i in range(1, len(above)) if above[i] != above[i - 1]]
            assert row[3 + k] == (len(above) - 1 - flips[-1] if flips else None), (n, period)
        rsi = reference_rsi(closes[:n])
        assert row[6] == (None if rsi is None else round(rsi, 1))


def test_live_price_is_the_running_bar_and_changes_nothing_stored():
    closes = walk(200)
    frame = frame_of(closes)
    for price in (50.0, 500.0):
        assert mi.snapshot(frame, price) == mi.snapshot(frame_of(closes[:-1] + [price]), price)
    up, down = mi.snapshot(frame, 500.0), mi.snapshot(frame, 50.0)
    assert all(d > 0 for d in up[:3]) and all(d < 0 for d in down[:3])
    assert 0 in (up[3], down[3])  # one of the two crosses inside the running bar


def test_sign_is_exact_and_touching_is_not_a_cross():
    frame = frame_of([100.0] * 200)
    assert mi.snapshot(frame, 100.0)[:6] == [0, 0, 0, None, None, None]
    assert mi.snapshot(frame, 100.0001)[:3] == [0.001] * 3
    assert mi.snapshot(frame, 99.9999)[:3] == [-0.001] * 3
    state = mi.Ema(25, 100.0, 1, 4)
    assert mi.ema_step(state, 100.0, 25)[2:] == (1, 5)
    assert mi.ema_step(state, 99.0, 25)[2:] == (-1, 0)


@pytest.mark.parametrize("cuts", [(150, 151, 152, 300), (40, 299, 300), (2, 3, 26, 300)])
def test_adding_bars_later_equals_reading_them_at_once(cuts):
    closes = walk(300, 9)
    bars = [(i * 60, c) for i, c in enumerate(closes)]
    frame = None
    for cut in cuts:
        # the running bar had another price when it was read; overlapping old bars are skipped
        frame = mi.advance(frame, bars[max(0, (frame.bar // 60 if frame else 0) - 3):cut - 1] + [(bars[cut - 1][0], 1.0)])
    assert mi.snapshot(frame, closes[-1]) == mi.snapshot(frame_of(closes), closes[-1])
    assert mi.advance(frame, []) is frame and mi.advance(None, []) is None


def test_500_bars_are_enough_for_the_longest_average():
    for seed in range(5):
        closes = walk(3000, seed)
        full, short = (mi.snapshot(frame_of(c), closes[-1]) for c in (closes, closes[-mi.SEED_BARS - 1:]))
        for a, b in zip(full[:3], short[:3]):
            assert a == pytest.approx(b, abs=0.03)


def test_bad_closes_are_dropped():
    rows = [[60000, "", "", "", "2"], [0, "", "", "", "1"], [120000, "", "", "", "NaN"], [180000, "", "", "", "0"]]
    assert mi.parse_closes(json.dumps(rows).encode()) == [(0, 1.0), (60, 2.0)]


# --------------------------------------------------------------------- stocks
def test_tokenized_stocks_are_left_out_and_coins_ending_in_b_stay():
    def row(symbol, low, high):
        out = info_row(symbol)
        out["filters"].append({"filterType": "PERCENT_PRICE_BY_SIDE", "bidMultiplierUp": "1.1",
                               "bidMultiplierDown": low, "askMultiplierUp": high, "askMultiplierDown": "0.9"})
        return out
    rows = [row("NVDABUSDT", "0.8", "1.2"), row("BNBUSDT", "0.5", "2"), row("ARBUSDT", "0.5", "2"),
            row("XAUTUSDT", "0.8", "1.2"), info_row("SHIBUSDT")]
    out = md.parse_universe(json.dumps({"symbols": rows}).encode())
    assert set(out) == {"BNBUSDT", "ARBUSDT", "XAUTUSDT", "SHIBUSDT"}
    assert all(v.decimals == 2 for v in out.values())


# ------------------------------------------------------------------- service
def frame_calls(fake):
    return [c[2] for c in fake.calls if c[1] == "klines" and c[2]["interval"] != "1h"]


def expected(fake, symbol, tf, price):
    step, offset = md.INTERVALS[tf], md.WEEK_OFFSET if tf == "1w" else 0
    last = (int(fake.now) - offset) // step * step + offset
    closes = [fake.close(symbol, t) for t in range(last - 900 * step, last, step) if t >= 0] + [price]
    row = [(price / reference_ema(closes, p)[-1] - 1) * 100 for p in mi.EMA_PERIODS]
    return row, reference_rsi(closes)


def test_signals_contract_and_values(fake):
    async def go():
        svc = service(fake)
        await svc.scan()
        plain, doc = unpack(await svc.coins()), unpack(await svc.coins(True))
        assert "signals_as_of" not in plain and "tf" not in plain["coins"][0]
        assert doc["signals_as_of"] and doc["signals_loaded"] == 100
        for a, b in zip(plain["coins"], doc["coins"]):
            assert a == {k: b[k] for k in a}
            assert list(b["tf"]) == list(mi.TIMEFRAMES)
            assert b["tf"]["4h"][6] == b["rsi"]
            for tf, row in b["tf"].items():
                gaps, rsi = expected(fake, b["symbol"], tf, b["price"])
                assert row[:3] == pytest.approx(gaps, abs=0.02), (b["symbol"], tf)
                if tf != "4h":  # that one comes from the hourly closes, which the fake does not align with
                    assert row[6] == pytest.approx(rsi, abs=0.11)
            for days, key in ((7, "change7"), (30, "change30")):
                then = fake.close(b["symbol"], (int(svc.prices_at - days * DAY) // HOUR - 1) * HOUR)
                assert b[key] == pytest.approx((b["price"] / then - 1) * 100, abs=0.006)
        await svc.stop()
    asyncio.run(go())


def test_only_closed_bars_cause_requests():
    async def go():
        fake = many(5)
        svc = service(fake)
        await svc.scan()
        first = frame_calls(fake)
        assert len(first) == 20 and all(q["limit"] == str(mi.SEED_BARS + 1) for q in first)
        assert [q["interval"] for q in first[::5]] == list(md.FRAME_FETCH_ORDER)
        assert first[0]["symbol"] == "C000USDT"

        async def later(now):
            fake.calls.clear()
            fake.now = now
            await svc.scan()
            return [q["interval"] for q in frame_calls(fake)], frame_calls(fake)
        assert (await later(NOW + 300))[0] == []
        assert (await later(NOW + 1800 + md.FRAME_SETTLE - 5))[0] == []
        tfs, calls = await later(NOW + 1800 + md.FRAME_SETTLE)
        assert tfs == ["30m"] * 5 and all(int(q["limit"]) <= 4 and "startTime" in q for q in calls)
        tfs, _ = await later(NOW + 4 * HOUR + 60)
        assert sorted(set(tfs)) == ["30m", "4h"]
        # after any of this the values equal those of a service that starts now
        fresh = service(fake)
        await fresh.scan()
        for symbol, own in svc.frames.items():
            for tf, frame in own.items():
                assert frame.bar == fresh.frames[symbol][tf].bar
                a, b = mi.snapshot(frame, 100.0), mi.snapshot(fresh.frames[symbol][tf], 100.0)
                assert a[:3] == pytest.approx(b[:3], abs=0.01) and a[6] == pytest.approx(b[6], abs=0.11)
        await svc.stop()
        await fresh.stop()
    asyncio.run(go())


def test_long_gap_reads_everything_again_and_old_values_are_not_shown(fake):
    async def go():
        svc = service(fake)
        await svc.scan()
        fake.fail.add("klines")
        fake.now = NOW + 3 * 1800
        row = unpack(await svc.coins(True))["coins"][0]["tf"]
        assert row["30m"] is None and row["1h"] and row["1d"]
        fake.fail.clear()
        fake.calls.clear()
        fake.now = NOW + mi.SEED_BARS * 1800
        await svc.scan()
        half_hour = [q for q in frame_calls(fake) if q["interval"] == "30m"]
        assert len(half_hour) == 3 and all("startTime" not in q for q in half_hour)
        assert unpack(await svc.coins(True))["coins"][0]["tf"]["30m"]
        await svc.stop()
    asyncio.run(go())


def test_new_listing_has_no_long_averages_and_no_30_day_change(fake):
    async def go():
        fake.listed["SOLUSDT"] = NOW // DAY * DAY - 40 * HOUR
        svc = service(fake)
        await svc.scan()
        coin = next(c for c in unpack(await svc.coins(True))["coins"] if c["symbol"] == "SOLUSDT")
        assert coin["change7"] is None and coin["change30"] is None
        assert coin["tf"]["1h"][0] is not None and coin["tf"]["1h"][2] is None
        assert coin["tf"]["1d"] == [None] * 7
        await svc.stop()
    asyncio.run(go())


def test_while_loading_progress_is_reported_and_rsi_comes_first(fake):
    async def go():
        svc = service(fake)
        seen = []
        load = svc._load_frame

        async def watch(item):
            if not seen:
                seen.append(unpack(await svc.coins(True)))
            await load(item)
        svc._load_frame = watch
        await svc.scan()
        doc = seen[0]
        assert doc["rsi_as_of"] and doc["signals_as_of"] is None and doc["signals_loaded"] == 20
        assert doc["coins"][0]["tf"]["4h"] is None and doc["coins"][0]["tf"]["1h"]
        await svc.stop()
    asyncio.run(go())


def test_outage_during_the_signals_keeps_rsi_and_retries():
    async def go():
        fake = many(60)
        svc = service(fake)
        async def down(item):
            raise md.UpstreamError("HTTP 500")
        svc._load_frame = down
        assert await svc.scan() is False
        assert svc.rsi_as_of and svc.signals_as_of is None
        assert svc.scan_due() == pytest.approx(fake.now + md.SCAN_RETRY)
        await svc.stop()
    asyncio.run(go())


def test_delisted_coin_leaves_the_signals(fake):
    async def go():
        svc = service(fake)
        await svc.scan()
        fake.info[2]["status"] = "BREAK"
        fake.now += md.UNIVERSE_TTL
        await svc.ensure_universe()
        assert set(svc.frames) == {"BTCUSDT", "ETHUSDT"}
        await svc.stop()
    asyncio.run(go())
