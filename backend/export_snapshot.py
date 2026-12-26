#!/usr/bin/env python3
"""Refresh the signal history shipped with the repo from this running server.

    python3 export_snapshot.py            # then commit backend/data/

Copies three things from backend/runtime/ to backend/data/:
  strategies*.json       trade log, metrics and open positions of every algo
  *_{30m,1h,4h,1d,1w}.parquet   candles, up to the last one the engine evaluated
  engine_snapshot.json   that end point per timeframe, plus a catalog checksum

A new install starts from this state and replays every candle closed since, so it
ends up with the same trades as this server. Only market and algo data is copied:
wallets, plans, automation settings and keys stay in backend/runtime/.
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

import candle_store
from catalog_storage import (
    _CATALOG_FILES,
    _write_json_unlocked,
    file_sha256,
    locked_json_catalog_read,
    runtime_catalog_path,
    snapshot_meta_path,
    source_catalog_path,
)

TIMEFRAMES = ("30m", "1h", "4h", "1d", "1w")
SETTLE_S = 60  # the engine needs a moment after each candle close


def _read_state(root: Path) -> tuple[dict, dict]:
    """Catalogs and cursor from the same moment (no candle evaluated in between)."""
    cursor_file = root / "backend" / "runtime" / "engine_cursor.json"
    for _ in range(3):
        wait = SETTLE_S - (time.time() % 1800)
        if wait > 0:
            print(f"A candle just closed; waiting {wait:.0f}s for the engine to finish")
            time.sleep(wait)
        before = cursor_file.read_text()
        catalogs = {sym: locked_json_catalog_read(runtime_catalog_path(sym, root)) for sym in _CATALOG_FILES}
        if cursor_file.read_text() == before:
            return catalogs, json.loads(before)
    raise RuntimeError("The engine kept writing; try again in a minute")


def export(root: Path) -> dict:
    data = root / "backend" / "data"
    catalogs, cursor = _read_state(root)
    frames = {}
    for sym in catalogs:  # check everything before the first write
        for tf in TIMEFRAMES:
            df = candle_store.load(sym, tf, str(data / f"{sym}_{tf}.parquet"), root / "backend")
            close_ms = pd.to_numeric(df["timestamp"]) + candle_store.INTERVAL_MS[tf]
            df = df[close_ms <= int(cursor[sym][tf])].reset_index(drop=True)
            gaps = int((df["timestamp"].diff().dropna() > candle_store.INTERVAL_MS[tf]).sum())
            last = int(df["timestamp"].iloc[-1]) + candle_store.INTERVAL_MS[tf]
            if last != int(cursor[sym][tf]):
                raise RuntimeError(f"{sym} {tf}: candles end before the engine cursor; restart the backend and retry")
            frames[sym, tf] = df
            print(f"{sym} {tf}: {len(df)} candles, {gaps} gaps, through {pd.to_datetime(last, unit='ms')}")

    meta = {"created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "symbols": {}}
    for (sym, tf), df in frames.items():
        path = data / f"{sym}_{tf}.parquet"
        tmp = path.with_suffix(".tmp")
        df.to_parquet(tmp, index=False, compression="zstd", compression_level=15)
        os.replace(tmp, path)
    for sym, catalog in catalogs.items():
        path = source_catalog_path(sym, root)
        _write_json_unlocked(path, catalog, indent=2)
        path.chmod(0o644)
        meta["symbols"][sym] = {"cursor": {tf: int(cursor[sym][tf]) for tf in TIMEFRAMES}, "catalog_sha256": file_sha256(path)}
        trades = [t for s in catalog for t in s.get("trades", [])]
        print(f"{sym}: {len(catalog)} algos, {len(trades)} trades, {sum(t.get('status') == 'OPEN' for t in trades)} open")
    _write_json_unlocked(snapshot_meta_path(root), meta, indent=2)
    snapshot_meta_path(root).chmod(0o644)
    return meta


if __name__ == "__main__":
    try:
        export(Path(__file__).resolve().parents[1])
    except (OSError, KeyError, RuntimeError) as exc:
        sys.exit(f"Snapshot not exported: {exc}")
