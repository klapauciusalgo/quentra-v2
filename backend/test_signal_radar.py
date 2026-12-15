"""Signal Radar: entry/exit proximity and alert hysteresis."""

import numpy as np
import pandas as pd
import pytest

import live_signal_engine as lse
import signal_radar as sr


def frame(closes, tf_hours=0.5, spread=1.0, start="2026-11-01"):
    t0 = pd.Timestamp(start, tz="UTC")
    rows = []
    for i, c in enumerate(closes):
        ts = t0 + pd.Timedelta(hours=tf_hours * i)
        rows.append({"timestamp": int(ts.value // 1_000_000), "open": c, "high": c + spread, "low": c - spread, "close": c})
    df = pd.DataFrame(rows)
    for w in (25, 50, 55, 111):
        df[f"MA{w}"] = df["close"].rolling(w).mean()
    return df


@pytest.fixture
def engine():
    return lse.LiveSignalEngine()


def smc_row(engine, sid="pippo-30m-alpha", price=99.0, level=100.0, regime=True, conf=True, prev=98.0, sym="BTCUSDT"):
    m = engine.get_model(sid, sym)
    m.position_status = "FLAT"
    m.next_entry_trigger, m.regime_ok, m.entry_confluence_ok = level, regime, conf
    tf_hours = {"30m": 0.5, "1h": 1, "4h": 4}[m.timeframe]
    buffers = {m.timeframe: frame([prev] * 40, tf_hours=tf_hours)}  # ATR = 2 * spread = 2.0
    return sr.evaluate_model(m, buffers, {}, price)


def test_smc_armed_distance_in_pct_and_atr(engine):
    row = smc_row(engine, price=99.0, level=100.0)
    assert row["state"] == "armed"
    assert row["distance_pct"] == pytest.approx(1.0 / 99 * 100, abs=1e-3)
    assert row["distance_atr"] == pytest.approx(0.5)
    assert row["tier"] == "tight"
    assert row["needs"] == "30M close above"


def test_smc_blocked_names_the_failing_filter(engine):
    row = smc_row(engine, regime=False)
    assert row["state"] == "blocked"
    failing = [c for c in row["conditions"] if not c["ok"]]
    assert [c["code"] for c in failing] == ["regime"]
    assert "SMA111" in failing[0]["label"]


def test_level_already_closed_beyond_is_only_watching(engine):
    row = smc_row(engine, price=101.0, level=100.0, prev=100.5)
    assert row["state"] == "watching" and row["level_spent"] is True
    assert row["tier"] is None


def test_intrabar_touch_still_needs_the_close(engine):
    row = smc_row(engine, price=100.4, level=100.0, prev=99.0)
    assert row["state"] == "armed" and row["touched"] is True
    assert row["distance_atr"] == 0.0


def test_short_algo_measures_distance_below(engine):
    row = smc_row(engine, sid="pippo-30m-short-v2-b", price=101.0, level=100.0, prev=102.0)
    assert row["needs"] == "30M close below"
    assert row["distance_atr"] == pytest.approx(0.5)


def test_squeeze_band_and_checklist(engine):
    m = engine.get_model("pippo-30m-new-gen", "BTCUSDT")
    m.position_status = "FLAT"
    d30 = frame([100.0] * 60, spread=0.2)
    d30.loc[d30.index[-1], ["MA25", "MA50"]] = [100.0, 100.05]
    d1h = frame([100.0] * 60, tf_hours=1, spread=0.2)
    d1h.loc[d1h.index[-1], ["close", "MA25", "MA50"]] = [101.0, 100.5, 100.4]
    row = sr.evaluate_model(m, {"30m": d30, "1h": d1h}, {"is_4h_bullish": True}, 99.8)
    assert row["band"] == [pytest.approx(100.05), pytest.approx(100.8)]
    assert row["state"] == "armed"
    assert row["distance_pct"] == pytest.approx((100.05 - 99.8) / 99.8 * 100, abs=1e-3)
    assert {c["code"] for c in row["conditions"]} == {"band", "spread", "atr", "regime_1h", "regime_4h"}
    blocked = sr.evaluate_model(m, {"30m": d30, "1h": d1h}, {"is_4h_bullish": False}, 99.8)
    assert blocked["state"] == "blocked"


def test_exit_radar_picks_nearest_adverse_exit(engine):
    m = engine.get_model("pippo-30m-alpha", "BTCUSDT")
    m.position_status, m.direction = "OPEN", "LONG"
    m.entry_price, m.current_sl, m.target_tp = 100.0, 95.0, 175.0
    m.structural_floor, m.exit_confluence_ok, m.be_active = 98.0, True, False
    row = sr.evaluate_model(m, {"30m": frame([99.0] * 40)}, {}, 99.0)
    assert row["mode"] == "exit"
    assert row["nearest_exit"]["kind"] == "structure"
    assert row["nearest_exit"]["distance_atr"] == pytest.approx(0.5)
    assert row["target"]["kind"] == "target"
    assert row["floating_pnl_pct"] == pytest.approx(-1.0)


def test_weekly_exit_is_the_ma55_flip(engine):
    m = engine.get_model("pure-macro-weekly-ma55", "BTCUSDT")
    m.position_status, m.direction, m.entry_price = "OPEN", "SHORT", 78354.0
    wk = frame([100.0] * 60, tf_hours=168)
    row = sr.evaluate_model(m, {"1w": wk}, {}, 90.0)
    assert row["nearest_exit"]["kind"] == "regime_flip"
    assert row["nearest_exit"]["needs"] == "Weekly close above"


def radar(entries=(), exits=(), sym="BTCUSDT"):
    return {"assets": {sym: {"entries": list(entries), "exits": list(exits)}}}


def armed(sid, name, level, dist_atr, tf="4h"):
    return {"strategy_id": sid, "strategy_name": name, "state": "armed", "level": level, "distance_atr": dist_atr,
            "distance_pct": dist_atr, "direction": "LONG", "side": "BUY", "timeframe": tf, "needs": "4H close above",
            "kind": "breakout"}


def test_tracker_groups_shared_levels_and_alerts_once_per_tier():
    t = sr.RadarTracker()
    assert t.update(radar([armed("a", "Orvane", 100, 3.0)])) == []  # priming pass
    ev = t.update(radar([armed("a", "Orvane", 100, 1.8), armed("b", "Orvane VT", 100, 1.8)]))
    assert len(ev) == 1 and ev[0]["event"] == "ARMED" and ev[0]["tier"] == "early"
    assert [a["name"] for a in ev[0]["algos"]] == ["Orvane", "Orvane VT"]
    assert t.update(radar([armed("a", "Orvane", 100, 1.5)])) == []  # same tier: no repeat
    ev = t.update(radar([armed("a", "Orvane", 100, 0.4)]))
    assert [e["tier"] for e in ev] == ["tight"]
    assert t.update(radar([armed("a", "Orvane", 100, 1.9)])) == []  # moving back out: silent
    t.update(radar([armed("a", "Orvane", 100, 4.5)]))  # far away resets the setup
    ev = t.update(radar([armed("a", "Orvane", 100, 1.9)]))
    assert [e["tier"] for e in ev] == ["early"]


def test_tracker_cancel_vs_trigger():
    t = sr.RadarTracker()
    t.update(radar())
    t.update(radar([armed("a", "Orvane", 100, 0.4)]))
    ev = t.update(radar([{**armed("a", "Orvane", 100, 0.4), "state": "blocked"}]))
    assert [e["event"] for e in ev] == ["ARMED_CANCELLED"]
    t.update(radar([armed("a", "Orvane", 101, 0.4)]))
    entered = t.update(radar(exits=[{"strategy_id": "a", "strategy_name": "Orvane", "nearest_exit": None}]))
    assert entered == []  # the setup fired: activation events cover it, no cancel


def test_build_radar_covers_both_assets(engine):
    out = sr.build_radar(engine)
    assert set(out["assets"]) == {"BTCUSDT", "ETHUSDT"}
    expected = {"BTCUSDT": 14, "ETHUSDT": 9}  # Aurelis V2, Aurelis Short and the short v2 algos are BTC only
    for sym, asset in out["assets"].items():
        assert len(asset["entries"]) + len(asset["exits"]) == expected[sym]
