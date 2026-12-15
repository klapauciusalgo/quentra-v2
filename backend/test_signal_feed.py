"""Tests for the algo activity feed and candle-close event stamping."""

import asyncio
from types import SimpleNamespace

import live_signal_engine as lse
from signal_feed import build_signal_feed, candle_close_iso, event_key, recent_events


def test_candle_close_time_adds_timeframe_to_open_label():
    assert candle_close_iso("2026-10-26 00:00:00", "1w") == "2026-11-02T00:00:00Z"
    assert candle_close_iso("2026-10-06 15:30:00", "30m") == "2026-10-06T16:00:00Z"
    assert candle_close_iso("not a time", "30m") is None


def test_recent_events_are_newest_first_with_activation_and_deactivation():
    catalogs = {
        "BTCUSDT": [{
            "id": "pippo-30m-new-gen", "name": "Novera", "timeframe": "30m", "type": "LONG",
            "trades": [
                {"trade_no": 1, "side": "LONG", "entry_time": "2026-10-06 15:30:00", "entry_price": 100.0,
                 "exit_time": "2026-10-07 08:00:00", "exit_price": 99.0, "net_return_pct": -1.18,
                 "exit_reason": "Force_Close_MA", "status": "CLOSED"},
                {"trade_no": 2, "side": "LONG", "entry_time": "2026-11-01 10:00:00", "entry_price": 101.0,
                 "exit_time": "RUNNING", "status": "OPEN"},
            ],
        }],
        "ETHUSDT": [],
    }
    events = recent_events(catalogs, limit=10)
    assert [e["type"] for e in events] == ["ALGO_ACTIVATED", "ALGO_DEACTIVATED", "ALGO_ACTIVATED"]
    assert events[0]["event_time"] == "2026-11-01T10:30:00Z"
    assert events[1]["event_time"] == "2026-10-07T08:30:00Z"
    assert events[1]["pnl_pct"] == -1.18
    assert events[1]["event_key"] == event_key("EXIT", "BTCUSDT", "pippo-30m-new-gen", "2026-10-06 15:30:00")


def test_feed_lists_active_algos_across_both_assets():
    engine = lse.LiveSignalEngine()
    btc = engine.get_model("pure-macro-weekly-ma55", "BTCUSDT")
    btc.position_status, btc.direction = "OPEN", "SHORT"
    btc.entry_price, btc.entry_time, btc.current_sl, btc.target_tp = 78354.0, "2026-10-26 00:00:00", 0.0, 0.0
    eth = engine.get_model("pippo-30m-alpha", "ETHUSDT")
    eth.position_status, eth.direction = "OPEN", "LONG"
    eth.entry_price, eth.entry_time, eth.current_sl, eth.target_tp = 2000.0, "2026-12-01 10:00:00", 1900.0, 3500.0
    engine.last_price, engine.last_price_eth = 60000.0, 2100.0

    feed = build_signal_feed(engine, {"BTCUSDT": [], "ETHUSDT": []})
    active = {(row["asset"], row["strategy_id"]): row for row in feed["active"]}
    assert set(active) == {("BTCUSDT", "pure-macro-weekly-ma55"), ("ETHUSDT", "pippo-30m-alpha")}
    weekly = active[("BTCUSDT", "pure-macro-weekly-ma55")]
    assert weekly["activated_at"] == "2026-11-02T00:00:00Z"
    assert weekly["stop_loss"] is None and weekly["take_profit"] is None
    assert round(weekly["floating_pnl_pct"], 2) == round((78354 - 60000) / 78354 * 100, 2)
    assert active[("ETHUSDT", "pippo-30m-alpha")]["current_price"] == 2100.0
    assert len(feed["standby"]) == 21  # 14 BTC (incl. Aurelis V2, Aurelis Short, B48 Runner) + 9 ETH (incl. B48 Runner) - 2 active


def test_engine_broadcasts_are_stamped_with_candle_close_time():
    sent = []

    class Recorder:
        async def broadcast(self, event):
            sent.append(event)

    stamper = lse._EventStamper(Recorder(), event_time="2026-11-02T00:00:00Z", timeframe="1w")
    asyncio.run(stamper.broadcast({"type": "NEW_SIGNAL"}))
    asyncio.run(stamper.broadcast({"type": "SIGNAL_EXIT", "event_time": "kept"}))
    assert sent[0] == {"type": "NEW_SIGNAL", "event_time": "2026-11-02T00:00:00Z", "timeframe": "1w"}
    assert sent[1]["event_time"] == "kept"


