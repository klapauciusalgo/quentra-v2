import numpy as np
import pandas as pd
import pytest

from live_signal_engine import LiveSignalEngine, create_strategy_catalog


def test_eth_aurelis_and_btc_aurelis_v2_share_the_new_rules_and_btc_aurelis_is_unchanged():
    btc, eth = create_strategy_catalog("BTCUSDT"), create_strategy_catalog("ETHUSDT")
    assert "pippo-30m-alpha-v2" in btc and "pippo-30m-alpha-v2" not in eth
    assert list(btc).index("pippo-30m-alpha-v2") == list(btc).index("pippo-30m-alpha") + 1
    old, v2, eth_a = btc["pippo-30m-alpha"].config, btc["pippo-30m-alpha-v2"].config, eth["pippo-30m-alpha"].config
    assert old["be_pct"] == 0.03 and "mom30_min" not in old
    for cfg in (v2, eth_a):
        assert cfg["be_pct"] == 0.025 and cfg["mom30_min"] == -0.10
        assert cfg["strong_bull"] == old["strong_bull"] and cfg["ent_swing"] == 36 and cfg["ex_swing"] == 96
    assert btc["pippo-30m-alpha-v2"].name == "Aurelis V2"
    # V2 must not share the nested strong_bull dict with the original
    assert v2["strong_bull"] is not old["strong_bull"]


@pytest.fixture
def engine():
    eng = LiveSignalEngine()
    eng._cursor_persistence_disabled = True
    eng._persist_opened_trade = lambda *a, **k: None
    return eng


def _buffer(engine, sym):
    n = 400
    close = np.linspace(100, 120, n)
    engine.get_candle_buffers(sym)["30m"] = pd.DataFrame({
        "time": np.arange(n) * 1800, "open": close, "high": close + 1, "low": close - 1, "close": close, "volume": 1.0})


@pytest.mark.parametrize("sym,sid", [("BTCUSDT", "pippo-30m-alpha-v2"), ("ETHUSDT", "pippo-30m-alpha")])
def test_momentum_gate_blocks_entries_after_a_sharp_30_day_fall(engine, sym, sid):
    _buffer(engine, sym)
    macro = engine.get_macro_state(sym)
    macro.update(is_4h_bullish=True, is_1h_bullish=True, mom30_1d=-0.05)
    m = engine.get_model(sid, sym)
    engine._evaluate_strategy_levels(m, sym)
    assert m.regime_ok is True and [d["code"] for d in m.regime_detail] == ["4h", "1h", "mom30"]
    macro.update(mom30_1d=-0.12)
    engine._evaluate_strategy_levels(m, sym)
    assert m.regime_ok is False and m.regime_detail[2]["ok"] is False
    macro.update(mom30_1d=None)
    engine._evaluate_strategy_levels(m, sym)
    assert m.regime_ok is False


def test_original_btc_aurelis_ignores_momentum(engine):
    _buffer(engine, "BTCUSDT")
    engine.get_macro_state("BTCUSDT").update(is_4h_bullish=True, is_1h_bullish=True, mom30_1d=-0.5)
    m = engine.get_model("pippo-30m-alpha", "BTCUSDT")
    engine._evaluate_strategy_levels(m, "BTCUSDT")
    assert m.regime_ok is True and m.regime_detail is None


def test_mom30_from_the_daily_buffer(engine):
    closes = np.linspace(100.0, 200.0, 120)
    t0 = pd.Timestamp("2025-01-01", tz="UTC")
    engine.get_candle_buffers("ETHUSDT")["1d"] = pd.DataFrame({
        "time": [int((t0 + pd.Timedelta(days=i)).timestamp()) for i in range(120)],
        "open": closes, "high": closes, "low": closes, "close": closes, "volume": 1.0})
    engine._update_macro_indicators("ETHUSDT")
    assert engine.get_macro_state("ETHUSDT")["mom30_1d"] == pytest.approx(200.0 / closes[-31] - 1.0)
