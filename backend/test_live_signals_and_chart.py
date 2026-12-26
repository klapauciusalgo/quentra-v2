import sys
import os
import json
from datetime import datetime, timedelta
import asyncio
from pathlib import Path
from types import SimpleNamespace
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import main
import binance_ws as binance_ws_module
from binance_ws import BinanceManager
from live_signal_engine import LiveSignalEngine, StrategyModel, live_signal_engine, _closed_trade_entry_marker

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    ("stream_method", "expected_delay"),
    (("start_ticker_stream", 2), ("start_kline_stream", 5)),
)
def test_websocket_clean_close_applies_retry_backoff(monkeypatch, stream_method, expected_delay):
    class EmptyStream:
        def __aiter__(self):
            return self

        async def __anext__(self):
            raise StopAsyncIteration

    connect_calls = []

    class FakeConnection:
        def __init__(self, call_number):
            self.call_number = call_number

        async def __aenter__(self):
            if self.call_number <= 2:
                return EmptyStream()
            raise asyncio.CancelledError

        async def __aexit__(self, _exc_type, _exc_value, _traceback):
            return False

    def fake_connect(*_args, **_kwargs):
        connect_calls.append(True)
        return FakeConnection(len(connect_calls))

    sleep_calls = []

    async def fake_sleep(delay):
        sleep_calls.append(delay)

    monkeypatch.setattr(binance_ws_module.websockets, "connect", fake_connect)
    monkeypatch.setattr(binance_ws_module.asyncio, "sleep", fake_sleep)

    asyncio.run(getattr(BinanceManager(), stream_method)())

    assert len(connect_calls) == 3
    assert sleep_calls == [expected_delay, expected_delay * 1.5]

@pytest.fixture(scope="module")
def client(tmp_path_factory):
    import live_signal_engine as engine_module
    from catalog_storage import ensure_runtime_catalog, runtime_catalog_path

    fixture_root = tmp_path_factory.mktemp("live-runtime")
    fixture_data = fixture_root / "backend" / "data"
    fixture_data.mkdir(parents=True)
    for filename in ("strategies.json", "strategies_eth.json"):
        source = REPO_ROOT / "backend" / "data" / filename
        (fixture_data / filename).write_bytes(source.read_bytes())
    ensure_runtime_catalog("BTCUSDT", fixture_root)
    ensure_runtime_catalog("ETHUSDT", fixture_root)
    runtime_paths = {
        "BTCUSDT": runtime_catalog_path("BTCUSDT", fixture_root),
        "ETHUSDT": runtime_catalog_path("ETHUSDT", fixture_root),
    }

    patcher = pytest.MonkeyPatch()
    patcher.setattr(main, "effective_catalog_path", lambda symbol: runtime_paths[symbol.upper()])
    patcher.setattr(main, "reload_local_catalog", lambda *_args: None)
    patcher.setattr(engine_module, "__file__", str(fixture_root / "backend" / "live_signal_engine.py"))
    try:
        main.load_data_into_memory()
        with TestClient(main.app) as c:
            yield c
    finally:
        patcher.undo()

def test_trailing_kline_backfill_paginates_until_latest_closed_bar():
    import pandas as pd

    interval_ms = 1_800_000
    base = 1_699_999_200_000
    latest_closed = base + (6 * interval_ms)
    calls = []

    def fake_fetch(symbol, timeframe, limit, start_time):
        calls.append((symbol, timeframe, limit, start_time))
        bars = []
        timestamp = start_time
        while timestamp <= latest_closed and len(bars) < limit:
            bars.append({
                "timestamp": timestamp,
                "time": timestamp // 1000,
                "datetime": "2023-11-14 00:00:00",
                "open": 100.0,
                "high": 101.0,
                "low": 99.0,
                "close": 100.5,
                "volume": 10.0,
                "close_time": timestamp + interval_ms - 1,
            })
            timestamp += interval_ms
        return bars

    source = pd.DataFrame([{
        "timestamp": base,
        "time": base // 1000,
        "open": 100.0,
        "high": 101.0,
        "low": 99.0,
        "close": 100.0,
        "volume": 10.0,
    }])

    result = main._backfill_trailing_klines(
        source,
        symbol="BTCUSDT",
        timeframe="30m",
        fetch_fn=fake_fetch,
        now_ms=base + (7 * interval_ms) + 1,
        page_limit=2,
    )

    assert result["timestamp"].tolist() == [base + (i * interval_ms) for i in range(7)]
    # The last stored bar is re-fetched so a partial candle gets replaced.
    assert len(calls) == 4
    assert calls[0][2] == 2
    assert calls[0][3] == base
    assert calls[-1][3] == base + (6 * interval_ms)
    # Re-fetched final OHLCV wins over the stored (possibly partial) bar.
    assert result["close"].iloc[0] == 100.5


def test_backfill_weekly_uses_monday_aligned_candles():
    import pandas as pd

    week_ms = 604_800_000
    monday_nov_16 = int(pd.Timestamp("2026-11-16", tz="UTC").timestamp() * 1000)
    monday_nov_23 = monday_nov_16 + week_ms
    # Wednesday 2026-12-02: the Nov 23 week closed on Sunday Nov 29.
    now_ms = int(pd.Timestamp("2026-12-02 04:00", tz="UTC").timestamp() * 1000)

    def fake_fetch(symbol, timeframe, limit=1000, start_time=None):
        bars = []
        ts = start_time
        while ts + week_ms <= now_ms and len(bars) < limit:
            bars.append({
                "timestamp": ts, "open": 1.0, "high": 2.0, "low": 0.5,
                "close": 1.5, "volume": 1.0, "close_time": ts + week_ms - 1,
            })
            ts += week_ms
        return bars

    source = pd.DataFrame([{
        "timestamp": monday_nov_16, "open": 1.0, "high": 2.0,
        "low": 0.5, "close": 1.0, "volume": 1.0,
    }])
    result = main._backfill_trailing_klines(
        source, symbol="BTCUSDT", timeframe="1w", fetch_fn=fake_fetch, now_ms=now_ms,
    )
    assert result["timestamp"].tolist() == [monday_nov_16, monday_nov_23]


def test_reload_local_catalog_uses_effective_runtime_path(tmp_path, monkeypatch):
    runtime = tmp_path / "strategies.json"
    runtime_catalog = [{"id": "runtime-only", "name": "Runtime Strategy"}]
    runtime.write_text(json.dumps(runtime_catalog))
    previous_catalog = main.STRATEGIES_CATALOG
    previous_map = main.STRATEGIES_MAP
    monkeypatch.setattr(main, "effective_catalog_path", lambda symbol: runtime)

    try:
        main.reload_local_catalog("BTCUSDT")
        assert main.STRATEGIES_CATALOG == runtime_catalog
        assert main.STRATEGIES_MAP == {"runtime-only": runtime_catalog[0]}
    finally:
        main.STRATEGIES_CATALOG = previous_catalog
        main.STRATEGIES_MAP = previous_map


def test_weekly_macro_restore_rebuilds_stale_active_ticket():
    """A persisted short regime must not keep a stale long ticket after restore."""
    import pandas as pd

    engine = LiveSignalEngine()
    model = StrategyModel(
        "test-mavora",
        "Mavora",
        "1w",
        "LONG",
        {
            "execution": "weekly_ma55_regime",
            "mode": "long_short",
            "sl_pct": 0.0,
            "be_pct": 0.0,
            "tp_pct": 0.0,
        },
    )
    engine.strategies["pure-macro-weekly-ma55"] = model

    closes = [100.0] * 54 + [90.0]
    candles = pd.DataFrame(
        {
            "time": range(len(closes)),
            "timestamp": [i * 604800 for i in range(len(closes))],
            "datetime": [f"2026-01-{i + 1:02d} 00:00:00" for i in range(len(closes))],
            "open": closes,
            "high": closes,
            "low": closes,
            "close": closes,
            "volume": [1.0] * len(closes),
        }
    )
    candles["MA55"] = candles["close"].rolling(55).mean()
    engine.candle_buffers["1w"] = candles

    model.position_status = "OPEN"
    model.direction = "SHORT"
    model.entry_price = 90.0
    model.entry_time = "2026-01-28 00:00:00"
    model.active_ticket = {
        "direction": "LONG",
        "action": "BUY",
        "entry_price": 90.0,
    }

    engine._restore_weekly_macro_position("BTCUSDT")

    assert model.direction == "SHORT"
    assert model.active_ticket["direction"] == "SHORT"
    assert model.active_ticket["action"] == "SELL"


def test_weekly_macro_restore_reconciles_previous_regime_ledger(tmp_path, monkeypatch):
    """Cold-start recovery closes the prior regime before opening the current one."""
    import pandas as pd
    import live_signal_engine as engine_module
    from catalog_storage import ensure_runtime_catalog, runtime_catalog_path

    backend_data = tmp_path / "backend" / "data"
    backend_data.mkdir(parents=True)
    (backend_data / "strategies.json").write_text(
        json.dumps(
            [
                {
                    "id": "pure-macro-weekly-ma55",
                    "name": "Mavora",
                    "trades": [
                        {
                            "trade_no": 1,
                            "side": "SHORT",
                            "type": "SHORT",
                            "entry_time": "2026-01-01 00:00:00",
                            "exit_time": "RUNNING",
                            "entry_price": 90.0,
                            "exit_price": 90.0,
                            "status": "OPEN",
                            "is_active": True,
                        }
                    ],
                    "markers": [],
                    "has_active_signal": True,
                    "active_ticket": {
                        "direction": "SHORT",
                        "action": "SELL",
                        "entry_price": 90.0,
                    },
                }
            ]
        )
    )
    ensure_runtime_catalog("BTCUSDT", tmp_path)
    monkeypatch.setattr(
        engine_module,
        "__file__",
        str(tmp_path / "backend" / "live_signal_engine.py"),
    )

    engine = LiveSignalEngine()
    candles = pd.DataFrame(
        {
            "time": range(56),
            "timestamp": [i * 604800 for i in range(56)],
            "datetime": pd.date_range("2026-01-01", periods=56, freq="W-MON").strftime("%Y-%m-%d %H:%M:%S"),
            "open": [100.0] * 54 + [90.0, 110.0],
            "high": [100.0] * 54 + [90.0, 110.0],
            "low": [100.0] * 54 + [90.0, 110.0],
            "close": [100.0] * 54 + [90.0, 110.0],
            "volume": [1.0] * 56,
        }
    )
    candles["MA55"] = candles["close"].rolling(55).mean()
    engine.candle_buffers["1w"] = candles
    engine.sync_active_positions("BTCUSDT")
    engine._restore_weekly_macro_position("BTCUSDT")

    catalog = json.loads(runtime_catalog_path("BTCUSDT", tmp_path).read_text())
    strategy = next(item for item in catalog if item["id"] == "pure-macro-weekly-ma55")
    trades = strategy["trades"]

    assert [trade["status"] for trade in trades] == ["CLOSED", "OPEN"]
    assert [trade["side"] for trade in trades] == ["SHORT", "LONG"]
    assert trades[-1]["entry_price"] == 110.0
    assert strategy["active_ticket"]["direction"] == "LONG"
    assert strategy["active_ticket"]["action"] == "BUY"


def test_protection_rules_use_intrabar_extremes_and_sl_precedence():
    engine = LiveSignalEngine()
    config = {"sl_pct": 0.05, "be_pct": 0.0, "tp_pct": 0.20, "partial_tp": 0.0}

    long_model = StrategyModel("test-intrabar-long", "Test Intrabar Long", "30m", "LONG", config, "BTCUSDT")
    long_model.position_status = "OPEN"
    long_model.entry_price = 100.0

    long_model.current_sl = 95.0
    long_model.target_tp = 120.0
    long_events = engine._evaluate_closed_position(
        long_model,
        100.0,
        "2026-09-26 01:00:00",
        high_price=125.0,
        low_price=94.0,
    )
    assert long_model.position_status == "FLAT"
    assert long_events[0]["trade"]["reason"] == "Stop_Loss"
    assert long_events[0]["trade"]["exit_price"] == 95.0

    short_model = StrategyModel("test-intrabar-short", "Test Intrabar Short", "30m", "SHORT", config, "ETHUSDT")
    short_model.position_status = "OPEN"
    short_model.entry_price = 100.0

    short_model.current_sl = 105.0
    short_model.target_tp = 80.0
    short_events = engine._evaluate_closed_position(
        short_model,
        90.0,
        "2026-09-26 01:00:00",
        high_price=103.0,
        low_price=79.0,
    )
    assert short_model.position_status == "FLAT"
    assert short_events[0]["trade"]["reason"] == "Take_Profit"
    assert short_events[0]["trade"]["exit_price"] == 80.0


