"""A new install continues from the shipped snapshot instead of losing trades."""
import json
from pathlib import Path

import pandas as pd
import pytest

import candle_store
import live_signal_engine as lse
from catalog_storage import (
    bootstrap_runtime_catalog,
    file_sha256,
    runtime_catalog_path,
    snapshot_cursor,
    snapshot_meta_path,
    source_catalog_path,
)

REPO = Path(__file__).resolve().parents[1]
CURSOR = {"30m": 1_800_000, "1w": 604_800_000}
OPEN = {"id": "a", "has_active_signal": True, "active_ticket": {"entry_price": 1}, "markers": [],
        "trades": [{"trade_no": 1, "status": "OPEN", "exit_time": "RUNNING"}]}


@pytest.fixture
def repo(tmp_path):
    source = source_catalog_path("BTCUSDT", tmp_path)
    source.parent.mkdir(parents=True)
    source.write_text(json.dumps([OPEN]))
    snapshot_meta_path(tmp_path).write_text(json.dumps(
        {"symbols": {"BTCUSDT": {"cursor": CURSOR, "catalog_sha256": file_sha256(source)}}}))
    return tmp_path


@pytest.fixture
def engine(repo, monkeypatch):
    monkeypatch.setattr(lse, "__file__", str(repo / "backend" / "live_signal_engine.py"))
    return lse.LiveSignalEngine()


def test_open_positions_are_kept_only_for_an_untouched_snapshot(repo):
    assert snapshot_cursor("BTCUSDT", repo) == CURSOR
    assert snapshot_cursor("ETHUSDT", repo) is None
    assert json.loads(bootstrap_runtime_catalog("BTCUSDT", repo).read_text()) == [OPEN]

    runtime_catalog_path("BTCUSDT", repo).unlink()
    source_catalog_path("BTCUSDT", repo).write_text(json.dumps([OPEN], indent=1))  # edited after the export
    assert snapshot_cursor("BTCUSDT", repo) is None
    assert json.loads(bootstrap_runtime_catalog("BTCUSDT", repo).read_text())[0]["trades"] == []


def test_first_run_takes_the_snapshot_cursor_even_over_a_leftover_one(engine):
    engine._store_processed_cursor("BTCUSDT", {"30m": 9_000_000_000})
    engine._store_processed_cursor("ETHUSDT", {"30m": 5})
    engine._seed_cursor_from_snapshot("BTCUSDT")
    assert engine.get_processed_cursor("BTCUSDT") == CURSOR
    assert engine.get_processed_cursor("ETHUSDT") == {"30m": 5}


def test_a_running_install_never_goes_back_to_the_snapshot(engine, repo):
    bootstrap_runtime_catalog("BTCUSDT", repo)
    engine._store_processed_cursor("BTCUSDT", {"30m": 9_000_000_000})
    engine._seed_cursor_from_snapshot("BTCUSDT")
    assert engine.get_processed_cursor("BTCUSDT") == {"30m": 9_000_000_000}


def test_catch_up_applies_candles_in_live_order(engine, monkeypatch):
    seen = []

    async def record(tf, candle, manager, symbol="BTCUSDT"):
        seen.append(tf)

    monkeypatch.setattr(engine, "on_kline_closed", record)
    engine._replay_closed_candles([(1, tf, {}) for tf in ("1w", "4h", "30m", "1d", "1h")], "BTCUSDT")
    assert seen == ["30m", "1h", "4h", "1d", "1w"]


@pytest.mark.parametrize("symbol", ["BTCUSDT", "ETHUSDT"])
def test_shipped_snapshot_is_consistent(symbol):
    """Fails when strategies*.json or candles are changed without export_snapshot.py."""
    cursor = snapshot_cursor(symbol, REPO)
    assert cursor and set(cursor) == set(candle_store.INTERVAL_MS)
    for tf, step in candle_store.INTERVAL_MS.items():
        ts = pd.read_parquet(REPO / "backend" / "data" / f"{symbol}_{tf}.parquet", columns=["timestamp"])["timestamp"]
        assert int(ts.iloc[-1]) + step == cursor[tf]
        assert ts.is_monotonic_increasing and ts.is_unique
    for strategy in json.loads(source_catalog_path(symbol, REPO).read_text()):
        closed = [t for t in strategy["trades"] if t["status"] == "CLOSED"]
        assert len(strategy["trades"]) - len(closed) <= 1
        growth = 1.0
        for t in closed:
            growth *= 1 + t["net_return_pct"] / 100
        assert strategy["metrics"]["total_return_pct"] == pytest.approx((growth - 1) * 100, abs=0.5)
