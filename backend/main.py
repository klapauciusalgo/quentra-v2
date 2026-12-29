#!/usr/bin/env python3
"""
Quentra Backend Server.
FastAPI Application providing:
- Binance WebSocket live streaming (ticker + klines)
- Multi-timeframe BTCUSDT historical datasets (30m, 1h, 4h, 1D, 1W)
- Strategy Catalog with full performance metrics, trade logs, and chart execution markers
- Trading Floor interactive state engine
- Static files hosting for production React frontend build
"""

import os
import json
import asyncio
import functools
import logging
import re
import threading
import time
from datetime import datetime, timezone
from contextlib import asynccontextmanager
from typing import Any, Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Query, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, FileResponse, Response
from fastapi.staticfiles import StaticFiles

from binance_ws import binance_manager
from pixel_floor import floor_engine
from catalog_storage import effective_catalog_path
from strategy_branding import apply_catalog_branding, apply_strategy_branding
import candle_store
import security
from trade_excursion import strategy_excursions
from entitlements import (
    has_pro_access,
    redact_floor_state,
    redact_live_telemetry,
    redact_live_ticket,
    redact_strategy_payload,
    redact_trade_payload,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("quentra_server")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
FRONTEND_DIST_DIR = os.path.join(os.path.dirname(BASE_DIR), "frontend", "dist")

import numpy as np
import pandas as pd
import bisect

# In-memory datasets cache
KLINES_CACHE = {}
KLINES_CACHE_ETH = {}
STRATEGIES_CATALOG = []
STRATEGIES_MAP = {}
STRATEGIES_CATALOG_ETH = []
STRATEGIES_MAP_ETH = {}
PARQUET_DFS = {}
PARQUET_TIMESTAMPS = {}
PARQUET_DFS_ETH = {}
PARQUET_TIMESTAMPS_ETH = {}

KLINE_INTERVAL_MS = {
    "30m": 1_800_000,
    "1h": 3_600_000,
    "4h": 14_400_000,
    "1d": 86_400_000,
    "1w": 604_800_000,
}
# 1970-01-05 (the first Monday after the epoch) in milliseconds.
WEEKLY_OPEN_OFFSET_MS = 345_600_000


def _backfill_trailing_klines(
    df: pd.DataFrame,
    *,
    symbol: str,
    timeframe: str,
    fetch_fn,
    now_ms: Optional[int] = None,
    page_limit: int = 1000,
) -> pd.DataFrame:
    """Page through Binance history until the latest closed candle is present."""
    interval_ms = KLINE_INTERVAL_MS.get(timeframe.lower())
    if df is None or df.empty or interval_ms is None:
        return df

    work = df.copy()
    if "timestamp" not in work.columns:
        if "time" not in work.columns:
            return work
        work["timestamp"] = pd.to_numeric(work["time"], errors="coerce") * 1000
    work["timestamp"] = pd.to_numeric(work["timestamp"], errors="coerce")
    work = work.dropna(subset=["timestamp"]).copy()
    work["timestamp"] = work["timestamp"].astype("int64")
    work = work.sort_values("timestamp").drop_duplicates("timestamp", keep="last").reset_index(drop=True)

    checked_at_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    # Binance weekly candles open on Monday 00:00 UTC, while the Unix epoch
    # started on a Thursday. Align the bucket so a week closed on Sunday is
    # not treated as still forming until the following Thursday.
    bucket_offset_ms = WEEKLY_OPEN_OFFSET_MS if timeframe.lower() == "1w" else 0
    latest_closed_start = (
        ((checked_at_ms - bucket_offset_ms) // interval_ms) - 1
    ) * interval_ms + bucket_offset_ms
    # Re-fetch the last stored bar as well: a file written while that candle
    # was still forming holds partial OHLCV that must be replaced.
    cursor = int(work["timestamp"].iloc[-1])
    if cursor > latest_closed_start:
        return work

    fetched = []
    pages = 0
    safe_page_limit = max(1, min(int(page_limit), 1000))
    while cursor <= latest_closed_start:
        remaining = ((latest_closed_start - cursor) // interval_ms) + 1
        request_limit = min(safe_page_limit, remaining)
        batch = fetch_fn(symbol, timeframe, limit=request_limit, start_time=cursor) or []
        valid = []
        for bar in batch:
            try:
                bar_timestamp = int(bar["timestamp"])
            except (KeyError, TypeError, ValueError):
                continue
            close_time = int(bar.get("close_time", bar_timestamp + interval_ms - 1))
            if cursor <= bar_timestamp <= latest_closed_start and close_time < checked_at_ms:
                valid.append(bar)
        if not valid:
            break

        fetched.extend(valid)
        pages += 1
        next_cursor = max(int(bar["timestamp"]) for bar in valid) + interval_ms
        if next_cursor <= cursor:
            break
        cursor = next_cursor

    if not fetched:
        return work

    merged = pd.concat([work, pd.DataFrame(fetched)], ignore_index=True, sort=False)
    merged["timestamp"] = pd.to_numeric(merged["timestamp"], errors="coerce")
    merged = merged.dropna(subset=["timestamp"]).copy()
    merged["timestamp"] = merged["timestamp"].astype("int64")
    merged = merged.sort_values("timestamp", kind="stable").drop_duplicates("timestamp", keep="last").reset_index(drop=True)
    merged["time"] = (merged["timestamp"] // 1000).astype("int64")
    if "datetime" not in merged.columns:
        merged["datetime"] = pd.to_datetime(merged["timestamp"], unit="ms", utc=True).dt.strftime("%Y-%m-%d %H:%M:%S")
    else:
        missing_datetime = merged["datetime"].isna() | (merged["datetime"].astype(str).str.strip() == "")
        if missing_datetime.any():
            merged.loc[missing_datetime, "datetime"] = pd.to_datetime(
                merged.loc[missing_datetime, "timestamp"], unit="ms", utc=True
            ).dt.strftime("%Y-%m-%d %H:%M:%S")
    for period in (8, 25, 50, 55, 111):
        merged[f"MA{period}"] = merged["close"].rolling(period).mean()
    logger.info(
        "Backfilled %s %s trailing candles for %s across %s pages through %s",
        len(fetched),
        symbol,
        timeframe,
        pages,
        pd.to_datetime(int(merged["timestamp"].iloc[-1]), unit="ms", utc=True).isoformat(),
    )
    return merged

def _persist_candles(symbol: str, timeframe: str, df, stored_last) -> None:
    """Write the history to runtime/candles when it gained bars (start-up backfill)."""
    try:
        if df is not None and len(df) and "timestamp" in df.columns and int(df["timestamp"].iloc[-1]) != stored_last:
            candle_store.save(symbol, timeframe, df)
    except Exception as exc:
        logger.warning("Could not persist %s %s candles: %s", symbol, timeframe, exc)


_CANDLE_SAVE_LOCK = threading.Lock()
_CANDLE_SAVE_PENDING: set = set()


def _save_candles_later(symbol: str, timeframe: str) -> None:
    """Persist the in-memory history in a worker thread (one write in flight per series)."""
    key = (symbol, timeframe)
    with _CANDLE_SAVE_LOCK:
        if key in _CANDLE_SAVE_PENDING:
            return
        _CANDLE_SAVE_PENDING.add(key)

    def run():
        try:
            dfs = PARQUET_DFS_ETH if symbol == "ETHUSDT" else PARQUET_DFS
            df = dfs.get(timeframe)
            if df is not None:
                candle_store.save(symbol, timeframe, df)
        except Exception as exc:
            logger.warning("Could not persist %s %s candles: %s", symbol, timeframe, exc)
        finally:
            with _CANDLE_SAVE_LOCK:
                _CANDLE_SAVE_PENDING.discard(key)

    threading.Thread(target=run, name=f"candles-{symbol}-{timeframe}", daemon=True).start()


def record_closed_candle(symbol: str, timeframe: str, candle: dict) -> None:
    """Add a closed live bar to the in-memory history and persist it, so every
    consumer (trade MAE/MFE, charts, restarts) sees bars closed after start-up."""
    sym, tf = symbol.upper(), timeframe.lower()
    dfs = PARQUET_DFS_ETH if sym == "ETHUSDT" else PARQUET_DFS
    tss = PARQUET_TIMESTAMPS_ETH if sym == "ETHUSDT" else PARQUET_TIMESTAMPS
    updated = candle_store.append_closed(dfs.get(tf), candle)
    if updated is None:
        return
    dfs[tf] = updated
    tss[tf] = (updated["timestamp"] // 1000).values
    _save_candles_later(sym, tf)


def load_data_into_memory():
    global KLINES_CACHE, KLINES_CACHE_ETH, STRATEGIES_CATALOG, STRATEGIES_MAP, STRATEGIES_CATALOG_ETH, STRATEGIES_MAP_ETH
    global PARQUET_DFS, PARQUET_TIMESTAMPS, PARQUET_DFS_ETH, PARQUET_TIMESTAMPS_ETH
    
    # 1. Load Parquets for full historical coverage (2020-2026)
    new_analysis_dir = "/home/ubuntu/new-btc-analysis/data"
    analysis_dir = "/home/ubuntu/BTC-analysis/data"
    for tf in ["30m", "1h", "4h", "1d", "1w"]:
        p = os.path.join(DATA_DIR, f"BTCUSDT_{tf}.parquet")
        if not os.path.exists(p):
            p = os.path.join(new_analysis_dir, f"BTCUSDT_{tf}.parquet")
        if not os.path.exists(p):
            p = os.path.join(analysis_dir, f"BTCUSDT_{tf}.parquet")
        if os.path.exists(p):
            try:
                df = candle_store.load("BTCUSDT", tf, p)
                stored_last = int(df["timestamp"].iloc[-1]) if "timestamp" in df.columns and len(df) else None

                # Auto-backfill all missing trailing closed bars from Binance REST API.
                try:
                    from binance_ws import fetch_binance_klines_rest
                    df = _backfill_trailing_klines(
                        df,
                        symbol="BTCUSDT",
                        timeframe=tf,
                        fetch_fn=fetch_binance_klines_rest,
                    )
                except Exception as ex_bf:
                    logger.debug(f"Backfill gap skipped for {tf}: {ex_bf}")

                PARQUET_DFS[tf] = df
                _persist_candles("BTCUSDT", tf, df, stored_last)
                if "timestamp" in df.columns:
                    PARQUET_TIMESTAMPS[tf] = (df["timestamp"] // 1000).values
                elif "time" in df.columns:
                    PARQUET_TIMESTAMPS[tf] = df["time"].values
                logger.info(f"Loaded {len(df)} historical bars for timeframe {tf}")
            except Exception as e:
                logger.warning(f"Could not load parquet for {tf}: {e}")

    # 2. Load JSON cache or serialize directly from updated data
    klines_path = os.path.join(DATA_DIR, "klines_cache.json")
    if os.path.exists(klines_path):
        with open(klines_path, "r") as f:
            KLINES_CACHE = json.load(f)

    # Refresh KLINES_CACHE with latest closed bars from PARQUET_DFS
    for tf, df_p in PARQUET_DFS.items():
        sub = df_p.tail(5000)
        c_list = []
        for _, r in sub.iterrows():
            ts_sec = int(r["timestamp"] / 1000) if "timestamp" in r and r["timestamp"] > 1e11 else int(r.get("time", r.get("timestamp", 0)))
            c_list.append({
                "time": ts_sec,
                "datetime": str(r.get("datetime", "")),
                "open": float(r["open"]),
                "high": float(r["high"]),
                "low": float(r["low"]),
                "close": float(r["close"]),
                "volume": float(r.get("volume", 0.0)),
                "ma8": float(r["MA8"]) if "MA8" in r and not pd.isna(r["MA8"]) else None,
                "ma25": float(r["MA25"]) if "MA25" in r and not pd.isna(r["MA25"]) else None,
                "ma50": float(r["MA50"]) if "MA50" in r and not pd.isna(r["MA50"]) else None,
                "ma55": float(r["MA55"]) if "MA55" in r and not pd.isna(r["MA55"]) else None,
                "ma111": float(r["MA111"]) if "MA111" in r and not pd.isna(r["MA111"]) else None,
            })
        KLINES_CACHE[tf] = c_list
    logger.info(f"Synchronized live klines cache for timeframes: {list(KLINES_CACHE.keys())}")

    # 3. Load strategy catalog (local strategies.json with trades & markers)
    strat_path = str(effective_catalog_path("BTCUSDT"))
    local_catalog = []
    if os.path.exists(strat_path):
        with open(strat_path, "r") as f:
            local_catalog = apply_catalog_branding(json.load(f))
    STRATEGIES_CATALOG = local_catalog
    STRATEGIES_MAP = {s["id"]: s for s in STRATEGIES_CATALOG}
    logger.info(f"Loaded {len(STRATEGIES_CATALOG)} strategies from local catalog")

    # 4. Load ETH Datasets (Parquets, Klines Cache, Strategy Catalog)
    for tf in ["30m", "1h", "4h", "1d", "1w"]:
        p = os.path.join(DATA_DIR, f"ETHUSDT_{tf}.parquet")
        if os.path.exists(p):
            try:
                df_eth = candle_store.load("ETHUSDT", tf, p)
                stored_last = int(df_eth["timestamp"].iloc[-1]) if "timestamp" in df_eth.columns and len(df_eth) else None

                # Auto-backfill all missing trailing closed bars from Binance REST API for ETH.
                try:
                    from binance_ws import fetch_binance_klines_rest
                    df_eth = _backfill_trailing_klines(
                        df_eth,
                        symbol="ETHUSDT",
                        timeframe=tf,
                        fetch_fn=fetch_binance_klines_rest,
                    )
                except Exception as ex_bf:
                    logger.debug(f"ETH backfill gap skipped for {tf}: {ex_bf}")

                PARQUET_DFS_ETH[tf] = df_eth
                _persist_candles("ETHUSDT", tf, df_eth, stored_last)
                if "timestamp" in df_eth.columns:
                    PARQUET_TIMESTAMPS_ETH[tf] = (df_eth["timestamp"] // 1000).values
                elif "time" in df_eth.columns:
                    PARQUET_TIMESTAMPS_ETH[tf] = df_eth["time"].values
                logger.info(f"Loaded {len(df_eth)} ETH bars for timeframe {tf}")
            except Exception as e:
                logger.warning(f"Could not load ETH parquet for {tf}: {e}")

    klines_eth_path = os.path.join(DATA_DIR, "klines_cache_eth.json")
    if os.path.exists(klines_eth_path):
        with open(klines_eth_path, "r") as f:
            KLINES_CACHE_ETH = json.load(f)

    # Refresh KLINES_CACHE_ETH from PARQUET_DFS_ETH
    for tf, df_p in PARQUET_DFS_ETH.items():
        sub = df_p.tail(5000)
        c_list = []
        for _, r in sub.iterrows():
            ts_sec = int(r["timestamp"] / 1000) if "timestamp" in r and r["timestamp"] > 1e11 else int(r.get("time", r.get("timestamp", 0)))
            c_list.append({
                "time": ts_sec,
                "datetime": str(r.get("datetime", "")),
                "open": float(r["open"]),
                "high": float(r["high"]),
                "low": float(r["low"]),
                "close": float(r["close"]),
                "volume": float(r.get("volume", 0.0)),
                "ma8": float(r["MA8"]) if "MA8" in r and not pd.isna(r["MA8"]) else None,
                "ma25": float(r["MA25"]) if "MA25" in r and not pd.isna(r["MA25"]) else None,
                "ma50": float(r["MA50"]) if "MA50" in r and not pd.isna(r["MA50"]) else None,
                "ma55": float(r["MA55"]) if "MA55" in r and not pd.isna(r["MA55"]) else None,
                "ma111": float(r["MA111"]) if "MA111" in r and not pd.isna(r["MA111"]) else None,
            })
        KLINES_CACHE_ETH[tf] = c_list
    logger.info(f"Synchronized live ETH klines cache for timeframes: {list(KLINES_CACHE_ETH.keys())}")

    strat_eth_path = str(effective_catalog_path("ETHUSDT"))
    if os.path.exists(strat_eth_path):
        with open(strat_eth_path, "r") as f:
            STRATEGIES_CATALOG_ETH = apply_catalog_branding(json.load(f))
        STRATEGIES_MAP_ETH = {s["id"]: s for s in STRATEGIES_CATALOG_ETH}
        logger.info(f"Loaded {len(STRATEGIES_CATALOG_ETH)} ETH strategies from local storage!")

    # Set initial ETH ticker price from latest candle if not yet live
    if "30m" in PARQUET_DFS_ETH and len(PARQUET_DFS_ETH["30m"]) > 0:
        eth_last_close = float(PARQUET_DFS_ETH["30m"]["close"].iloc[-1])
        if binance_manager.ticker_data_map["ETHUSDT"]["price"] <= 0:
            binance_manager.ticker_data_map["ETHUSDT"]["price"] = eth_last_close
            binance_manager.ticker_data_map["ETHUSDT"]["status"] = "READY"

    # 5. Warm up autonomous live signal engine for BTC and ETH
    try:
        from live_signal_engine import live_signal_engine
        live_signal_engine.initialize_with_catch_up(PARQUET_DFS, symbol="BTCUSDT")
        reload_local_catalog("BTCUSDT")
        if live_signal_engine.last_price > 0:
            binance_manager.ticker_data["price"] = live_signal_engine.last_price
            binance_manager.ticker_data["status"] = "READY"
            binance_manager.ticker_data_map["BTCUSDT"]["price"] = live_signal_engine.last_price
            binance_manager.ticker_data_map["BTCUSDT"]["status"] = "READY"

        live_signal_engine.initialize_with_catch_up(PARQUET_DFS_ETH, symbol="ETHUSDT")
        reload_local_catalog("ETHUSDT")
        if live_signal_engine.last_price_eth > 0:
            binance_manager.ticker_data_map["ETHUSDT"]["price"] = live_signal_engine.last_price_eth
            binance_manager.ticker_data_map["ETHUSDT"]["status"] = "READY"

        logger.info(f"Autonomous Live Signal Engine initialized for BTC (${live_signal_engine.last_price:,.2f}) & ETH (${live_signal_engine.last_price_eth:,.2f})")
    except Exception as e:
        logger.warning(f"Could not warm up live signal engine: {e}")

def reload_local_catalog(symbol: str = "BTCUSDT"):
    global STRATEGIES_CATALOG, STRATEGIES_MAP, STRATEGIES_CATALOG_ETH, STRATEGIES_MAP_ETH
    sym = symbol.upper()
    if sym == "ETHUSDT":
        strat_path = str(effective_catalog_path("ETHUSDT"))
        if os.path.exists(strat_path):
            with open(strat_path, "r") as f:
                STRATEGIES_CATALOG_ETH = apply_catalog_branding(json.load(f))
                STRATEGIES_MAP_ETH = {s["id"]: s for s in STRATEGIES_CATALOG_ETH}
    else:
        strat_path = str(effective_catalog_path("BTCUSDT"))
        if os.path.exists(strat_path):
            with open(strat_path, "r") as f:
                STRATEGIES_CATALOG = apply_catalog_branding(json.load(f))
                STRATEGIES_MAP = {s["id"]: s for s in STRATEGIES_CATALOG}


def _recalculate_cache_mas(candles: list[dict]) -> list[dict]:
    """Keep indicator values aligned with the canonical live candle cache."""
    closes = [float(c["close"]) for c in candles]
    for idx, item in enumerate(candles):
        for key, period in (("ma8", 8), ("ma25", 25), ("ma50", 50), ("ma55", 55), ("ma111", 111)):
            item[key] = round(sum(closes[idx - period + 1:idx + 1]) / period, 8) if idx >= period - 1 else None
    return candles


def update_live_kline_cache(symbol: str, timeframe: str, candle: dict):
    """Keep REST chart data aligned with every Binance WS candle update."""
    global KLINES_CACHE, KLINES_CACHE_ETH
    sym = symbol.upper()
    tf = timeframe.lower()
    target_cache = KLINES_CACHE_ETH if sym == "ETHUSDT" else KLINES_CACHE
    timestamp = int(candle.get("time") or int(candle.get("timestamp", 0)) // 1000)
    if not timestamp:
        return

    item = {
        "time": timestamp,
        "datetime": pd.to_datetime(timestamp, unit="s", utc=True).strftime("%Y-%m-%d %H:%M:%S"),
        "open": float(candle["open"]),
        "high": float(candle["high"]),
        "low": float(candle["low"]),
        "close": float(candle["close"]),
        "volume": float(candle.get("volume", 0.0)),
        "ma8": None,
        "ma25": None,
        "ma50": None,
        "ma55": None,
        "ma111": None,
    }
    candles = list(target_cache.get(tf, []))
    existing_idx = next((i for i, c in enumerate(candles) if int(c.get("time", 0)) == timestamp), None)
    if existing_idx is not None:
        candles[existing_idx] = {**candles[existing_idx], **item}
    else:
        candles.append(item)
        candles.sort(key=lambda c: int(c.get("time", 0)))
    target_cache[tf] = _recalculate_cache_mas(candles[-5000:])
    if candle.get("is_closed"):
        try:
            record_closed_candle(sym, tf, candle)
        except Exception as exc:
            logger.error("Could not record closed %s %s candle: %s", sym, tf, exc)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    logger.info("Initializing Quentra Backend Server...")
    load_data_into_memory()
    
    # Start Binance WebSocket background tasks
    # Live algo signals -> Hyperliquid orders for wallets that switched automation on.
    from execution_api import executor as _executor
    binance_manager.listeners.append(_executor().submit)
    # Phone and desktop notifications: algo signals, order results, altseason changes.
    import push_api
    from execution_api import exec_store as _exec_store
    push_service = push_api.service()
    push_service.start()
    binance_manager.listeners.append(push_service.on_signal)
    _exec_store().listeners.append(push_service.on_order)

    async def _altseason_loop():
        from altseason_api import load_document
        while True:
            try:
                _, doc = await asyncio.to_thread(load_document)
                push_service.check_altseason(str(doc["state"]), str(doc.get("last_date") or ""))
            except Exception as exc:
                logger.error(f"Altseason notification check failed: {exc}")
            await asyncio.sleep(300)

    async def _reconcile_loop():
        from executor import COINS
        from live_signal_engine import live_signal_engine as _engine
        symbols = {coin: sym for sym, coin in COINS.items()}

        def status(strategy_id, coin):
            model = _engine.get_model(strategy_id, symbols.get(coin, "BTCUSDT"))
            return (model.position_status, model.direction) if model else None

        await asyncio.sleep(120)  # let catch-up finish first
        while True:
            try:
                if getattr(_engine, "is_initialized", False):
                    await _executor().reconcile(status)
            except Exception as exc:
                logger.error(f"Execution reconcile failed: {exc}")
            await asyncio.sleep(300)

    reconcile_task = asyncio.create_task(_reconcile_loop())
    altseason_task = asyncio.create_task(_altseason_loop())
    ticker_task = asyncio.create_task(binance_manager.start_ticker_stream())
    kline_task = asyncio.create_task(binance_manager.start_kline_stream())
    market_data.start()
    
    yield
    
    # Shutdown
    logger.info("Shutting down Binance WebSocket tasks...")
    ticker_task.cancel()
    kline_task.cancel()
    reconcile_task.cancel()
    altseason_task.cancel()
    await asyncio.gather(ticker_task, kline_task, return_exceptions=True)
    await push_service.stop()
    await market_data.stop()

# The interactive docs load scripts from a CDN on the origin that holds wallet
# sessions, so they are off unless the operator asks for them.
_docs = security.api_docs_enabled()
app = FastAPI(title="Quentra API", version="1.0.0", lifespan=lifespan, docs_url="/docs" if _docs else None,
              redoc_url="/redoc" if _docs else None, openapi_url="/openapi.json" if _docs else None)
# Strategy catalogs carry full trade logs (~2 MB JSON); gzip cuts them ~10x.
from fastapi.middleware.gzip import GZipMiddleware
app.add_middleware(GZipMiddleware, minimum_size=1024)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    """Browser hardening. Framing is refused everywhere: a framed page could
    trick a user into approving wallet signatures (clickjacking)."""
    response = await call_next(request)
    h = response.headers
    h.setdefault("X-Frame-Options", "DENY")
    h.setdefault("Content-Security-Policy", security.BASE_CSP)
    h.setdefault("X-Content-Type-Options", "nosniff")
    h.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
    # Session-bound answers (sign-in state, plan, balances) must never be
    # served from a browser or proxy cache.
    if request.url.path.startswith("/api/wallet"):
        h.setdefault("Cache-Control", "no-store")
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "").split(",")[0].strip()
    if proto == "https":
        h.setdefault("Strict-Transport-Security", "max-age=31536000")
    return response

# Wallet sign-in + Hyperliquid agent approval (local SQLite, no Supabase).
from wallet_api import router as wallet_router
app.include_router(wallet_router)
import email_login
app.include_router(email_login.router)
# Favorite coins and saved Screener filters of the signed-in account.
import market_prefs
app.include_router(market_prefs.router)
# Chart drawings of the signed-in account.
import market_drawings
app.include_router(market_drawings.router)
# An algo laid over the chart of any coin (calculated on request, nothing stored).
import algo_preview


def _published_strategy(symbol: str, strategy_id: str) -> dict | None:
    strategy = (STRATEGIES_MAP_ETH if symbol == "ETHUSDT" else STRATEGIES_MAP).get(strategy_id)
    return enrich_strategy_with_live(strategy, symbol=symbol) if strategy else None


algo_preview.configure(official=_published_strategy, allowed=lambda request: request_has_pro_access(request))
app.include_router(algo_preview.router)
from execution_api import router as execution_router
app.include_router(execution_router)
from position_api import router as position_router
app.include_router(position_router)
from order_api import router as order_router
app.include_router(order_router)
# Push notifications and their settings.
from push_api import router as push_router
app.include_router(push_router)
# iPhone home-screen widget: one read-only summary behind its own token.
import widget_api
app.include_router(widget_api.router)
widget_api.configure(hl_client=lambda net: _hl_client(net),
                     catalogs=lambda: {"BTCUSDT": STRATEGIES_CATALOG, "ETHUSDT": STRATEGIES_CATALOG_ETH})
# Altseason early-warning dashboard (public, read-only research snapshot).
from altseason_api import router as altseason_router
app.include_router(altseason_router)
# Markets and Screener pages: other coins' prices, RSI and candles (public, read-only).
import market_data
app.include_router(market_data.router)

# The frontend is served from this origin, so no other site needs the API. Extra
# origins can be listed in QUENTRA_CORS_ORIGINS; they never get cookies.
if security.cors_origins():
    app.add_middleware(
        CORSMiddleware,
        allow_origins=security.cors_origins(),
        allow_credentials=False,
        allow_methods=["GET"],
        allow_headers=["Content-Type"],
    )

# Added last so it runs first: rate limits and the body cap apply before any work.
app.add_middleware(security.RequestGuard)

# -----------------------------------------------------------------------------
# REST Endpoints
# -----------------------------------------------------------------------------

@app.get("/api/status")
async def get_status():
    from live_signal_engine import live_signal_engine
    btc_ticker = binance_manager.get_ticker("BTCUSDT")
    eth_ticker = binance_manager.get_ticker("ETHUSDT")
    return {
        "status": "ONLINE",
        "service": "Quentra Platform",
        "binance_ws_connected": binance_manager.is_connected,
        "ticker_status": btc_ticker.get("status"),
        "supported_assets": ["BTCUSDT", "ETHUSDT"],
        "latest_btc_price": btc_ticker.get("price"),
        "latest_eth_price": eth_ticker.get("price"),
        "tickers": binance_manager.ticker_data_map,
        "ticker_last_event_ms": dict(binance_manager.last_ticker_event_ms),
        "kline_ws_connected": binance_manager.kline_connected,
        "kline_last_event_ms": {
            symbol: dict(timeframes)
            for symbol, timeframes in binance_manager.last_kline_event_ms.items()
        },
        "signal_engine_last_update_ms": dict(live_signal_engine.last_ticker_update_ms),
        "signal_engine_last_closed_update_ms": dict(live_signal_engine.last_closed_candle_update_ms),
        "signal_engine_last_closed_update_ms_by_timeframe": {
            symbol: dict(timeframes)
            for symbol, timeframes in live_signal_engine.last_closed_candle_update_ms_by_timeframe.items()
        },
        "active_clients": len(binance_manager.connected_clients),
        "available_timeframes": list(KLINES_CACHE.keys()) if KLINES_CACHE else list(PARQUET_DFS.keys()),
        "strategies_count": len(STRATEGIES_CATALOG),
        "strategies_count_eth": len(STRATEGIES_CATALOG_ETH),
        "live_signal_engine": "AUTONOMOUS_ONLINE",
        "signals_available": True,
        # Public status must not expose the live engine's proprietary regime text.
        "macro_regime": "PROTECTED"
    }

@app.get("/api/ticker")
async def get_ticker(symbol: str = Query(default="BTCUSDT", description="Symbol: BTCUSDT, ETHUSDT")):
    return binance_manager.get_ticker(symbol)

@app.get("/api/klines")
async def get_klines(
    symbol: str = Query(default="BTCUSDT", description="Symbol: BTCUSDT, ETHUSDT"),
    timeframe: str = Query(default="30m", description="Timeframe: 30m, 1h, 4h, 1d, 1w"),
    limit: int = Query(default=5000, le=20000, description="Number of bars to return"),
    around_time: Optional[int] = Query(default=None, description="Center klines around this unix timestamp")
):
    sym = symbol.upper()
    tf = timeframe.lower()

    target_dfs = PARQUET_DFS_ETH if sym == "ETHUSDT" else PARQUET_DFS
    target_ts = PARQUET_TIMESTAMPS_ETH if sym == "ETHUSDT" else PARQUET_TIMESTAMPS
    target_cache = KLINES_CACHE_ETH if sym == "ETHUSDT" else KLINES_CACHE
    
    # For recent trade jumps, use the same canonical live cache as the normal
    # chart path. Older historical jumps still use the in-memory Parquet frame.
    cache_data = target_cache.get(tf, [])
    cache_start = int(cache_data[0]["time"]) if cache_data else None
    cache_end = int(cache_data[-1]["time"]) if cache_data else None
    if around_time and cache_data and cache_start <= around_time <= cache_end:
        idx = bisect.bisect_left([int(c["time"]) for c in cache_data], around_time)
        half = limit // 2
        candles = cache_data[max(0, idx - half):min(len(cache_data), idx + half)]
        return {
            "symbol": sym,
            "timeframe": tf,
            "data_source": "local_parquet_live_cache",
            "count": len(candles),
            "last_candle_time": int(candles[-1]["time"]) if candles else None,
            "served_at": int(time.time()),
            "candles": candles,
        }

    # Historical path: slice the Parquet frame around the requested timestamp.
    if around_time and tf in target_dfs and tf in target_ts:
        df = target_dfs[tf]
        timestamps = target_ts[tf]
        idx = bisect.bisect_left(timestamps, around_time)
        half = limit // 2
        start_idx = max(0, idx - half)
        end_idx = min(len(df), idx + half)
        slice_df = df.iloc[start_idx:end_idx]

        time_arr = (slice_df['timestamp'] // 1000).values if 'timestamp' in slice_df.columns else slice_df['time'].values
        candles = [
            {
                "time": int(time_arr[i]),
                "open": float(slice_df['open'].values[i]),
                "high": float(slice_df['high'].values[i]),
                "low": float(slice_df['low'].values[i]),
                "close": float(slice_df['close'].values[i]),
                "volume": float(slice_df['volume'].values[i]) if 'volume' in slice_df else 0.0,
                "ma8": float(slice_df['MA8'].values[i]) if 'MA8' in slice_df and not np.isnan(slice_df['MA8'].values[i]) else None,
                "ma25": float(slice_df['MA25'].values[i]) if 'MA25' in slice_df and not np.isnan(slice_df['MA25'].values[i]) else None,
                "ma50": float(slice_df['MA50'].values[i]) if 'MA50' in slice_df and not np.isnan(slice_df['MA50'].values[i]) else None,
                "ma55": float(slice_df['MA55'].values[i]) if 'MA55' in slice_df and not np.isnan(slice_df['MA55'].values[i]) else None,
                "ma111": float(slice_df['MA111'].values[i]) if 'MA111' in slice_df and not np.isnan(slice_df['MA111'].values[i]) else None,
            }
            for i in range(len(time_arr))
        ]
        return {
            "symbol": sym,
            "timeframe": tf,
            "data_source": "local_parquet",
            "count": len(candles),
            "last_candle_time": int(candles[-1]["time"]) if candles else None,
            "served_at": int(time.time()),
            "candles": candles,
        }

    # Standard path: use the same canonical live cache
    if tf not in target_cache:
        raise HTTPException(status_code=400, detail=f"Unsupported timeframe '{timeframe}' for {sym}. Choose from: {list(target_cache.keys())}")
    
    data = target_cache[tf]
    sliced = data[-limit:] if limit < len(data) else data

    # Do not mutate chart candles with the ticker endpoint. The canonical
    # Binance kline stream updates this cache directly, so every REST caller
    # receives the same candle snapshot from the production backend.
    return {
        "symbol": sym,
        "timeframe": tf,
        "data_source": "local_parquet_live_cache",
        "count": len(sliced),
        "last_candle_time": int(sliced[-1]["time"]) if sliced else None,
        "served_at": int(time.time()),
        "candles": sliced,
    }

def _normalize_event_timestamp(value):
    """Return a chart-compatible Unix timestamp in seconds for legacy values."""
    if isinstance(value, (int, float)) and np.isfinite(value):
        numeric = float(value)
        return int(numeric / 1000) if numeric > 1e12 else int(numeric)
    if not isinstance(value, str) or not value.strip():
        return None
    return _parse_event_time(value.strip())


@functools.lru_cache(maxsize=32_768)
def _parse_event_time(text: str) -> Optional[int]:
    """Date parsing is slow and the catalogs repeat the same few thousand trade dates
    on every request, so each text is parsed once."""
    try:
        numeric = float(text)
        return int(numeric / 1000) if numeric > 1e12 else int(numeric)
    except ValueError:
        pass
    parsed = pd.to_datetime(text.replace(" UTC", ""), utc=True, errors="coerce")
    if pd.isna(parsed):
        return None
    return int(parsed.timestamp())


def _is_close_marker(marker: dict) -> bool:
    """Return True only for a terminal exit marker, not a breakeven guide."""
    if marker.get("isBreakeven") is True:
        return False
    event_type = str(marker.get("eventType", "")).strip().lower()
    if event_type == "exit":
        return True
    if marker.get("pnlPct") is not None or marker.get("exitPrice") is not None:
        return True
    return str(marker.get("text", "")).strip().upper().startswith(("EXIT", "CLOSE"))


def enrich_strategy_with_live(s: dict, symbol: str = "BTCUSDT") -> dict:
    from live_signal_engine import canonicalize_trade_ledger, deduplicate_markers, is_open_trade_record, live_signal_engine
    sym = symbol.upper()
    model = live_signal_engine.get_model(s["id"], symbol=sym)
    if not model:
        return s

    s_copy = apply_strategy_branding(s)
    source_trades = [dict(t) for t in s_copy.get("trades", [])]
    source_markers = [dict(m) for m in s_copy.get("markers", [])]
    source_trades, source_markers, _ = canonicalize_trade_ledger(source_trades, source_markers)
    known_trade_numbers = {
        str(t.get("trade_no"))
        for t in source_trades
        if t.get("trade_no") is not None
    }
    open_trade_numbers = {
        str(t.get("trade_no"))
        for t in source_trades
        if t.get("trade_no") is not None and is_open_trade_record(t)
    }
    # Strip any previously stored OPEN / RUNNING trades to avoid duplication
    base_trades = [dict(t) for t in source_trades if not is_open_trade_record(t)]
    for trade in base_trades:
        # CLOSED is authoritative. Older persistence code left is_active=true,
        # which made the same trade render as active in the bottom strip.
        if str(trade.get("status", "")).upper() in {"CLOSED", "EXITED", "FLAT"}:
            trade["is_active"] = False

    base_markers = []
    for marker in source_markers:
        marker_trade_no = marker.get("tradeNo")
        marker_trade_key = str(marker_trade_no) if marker_trade_no is not None else None
        is_live_marker = (
            marker.get("isActive") is True
            or marker.get("status") == "OPEN"
            or (
                marker_trade_key is None
                and str(marker.get("text", "")).strip().upper().startswith("ACTIVE")
            )
        )
        if is_live_marker:
            # Active markers are stateful, not historical events. Keep only
            # the marker that matches the currently-open model entry.
            if model.position_status != "OPEN":
                continue
            try:
                marker_entry_price = float(marker.get("entryPrice"))
            except (TypeError, ValueError):
                continue
            if abs(marker_entry_price - float(model.entry_price)) >= 0.01:
                continue
        if marker_trade_no is not None:
            # A persisted marker for a trade that does not exist in the trade
            # ledger is stale telemetry. Never render it as a sell/exit.
            if marker_trade_key not in known_trade_numbers:
                continue
            # An open trade cannot also have a terminal exit marker. This is
            # the exact failure mode that made live #66 look like many sells.
            if marker_trade_key in open_trade_numbers and _is_close_marker(marker):
                continue
        if marker.get("isBreakeven") is True and (
            marker_trade_key in open_trade_numbers
            or marker_trade_key is None
        ):
            # The engine emits one canonical breakeven marker below. Do not
            # retain an unbound/orphan persisted breakeven marker.
            continue
        if marker.get("isActive") is True or marker.get("status") == "OPEN":
            continue
        normalized = dict(marker)
        if (
            marker_trade_key in known_trade_numbers
            and marker_trade_key not in open_trade_numbers
            and str(normalized.get("text", "")).strip().upper().startswith("ACTIVE")
        ):
            normalized["text"] = str(normalized.get("text", "")).replace("ACTIVE", "ENTRY", 1)
            normalized["eventType"] = "entry"
            normalized["isActive"] = False
        marker_time = _normalize_event_timestamp(normalized.get("time"))
        if marker_time is None:
            continue
        normalized["time"] = marker_time
        base_markers.append(normalized)

    # Existing trade timestamps to avoid duplicates
    existing_entries = {str(t.get("entry_time")) for t in base_trades}
    last_trade_no = base_trades[-1].get("trade_no", len(base_trades)) if base_trades else 0

    last_base_entry = base_trades[-1].get("entry_time", "") if base_trades else ""

    # 1. Inject synced recent closed trades from engine
    for rc in getattr(model, "synced_recent_trades", []):
        rc_entry = str(rc.get("entry_time", ""))
        if rc_entry and rc_entry not in existing_entries and rc_entry >= last_base_entry:
            last_trade_no += 1
            new_tr = dict(rc)
            new_tr["trade_no"] = last_trade_no
            base_trades.append(new_tr)
            existing_entries.add(rc_entry)

            try:
                e_ts = int(pd.to_datetime(rc["entry_time"].replace(" UTC", "")).timestamp())
                x_ts = int(pd.to_datetime(rc["exit_time"].replace(" UTC", "")).timestamp())
                side = rc.get("side", model.direction)
                is_win = rc.get("net_return_pct", 0) > 0

                base_markers.append({
                    "time": e_ts,
                    "position": "belowBar" if side == "LONG" else "aboveBar",
                    "color": "#39FF88" if side == "LONG" else "#FF4B5C",
                    "shape": "arrowUp" if side == "LONG" else "arrowDown",
                    "text": f"{side} #{last_trade_no} @ ${rc['entry_price']:,.2f}",
                    "size": 2,
                    "entryPrice": rc["entry_price"],
                    "tradeNo": last_trade_no,
                    "side": side
                })
                base_markers.append({
                    "time": x_ts,
                    "position": "aboveBar" if side == "LONG" else "belowBar",
                    "color": "#39FF88" if is_win else "#FF4B5C",
                    "shape": "circle",
                    "text": f"EXIT {rc['net_return_pct']:+.1f}%",
                    "size": 1,
                    "exitPrice": rc["exit_price"],
                    "tradeNo": last_trade_no,
                    "pnlPct": rc["net_return_pct"],
                    "reason": rc.get("reason", "")
                })
            except Exception:
                pass

    # 2. Inject active OPEN trade & active markers IF model is currently OPEN
    if model.position_status == "OPEN" and model.entry_price > 0:
        live_price = binance_manager.get_ticker(sym).get("price") or live_signal_engine.get_last_price(sym) or model.entry_price
        if model.direction == "LONG":
            price_ret = (live_price - model.entry_price) / model.entry_price
        else:
            price_ret = (model.entry_price - live_price) / model.entry_price
        # Same convention as a close (live_signal_engine._close_trade): a
        # fractional (vol-sized) position scales the move and the round-trip fee.
        size = float(getattr(model, "position_size", 1.0) or 1.0)
        flt_gross = size * price_ret * 100.0
        flt_net = size * (price_ret - 0.0018) * 100.0

        last_trade_no += 1
        active_trade = {
            "trade_no": last_trade_no,
            "side": model.direction,
            "type": model.direction,
            "entry_time": model.entry_time,
            "exit_time": "RUNNING",
            "entry_price": round(model.entry_price, 2),
            "exit_price": round(live_price, 2),
            "gross_return_pct": round(flt_gross, 2),
            "net_return_pct": round(flt_net, 2),
            "exit_reason": f"Active Signal ({'BE Locked' if model.be_active else 'Trailing'})",
            "be_activated": model.be_active,
            "status": "OPEN",
            "position_size": round(size, 4),
            # Mark-to-market at the live price: net/gross returns are unrealized.
            "unrealized": True,
            "marked_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
            "stop_loss": model.current_sl,
            "take_profit": model.target_tp,
            "is_active": True
        }
        base_trades.append(active_trade)

        # Inject active markers from model
        if hasattr(model, "active_markers") and model.active_markers:
            for am in deduplicate_markers(model.active_markers):
                m_copy = dict(am)
                m_copy["tradeNo"] = last_trade_no
                base_markers.append(m_copy)

        s_copy["has_active_signal"] = True
        s_copy["active_ticket"] = model.active_ticket or s.get("active_ticket")
    else:
        # Model is FLAT: no active position, clean active indicators
        s_copy["has_active_signal"] = False
        s_copy["active_ticket"] = None

    def _marker_sort_key(m):
        t = m.get("time", 0)
        if isinstance(t, (int, float)):
            return float(t)
        if isinstance(t, str):
            try:
                return float(t)
            except ValueError:
                try:
                    return pd.to_datetime(t).timestamp()
                except Exception:
                    return 0.0
        return 0.0

    s_copy["trades"] = base_trades
    s_copy["markers"] = sorted(deduplicate_markers(base_markers), key=_marker_sort_key)
    s_copy["trades_count"] = len([t for t in base_trades if t.get("status") == "CLOSED"])
    if "metrics" in s_copy and isinstance(s_copy["metrics"], dict):
        s_copy["metrics"]["total_trades"] = s_copy["trades_count"]
    return s_copy

LOCAL_ADMIN_MODE = os.environ.get("QUENTRA_LOCAL_ADMIN") == "1"
LOCAL_ADMIN_USER = {
    "id": "local-admin",
    "email": "admin@localhost",
    "subscription_status": "active",
    "app_metadata": {"plan": "pro", "role": "admin", "subscription_status": "active"},
}
if LOCAL_ADMIN_MODE:
    logger.warning("QUENTRA_LOCAL_ADMIN=1: auth disabled, every request is treated as an active Pro admin")


def wallet_user(address: str, plan: str = "regular") -> dict:
    """A signed-in wallet or email account (``acct_…``). Everyone signed in gets the full data view
    (trade prices, live tickets); ``plan`` ('regular' | 'pro', stored per wallet)
    additionally decides who sees the strategy thesis and execution parameters."""
    return {
        "id": address,
        "address": address,
        "plan": plan,
        "subscription_status": "active",
        "app_metadata": {"plan": "pro", "subscription_status": "active", "auth": "wallet", "wallet_plan": plan},
    }


async def request_can_view_rules(request: Request) -> bool:
    """Strategy thesis + execution parameters: Pro plan only."""
    user = await request_verified_user(request)
    if user is None:
        return False
    return LOCAL_ADMIN_MODE or user.get("plan") == "pro"


async def request_verified_user(request: Request) -> Any | None:
    """Return the signed-in user, or None (anonymous, free tier). Fails closed.

    Users sign in with their wallet (EIP-4361, see wallet_api) or an emailed code
    (see email_login); the session is an
    httpOnly cookie. QUENTRA_LOCAL_ADMIN=1 bypasses this for local development.
    """
    if LOCAL_ADMIN_MODE:
        return LOCAL_ADMIN_USER
    try:
        from wallet_api import session_address
        address = session_address(request)
    except Exception as exc:  # unreadable session store -> anonymous
        logger.warning("Wallet session lookup failed: %s", exc)
        return None
    if not address:
        return None
    from wallet_api import store as wallet_store
    return wallet_user(address, wallet_store().plan(address))


async def request_has_authenticated_user(request: Request) -> bool:
    return await request_verified_user(request) is not None


async def request_is_admin(request: Request) -> bool:
    """Operator of this server: a wallet listed in QUENTRA_ADMIN_WALLETS, in a session signed
    with that wallet. Being signed in, on the Pro plan, or in by email is not enough."""
    user = await request_verified_user(request)
    if user is None:
        return False
    if LOCAL_ADMIN_MODE:
        return True
    from wallet_api import session_scope
    return session_scope(request) == "full" and str(user.get("address") or "").lower() in security.admin_wallets()


async def require_admin(request: Request) -> None:
    """Gate for actions that change state shared by every user. Closing a signal
    also closes the Hyperliquid positions of everyone automating that algo."""
    from wallet_api import require_same_origin, session_scope
    require_same_origin(request)
    if not await request_has_authenticated_user(request):
        raise HTTPException(status_code=401, detail="Authentication required")
    scope = session_scope(request)
    if scope == "linked":
        raise HTTPException(status_code=403, detail="This device is linked for viewing only")
    if scope == "email":
        raise HTTPException(status_code=403, detail="Signing in with email is view-only. Sign in with your wallet.")
    if not await request_is_admin(request):
        raise HTTPException(status_code=403, detail="Admin access required")


async def request_has_pro_access(request: Request) -> bool:
    """Resolve entitlement for the signed-in user; fail closed."""
    user = await request_verified_user(request)
    return has_pro_access(user)


_STRATEGY_LIST_BUILDS: dict = {}


@app.get("/api/strategies")
async def list_strategies(request: Request, symbol: str = Query(default="BTCUSDT", description="Symbol: BTCUSDT, ETHUSDT")):
    sym = symbol.upper()
    is_pro = await request_has_pro_access(request)
    rules = await request_can_view_rules(request)
    target_catalog = STRATEGIES_CATALOG_ETH if sym == "ETHUSDT" else STRATEGIES_CATALOG
    # Building and serialising the full catalog (~2 MB with trade logs) takes
    # seconds; doing it on the event loop stalled the radar, feed and
    # WebSocket for every other client. Run it in a worker thread.
    # The app asks for the same list several times while it opens: requests that
    # overlap share one build. Nothing is kept once it is done, so data stays live.
    key = (sym, is_pro, rules)
    build = _STRATEGY_LIST_BUILDS.get(key)
    if build is None:
        build = asyncio.ensure_future(asyncio.to_thread(_strategy_list_json, target_catalog, sym, is_pro, rules))
        _STRATEGY_LIST_BUILDS[key] = build
        build.add_done_callback(lambda _: _STRATEGY_LIST_BUILDS.pop(key, None))
    body = await asyncio.shield(build)  # one client leaving must not cancel it for the others
    return Response(content=body, media_type="application/json")


def _json_default(value):
    if hasattr(value, "item"):
        return value.item()
    return str(value)


def _strategy_list_json(target_catalog, sym: str, is_pro: bool, rules: bool | None = None) -> bytes:
    summaries = []
    for s in target_catalog:
        enriched = enrich_strategy_with_live(s, symbol=sym)
        summary = {
            "id": enriched["id"],
            "name": enriched["name"],
            "short_name": enriched.get("short_name", enriched["name"]),
            "type": enriched["type"],
            "timeframe": enriched["timeframe"],
            "category": enriched.get("category", ""),
            "archetype": enriched.get("archetype", ""),
            "subtitle": enriched.get("subtitle", ""),
            "philosophy": enriched.get("philosophy", ""),
            "risk_tier": enriched.get("risk_tier", "Moderate"),
            "public_summary": enriched.get("public_summary", ""),
            "public_audience": enriched.get("public_audience", ""),
            "recommended_for": enriched.get("recommended_for", ""),
            "badge": enriched.get("badge", ""),
            "metrics": enriched.get("metrics", {}),
            "parameters": enriched.get("parameters", {}),
            "logic_summary": enriched.get("logic_summary", ""),
            "yearly_stats": enriched.get("yearly_stats", []),
            "markers": enriched.get("markers", []),
            "trades": enriched.get("trades", []),
            "has_active_signal": enriched.get("has_active_signal", False),
            "active_ticket": enriched.get("active_ticket", None),
            "experimental": bool(enriched.get("experimental", False)),
        }
        summaries.append(redact_strategy_payload(summary, is_pro=is_pro, can_view_rules=rules))
    return json.dumps(summaries, allow_nan=False, default=_json_default, separators=(",", ":")).encode()

@app.get("/api/strategies/{strategy_id}")
async def get_strategy_detail(
    request: Request,
    strategy_id: str,
    symbol: str = Query(default="BTCUSDT", description="Symbol: BTCUSDT, ETHUSDT"),
):
    sym = symbol.upper()
    target_map = STRATEGIES_MAP_ETH if sym == "ETHUSDT" else STRATEGIES_MAP
    if strategy_id not in target_map:
        raise HTTPException(status_code=404, detail=f"Strategy '{strategy_id}' not found for symbol {sym}")
    strategy = enrich_strategy_with_live(target_map[strategy_id], symbol=sym)
    is_pro = await request_has_pro_access(request)
    return redact_strategy_payload(strategy, is_pro=is_pro, can_view_rules=await request_can_view_rules(request))

_EXCURSION_CACHE: dict = {}
_EXCURSION_CANDLES: dict = {}


def _excursion_candles(sym: str):
    """Closed 30m bars for MAE/MFE: the in-memory history (snapshot + backfill +
    every bar closed since start-up) plus any closed bar still only in the live
    chart cache. Never the static file on disk, which stops at its snapshot date."""
    import numpy as np

    base = (PARQUET_DFS_ETH if sym == "ETHUSDT" else PARQUET_DFS).get("30m")
    live = candle_store.closed_rows((KLINES_CACHE_ETH if sym == "ETHUSDT" else KLINES_CACHE).get("30m") or [],
                                    "30m", int(time.time() * 1000))
    last = int(base["timestamp"].iloc[-1]) if base is not None and len(base) else -1
    extra = [r for r in live if r["timestamp"] > last]
    version = (sym, len(base) if base is not None else 0, last, len(extra), extra[-1]["timestamp"] if extra else 0)
    cached = _EXCURSION_CANDLES.get(sym)
    if cached and cached[0] == version:
        return cached
    frames = [f for f in (base[["timestamp", "high", "low", "close"]] if base is not None else None,
                          pd.DataFrame(extra) if extra else None) if f is not None and len(f)]
    df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=["timestamp", "high", "low", "close"])
    df = df.sort_values("timestamp").drop_duplicates("timestamp", keep="last")
    candles = (df["timestamp"].to_numpy(np.int64), df["high"].to_numpy(float),
               df["low"].to_numpy(float), df["close"].to_numpy(float))
    cached = (version, candles)
    _EXCURSION_CANDLES[sym] = cached
    return cached


def _strategy_excursions(strategy: dict, sym: str) -> dict:
    mtime, candles = _excursion_candles(sym)
    closed = [t for t in strategy.get("trades") or [] if str(t.get("status", "")).upper() == "CLOSED"]
    key = (sym, strategy["id"], mtime, len(closed), str(closed[-1].get("exit_time")) if closed else "")
    if key not in _EXCURSION_CACHE:
        _EXCURSION_CACHE[key] = strategy_excursions(closed, strategy.get("timeframe"), candles)
    return _EXCURSION_CACHE[key]


@app.get("/api/strategies/{strategy_id}/excursions")
async def get_strategy_excursions(
    request: Request,
    strategy_id: str,
    symbol: str = Query(default="BTCUSDT", description="Symbol: BTCUSDT, ETHUSDT"),
):
    """Per-trade mark-to-market drawdown, MAE and MFE rebuilt from 30m candles."""
    sym = symbol.upper()
    target_map = STRATEGIES_MAP_ETH if sym == "ETHUSDT" else STRATEGIES_MAP
    if strategy_id not in target_map:
        raise HTTPException(status_code=404, detail=f"Strategy '{strategy_id}' not found for symbol {sym}")
    if not await request_has_pro_access(request):
        return {"strategy_id": strategy_id, "symbol": sym, "locked": True, "trades": {}}
    strategy = enrich_strategy_with_live(target_map[strategy_id], symbol=sym)
    trades = await asyncio.to_thread(_strategy_excursions, strategy, sym)
    return {"strategy_id": strategy_id, "symbol": sym, "locked": False, "candles": "30m", "trades": trades}


@app.get("/api/floor")
async def get_floor_state(request: Request):
    btc_price = binance_manager.get_ticker("BTCUSDT").get("price", 77300.0)
    eth_price = binance_manager.get_ticker("ETHUSDT").get("price", 2645.20)
    # Floor state reads catalogs and telemetry (~1 s); keep it off the event loop.
    state = await asyncio.to_thread(floor_engine.get_floor_state, current_btc_price=btc_price, current_eth_price=eth_price)
    is_pro = await request_has_pro_access(request)
    return redact_floor_state(state, is_pro=is_pro)

@app.post("/api/floor/select-agent")
async def select_agent(request: Request, agent_id: str = Query(...)):
    await require_admin(request)
    floor_engine.set_active_agent(agent_id)
    btc_price = binance_manager.get_ticker("BTCUSDT").get("price", 77300.0)
    eth_price = binance_manager.get_ticker("ETHUSDT").get("price", 2645.20)
    state = floor_engine.get_floor_state(current_btc_price=btc_price, current_eth_price=eth_price)
    public_state = redact_floor_state(state, is_pro=False)
    await binance_manager.broadcast({
        "type": "FLOOR_UPDATE",
        "floor": public_state
    })
    is_pro = await request_has_pro_access(request)
    return {"status": "SUCCESS", "active_agent": agent_id, "floor": redact_floor_state(state, is_pro=is_pro)}

@app.post("/api/floor/simulate-signal")
async def simulate_signal(
    request: Request,
    strategy_id: Optional[str] = Query(default=None),
    symbol: str = Query(default="BTCUSDT", description="Symbol: BTCUSDT, ETHUSDT")
):
    await require_admin(request)
    sym = symbol.upper()
    target_catalog = STRATEGIES_CATALOG_ETH if sym == "ETHUSDT" else STRATEGIES_CATALOG
    target_map = STRATEGIES_MAP_ETH if sym == "ETHUSDT" else STRATEGIES_MAP
    
    strat = target_map.get(strategy_id) if strategy_id else target_catalog[0]
    if not strat:
        strat = target_catalog[0]
    
    ticker = binance_manager.get_ticker(sym)
    price = ticker.get("price") or (2645.20 if sym == "ETHUSDT" else 77300.0)
    
    ticket = floor_engine.trigger_signal(
        strategy_id=strat["id"],
        strategy_name=strat["name"],
        direction=strat["type"],
        current_price=price,
        symbol=sym
    )
    is_pro = await request_has_pro_access(request)
    public_ticket = redact_live_ticket(ticket, is_pro=False)
    btc_p = binance_manager.get_ticker("BTCUSDT").get("price", 77300.0)
    eth_p = binance_manager.get_ticker("ETHUSDT").get("price", 2645.20)
    floor_state = floor_engine.get_floor_state(current_btc_price=btc_p, current_eth_price=eth_p)
    public_floor_state = redact_floor_state(floor_state, is_pro=False)
    fmt_sym = "ETH/USDT" if sym == "ETHUSDT" else "BTC/USDT"
    
    await binance_manager.broadcast({
        "type": "NEW_SIGNAL",
        "symbol": fmt_sym,
        "asset": sym,
        "ticket": public_ticket,
        "floor": public_floor_state,
        # Demo ticket from the pixel floor, not an engine position. Clients
        # must not show it as a real algo activation.
        "simulated": True,
    })

    return {"message": "Signal triggered successfully", "ticket": redact_live_ticket(ticket, is_pro=is_pro)}


@app.post("/api/signals/close")
async def close_live_signal(
    request: Request,
    strategy_id: str = Query(...),
    symbol: str = Query(default="BTCUSDT", description="Symbol: BTCUSDT, ETHUSDT"),
):
    """Close the real engine position requested from the signal panel."""
    from live_signal_engine import live_signal_engine

    await require_admin(request)

    sym = symbol.upper()
    model = live_signal_engine.get_model(strategy_id, symbol=sym)
    if not model or model.position_status != "OPEN":
        raise HTTPException(status_code=404, detail="No active position for this strategy")

    price = live_signal_engine.get_last_price(sym) or binance_manager.get_ticker(sym).get("price")
    if not price:
        raise HTTPException(status_code=503, detail="Live price is unavailable")

    trade = live_signal_engine._close_position(model, float(price), "Manual_Exit")
    await binance_manager.broadcast({
        "type": "SIGNAL_EXIT",
        "symbol": "ETH/USDT" if sym == "ETHUSDT" else "BTC/USDT",
        "asset": sym,
        "strategy_id": model.strat_id,
        "strategy_name": model.name,
        "trade": trade,
        "autonomous": False,
    })
    is_pro = await request_has_pro_access(request)
    return {"status": "CLOSED", "trade": redact_trade_payload(trade, is_pro=is_pro)}

@app.get("/api/signals/live")
async def get_live_signals_telemetry(
    request: Request,
    symbol: str = Query(default="BTCUSDT", description="Symbol: BTCUSDT, ETHUSDT"),
):
    """Returns entitlement-filtered autonomous live signal telemetry."""
    from live_signal_engine import live_signal_engine
    telemetry = await asyncio.to_thread(live_signal_engine.get_live_telemetry, symbol=symbol)
    is_pro = await request_has_pro_access(request)
    return redact_live_telemetry(telemetry, is_pro=is_pro)

@app.get("/api/signals/radar")
async def get_signal_radar(events: int = Query(default=30, ge=0, le=200)):
    """Public Signal Radar: entry proximity of flat algos, exit proximity of open positions."""
    from live_signal_engine import live_signal_engine
    from signal_radar import build_radar

    radar = build_radar(live_signal_engine)
    tracker = live_signal_engine.radar_tracker
    radar["events"] = tracker.recent(events)
    radar["tracker"] = {"primed": tracker._primed, "tracked_setups": len(tracker._state),
                        "last_eval": live_signal_engine._radar_last_eval}
    return radar

_MARKET_YEARLY_CACHE: dict = {}


def _market_daily(sym: str):
    """Daily candles for buy-and-hold stats: the start-up parquet frame plus any
    newer fully-closed daily candles from the live klines cache."""
    from market_stats import merge_closed_daily

    daily = (PARQUET_DFS_ETH if sym == "ETHUSDT" else PARQUET_DFS).get("1d")
    live = (KLINES_CACHE_ETH if sym == "ETHUSDT" else KLINES_CACHE).get("1d") or []
    return merge_closed_daily(daily, live, int(time.time() * 1000))


@app.get("/api/market/monthly")
async def get_market_monthly(symbol: str = Query(default="BTCUSDT", description="Symbol: BTCUSDT, ETHUSDT")):
    """Public calendar-month buy-and-hold returns of the asset (closed daily candles)."""
    from market_stats import monthly_buy_and_hold

    sym = symbol.upper()
    daily = _market_daily(sym)
    if daily is None or daily.empty:
        return {"symbol": sym, "monthly": []}
    key = int(daily["timestamp"].iloc[-1]) if "timestamp" in daily.columns else len(daily)
    cached = _MARKET_MONTHLY_CACHE.get(sym)
    if not cached or cached[0] != key:
        cached = (key, monthly_buy_and_hold(daily))
        _MARKET_MONTHLY_CACHE[sym] = cached
    return {"symbol": sym, "monthly": cached[1]}


_MARKET_MONTHLY_CACHE: dict = {}

_HL_CLIENTS: dict = {}
_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def _hl_client(network: str = "mainnet"):
    if network not in _HL_CLIENTS:
        from hyperliquid_info import HyperliquidInfoClient, INFO_URL, TESTNET_INFO_URL

        _HL_CLIENTS[network] = HyperliquidInfoClient(TESTNET_INFO_URL if network == "testnet" else INFO_URL)
    return _HL_CLIENTS[network]


def _btc_price_lookup():
    """BTC close at (or just before) a timestamp: hourly bars when available, daily otherwise."""
    hourly = [(int(c["time"]) * 1000, float(c["close"])) for c in (KLINES_CACHE.get("1h") or [])]
    daily_df = _market_daily("BTCUSDT")
    daily = []
    if daily_df is not None and not daily_df.empty:
        daily = list(zip((daily_df["timestamp"].astype("int64") + 86_400_000).tolist(), daily_df["close"].astype(float).tolist()))

    def pick(series, t):
        i = bisect.bisect_right(series, (t, float("inf"))) - 1
        return series[i][1] if i >= 0 else None

    def price_at(t_ms: int):
        if hourly and t_ms >= hourly[0][0]:
            return pick(hourly, t_ms)
        return pick(daily, t_ms) if daily else None

    return price_at


@app.get("/api/portfolio/hyperliquid")
# Same report for the signed-in wallet; lives under /api/wallet because the
# session cookie is scoped to that path.
@app.get("/api/wallet/portfolio")
async def get_hyperliquid_portfolio(
    request: Request,
    address: Optional[str] = Query(default=None, description="Account address (0x...); defaults to the signed-in wallet"),
    period: str = Query(default="month", description="day | week | month | allTime"),
    month: Optional[str] = Query(default=None, description="Calendar month for daily PnL, YYYY-MM (UTC)"),
    network: Optional[str] = Query(default=None, description="testnet | mainnet (default: the signed-in wallet's network)"),
):
    """Read-only portfolio report for a Hyperliquid account (public info API, no keys).

    The signed-in wallet's own report uses the network it chose (PUT /api/wallet/network).
    """
    import wallet_api
    from hyperliquid_info import HyperliquidError, normalize_address
    import portfolio_report
    from portfolio_report import PERIODS, build_report, month_bounds

    requested = network
    # One report costs several Hyperliquid calls from this server's IP, the same
    # IP that sends orders: sign-in and a rate limit keep that budget safe.
    owner = wallet_api.require_session(request)
    wallet_api.rate_limit(request, "portfolio")
    if address is None:
        address = owner
        network = wallet_api.network_for(address)
    else:
        network = wallet_api.network()
    if requested is not None:
        requested = requested.strip().lower()
        if requested not in ("testnet", "mainnet"):
            raise HTTPException(status_code=422, detail="network must be testnet or mainnet")
        network = requested
    try:
        addr = normalize_address(address)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if period not in PERIODS:
        raise HTTPException(status_code=422, detail="period must be day, week, month or allTime")
    now_ms = int(time.time() * 1000)
    current_month = datetime.fromtimestamp(now_ms / 1000, tz=portfolio_report.WIB).strftime("%Y-%m")
    month = month or current_month
    if not _MONTH_RE.match(month) or month > current_month:
        raise HTTPException(status_code=422, detail="month must be YYYY-MM and not in the future")
    start, end = month_bounds(month)
    end = min(end, now_ms + 1)
    client = _hl_client(network)
    try:
        state, spot, portfolio, mids, recent, orders = await asyncio.gather(
            client.clearinghouse_state(addr), client.spot_state(addr), client.portfolio(addr), client.all_mids(),
            client.recent_fills(addr), client.open_orders(addr))
        (m_fills, fills_cut), (m_funding, funding_cut) = await asyncio.gather(
            client.fills_between(addr, start, end), client.funding_between(addr, start, end))
    except HyperliquidError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    report = await asyncio.to_thread(
        build_report, address=addr, state=state, portfolio=portfolio, mids=mids, recent_fills=recent,
        open_orders=orders, month=month, month_fills=m_fills, month_funding=m_funding,
        fills_truncated=fills_cut or funding_cut, period=period, now_ms=now_ms, btc_price_at=_btc_price_lookup(),
        spot=spot, network=network)
    if addr.lower() != owner.lower():
        return report  # which algos a wallet runs here is private to that wallet
    try:
        from position_api import label_algos
        label_algos(report["positions"], addr, network)
    except Exception:
        logger.exception("Could not label algo positions")
    try:
        from position_api import label_daily_orders
        label_daily_orders(report.get("daily") or {}, addr, network)
    except Exception:
        logger.exception("Could not label daily orders")
    return report


@app.get("/api/landing/summary")
async def get_landing_summary(symbol: str = Query(default="BTCUSDT", description="Symbol: BTCUSDT, ETHUSDT")):
    """Public landing-page figures: algorithm totals vs buy & hold (no trade logs)."""
    from landing_summary import build_landing_summary

    sym = symbol.upper()
    market = await get_market_yearly(symbol=sym)
    catalog = STRATEGIES_CATALOG_ETH if sym == "ETHUSDT" else STRATEGIES_CATALOG
    return build_landing_summary(catalog, sym, market.get("yearly", []), market.get("since_start"))


@app.get("/api/landing/now")
async def get_landing_now():
    """Public landing-page readings: counts from the Signal Radar, the Screener and Altseason."""
    import altseason_api
    import market_data
    from landing_now import landing_now
    from live_signal_engine import live_signal_engine
    from signal_radar import build_radar

    return await landing_now.read(lambda: build_radar(live_signal_engine),
                                  lambda: altseason_api.load_document()[1], market_data.service)


@app.get("/api/market/yearly")
async def get_market_yearly(symbol: str = Query(default="BTCUSDT", description="Symbol: BTCUSDT, ETHUSDT")):
    """Public calendar-year buy-and-hold returns of the asset (closed daily candles)."""
    from market_stats import yearly_buy_and_hold

    sym = symbol.upper()
    daily = _market_daily(sym)
    if daily is None or daily.empty:
        return {"symbol": sym, "yearly": [], "since_start": None}
    # Daily candles only change once a day: cache on the last candle.
    key = (sym, int(daily["timestamp"].iloc[-1]) if "timestamp" in daily.columns else len(daily))
    cached = _MARKET_YEARLY_CACHE.get(sym)
    if not cached or cached[0] != key:
        from market_stats import period_buy_and_hold, period_drawdown

        cached = (key, yearly_buy_and_hold(daily), period_drawdown(daily), period_buy_and_hold(daily))
        _MARKET_YEARLY_CACHE[sym] = cached
    return {"symbol": sym, "yearly": cached[1], "period_max_drawdown_pct": cached[2], "since_start": cached[3]}

@app.get("/api/signals/feed")
async def get_signal_feed(
    request: Request,
    limit: int = Query(default=30, ge=1, le=200),
):
    """Active algos (BTC & ETH), standby algos and recent activation events."""
    from live_signal_engine import live_signal_engine
    from signal_feed import build_signal_feed

    if not await request_has_pro_access(request):
        raise HTTPException(status_code=403, detail="Verified Pro entitlement required")
    return build_signal_feed(
        live_signal_engine,
        {"BTCUSDT": STRATEGIES_CATALOG, "ETHUSDT": STRATEGIES_CATALOG_ETH},
        limit=limit,
    )

@app.get("/api/signals/ticket")
async def get_strategy_live_ticket(
    request: Request,
    strategy_id: Optional[str] = Query(default=None),
    symbol: str = Query(default="BTCUSDT", description="Symbol: BTCUSDT, ETHUSDT")
):
    """Returns an entitlement-filtered real-time strategy ticket."""
    from live_signal_engine import live_signal_engine
    ticket = live_signal_engine.get_active_or_latest_ticket(strategy_id, symbol=symbol)
    is_pro = await request_has_pro_access(request)
    return redact_live_ticket(ticket, is_pro=is_pro)

@app.get("/api/db-status")
async def get_db_status():
    return {
        "database": "Local files (strategy catalogs) + SQLite (wallet.db)",
        "strategies_loaded": len(STRATEGIES_CATALOG),
        "strategies_loaded_eth": len(STRATEGIES_CATALOG_ETH)
    }

# -----------------------------------------------------------------------------
# WebSocket Endpoint
# -----------------------------------------------------------------------------

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    if not await binance_manager.register(websocket):
        return
    try:
        while True:
            msg_text = await websocket.receive_text()
            if len(msg_text) > 4096:
                await websocket.close(code=1009)
                break
            try:
                data = json.loads(msg_text)
                action = data.get("action")
                if action == "SELECT_AGENT":
                    # The public socket is intentionally read-only.  Agent selection
                    # mutates shared floor state and must use the authenticated,
                    # Pro-gated REST endpoint above.
                    binance_manager.send(websocket, {
                        "type": "ERROR",
                        "code": "PROTECTED_ACTION",
                        "message": "Agent selection requires a verified Pro request",
                    })
                elif action == "PING":
                    binance_manager.send(websocket, {"type": "PONG", "time": binance_manager.last_tick_time})
            except Exception as ex:
                logger.warning(f"Error handling WS message: {ex}")
    except WebSocketDisconnect:
        pass
    except Exception as ex:
        logger.debug("WebSocket closed: %s", ex)
    finally:
        binance_manager.unregister(websocket)

# -----------------------------------------------------------------------------
# Frontend SPA Routes (/app, /, /index.html)
# -----------------------------------------------------------------------------
NO_CACHE_HEADERS = {
    "Cache-Control": "no-cache, no-store, must-revalidate, max-age=0",
    "Pragma": "no-cache",
    "Expires": "0"
}


_SHELL_CSP: dict = {}


def _shell_headers(index_file: str) -> dict:
    """No-cache headers plus the CSP matching the current build of index.html."""
    mtime = os.path.getmtime(index_file)
    if _SHELL_CSP.get("key") != (index_file, mtime):
        with open(index_file, encoding="utf-8") as fh:
            _SHELL_CSP.update(key=(index_file, mtime), csp=security.page_csp(fh.read()))
    return {**NO_CACHE_HEADERS, "Content-Security-Policy": _SHELL_CSP["csp"]}


def _frontend_index_file() -> str:
    return os.path.join(FRONTEND_DIST_DIR, "index.html")


@app.get("/")
@app.get("/index.html")
async def serve_root_spa():
    index_file = _frontend_index_file()
    if os.path.exists(index_file):
        return FileResponse(index_file, headers=_shell_headers(index_file))
    raise HTTPException(status_code=404, detail="Frontend build not found")


@app.get("/app")
@app.get("/app/")
async def serve_app_spa():
    index_file = _frontend_index_file()
    if os.path.exists(index_file):
        return FileResponse(index_file, headers=_shell_headers(index_file))
    raise HTTPException(status_code=404, detail="Frontend build not found")


# Installable app (PWA). The service worker must live at the root to control the
# whole site, and must never be cached or phones would keep an old version.
_PWA_FILES = {
    "sw.js": ("text/javascript", "no-cache"),
    "manifest.webmanifest": ("application/manifest+json", "no-cache"),
    "offline.html": ("text/html", "no-cache"),
    "apple-touch-icon.png": ("image/png", "public, max-age=86400"),
    "quentra-widget.js": ("text/javascript", "no-cache"),
}


def _pwa_file(name: str):
    media_type, cache = _PWA_FILES[name]

    async def serve():
        path = os.path.join(FRONTEND_DIST_DIR, name)
        if not os.path.exists(path):
            raise HTTPException(status_code=404, detail="Not Found")
        return FileResponse(path, media_type=media_type, headers={"Cache-Control": cache})
    return serve


for _name in _PWA_FILES:
    app.add_api_route(f"/{_name}", _pwa_file(_name), methods=["GET", "HEAD"], include_in_schema=False)


@app.get("/widget", include_in_schema=False)
async def serve_widget_setup():
    """How to install the iPhone widget. Public: the script holds no account data."""
    path = os.path.join(FRONTEND_DIST_DIR, "widget.html")
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="Not Found")
    with open(path, encoding="utf-8") as fh:
        page = fh.read()
    return Response(page, media_type="text/html", headers={**NO_CACHE_HEADERS, "Content-Security-Policy": security.page_csp(page)})


# Static assets are mounted explicitly so the browser can load the shell while
# unknown browser paths fall through to the branded React 404 document below.
if os.path.exists(FRONTEND_DIST_DIR):
    logger.info(f"Mounting static frontend assets from {FRONTEND_DIST_DIR}")
    for asset_dir in ("assets", "videos", "snapshots", "icons"):
        asset_path = os.path.join(FRONTEND_DIST_DIR, asset_dir)
        if os.path.exists(asset_path):
            app.mount(
                f"/{asset_dir}",
                StaticFiles(directory=asset_path),
                name=f"frontend-{asset_dir}",
            )


# Temporary design previews for the landing-page redesign (static HTML mockups
# in backend/runtime/previews, gitignored). Remove once a design is chosen.
_PREVIEWS = {
    "a": "option_A.html", "b": "option_B.html", "c": "option_C.html",
    "a-terminal": "option_A_terminal.html", "b-terminal": "option_B_terminal.html", "c-terminal": "option_C_terminal.html",
    "m1": "option_M1.html", "m2": "option_M2.html", "m3": "option_M3.html",
    "portfolio-a": "portfolio_A.html", "portfolio-b": "portfolio_B.html",
    "pro-lock": "pro_lock.html",
}


@app.get("/preview/{name}", include_in_schema=False)
async def serve_design_preview(name: str):
    fname = _PREVIEWS.get(name.lower())
    path = os.path.join(BASE_DIR, "runtime", "previews", fname) if fname else None
    if not path or not os.path.exists(path):
        raise HTTPException(status_code=404, detail="Preview not found")
    return FileResponse(path, media_type="text/html", headers=NO_CACHE_HEADERS)


@app.get("/{full_path:path}", include_in_schema=False)
async def serve_frontend_not_found(full_path: str):
    # Preserve JSON 404s for API and WebSocket-looking paths.
    if full_path == "api" or full_path.startswith("api/") or full_path == "ws" or full_path.startswith("ws/"):
        raise HTTPException(status_code=404, detail="Not Found")

    index_file = _frontend_index_file()
    if os.path.exists(index_file):
        return FileResponse(index_file, status_code=404, headers=_shell_headers(index_file))
    raise HTTPException(status_code=404, detail="Frontend build not found")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="127.0.0.1", port=8080, reload=False)