def test_next_trade_number_uses_highest_persisted_id_when_ledger_has_gaps():
    from live_signal_engine import _next_trade_number

    trades = [
        {"trade_no": 447},
        {"trade_no": 449},
        {"trade_no": 451},
    ]

    assert _next_trade_number(trades) == 452


def test_latest_closed_trade_prefers_event_time_over_trade_number():
    current = {
        "trade_no": 451,
        "entry_time": "2026-10-04 08:00:00",
        "exit_time": "2026-10-05 15:30:00",
        "status": "CLOSED",
    }
    persisted = {
        "trade_no": 449,
        "entry_time": "2026-10-06 09:00:00",
        "exit_time": "2026-10-07 01:00:00",
        "status": "CLOSED",
    }

    selected = LiveSignalEngine._select_latest_closed_trade(current, persisted)

    assert selected["trade_no"] == 449


def test_binance_event_heartbeats_start_empty_and_record_real_events():
    manager = BinanceManager()

    assert manager.last_ticker_event_ms == {"BTCUSDT": 0, "ETHUSDT": 0}
    assert manager.last_kline_event_ms["BTCUSDT"]["30m"] == 0
    assert manager.last_kline_event_ms["ETHUSDT"]["30m"] == 0

    manager.record_ticker_event("BTCUSDT", 1_792_070_400_001)
    manager.record_kline_event("ETHUSDT", "30m", 1_792_070_400_002)

    assert manager.last_ticker_event_ms["BTCUSDT"] == 1_792_070_400_001
    assert manager.last_kline_event_ms["ETHUSDT"]["30m"] == 1_792_070_400_002


def test_signal_engine_records_actual_ticker_update_time():
    engine = LiveSignalEngine()

    assert engine.last_ticker_update_ms == {"BTCUSDT": 0, "ETHUSDT": 0}

    engine.on_ticker_tick(80_500.0, 1_792_070_400_003, symbol="BTCUSDT")

    assert engine.last_ticker_update_ms["BTCUSDT"] == 1_792_070_400_003
    assert engine.get_live_telemetry("BTCUSDT")["engine_last_update_ms"] == 1_792_070_400_003


def test_signal_engine_records_successful_closed_candle_update_time():
    class NoopBroadcaster:
        async def broadcast(self, _event):
            return None

    engine = LiveSignalEngine()
    engine.strategies = {}
    engine.strategies_eth = {}
    assert engine.last_closed_candle_update_ms["BTCUSDT"] == 0

    asyncio.run(engine.on_kline_closed("30m", {
        "time": 1774300000,
        "timestamp": 1774300000000,
        "open": 100.0,
        "high": 101.0,
        "low": 99.0,
        "close": 100.5,
        "volume": 10.0,
    }, NoopBroadcaster(), symbol="BTCUSDT"))

    assert engine.last_closed_candle_update_ms["BTCUSDT"] > 0
    assert engine.last_closed_candle_update_ms_by_timeframe["BTCUSDT"]["30m"] > 0


def test_system_status(client):
    res = client.get("/api/status")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "ONLINE"
    assert data["live_signal_engine"] == "AUTONOMOUS_ONLINE"
    assert data["macro_regime"] == "PROTECTED"
    assert "BULLISH EXPANSION" not in data["macro_regime"]
    assert data["strategies_count"] >= 8
    assert set(data["ticker_last_event_ms"]) == {"BTCUSDT", "ETHUSDT"}
    assert set(data["kline_last_event_ms"]) == {"BTCUSDT", "ETHUSDT"}
    assert set(data["signal_engine_last_update_ms"]) == {"BTCUSDT", "ETHUSDT"}
    assert set(data["signal_engine_last_closed_update_ms"]) == {"BTCUSDT", "ETHUSDT"}
    assert set(data["signal_engine_last_closed_update_ms_by_timeframe"]) == {"BTCUSDT", "ETHUSDT"}
    assert set(data["signal_engine_last_closed_update_ms_by_timeframe"]["BTCUSDT"]) == {"30m", "1h", "4h", "1d", "1w"}
    assert isinstance(data["kline_ws_connected"], bool)

def test_live_signals_telemetry(client, monkeypatch):
    async def verified_pro(_request):
        return True

    monkeypatch.setattr(main, "request_has_pro_access", verified_pro)
    res = client.get("/api/signals/live")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "AUTONOMOUS_ENGINE_LIVE"
    assert "strategies" in data
    assert "engine_last_update_ms" in data
    assert "engine_last_closed_update_ms" in data
    assert set(data["engine_last_closed_update_ms_by_timeframe"]) == {"30m", "1h", "4h", "1d", "1w"}
    
    # Check active strategies that have open positions
    # The shipped ledger decides which algos are in a position.
    source = json.loads((REPO_ROOT / "backend/data/strategies.json").read_text())
    ledger = {s["id"]: s["trades"][-1] for s in source if s["trades"][-1]["status"] == "OPEN"}
    open_strats = {s["strategy_id"]: s for s in data["strategies"] if s["position_status"] == "OPEN"}
    restored = set(ledger) & set(open_strats)
    assert len(restored) >= len(ledger) - 1  # a live tick may close one while the test runs
    for sid in restored:
        assert open_strats[sid]["entry_price"] == ledger[sid]["entry_price"]
        if open_strats[sid]["be_active"] and ledger[sid]["side"] == "LONG":
            assert open_strats[sid]["stop_loss"] > open_strats[sid]["entry_price"]  # breakeven locked in profit

