"""Durable candle history: the shipped parquet snapshot plus every bar closed since.

``backend/data/{SYM}_{tf}.parquet`` is a static snapshot (part of the repo).
Bars that close later (start-up backfill from Binance REST, then live
WebSocket closes) used to live only in memory, so anything that re-read the
disk file (e.g. per-trade MAE/MFE) silently missed recent trades, and every
restart had to re-download the gap.

Now the merged history is written to ``backend/runtime/candles/`` (ignored by
git) and read back in preference to the snapshot when it is newer. Writes are
atomic (temp file + rename) so a crash never leaves a half-written file.
"""
from __future__ import annotations

import logging
import os
import tempfile
import threading
from pathlib import Path
from typing import Optional

import pandas as pd

logger = logging.getLogger("candle_store")

MA_PERIODS = (8, 25, 50, 55, 111)
INTERVAL_MS = {
    "30m": 1_800_000,
    "1h": 3_600_000,
    "4h": 14_400_000,
    "1d": 86_400_000,
    "1w": 604_800_000,
}

_BACKEND = Path(__file__).resolve().parent
_write_lock = threading.Lock()


def runtime_dir(root: Optional[Path] = None) -> Path:
    return (root or _BACKEND) / "runtime" / "candles"


def runtime_path(symbol: str, timeframe: str, root: Optional[Path] = None) -> Path:
    return runtime_dir(root) / f"{symbol.upper()}_{timeframe.lower()}.parquet"


def _last_ts(df: Optional[pd.DataFrame]) -> int:
    if df is None or df.empty or "timestamp" not in df.columns:
        return -1
    return int(pd.to_numeric(df["timestamp"], errors="coerce").max())


def load(symbol: str, timeframe: str, snapshot_path: str, root: Optional[Path] = None) -> Optional[pd.DataFrame]:
    """The most complete stored history: the runtime file when it reaches
    further than the snapshot, merged with the snapshot otherwise."""
    snap = pd.read_parquet(snapshot_path) if snapshot_path and os.path.exists(snapshot_path) else None
    rt_path = runtime_path(symbol, timeframe, root)
    runtime = None
    if rt_path.exists():
        try:
            runtime = pd.read_parquet(rt_path)
        except Exception as exc:  # corrupt file: fall back to the snapshot
            logger.warning("Ignoring unreadable %s: %s", rt_path, exc)
    if runtime is None or runtime.empty:
        return snap
    if snap is None or snap.empty:
        return runtime
    if _last_ts(runtime) < _last_ts(snap):
        # A newer snapshot was shipped: keep it, plus anything only the runtime has.
        return merge(snap, runtime[pd.to_numeric(runtime["timestamp"]) > _last_ts(snap)])
    return merge(snap[pd.to_numeric(snap["timestamp"]) < int(runtime["timestamp"].min())], runtime)


def merge(base: pd.DataFrame, extra: pd.DataFrame) -> pd.DataFrame:
    """Union by bar open time (later rows win), sorted, MAs recomputed where missing."""
    if extra is None or extra.empty:
        return base
    if base is None or base.empty:
        out = extra.copy()
    else:
        out = pd.concat([base, extra], ignore_index=True, sort=False)
    out["timestamp"] = pd.to_numeric(out["timestamp"], errors="coerce")
    out = out.dropna(subset=["timestamp"])
    out["timestamp"] = out["timestamp"].astype("int64")
    out = out.sort_values("timestamp", kind="stable").drop_duplicates("timestamp", keep="last").reset_index(drop=True)
    out["time"] = (out["timestamp"] // 1000).astype("int64")
    dt = pd.to_datetime(out["timestamp"], unit="ms", utc=True).dt.strftime("%Y-%m-%d %H:%M:%S")
    out["datetime"] = out["datetime"].where(out["datetime"].notna() & (out["datetime"].astype(str).str.strip() != ""), dt) \
        if "datetime" in out.columns else dt
    for p in MA_PERIODS:
        out[f"MA{p}"] = out["close"].rolling(p).mean()
    return out


def append_closed(df: Optional[pd.DataFrame], candle: dict) -> Optional[pd.DataFrame]:
    """`df` plus one closed bar (replacing a stored bar with the same open time).
    Returns None when nothing changed."""
    ts = int(candle.get("timestamp") or int(candle.get("time", 0)) * 1000)
    if not ts:
        return None
    row = {
        "timestamp": ts,
        "open": float(candle["open"]),
        "high": float(candle["high"]),
        "low": float(candle["low"]),
        "close": float(candle["close"]),
        "volume": float(candle.get("volume", 0.0)),
    }
    if df is not None and not df.empty and _last_ts(df) == ts:
        last = df.iloc[-1]
        if all(float(last[k]) == row[k] for k in ("open", "high", "low", "close")):
            return None
    if df is None or df.empty:
        return merge(pd.DataFrame([row]), None)
    # Only the tail needs MAs recomputed: merge a short window, then splice.
    tail_n = max(MA_PERIODS) + 5
    head, tail = df.iloc[:-tail_n], df.iloc[-tail_n:]
    if head.empty:
        return merge(tail, pd.DataFrame([row]))
    merged_tail = merge(tail, pd.DataFrame([row]))
    out = pd.concat([head, merged_tail], ignore_index=True, sort=False)
    return out.drop_duplicates("timestamp", keep="last").reset_index(drop=True)


def save(symbol: str, timeframe: str, df: pd.DataFrame, root: Optional[Path] = None) -> None:
    """Atomically write the history for (symbol, timeframe)."""
    if df is None or df.empty:
        return
    path = runtime_path(symbol, timeframe, root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _write_lock:
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
        os.close(fd)
        try:
            df.to_parquet(tmp, index=False)
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)


def closed_rows(candles: list, timeframe: str, now_ms: int) -> list:
    """Bars from a live klines list that have fully closed by `now_ms`."""
    step = INTERVAL_MS.get(timeframe.lower())
    if not step:
        return []
    out = []
    for c in candles or []:
        ts = int(c.get("timestamp") or int(c.get("time", 0)) * 1000)
        if ts and ts + step <= now_ms:
            out.append({"timestamp": ts, "open": c["open"], "high": c["high"], "low": c["low"],
                        "close": c["close"], "volume": c.get("volume", 0.0)})
    return out
