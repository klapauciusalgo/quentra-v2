import asyncio

import numpy as np
import pandas as pd
import pytest

import live_signal_engine as lse
from live_signal_engine import LiveSignalEngine, create_strategy_catalog, donchian_levels

SID = "b48-1h-breakout-runner"


@pytest.fixture
def engine():
    eng = LiveSignalEngine()
    eng._cursor_persistence_disabled = True
    eng._persist_opened_trade = lambda *a, **k: None
    eng._persist_closed_trade = lambda *a, **k: None
    eng._persist_flat_strategy = lambda *a, **k: None
    return eng


def test_eth_variant_has_no_strong_mode_and_a_45pct_vol_target():
    m = create_strategy_catalog("ETHUSDT")[SID]
    assert (m.direction, m.timeframe, m.symbol) == ("LONG", "1h", "ETHUSDT")
    c = m.config
    assert (c["entry"], c["entry_hours"], c["floor_hours"]) == ("donchian", 48, 168)
    assert (c["sl_pct"], c["be_pct"], c["tp_pct"], c["mom30_min"], c["vol_target"]) == (0.05, 0.025, 0.0, -0.10, 0.45)
    assert c["regime"] == "4h_sma111_and_1h_ema50"
    assert "strong_bull" not in c


def test_eth_trade_never_opens_in_strong_bull_mode():
    eng = LiveSignalEngine()
    eng._cursor_persistence_disabled = True
    eng._persist_opened_trade = lambda *a, **k: None
    m = eng.get_model(SID, "ETHUSDT")
    eng.get_macro_state("ETHUSDT").update(close_1d=100.0, sma200_1d=50.0, mom90_1d=0.9)  # would be strong on BTC
    assert eng._is_strong_bull(m) is False
    eng._open_position(m, 100.0, "2026-01-01 00:00:00")
    assert m.trade_mode == "normal" and m.current_sl == 95.0
    assert "exit_rule" not in m.active_ticket


def test_btc_parameters_are_unchanged():
    btc = create_strategy_catalog("BTCUSDT")
    m = btc[SID]
    assert (m.direction, m.timeframe) == ("LONG", "1h")
    c = m.config
    assert (c["entry"], c["entry_hours"], c["floor_hours"]) == ("donchian", 48, 168)
    assert (c["sl_pct"], c["be_pct"], c["tp_pct"], c["mom30_min"], c["vol_target"]) == (0.05, 0.025, 0.0, -0.10, 0.55)
    assert c["regime"] == "4h_sma111_and_1h_ema50"
    assert c["strong_bull"] == {"mom_lookback_days": 90, "mom_min": 0.20, "sl_pct": 0.15, "be_pct": 0.0, "exit": "daily_sma50"}


def test_donchian_levels_exclude_the_current_candle():
    highs = np.array([1, 5, 3, 4, 9], dtype=float)
    # last candle (9) against the 3 before it (5, 3, 4); previous (4) against (1, 5, 3)
    assert donchian_levels(highs, 3, True) == (5.0, 5.0)
    assert donchian_levels(np.array([4, 2, 3, 1, 0.5]), 3, False) == (1.0, 2.0)
    assert donchian_levels(highs, 4, True) == (None, None)


def _buffer(closes, highs=None, lows=None, start=0):
    n = len(closes)
    closes = np.asarray(closes, dtype=float)
    return pd.DataFrame({
        "time": start + np.arange(n) * 3600, "timestamp": (start + np.arange(n) * 3600) * 1000,
        "open": closes, "high": closes + 1 if highs is None else highs, "low": closes - 1 if lows is None else lows,
        "close": closes, "volume": 1.0,
    })


def _close(engine, close, t, high=None, low=None):
    c = {"time": t, "timestamp": t * 1000, "open": close, "high": high or close + 1, "low": low or close - 1, "close": close, "volume": 1.0}
    asyncio.run(engine.on_kline_closed("1h", c, lse._NullBroadcaster(), symbol="BTCUSDT"))


def _bullish_macro(engine):
    engine._update_macro_indicators = lambda *a, **k: None
    engine.get_macro_state("BTCUSDT").update(is_4h_bullish=True, is_1h_bullish=True, mom30_1d=0.0,
                                             close_1d=100.0, sma200_1d=120.0, mom90_1d=0.0, sma50_1d=90.0)


def test_entry_needs_a_fresh_cross_of_the_48h_high_and_regime(engine):
    _bullish_macro(engine)
    m = engine.get_model(SID, "BTCUSDT")
    engine.get_candle_buffers("BTCUSDT")["1h"] = _buffer([100.0] * 200)  # 48h high = 101
    t = 200 * 3600
    _close(engine, 101.0, t)            # not above 101
    assert m.position_status == "FLAT"
    engine.get_macro_state("BTCUSDT")["mom30_1d"] = -0.2  # momentum gate closed
    _close(engine, 105.0, t + 3600)
    assert m.position_status == "FLAT"
    engine.get_macro_state("BTCUSDT")["mom30_1d"] = 0.0
    _close(engine, 106.0, t + 7200)     # already above its own prior level -> no cross
    assert m.position_status == "FLAT"


def test_cross_opens_normal_trade_without_take_profit_and_exits_on_168h_low(engine):
    _bullish_macro(engine)
    m = engine.get_model(SID, "BTCUSDT")
    engine.get_candle_buffers("BTCUSDT")["1h"] = _buffer([100.0] * 200)
    t = 200 * 3600
    _close(engine, 103.0, t)
    assert m.position_status == "OPEN" and m.trade_mode == "normal"
    assert m.current_sl == round(103.0 * 0.95, 2) and m.target_tp == 0.0
    assert m.active_ticket["risk_reward_ratio"] == "Regime-managed"
    # 168h low is 99; a close at 98.5 that does not hit the 5% stop crosses it
    _close(engine, 98.5, t + 3600, high=99.5, low=98.0)
    assert m.position_status == "FLAT"
    last = m.recent_trades[-1]
    assert last["reason"] == "Structure_Exit" and last["exit_price"] == 98.5


def test_strong_mode_holds_until_daily_close_below_sma50(engine):
    _bullish_macro(engine)
    engine.get_macro_state("BTCUSDT").update(close_1d=130.0, sma200_1d=120.0, mom90_1d=0.3, sma50_1d=110.0)
    m = engine.get_model(SID, "BTCUSDT")
    engine.get_candle_buffers("BTCUSDT")["1h"] = _buffer([100.0] * 200)
    t = 200 * 3600
    _close(engine, 103.0, t)
    assert m.trade_mode == "strong_bull" and m.current_sl == round(103.0 * 0.85, 2)
    _close(engine, 98.5, t + 3600, high=99.5, low=98.0)  # crosses the 168h low: ignored in strong mode
    assert m.position_status == "OPEN"
    engine.get_macro_state("BTCUSDT")["close_1d"] = 105.0
    _close(engine, 99.0, t + 7200)
    assert m.position_status == "FLAT" and m.recent_trades[-1]["reason"] == "Daily_SMA50_Exit"


def test_short_v2_algos_are_btc_only():
    btc, eth = create_strategy_catalog("BTCUSDT"), create_strategy_catalog("ETHUSDT")
    for sid in ("pippo-30m-short-v2-a", "pippo-30m-short-v2-b", "pippo-30m-short-v2-c"):
        assert sid in btc and sid not in eth