def test_signal_events_reach_the_public_socket_only_as_content_free_pings():
    from entitlements import redact_broadcast_message

    message = {
        "type": "NEW_SIGNAL", "asset": "BTCUSDT", "event_time": "2026-12-02T05:00:00Z",
        "ticket": {"strategy_id": "pippo-30m-alpha", "entry_price": 60000, "stop_loss": 57000},
    }
    assert redact_broadcast_message(message) == {"type": "SIGNAL_ACTIVITY", "event_time": "2026-12-02T05:00:00Z"}
    exit_message = {"type": "SIGNAL_EXIT", "strategy_id": "x", "trade": {"exit_price": 1}, "event_time": "t"}
    assert redact_broadcast_message(exit_message) == {"type": "SIGNAL_ACTIVITY", "event_time": "t"}
    assert redact_broadcast_message({"type": "NEW_SIGNAL", "simulated": True, "ticket": {}}) is None


def test_simulated_floor_signal_never_opens_an_engine_position():
    from pixel_floor import PixelFloorEngine
    from live_signal_engine import live_signal_engine

    model = live_signal_engine.get_model("pippo-30m-alpha", "BTCUSDT")
    before = (model.position_status, model.entry_price, len(model.recent_trades))
    ticket = PixelFloorEngine().trigger_signal("pippo-30m-alpha", "Aurelis", "LONG", 60000.0, "BTCUSDT")
    assert ticket["simulated"] is True
    assert (model.position_status, model.entry_price, len(model.recent_trades)) == before


def test_yearly_buy_and_hold_runs_from_january_open_to_december_close():
    import pandas as pd
    from market_stats import yearly_buy_and_hold

    days = pd.date_range("2019-12-30", "2021-03-01", freq="D", tz="UTC")
    closes = [100.0 + i for i in range(len(days))]
    opens = [c - 0.5 for c in closes]
    df = pd.DataFrame({"timestamp": (days.as_unit("ms").asi8), "open": opens, "close": closes})
    rows = {r["year"]: r for r in yearly_buy_and_hold(df)}
    assert rows[2020]["start_price"] == opens[2]           # 2020-01-01 open
    assert rows[2020]["end_price"] == closes[367]          # 2020-12-31 close
    assert rows[2020]["return_pct"] == round((closes[367] / opens[2] - 1) * 100, 2)
    assert rows[2021]["ytd"] is True and rows[2020]["ytd"] is False


def test_monthly_buy_and_hold_open_to_close_and_partial_month():
    import pandas as pd
    from market_stats import monthly_buy_and_hold

    days = pd.date_range("2026-01-01", "2026-02-10", freq="D", tz="UTC")
    opens = [100.0 + i for i in range(len(days))]
    closes = [o + 0.5 for o in opens]
    df = pd.DataFrame({"timestamp": days.as_unit("ms").asi8, "open": opens, "close": closes})
    rows = monthly_buy_and_hold(df)
    jan, feb = rows
    assert (jan["year"], jan["month"]) == (2026, 1)
    assert jan["start_price"] == 100.0 and jan["end_price"] == closes[30]
    assert jan["return_pct"] == round((closes[30] / 100.0 - 1) * 100, 2)
    assert jan["partial"] is False and feb["partial"] is True


def test_buy_and_hold_drawdown_from_period_open():
    import pandas as pd
    from market_stats import yearly_buy_and_hold, monthly_buy_and_hold

    days = pd.date_range("2026-01-01", "2026-01-05", freq="D", tz="UTC")
    df = pd.DataFrame({"timestamp": days.as_unit("ms").asi8,
                       "open": [100, 110, 120, 90, 100], "close": [110, 120, 90, 100, 130]})
    y = yearly_buy_and_hold(df)[0]
    m = monthly_buy_and_hold(df)[0]
    assert y["max_drawdown_pct"] == m["max_drawdown_pct"] == round((90 / 120 - 1) * 100, 2)
