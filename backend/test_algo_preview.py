"""Algos on any coin: the calculation repeats the live engine, and nothing is stored."""
import asyncio
import gzip
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import algo_preview as ap
import market_data
import wallet_api
from live_signal_engine import create_strategy_catalog

DATA = Path(__file__).parent / "data"
SINCE = int(pd.Timestamp("2025-01-01", tz="UTC").timestamp())


def frames_of(symbol):
    out = {}
    for tf, step in ap.STEP.items():
        df = pd.read_parquet(DATA / f"{symbol}_{tf}.parquet", columns=["time", "open", "high", "low", "close"])
        warm = 420 * 86400 if tf in ("1d", "1w") else 70 * 86400
        out[tf] = df[(df["time"] >= SINCE - warm) & (df["time"] + step <= time.time())].reset_index(drop=True)
    return out


@pytest.mark.parametrize("symbol,file", [("BTCUSDT", "strategies.json"), ("ETHUSDT", "strategies_eth.json")])
def test_repeats_the_published_trades_of_every_algo(symbol, file):
    frames, published = frames_of(symbol), {s["id"]: s for s in json.loads((DATA / file).read_text())}
    # Only up to where both files reach: the candle files grow while the server runs.
    until = min(int(frames["30m"]["time"].iloc[-1]), int(pd.Timestamp("2026-11-01", tz="UTC").timestamp()))
    for algo, model in create_strategy_catalog(symbol).items():
        got = ap.simulate(model.config, model.direction, model.timeframe, {k: frames[k] for k in ap.needed_frames(model.config, model.timeframe)}, SINCE, 2)
        # The first weeks may differ: a trade from before the window is unknown to the calculation.
        inside = lambda trades: {x["entry_t"]: (x["exit_t"], ap.reason_text(x["reason"])) for x in trades if SINCE + 45 * 86400 < x["entry_t"] and x["exit_t"] < until}
        mine, theirs = inside(got["trades"]), inside(ap.published(published[algo])["trades"])
        same = sum(1 for k, v in theirs.items() if mine.get(k) == v)
        assert same >= 0.97 * max(len(theirs), len(mine)), f"{symbol} {model.name}: {same} of {len(theirs)}, {len(mine)} calculated"


# ---- rules on made-up candles
CFG = {"maj_swing": 6, "ent_swing": 3, "ex_swing": 3, "sl_pct": 0.05, "be_pct": 0.03, "tp_pct": 0.2, "regime": ""}


def bars(rows, step=1800):
    return pd.DataFrame([dict(zip(("open", "high", "low", "close"), r), time=1_700_006_400 + i * step) for i, r in enumerate(rows)])


def breakout(*after, scale=1.0):
    """A large swing high at 116, a small one at 102, then a close at 104."""
    path = [120, 112, 104, 96, 90, 96, 102, 108, 115, 108, 102, 97, 93, 97, 101, 97, 94, 93, 95, 97, 104]
    rows = [(p, p + 1, p - 1, p) for p in path] + list(after)
    return {"30m": bars([[v * scale for v in r] for r in rows])}


def run(cfg, *after, scale=1.0, decimals=8, direction="LONG"):
    return ap.simulate({**CFG, **cfg}, direction, "30m", breakout(*after, scale=scale), 0, decimals)


def test_entry_stop_and_a_gap_through_the_stop():
    opened = run({})["open"]
    assert opened["entry"] == 104 and opened["stop"] == 98.8 and opened["target"] == 124.8 and not opened["breakeven"]
    assert (run({}, (104, 104.5, 98, 99))["trades"][0]["exit"], run({}, (104, 104.5, 98, 99))["trades"][0]["reason"]) == (98.8, "Stop_Loss")
    assert run({}, (97, 98, 96, 97))["trades"][0]["exit"] == 97  # opened below the stop: filled there


def test_breakeven_counts_from_the_next_candle():
    one = run({}, (104, 108, 104, 107))
    assert one["open"]["breakeven"] and one["open"]["stop"] == pytest.approx(104.208)
    two = run({}, (104, 108, 104, 107), (107, 107, 103, 104))
    assert two["trades"][0]["reason"] == "Fast_Breakeven" and two["trades"][0]["net"] == pytest.approx(0.02)


def test_stop_comes_before_target_and_partial_profit_counts():
    assert run({}, (104, 130, 90, 120))["trades"][0]["reason"] == "Stop_Loss"
    part = run({"partial_tp": 0.04, "partial_weight": 0.3, "be_pct": 0}, (104, 109, 104, 107), (107, 107, 100, 101))["trades"][0]
    assert part["net"] == pytest.approx(0.3 * 4 + 0.7 * 0.2 - 0.18, abs=1e-3)


def test_cheap_coins_keep_their_decimals():
    opened = run({}, scale=1e-7)["open"]
    assert opened["stop"] == pytest.approx(9.88e-6) and opened["target"] == pytest.approx(1.248e-5)


