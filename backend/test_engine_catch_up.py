"""Tests for closed-candle catch-up, vectorized swings and weekly long-only mode."""

import asyncio

import numpy as np
import pandas as pd
import pytest

import live_signal_engine as lse
from live_signal_engine import LiveSignalEngine, compute_swings_arr


def _reference_swings(high_arr, low_arr, len_p):
    """The original per-bar loop implementation, kept as the oracle."""
    n = len(high_arr)
    top = np.zeros(n)
    btm = np.zeros(n)
    os_state = 0
    for i in range(len_p, n):
        upper = np.max(high_arr[i - len_p + 1 : i + 1])
        lower = np.min(low_arr[i - len_p + 1 : i + 1])
        hl = high_arr[i - len_p]
        ll = low_arr[i - len_p]
        prev_os = os_state
        if hl > upper:
            os_state = 0
        elif ll < lower:
            os_state = 1
        if os_state == 0 and prev_os != 0:
            top[i] = hl
        if os_state == 1 and prev_os != 1:
            btm[i] = ll
    return top, btm


@pytest.mark.parametrize("seed", range(20))
def test_vectorized_swings_match_reference_loop(seed):
    rng = np.random.default_rng(seed)
    # Integer-valued prices produce many ties, the hardest case for the state machine.
    high = rng.integers(0, 6, 400).astype(float) + 100
    low = high - rng.integers(0, 4, 400)
    walk = np.cumsum(rng.normal(0, 1, 400)) + 500
    for h, l in ((high, low), (walk + 1, walk - 1)):
        for length in (1, 3, 5, 16, 36, 48, 100, 399, 400, 450):
            expected = _reference_swings(h, l, length)
            actual = compute_swings_arr(h, l, length)
            assert np.array_equal(expected[0], actual[0])
            assert np.array_equal(expected[1], actual[1])


def _weekly_frame(closes, start="2024-01-01"):
    opens = pd.date_range(start, periods=len(closes), freq="7D", tz="UTC")
    ts = np.array([int(o.timestamp()) * 1000 for o in opens], dtype="int64")
    return pd.DataFrame({
        "timestamp": ts,
        "time": ts // 1000,
        "datetime": opens.strftime("%Y-%m-%d %H:%M:%S"),
        "open": closes, "high": closes, "low": closes, "close": closes,
        "volume": 1.0,
    })


@pytest.fixture
def isolated_engine(monkeypatch, tmp_path):
    engine = LiveSignalEngine()
    for name in ("_persist_opened_trade", "_persist_closed_trade", "_persist_flat_strategy"):
        monkeypatch.setattr(engine, name, lambda *args, **kwargs: None)
    monkeypatch.setattr(engine, "_cursor_path", lambda: str(tmp_path / "engine_cursor.json"))
    return engine


def test_eth_weekly_model_is_long_only_and_btc_is_long_short():
    assert lse.create_strategy_catalog("ETHUSDT")["pure-macro-weekly-ma55"].config["mode"] == "long_only"
    assert lse.create_strategy_catalog("BTCUSDT")["pure-macro-weekly-ma55"].config["mode"] == "long_short"


def test_long_only_weekly_regime_exits_to_cash_instead_of_shorting(isolated_engine):
    engine = isolated_engine
    closes = [100.0] * 60
    engine.candle_buffers_eth["1w"] = lse.standardize_candle_df(_weekly_frame(closes))
    model = engine.get_model("pure-macro-weekly-ma55", "ETHUSDT")
    model.direction = "LONG"
    engine._open_position(model, 100.0, "2025-02-17 00:00:00")

    last_open = int(engine.candle_buffers_eth["1w"]["timestamp"].iloc[-1]) + 604_800_000
    candle = {"time": last_open // 1000, "timestamp": last_open,
              "open": 50.0, "high": 50.0, "low": 50.0, "close": 50.0, "volume": 1.0}
    engine._catching_up = True  # no network gap fill in unit tests
    asyncio.run(engine.on_kline_closed("1w", candle, lse._NullBroadcaster(), symbol="ETHUSDT"))

    assert model.position_status == "FLAT"
    assert model.recent_trades[-1]["side"] == "LONG"
    assert model.recent_trades[-1]["reason"] == "Weekly_MA55_Regime_Flip"


