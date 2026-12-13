"""Candle history survives past the shipped snapshot, and MAE/MFE use it."""
import pandas as pd

import candle_store

STEP = candle_store.INTERVAL_MS["30m"]
T0 = 1_700_000_000_000 - (1_700_000_000_000 % STEP)


def bars(n, start=T0, px=100.0):
    return pd.DataFrame([{"timestamp": start + i * STEP, "open": px + i, "high": px + i + 2,
                          "low": px + i - 2, "close": px + i + 1, "volume": 1.0} for i in range(n)])


def test_runtime_history_extends_the_snapshot(tmp_path):
    snap = tmp_path / "BTCUSDT_30m.parquet"
    bars(200).to_parquet(snap)
    assert candle_store.load("BTCUSDT", "30m", str(snap), root=tmp_path)["timestamp"].iloc[-1] == T0 + 199 * STEP

    longer = candle_store.merge(bars(200), bars(10, start=T0 + 200 * STEP, px=400))
    candle_store.save("BTCUSDT", "30m", longer, root=tmp_path)
    loaded = candle_store.load("BTCUSDT", "30m", str(snap), root=tmp_path)
    assert len(loaded) == 210 and loaded["timestamp"].is_monotonic_increasing
    assert loaded["MA8"].notna().iloc[-1]
    # no temp files left behind by the atomic write
    assert [p.name for p in candle_store.runtime_dir(tmp_path).iterdir()] == ["BTCUSDT_30m.parquet"]


def test_newer_snapshot_wins_but_keeps_runtime_only_bars(tmp_path):
    snap = tmp_path / "BTCUSDT_30m.parquet"
    candle_store.save("BTCUSDT", "30m", candle_store.merge(bars(50), None), root=tmp_path)
    bars(120).to_parquet(snap)  # a refreshed snapshot reaching further
    loaded = candle_store.load("BTCUSDT", "30m", str(snap), root=tmp_path)
    assert len(loaded) == 120


def test_corrupt_runtime_file_falls_back_to_snapshot(tmp_path):
    snap = tmp_path / "BTCUSDT_30m.parquet"
    bars(30).to_parquet(snap)
    path = candle_store.runtime_path("BTCUSDT", "30m", tmp_path)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"not parquet")
    assert len(candle_store.load("BTCUSDT", "30m", str(snap), root=tmp_path)) == 30


def test_append_closed_adds_or_replaces_and_recomputes_mas():
    df = candle_store.merge(bars(150), None)
    nxt = {"timestamp": T0 + 150 * STEP, "open": 1, "high": 3, "low": 0.5, "close": 2, "volume": 5}
    out = candle_store.append_closed(df, nxt)
    assert len(out) == 151 and out["close"].iloc[-1] == 2
    assert abs(out["MA8"].iloc[-1] - out["close"].iloc[-8:].mean()) < 1e-9
    assert candle_store.append_closed(out, nxt) is None  # identical bar: no change
    fixed = candle_store.append_closed(out, {**nxt, "close": 2.5})
    assert len(fixed) == 151 and fixed["close"].iloc[-1] == 2.5


def test_closed_rows_skip_the_forming_bar():
    live = [{"time": (T0 + i * STEP) // 1000, "open": 1, "high": 2, "low": 0, "close": 1} for i in range(3)]
    rows = candle_store.closed_rows(live, "30m", now_ms=T0 + 2 * STEP + 60_000)
    assert [r["timestamp"] for r in rows] == [T0, T0 + STEP]


def test_excursions_cover_trades_closed_after_the_snapshot(monkeypatch):
    """Regression: a trade closed after the parquet snapshot showed no MAE/MFE."""
    import main

    snapshot = candle_store.merge(bars(100), None)
    after = bars(20, start=T0 + 100 * STEP, px=200)  # bars that closed after the snapshot
    live_cache = [{"time": int(r.timestamp) // 1000, "open": r.open, "high": r.high, "low": r.low, "close": r.close}
                  for r in after.itertuples()]
    monkeypatch.setattr(main, "PARQUET_DFS", {"30m": snapshot})
    monkeypatch.setattr(main, "KLINES_CACHE", {"30m": live_cache})
    main._EXCURSION_CANDLES.clear()
    main._EXCURSION_CACHE.clear()

    fmt = lambda ms: pd.Timestamp(ms, unit="ms", tz="UTC").strftime("%Y-%m-%d %H:%M:%S")
    trade = {"trade_no": 27, "status": "CLOSED", "side": "SHORT", "entry_price": 205.0, "exit_price": 190.0,
             "entry_time": fmt(T0 + 104 * STEP), "exit_time": fmt(T0 + 112 * STEP),
             "net_return_pct": 7.0, "exit_reason": "Trailing_Stop"}
    out = main._strategy_excursions({"id": "s", "timeframe": "30m", "trades": [trade]}, "BTCUSDT")
    assert "27" in out and out["27"]["bars"] > 0
    assert out["27"]["mae_pct"] < 0 < out["27"]["mfe_pct"]

    # a bar recorded live through the closed-candle hook is used too
    monkeypatch.setattr(main, "KLINES_CACHE", {"30m": []})
    monkeypatch.setattr(main, "_save_candles_later", lambda *a: None)
    for r in after.itertuples():
        main.record_closed_candle("BTCUSDT", "30m", {"timestamp": int(r.timestamp), "open": r.open, "high": r.high,
                                                     "low": r.low, "close": r.close, "is_closed": True})
    main._EXCURSION_CACHE.clear()
    out = main._strategy_excursions({"id": "s", "timeframe": "30m", "trades": [trade]}, "BTCUSDT")
    assert "27" in out