def test_unknown_filters_block_entries_also_for_shorts():
    frames = {**breakout(), "1w": bars([(100, 101, 99, 100)] * 20, 604800)}
    r = ap.simulate({**CFG, "regime": "weekly_ma55"}, "SHORT", "30m", frames)
    assert r == {"trades": [], "open": None, "ready": False, "since": None}
    assert "55 weeks" in ap._missing({"regime": "weekly_ma55"}, frames)


# ---- route
class FakeMarket:
    """Binance pages of a rising and falling coin."""
    def __init__(self):
        self.calls, self.universe, self.fail = [], {"SOLUSDT": market_data.Listing("SOL", 2)}, None

    async def klines(self, symbol, tf, limit, end):
        self.calls.append((symbol, tf, end))
        await asyncio.sleep(0)
        if self.fail:
            raise self.fail
        if symbol not in self.universe:
            raise market_data.UnknownSymbol(symbol)
        step = ap.STEP[tf]
        last = int((end - 1 if end else time.time()) // step * step)
        times = [last - step * i for i in range(limit)][::-1]
        price = lambda t: 100 + 12 * np.sin(t / 90_000) + 5 * np.sin(t / 700_000)
        return gzip.compress(json.dumps({"as_of": int(time.time()), "has_more": True, "candles": [
            {"time": t, "open": price(t), "high": price(t) + .5, "low": price(t) - .5, "close": price(t + step)} for t in times]}).encode())


@pytest.fixture
def site(monkeypatch):
    market, state = FakeMarket(), {"in": True, "official": None}
    monkeypatch.setattr(market_data, "service", market)
    ap._results.clear()
    wallet_api.reset_rate_limits()

    async def allowed(request):
        return state["in"]
    monkeypatch.setattr(ap, "_allowed", allowed)
    monkeypatch.setattr(ap, "_official", lambda symbol, algo: state["official"])
    app = FastAPI()
    app.include_router(ap.router)
    return TestClient(app), market, state


def test_a_preview_of_every_algo(site):
    c, market, _ = site
    algos = c.get("/api/markets/algos").json()["algos"]
    assert len(algos) == 14 and {"id", "name", "timeframe", "direction", "about", "step", "experimental"} == set(algos[0])
    total = 0
    for a in algos:
        r = c.get("/api/markets/algo", params={"symbol": "SOLUSDT", "algo": a["id"]})
        body = r.json()
        assert r.status_code == 200 and body["source"] == "preview" and body["algo"]["name"] == a["name"], r.text
        assert body["missing"] is None and body["summary"]["trades"] == len(body["trades"])
        assert all(x["exit_t"] >= x["entry_t"] >= body["since"] for x in body["trades"])
        total += len(body["trades"])
    assert total > 20


def test_one_calculation_until_the_next_candle(site):
    c, market, _ = site
    q = {"symbol": "SOLUSDT", "algo": "pippo-30m-alpha"}
    first = c.get("/api/markets/algo", params=q).json()
    asked = len(market.calls)
    again = c.get("/api/markets/algo", params=q).json()
    assert 1 < again.pop("refresh_in") <= first.pop("refresh_in") <= 1800 + ap.SETTLE + 1
    assert asked <= 14 and again == first and len(market.calls) == asked


def test_signed_in_only_and_clear_errors(site):
    c, market, state = site
    q = {"symbol": "SOLUSDT", "algo": "pippo-30m-alpha"}
    state["in"] = False
    assert c.get("/api/markets/algo", params=q).status_code == c.get("/api/markets/algos").status_code == 401
    state["in"] = True
    assert c.get("/api/markets/algo", params={**q, "algo": "x"}).status_code == 404
    assert c.get("/api/markets/algo", params={**q, "symbol": "../x"}).status_code == 404
    assert c.get("/api/markets/algo", params={**q, "symbol": "NOPEUSDT"}).status_code == 404
    market.fail = market_data.UpstreamError("down")
    assert c.get("/api/markets/algo", params=q).status_code == 503
    market.fail = None
    assert c.get("/api/markets/algo", params=q).status_code == 200  # a failure is not remembered


def test_btc_and_eth_show_the_published_trades(site):
    c, market, state = site
    state["official"] = {"trades": [
        {"side": "LONG", "status": "CLOSED", "entry_time": "2026-01-02 00:00:00", "exit_time": "2026-01-03 00:00:00", "entry_price": 100, "exit_price": 110, "net_return_pct": 10, "exit_reason": "Stop Loss (-2%)"},
        {"side": "LONG", "status": "OPEN", "entry_time": "2026-02-02 00:00:00", "exit_time": "RUNNING", "entry_price": 90, "exit_price": 90, "stop_loss": 85, "take_profit": 150}]}
    body = c.get("/api/markets/algo", params={"symbol": "BTCUSDT", "algo": "pippo-30m-alpha"}).json()
    assert body["source"] == "published" and market.calls == [] and body["summary"]["total"] == 10
    assert body["trades"][0]["reason"] == "Stop loss" and body["open"]["stop"] == 85 and body["since"] == body["trades"][0]["entry_t"]
