"""Orvane VT: Orvane's signals with volatility-targeted position size."""

import numpy as np
import pandas as pd
import pytest

import live_signal_engine as lse
from live_signal_engine import LiveSignalEngine, vol_target_size


def _four_hour_frame(daily_closes, start="2026-01-01"):
    """4H candles whose 20:00 UTC bar closes at the given daily closes."""
    rows = []
    t0 = pd.Timestamp(start, tz="UTC")
    for d, close in enumerate(daily_closes):
        for k in range(6):
            opened = t0 + pd.Timedelta(days=d, hours=4 * k)
            px = close if k == 5 else close * 0.99
            rows.append({"timestamp": int(opened.value // 1_000_000), "open": px, "high": px, "low": px,
                         "close": px, "volume": 1.0})
    return pd.DataFrame(rows)


def test_size_matches_hand_computed_volatility_and_ignores_future_bars():
    rng = np.random.default_rng(3)
    closes = 100 * np.cumprod(1 + rng.normal(0, 0.04, 60))
    df = _four_hour_frame(closes)
    as_of = int((pd.Timestamp("2026-01-01", tz="UTC") + pd.Timedelta(days=45)).value // 1_000_000)
    expected_vol = pd.Series(closes[:45]).pct_change().iloc[-30:].std(ddof=1) * np.sqrt(365)
    assert vol_target_size(df, as_of, 0.40) == pytest.approx(min(1.0, 0.40 / expected_vol), abs=1e-4)
    # Bars after as_of must not change the size.
    assert vol_target_size(df.iloc[: 45 * 6], as_of, 0.40) == vol_target_size(df, as_of, 0.40)


def test_size_is_capped_at_one_and_defaults_without_history():
    calm = _four_hour_frame(np.linspace(100, 101, 40))
    as_of = int((pd.Timestamp("2026-01-01", tz="UTC") + pd.Timedelta(days=40)).value // 1_000_000)
    assert vol_target_size(calm, as_of, 0.40) == 1.0
    assert vol_target_size(calm.iloc[:30], as_of, 0.40) == 1.0  # fewer than 31 daily closes


def test_orvane_vt_uses_orvane_signal_rules():
    catalog = lse.create_strategy_catalog("BTCUSDT")
    base, vt = catalog["pippo-4h-original"].config, catalog["pippo-4h-original-vt"].config
    assert {k: v for k, v in vt.items() if not k.startswith("vol_")} == base
    assert vt["vol_target"] == 0.40
    assert catalog["pippo-4h-original-vt"].timeframe == "4h"


@pytest.fixture
def engine(monkeypatch, tmp_path):
    eng = LiveSignalEngine()
    for name in ("_persist_opened_trade", "_persist_closed_trade", "_persist_flat_strategy"):
        monkeypatch.setattr(eng, name, lambda *args, **kwargs: None)
    return eng


def test_position_size_scales_pnl_and_fees(engine):
    model = engine.get_model("pippo-4h-original-vt", "BTCUSDT")
    model.direction = "LONG"
    engine._open_position(model, 100.0, "2026-01-01 00:00:00")
    model.position_size = 0.5
    trade = engine._close_position(model, 110.0, "Structure_Exit", exit_time="2026-01-02 00:00:00")
    assert trade["position_size"] == 0.5
    assert trade["price_return_pct"] == pytest.approx(10.0)
    assert trade["gross_return_pct"] == pytest.approx(5.0)
    assert trade["net_return_pct"] == pytest.approx(0.5 * (0.10 - 0.0018) * 100)
    assert model.position_size == 1.0  # reset for the next trade


def test_full_size_strategies_are_unchanged(engine):
    model = engine.get_model("pippo-4h-original", "BTCUSDT")
    model.direction = "LONG"
    engine._open_position(model, 100.0, "2026-01-01 00:00:00")
    trade = engine._close_position(model, 110.0, "Structure_Exit", exit_time="2026-01-02 00:00:00")
    assert trade["position_size"] == 1.0
    assert trade["net_return_pct"] == pytest.approx((0.10 - 0.0018) * 100)


def test_open_position_sizes_from_the_4h_buffer(engine):
    rng = np.random.default_rng(7)
    closes = 100 * np.cumprod(1 + rng.normal(0, 0.05, 60))
    engine.candle_buffers["4h"] = _four_hour_frame(closes)
    model = engine.get_model("pippo-4h-original-vt", "BTCUSDT")
    model.direction = "LONG"
    entry_label = pd.Timestamp("2026-01-01", tz="UTC") + pd.Timedelta(days=50, hours=4)
    ticket = engine._open_position(model, 100.0, entry_label.strftime("%Y-%m-%d %H:%M:%S"))
    close_ms = int((entry_label + pd.Timedelta(hours=4)).value // 1_000_000)
    expected = vol_target_size(engine.candle_buffers["4h"], close_ms, 0.40)
    assert expected < 1.0
    assert model.position_size == expected
    assert ticket["position_size"] == expected
