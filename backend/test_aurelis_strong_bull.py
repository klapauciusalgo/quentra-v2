import numpy as np
import pandas as pd
import pytest

from live_signal_engine import LiveSignalEngine, create_strategy_catalog

AUR = "pippo-30m-alpha"



@pytest.fixture
def engine():
    eng = LiveSignalEngine()
    eng._cursor_persistence_disabled = True
    eng._persist_opened_trade = lambda *a, **k: None
    eng._persist_closed_trade = lambda *a, **k: None
    return eng


def _macro(eng, close, sma200, mom90, sma50):
    eng.get_macro_state("BTCUSDT").update(close_1d=close, sma200_1d=sma200, mom90_1d=mom90, sma50_1d=sma50)


def test_aurelis_runs_v2_config_on_both_assets():
    for sym in ("BTCUSDT", "ETHUSDT"):
        cfg = create_strategy_catalog(sym)[AUR].config
        # entries and normal-mode protection; ETH also has the momentum gate and +2.5% breakeven
        assert (cfg["ent_swing"], cfg["ex_swing"], cfg["maj_swing"], cfg["sl_pct"], cfg["tp_pct"], cfg["regime"]) == (
            36, 96, 100, 0.05, 0.75, "4h_sma111_and_1h_ema50")
        assert cfg["be_pct"] == (0.025 if sym == "ETHUSDT" else 0.03)
        assert cfg["strong_bull"] == {"mom_lookback_days": 90, "mom_min": 0.20, "sl_pct": 0.15, "be_pct": 0.0, "exit": "daily_sma50"}
        users = [k for k, m in create_strategy_catalog(sym).items() if m.config.get("strong_bull")]
        assert users == ([AUR, "pippo-30m-alpha-v2", "b48-1h-breakout-runner"] if sym == "BTCUSDT" else [AUR])


def test_entry_in_strong_bull_uses_wide_stop_and_no_breakeven(engine):
    _macro(engine, close=100.0, sma200=80.0, mom90=0.25, sma50=95.0)
    m = engine.get_model(AUR, "BTCUSDT")
    ticket = engine._open_position(m, 1000.0, "2025-01-01 10:00:00")
    assert m.trade_mode == "strong_bull"
    assert m.current_sl == 850.0
    assert ticket["breakeven_trigger"] is None and ticket["trade_mode"] == "strong_bull"
    # breakeven must never arm in this mode
    engine._evaluate_closed_position(m, 1100.0, "2025-01-01 10:30:00", high_price=1100.0, low_price=1000.0, open_price=1000.0)
    assert m.be_active is False and m.current_sl == 850.0


@pytest.mark.parametrize("close,sma200,mom", [(100.0, 120.0, 0.5), (100.0, 80.0, 0.20), (100.0, 80.0, None)])
def test_entry_outside_strong_bull_keeps_aurelis_protection(engine, close, sma200, mom):
    _macro(engine, close=close, sma200=sma200, mom90=mom, sma50=95.0)
    m = engine.get_model(AUR, "BTCUSDT")
    ticket = engine._open_position(m, 1000.0, "2025-01-01 10:00:00")
    assert m.trade_mode == "normal"
    assert m.current_sl == 950.0 and ticket["breakeven_trigger"] == 1030.0


def test_other_swing_models_ignore_strong_bull(engine):
    _macro(engine, close=100.0, sma200=80.0, mom90=0.5, sma50=95.0)
    m = engine.get_model("pippo-1h-enhanced", "BTCUSDT")
    ticket = engine._open_position(m, 1000.0, "2025-01-01 10:00:00")
    assert m.trade_mode == "normal" and m.current_sl == 950.0 and "trade_mode" not in ticket


def test_strong_bull_exit_rule_and_trade_record(engine):
    _macro(engine, close=100.0, sma200=80.0, mom90=0.3, sma50=95.0)
    m = engine.get_model(AUR, "BTCUSDT")
    engine._open_position(m, 1000.0, "2025-01-01 10:00:00")
    assert engine._strong_bull_exit_due(m) is False
    _macro(engine, close=94.0, sma200=80.0, mom90=0.3, sma50=95.0)
    assert engine._strong_bull_exit_due(m) is True
    rec = engine._close_position(m, 1200.0, "Daily_SMA50_Exit", exit_time="2025-02-01 00:00:00")
    assert rec["trade_mode"] == "strong_bull" and rec["reason"] == "Daily_SMA50_Exit"
    assert m.trade_mode == "normal"


def test_daily_macro_fields_from_closed_daily_buffer(engine):
    closes = np.linspace(100.0, 300.0, 250)
    t0 = pd.Timestamp("2025-01-01", tz="UTC")
    d = pd.DataFrame({"time": [int((t0 + pd.Timedelta(days=i)).timestamp()) for i in range(250)],
                      "open": closes, "high": closes, "low": closes, "close": closes, "volume": 1.0})
    engine.get_candle_buffers("BTCUSDT")["1d"] = d
    engine._update_macro_indicators("BTCUSDT")
    mac = engine.get_macro_state("BTCUSDT")
    assert mac["close_1d"] == pytest.approx(300.0)
    assert mac["sma200_1d"] == pytest.approx(closes[-200:].mean())
    assert mac["sma50_1d"] == pytest.approx(closes[-50:].mean())
    assert mac["mom90_1d"] == pytest.approx(300.0 / closes[-91] - 1.0)
