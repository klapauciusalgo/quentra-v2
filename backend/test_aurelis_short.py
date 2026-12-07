import pytest

from live_signal_engine import LiveSignalEngine, create_strategy_catalog

SID = "pippo-30m-alpha-short"


@pytest.fixture
def engine():
    eng = LiveSignalEngine()
    eng._cursor_persistence_disabled = True
    eng._persist_opened_trade = lambda *a, **k: None
    eng._persist_closed_trade = lambda *a, **k: None
    return eng


def test_btc_only_experimental_short_with_research_parameters():
    btc, eth = create_strategy_catalog("BTCUSDT"), create_strategy_catalog("ETHUSDT")
    assert SID in btc and SID not in eth
    m = btc[SID]
    assert m.direction == "SHORT" and m.timeframe == "30m" and m.name == "Aurelis Short"
    c = m.config
    assert (c["ent_swing"], c["ex_swing"], c["maj_swing"], c["sl_pct"], c["be_pct"], c["trail_pct"]) == (48, 192, 100, 0.05, 0.03, 0.10)
    assert c["regime"] == "weekly_bear_4h_1h_quality" and c["experimental"] is True


def _open_short(engine, entry=1000.0):
    m = engine.get_model(SID, "BTCUSDT")
    engine._open_position(m, entry, "2026-01-25 08:30:00")
    return m


def test_trailing_stop_follows_the_best_close_and_never_loosens(engine):
    m = _open_short(engine)
    assert m.current_sl == 1050.0
    engine._evaluate_closed_position(m, 990.0, "t1", high_price=1000.0, low_price=985.0, open_price=1000.0)
    assert m.current_sl == 1050.0  # trail level 1089 is looser than the 5% stop
    engine._evaluate_closed_position(m, 900.0, "t2", high_price=992.0, low_price=895.0, open_price=990.0)
    assert m.be_active is True
    assert m.current_sl == 990.0  # trail 900*1.1 = 990 is tighter than breakeven 998
    engine._evaluate_closed_position(m, 950.0, "t3", high_price=960.0, low_price=900.0, open_price=900.0)
    assert m.current_sl == 990.0  # a higher close never loosens the stop
    engine._evaluate_closed_position(m, 800.0, "t4", high_price=950.0, low_price=795.0, open_price=950.0)
    assert m.current_sl == 880.0


def test_trailed_stop_exit_is_labelled_and_filled_at_the_stop(engine):
    m = _open_short(engine)
    engine._evaluate_closed_position(m, 800.0, "t1", high_price=1000.0, low_price=795.0, open_price=1000.0)
    assert m.current_sl == 880.0
    events = engine._evaluate_closed_position(m, 890.0, "t2", high_price=895.0, low_price=820.0, open_price=850.0)
    closed = [e for e in events if e["type"] == "POSITION_CLOSED"]
    assert closed and closed[0]["trade"]["reason"] == "Trailing_Stop"
    assert closed[0]["trade"]["exit_price"] == 880.0
    assert m.position_status == "FLAT" and m.trail_extreme == 0.0


def test_breakeven_does_not_loosen_an_existing_tighter_stop(engine):
    m = _open_short(engine)
    m.current_sl = 990.0  # e.g. already trailed below the breakeven level
    engine._evaluate_closed_position(m, 975.0, "t1", high_price=980.0, low_price=960.0, open_price=980.0)
    assert m.be_active is True and m.current_sl == 990.0


def test_regime_detail_lists_every_condition(engine):
    m = engine.get_model(SID, "BTCUSDT")
    macro = engine.get_macro_state("BTCUSDT")
    macro.update(is_weekly_bullish=False, is_4h_bullish=False, is_1h_bullish=False, sma200_1d=100.0, vol30_1d=0.5)
    import pandas as pd
    import numpy as np
    n = 400
    close = np.linspace(110, 90, n)
    engine.get_candle_buffers("BTCUSDT")["30m"] = pd.DataFrame({
        "time": np.arange(n) * 1800, "open": close, "high": close + 1, "low": close - 1, "close": close, "volume": 1.0})
    engine._evaluate_strategy_levels(m, "BTCUSDT")
    assert [d["code"] for d in m.regime_detail] == ["weekly", "4h", "1h", "d200", "vol"]
    assert m.regime_ok is True  # close 90 is 10% below SMA200 100, vol 50%
    macro.update(vol30_1d=0.8)
    engine._evaluate_strategy_levels(m, "BTCUSDT")
    assert m.regime_ok is False and [d["ok"] for d in m.regime_detail] == [True, True, True, True, False]
    macro.update(vol30_1d=0.5, sma200_1d=130.0)  # 90/130 - 1 = -30.8% -> too extended
    engine._evaluate_strategy_levels(m, "BTCUSDT")
    assert m.regime_ok is False and m.regime_detail[3]["ok"] is False


def test_radar_labels_a_trailed_stop(engine):
    import signal_radar as sr
    m = _open_short(engine)
    engine._evaluate_closed_position(m, 800.0, "t1", high_price=1000.0, low_price=795.0, open_price=1000.0)
    engine.last_price = 820.0
    out = sr.build_radar(engine)
    row = next(r for r in out["assets"]["BTCUSDT"]["exits"] if r["strategy_id"] == SID)
    assert row["nearest_exit"]["label"] == "Trailing stop" and row["nearest_exit"]["level"] == 880.0