def test_live_telemetry_prefers_newer_runtime_closed_trade(client, monkeypatch):
    async def verified_pro(_request):
        return True

    monkeypatch.setattr(main, "request_has_pro_access", verified_pro)
    runtime_path = Path(main.effective_catalog_path("BTCUSDT"))
    catalog = json.loads(runtime_path.read_text())
    strategy = next(item for item in catalog if item["id"] == "pippo-30m-grd")
    model = live_signal_engine.get_model("pippo-30m-grd", symbol="BTCUSDT")
    previous_model_close = model.last_closed_trade
    previous_trades = list(strategy.get("trades", []))
    from datetime import datetime, timedelta

    closed_exit_times = [
        str(trade.get("exit_time"))
        for trade in strategy.get("trades", [])
        if str(trade.get("status", "")).upper() in {"CLOSED", "EXITED", "FLAT"}
        and trade.get("exit_time")
    ]
    latest_exit = max(
        (datetime.strptime(value[:19], "%Y-%m-%d %H:%M:%S") for value in closed_exit_times),
        default=datetime(2026, 1, 1),
    )
    new_exit_time = (latest_exit + timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M:%S")
    new_entry_time = (latest_exit + timedelta(minutes=1)).strftime("%Y-%m-%d %H:%M:%S")
    strategy["trades"].append({
        "trade_no": 734,
        "side": "LONG",
        "type": "LONG",
        "entry_time": new_entry_time,
        "exit_time": new_exit_time,
        "entry_price": 84100.77,
        "exit_price": 84140.0,
        "net_return_pct": -0.13,
        "exit_reason": "Force_Close_MA",
        "status": "CLOSED",
        "is_active": False,
    })
    model.last_closed_trade = {
        "trade_no": 726,
        "exit_time": "2026-09-25 13:30:00",
        "exit_price": 83923.71,
        "status": "CLOSED",
    }
    try:
        runtime_path.write_text(json.dumps(catalog))
        response = client.get("/api/signals/live?symbol=BTCUSDT")
        assert response.status_code == 200
        strategy_telemetry = next(
            item for item in response.json()["strategies"]
            if item["strategy_id"] == "pippo-30m-grd"
        )
        assert strategy_telemetry["last_closed_trade"]["trade_no"] == 734
        assert strategy_telemetry["last_closed_trade"]["exit_price"] == 84140.0
    finally:
        strategy["trades"] = previous_trades
        runtime_path.write_text(json.dumps(catalog))
        model.last_closed_trade = previous_model_close

    res = client.get("/api/strategies")
    assert res.status_code == 200
    strategies = res.json()
    assert len(strategies) >= 8

    # Find Pippo 1h Enhanced
    p1h = next(s for s in strategies if s["id"] == "pippo-1h-enhanced")
    trades = p1h["trades"]
    markers = p1h["markers"]
    
    assert len(trades) >= 65
    assert len(markers) >= 130
    
    # The seed ledger is whatever the live engine last produced: Elaris may be
    # flat or in a trade. Check the active-trade contract only when it is open.
    latest_trade = trades[-1]
    active_entry_markers = [m for m in markers if m.get("isActive") is True]
    if latest_trade["status"] != "OPEN":
        assert all(t["status"] == "CLOSED" for t in trades)
        assert active_entry_markers == []
        return
    assert latest_trade["side"] == "LONG"
    assert latest_trade["entry_price"] > 0
    assert len(active_entry_markers) == 1
    assert active_entry_markers[0]["shape"] == "arrowUp"
    assert active_entry_markers[0]["color"] == "#30D158"
    assert "ACTIVE LONG" in active_entry_markers[0]["text"]
    if latest_trade.get("be_activated"):
        assert latest_trade["stop_loss"] > latest_trade["entry_price"]
        be_markers = [m for m in markers if m.get("isBreakeven") is True]
        assert len(be_markers) == 1
        assert be_markers[0]["shape"] == "circle"
        assert be_markers[0]["color"] == "#FF9F0A"
        assert "BE LOCKED" in be_markers[0]["text"]


def _runtime_engine_with_strategy(tmp_path, monkeypatch, strategy_id, trades):
    import shutil
    import live_signal_engine as engine_module
    from catalog_storage import ensure_runtime_catalog, runtime_catalog_path

    backend_data = tmp_path / "backend" / "data"
    backend_data.mkdir(parents=True)
    for filename in ("strategies.json", "strategies_eth.json"):
        shutil.copy(REPO_ROOT / "backend" / "data" / filename, backend_data / filename)
    runtime_path = ensure_runtime_catalog("BTCUSDT", tmp_path)
    monkeypatch.setattr(
        engine_module,
        "__file__",
        str(tmp_path / "backend" / "live_signal_engine.py"),
    )

    catalog = json.loads(runtime_path.read_text())
    strategy = next(item for item in catalog if item["id"] == strategy_id)
    strategy["trades"] = trades
    strategy["markers"] = []
    strategy.pop("trade_no_high_water_mark", None)
    runtime_path.write_text(json.dumps(catalog))

    engine = LiveSignalEngine()
    model = StrategyModel(
        strategy_id,
        strategy.get("name", strategy_id),
        "30m",
        "LONG",
        {},
        symbol="BTCUSDT",
    )
    return engine, model, runtime_path


def test_live_close_is_persisted_idempotently(tmp_path, monkeypatch):
    engine, model, runtime_path = _runtime_engine_with_strategy(
        tmp_path,
        monkeypatch,
        "pippo-30m-grd",
        [],
    )
    record = {
        "side": "LONG",
        "type": "LONG",
        "entry_time": "2026-09-26 08:00:00",
        "exit_time": "2026-09-28 00:30:00",
        "entry_price": 84100.77,
        "exit_price": 84140.0,
        "gross_return_pct": 0.05,
        "net_return_pct": -0.13,
        "reason": "Force Close MA (-0.5%)",
        "status": "CLOSED",
    }

    engine._persist_closed_trade(model, record)
    engine._persist_closed_trade(model, record)

    catalog = json.loads(runtime_path.read_text())
    strategy = next(item for item in catalog if item["id"] == "pippo-30m-grd")
    assert len(strategy["trades"]) == 1
    assert strategy["trades"][0]["trade_no"] == 1
    exit_markers = [marker for marker in strategy["markers"] if marker.get("eventType") == "exit"]
    entry_markers = [marker for marker in strategy["markers"] if marker.get("eventType") == "entry"]
    assert len(exit_markers) == 1
    assert len(entry_markers) == 1
    assert entry_markers[0]["tradeNo"] == 1
    assert entry_markers[0]["entryPrice"] == record["entry_price"]
    assert exit_markers[0]["tradeNo"] == 1


def test_live_close_replaces_legacy_open_entry_with_one_canonical_closed_marker(tmp_path, monkeypatch):
    open_trade = {
        "trade_no": 1,
        "entry_time": "2026-09-26 08:00:00",
        "exit_time": "RUNNING",
        "entry_price": 84100.77,
        "exit_price": 84100.77,
        "status": "OPEN",
        "is_active": True,
    }
    engine, model, runtime_path = _runtime_engine_with_strategy(
        tmp_path,
        monkeypatch,
        "pippo-30m-grd",
        [open_trade],
    )
    catalog = json.loads(runtime_path.read_text())
    strategy = next(item for item in catalog if item["id"] == "pippo-30m-grd")
    strategy["markers"] = [{
        "time": "2026-09-26 08:00:00",
        "position": "belowBar",
        "shape": "arrowUp",
        "text": "ACTIVE LONG @ $84,100.77",
        "entryPrice": 84100.77,
        "side": "LONG",
        "tradeNo": 1,
        "status": "OPEN",
        "isActive": True,
        "eventType": "entry",
    }]
    runtime_path.write_text(json.dumps(catalog))

    engine._persist_closed_trade(model, {
        "side": "LONG",
        "type": "LONG",
        "entry_time": "2026-09-26 08:00:00",
        "exit_time": "2026-09-28 00:30:00",
        "entry_price": 84100.77,
        "exit_price": 84140.0,
        "gross_return_pct": 0.05,
        "net_return_pct": -0.13,
        "reason": "Force Close MA (-0.5%)",
        "status": "CLOSED",
    })

    catalog = json.loads(runtime_path.read_text())
    strategy = next(item for item in catalog if item["id"] == "pippo-30m-grd")
    entries = [marker for marker in strategy["markers"] if marker.get("tradeNo") == 1 and marker.get("eventType") == "entry"]
    assert len(entries) == 1
    assert entries[0]["text"] == "ENTRY LONG @ $84,100.77"
    assert entries[0]["status"] == "CLOSED"
    assert entries[0]["isActive"] is False
    assert entries[0]["entryPrice"] == 84100.77
    assert isinstance(entries[0]["time"], int)


def test_live_close_terminal_duplicate_deduplicates_legacy_entry_timestamp(tmp_path, monkeypatch):
    closed_trade = {
        "trade_no": 1,
        "side": "SHORT",
        "type": "SHORT",
        "entry_time": "2026-09-26 08:00:00",
        "exit_time": "2026-09-28 00:30:00",
        "entry_price": 84100.77,
        "exit_price": 84140.0,
        "gross_return_pct": 0.05,
        "net_return_pct": -0.13,
        "status": "CLOSED",
        "is_active": False,
    }
    engine, model, runtime_path = _runtime_engine_with_strategy(
        tmp_path,
        monkeypatch,
        "pippo-30m-grd",
        [closed_trade],
    )
    catalog = json.loads(runtime_path.read_text())
    strategy = next(item for item in catalog if item["id"] == "pippo-30m-grd")
    strategy["markers"] = [{
        "time": "2026-09-26 08:00:00",
        "position": "aboveBar",
        "shape": "arrowDown",
        "text": "ENTRY SHORT @ $84,100.77",
        "entryPrice": 84100.77,
        "side": "SHORT",
        "tradeNo": 1,
        "status": "CLOSED",
        "isActive": False,
        "eventType": "entry",
    }]
    runtime_path.write_text(json.dumps(catalog))

    engine._persist_closed_trade(model, {
        "side": "SHORT",
        "type": "SHORT",
        "entry_time": "2026-09-26 08:00:00",
        "exit_time": "2026-09-28 00:30:00",
        "entry_price": 84100.77,
        "exit_price": 84140.0,
        "gross_return_pct": 0.05,
        "net_return_pct": -0.13,
        "reason": "Force Close MA (-0.5%)",
        "status": "CLOSED",
    })

    catalog = json.loads(runtime_path.read_text())
    strategy = next(item for item in catalog if item["id"] == "pippo-30m-grd")
    entries = [marker for marker in strategy["markers"] if marker.get("tradeNo") == 1 and marker.get("eventType") == "entry"]
    assert len(entries) == 1
    assert entries[0]["text"] == "ENTRY SHORT @ $84,100.77"
    assert entries[0]["side"] == "SHORT"


def test_live_close_terminal_duplicate_preserves_one_canonical_legacy_exit_marker(tmp_path, monkeypatch):
    closed_trade = {
        "trade_no": 1,
        "side": "SHORT",
        "type": "SHORT",
        "entry_time": "2026-09-26 08:00:00",
        "exit_time": "2026-09-28 00:30:00",
        "entry_price": 84100.77,
        "exit_price": 84140.0,
        "gross_return_pct": 0.05,
        "net_return_pct": -0.13,
        "status": "CLOSED",
        "is_active": False,
    }
    engine, model, runtime_path = _runtime_engine_with_strategy(
        tmp_path,
        monkeypatch,
        "pippo-30m-grd",
        [closed_trade],
    )
    catalog = json.loads(runtime_path.read_text())
    strategy = next(item for item in catalog if item["id"] == "pippo-30m-grd")
    strategy["markers"] = [{
        "time": "2026-09-28 00:30:00",
        "shape": "circle",
        "position": "aboveBar",
        "exitPrice": 84140.0,
        "tradeNo": 1,
        "status": "CLOSED",
        "isActive": False,
        "eventType": "exit",
    }]
    runtime_path.write_text(json.dumps(catalog))

    engine._persist_closed_trade(model, {
        "side": "SHORT",
        "type": "SHORT",
        "entry_time": "2026-09-26 08:00:00",
        "exit_time": "2026-09-28 00:30:00",
        "entry_price": 84100.77,
        "exit_price": 84140.0,
        "gross_return_pct": 0.05,
        "net_return_pct": -0.13,
        "reason": "Force Close MA (-0.5%)",
        "status": "CLOSED",
    })

    catalog = json.loads(runtime_path.read_text())
    strategy = next(item for item in catalog if item["id"] == "pippo-30m-grd")
    exits = [marker for marker in strategy["markers"] if marker.get("tradeNo") == 1 and marker.get("eventType") == "exit"]
    assert len(exits) == 1
    assert exits[0]["shape"] == "arrowUp"
    assert exits[0]["position"] == "belowBar"
    assert exits[0]["side"] == "SHORT"


def test_live_close_terminal_duplicate_replaces_active_legacy_entry_without_trade_number(tmp_path, monkeypatch):
    closed_trade = {
        "trade_no": 1,
        "side": "LONG",
        "type": "LONG",
        "entry_time": "2026-09-26 08:00:00",
        "exit_time": "2026-09-28 00:30:00",
        "entry_price": 84100.77,
        "exit_price": 84140.0,
        "gross_return_pct": 0.05,
        "net_return_pct": -0.13,
        "status": "CLOSED",
        "is_active": False,
    }
    engine, model, runtime_path = _runtime_engine_with_strategy(
        tmp_path,
        monkeypatch,
        "pippo-30m-grd",
        [closed_trade],
    )
    catalog = json.loads(runtime_path.read_text())
    strategy = next(item for item in catalog if item["id"] == "pippo-30m-grd")
    strategy["markers"] = [{
        "time": "2026-09-26 08:00:00",
        "position": "belowBar",
        "shape": "arrowUp",
        "entryPrice": 84100.77,
        "side": "LONG",
        "status": "OPEN",
        "isActive": True,
        "eventType": "entry",
    }]
    runtime_path.write_text(json.dumps(catalog))

    engine._persist_closed_trade(model, {
        "side": "LONG",
        "type": "LONG",
        "entry_time": "2026-09-26 08:00:00",
        "exit_time": "2026-09-28 00:30:00",
        "entry_price": 84100.77,
        "exit_price": 84140.0,
        "gross_return_pct": 0.05,
        "net_return_pct": -0.13,
        "reason": "Force Close MA (-0.5%)",
        "status": "CLOSED",
    })

    catalog = json.loads(runtime_path.read_text())
    strategy = next(item for item in catalog if item["id"] == "pippo-30m-grd")
    entries = [marker for marker in strategy["markers"] if marker.get("eventType") == "entry"]
    assert len(entries) == 1
    assert entries[0]["tradeNo"] == 1
    assert entries[0]["status"] == "CLOSED"
    assert entries[0]["isActive"] is False


@pytest.mark.parametrize("entry_time,entry_price", [
    (None, 100.0),
    ("not-a-time", 100.0),
    ("2026-09-26 08:00:00", None),
    ("2026-09-26 08:00:00", "not-a-price"),
    ("2026-09-26 08:00:00", float("nan")),
    ("2026-09-26 08:00:00", float("inf")),
])
def test_closed_trade_entry_marker_rejects_invalid_lifecycle_fields(entry_time, entry_price):
    assert _closed_trade_entry_marker({
        "trade_no": 1,
        "side": "LONG",
        "entry_time": entry_time,
        "entry_price": entry_price,
    }) is None


def test_close_does_not_use_single_open_row_when_lifecycle_identity_disagrees(tmp_path, monkeypatch):
    open_trade = {
        "trade_no": 1,
        "side": "LONG",
        "type": "LONG",
        "entry_time": "2026-09-26 08:00:00",
        "exit_time": "RUNNING",
        "entry_price": 100.0,
        "exit_price": 100.0,
        "status": "OPEN",
        "is_active": True,
    }
    engine, model, runtime_path = _runtime_engine_with_strategy(
        tmp_path,
        monkeypatch,
        "pippo-30m-grd",
        [open_trade],
    )
    catalog = json.loads(runtime_path.read_text())
    strategy = next(item for item in catalog if item["id"] == "pippo-30m-grd")
    strategy["markers"] = [
        {
            "time": "2026-09-26 08:00:00",
            "position": "belowBar",
            "shape": "arrowUp",
            "entryPrice": 100.0,
            "tradeNo": 1,
            "status": "OPEN",
            "isActive": True,
            "eventType": "entry",
        },
        {
            "time": "2026-09-26 09:00:00",
            "position": "aboveBar",
            "shape": "circle",
            "exitPrice": 100.0,
            "tradeNo": 1,
            "isBreakeven": True,
            "isActive": False,
            "eventType": "breakeven",
        },
    ]
    runtime_path.write_text(json.dumps(catalog))
    record = {
        "side": "LONG",
        "type": "LONG",
        "entry_time": "2026-09-27 08:00:00",
        "exit_time": "2026-09-28 00:30:00",
        "entry_price": 101.0,
        "exit_price": 102.0,
        "gross_return_pct": 0.5,
        "net_return_pct": 0.32,
        "reason": "Force Close MA (-0.5%)",
        "status": "CLOSED",
    }

    engine._persist_closed_trade(model, record)

    catalog = json.loads(runtime_path.read_text())
    strategy = next(item for item in catalog if item["id"] == "pippo-30m-grd")
    persisted_open = next(trade for trade in strategy["trades"] if trade["trade_no"] == 1)
    persisted_close = next(trade for trade in strategy["trades"] if trade["trade_no"] == 2)
    assert persisted_open["status"] == "OPEN"
    assert persisted_open["entry_time"] == open_trade["entry_time"]
    assert persisted_close["status"] == "CLOSED"
    assert persisted_close["entry_time"] == record["entry_time"]
    active_entry = next(marker for marker in strategy["markers"] if marker.get("tradeNo") == 1 and marker.get("eventType") == "entry")
    assert active_entry["isActive"] is True
    assert active_entry["status"] == "OPEN"


def test_close_allocation_preserves_high_water_mark_after_deduplication(tmp_path, monkeypatch):
    duplicate = {
        "side": "LONG",
        "type": "LONG",
        "entry_time": "2026-09-26 08:00:00",
        "exit_time": "2026-09-28 00:30:00",
        "entry_price": 100.0,
        "exit_price": 101.0,
        "status": "CLOSED",
        "is_active": False,
    }
    engine, model, runtime_path = _runtime_engine_with_strategy(
        tmp_path,
        monkeypatch,
        "pippo-30m-grd",
        [{**duplicate, "trade_no": 449}, {**duplicate, "trade_no": 451}],
    )
    record = {
        "side": "LONG",
        "type": "LONG",
        "entry_time": "2026-09-29 08:00:00",
        "exit_time": "2026-09-30 00:30:00",
        "entry_price": 200.0,
        "exit_price": 201.0,
        "gross_return_pct": 0.5,
        "net_return_pct": 0.32,
        "reason": "Structure_Exit",
        "status": "CLOSED",
    }

    engine._persist_closed_trade(model, record)

    catalog = json.loads(runtime_path.read_text())
    strategy = next(item for item in catalog if item["id"] == "pippo-30m-grd")
    assert [trade["trade_no"] for trade in strategy["trades"]] == [449, 452]
    assert strategy["trade_no_high_water_mark"] == 452


def test_open_and_replay_allocation_preserve_high_water_mark_after_deduplication(tmp_path, monkeypatch):
    duplicate = {
        "side": "LONG",
        "type": "LONG",
        "entry_time": "2026-09-26 08:00:00",
        "exit_time": "2026-09-28 00:30:00",
        "entry_price": 100.0,
        "exit_price": 101.0,
        "status": "CLOSED",
        "is_active": False,
    }

    engine, model, runtime_path = _runtime_engine_with_strategy(
        tmp_path,
        monkeypatch,
        "pippo-30m-grd",
        [{**duplicate, "trade_no": 449}, {**duplicate, "trade_no": 451}],
    )
    model.entry_time = "2026-10-01 08:00:00"
    model.entry_price = 300.0
    model.current_sl = 290.0
    model.target_tp = 330.0
    model.be_active = False
    model.partial_taken = False
    engine._persist_opened_trade(model, {"entry_price": 300.0})

    catalog = json.loads(runtime_path.read_text())
    strategy = next(item for item in catalog if item["id"] == "pippo-30m-grd")
    assert [trade["trade_no"] for trade in strategy["trades"]] == [449, 452]
    assert strategy["trade_no_high_water_mark"] == 452

    replay_engine, replay_model, replay_runtime_path = _runtime_engine_with_strategy(
        tmp_path / "replay",
        monkeypatch,
        "pippo-30m-grd",
        [{**duplicate, "trade_no": 449}, {**duplicate, "trade_no": 451}],
    )
    replayed = {
        **duplicate,
        "entry_time": "2026-10-01 08:00:00",
        "exit_time": "2026-10-02 00:30:00",
        "entry_price": 300.0,
        "exit_price": 302.0,
        "net_return_pct": 0.4,
        "gross_return_pct": 0.58,
        "exit_reason": "Replay_Close",
    }
    persisted = replay_engine._persist_replayed_closed_trades(replay_model, [replayed], "BTCUSDT")

    replay_catalog = json.loads(replay_runtime_path.read_text())
    replay_strategy = next(item for item in replay_catalog if item["id"] == "pippo-30m-grd")
    assert [trade["trade_no"] for trade in replay_strategy["trades"]] == [449, 452]
    assert replay_strategy["trade_no_high_water_mark"] == 452
    assert persisted[-1]["trade_no"] == 452


def test_replayed_valid_close_is_persisted_idempotently(tmp_path, monkeypatch):
    import shutil
    import live_signal_engine as engine_module
    from catalog_storage import ensure_runtime_catalog, runtime_catalog_path

    backend_data = tmp_path / "backend" / "data"
    backend_data.mkdir(parents=True)
    for filename in ("strategies.json", "strategies_eth.json"):
        shutil.copy(REPO_ROOT / "backend" / "data" / filename, backend_data / filename)
    ensure_runtime_catalog("BTCUSDT", tmp_path)
    monkeypatch.setattr(
        engine_module,
        "__file__",
        str(tmp_path / "backend" / "live_signal_engine.py"),
    )

    engine = LiveSignalEngine()
    model = engine.get_model("pippo-30m-grd", symbol="BTCUSDT")
    before = next(s for s in json.loads(runtime_catalog_path("BTCUSDT", tmp_path).read_text()) if s["id"] == "pippo-30m-grd")
    next_no = max([before.get("trade_no_high_water_mark") or 0] + [t["trade_no"] for t in before["trades"]]) + 1
    replayed = {
        "symbol": "BTC/USDT",
        "asset": "BTCUSDT",
        "side": "LONG",
        "type": "LONG",
        "entry_time": "2099-01-01 08:00:00",
        "exit_time": "2099-01-02 00:30:00",
        "entry_price": 84100.77,
        "exit_price": 84140.0,
        "gross_return_pct": 0.05,
        "net_return_pct": -0.13,
        "exit_reason": "Force Close MA (-0.5%)",
        "be_activated": False,
        "status": "CLOSED",
    }

    first = engine._persist_replayed_closed_trades(model, [replayed], "BTCUSDT")
    second = engine._persist_replayed_closed_trades(model, [replayed], "BTCUSDT")

    runtime_path = runtime_catalog_path("BTCUSDT", tmp_path)
    catalog = json.loads(runtime_path.read_text())
    strategy = next(item for item in catalog if item["id"] == "pippo-30m-grd")
    matches = [
        trade for trade in strategy["trades"]
        if trade.get("entry_time") == replayed["entry_time"]
        and trade.get("exit_time") == replayed["exit_time"]
    ]
    trade_no = matches[0]["trade_no"] if matches else None
    trade_markers = [
        marker for marker in strategy["markers"]
        if marker.get("tradeNo") == trade_no
    ]

    assert len(matches) == 1
    assert trade_no == next_no
    assert len(trade_markers) == 2
    assert {marker.get("eventType") for marker in trade_markers} == {"entry", "exit"}
    assert first[-1]["trade_no"] == next_no
    assert second[-1]["trade_no"] == next_no


def test_replayed_close_collapses_duplicate_trade_ledger_entries(tmp_path, monkeypatch):
    import shutil
    import live_signal_engine as engine_module
    from catalog_storage import ensure_runtime_catalog, runtime_catalog_path

    backend_data = tmp_path / "backend" / "data"
    backend_data.mkdir(parents=True)
    for filename in ("strategies.json", "strategies_eth.json"):
        shutil.copy(REPO_ROOT / "backend" / "data" / filename, backend_data / filename)
    runtime_path = ensure_runtime_catalog("BTCUSDT", tmp_path)
    monkeypatch.setattr(engine_module, "__file__", str(tmp_path / "backend" / "live_signal_engine.py"))

    catalog = json.loads(runtime_path.read_text())
    strategy = next(item for item in catalog if item["id"] == "pippo-30m-new-gen")
    duplicate = {
        "trade_no": 448,
        "side": "LONG",
        "type": "LONG",
        "entry_time": "2026-09-29 23:00:00",
        "exit_time": "2026-10-02 17:00:00",
        "entry_price": 83759.03,
        "exit_price": 84584.74,
        "gross_return_pct": 0.99,
        "net_return_pct": 0.81,
        "exit_reason": "Force_Close_MA",
        "status": "CLOSED",
        "is_active": False,
    }
    strategy["trades"] = [
        {
            **duplicate,
            "trade_no": 447,
            "exit_reason": "Force_Close_MA",
        },
        duplicate,
        {**duplicate, "trade_no": 449},
        {**duplicate, "trade_no": 450},
    ]
    strategy["markers"] = [
        {
            "time": "2026-10-02 17:00:00",
            "text": f"EXIT Force_Close_MA #{number}",
            "exitPrice": 84584.74,
            "pnlPct": 0.81,
            "eventType": "exit",
            "tradeNo": number,
        }
        for number in (447, 448, 449, 450)
    ]
    runtime_path.write_text(json.dumps(catalog))

    engine = LiveSignalEngine()
    model = engine.get_model("pippo-30m-new-gen", symbol="BTCUSDT")
    replayed = {
        **duplicate,
        "trade_no": None,
        "reason": "Force_Close_MA",
    }
    persisted = engine._persist_replayed_closed_trades(model, [replayed], "BTCUSDT")

    result = json.loads(runtime_path.read_text())
    strategy = next(item for item in result if item["id"] == "pippo-30m-new-gen")
    matches = [
        trade for trade in strategy["trades"]
        if trade.get("entry_time") == duplicate["entry_time"]
        and trade.get("exit_time") == duplicate["exit_time"]
        and trade.get("entry_price") == duplicate["entry_price"]
        and trade.get("exit_price") == duplicate["exit_price"]
    ]
    assert [trade["trade_no"] for trade in matches] == [447]
    assert len(strategy["markers"]) == 2
    assert {marker.get("tradeNo") for marker in strategy["markers"]} == {447}
    assert {marker.get("eventType") for marker in strategy["markers"]} == {"entry", "exit"}
    assert persisted[-1]["trade_no"] == 447


def test_runtime_catalogs_have_unique_trade_identities_for_all_assets():
    from catalog_storage import runtime_catalog_path
    from live_signal_engine import _trade_ledger_identity

    for symbol in ("BTCUSDT", "ETHUSDT"):
        catalog = json.loads(runtime_catalog_path(symbol, REPO_ROOT).read_text())
        for strategy in catalog:
            identities = [_trade_ledger_identity(trade) for trade in strategy.get("trades", [])]
            assert len(identities) == len(set(identities)), strategy["id"]


def test_catalog_markers_match_trade_lifecycle_for_all_assets_and_strategies(client, monkeypatch):
    """Historical exits must not be rendered as sells for an open trade."""
    async def verified_pro(_request):
        return True

    monkeypatch.setattr(main, "request_has_pro_access", verified_pro)
    for symbol in ["BTCUSDT", "ETHUSDT"]:
        res = client.get(f"/api/strategies?symbol={symbol}")
        assert res.status_code == 200
        for strategy in res.json():
            trades_by_no = {
                trade.get("trade_no"): trade
                for trade in strategy.get("trades", [])
                if trade.get("trade_no") is not None
            }
            for marker in strategy.get("markers", []):
                trade_no = marker.get("tradeNo")
                if trade_no not in trades_by_no:
                    assert not (
                        marker.get("isBreakeven") is not True
                        and (
                            marker.get("exitPrice") is not None
                            or marker.get("pnlPct") is not None
                            or str(marker.get("text", "")).upper().startswith(("EXIT", "CLOSE"))
                        )
                    ), f"orphan exit marker in {symbol}/{strategy['id']}: {marker}"
                    continue

                trade = trades_by_no[trade_no]
                is_open = str(trade.get("status", "")).upper() in {"OPEN", "RUNNING"}
                is_exit = marker.get("isBreakeven") is not True and (
                    marker.get("exitPrice") is not None
                    or marker.get("pnlPct") is not None
                    or str(marker.get("text", "")).upper().startswith(("EXIT", "CLOSE"))
                )
                assert not (is_open and is_exit), (
                    f"exit marker attached to open trade in "
                    f"{symbol}/{strategy['id']}: {marker}"
                )

            open_trades = [
                trade for trade in strategy.get("trades", [])
                if str(trade.get("status", "")).upper() in {"OPEN", "RUNNING"}
            ]
            if open_trades:
                open_trade_no = open_trades[-1].get("trade_no")
                active_entries = [
                    marker for marker in strategy.get("markers", [])
                    if marker.get("isActive") is True and marker.get("isBreakeven") is not True
                ]
                active_breakevens = [
                    marker for marker in strategy.get("markers", [])
                    if marker.get("isBreakeven") is True and marker.get("tradeNo") == open_trade_no
                ]
                assert len(active_entries) == 1, (
                    f"expected one active entry marker in {symbol}/{strategy['id']}, "
                    f"got {active_entries}"
                )
                assert active_entries[0].get("tradeNo") == open_trade_no
                assert active_entries[0].get("eventType") == "entry"
                assert abs(
                    float(active_entries[0].get("entryPrice"))
                    - float(open_trades[-1].get("entry_price"))
                ) < 0.01
                assert len(active_breakevens) <= 1, (
                    f"duplicate breakeven markers in {symbol}/{strategy['id']}: "
                    f"{active_breakevens}"
                )
                if open_trades[-1].get("be_activated") is True:
                    assert len(active_breakevens) == 1
                    assert active_breakevens[0].get("eventType") == "breakeven"
            else:
                assert not [
                    marker for marker in strategy.get("markers", [])
                    if marker.get("isActive") is True
                    or marker.get("isBreakeven") is True
                    or str(marker.get("status", "")).upper() == "OPEN"
                ], f"live marker leaked into flat {symbol}/{strategy['id']}"

            assert not [
                marker for marker in strategy.get("markers", [])
                if marker.get("isBreakeven") is True and marker.get("tradeNo") is None
            ], f"orphan breakeven marker in {symbol}/{strategy['id']}"


@pytest.mark.parametrize(
    "catalog_path",
    [
        REPO_ROOT / "backend/data/strategies.json",
        REPO_ROOT / "backend/data/strategies_eth.json",
        REPO_ROOT / "frontend/src/data/strategiesData.json",
        REPO_ROOT / "frontend/src/data/strategiesData_eth.json",
    ],
)
def test_persisted_catalog_marker_lifecycle_clean(catalog_path):
    """Bundled catalogs must not carry duplicate or orphan live markers."""
    with open(catalog_path) as handle:
        strategies = json.load(handle)
    is_public_catalog = "frontend" in catalog_path.parts and "src" in catalog_path.parts

    for strategy in strategies:
        trades = strategy.get("trades", [])
        by_no = {
            str(trade.get("trade_no")): trade
            for trade in trades
            if trade.get("trade_no") is not None
        }
        open_trades = [
            trade for trade in trades
            if str(trade.get("status", "")).upper() in {"OPEN", "RUNNING"}
        ]
        active_entries = [
            marker for marker in strategy.get("markers", [])
            if marker.get("isActive") is True and marker.get("isBreakeven") is not True
        ]
        breakevens = [
            marker for marker in strategy.get("markers", [])
            if marker.get("isBreakeven") is True
        ]
        if open_trades:
            current = open_trades[-1]
            assert len(active_entries) == 1, strategy["id"]
            assert str(active_entries[0].get("tradeNo")) == str(current.get("trade_no"))
            assert active_entries[0].get("eventType") == "entry"
            assert abs(float(active_entries[0]["entryPrice"]) - float(current["entry_price"])) < 0.01
            expected_be = current.get("be_activated") is True
            if is_public_catalog:
                assert not breakevens, strategy["id"]
            else:
                assert len(breakevens) == (1 if expected_be else 0), strategy["id"]
            if expected_be and not is_public_catalog:
                assert str(breakevens[0].get("tradeNo")) == str(current.get("trade_no"))
                assert breakevens[0].get("eventType") == "breakeven"
        else:
            assert not active_entries, strategy["id"]
            assert not breakevens, strategy["id"]

        assert all(marker.get("tradeNo") is not None for marker in breakevens)
        for marker in strategy.get("markers", []):
            if marker.get("isBreakeven") is True:
                assert str(marker.get("tradeNo")) in by_no

def test_runtime_breakeven_markers_are_canonical():
    engine = LiveSignalEngine()

    direct = StrategyModel(
        "test-be-direct", "Test BE Direct", "30m", "LONG",
        {"sl_pct": 0.05, "be_pct": 0.03, "tp_pct": 0.75}, "BTCUSDT"
    )
    direct.position_status = "OPEN"
    direct.entry_price = 100.0
    direct.entry_time = "2026-09-26 00:00:00"
    direct.current_sl = 95.0
    direct.target_tp = 175.0
    direct.active_markers = [{
        "time": 178,
        "entryPrice": 100.0,
        "side": "LONG",
        "status": "OPEN",
        "isActive": True,
        "eventType": "entry",
        "tradeNo": 41,
    }]
    engine._evaluate_closed_position(direct, 104.0, "2026-09-26 01:00:00")
    direct_be = [m for m in direct.active_markers if m.get("isBreakeven") is True]
    assert len(direct_be) == 1
    assert direct_be[0]["eventType"] == "breakeven"
    assert direct_be[0]["tradeNo"] == 41
    assert direct_be[0]["exitPrice"] == 100.2

    partial = StrategyModel(
        "test-be-partial", "Test BE Partial", "30m", "LONG",
        {"sl_pct": 0.05, "be_pct": 0.04, "tp_pct": 0.75, "partial_tp": 0.04, "partial_weight": 0.30}, "BTCUSDT"
    )
    partial.position_status = "OPEN"
    partial.entry_price = 100.0
    partial.entry_time = "2026-09-26 00:00:00"
    partial.current_sl = 95.0
    partial.target_tp = 175.0
    partial.active_markers = [{
        "time": 178,
        "entryPrice": 100.0,
        "side": "LONG",
        "status": "OPEN",
        "isActive": True,
        "eventType": "entry",
        "tradeNo": 42,
    }]
    engine._evaluate_closed_position(partial, 104.0, "2026-09-26 01:00:00")
    partial_be = [m for m in partial.active_markers if m.get("isBreakeven") is True]
    assert len(partial_be) == 1
    assert partial_be[0]["eventType"] == "breakeven"
    assert partial_be[0]["tradeNo"] == 42
    assert partial_be[0]["exitPrice"] == 100.2


def _some_open_trade(strategy):
    """The running trade of a shipped catalog, or its last trade reopened: whether
    an algo is in a position depends on when the snapshot was exported."""
    last = dict(strategy["trades"][-1])
    if last.get("status") != "OPEN":
        last.update(status="OPEN", exit_time="RUNNING", is_active=True,
                    stop_loss=round(last["entry_price"] * 0.92, 2), take_profit=round(last["entry_price"] * 1.75, 2))
    return last


def test_static_catalog_open_trade_is_not_restored_without_runtime_overlay(tmp_path, monkeypatch):
    import live_signal_engine as engine_module

    backend_data = tmp_path / "backend" / "data"
    backend_data.mkdir(parents=True)
    source = json.loads((REPO_ROOT / "backend/data/strategies.json").read_text())
    strategy = next(item for item in source if item["id"] == "pippo-1h-enhanced")
    strategy["trades"] = [_some_open_trade(strategy)]
    (backend_data / "strategies.json").write_text(json.dumps(source, indent=2))

    fake_module_file = tmp_path / "backend" / "live_signal_engine.py"
    fake_module_file.write_text("")
    monkeypatch.setattr(engine_module, "__file__", str(fake_module_file))
    model = StrategyModel(
        "pippo-1h-enhanced", "Pippo 1h Enhanced", "1h", "LONG",
        {"sl_pct": 0.08, "be_pct": 0.05, "tp_pct": 0.75}, "BTCUSDT"
    )
    engine = LiveSignalEngine()
    engine.strategies = {model.strat_id: model}

    engine.sync_active_positions("BTCUSDT")

    assert model.position_status == "FLAT"
    assert model.active_ticket is None


def test_persist_open_trade_uses_runtime_overlay_and_leaves_static_catalogs_unchanged(tmp_path, monkeypatch):
    import live_signal_engine as engine_module
    from catalog_storage import runtime_catalog_path
    backend_data = tmp_path / "backend" / "data"
    frontend_data = tmp_path / "frontend" / "src" / "data"
    backend_data.mkdir(parents=True)
    frontend_data.mkdir(parents=True)
    source = json.loads((REPO_ROOT / "backend/data/strategies.json").read_text())
    strategy = next(item for item in source if item["id"] == "pippo-1h-enhanced")
    open_trade = _some_open_trade(strategy)
    strategy["trades"] = [t for t in strategy["trades"] if t["trade_no"] != open_trade["trade_no"]] + [open_trade]
    duplicate = dict(open_trade)
    duplicate["trade_no"] = 999
    minute_later = datetime.fromisoformat(open_trade["entry_time"]) + timedelta(minutes=1)
    duplicate["entry_time"] = minute_later.strftime("%Y-%m-%d %H:%M:%S")
    for path in [backend_data / "strategies.json", frontend_data / "strategiesData.json"]:
        path.write_text(json.dumps(source, indent=2))
    backend_before = (backend_data / "strategies.json").read_bytes()
    frontend_before = (frontend_data / "strategiesData.json").read_bytes()

    runtime_source = json.loads((backend_data / "strategies.json").read_text())
    runtime_strategy = next(item for item in runtime_source if item["id"] == "pippo-1h-enhanced")
    runtime_strategy["trades"].append(duplicate)
    (backend_data / "strategies.json").write_text(json.dumps(runtime_source, indent=2))
    backend_before = (backend_data / "strategies.json").read_bytes()

    fake_module_file = tmp_path / "backend" / "live_signal_engine.py"
    fake_module_file.write_text("")
    monkeypatch.setattr(engine_module, "__file__", str(fake_module_file))
    monkeypatch.setattr(main, "reload_local_catalog", lambda *_args: None)
    model = StrategyModel(
        "pippo-1h-enhanced", "Pippo 1h Enhanced", "1h", "LONG",
        {"sl_pct": 0.08, "be_pct": 0.05, "tp_pct": 0.75}, "BTCUSDT"
    )
    model.entry_price = open_trade["entry_price"]
    model.entry_time = open_trade["entry_time"]
    model.current_sl = open_trade["stop_loss"]
    model.target_tp = open_trade["take_profit"]
    model.be_active = True
    LiveSignalEngine()._persist_opened_trade(model, {})

    result = json.loads(runtime_catalog_path("BTCUSDT", tmp_path).read_text())
    result_strategy = next(item for item in result if item["id"] == model.strat_id)
    open_records = [item for item in result_strategy["trades"] if item.get("status") == "OPEN"]
    assert len(open_records) == 1
    # No snapshot file here, so the static open rows were dropped and this is a new
    # row; its number may be higher, because trade numbers are never reused.
    assert (open_records[0]["entry_time"], open_records[0]["entry_price"]) == (open_trade["entry_time"], open_trade["entry_price"])
    assert open_records[0]["trade_no"] >= open_trade["trade_no"]
    assert (backend_data / "strategies.json").read_bytes() == backend_before
    assert (frontend_data / "strategiesData.json").read_bytes() == frontend_before


def test_exit_price_only_marker_is_classified_as_close():
    assert main._is_close_marker({"exitPrice": 99.0}) is True


def test_individual_strategy_detail_endpoint(client):
    all_strategies = [
        "pippo-30m-alpha", "pippo-1h-enhanced", "pippo-4h-original",
        "pippo-30m-scalp", "pippo-30m-new-gen", "pippo-30m-grd"
    ]
    for sid in all_strategies:
        res = client.get(f"/api/strategies/{sid}")
        assert res.status_code == 200
        data = res.json()
        assert data["id"] == sid
        assert data["has_active_signal"] is False
        assert all(
            str(trade.get("status", "")).upper() not in {"OPEN", "RUNNING"}
            for trade in data.get("trades", [])
        )
        assert all(marker.get("isActive") is not True for marker in data.get("markers", []))


def _assert_force_close_exits_are_recorded(trades):
    """Force-close exits (replay-recovered and live) are stored as closed trades with their reason and return.

    Checks the shape, not one specific trade: trade numbers and prices change whenever the
    runtime catalog is replayed."""
    fc = [t for t in trades if str(t.get("exit_reason", "")).replace("_", " ").startswith("Force Close MA")]
    assert fc, "no Force Close MA exits in the catalog"
    for t in fc[-20:]:
        assert t["status"] == "CLOSED"
        assert t["exit_price"] > 0 and t["entry_price"] > 0
        assert isinstance(t["net_return_pct"], (int, float))

def test_pippo_30m_new_gen_details(client, monkeypatch):
    async def verified_pro(_request):
        return True

    monkeypatch.setattr(main, "request_has_pro_access", verified_pro)
    res = client.get("/api/strategies/pippo-30m-new-gen")
    assert res.status_code == 200
    data = res.json()
    assert data["name"] == "Novera"
    assert data["timeframe"] == "30m"
    assert data["type"] == "LONG"
    closed_trades = [trade for trade in data["trades"] if trade.get("status") == "CLOSED"]
    assert data["metrics"]["total_trades"] == len(closed_trades)
    assert data["metrics"]["total_trades"] >= 400  # runtime catalog grows; exact counts shift after replays
    assert data["metrics"]["win_rate_pct"] > 0
    assert data["metrics"]["profit_factor"] > 0
    assert len(data["yearly_stats"]) == 7
    # Verify all 7 years are positive
    assert all(y["total_return_pct"] > 0 for y in data["yearly_stats"])

    _assert_force_close_exits_are_recorded(data["trades"])
    active_trades = [trade for trade in data["trades"] if trade.get("status") in {"OPEN", "RUNNING"}]
    assert data["has_active_signal"] is (len(active_trades) > 0)

def test_closed_trade_and_marker_contract_is_canonical(client, monkeypatch):
    async def verified_pro(_request):
        return True

    monkeypatch.setattr(main, "request_has_pro_access", verified_pro)
    res = client.get("/api/strategies/pippo-30m-new-gen")
    assert res.status_code == 200
    data = res.json()

    # A terminal trade can never remain active because of a legacy flag.
    assert all(
        trade.get("is_active") is not True
        for trade in data["trades"]
        if str(trade.get("status", "")).upper() == "CLOSED"
    )

    # The API boundary must emit chart-compatible seconds even when disk data
    # contains legacy datetime strings.
    assert all(isinstance(marker.get("time"), int) for marker in data["markers"])

    # Every persisted exit event must carry enough metadata for the frontend
    # to classify it as a close, including legacy arrow-shaped exits.
    exit_markers = [
        marker for marker in data["markers"]
        if str(marker.get("text", "")).upper().startswith("EXIT")
    ]
    assert exit_markers
    assert all(
        marker.get("exitPrice") is not None
        or marker.get("pnlPct") is not None
        or marker.get("eventType") == "exit"
        for marker in exit_markers
    )

def test_live_telemetry_public_redacts_latest_closed_trade(client):
    res = client.get("/api/signals/live")
    assert res.status_code == 200
    strategy = next(item for item in res.json()["strategies"] if item["strategy_id"] == "pippo-30m-new-gen")
    assert "last_closed_trade" not in strategy


def test_live_telemetry_restores_latest_closed_trade_for_pro(client, monkeypatch):
    async def verified_pro(_request):
        return True

    monkeypatch.setattr(main, "request_has_pro_access", verified_pro)
    res = client.get("/api/signals/live")
    assert res.status_code == 200
    strategy = next(item for item in res.json()["strategies"] if item["strategy_id"] == "pippo-30m-new-gen")
    assert strategy["last_closed_trade"] is not None
    assert strategy["last_closed_trade"]["status"] == "CLOSED"

def test_pippo_30m_grd_details(client, monkeypatch):
    async def verified_pro(_request):
        return True

    monkeypatch.setattr(main, "request_has_pro_access", verified_pro)
    res = client.get("/api/strategies/pippo-30m-grd")
    assert res.status_code == 200
    data = res.json()
    assert data["name"] == "Kairon"
    assert data["timeframe"] == "30m"
    assert data["type"] == "LONG"
    closed_trades = [trade for trade in data["trades"] if trade.get("status") == "CLOSED"]
    assert data["metrics"]["total_trades"] == len(closed_trades)
    assert data["metrics"]["total_trades"] >= 650
    assert data["metrics"]["win_rate_pct"] > 0
    assert data["metrics"]["profit_factor"] > 0
    assert len(data["yearly_stats"]) == 7

    _assert_force_close_exits_are_recorded(data["trades"])
    active_trades = [trade for trade in data["trades"] if trade.get("status") in {"OPEN", "RUNNING"}]
    assert data["has_active_signal"] is (len(active_trades) > 0)


def test_strategy_detail_endpoint_defaults_to_free_redaction(client):
    response = client.get("/api/strategies/pippo-30m-grd")
    assert response.status_code == 200
    payload = response.json()
    assert payload["entitlements"] == {
        "strategy_logic": False,
        "execution_parameters": False,
        "strategy_rules": False,
    }
    for restricted_key in ("logic_summary", "recommended_for", "active_ticket", "markers"):
        assert restricted_key not in payload
    assert set(payload["parameters"]) <= {"timeframe", "commission"}
    assert "entry_swing" in payload["locked_parameters"]
    assert payload["trades"]
    assert all(
        "entry_price" not in trade
        and "exit_price" not in trade
        and trade.get("status") not in {"OPEN", "RUNNING"}
        for trade in payload["trades"]
    )
    assert payload["has_active_signal"] is False
    assert payload["restricted_content"]["label"] == "ONLY FOR PRO USERS"


def test_strategy_detail_endpoint_returns_restricted_fields_for_verified_pro(client, monkeypatch):
    async def verified_pro(_request):
        return True

    monkeypatch.setattr(main, "request_has_pro_access", verified_pro)
    monkeypatch.setattr(main, "request_can_view_rules", verified_pro)
    response = client.get("/api/strategies/pippo-30m-grd")
    assert response.status_code == 200
    payload = response.json()
    assert payload["entitlements"] == {
        "strategy_logic": True,
        "execution_parameters": True,
        "strategy_rules": True,
    }
    assert payload["logic_summary"]
    assert payload["recommended_for"]
    assert payload["parameters"]["entry_swing"]
    if payload["has_active_signal"]:
        assert payload["active_ticket"] is not None
        assert any("stop_loss" in trade and "take_profit" in trade for trade in payload["trades"])
    else:
        # A strategy can be legitimately flat when its entry regime is not active.
        assert payload["active_ticket"] is None
    assert isinstance(payload["markers"], list)
    assert "restricted_content" not in payload


def test_signal_endpoints_apply_entitlement_redaction(client, monkeypatch):
    free_live = client.get("/api/signals/live?symbol=BTCUSDT")
    assert free_live.status_code == 200
    free_payload = free_live.json()
    assert free_payload["entitlements"]["execution_parameters"] is False
    assert all(
        "stop_loss" not in strategy
        and "take_profit" not in strategy
        and "next_entry_trigger" not in strategy
        for strategy in free_payload["strategies"]
    )

    free_ticket = client.get("/api/signals/ticket?strategy_id=pippo-30m-grd&symbol=BTCUSDT")
    assert free_ticket.status_code == 200
    assert free_ticket.json()["status"] == "PROTECTED"
    assert "entry_price" not in free_ticket.json()
    assert "stop_loss" not in free_ticket.json()
    assert "take_profit" not in free_ticket.json()

    free_floor = client.get("/api/floor").json()
    assert free_floor["signal_ticket"]["status"] == "PROTECTED"
    assert "stop_loss" not in free_floor["signal_ticket"]
    assert "take_profit" not in free_floor["signal_ticket"]
    assert free_floor["market_regime"] == {"status": "PROTECTED"}
    assert free_floor["eth_market_regime"] == {"status": "PROTECTED"}
    assert all(
        agent.get("reasoning_log") == ["Exact entry, protection, and target levels are reserved for Pro users."]
        for agent in free_floor["agents"]
    )

    async def verified_pro(_request):
        return True

    monkeypatch.setattr(main, "request_has_pro_access", verified_pro)
    pro_ticket = client.get("/api/signals/ticket?strategy_id=pippo-30m-grd&symbol=BTCUSDT").json()
    assert pro_ticket["entry_price"] > 0
    assert pro_ticket["stop_loss"] is not None
    assert pro_ticket["take_profit"] is not None

    pro_floor = client.get("/api/floor").json()
    assert pro_floor["signal_ticket"]["stop_loss"] is not None

    for tf in ["30m", "1h", "4h", "1d"]:
        res = client.get(f"/api/klines?timeframe={tf}&limit=100")
        assert res.status_code == 200
        data = res.json()
        assert data["data_source"].startswith("local_parquet")
        assert len(data["candles"]) == 100
        assert data["candles"][-1]["close"] > 10_000.0  # BTC, not ETH (no fixed market level)

def test_close_signal_endpoint_requires_auth_and_redacts_free_trade(client, monkeypatch):
    unauthenticated = client.post("/api/signals/close?strategy_id=pippo-30m-grd&symbol=BTCUSDT")
    assert unauthenticated.status_code == 401

    model = SimpleNamespace(position_status="OPEN", strat_id="pippo-30m-grd", name="Pippo 30m Grd")
    trade = {
        "trade_no": 900,
        "status": "CLOSED",
        "entry_price": 100,
        "exit_price": 101,
        "stop_loss": 95,
        "take_profit": 120,
        "exit_reason": "Force Close MA (-0.5%)",
    }
    monkeypatch.setattr(live_signal_engine, "get_model", lambda *_args, **_kwargs: model)
    monkeypatch.setattr(live_signal_engine, "get_last_price", lambda *_args, **_kwargs: 101)
    monkeypatch.setattr(live_signal_engine, "_close_position", lambda *_args, **_kwargs: trade)

    async def authenticated(_request):
        return True

    async def free(_request):
        return False

    async def verified_pro(_request):
        return True

    monkeypatch.setattr(main, "request_has_authenticated_user", authenticated)
    monkeypatch.setattr(main, "request_has_pro_access", verified_pro)
    monkeypatch.setattr(main, "request_is_admin", free)

    # Signed in, even as Pro, is not enough: only the operator closes a signal.
    free_response = client.post(
        "/api/signals/close?strategy_id=pippo-30m-grd&symbol=BTCUSDT",
        headers={"Authorization": "Bearer test-token"},
    )
    assert free_response.status_code == 403

    monkeypatch.setattr(main, "request_is_admin", verified_pro)
    response = client.post(
        "/api/signals/close?strategy_id=pippo-30m-grd&symbol=BTCUSDT",
        headers={"Authorization": "Bearer test-token"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "CLOSED"
    assert payload["trade"]["entry_price"] == 100
    assert payload["trade"]["stop_loss"] == 95
    assert payload["trade"]["take_profit"] == 120
    assert payload["trade"]["exit_reason"] == "Force Close MA (-0.5%)"


def test_mutating_floor_endpoints_require_the_admin(client, monkeypatch):
    async def unauthenticated(_request):
        return False

    async def authenticated(_request):
        return True

    async def free(_request):
        return False

    monkeypatch.setattr(main, "request_has_authenticated_user", unauthenticated)
    monkeypatch.setattr(main, "request_has_pro_access", authenticated)
    monkeypatch.setattr(main, "request_is_admin", free)

    simulate = client.post("/api/floor/simulate-signal?strategy_id=pippo-30m-grd&symbol=BTCUSDT")
    select = client.post("/api/floor/select-agent?agent_id=quant")

    assert simulate.status_code == 401
    assert select.status_code == 401

    monkeypatch.setattr(main, "request_has_authenticated_user", authenticated)
    simulate = client.post("/api/floor/simulate-signal?strategy_id=pippo-30m-grd&symbol=BTCUSDT")
    select = client.post("/api/floor/select-agent?agent_id=quant")

    assert simulate.status_code == 403
    assert select.status_code == 403


def test_public_websocket_cannot_mutate_floor_agent(client):
    previous_agent = main.floor_engine.active_agent_id
    with client.websocket_connect("/ws") as websocket:
        snapshot = websocket.receive_json()
        assert snapshot["type"] == "SNAPSHOT"
        websocket.send_json({"action": "SELECT_AGENT", "agent_id": "quant"})
        response = websocket.receive_json()

    assert response["type"] == "ERROR"
    assert response["code"] == "PROTECTED_ACTION"
    assert main.floor_engine.active_agent_id == previous_agent


@pytest.mark.parametrize("path", ["/billing", "/landing", "/random-path", "/app/random-path"])
def test_unknown_frontend_routes_return_branded_spa_404(client, path):
    response = client.get(path)
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("text/html")
    assert 'id="root"' in response.text


def test_known_frontend_routes_remain_available(client):
    assert client.get("/").status_code == 200
    assert client.get("/app").status_code == 200
    assert client.get("/app/").status_code == 200


def test_free_api_does_not_expose_rule_bearing_reason_strings(client):
    endpoints = (
        "/api/strategies?symbol=BTCUSDT",
        "/api/strategies/pippo-30m-grd?symbol=BTCUSDT",
        "/api/strategies?symbol=ETHUSDT",
        "/api/strategies/pippo-30m-alpha?symbol=ETHUSDT",
        "/api/signals/live?symbol=BTCUSDT",
        "/api/floor",
    )
    restricted_fragments = (
        "force close ma",
        "force_close_ma",
        "fast_breakeven",
        "be locked @",
        "structure_exit",
        "bearish choch",
        "weekly close < ma55",
        "active long @",
        "active short @",
    )
    restricted_keys = {
        "partial_exit_price",
        "partial_position_pct",
        "stop_loss",
        "take_profit",
        "breakeven_trigger",
        "entry_confluence_ok",
        "exit_confluence_ok",
        "structural_floor",
        "major_swing_level",
        "next_entry_trigger",
    }

    def find_leaks(value, path="$", leaks=None):
        if leaks is None:
            leaks = []
        if isinstance(value, dict):
            for key, nested in value.items():
                if key in restricted_keys and nested not in (None, False):
                    leaks.append(f"{path}.{key}: restricted value")
                if isinstance(nested, str):
                    lower = nested.lower()
                    for fragment in restricted_fragments:
                        if fragment in lower:
                            leaks.append(f"{path}.{key}: {fragment}")
                if key in {"isActive", "is_active"} and nested is True:
                    leaks.append(f"{path}.{key}: active state")
                if key in {"status", "position_status"} and str(nested).upper() in {"OPEN", "RUNNING", "IN_POSITION"}:
                    leaks.append(f"{path}.{key}: live state")
                if key == "exit_time" and str(nested).upper() == "RUNNING":
                    leaks.append(f"{path}.{key}: running state")
                find_leaks(nested, f"{path}.{key}", leaks)
        elif isinstance(value, list):
            for index, nested in enumerate(value):
                find_leaks(nested, f"{path}[{index}]", leaks)
        return leaks

    for endpoint in endpoints:
        response = client.get(endpoint)
        assert response.status_code == 200
        assert find_leaks(response.json(), endpoint) == []



def test_klines_endpoint_uses_canonical_cache_not_ticker_override(client):
    previous_connected = main.binance_manager.is_connected
    previous_ticker = dict(main.binance_manager.ticker_data_map["BTCUSDT"])
    try:
        main.binance_manager.is_connected = True
        main.binance_manager.ticker_data_map["BTCUSDT"]["price"] = 12345.67
        expected = main.KLINES_CACHE["1h"][-1]
        res = client.get("/api/klines?symbol=BTCUSDT&timeframe=1h&limit=1")
        assert res.status_code == 200
        actual = res.json()["candles"][-1]
        matching_cache_candle = next(
            candle for candle in main.KLINES_CACHE["1h"]
            if candle["time"] == actual["time"]
        )
        assert actual["close"] == matching_cache_candle["close"]
        assert actual["close"] != 12345.67
        assert res.json()["data_source"] == "local_parquet_live_cache"
    finally:
        main.binance_manager.is_connected = previous_connected
        main.binance_manager.ticker_data_map["BTCUSDT"] = previous_ticker


def test_eth_system_status(client):
    res = client.get("/api/status")
    assert res.status_code == 200
    data = res.json()
    assert "ETHUSDT" in data["supported_assets"]
    assert "BTCUSDT" in data["supported_assets"]
    assert data["strategies_count_eth"] == 9
    assert data["latest_eth_price"] > 1000.0

def test_eth_ticker(client):
    res = client.get("/api/ticker?symbol=ETHUSDT")
    assert res.status_code == 200
    data = res.json()
    assert data["symbol"] == "ETHUSDT"
    assert data["price"] > 1000.0

def test_eth_klines_endpoint(client):
    for tf in ["30m", "1h", "4h", "1d", "1w"]:
        res = client.get(f"/api/klines?symbol=ETHUSDT&timeframe={tf}&limit=50")
        assert res.status_code == 200
        data = res.json()
        assert data["symbol"] == "ETHUSDT"
        assert len(data["candles"]) == 50
        assert 500.0 < data["candles"][-1]["close"] < 10000.0
        # Check MA indicators are present
        assert "ma25" in data["candles"][-1]
        assert "ma50" in data["candles"][-1]

def test_eth_strategies_catalog(client, monkeypatch):
    async def verified_pro(_request):
        return True

    monkeypatch.setattr(main, "request_has_pro_access", verified_pro)
    res = client.get("/api/strategies?symbol=ETHUSDT")
    assert res.status_code == 200
    strats = res.json()
    assert len(strats) == 9
    
    # Check Pippo 30M Alpha on ETH
    alpha = next((s for s in strats if s["id"] == "pippo-30m-alpha"), None)
    assert alpha is not None
    assert alpha["metrics"]["total_trades"] >= 90
    assert alpha["metrics"]["win_rate_pct"] > 60.0
    assert alpha["metrics"]["total_return_pct"] > 400.0
    assert len(alpha["trades"]) - alpha["metrics"]["total_trades"] in (0, 1)  # plus the open one
    assert len(alpha["markers"]) >= 2 * alpha["metrics"]["total_trades"]

    # Check Pippo 30m Grd on ETH
    grd = next((s for s in strats if s["id"] == "pippo-30m-grd"), None)
    assert grd is not None
    assert grd["metrics"]["total_trades"] >= 550

    # Check Pippo 1h Enhanced on ETH
    p1h = next((s for s in strats if s["id"] == "pippo-1h-enhanced"), None)
    assert p1h is not None
    assert p1h["metrics"]["total_trades"] >= 140
    assert p1h["metrics"]["total_return_pct"] > 500.0

def test_eth_strategy_detail_endpoint(client, monkeypatch):
    async def verified_pro(_request):
        return True

    monkeypatch.setattr(main, "request_has_pro_access", verified_pro)
    res = client.get("/api/strategies/pippo-30m-alpha?symbol=ETHUSDT")
    assert res.status_code == 200
    data = res.json()
    assert data["id"] == "pippo-30m-alpha"
    assert data["metrics"]["total_trades"] >= 90
    assert len(data["trades"]) - data["metrics"]["total_trades"] in (0, 1)

    # Non-existent strategy
    res404 = client.get("/api/strategies/non-existent-strat?symbol=ETHUSDT")
    assert res404.status_code == 404

def test_floor_with_eth_regime(client, monkeypatch):
    async def verified_pro(_request):
        return True

    monkeypatch.setattr(main, "request_has_pro_access", verified_pro)
    res = client.get("/api/floor")
    assert res.status_code == 200
    data = res.json()
    assert "market_regime" in data
    assert "eth_market_regime" in data
    assert data["market_regime"]["weekly_ma55"] > 50000.0 # BTC
    assert 2000.0 < data["eth_market_regime"]["weekly_ma55"] < 4000.0 # ETH MA55 (~2648.68)

def test_autonomous_buy_execution_and_breakeven_lock(client):
    """Verify that protection rules execute from completed candle closes only."""
    import asyncio
    from live_signal_engine import LiveSignalEngine, StrategyModel

    class BroadcastCollector:
        def __init__(self):
            self.events = []

        async def broadcast(self, event):
            self.events.append(event)
    
    # Create isolated test engine so production models are never touched
    test_engine = LiveSignalEngine()
    model = StrategyModel(
        strat_id="test-long-algo",
        name="Test Long Runner",
        tf="30m",
        direction="LONG",
        config={"sl_pct": 0.05, "be_pct": 0.03, "tp_pct": 0.20},
        symbol="BTCUSDT"
    )
    test_engine.strategies["test-long-algo"] = model
    
    # 1. Open Position (Simulate BUY signal)
    entry_price = 80000.0
    ticket = test_engine._open_position(model, entry_price)
    assert ticket["action"] == "BUY"
    assert ticket["direction"] == "LONG"
    assert model.position_status == "OPEN"
    assert model.current_sl == 76000.0 # -5%
    assert model.be_active is False

    collector = BroadcastCollector()

    # A ticker update only changes mark-to-market telemetry.
    now_ts = 1774300000
    be_price = 80000.0 * 1.035 # 82,800
    events = test_engine.on_ticker_tick(be_price, now_ts, symbol="BTCUSDT")
    assert events == []
    assert model.be_active is False

    # 2. The completed candle close locks Breakeven.
    asyncio.run(test_engine.on_kline_closed("30m", {
        "time": now_ts,
        "timestamp": now_ts * 1000,
        "open": 80000.0,
        "high": be_price,
        "low": 80000.0,
        "close": be_price,
        "volume": 1.0,
    }, collector, symbol="BTCUSDT"))
    events = collector.events

    be_events = [e for e in events if e.get("type") == "BREAKEVEN_LOCKED" and e.get("strategy_id") == "test-long-algo"]
    assert len(be_events) == 1
    assert model.be_active is True
    assert model.current_sl == 80160.0 # +0.2% locked above entry 80,000!

    # 3. A ticker crossing the stop does not close the position.
    exit_events = test_engine.on_ticker_tick(80150.0, now_ts + 10, symbol="BTCUSDT")
    assert exit_events == []
    assert model.position_status == "OPEN"

    # 4. The completed candle close executes the Breakeven stop.
    asyncio.run(test_engine.on_kline_closed("30m", {
        "time": now_ts + 1800,
        "timestamp": (now_ts + 1800) * 1000,
        "open": 80150.0,
        "high": 80150.0,
        "low": 80100.0,
        "close": 80150.0,
        "volume": 1.0,
    }, collector, symbol="BTCUSDT"))
    exit_events = collector.events
    closed = [e for e in exit_events if e.get("type") == "POSITION_CLOSED" and e.get("strategy_id") == "test-long-algo"]
    assert len(closed) == 1
    assert model.position_status == "FLAT"
    assert closed[0]["trade"]["reason"] == "Fast_Breakeven"
    assert closed[0]["trade"]["net_return_pct"] >= 0.0 # Profit preserved!

def test_autonomous_short_execution_and_take_profit(client):
    """Verify that Short protection rules execute from completed candle closes on ETH."""
    import asyncio
    from live_signal_engine import LiveSignalEngine, StrategyModel

    class BroadcastCollector:
        def __init__(self):
            self.events = []

        async def broadcast(self, event):
            self.events.append(event)
    
    test_engine = LiveSignalEngine()
    model = StrategyModel(
        strat_id="test-short-eth",
        name="Test Short ETH",
        tf="30m",
        direction="SHORT",
        config={"sl_pct": 0.05, "be_pct": 0.02, "tp_pct": 0.10},
        symbol="ETHUSDT"
    )
    test_engine.strategies_eth["test-short-eth"] = model

    # 1. Open Position (Simulate SELL signal)
    entry_price = 2800.0
    ticket = test_engine._open_position(model, entry_price)
    assert ticket["action"] == "SELL"
    assert ticket["direction"] == "SHORT"
    assert ticket["symbol"] == "ETH/USDT"
    assert model.current_sl == 2940.0 # +5% for short

    collector = BroadcastCollector()
    # 2. A ticker update does not lock Breakeven.
    now_ts = 1774300000
    events = test_engine.on_ticker_tick(2730.0, now_ts, symbol="ETHUSDT")
    assert events == []
    assert model.be_active is False

    # The completed candle close locks Breakeven.
    asyncio.run(test_engine.on_kline_closed("30m", {
        "time": now_ts,
        "timestamp": now_ts * 1000,
        "open": 2800.0,
        "high": 2800.0,
        "low": 2730.0,
        "close": 2730.0,
        "volume": 1.0,
    }, collector, symbol="ETHUSDT"))
    events = collector.events
    be_events = [e for e in events if e.get("type") == "BREAKEVEN_LOCKED" and e.get("strategy_id") == "test-short-eth"]
    assert len(be_events) == 1
    assert model.be_active is True
    assert model.current_sl == 2794.4 # -0.2% locked below entry 2,800!

    # 3. The ticker crossing TP does not close the position.
    tp_events = test_engine.on_ticker_tick(2510.0, now_ts + 20, symbol="ETHUSDT")
    assert tp_events == []
    assert model.position_status == "OPEN"

    # 4. The completed candle close executes Take Profit (10% down -> 2,520).
    asyncio.run(test_engine.on_kline_closed("30m", {
        "time": now_ts + 1800,
        "timestamp": (now_ts + 1800) * 1000,
        "open": 2510.0,
        "high": 2510.0,
        "low": 2510.0,
        "close": 2510.0,
        "volume": 1.0,
    }, collector, symbol="ETHUSDT"))
    tp_events = collector.events
    closed = [e for e in tp_events if e.get("type") == "POSITION_CLOSED" and e.get("strategy_id") == "test-short-eth"]
    assert len(closed) == 1
    assert model.position_status == "FLAT"
    assert closed[0]["trade"]["reason"] == "Take_Profit"
    assert closed[0]["trade"]["net_return_pct"] > 9.0 # ~10% gain - fees!

def test_reopened_position_recalculates_stop_loss():
    """A previous position's stop must never leak into the next entry."""
    from live_signal_engine import LiveSignalEngine, StrategyModel

    engine = LiveSignalEngine()
    model = StrategyModel(
        strat_id="test-stop-reset",
        name="Stop Reset",
        tf="30m",
        direction="LONG",
        config={"sl_pct": 0.05, "be_pct": 0.0, "tp_pct": 0.20},
    )
    engine._open_position(model, 100.0)
    engine._close_position(model, 95.0, "test")
    reopened = engine._open_position(model, 200.0)

    assert reopened["stop_loss"] == 190.0
    assert model.current_sl == 190.0


def test_scalp_partial_take_profit_locks_breakeven_and_blends_exit():
    """Scalp-Runner realizes 30% at +4% before the runner closes."""
    import asyncio
    from live_signal_engine import LiveSignalEngine, StrategyModel

    class BroadcastCollector:
        def __init__(self):
            self.events = []

        async def broadcast(self, event):
            self.events.append(event)

    engine = LiveSignalEngine()
    model = StrategyModel(
        strat_id="test-scalp-partial",
        name="Test Scalp Runner",
        tf="30m",
        direction="LONG",
        config={"sl_pct": 0.05, "be_pct": 0.04, "tp_pct": 0.75, "partial_tp": 0.04, "partial_weight": 0.30},
    )
    engine.strategies[model.strat_id] = model
    engine._open_position(model, 100.0)
    collector = BroadcastCollector()

    asyncio.run(engine.on_kline_closed("30m", {
        "time": 1774300000,
        "timestamp": 1774300000000,
        "open": 100.0,
        "high": 104.0,
        "low": 100.0,
        "close": 104.0,
        "volume": 1.0,
    }, collector, symbol="BTCUSDT"))

    partial = [e for e in collector.events if e.get("type") == "PARTIAL_TAKE_PROFIT"]
    assert len(partial) == 1
    assert model.partial_taken is True
    assert model.be_active is True
    assert model.current_sl == 100.2

    asyncio.run(engine.on_kline_closed("30m", {
        "time": 1774301800,
        "timestamp": 1774301800000,
        "open": 104.0,
        "high": 104.0,
        "low": 100.0,
        "close": 100.1,
        "volume": 1.0,
    }, collector, symbol="BTCUSDT"))

    closed = [e for e in collector.events if e.get("type") == "POSITION_CLOSED" and e.get("strategy_id") == model.strat_id]
    assert len(closed) == 1
    assert closed[0]["trade"]["reason"] == "Fast_Breakeven"
    assert closed[0]["trade"]["partial_taken"] is True
    assert 1.1 < closed[0]["trade"]["gross_return_pct"] < 1.4


def test_four_hour_original_does_not_use_generic_breakeven():
    """4H Original keeps its 15% hard stop and CHoCH exit model."""
    from live_signal_engine import LiveSignalEngine, StrategyModel

    engine = LiveSignalEngine()
    model = StrategyModel(
        strat_id="test-4h-original",
        name="Test 4H Original",
        tf="4h",
        direction="LONG",
        config={"sl_pct": 0.15, "be_pct": 0.0, "tp_pct": 0.75},
    )
    engine.strategies[model.strat_id] = model
    engine._open_position(model, 100.0)
    events = engine.on_ticker_tick(110.0, 1774300000, symbol="BTCUSDT")
    assert events == []
    assert model.be_active is False
    assert model.current_sl == 85.0

def test_zero_stop_macro_short_does_not_immediately_stop_out():
    """Macro short positions use weekly regime flips rather than a zero-price stop."""
    from live_signal_engine import LiveSignalEngine, StrategyModel

    engine = LiveSignalEngine()
    model = StrategyModel(
        strat_id="test-macro-short",
        name="Macro Short",
        tf="1w",
        direction="SHORT",
        config={"sl_pct": 0.0, "be_pct": 0.0, "tp_pct": 0.0},
    )
    engine.strategies[model.strat_id] = model
    engine._open_position(model, 100.0)

    events = engine.on_ticker_tick(90.0, 1, symbol="BTCUSDT")

    assert model.position_status == "OPEN"
    assert model.current_sl == 0.0
    assert not any(event["type"] == "POSITION_CLOSED" for event in events)

def test_weekly_macro_emits_signal_on_regime_flip():
    """A completed weekly close opens or flips the MA55 regime position."""
    import asyncio
    import pandas as pd
    from live_signal_engine import LiveSignalEngine, StrategyModel

    class BroadcastCollector:
        def __init__(self):
            self.events = []

        async def broadcast(self, event):
            self.events.append(event)

    engine = LiveSignalEngine()
    model = StrategyModel(
        strat_id="test-weekly-macro",
        name="Weekly Macro",
        tf="1w",
        direction="LONG",
        config={
            "execution": "weekly_ma55_regime",
            "sl_pct": 0.0,
            "be_pct": 0.0,
            "tp_pct": 0.0,
        },
    )
    engine.strategies = {model.strat_id: model}
    engine.candle_buffers = {
        "1w": pd.DataFrame([
            {
                "time": i * 604800,
                "timestamp": i * 604800000,
                "datetime": f"2020-01-{(i % 28) + 1:02d} 00:00:00",
                "open": 100.0,
                "high": 101.0,
                "low": 99.0,
                "close": 100.0,
                "volume": 1.0,
            }
            for i in range(60)
        ])
    }
    collector = BroadcastCollector()

    asyncio.run(engine.on_kline_closed("1w", {
        "time": 60 * 604800,
        "timestamp": 60 * 604800000,
        "open": 100.0,
        "high": 106.0,
        "low": 99.0,
        "close": 105.0,
        "volume": 1.0,
    }, collector))
    assert model.position_status == "OPEN"
    assert model.direction == "LONG"
    assert [event["type"] for event in collector.events] == ["NEW_SIGNAL"]

    asyncio.run(engine.on_kline_closed("1w", {
        "time": 61 * 604800,
        "timestamp": 61 * 604800000,
        "open": 105.0,
        "high": 106.0,
        "low": 94.0,
        "close": 95.0,
        "volume": 1.0,
    }, collector))
    assert model.position_status == "OPEN"
    assert model.direction == "SHORT"
    assert [event["type"] for event in collector.events[-2:]] == ["SIGNAL_EXIT", "NEW_SIGNAL"]

def test_multi_asset_signals_endpoints(client, monkeypatch):
    """Verify live telemetry and ticket endpoints respond with correct symbol metadata."""
    # 1. Telemetry for BTC
    res_btc = client.get("/api/signals/live?symbol=BTCUSDT")
    assert res_btc.status_code == 200
    data_btc = res_btc.json()
    assert data_btc["symbol"] == "BTCUSDT"
    assert data_btc["current_price"] > 10_000.0  # BTC, not ETH (no fixed market level)
    assert len(data_btc["strategies"]) == 14  # incl. BTC-only Aurelis V2, Aurelis Short and B48 Runner

    # 2. Telemetry for ETH
    res_eth = client.get("/api/signals/live?symbol=ETHUSDT")
    assert res_eth.status_code == 200
    data_eth = res_eth.json()
    assert data_eth["symbol"] == "ETHUSDT"
    assert 1000.0 < data_eth["current_price"] < 10000.0
    assert len(data_eth["strategies"]) == 9  # incl. B48 Runner (ETH rules); no short v2 algos on ETH

    # 3. Ticket for ETH strategy
    res_ticket = client.get("/api/signals/ticket?strategy_id=pippo-30m-alpha&symbol=ETHUSDT")
    assert res_ticket.status_code == 200
    ticket = res_ticket.json()
    assert ticket["symbol"] == "ETH/USDT"
    assert ticket["asset"] == "ETHUSDT"
    assert ticket["strategy_id"] == "pippo-30m-alpha"
    assert "entry_price" not in ticket
    assert "stop_loss" not in ticket
    assert "take_profit" not in ticket

    # 4. Simulate signal on ETH without touching the live engine. The
    # production endpoint delegates to the floor engine, whose real trigger
    # intentionally opens/persists a position; this test only needs to cover
    # the HTTP contract and must remain hermetic.
    def fake_trigger_signal(strategy_id, strategy_name, direction, current_price, symbol):
        return {
            "symbol": "ETH/USDT",
            "asset": symbol,
            "strategy_id": strategy_id,
            "strategy_name": strategy_name,
            "direction": direction,
            "entry_price": current_price,
            "status": "LIVE_SIGNAL",
        }

    async def fake_broadcast(*_args, **_kwargs):
        return None

    monkeypatch.setattr(main.binance_manager, "broadcast", fake_broadcast)
    catalog_files = [
        REPO_ROOT / "backend/data/strategies.json",
        REPO_ROOT / "backend/data/strategies_eth.json",
        REPO_ROOT / "frontend/src/data/strategiesData.json",
        REPO_ROOT / "frontend/src/data/strategiesData_eth.json",
    ]
    disk_before = {str(path): path.read_bytes() for path in catalog_files}
    models_before = {
        symbol: {
            sid: (model.position_status, model.entry_price, model.entry_time, model.be_active, model.current_sl)
            for sid, model in live_signal_engine.get_models(symbol).items()
        }
        for symbol in ["BTCUSDT", "ETHUSDT"]
    }
    catalogs_before = (
        json.dumps(main.STRATEGIES_CATALOG, sort_keys=True),
        json.dumps(main.STRATEGIES_CATALOG_ETH, sort_keys=True),
    )
    monkeypatch.setattr(main.floor_engine, "trigger_signal", fake_trigger_signal)
    async def verified_user(_request):
        return True

    monkeypatch.setattr(main, "request_has_authenticated_user", verified_user)
    monkeypatch.setattr(main, "request_has_pro_access", verified_user)
    monkeypatch.setattr(main, "request_is_admin", verified_user)
    res_sim = client.post("/api/floor/simulate-signal?strategy_id=pippo-30m-alpha&symbol=ETHUSDT")
    assert res_sim.status_code == 200
    sim_data = res_sim.json()
    assert sim_data["ticket"]["symbol"] == "ETH/USDT"
    assert sim_data["ticket"]["asset"] == "ETHUSDT"
    assert disk_before == {str(path): path.read_bytes() for path in catalog_files}
    assert models_before == {
        symbol: {
            sid: (model.position_status, model.entry_price, model.entry_time, model.be_active, model.current_sl)
            for sid, model in live_signal_engine.get_models(symbol).items()
        }
        for symbol in ["BTCUSDT", "ETHUSDT"]
    }
    assert catalogs_before == (
        json.dumps(main.STRATEGIES_CATALOG, sort_keys=True),
        json.dumps(main.STRATEGIES_CATALOG_ETH, sort_keys=True),
    )


def test_landing_summary_endpoint_is_public_and_light(client):
    res = client.get("/api/landing/summary?symbol=BTCUSDT")
    assert res.status_code == 200
    data = res.json()
    assert data["total"] == len(data["algos"]) > 0
    assert len(res.content) < 20_000
    assert "\"trades\":" not in res.text and "\"markers\":" not in res.text


def test_strategy_detail_endpoint_regular_wallet_keeps_trades_but_locks_rules(client, monkeypatch):
    async def yes(_request):
        return True

    async def no(_request):
        return False

    monkeypatch.setattr(main, "request_has_pro_access", yes)
    monkeypatch.setattr(main, "request_can_view_rules", no)
    payload = client.get("/api/strategies/pippo-30m-grd").json()
    assert payload["entitlements"] == {"strategy_logic": True, "execution_parameters": True, "strategy_rules": False}
    assert "logic_summary" not in payload and "recommended_for" not in payload
    assert set(payload["parameters"]) <= {"timeframe", "commission"} and payload["locked_parameters"]
    assert any("entry_price" in t for t in payload["trades"])
    assert isinstance(payload["markers"], list)
