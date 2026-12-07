from live_signal_engine import live_signal_engine
from pixel_floor import PixelFloorEngine


def test_eth_weekly_ma55_comes_from_the_live_engine(monkeypatch):
    eth = live_signal_engine.get_macro_state("ETHUSDT")
    monkeypatch.setitem(eth, "weekly_ma55", 2294.42)
    monkeypatch.setitem(eth, "is_weekly_bullish", False)
    state = PixelFloorEngine().get_floor_state(current_btc_price=42000.0, current_eth_price=1300.0)
    reg = state["eth_market_regime"]
    assert reg["weekly_ma55"] == 2294.42
    assert reg["status"] == "MACRO_DISCOUNT"
    assert reg["distance_pct"] == round((1300.0 - 2294.42) / 2294.42 * 100.0, 2)