def test_catch_up_replays_candles_closed_after_cursor(isolated_engine, monkeypatch):
    engine = isolated_engine
    frame = _weekly_frame([100.0 + i for i in range(80)])
    cursor_close = int(frame["timestamp"].iloc[69]) + 604_800_000
    engine._store_processed_cursor("BTCUSDT", {"1w": cursor_close})

    seen = []
    original = engine.on_kline_closed

    async def recording(tf, candle, manager, symbol="BTCUSDT"):
        seen.append((tf, candle["timestamp"]))
        return await original(tf, candle, manager, symbol=symbol)

    monkeypatch.setattr(engine, "on_kline_closed", recording)
    replayed = engine.initialize_with_catch_up({"1w": frame}, symbol="BTCUSDT")

    assert replayed == 10
    assert [ts for _, ts in seen] == frame["timestamp"].iloc[70:].tolist()
    assert engine.candle_buffers["1w"]["timestamp"].iloc[-1] == frame["timestamp"].iloc[-1]
    final_close = int(frame["timestamp"].iloc[-1]) + 604_800_000
    assert engine.get_processed_cursor("BTCUSDT")["1w"] == final_close


def test_catch_up_without_cursor_initializes_normally_and_records_cursor(isolated_engine):
    engine = isolated_engine
    frame = _weekly_frame([100.0 + i for i in range(80)])
    assert engine.initialize_with_catch_up({"1w": frame}, symbol="BTCUSDT") == 0
    assert engine.get_processed_cursor("BTCUSDT")["1w"] == int(frame["timestamp"].iloc[-1]) + 604_800_000


def test_live_gap_is_filled_before_evaluating_new_candle(isolated_engine, monkeypatch):
    engine = isolated_engine
    frame = _weekly_frame([100.0 + i for i in range(80)])
    engine.candle_buffers["1w"] = lse.standardize_candle_df(frame.iloc[:70]).reset_index(drop=True)
    missing = frame.iloc[70:79]
    newest = frame.iloc[79]

    import binance_ws

    def fake_fetch(symbol, interval, limit, start_time):
        assert start_time == int(missing["timestamp"].iloc[0])
        return missing.to_dict("records")

    monkeypatch.setattr(binance_ws, "fetch_binance_klines_rest", fake_fetch)
    candle = {k: newest[k] for k in ("open", "high", "low", "close", "volume")}
    candle.update({"time": int(newest["time"]), "timestamp": int(newest["timestamp"])})
    asyncio.run(engine.on_kline_closed("1w", candle, lse._NullBroadcaster(), symbol="BTCUSDT"))

    assert engine.candle_buffers["1w"]["timestamp"].tolist()[-10:] == frame["timestamp"].iloc[70:].tolist()


@pytest.mark.parametrize(
    "direction,entry,bar,expected_exit,reason",
    [
        # breakeven stop locked on the previous candle, next candle gaps through it
        ("SHORT", 100.0, {"open": 101.0, "high": 101.5, "low": 100.5, "close": 101.2}, 101.0, "Fast_Breakeven"),
        ("LONG", 100.0, {"open": 99.0, "high": 99.5, "low": 98.5, "close": 99.2}, 99.0, "Fast_Breakeven"),
        # stop touched inside the candle range fills at the stop level
        ("SHORT", 100.0, {"open": 99.0, "high": 100.5, "low": 98.9, "close": 99.5}, 99.8, "Fast_Breakeven"),
    ],
)
def test_stop_fills_at_open_when_candle_gaps_through_level(isolated_engine, direction, entry, bar, expected_exit, reason):
    engine = isolated_engine
    model = engine.get_model("pippo-30m-short-v2-a", "BTCUSDT")
    model.direction = direction
    engine._open_position(model, entry, "2026-01-01 00:00:00")
    model.be_active = True
    model.current_sl = round(entry * (0.998 if direction == "SHORT" else 1.002), 2)
    if direction == "LONG":
        model.current_sl = round(entry * 1.002, 2)
        bar = dict(bar)
        # LONG breakeven stop sits above entry; gap below it fills at the open
        bar.update({"open": 100.0, "high": 100.1, "low": 99.9, "close": 100.0})
        expected_exit = 100.0
    engine._evaluate_closed_position(
        model, bar["close"], "2026-01-01 01:00:00",
        high_price=bar["high"], low_price=bar["low"], open_price=bar["open"],
    )
    trade = model.recent_trades[-1]
    assert trade["exit_price"] == pytest.approx(expected_exit)
    assert trade["reason"] == reason
    # the booked exit price was actually traded inside the candle
    assert bar["low"] <= trade["exit_price"] <= bar["high"]
