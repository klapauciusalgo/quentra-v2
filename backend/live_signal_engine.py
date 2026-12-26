#!/usr/bin/env python3
"""
Autonomous Multi-Asset Live Signal Engine for Quentra.
Executes quantitative algorithmic strategy rules on-the-fly for BTCUSDT and ETHUSDT:
- Streams & monitors closed candles across timeframes (30m, 1h, 4h, 1w)
- Computes Smart Money Concepts (SMC) swing highs/lows and market structure
- Evaluates Macro Regime Filters (Weekly MA55, 4H SMA111, 1H EMA50)
- Detects entry breakouts, dynamic breakeven locks (+0.2%), structural exits, and stop losses
- Automatically dispatches signals to WebSocket clients
"""

import functools
import os
import json
import time
import logging
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any
import numpy as np
import pandas as pd

from catalog_storage import (
    bootstrap_runtime_catalog,
    runtime_catalog_path,
    snapshot_cursor,
    locked_json_catalog,
)
from strategy_branding import get_strategy_branding

logger = logging.getLogger("live_signal_engine")
logger.setLevel(logging.INFO)

SUPPORTED_TIMEFRAMES = ("30m", "1h", "4h", "1d", "1w")
CANDLE_SECONDS = {"30m": 1800, "1h": 3600, "4h": 14400, "1d": 86400, "1w": 604800}
ETH_EXCLUDED_STRATEGIES = ("pippo-30m-short-v2-a", "pippo-30m-short-v2-b", "pippo-30m-short-v2-c")
# Order for timeframes that close at the same instant. It mirrors the order Binance
# delivers them live (30m first), so a catch-up produces the trades a running
# server would have made. Checked against the live ledger for 10-26 Dec 2026.
CATCH_UP_TF_ORDER = {"30m": 0, "1h": 1, "4h": 2, "1d": 3, "1w": 4}
MAX_LIVE_GAP_BARS = 1000


class _NullBroadcaster:
    """Swallows events produced while replaying already-closed candles."""

    async def broadcast(self, event: dict) -> None:
        return None


def vol_target_size(
    closes_4h: pd.DataFrame,
    as_of_close_ms: int,
    target: float,
    lookback_days: int = 30,
) -> float:
    """Position size = min(1, target / annualised 30-day realised volatility).

    Daily closes are taken from the 4H stream (the 20:00 UTC bar closes exactly
    at the daily close), so the size is deterministic regardless of whether
    the 1D or 4H candle event arrives first. Only candles closed at or before
    ``as_of_close_ms`` are used. Returns 1.0 when history is insufficient.
    """
    if closes_4h is None or closes_4h.empty or not target:
        return 1.0
    open_ms = _frame_open_ms(closes_4h)
    close_ms = open_ms + CANDLE_SECONDS["4h"] * 1000
    hour = (open_ms // 3_600_000) % 24
    daily = closes_4h.loc[(hour == 20) & (close_ms <= int(as_of_close_ms)), "close"].astype(float)
    if len(daily) < lookback_days + 1:
        return 1.0
    returns = daily.iloc[-(lookback_days + 1):].pct_change().dropna()
    vol = float(returns.std(ddof=1)) * np.sqrt(365.0)
    if not np.isfinite(vol) or vol <= 0:
        return 1.0
    return round(min(1.0, float(target) / vol), 4)


def _utc_iso(epoch_seconds: int) -> str:
    return datetime.fromtimestamp(int(epoch_seconds), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class _EventStamper:
    """Adds the candle-close event time and timeframe to every broadcast."""

    def __init__(self, inner: Any, event_time: str, timeframe: str):
        self._inner = inner
        self._event_time = event_time
        self._timeframe = timeframe

    async def broadcast(self, event: dict) -> None:
        if isinstance(event, dict):
            event.setdefault("event_time", self._event_time)
            event.setdefault("timeframe", self._timeframe)
        await self._inner.broadcast(event)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def _drive_coroutine(coro):
    """Run a coroutine that never suspends (null broadcaster) from sync code."""
    try:
        coro.send(None)
    except StopIteration as stop:
        return stop.value
    coro.close()
    raise RuntimeError("catch-up coroutine suspended unexpectedly")


def _candle_close_ms(open_ms: int, timeframe: str) -> int:
    return int(open_ms) + CANDLE_SECONDS[timeframe] * 1000


def _frame_open_ms(df: pd.DataFrame) -> pd.Series:
    if "timestamp" in df.columns:
        return pd.to_numeric(df["timestamp"], errors="coerce").astype("int64")
    return pd.to_numeric(df["time"], errors="coerce").astype("int64") * 1000



def _marker_event_type(marker: dict) -> str:
    if marker.get("isBreakeven"):
        return "breakeven"
    if marker.get("entryPrice") is not None:
        return "entry"
    if marker.get("exitPrice") is not None or marker.get("pnlPct") is not None:
        return "exit"
    if str(marker.get("text", "")).upper().startswith("EXIT"):
        return "exit"
    return "entry" if marker.get("shape") in ["arrowUp", "arrowDown"] else "exit"


def _marker_identity(marker: dict) -> tuple:
    event_type = _marker_event_type(marker)
    side = marker.get("side") or ("LONG" if marker.get("shape") == "arrowUp" else "SHORT" if marker.get("shape") == "arrowDown" else "")
    raw_price = marker.get("entryPrice") if marker.get("entryPrice") is not None else marker.get("exitPrice")
    try:
        price = f"{float(raw_price):.8f}"
    except (TypeError, ValueError):
        price = ""
    fallback_trade_no = "" if price else marker.get("tradeNo", "")
    marker_time = _marker_timestamp_seconds(marker.get("time"))
    time_key = str(marker_time) if marker_time is not None else str(marker.get("time", ""))
    return (time_key, event_type, side, price, fallback_trade_no)


def _marker_priority(marker: dict) -> int:
    priority = 0
    if marker.get("isActive") is True:
        priority += 8
    if marker.get("tradeNo") is not None:
        priority += 4
    if marker.get("status") == "OPEN":
        priority += 2
    if marker.get("isActive") is False:
        priority += 1
    return priority


def _marker_timestamp_seconds(value: Any) -> Optional[int]:
    if isinstance(value, (int, float)) and np.isfinite(value):
        numeric = float(value)
        return int(numeric / 1000) if numeric > 1e12 else int(numeric)
    if value is None:
        return None
    return _parse_utc_seconds(str(value))


@functools.lru_cache(maxsize=65536)
def _parse_utc_seconds(text: str) -> Optional[int]:
    """Cached: ledger maintenance parses the same few thousand trade times on every write."""
    parsed = pd.to_datetime(text.replace(" UTC", ""), utc=True, errors="coerce")
    if pd.isna(parsed):
        return None
    return int(parsed.timestamp())


def _marker_price_matches(marker: dict, field: str, expected: float) -> bool:
    try:
        actual = float(marker.get(field))
    except (TypeError, ValueError):
        return False
    return np.isfinite(actual) and abs(actual - expected) < 0.01


def _canonical_breakeven_marker(model: "StrategyModel", marker_time: int, trade_no: Any = None) -> dict:
    return {
        "time": marker_time,
        "position": "aboveBar" if model.direction == "LONG" else "belowBar",
        "color": "#FF9F0A",
        "shape": "circle",
        "text": f"BE LOCKED @ ${model.current_sl:,.2f} (+0.2%)",
        "size": 2,
        "exitPrice": model.current_sl,
        "isBreakeven": True,
        "eventType": "breakeven",
        "tradeNo": trade_no,
        "isActive": False,
    }


def _canonical_active_markers(model: "StrategyModel", trade_no: Any = None) -> List[dict]:
    entry_time = _marker_timestamp_seconds(model.entry_time) or int(time.time())
    existing_be_time = next(
        (
            _marker_timestamp_seconds(marker.get("time"))
            for marker in getattr(model, "active_markers", [])
            if marker.get("isBreakeven") is True
            and _marker_timestamp_seconds(marker.get("time")) is not None
        ),
        None,
    )
    markers = [{
        "time": entry_time,
        "position": "belowBar" if model.direction == "LONG" else "aboveBar",
        "color": "#30D158" if model.direction == "LONG" else "#FF453A",
        "shape": "arrowUp" if model.direction == "LONG" else "arrowDown",
        "text": f"ACTIVE {model.direction} @ ${model.entry_price:,.2f}",
        "size": 3,
        "entryPrice": model.entry_price,
        "side": model.direction,
        "status": "OPEN",
        "isActive": True,
        "eventType": "entry",
        "tradeNo": trade_no,
    }]
    if model.be_active and float(model.current_sl or 0) > 0:
        tf_sec = {"30m": 1800, "1h": 3600, "4h": 14400, "1w": 604800}.get(model.timeframe, 3600)
        markers.append(_canonical_breakeven_marker(
            model,
            existing_be_time or (entry_time + tf_sec),
            trade_no,
        ))
    return markers


def _closed_trade_entry_marker(trade: dict, fallback_side: Any = None) -> Optional[dict]:
    """Build the canonical historical entry marker for a closed trade."""
    entry_time = _marker_timestamp_seconds(trade.get("entry_time"))
    if entry_time is None:
        return None
    try:
        entry_price = float(trade.get("entry_price"))
    except (TypeError, ValueError):
        return None
    if not np.isfinite(entry_price):
        return None
    side = str(
        trade.get("side")
        or trade.get("type")
        or fallback_side
        or "LONG"
    ).upper()
    trade_no = trade.get("trade_no")
    return {
        "time": entry_time,
        "position": "belowBar" if side == "LONG" else "aboveBar",
        "color": "#30D158" if side == "LONG" else "#FF453A",
        "shape": "arrowUp" if side == "LONG" else "arrowDown",
        "text": f"ENTRY {side} @ ${entry_price:,.2f}",
        "size": 2,
        "entryPrice": entry_price,
        "side": side,
        "status": "CLOSED",
        "isActive": False,
        "eventType": "entry",
        "tradeNo": trade_no,
    }


def _upsert_closed_trade_entry_marker(
    markers: List[dict],
    trade: dict,
    fallback_side: Any = None,
) -> List[dict]:
    """Replace every legacy entry marker for a trade with one canonical marker."""
    entry_marker = _closed_trade_entry_marker(trade, fallback_side=fallback_side)
    if entry_marker is None:
        return markers

    trade_no = _trade_number(entry_marker.get("tradeNo"))
    entry_time = _marker_timestamp_seconds(entry_marker.get("time"))
    entry_price_value: Any = entry_marker.get("entryPrice")
    try:
        entry_price = float(entry_price_value)
    except (TypeError, ValueError):
        entry_price = None
    entry_side = str(entry_marker.get("side") or "").upper()
    normalized = []
    inserted = False
    for marker in markers:
        marker_trade_no = _trade_number(marker.get("tradeNo"))
        marker_side = str(
            marker.get("side")
            or ("LONG" if marker.get("shape") == "arrowUp" else "SHORT" if marker.get("shape") == "arrowDown" else "")
        ).upper()
        same_trade_entry = (
            _marker_event_type(marker) == "entry"
            and (
                (
                    trade_no > 0
                    and marker.get("tradeNo") not in (None, "")
                    and marker_trade_no == trade_no
                )
                or (
                    marker.get("tradeNo") in (None, "")
                    and entry_time is not None
                    and _marker_timestamp_seconds(marker.get("time")) == entry_time
                    and entry_price is not None
                    and _marker_price_matches(marker, "entryPrice", entry_price)
                    and (not marker_side or not entry_side or marker_side == entry_side)
                )
            )
        )
        if same_trade_entry:
            if not inserted:
                normalized.append(entry_marker)
                inserted = True
            continue
        normalized.append(marker)

    if not inserted:
        normalized.append(entry_marker)
    return normalized


def _closed_trade_exit_marker(
    trade: dict,
    exit_time: Any,
    exit_price: Any,
    pnl_pct: Any,
    reason: Any,
    fallback_side: Any = None,
) -> dict:
    """Build the canonical historical exit marker for a closed trade."""
    side = str(
        trade.get("side")
        or trade.get("type")
        or fallback_side
        or "LONG"
    ).upper()
    return {
        "time": exit_time,
        "position": "aboveBar" if side == "LONG" else "belowBar",
        "color": "#EF4444" if side == "LONG" else "#10B981",
        "shape": "arrowDown" if side == "LONG" else "arrowUp",
        "text": f"EXIT {reason or 'Exit'} #{trade.get('trade_no')}",
        "exitPrice": exit_price,
        "pnlPct": pnl_pct,
        "reason": reason or "Exit",
        "side": side,
        "eventType": "exit",
        "tradeNo": trade.get("trade_no"),
        "isActive": False,
    }


def _upsert_closed_trade_exit_marker(
    markers: List[dict],
    exit_marker: dict,
) -> List[dict]:
    """Replace every legacy exit marker for a trade with one canonical marker."""
    trade_no = _trade_number(exit_marker.get("tradeNo"))
    marker_time = _marker_timestamp_seconds(exit_marker.get("time"))
    exit_price_value: Any = exit_marker.get("exitPrice")
    try:
        exit_price = float(exit_price_value)
    except (TypeError, ValueError):
        exit_price = None

    normalized = []
    inserted = False
    for marker in markers:
        marker_trade_no = _trade_number(marker.get("tradeNo"))
        same_trade_exit = (
            _marker_event_type(marker) == "exit"
            and (
                (
                    trade_no > 0
                    and marker.get("tradeNo") not in (None, "")
                    and marker_trade_no == trade_no
                )
                or (
                    marker.get("tradeNo") in (None, "")
                    and marker_time is not None
                    and _marker_timestamp_seconds(marker.get("time")) == marker_time
                    and exit_price is not None
                    and _marker_price_matches(marker, "exitPrice", exit_price)
                )
            )
        )
        if same_trade_exit:
            if not inserted:
                normalized.append(exit_marker)
                inserted = True
            continue
        normalized.append(marker)

    if not inserted:
        normalized.append(exit_marker)
    return normalized


def deduplicate_markers(markers: List[dict]) -> List[dict]:
    """Keep one canonical record for each logical chart event."""
    unique = {}
    order = []
    for marker in markers:
        key = _marker_identity(marker)
        if key not in unique:
            unique[key] = marker
            order.append(key)
        elif _marker_priority(marker) > _marker_priority(unique[key]):
            unique[key] = marker
    return [unique[key] for key in order]


def is_open_trade_record(trade: dict) -> bool:
    """Accept legacy and current representations of a running trade."""
    if not trade:
        return False
    status = str(trade.get("status", "")).upper()
    # A terminal status must win over stale legacy flags or timestamps.
    if status in {"CLOSED", "EXITED", "FLAT"}:
        return False
    exit_time = str(trade.get("exit_time", "")).upper()
    return status == "RUNNING" or status.startswith("OPEN") or "RUNNING" in exit_time


def _trade_number(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _trade_number_high_water_mark(
    trades: Optional[List[dict]] = None,
    markers: Optional[List[dict]] = None,
    stored_value: Any = None,
) -> int:
    """Return the non-reusable high-water mark for a strategy ledger."""
    numbers = [_trade_number(stored_value)]
    numbers.extend(
        _trade_number(trade.get("trade_no"))
        for trade in trades or []
        if isinstance(trade, dict)
    )
    numbers.extend(
        _trade_number(marker.get("tradeNo"))
        for marker in markers or []
        if isinstance(marker, dict)
    )
    return max(numbers, default=0)


def _next_trade_number(
    trades: List[dict],
    markers: Optional[List[dict]] = None,
    high_water_mark: Any = None,
) -> int:
    """Allocate a trade number above every persisted/non-reusable identifier."""
    return _trade_number_high_water_mark(trades, markers, high_water_mark) + 1


def _trade_lifecycle_timestamp(trade: Optional[dict]) -> int:
    """Return the latest authoritative event time for a trade record."""
    if not trade:
        return 0
    status = str(trade.get("status", "")).upper()
    exit_time = trade.get("exit_time")
    if status in {"CLOSED", "EXITED", "FLAT"} or (
        exit_time is not None and "RUNNING" not in str(exit_time).upper()
    ):
        return _marker_timestamp_seconds(exit_time) or _marker_timestamp_seconds(trade.get("entry_time")) or 0
    return _marker_timestamp_seconds(trade.get("entry_time")) or 0


def _trade_matches_lifecycle(trade: dict, record: dict) -> bool:
    """Match a close event to its exact open lifecycle, not list position."""
    if not is_open_trade_record(trade):
        return False
    trade_side = str(trade.get("side") or trade.get("type") or "").upper()
    record_side = str(record.get("side") or record.get("type") or "").upper()
    if trade_side and record_side and trade_side != record_side:
        return False
    trade_time = _marker_timestamp_seconds(trade.get("entry_time"))
    record_time = _marker_timestamp_seconds(record.get("entry_time"))
    if trade_time is not None and record_time is not None:
        if trade_time != record_time:
            return False
    elif _normalized_trade_value(trade.get("entry_time")) != _normalized_trade_value(record.get("entry_time")):
        return False
    try:
        if abs(float(trade.get("entry_price", 0.0)) - float(record.get("entry_price", 0.0))) >= 0.01:
            return False
    except (TypeError, ValueError):
        return False
    return True


def _trade_matches_terminal_lifecycle(trade: dict, record: dict) -> bool:
    """Match a repeated close to the exact already-persisted terminal trade."""
    if is_open_trade_record(trade):
        return False
    trade_side = str(trade.get("side") or trade.get("type") or "").upper()
    record_side = str(record.get("side") or record.get("type") or "").upper()
    if trade_side and record_side and trade_side != record_side:
        return False

    for field in ("entry_time", "exit_time"):
        trade_value: Any = trade.get(field)
        record_value: Any = record.get(field)
        if trade_value in (None, "") or record_value in (None, ""):
            return False
        trade_timestamp = _marker_timestamp_seconds(trade_value)
        record_timestamp = _marker_timestamp_seconds(record_value)
        if trade_timestamp is not None and record_timestamp is not None:
            if trade_timestamp != record_timestamp:
                return False
        elif _normalized_trade_value(trade_value) != _normalized_trade_value(record_value):
            return False

    for field in ("entry_price", "exit_price"):
        trade_value: Any = trade.get(field)
        record_value: Any = record.get(field)
        try:
            if abs(float(trade_value) - float(record_value)) >= 0.01:
                return False
        except (TypeError, ValueError):
            return False
    return True


def _has_lifecycle_identity(record: dict) -> bool:
    """Return True when entry fields are present enough to forbid positional fallback."""
    entry_time = record.get("entry_time")
    if entry_time in (None, "", "RUNNING"):
        return False
    try:
        entry_price = float(record.get("entry_price"))
    except (TypeError, ValueError):
        return False
    return bool(np.isfinite(entry_price))


def _normalized_trade_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, str):
        return value.replace(" UTC", "").strip()
    try:
        return round(float(value), 8)
    except (TypeError, ValueError):
        return str(value)


def _trade_ledger_identity(trade: dict) -> tuple:
    """Return a stable identity for terminal or active ledger rows."""
    side = str(trade.get("side") or trade.get("type") or "").upper()
    if is_open_trade_record(trade):
        return (
            "OPEN",
            _normalized_trade_value(trade.get("entry_time")),
            _normalized_trade_value(trade.get("entry_price")),
            side,
        )
    return (
        "TERMINAL",
        _normalized_trade_value(trade.get("entry_time")),
        _normalized_trade_value(trade.get("exit_time")),
        _normalized_trade_value(trade.get("entry_price")),
        _normalized_trade_value(trade.get("exit_price")),
        side,
    )


def _deduplicate_trade_ledger_details(
    trades: List[dict],
    markers: Optional[List[dict]] = None,
) -> tuple[List[dict], List[dict], set[int]]:
    """Canonicalize ledger rows and remap their chart markers."""
    groups: dict[tuple, list[dict]] = {}
    for trade in trades or []:
        if isinstance(trade, dict):
            groups.setdefault(_trade_ledger_identity(trade), []).append(trade)

    canonical: list[dict] = []
    trade_no_map: dict[int, int] = {}
    duplicate_trade_numbers: set[int] = set()
    for group in groups.values():
        winner = min(
            group,
            key=lambda trade: (
                _trade_number(trade.get("trade_no")) == 0,
                _trade_number(trade.get("trade_no")) or 10**18,
            ),
        )
        canonical_trade = dict(winner)
        canonical_no = _trade_number(canonical_trade.get("trade_no"))
        for trade in group:
            source_no = _trade_number(trade.get("trade_no"))
            if source_no:
                trade_no_map[source_no] = canonical_no or source_no
                if source_no != canonical_no:
                    duplicate_trade_numbers.add(source_no)
            for key, value in trade.items():
                if canonical_trade.get(key) is None and value is not None:
                    canonical_trade[key] = value
        canonical.append(canonical_trade)

    canonical.sort(key=lambda trade: _trade_number(trade.get("trade_no")))
    valid_trade_numbers = {
        _trade_number(trade.get("trade_no"))
        for trade in canonical
        if _trade_number(trade.get("trade_no"))
    }
    remapped_markers: list[dict] = []
    for marker in markers or []:
        if not isinstance(marker, dict):
            continue
        marker_copy = dict(marker)
        marker_no = _trade_number(marker_copy.get("tradeNo"))
        if marker_no:
            mapped_no = trade_no_map.get(marker_no)
            if mapped_no:
                marker_copy["tradeNo"] = mapped_no
            elif marker_no not in valid_trade_numbers:
                continue
        remapped_markers.append(marker_copy)

    return canonical, deduplicate_markers(remapped_markers), duplicate_trade_numbers


def deduplicate_trade_ledger(trades: List[dict]) -> tuple[List[dict], set[int]]:
    """Collapse duplicate lifecycle rows, retaining the lowest trade number."""
    canonical, _, duplicate_trade_numbers = _deduplicate_trade_ledger_details(trades)
    return canonical, duplicate_trade_numbers


def canonicalize_trade_ledger(
    trades: List[dict],
    markers: Optional[List[dict]] = None,
) -> tuple[List[dict], List[dict], set[int]]:
    """Canonicalize trades and markers together at a lifecycle boundary."""
    return _deduplicate_trade_ledger_details(trades, markers)


def compute_swings_arr(high_arr: np.ndarray, low_arr: np.ndarray, len_p: int):
    """Swing highs/lows (LuxAlgo-style pivot state machine), vectorized.

    For bar i (i >= len_p) the candidate pivot is bar i-len_p, compared with
    the window max/min of bars i-len_p+1..i. A higher candidate high flips the
    state to 0 (top), otherwise a lower candidate low flips it to 1 (bottom);
    a top/bottom is recorded only on the bar where the state changes.
    Output is identical to the original per-bar loop.
    """
    from numpy.lib.stride_tricks import sliding_window_view

    high_arr = np.asarray(high_arr, dtype=float)
    low_arr = np.asarray(low_arr, dtype=float)
    n = len(high_arr)
    top = np.zeros(n)
    btm = np.zeros(n)
    if len_p < 1 or n <= len_p:
        return top, btm

    idx = np.arange(len_p, n)
    upper = sliding_window_view(high_arr, len_p).max(axis=1)[idx - len_p + 1]
    lower = sliding_window_view(low_arr, len_p).min(axis=1)[idx - len_p + 1]
    hl = high_arr[idx - len_p]
    ll = low_arr[idx - len_p]

    event = np.full(len(idx), -1)
    event[ll < lower] = 1
    event[hl > upper] = 0  # the "top" branch wins when both conditions hold
    last_event = np.maximum.accumulate(np.where(event >= 0, np.arange(len(idx)), -1))
    os_state = np.where(last_event >= 0, event[np.maximum(last_event, 0)], 0)
    prev_os = np.r_[0, os_state[:-1]]

    is_top = (os_state == 0) & (prev_os != 0)
    is_btm = (os_state == 1) & (prev_os != 1)
    top[idx[is_top]] = hl[is_top]
    btm[idx[is_btm]] = ll[is_btm]
    return top, btm

def donchian_levels(values: np.ndarray, length: int, use_max: bool) -> tuple[Optional[float], Optional[float]]:
    """Channel level for the last closed candle and for the one before it.

    Each level is the max (or min) of the ``length`` candles before that
    candle, the candle itself excluded. Returns (None, None) without history.
    """
    values = np.asarray(values, dtype=float)
    if len(values) < length + 2:
        return None, None
    agg = np.max if use_max else np.min
    return float(agg(values[-length - 1:-1])), float(agg(values[-length - 2:-2]))


def standardize_candle_df(df: pd.DataFrame) -> pd.DataFrame:
    """Ensure candle dataframe has consistent time, timestamp, datetime, and MA columns."""
    if df is None or df.empty:
        return df
    df = df.copy()
    if "timestamp" in df.columns and "time" not in df.columns:
        df["time"] = (df["timestamp"] // 1000).astype(int)
    elif "time" in df.columns and "timestamp" not in df.columns:
        df["timestamp"] = (df["time"] * 1000).astype(int)
    if "datetime" not in df.columns and "time" in df.columns:
        df["datetime"] = pd.to_datetime(df["time"], unit="s", utc=True).dt.strftime("%Y-%m-%d %H:%M:%S")
    for col in ["open", "high", "low", "close", "volume"]:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    for w in [8, 25, 50, 55, 111]:
        if f"MA{w}" not in df.columns and len(df) >= w:
            df[f"MA{w}"] = df["close"].rolling(w).mean()
    return df

class StrategyModel:
    def __init__(self, strat_id: str, name: str, tf: str, direction: str, config: dict, symbol: str = "BTCUSDT"):
        self.strat_id = strat_id
        self.name = name
        self.timeframe = tf
        self.direction = direction.upper() # "LONG" or "SHORT"
        self.config = config
        self.symbol = symbol.upper()
        
        # Position state
        self.position_status = "FLAT" # "FLAT" or "OPEN"
        self.entry_price = 0.0
        self.entry_time = None
        self.entry_bar_idx = 0
        self.peak_price = 0.0
        self.trough_price = 0.0
        self.current_sl = 0.0
        self.be_active = False
        self.target_tp = 0.0
        self.partial_taken = False
        self.partial_exit_price = 0.0
        # Fraction of capital deployed (1.0 = full size). Only strategies with
        # a ``vol_target`` config size below 1.0.
        self.position_size = 1.0
        # Protection/exit set fixed at entry. "strong_bull" only exists for
        # models with a ``strong_bull`` config (Aurelis).
        self.trade_mode = "normal"
        # Trailing stop anchor (best close since entry) for models with ``trail_pct``.
        self.trail_extreme = 0.0
        # Per-condition regime state for models with a multi-part regime (radar display).
        self.regime_detail: Optional[list] = None
        
        # Live market telemetry
        self.next_entry_trigger = 0.0
        self.structural_floor = 0.0
        self.distance_to_trigger_pct = 0.0
        self.regime_ok = False
        self.major_swing_level = 0.0
        self.entry_swing_level = 0.0
        self.exit_swing_level = 0.0
        self.entry_confluence_ok = True
        self.exit_confluence_ok = True
        
        # Recent executed trades log in this session
        self.recent_trades: List[dict] = []
        self.synced_recent_trades: List[dict] = []
        self.last_closed_trade: Optional[dict] = None
        self.active_markers: List[dict] = []
        self.active_ticket: Optional[dict] = None

def create_strategy_catalog(symbol: str = "BTCUSDT") -> Dict[str, StrategyModel]:
    sym = symbol.upper()
    catalog = {
        "pippo-1h-enhanced": StrategyModel(
            strat_id="pippo-1h-enhanced",
            name="Elaris",
            tf="1h",
            direction="LONG",
            config={
                "maj_swing": 50,
                "ent_swing": 16,
                "ex_swing": 48,
                # v2 (Dec 2026): tighter stop and earlier breakeven, was 0.08 / 0.05.
                # See research/elaris-2026-12.
                "sl_pct": 0.05,
                "be_pct": 0.04,
                "tp_pct": 0.75,
                "regime": "4h_sma111"
            },
            symbol=sym
        ),
        "pippo-30m-alpha": StrategyModel(
            strat_id="pippo-30m-alpha",
            name="Aurelis",
            tf="30m",
            direction="LONG",
            config={
                "maj_swing": 100,
                "ent_swing": 36,
                "ex_swing": 96,
                "sl_pct": 0.05,
                "be_pct": 0.03,
                "tp_pct": 0.75,
                "regime": "4h_sma111_and_1h_ema50",
                # v2 (Dec 2026) strong-bull mode, decided at entry: daily close
                # >= SMA200 and 90-day return > +20%. Such trades use a 15%
                # stop, no breakeven, and exit when the daily close falls below
                # the daily SMA50 instead of on the 96-bar structural floor.
                # Selected in research/aurelis-2026-12 (IS 2020-2023, OOS 2024-2026, BTC and ETH).
                "strong_bull": {
                    "mom_lookback_days": 90,
                    "mom_min": 0.20,
                    "sl_pct": 0.15,
                    "be_pct": 0.0,
                    "exit": "daily_sma50",
                },
            },
            symbol=sym
        ),
        "pippo-30m-new-gen": StrategyModel(
            strat_id="pippo-30m-new-gen",
            name="Novera",
            tf="30m",
            direction="LONG",
            config={
                "sl_pct": 0.02,
                "tp_pct": 0.20,
                "fc_dist": 0.005,
                "entry_dist": 0.008,
                "regime_dist_1h": 0.015,
                "spread_max": 0.0015,
                "atr_max": 0.01,
                "regime": "pippo_new_gen_ma_squeeze"
            },
            symbol=sym
        ),
        "pippo-30m-grd": StrategyModel(
            strat_id="pippo-30m-grd",
            name="Kairon",
            tf="30m",
            direction="LONG",
            config={
                "sl_pct": 0.02,
                "tp_pct": 0.20,
                "fc_dist": 0.005,
                "entry_dist": 0.008,
                "regime_dist_1h": 0.015,
                "spread_max": 0.0015,
                "atr_max": 0.01,
                "regime": "pippo_grd_ma_squeeze"
            },
            symbol=sym
        ),
        "pippo-30m-short-v2-a": StrategyModel(
            strat_id="pippo-30m-short-v2-a",
            name="Noxara",
            tf="30m",
            direction="SHORT",
            config={
                "maj_swing": 64,
                "ent_swing": 32,
                "ex_swing": 48,
                "sl_pct": 0.05,
                "be_pct": 0.015,
                "tp_pct": 0.12,
                "regime": "weekly_ma55_and_4h_sma111"
            },
            symbol=sym
        ),
        "pippo-30m-short-v2-b": StrategyModel(
            strat_id="pippo-30m-short-v2-b",
            name="Velora",
            tf="30m",
            direction="SHORT",
            config={
                "maj_swing": 64,
                "ent_swing": 28,
                "ex_swing": 48,
                "sl_pct": 0.05,
                "be_pct": 0.025,
                "tp_pct": 0.20,
                "regime": "weekly_ma55"
            },
            symbol=sym
        ),
        "pippo-4h-original": StrategyModel(
            strat_id="pippo-4h-original",
            name="Orvane",
            tf="4h",
            direction="LONG",
            config={
                "maj_swing": 50,
                "ent_swing": 5,
                "ex_swing": 5,
                "sl_pct": 0.15,
                # The original 4H rule exits on bearish CHoCH/structural
                # breakdown. It does not use the generic fast breakeven rule.
                "be_pct": 0.0,
                "tp_pct": 0.75,
                "regime": "4h_sma111"
            },
            symbol=sym
        ),
        "pippo-4h-original-vt": StrategyModel(
            strat_id="pippo-4h-original-vt",
            name="Orvane VT",
            tf="4h",
            direction="LONG",
            config={
                # Identical signal rules to pippo-4h-original (Orvane).
                "maj_swing": 50,
                "ent_swing": 5,
                "ex_swing": 5,
                "sl_pct": 0.15,
                "be_pct": 0.0,
                "tp_pct": 0.75,
                "regime": "4h_sma111",
                # Only the position size differs: min(1, 40% / 30-day vol),
                # fixed at entry. Selected on 2018-2023 data in the Dec 2026
                # quant study (research/quant-2026-12).
                "vol_target": 0.40,
                "vol_lookback_days": 30,
            },
            symbol=sym
        ),
        "pippo-30m-scalp": StrategyModel(
            strat_id="pippo-30m-scalp",
            name="Tessara",
            tf="30m",
            direction="LONG",
            config={
                "maj_swing": 100,
                "ent_swing": 36,
                "ex_swing": 96,
                "sl_pct": 0.05,
                "be_pct": 0.04,
                "tp_pct": 0.75,
                "partial_tp": 0.04,
                "partial_weight": 0.30,
                "regime": "4h_sma111_and_1h_ema50"
            },
            symbol=sym
        ),
        "pippo-30m-short-v2-c": StrategyModel(
            strat_id="pippo-30m-short-v2-c",
            name="Sorevia",
            tf="30m",
            direction="SHORT",
            config={
                "maj_swing": 64,
                "ent_swing": 32,
                "ex_swing": 16,
                "sl_pct": 0.06,
                "be_pct": 0.025,
                "tp_pct": 0.50,
                "regime": "weekly_ma55_and_4h_sma111"
            },
            symbol=sym
        ),
        "pure-macro-weekly-ma55": StrategyModel(
            strat_id="pure-macro-weekly-ma55",
            name="Mavora",
            tf="1w",
            direction="LONG",
            config={
                "regime": "weekly_ma55_close",
                "execution": "weekly_ma55_regime",
                # BTC's published cycle model flips long/short. The ETH model
                # is documented and backtested as long-only (cash below MA55).
                "mode": "long_only" if sym == "ETHUSDT" else "long_short",
                "sl_pct": 0.0,
                "be_pct": 0.0,
                "tp_pct": 0.0,
            },
            symbol=sym
        )
    }
    # Aurelis entry gate + earlier breakeven (research/aurelis-eth-2026-12):
    # skip entries after a >10% 30-day fall, breakeven at +2.5% in normal mode.
    # ETH Aurelis runs it directly; on BTC it is a separate algo (Aurelis V2)
    # next to the original Aurelis.
    v2_rules = {"mom30_min": -0.10, "be_pct": 0.025}
    if sym == "ETHUSDT":
        catalog["pippo-30m-alpha"].config.update(v2_rules)
    else:
        v2 = StrategyModel(
            strat_id="pippo-30m-alpha-v2",
            name="Aurelis V2",
            tf="30m",
            direction="LONG",
            config={**{k: (dict(v) if isinstance(v, dict) else v) for k, v in catalog["pippo-30m-alpha"].config.items()}, **v2_rules},
            symbol=sym,
        )
        # keep Aurelis V2 right after Aurelis in the catalog order
        ordered = {}
        for key, model in catalog.items():
            ordered[key] = model
            if key == "pippo-30m-alpha":
                ordered["pippo-30m-alpha-v2"] = v2
        catalog = ordered

    if sym == "ETHUSDT":
        # The short v2 algos (Noxara, Velora, Sorevia) run on BTC only: on ETH all
        # three lost money since 2020 and were removed from the ETH catalog.
        for sid in ETH_EXCLUDED_STRATEGIES:
            catalog.pop(sid, None)

    if sym == "BTCUSDT":
        # Breakout Runner B48 (BTC only, cursor-btc docs/b48_rules.md): 1H close
        # crossing the 48-hour high (Donchian, current candle excluded) with the
        # Aurelis V2 regime + 30-day momentum gate. Normal mode exits on a close
        # crossing the 168-hour low; strong-bull mode on daily close < SMA50.
        # No take profit; size = min(1, 55% / 30-day vol), fixed at entry.
        catalog["b48-1h-breakout-runner"] = StrategyModel(
            strat_id="b48-1h-breakout-runner",
            name="B48 Runner",
            tf="1h",
            direction="LONG",
            config={
                "entry": "donchian",
                "entry_hours": 48,
                "floor_hours": 168,
                "sl_pct": 0.05,
                "be_pct": 0.025,
                "tp_pct": 0.0,
                "regime": "4h_sma111_and_1h_ema50",
                "mom30_min": -0.10,
                "vol_target": 0.55,
                "vol_lookback_days": 30,
                "strong_bull": {
                    "mom_lookback_days": 90,
                    "mom_min": 0.20,
                    "sl_pct": 0.15,
                    "be_pct": 0.0,
                    "exit": "daily_sma50",
                },
            },
            symbol=sym,
        )

    if sym == "ETHUSDT":
        # B48 Runner on ETH (cursor-btc data/backtest/b48_eth_opt/VERDICT.md): the BTC
        # entry, regime and normal-mode exits, but no strong-bull mode (on ETH it was
        # the source of the drawdown) and a 45% volatility target.
        catalog["b48-1h-breakout-runner"] = StrategyModel(
            strat_id="b48-1h-breakout-runner",
            name="B48 Runner",
            tf="1h",
            direction="LONG",
            config={
                "entry": "donchian",
                "entry_hours": 48,
                "floor_hours": 168,
                "sl_pct": 0.05,
                "be_pct": 0.025,
                "tp_pct": 0.0,
                "regime": "4h_sma111_and_1h_ema50",
                "mom30_min": -0.10,
                "vol_target": 0.45,
                "vol_lookback_days": 30,
            },
            symbol=sym,
        )

    if sym == "BTCUSDT":
        # Experimental, BTC only (research/aurelis-short-2026-12): mirrored Aurelis
        # breakdowns, traded only early in a macro bear market.
        catalog["pippo-30m-alpha-short"] = StrategyModel(
            strat_id="pippo-30m-alpha-short",
            name="Aurelis Short",
            tf="30m",
            direction="SHORT",
            config={
                "maj_swing": 100,
                "ent_swing": 48,
                "ex_swing": 192,
                "sl_pct": 0.05,
                "be_pct": 0.03,
                "tp_pct": 0.75,
                "trail_pct": 0.10,
                "regime": "weekly_bear_4h_1h_quality",
                "max_below_d200": 0.25,
                "max_vol30": 0.70,
                "experimental": True,
            },
            symbol=sym
        )
    for strategy_id, model in catalog.items():
        branding = get_strategy_branding(strategy_id)
        if branding:
            model.name = branding["name"]
    return catalog

class LiveSignalEngine:
    def __init__(self):
        self.is_initialized = False
        self.last_price = 0.0
        self.last_price_eth = 0.0
        self.last_eval_timestamp = 0
        self.last_ticker_update_ms = {"BTCUSDT": 0, "ETHUSDT": 0}
        self.last_closed_candle_update_ms = {"BTCUSDT": 0, "ETHUSDT": 0}
        self.last_closed_candle_update_ms_by_timeframe = {
            symbol: {timeframe: 0 for timeframe in SUPPORTED_TIMEFRAMES}
            for symbol in ("BTCUSDT", "ETHUSDT")
        }
        
        # Rolling candle history per asset (last 500-1000 bars per timeframe)
        self.candle_buffers: Dict[str, pd.DataFrame] = {}
        self.candle_buffers_eth: Dict[str, pd.DataFrame] = {}
        
        # Registered automated strategy models
        from signal_radar import RadarTracker

        self.radar_tracker = RadarTracker()
        self._radar_last_eval = 0.0
        self.strategies: Dict[str, StrategyModel] = create_strategy_catalog("BTCUSDT")
        self.strategies_eth: Dict[str, StrategyModel] = create_strategy_catalog("ETHUSDT")

        # Shared macro indicators for BTC
        self.macro_state = {
            "weekly_ma55": 83309.0,
            "weekly_close": 80341.0,
            "is_weekly_bullish": False,
            "sma111_4h": 78753.0,
            "close_4h": 77293.0,
            "is_4h_bullish": False,
            "ema50_1h": 77759.0,
            "close_1h": 77293.0,
            "is_1h_bullish": False,
            "distance_weekly_ma55_pct": -6.66,
            "regime_description": "MACRO DISCOUNT (Bearish Bias below Weekly MA55)"
        }

        # Shared macro indicators for ETH
        self.macro_state_eth = {
            "weekly_ma55": 2648.68,
            "weekly_close": 2645.20,
            "is_weekly_bullish": False,
            "sma111_4h": 2650.0,
            "close_4h": 2645.20,
            "is_4h_bullish": False,
            "ema50_1h": 2640.0,
            "close_1h": 2645.20,
            "is_1h_bullish": False,
            "distance_weekly_ma55_pct": -0.13,
            "regime_description": "MACRO DISCOUNT (Bearish Bias below Weekly MA55)"
        }

    def get_models(self, symbol: str = "BTCUSDT") -> Dict[str, StrategyModel]:
        return self.strategies_eth if symbol.upper() == "ETHUSDT" else self.strategies

    def get_model(self, strat_id: str, symbol: str = "BTCUSDT") -> Optional[StrategyModel]:
        models = self.get_models(symbol)
        return models.get(strat_id)

    def get_candle_buffers(self, symbol: str = "BTCUSDT") -> Dict[str, pd.DataFrame]:
        return self.candle_buffers_eth if symbol.upper() == "ETHUSDT" else self.candle_buffers

    def get_macro_state(self, symbol: str = "BTCUSDT") -> dict:
        return self.macro_state_eth if symbol.upper() == "ETHUSDT" else self.macro_state

    def get_last_price(self, symbol: str = "BTCUSDT") -> float:
        return self.last_price_eth if symbol.upper() == "ETHUSDT" else self.last_price

    def _canonicalize_runtime_ledger(self, symbol: str = "BTCUSDT") -> bool:
        """Repair duplicate trade rows and remap markers for every strategy."""
        sym = symbol.upper()
        backend_dir = os.path.dirname(os.path.abspath(__file__))
        project_root = os.path.dirname(backend_dir)
        runtime_path = bootstrap_runtime_catalog(sym, project_root)
        changed = False
        with locked_json_catalog(runtime_path) as strategies:
            for strategy in strategies:
                trades = list(strategy.get("trades", []) or [])
                markers = list(strategy.get("markers", []) or [])
                canonical_trades, canonical_markers, _ = canonicalize_trade_ledger(trades, markers)
                if canonical_trades != trades or canonical_markers != markers:
                    strategy["trades"] = canonical_trades
                    strategy["markers"] = canonical_markers
                    changed = True
        if changed:
            logger.warning("[LEDGER-REPAIR] Canonicalized duplicate trade rows for %s", sym)
        return changed

    def initialize_with_parquets(self, parquet_dfs: dict, symbol: str = "BTCUSDT", replay_squeeze_models: bool = True):
        """Warm up engine with historical parquet bars and sync initial state for the given asset.

        ``replay_squeeze_models`` re-derives Novera/Kairon trades with the
        separate backtest-style replay. The cursor catch-up path disables it:
        there the live closed-candle rules are the single source of trades.
        """
        sym = symbol.upper()
        buffers = self.get_candle_buffers(sym)
        try:
            for tf, df in parquet_dfs.items():
                if df is not None and not df.empty:
                    std_df = standardize_candle_df(df.tail(1000))
                    buffers[tf] = std_df.reset_index(drop=True)
            
            # Initialize last_price from the latest available closed bar
            for tf_pref in ["30m", "1h", "4h", "1d", "1w"]:
                if tf_pref in buffers and not buffers[tf_pref].empty:
                    p = float(buffers[tf_pref]["close"].iloc[-1])
                    if sym == "ETHUSDT":
                        self.last_price_eth = p
                    else:
                        self.last_price = p
                    break

            # Recalculate macro state
            self._update_macro_indicators(sym)
            
            self._canonicalize_runtime_ledger(sym)
            # Synchronize active open trades from recent history
            self.sync_active_positions(sym)

            # Rebuild deterministic Pippo 30m closes from the canonical candle
            # stream and persist any terminal trades missing from the runtime
            # overlay. This makes a valid close survive a cold backend restart.
            for replay_id in ("pippo-30m-new-gen", "pippo-30m-grd") if replay_squeeze_models else ():
                replay_model = self.get_model(replay_id, symbol=sym)
                if replay_model:
                    self._sync_pippo_new_gen(replay_model, sym)

            # The weekly macro strategy is a regime state machine, not an SMC
            # breakout. Reconstructing it from closed weekly candles prevents a
            # restart from losing the currently active long or short regime.
            self._restore_weekly_macro_position(sym)

            # Evaluate current market state across all strategies
            self._evaluate_all_models_initial(sym)
            if sym == "BTCUSDT":
                self.is_initialized = True
            initialized_at_ms = int(time.time() * 1000)
            self.last_closed_candle_update_ms[sym] = initialized_at_ms
            for timeframe in SUPPORTED_TIMEFRAMES:
                if timeframe in buffers and not buffers[timeframe].empty:
                    self.last_closed_candle_update_ms_by_timeframe[sym][timeframe] = initialized_at_ms
            logger.info(f"Autonomous Live Signal Engine initialized for {sym}. Latest price: ${self.get_last_price(sym):,.2f}")
        except Exception as e:
            logger.error(f"Failed to initialize Live Signal Engine for {sym}: {e}", exc_info=True)

    # ------------------------------------------------------------------
    # Closed-candle cursor and catch-up replay
    # ------------------------------------------------------------------
    def _cursor_path(self) -> str:
        backend_dir = os.path.dirname(os.path.abspath(__file__))
        return os.path.join(backend_dir, "runtime", "engine_cursor.json")

    def _read_cursor_file(self) -> dict:
        try:
            with open(self._cursor_path(), "r") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def get_processed_cursor(self, symbol: str = "BTCUSDT") -> Dict[str, int]:
        """Close time (ms) of the last candle evaluated per timeframe."""
        raw = self._read_cursor_file().get(symbol.upper(), {})
        cursor = {}
        if isinstance(raw, dict):
            for tf, value in raw.items():
                try:
                    cursor[tf] = int(value)
                except (TypeError, ValueError):
                    continue
        return cursor

    def _store_processed_cursor(self, symbol: str, updates: Dict[str, int]) -> None:
        if getattr(self, "_cursor_persistence_disabled", False):
            return
        sym = symbol.upper()
        data = self._read_cursor_file()
        current = data.get(sym) if isinstance(data.get(sym), dict) else {}
        for tf, close_ms in updates.items():
            current[tf] = max(int(current.get(tf, 0) or 0), int(close_ms))
        data[sym] = current
        try:
            self._write_cursor_file(data)
        except OSError as exc:
            logger.warning(f"Could not persist engine cursor for {sym}: {exc}")

    def _write_cursor_file(self, data: dict) -> None:
        path = self._cursor_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp_path = f"{path}.tmp"
        with open(tmp_path, "w") as f:
            json.dump(data, f, indent=2, sort_keys=True)
        os.replace(tmp_path, path)

    def _seed_cursor_from_snapshot(self, symbol: str) -> None:
        """First run on a new install: continue from the shipped snapshot.

        The catalog about to be created is complete up to the snapshot's cursor, so
        the cursor must match it exactly, even if a leftover file is further ahead.
        Written before the catalog: an interrupted first start simply runs again.
        """
        if getattr(self, "_cursor_persistence_disabled", False):
            return
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if runtime_catalog_path(symbol, root).exists():
            return
        shipped = snapshot_cursor(symbol, root)
        if not shipped:
            return
        data = self._read_cursor_file()
        data[symbol] = {}
        self._write_cursor_file(data)
        self._store_processed_cursor(symbol, shipped)
        logger.info("[SNAPSHOT] %s: starting from the shipped signal history", symbol)

    def _replay_closed_candles(self, events: list, symbol: str) -> None:
        """Feed already-closed candles through the live closed-candle rules."""
        events = sorted(events, key=lambda ev: (ev[0], CATCH_UP_TF_ORDER.get(ev[1], 9)))
        previous = getattr(self, "_catching_up", False)
        self._catching_up = True
        try:
            for _, tf, candle in events:
                _drive_coroutine(self.on_kline_closed(tf, candle, _NullBroadcaster(), symbol=symbol))
        finally:
            self._catching_up = previous

    def initialize_with_catch_up(self, parquet_dfs: dict, symbol: str = "BTCUSDT") -> int:
        """Warm up from the persisted cursor and replay every candle closed since.

        Without this, candles that closed while the backend was down were
        never evaluated: entries, exits, stops and breakevens in that window
        were silently skipped. Returns the number of replayed candles.
        """
        sym = symbol.upper()
        frames = {
            tf: df for tf, df in (parquet_dfs or {}).items()
            if tf in CANDLE_SECONDS and df is not None and not df.empty
        }
        latest_close = {
            tf: _candle_close_ms(int(_frame_open_ms(df).iloc[-1]), tf)
            for tf, df in frames.items()
        }
        self._seed_cursor_from_snapshot(sym)
        cursor = self.get_processed_cursor(sym)
        pending = {
            tf for tf in frames
            if tf in cursor and cursor[tf] < latest_close[tf]
        }
        if not pending:
            # With a cursor the ledger is already current; without one (first
            # run) keep the legacy squeeze replay to seed state.
            self.initialize_with_parquets(parquet_dfs, sym, replay_squeeze_models=not cursor)
            self._store_processed_cursor(sym, latest_close)
            return 0

        warm, events = {}, []
        for tf, df in frames.items():
            close_ms = _frame_open_ms(df) + CANDLE_SECONDS[tf] * 1000
            limit = cursor.get(tf, latest_close[tf])
            warm[tf] = df[close_ms <= limit]
            for row in df[close_ms > limit].itertuples(index=False):
                row = row._asdict()
                open_ms = int(row.get("timestamp", int(row.get("time", 0)) * 1000))
                events.append((_candle_close_ms(open_ms, tf), tf, {
                    "time": open_ms // 1000,
                    "timestamp": open_ms,
                    "open": float(row["open"]),
                    "high": float(row["high"]),
                    "low": float(row["low"]),
                    "close": float(row["close"]),
                    "volume": float(row.get("volume", 0.0) or 0.0),
                }))

        logger.info(
            "[CATCH-UP] %s: replaying %s closed candles missed since %s",
            sym,
            len(events),
            {tf: datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M") for tf, ms in cursor.items()},
        )
        self.initialize_with_parquets(warm, sym, replay_squeeze_models=False)
        self._replay_closed_candles(events, sym)
        self._store_processed_cursor(sym, latest_close)
        self._evaluate_all_models_initial(sym)
        return len(events)

    async def _fill_live_gap(self, sym: str, tf: str, missing_from_ms: int, until_open_ms: int) -> None:
        """Evaluate candles skipped while the kline stream was disconnected."""
        try:
            import asyncio
            from binance_ws import fetch_binance_klines_rest

            bars = await asyncio.to_thread(
                fetch_binance_klines_rest,
                sym,
                tf,
                MAX_LIVE_GAP_BARS,
                missing_from_ms,
            )
        except Exception as exc:
            logger.warning(f"[GAP] Could not fetch missing {sym} {tf} candles: {exc}")
            return
        missed = [
            bar for bar in bars or []
            if missing_from_ms <= int(bar["timestamp"]) < until_open_ms
        ]
        if not missed:
            return
        logger.warning(f"[GAP] Replaying {len(missed)} missed {sym} {tf} candles before live evaluation")
        self._replay_closed_candles(
            [(_candle_close_ms(int(bar["timestamp"]), tf), tf, bar) for bar in missed],
            sym,
        )

    def _update_macro_indicators(self, symbol: str = "BTCUSDT"):
        """Update Weekly MA55, 4H SMA111, and 1H EMA50 dynamically from rolling buffers."""
        sym = symbol.upper()
        buffers = self.get_candle_buffers(sym)
        macro = self.get_macro_state(sym)
        try:
            # 1. Weekly MA55
            if "1w" in buffers and not buffers["1w"].empty:
                df_w = buffers["1w"]
                if "MA55" in df_w.columns and not pd.isna(df_w["MA55"].iloc[-1]):
                    macro["weekly_ma55"] = float(df_w["MA55"].iloc[-1])
                else:
                    macro["weekly_ma55"] = float(df_w["close"].rolling(55).mean().iloc[-1])
                macro["weekly_close"] = float(df_w["close"].iloc[-1])
                # Regime decisions are made from the latest completed candle.
                # The live ticker is telemetry only and must not change the
                # regime while the weekly candle is still forming.
                macro["is_weekly_bullish"] = macro["weekly_close"] >= macro["weekly_ma55"]

            # 2. 4H SMA111
            if "4h" in buffers and not buffers["4h"].empty:
                df_4h = buffers["4h"]
                if "MA111" in df_4h.columns and not pd.isna(df_4h["MA111"].iloc[-1]):
                    macro["sma111_4h"] = float(df_4h["MA111"].iloc[-1])
                else:
                    macro["sma111_4h"] = float(df_4h["close"].rolling(111).mean().iloc[-1])
                macro["close_4h"] = float(df_4h["close"].iloc[-1])
                macro["is_4h_bullish"] = macro["close_4h"] >= macro["sma111_4h"]

            # 3. 1H EMA50
            if "1h" in buffers and not buffers["1h"].empty:
                df_1h = buffers["1h"]
                macro["ema50_1h"] = float(df_1h["close"].ewm(span=50, adjust=False).mean().iloc[-1])
                macro["close_1h"] = float(df_1h["close"].iloc[-1])
                macro["is_1h_bullish"] = macro["close_1h"] >= macro["ema50_1h"]

            # 4. Daily trend state (Aurelis strong-bull mode): latest closed daily candle.
            if "1d" in buffers and not buffers["1d"].empty:
                d_close = buffers["1d"]["close"].astype(float).to_numpy()
                macro["close_1d"] = float(d_close[-1])
                macro["sma50_1d"] = float(d_close[-50:].mean()) if len(d_close) >= 50 else None
                macro["sma200_1d"] = float(d_close[-200:].mean()) if len(d_close) >= 200 else None
                macro["mom90_1d"] = float(d_close[-1] / d_close[-91] - 1.0) if len(d_close) >= 91 and d_close[-91] > 0 else None
                macro["mom30_1d"] = float(d_close[-1] / d_close[-31] - 1.0) if len(d_close) >= 31 and d_close[-31] > 0 else None
                if len(d_close) >= 31 and (d_close[-31:] > 0).all():
                    log_r = np.diff(np.log(d_close[-31:]))
                    macro["vol30_1d"] = float(np.std(log_r, ddof=1) * np.sqrt(365.0))
                else:
                    macro["vol30_1d"] = None

            # Macro regime summary
            ma55 = macro["weekly_ma55"]
            diff_pct = ((macro["weekly_close"] - ma55) / ma55) * 100.0 if ma55 > 0 else 0.0
            macro["distance_weekly_ma55_pct"] = round(diff_pct, 2)
            if macro["is_weekly_bullish"]:
                macro["regime_description"] = f"BULLISH EXPANSION (+{diff_pct:.1f}% vs Weekly MA55)"
            else:
                macro["regime_description"] = f"MACRO DISCOUNT ({diff_pct:.1f}% vs Weekly MA55)"

        except Exception as ex:
            logger.warning(f"Error calculating macro indicators for {sym}: {ex}")

    def _persist_flat_strategy(self, model: StrategyModel, project_root: str):
        """Remove live-only state from the runtime overlay for a flat strategy."""
        runtime_path = bootstrap_runtime_catalog(getattr(model, "symbol", "BTCUSDT"), project_root)
        with locked_json_catalog(runtime_path) as strategies:
            strat = next((item for item in strategies if item.get("id") == model.strat_id), None)
            if not strat:
                return

            strat["has_active_signal"] = False
            strat["active_ticket"] = None
            strat["markers"] = deduplicate_markers([
                marker for marker in strat.get("markers", [])
                if not (
                    marker.get("isActive") is True
                    or marker.get("isBreakeven") is True
                    or str(marker.get("status", "")).upper() == "OPEN"
                    or str(marker.get("text", "")).strip().upper().startswith("ACTIVE")
                )
            ])

    def sync_active_positions(self, symbol: str = "BTCUSDT"):
        """
        Restores active OPEN positions from the effective runtime catalog,
        ensuring RAM and the mutable runtime overlay stay in sync.
        """
        sym = symbol.upper()
        models = self.get_models(sym)
        backend_dir = os.path.dirname(os.path.abspath(__file__))
        project_root = os.path.dirname(backend_dir)
        runtime_path = bootstrap_runtime_catalog(sym, project_root)
        data_path = runtime_path

        disk_catalog = {}
        if os.path.exists(data_path):
            try:
                with open(data_path, "r") as f:
                    disk_list = json.load(f)
                disk_catalog = {s["id"]: s for s in disk_list}
            except Exception as e:
                logger.warning(f"Could not load {data_path} for active positions sync: {e}")

        for strat_id, model in models.items():
            strat_data = disk_catalog.get(strat_id, {})
            trades = strat_data.get("trades", [])
            persisted_closed = next(
                (trade for trade in reversed(trades) if str(trade.get("status", "")).upper() in {"CLOSED", "EXITED", "FLAT"}),
                None,
            )
            model.last_closed_trade = dict(persisted_closed) if persisted_closed else None
            last_trade = trades[-1] if trades else None
            is_open_trade = is_open_trade_record(last_trade)

            if is_open_trade:
                entry_p = float(last_trade.get("entry_price", 0.0))
                entry_time = str(last_trade.get("entry_time", ""))
                curr_sl = float(last_trade.get("stop_loss", 0.0))
                target_tp = float(last_trade.get("take_profit", 0.0))
                be_active = bool(last_trade.get("be_activated", False))
                partial_taken = bool(last_trade.get("partial_taken", False))
                partial_exit_price = float(last_trade.get("partial_exit_price", 0.0) or 0.0)
                model.position_size = float(
                    last_trade.get("position_size")
                    or (strat_data.get("active_ticket") or {}).get("position_size")
                    or 1.0
                )

                model.trade_mode = str(
                    last_trade.get("trade_mode")
                    or (strat_data.get("active_ticket") or {}).get("trade_mode")
                    or "normal"
                )
                model.direction = str(last_trade.get("side") or model.direction).upper()
                model.position_status = "OPEN"
                model.entry_price = entry_p
                model.entry_time = entry_time
                model.peak_price = entry_p
                model.trough_price = entry_p
                model.current_sl = curr_sl
                model.target_tp = target_tp
                model.be_active = be_active
                model.partial_taken = partial_taken
                model.partial_exit_price = partial_exit_price
                model.active_ticket = strat_data.get("active_ticket")

                trail_cfg = float(model.config.get("trail_pct", 0.0) or 0.0)
                if trail_cfg > 0 and curr_sl > 0:
                    # Rebuild the trailing anchor from the persisted stop (never looser than entry).
                    model.trail_extreme = (
                        min(entry_p, curr_sl / (1.0 + trail_cfg)) if model.direction == "SHORT"
                        else max(entry_p, curr_sl / (1.0 - trail_cfg))
                    )
                else:
                    model.trail_extreme = entry_p
                sl_pct = model.config.get("sl_pct", 0.0)
                sl_pct, restored_be_pct = self._protection(model, sl_pct, model.config.get("be_pct", 0.0))
                normalized_sl = round(
                    entry_p * (1.0 - sl_pct if model.direction == "LONG" else 1.0 + sl_pct),
                    2,
                ) if sl_pct > 0 else 0.0
                partial_tp_cfg = float(model.config.get("partial_tp", 0.0) or 0.0)

                # Scalp-Runner's BE is coupled to its partial TP. Older
                # records may contain a generic BE without the 30% harvest.
                if partial_tp_cfg > 0 and not partial_taken:
                    model.be_active = False
                    model.current_sl = normalized_sl
                # Strategies without a breakeven rule must always restore the
                # configured hard stop. Older records may contain a stop from
                # a previous generic BE implementation.
                elif restored_be_pct <= 0:
                    model.be_active = False
                    model.current_sl = normalized_sl
                    if model.active_ticket:
                        model.active_ticket["stop_loss"] = model.current_sl
                        model.active_ticket["be_active"] = False
                        model.active_ticket["breakeven_trigger"] = None
                        model.active_ticket["breakeven_trigger_pct"] = 0.0
                if model.active_ticket:
                    model.active_ticket["stop_loss"] = model.current_sl
                    model.active_ticket["be_active"] = model.be_active
                    model.active_ticket["partial_taken"] = model.partial_taken
                    if partial_tp_cfg > 0:
                        model.active_ticket["partial_take_profit"] = round(
                            entry_p * (1.0 + partial_tp_cfg if model.direction == "LONG" else 1.0 - partial_tp_cfg),
                            2,
                        )
                        model.active_ticket["partial_position_pct"] = round(
                            float(model.config.get("partial_weight", 0.0) or 0.0) * 100.0,
                            2,
                        )
                
                # Restore only the markers that belong to the current open trade.
                # Older inactive OPEN records must not be revived after a restart.
                trade_no = last_trade.get("trade_no")
                markers = strat_data.get("markers", [])
                active_markers = []
                for marker in markers:
                    marker_trade_no = marker.get("tradeNo")
                    try:
                        matches_current_stop = abs(float(marker.get("exitPrice")) - curr_sl) < 0.01
                    except (TypeError, ValueError):
                        matches_current_stop = False
                    is_current_entry = (
                        marker.get("isActive") is True
                        or (marker.get("isActive") is None and marker.get("status") == "OPEN")
                    ) and (marker_trade_no in [None, trade_no])
                    is_current_breakeven = marker.get("isBreakeven") is True and (
                        marker_trade_no == trade_no
                        or (
                            marker_trade_no is None
                            and matches_current_stop
                        )
                    )
                    if is_current_entry or is_current_breakeven:
                        normalized = dict(marker)
                        normalized["tradeNo"] = trade_no
                        active_markers.append(normalized)
                # A live trade has exactly one entry marker and, when
                # protected, one breakeven marker. Older runtime persistence
                # could append a marker on every tick, producing a stack of
                # fake BUY/SELL points for the same still-open trade.
                matching_entries = [
                    marker for marker in active_markers
                    if not marker.get("isBreakeven")
                    and _marker_price_matches(marker, "entryPrice", entry_p)
                ]
                matching_breakevens = [
                    marker for marker in active_markers
                    if marker.get("isBreakeven") is True
                    and _marker_price_matches(marker, "exitPrice", curr_sl)
                ]

                try:
                    canonical_entry_time = int(pd.to_datetime(str(entry_time).replace(" UTC", ""), utc=True).timestamp())
                except Exception:
                    canonical_entry_time = int(time.time())

                if matching_entries:
                    selected_entry = min(
                        matching_entries,
                        key=lambda marker: abs(
                            int(_marker_timestamp_seconds(marker.get("time")) or canonical_entry_time)
                            - canonical_entry_time
                        ),
                    )
                else:
                    selected_entry = {
                        "time": canonical_entry_time,
                        "position": "belowBar" if model.direction == "LONG" else "aboveBar",
                        "color": "#30D158" if model.direction == "LONG" else "#FF453A",
                        "shape": "arrowUp" if model.direction == "LONG" else "arrowDown",
                        "text": f"ACTIVE {model.direction} @ ${entry_p:,.2f}",
                        "size": 3,
                        "entryPrice": entry_p,
                        "side": model.direction,
                        "status": "OPEN",
                        "isActive": True,
                        "tradeNo": trade_no,
                    }
                selected_entry = dict(selected_entry)
                selected_entry.update({
                    "time": canonical_entry_time,
                    "position": "belowBar" if model.direction == "LONG" else "aboveBar",
                    "color": "#30D158" if model.direction == "LONG" else "#FF453A",
                    "shape": "arrowUp" if model.direction == "LONG" else "arrowDown",
                    "text": f"ACTIVE {model.direction} @ ${entry_p:,.2f}",
                    "size": 3,
                    "entryPrice": entry_p,
                    "side": model.direction,
                    "status": "OPEN",
                    "isActive": True,
                    "eventType": "entry",
                    "tradeNo": trade_no,
                })

                selected_markers = [selected_entry]
                if model.be_active:
                    selected_be = min(
                        matching_breakevens,
                        key=lambda marker: abs(
                            int(_marker_timestamp_seconds(marker.get("time")) or canonical_entry_time)
                            - canonical_entry_time
                        ),
                    ) if matching_breakevens else {}
                    selected_be = dict(selected_be)
                    tf_sec = {"30m": 1800, "1h": 3600, "4h": 14400, "1w": 604800}.get(model.timeframe, 3600)
                    selected_be.update({
                        "time": canonical_entry_time + tf_sec,
                        "position": "aboveBar" if model.direction == "LONG" else "belowBar",
                        "color": "#FF9F0A",
                        "shape": "circle",
                        "text": f"BE LOCKED @ ${curr_sl:,.2f} (+0.2%)",
                        "size": 2,
                        "exitPrice": curr_sl,
                        "isBreakeven": True,
                        "eventType": "breakeven",
                        "tradeNo": trade_no,
                        "isActive": False,
                    })
                    selected_markers.append(selected_be)
                model.active_markers = deduplicate_markers(selected_markers)
                # Persist the canonical lifecycle on every restore, not only
                # when stop-loss protection changed. This removes legacy
                # duplicate live/BE markers even when protection is already
                # numerically correct.
                try:
                    self._persist_opened_trade(model, model.active_ticket or {})
                except Exception as exc:
                    logger.error(f"Error normalizing persisted lifecycle for {model.strat_id}: {exc}")
                logger.info(f"🚀 [STATE SYNC] Restored active {model.direction} trade for [{sym}] {model.name}: Entry at {entry_time} (SL: {model.current_sl}, BE: {model.be_active})")
            else:
                model.position_status = "FLAT"
                model.entry_price = 0.0
                model.partial_taken = False
                model.partial_exit_price = 0.0
                model.active_ticket = None
                model.active_markers = []
                try:
                    self._persist_flat_strategy(model, project_root)
                except Exception as exc:
                    logger.error(f"Error cleaning flat lifecycle for {model.strat_id}: {exc}")

    def _restore_weekly_macro_position(self, symbol: str = "BTCUSDT"):
        """Restore the current MA55 regime from completed weekly candles."""
        models = self.get_models(symbol)
        model = models.get("pure-macro-weekly-ma55")
        buffers = self.get_candle_buffers(symbol)
        if not model or "1w" not in buffers or buffers["1w"].empty:
            return

        df = buffers["1w"]
        ma55 = df["MA55"] if "MA55" in df else df["close"].rolling(55).mean()
        valid = df.loc[ma55.notna()].copy()
        if valid.empty:
            return

        valid["ma55"] = ma55.loc[valid.index]
        sides = np.where(valid["close"] >= valid["ma55"], "LONG", "SHORT")
        change_points = np.flatnonzero(np.r_[True, sides[1:] != sides[:-1]])
        entry_idx = int(change_points[-1])
        entry_row = valid.iloc[entry_idx]
        desired_side = str(sides[-1])
        entry_time = str(entry_row.get("datetime") or datetime.fromtimestamp(int(entry_row["time"]), tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S"))

        if model.config.get("mode") == "long_only" and desired_side == "SHORT":
            # Long-only regime model: stay in cash below the weekly MA55.
            if model.position_status == "OPEN":
                self._close_position(
                    model,
                    float(entry_row["close"]),
                    "Weekly_MA55_Regime_Flip",
                    exit_time=entry_time,
                )
            return

        is_same_position = (
            model.position_status == "OPEN"
            and model.direction == desired_side
            and abs(model.entry_price - float(entry_row["close"])) < 0.01
        )
        active_ticket = model.active_ticket if isinstance(model.active_ticket, dict) else {}
        try:
            ticket_entry_price = float(active_ticket.get("entry_price", 0.0))
        except (TypeError, ValueError):
            ticket_entry_price = 0.0
        expected_action = "BUY" if desired_side == "LONG" else "SELL"
        ticket_matches_position = (
            str(active_ticket.get("direction", "")).upper() == desired_side
            and str(active_ticket.get("action", "")).upper() == expected_action
            and abs(ticket_entry_price - float(entry_row["close"])) < 0.01
        )
        if is_same_position and ticket_matches_position:
            return

        # A restart can discover that the persisted open trade belongs to the
        # previous weekly regime. Close that authoritative record before
        # opening the current regime; otherwise _persist_opened_trade reuses
        # the old OPEN row and leaves the ledger side/entry out of sync with
        # the new active ticket.
        if model.position_status == "OPEN":
            recovery_reason = (
                "Weekly_MA55_Regime_Flip"
                if model.direction != desired_side
                else "Weekly_MA55_Regime_Reconcile"
            )
            self._close_position(
                model,
                float(entry_row["close"]),
                recovery_reason,
                exit_time=entry_time,
            )

        model.direction = desired_side
        model.current_sl = 0.0
        model.target_tp = 0.0
        model.be_active = False
        self._open_position(model, float(entry_row["close"]), entry_time)

    def _sync_pippo_new_gen(self, model: StrategyModel, symbol: str = "BTCUSDT"):
        """Replays Novera MA squeeze & multi-timeframe rules across recent bars."""
        sym = symbol.upper()
        buffers = self.get_candle_buffers(sym)
        try:
            if "30m" not in buffers or buffers["30m"].empty:
                return

            d30 = buffers["30m"].copy()
            if len(d30) < 50:
                return

            d1h = buffers.get("1h", pd.DataFrame()).copy()
            d4h = buffers.get("4h", pd.DataFrame()).copy()

            if not d1h.empty:
                d1h["ma25"] = d1h["close"].rolling(25).mean()
                d1h["ma50"] = d1h["close"].rolling(50).mean()
                d1h["d25h"] = (d1h["close"] - d1h["ma25"]) / d1h["ma25"] * 100
                d1h["d50h"] = (d1h["close"] - d1h["ma50"]) / d1h["ma50"] * 100
                d1h["ts"] = d1h["timestamp"] + 3600000 if "timestamp" in d1h else d1h["time"] * 1000 + 3600000

            if not d4h.empty:
                d4h["ma111"] = d4h["close"].rolling(111).mean()
                d4h["ts4"] = d4h["timestamp"] + 4 * 3600 * 1000 if "timestamp" in d4h else d4h["time"] * 1000 + 4 * 3600 * 1000

            d30["ma25"] = d30["close"].rolling(25).mean()
            d30["ma50"] = d30["close"].rolling(50).mean()
            d30["d25"] = (d30["close"] - d30["ma25"]) / d30["ma25"] * 100
            d30["d50"] = (d30["close"] - d30["ma50"]) / d30["ma50"] * 100
            d30["spread"] = (d30["ma25"] - d30["ma50"]) / d30["ma50"] * 100
            tr = np.maximum(d30["high"] - d30["low"], np.maximum((d30["high"] - d30["close"].shift()).abs(), (d30["low"] - d30["close"].shift()).abs()))
            d30["atr"] = tr.rolling(14).mean() / d30["close"] * 100

            df = d30
            if not d1h.empty and "ts" in d1h:
                df = pd.merge_asof(df, d1h[["ts", "close", "ma25", "ma50", "d25h", "d50h"]].rename(columns={"close": "c1h", "ma25": "m25h", "ma50": "m50h"}), left_on="timestamp" if "timestamp" in df else "time", right_on="ts" if "timestamp" in df else "time", direction="backward")
            if not d4h.empty and "ts4" in d4h:
                df = pd.merge_asof(df, d4h[["ts4", "close", "ma111"]].rename(columns={"close": "c4h", "ma111": "ma111_4h"}), left_on="timestamp" if "timestamp" in df else "time", right_on="ts4" if "timestamp" in df else "time", direction="backward")

            in_pos = False
            ep = 0.0
            entry_time = ""
            replayed_closed = []

            for i in range(len(df)):
                c = float(df["close"].iloc[i])
                h = float(df["high"].iloc[i])
                l = float(df["low"].iloc[i])
                cur_dt = str(df["datetime"].iloc[i]) if "datetime" in df else datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

                if in_pos:
                    slp = ep * 0.98
                    tpp = ep * 1.20
                    m25 = float(df["ma25"].iloc[i]) if not pd.isna(df["ma25"].iloc[i]) else c
                    m50 = float(df["ma50"].iloc[i]) if not pd.isna(df["ma50"].iloc[i]) else c
                    fc = (c < m25) and (c < m50) and ((m25 - c) / m25 >= 0.005) and ((m50 - c) / m50 >= 0.005)

                    hit_sl = l <= slp
                    hit_tp = h >= tpp

                    if hit_sl or hit_tp or fc:
                        xp = slp if hit_sl else (tpp if hit_tp else c)
                        rs = "Stop Loss (-2%)" if hit_sl else ("Take Profit (+20%)" if hit_tp else "Force Close MA (-0.5%)")
                        raw_ret = (xp - ep) / ep
                        net_ret = (raw_ret - 0.0018) * 100.0
                        replayed_closed.append({
                            "symbol": "ETH/USDT" if sym == "ETHUSDT" else "BTC/USDT",
                            "asset": sym,
                            "side": "LONG",
                            "type": "LONG",
                            "entry_time": entry_time,
                            "exit_time": cur_dt,
                            "entry_price": ep,
                            "exit_price": xp,
                            "gross_return_pct": round(raw_ret * 100.0, 2),
                            "net_return_pct": round(net_ret, 2),
                            "exit_reason": rs,
                            "be_activated": False,
                            "status": "CLOSED"
                        })
                        in_pos = False

                if not in_pos:
                    m25 = float(df["ma25"].iloc[i]) if not pd.isna(df["ma25"].iloc[i]) else c
                    m50 = float(df["ma50"].iloc[i]) if not pd.isna(df["ma50"].iloc[i]) else c
                    c1h = float(df["c1h"].iloc[i]) if "c1h" in df and not pd.isna(df["c1h"].iloc[i]) else c
                    m25h = float(df["m25h"].iloc[i]) if "m25h" in df and not pd.isna(df["m25h"].iloc[i]) else m25
                    m50h = float(df["m50h"].iloc[i]) if "m50h" in df and not pd.isna(df["m50h"].iloc[i]) else m50
                    c4h = float(df["c4h"].iloc[i]) if "c4h" in df and not pd.isna(df["c4h"].iloc[i]) else c
                    m111_4h = float(df["ma111_4h"].iloc[i]) if "ma111_4h" in df and not pd.isna(df["ma111_4h"].iloc[i]) else (m25 * 0.95)

                    a1h = (c1h > m25h) and (c1h > m50h) and ((c1h - m25h) / m25h < 0.015) and ((c1h - m50h) / m50h < 0.015)
                    a4h = (c4h > m111_4h) if model.strat_id == "pippo-30m-new-gen" else True
                    a30 = (c > m25) and (c > m50) and ((c - m25) / m25 < 0.008) and ((c - m50) / m50 < 0.008)
                    sp = abs(m25 - m50) / m50 < 0.0015 if m50 > 0 else False
                    atr_val = float(df["atr"].iloc[i]) if "atr" in df and not pd.isna(df["atr"].iloc[i]) else 0.5
                    at = atr_val <= 1.0

                    if a1h and a4h and a30 and sp and at:
                        in_pos = True
                        ep = c
                        entry_time = cur_dt

            replayed_persisted = self._persist_replayed_closed_trades(model, replayed_closed, sym)
            model.synced_recent_trades = replayed_persisted or replayed_closed
            if replayed_persisted:
                model.last_closed_trade = replayed_persisted[-1]
            elif replayed_closed:
                model.last_closed_trade = replayed_closed[-1]
            if in_pos:
                model.position_status = "OPEN"
                model.entry_price = ep
                model.entry_time = entry_time
                model.peak_price = ep
                model.trough_price = ep
                model.current_sl = round(ep * 0.98, 2)
                model.target_tp = round(ep * 1.20, 2)
                model.be_active = False
                self._open_position(model, ep, entry_time)
                model.current_sl = round(ep * 0.98, 2)
                model.target_tp = round(ep * 1.20, 2)
                if model.active_ticket:
                    model.active_ticket["stop_loss"] = model.current_sl
                    model.active_ticket["take_profit"] = model.target_tp
                logger.info(f"🚀 [STATE SYNC] Restored active {model.direction} trade for [{sym}] {model.name}: Entry ${ep:,.2f} at {entry_time} (SL: ${model.current_sl:,.2f}, TP: ${model.target_tp:,.2f})")
            else:
                model.position_status = "FLAT"
                model.entry_price = 0.0
                model.active_ticket = None
                model.active_markers = []
        except Exception as e:
            logger.warning(f"Error syncing {model.strat_id} ({sym}): {e}", exc_info=True)

    def _evaluate_all_models_initial(self, symbol: str = "BTCUSDT"):
        """Compute swing levels and set initial telemetry for all strategies."""
        sym = symbol.upper()
        models = self.get_models(sym)
        for strat_id, model in models.items():
            self._evaluate_strategy_levels(model, sym)

    def _evaluate_strategy_levels(self, model: StrategyModel, symbol: str = "BTCUSDT"):
        """Recalculate swing triggers, structural floors, and regime alignment."""
        sym = symbol.upper()
        buffers = self.get_candle_buffers(sym)
        macro = self.get_macro_state(sym)
        tf = model.timeframe
        if tf not in buffers or buffers[tf].empty:
            return

        df = buffers[tf]
        highs = df["high"].values
        lows = df["low"].values
        closes = df["close"].values
        n = len(closes)
        if n < 50:
            return

        # SMC strategies use a major swing as a confluence anchor. The MA
        # squeeze strategies have their own filters and do not use this gate.
        model.entry_confluence_ok = True
        model.exit_confluence_ok = True

        if model.config.get("execution") == "weekly_ma55_regime":
            ma55 = float(df["MA55"].iloc[-1]) if "MA55" in df and not pd.isna(df["MA55"].iloc[-1]) else float(df["close"].rolling(55).mean().iloc[-1])
            model.next_entry_trigger = round(ma55, 2)
            model.structural_floor = round(ma55, 2)
            model.regime_ok = True
            curr_p = self.get_last_price(sym) or float(closes[-1])
            model.distance_to_trigger_pct = round(((curr_p - ma55) / ma55) * 100.0, 2) if ma55 > 0 else 0.0
            return

        if model.strat_id in ["pippo-30m-new-gen", "pippo-30m-grd"]:
            ma25_30 = float(df["MA25"].iloc[-1]) if ("MA25" in df and not pd.isna(df["MA25"].iloc[-1])) else float(df["close"].rolling(25).mean().iloc[-1])
            ma50_30 = float(df["MA50"].iloc[-1]) if ("MA50" in df and not pd.isna(df["MA50"].iloc[-1])) else float(df["close"].rolling(50).mean().iloc[-1])

            reg_1h_ok = False
            if "1h" in buffers and not buffers["1h"].empty:
                df1h = buffers["1h"]
                c1h = float(df1h["close"].iloc[-1])
                m25h = float(df1h["MA25"].iloc[-1]) if ("MA25" in df1h and not pd.isna(df1h["MA25"].iloc[-1])) else float(df1h["close"].rolling(25).mean().iloc[-1])
                m50h = float(df1h["MA50"].iloc[-1]) if ("MA50" in df1h and not pd.isna(df1h["MA50"].iloc[-1])) else float(df1h["close"].rolling(50).mean().iloc[-1])
                regime_dist = float(model.config.get("regime_dist_1h", 0.015))
                if c1h > m25h and c1h > m50h and ((c1h - m25h) / m25h < regime_dist) and ((c1h - m50h) / m50h < regime_dist):
                    reg_1h_ok = True

            if model.strat_id == "pippo-30m-new-gen":
                reg_4h_ok = macro.get("is_4h_bullish", False)
                model.regime_ok = reg_1h_ok and reg_4h_ok
            else:
                model.regime_ok = reg_1h_ok

            curr_p = self.get_last_price(sym) if self.get_last_price(sym) > 0 else float(closes[-1])
            model.next_entry_trigger = round(max(ma25_30, ma50_30) * 1.001, 2)
            model.structural_floor = round(min(ma25_30, ma50_30) * 0.995, 2)
            dist_pct = ((model.next_entry_trigger - curr_p) / curr_p) * 100.0 if curr_p > 0 else 0.0
            model.distance_to_trigger_pct = round(dist_pct, 2)
            return

        cfg = model.config
        maj_len = cfg.get("maj_swing", 50)
        ent_len = cfg.get("ent_swing", 16)
        ex_len = cfg.get("ex_swing", 48)

        # Compute SMC swings
        top_maj, btm_maj = compute_swings_arr(highs, lows, min(maj_len, n - 1))
        top_ent, btm_ent = compute_swings_arr(highs, lows, min(ent_len, n - 1))
        top_ex, btm_ex = compute_swings_arr(highs, lows, min(ex_len, n - 1))

        last_top_maj = [t for t in top_maj if t > 0][-1] if any(top_maj > 0) else float(highs[-1])
        last_btm_maj = [b for b in btm_maj if b > 0][-1] if any(btm_maj > 0) else float(lows[-1])
        last_top_ent = [t for t in top_ent if t > 0][-1] if any(top_ent > 0) else float(highs[-1])
        last_btm_ent = [b for b in btm_ent if b > 0][-1] if any(btm_ent > 0) else float(lows[-1])
        last_top_ex = [t for t in top_ex if t > 0][-1] if any(top_ex > 0) else float(highs[-1])
        last_btm_ex = [b for b in btm_ex if b > 0][-1] if any(btm_ex > 0) else float(lows[-1])

        model.major_swing_level = round(last_top_maj if model.direction == "LONG" else last_btm_maj, 2)
        model.entry_swing_level = round(last_top_ent if model.direction == "LONG" else last_btm_ent, 2)
        model.exit_swing_level = round(last_btm_ex if model.direction == "LONG" else last_top_ex, 2)
        model.entry_confluence_ok = (
            model.major_swing_level > 0
            and model.entry_swing_level > 0
            and not np.isclose(model.major_swing_level, model.entry_swing_level)
        )
        model.exit_confluence_ok = (
            model.major_swing_level > 0
            and model.exit_swing_level > 0
            and not np.isclose(model.major_swing_level, model.exit_swing_level)
        )

        curr_p = self.get_last_price(sym) if self.get_last_price(sym) > 0 else float(closes[-1])

        # Check regime alignment
        regime_rule = cfg.get("regime", "")
        if regime_rule == "4h_sma111":
            model.regime_ok = macro["is_4h_bullish"]
        elif regime_rule == "4h_sma111_and_1h_ema50":
            model.regime_ok = macro["is_4h_bullish"] and macro["is_1h_bullish"]
            mom_min = cfg.get("mom30_min")
            if mom_min is not None:
                # Aurelis V2 / ETH: skip breakouts after a sharp 30-day fall (research/aurelis-eth-2026-12).
                mom30 = macro.get("mom30_1d")
                mom_ok = mom30 is not None and mom30 >= float(mom_min)
                model.regime_detail = [
                    {"code": "4h", "label": "4H close above SMA111", "ok": bool(macro["is_4h_bullish"])},
                    {"code": "1h", "label": "1H close above EMA50", "ok": bool(macro["is_1h_bullish"])},
                    {"code": "mom30", "label": f"30-day change above {float(mom_min) * 100:.0f}%", "ok": mom_ok},
                ]
                model.regime_ok = model.regime_ok and mom_ok
        elif regime_rule == "weekly_ma55_and_4h_sma111":
            model.regime_ok = (not macro["is_weekly_bullish"]) and (not macro["is_4h_bullish"])
        elif regime_rule == "weekly_ma55":
            model.regime_ok = not macro["is_weekly_bullish"]
        elif regime_rule == "weekly_ma55_close":
            model.regime_ok = macro["is_weekly_bullish"]
        elif regime_rule == "weekly_bear_4h_1h_quality":
            # Decided on the bar's own close (not the live ticker) so replays match.
            bar_close = float(closes[-1])
            sma200 = macro.get("sma200_1d")
            vol30 = macro.get("vol30_1d")
            max_below = float(cfg.get("max_below_d200", 0.25))
            max_vol = float(cfg.get("max_vol30", 0.70))
            detail = [
                {"code": "weekly", "label": "Weekly close below MA55", "ok": not macro["is_weekly_bullish"]},
                {"code": "4h", "label": "4H close below SMA111", "ok": not macro["is_4h_bullish"]},
                {"code": "1h", "label": "1H close below EMA50", "ok": not macro["is_1h_bullish"]},
                {"code": "d200", "label": f"Not more than {max_below * 100:.0f}% below the daily SMA200",
                 "ok": bool(sma200) and bar_close / sma200 - 1.0 > -max_below},
                {"code": "vol", "label": f"30-day volatility below {max_vol * 100:.0f}%",
                 "ok": vol30 is not None and vol30 < max_vol},
            ]
            model.regime_detail = detail
            model.regime_ok = all(d["ok"] for d in detail)
        else:
            model.regime_ok = True

        if cfg.get("entry") == "donchian":
            # Level the NEXT candle must cross: extremes of the last N closed candles.
            ent_n, ex_n = int(cfg.get("entry_hours", 48)), int(cfg.get("floor_hours", 168))
            hh = float(np.max(highs[-ent_n:])) if n >= ent_n else float(highs[-1])
            ll = float(np.min(lows[-ex_n:])) if n >= ex_n else float(lows[-1])
            model.entry_swing_level = model.major_swing_level = round(hh, 2)
            model.exit_swing_level = round(ll, 2)
            model.entry_confluence_ok = model.exit_confluence_ok = True
            model.next_entry_trigger = round(hh, 2)
            model.structural_floor = round(ll, 2)
            model.distance_to_trigger_pct = round(((hh - curr_p) / curr_p) * 100.0, 2) if curr_p > 0 else 0.0
            return

        # Determine trigger levels
        if model.direction == "LONG":
            model.next_entry_trigger = round(last_top_ent, 2)
            model.structural_floor = round(last_btm_ex, 2)
            dist_pct = ((model.next_entry_trigger - curr_p) / curr_p) * 100.0 if curr_p > 0 else 0.0
            model.distance_to_trigger_pct = round(dist_pct, 2)
        else: # SHORT
            model.next_entry_trigger = round(last_btm_ent, 2)
            model.structural_floor = round(last_top_ex, 2)
            dist_pct = ((curr_p - model.next_entry_trigger) / curr_p) * 100.0 if curr_p > 0 else 0.0
            model.distance_to_trigger_pct = round(dist_pct, 2)

    def on_ticker_tick(self, price: float, timestamp: int, symbol: str = "BTCUSDT"):
        """Update mark-to-market telemetry without executing strategy rules.

        Entries, breakeven changes, stop losses, take profits, structural exits,
        and regime flips are all evaluated by ``on_kline_closed`` only.  The
        ticker stream is intentionally limited to live PnL and UI distance
        updates so an intrabar price cannot create or close a signal.
        """
        sym = symbol.upper()
        if sym == "ETHUSDT":
            self.last_price_eth = price
        else:
            self.last_price = price

        models = self.get_models(sym)
        events = []

        for strat_id, model in models.items():
            if model.position_status == "OPEN":
                # 1. Update floating PnL
                if model.direction == "LONG":
                    flt_pnl = ((price - model.entry_price) / model.entry_price) * 100.0
                    model.peak_price = max(model.peak_price, price)
                else: # SHORT
                    flt_pnl = ((model.entry_price - price) / model.entry_price) * 100.0
                    model.trough_price = min(model.trough_price, price)

            else:
                # Update distance to trigger dynamically for flat models
                if model.next_entry_trigger > 0 and price > 0:
                    if model.direction == "LONG":
                        model.distance_to_trigger_pct = round(((model.next_entry_trigger - price) / price) * 100.0, 2)
                    else:
                        model.distance_to_trigger_pct = round(((price - model.next_entry_trigger) / price) * 100.0, 2)

        self.last_ticker_update_ms[sym] = int(timestamp)

        # Signal Radar alerts: evaluated on live prices, at most every 2 seconds.
        now = time.time()
        if self.is_initialized and now - self._radar_last_eval >= 2.0:
            self._radar_last_eval = now
            try:
                from signal_radar import build_radar

                events.extend(self.radar_tracker.update(build_radar(self), now=now))
            except Exception as exc:
                logger.debug(f"Signal radar evaluation failed: {exc}")
        return events

    def _evaluate_closed_position(
        self,
        model: StrategyModel,
        close_price: float,
        candle_time: str,
        high_price: Optional[float] = None,
        low_price: Optional[float] = None,
        open_price: Optional[float] = None,
    ) -> list[dict]:
        """Apply protection rules from candle extremes and structure from close."""
        if model.position_status != "OPEN":
            return []

        high_price = close_price if high_price is None else float(high_price)
        low_price = close_price if low_price is None else float(low_price)
        open_price = None if open_price is None else float(open_price)

        def gap_fill(level: float, adverse_if_open_below: bool) -> float:
            """A resting stop/limit level the candle opened beyond fills at the open.

            Without this the engine booked fills at prices the candle never
            traded (e.g. a breakeven stop locked on the prior close).
            """
            if open_price is None or level <= 0:
                return level
            if adverse_if_open_below and open_price < level:
                return open_price
            if not adverse_if_open_below and open_price > level:
                return open_price
            return level

        sym = getattr(model, "symbol", "BTCUSDT").upper()
        fmt_sym = "ETH/USDT" if sym == "ETHUSDT" else "BTC/USDT"
        if model.direction == "LONG":
            flt_pnl = ((close_price - model.entry_price) / model.entry_price) * 100.0
        else:
            flt_pnl = ((model.entry_price - close_price) / model.entry_price) * 100.0

        events = []
        cfg = model.config
        be_pct = cfg.get("be_pct", 0.0)
        _, be_pct = self._protection(model, 0.0, be_pct)
        partial_tp = float(cfg.get("partial_tp", 0.0) or 0.0)
        partial_weight = float(cfg.get("partial_weight", 0.0) or 0.0)
        # Snapshot protection state before any BE/partial update made by this
        # candle. Newly locked stops become effective on the next candle.
        initial_sl = model.current_sl
        be_active_before = model.be_active
        tp_pct = cfg.get("tp_pct", 0.0)
        hit_sl = (
            initial_sl > 0
            and ((model.direction == "LONG" and low_price <= initial_sl)
                 or (model.direction == "SHORT" and high_price >= initial_sl))
        )
        hit_tp = (
            tp_pct > 0
            and ((model.direction == "LONG" and high_price >= model.target_tp)
                 or (model.direction == "SHORT" and low_price <= model.target_tp))
        )

        def upsert_breakeven_marker():
            try:
                marker_time = int(pd.to_datetime(candle_time, utc=True).timestamp())
            except Exception:
                marker_time = int(time.time())
            trade_no = next(
                (
                    marker.get("tradeNo")
                    for marker in getattr(model, "active_markers", [])
                    if marker.get("tradeNo") is not None
                ),
                None,
            )
            if isinstance(model.active_ticket, dict):
                ticket_trade_no = model.active_ticket.get("trade_no")
                if ticket_trade_no is not None:
                    trade_no = ticket_trade_no
            model.active_markers = [
                marker for marker in model.active_markers
                if marker.get("isBreakeven") is not True
            ]
            model.active_markers.append(
                _canonical_breakeven_marker(model, marker_time, trade_no)
            )

        partial_hit = (
            partial_tp > 0
            and partial_weight > 0
            and not model.partial_taken
            and ((model.direction == "LONG" and high_price >= model.entry_price * (1.0 + partial_tp))
                 or (model.direction == "SHORT" and low_price <= model.entry_price * (1.0 - partial_tp)))
        )
        if partial_hit:
            model.partial_taken = True
            partial_level = round(model.entry_price * (1.0 + partial_tp if model.direction == "LONG" else 1.0 - partial_tp), 2)
            # A take-profit limit the candle opened beyond fills at the open.
            model.partial_exit_price = gap_fill(partial_level, adverse_if_open_below=(model.direction == "SHORT"))
            model.be_active = True
            model.current_sl = round(
                model.entry_price * (1.002 if model.direction == "LONG" else 0.998),
                2,
            )
            if model.active_ticket:
                model.active_ticket["stop_loss"] = model.current_sl
                model.active_ticket["be_active"] = True
                model.active_ticket["partial_taken"] = True
            upsert_breakeven_marker()
            events.append({
                "type": "PARTIAL_TAKE_PROFIT",
                "symbol": fmt_sym,
                "asset": sym,
                "strategy_id": model.strat_id,
                "strategy_name": model.name,
                "price": close_price,
                "partial_pct": round(partial_weight * 100.0, 2),
                "remaining_pct": round((1.0 - partial_weight) * 100.0, 2),
                "new_stop_loss": model.current_sl,
                "be_locked": True,
                "timestamp": candle_time,
                "candle_close": True,
            })
            try:
                self._persist_opened_trade(model, model.active_ticket or {})
            except Exception as exc:
                logger.error(f"Error persisting partial take-profit state for {model.strat_id}: {exc}")

        be_hit = (
            (model.direction == "LONG" and high_price >= model.entry_price * (1.0 + be_pct))
            or (model.direction == "SHORT" and low_price <= model.entry_price * (1.0 - be_pct))
        )
        if be_pct > 0 and not model.be_active and be_hit:
            model.be_active = True
            be_level = round(model.entry_price * (1.002 if model.direction == "LONG" else 0.998), 2)
            # Breakeven only ever tightens the stop (a trailing stop may already be tighter).
            if (model.current_sl <= 0
                    or (model.direction == "LONG" and be_level > model.current_sl)
                    or (model.direction == "SHORT" and be_level < model.current_sl)):
                model.current_sl = be_level
            if model.active_ticket:
                model.active_ticket["stop_loss"] = model.current_sl
            upsert_breakeven_marker()
            logger.info(
                f"⚡ [BREAKEVEN ACTIVATED] [{sym}] {model.name} "
                f"locked BE stop at ${model.current_sl:,.2f} on candle close"
            )
            events.append({
                "type": "BREAKEVEN_LOCKED",
                "symbol": fmt_sym,
                "asset": sym,
                "strategy_id": model.strat_id,
                "strategy_name": model.name,
                "new_stop_loss": model.current_sl,
                "price": close_price,
                "timestamp": candle_time,
                "candle_close": True,
            })
            try:
                self._persist_opened_trade(model, model.active_ticket or {})
            except Exception as exc:
                logger.error(f"Error persisting breakeven state for {model.strat_id}: {exc}")

        trail_pct = float(cfg.get("trail_pct", 0.0) or 0.0)
        if trail_pct > 0 and not (hit_sl or hit_tp):
            # Trail from the best candle close since entry; effective from the next candle.
            ext = model.trail_extreme or model.entry_price
            ext = min(ext, close_price) if model.direction == "SHORT" else max(ext, close_price)
            model.trail_extreme = ext
            level = round(ext * (1.0 + trail_pct if model.direction == "SHORT" else 1.0 - trail_pct), 2)
            if (model.current_sl <= 0
                    or (model.direction == "SHORT" and level < model.current_sl)
                    or (model.direction == "LONG" and level > model.current_sl)):
                model.current_sl = level
                if model.active_ticket:
                    model.active_ticket["stop_loss"] = model.current_sl
                    model.active_ticket["trailing_active"] = True
                try:
                    self._persist_opened_trade(model, model.active_ticket or {})
                except Exception as exc:
                    logger.error(f"Error persisting trailing stop for {model.strat_id}: {exc}")
                # Executors move the exchange-side stop on this event.
                events.append({
                    "type": "STOP_UPDATED",
                    "symbol": fmt_sym,
                    "asset": sym,
                    "strategy_id": model.strat_id,
                    "strategy_name": model.name,
                    "new_stop_loss": model.current_sl,
                    "price": close_price,
                    "timestamp": candle_time,
                    "candle_close": True,
                })

        if hit_sl or hit_tp:
            # Conservative intrabar convention: if SL and TP are both touched,
            # assume the protective stop was hit first.
            trailed = bool((model.active_ticket or {}).get("trailing_active"))
            exit_reason = (
                "Trailing_Stop" if hit_sl and trailed
                else "Fast_Breakeven" if hit_sl and be_active_before
                else "Stop_Loss" if hit_sl
                else "Take_Profit"
            )
            if hit_sl:
                # LONG stop sits below price: an open below it fills at the open.
                exit_price = gap_fill(initial_sl, adverse_if_open_below=(model.direction == "LONG"))
            else:
                exit_price = gap_fill(model.target_tp, adverse_if_open_below=(model.direction == "SHORT"))
            exit_trade = self._close_position(model, exit_price, exit_reason, exit_time=candle_time)
            events.append({
                "type": "POSITION_CLOSED",
                "symbol": fmt_sym,
                "asset": sym,
                "strategy_id": model.strat_id,
                "strategy_name": model.name,
                "trade": exit_trade,
                "candle_close": True,
            })
            events.append({
                "type": "SIGNAL_EXIT",
                "symbol": fmt_sym,
                "asset": sym,
                "strategy_id": model.strat_id,
                "strategy_name": model.name,
                "trade": exit_trade,
                "autonomous": True,
                "candle_close": True,
            })
        return events

    async def on_kline_closed(self, timeframe: str, candle: dict, binance_manager: Any, symbol: str = "BTCUSDT"):
        """
        Called on-the-fly when a candle officially finishes (is_closed == True).
        Evaluates structural entries and structural exits without human intervention.
        """
        sym = symbol.upper()
        tf = timeframe.lower()
        t_sec = candle.get("time") or (candle.get("timestamp", 0) // 1000)
        ts_ms = candle.get("timestamp") or (t_sec * 1000)
        curr_price = float(candle["close"])
        # Every event decided on this candle happened at its close, not at the
        # candle-open label used for trade/chart times. Stamp it on broadcasts.
        binance_manager = _EventStamper(
            binance_manager,
            event_time=_utc_iso(int(t_sec) + CANDLE_SECONDS.get(tf, 0)),
            timeframe=tf,
        )
        if sym == "ETHUSDT":
            self.last_price_eth = curr_price
        else:
            self.last_price = curr_price

        buffers = self.get_candle_buffers(sym)
        models = self.get_models(sym)
        fmt_sym = "ETH/USDT" if sym == "ETHUSDT" else "BTC/USDT"

        # A reconnecting kline stream does not resend candles that closed
        # while it was down. Evaluate those first so no rule is skipped.
        if (
            not getattr(self, "_catching_up", False)
            and tf in CANDLE_SECONDS
            and tf in buffers
            and not buffers[tf].empty
        ):
            expected_open_ms = _candle_close_ms(int(_frame_open_ms(buffers[tf]).iloc[-1]), tf)
            if int(ts_ms) > expected_open_ms:
                await self._fill_live_gap(sym, tf, expected_open_ms, int(ts_ms))
                buffers = self.get_candle_buffers(sym)

        new_bar = {
            "time": t_sec,
            "timestamp": ts_ms,
            "datetime": datetime.fromtimestamp(t_sec, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
            "open": float(candle["open"]),
            "high": float(candle["high"]),
            "low": float(candle["low"]),
            "close": curr_price,
            "volume": float(candle.get("volume", 0.0))
        }

        # 1. Update candle buffer safely
        if tf in buffers:
            df = buffers[tf]
            last_t = df["time"].iloc[-1] if "time" in df.columns else (df["timestamp"].iloc[-1] // 1000)
            if not df.empty and last_t == t_sec:
                for col, val in new_bar.items():
                    df.at[df.index[-1], col] = val
            else:
                buffers[tf] = pd.concat([df, pd.DataFrame([new_bar])], ignore_index=True).tail(1000).reset_index(drop=True)
        else:
            buffers[tf] = pd.DataFrame([new_bar])

        # Recompute moving averages
        for w in [8, 25, 50, 55, 111]:
            if len(buffers[tf]) >= w:
                buffers[tf][f"MA{w}"] = buffers[tf]["close"].rolling(w).mean()

        # 2. Update rolling macro indicators
        self._update_macro_indicators(sym)

        # 3. Evaluate each strategy configured for this timeframe
        for strat_id, model in models.items():
            if model.timeframe != tf:
                continue

            self._evaluate_strategy_levels(model, sym)
            close_events = self._evaluate_closed_position(
                model,
                curr_price,
                new_bar["datetime"],
                high_price=new_bar["high"],
                low_price=new_bar["low"],
                open_price=new_bar["open"],
            )
            for event in close_events:
                await binance_manager.broadcast(event)
            # A protection exit is terminal for this candle.  Do not close and
            # reopen the same strategy from the same bar.
            if any(event.get("type") == "POSITION_CLOSED" for event in close_events):
                continue

            closes = buffers[tf]["close"].values
            highs = buffers[tf]["high"].values
            lows = buffers[tf]["low"].values
            n = len(closes)
            if n < 3:
                continue

            prev_close = closes[-2]
            curr_close = closes[-1]

            if model.config.get("execution") == "weekly_ma55_regime":
                ma55 = float(buffers[tf]["MA55"].iloc[-1]) if "MA55" in buffers[tf] and not pd.isna(buffers[tf]["MA55"].iloc[-1]) else float(pd.Series(closes).rolling(55).mean().iloc[-1])
                desired_side = "LONG" if curr_close >= ma55 else "SHORT"
                long_only = model.config.get("mode") == "long_only"
                if model.position_status == "OPEN" and model.direction != desired_side:
                    exit_trade = self._close_position(model, curr_close, "Weekly_MA55_Regime_Flip", exit_time=new_bar["datetime"])
                    await binance_manager.broadcast({
                        "type": "SIGNAL_EXIT", "symbol": fmt_sym, "asset": sym,
                        "strategy_id": model.strat_id, "strategy_name": model.name,
                        "trade": exit_trade, "autonomous": True,
                        "candle_close": True, "candle_time": new_bar["datetime"],
                    })
                if model.position_status == "FLAT" and not (long_only and desired_side == "SHORT"):
                    model.direction = desired_side
                    model.current_sl = 0.0
                    model.target_tp = 0.0
                    ticket = self._open_position(model, curr_close, new_bar["datetime"])
                    await binance_manager.broadcast({
                        "type": "NEW_SIGNAL", "symbol": fmt_sym, "asset": sym,
                        "ticket": ticket, "autonomous": True,
                        "candle_close": True, "candle_time": new_bar["datetime"],
                    })
                continue

            if model.strat_id in ["pippo-30m-new-gen", "pippo-30m-grd"]:
                df_cur = buffers[tf]
                cfg = model.config
                entry_dist = float(cfg.get("entry_dist", 0.008))
                regime_dist = float(cfg.get("regime_dist_1h", 0.015))
                spread_max = float(cfg.get("spread_max", 0.0015))
                atr_max = float(cfg.get("atr_max", 0.01))
                force_close_dist = float(cfg.get("fc_dist", 0.005))
                m25_30 = float(df_cur["MA25"].iloc[-1]) if ("MA25" in df_cur and not pd.isna(df_cur["MA25"].iloc[-1])) else float(curr_close)
                m50_30 = float(df_cur["MA50"].iloc[-1]) if ("MA50" in df_cur and not pd.isna(df_cur["MA50"].iloc[-1])) else float(curr_close)

                if model.position_status == "FLAT":
                    a30 = (curr_close > m25_30) and (curr_close > m50_30) and ((curr_close - m25_30) / m25_30 < entry_dist) and ((curr_close - m50_30) / m50_30 < entry_dist)
                    sp = abs(m25_30 - m50_30) / m50_30 < spread_max if m50_30 > 0 else False
                    tr = np.maximum(df_cur["high"] - df_cur["low"], np.maximum((df_cur["high"] - df_cur["close"].shift()).abs(), (df_cur["low"] - df_cur["close"].shift()).abs()))
                    atr_val = tr.rolling(14).mean().iloc[-1] / curr_close
                    at = atr_val <= atr_max

                    if a30 and sp and at and model.regime_ok:
                        ticket = self._open_position(model, curr_close, new_bar["datetime"])
                        logger.info(f"🚀 [AUTONOMOUS SIGNAL TRIGGERED] [{sym}] {model.direction} {model.name} @ ${curr_close:,.2f}")

                        await binance_manager.broadcast({
                            "type": "NEW_SIGNAL",
                            "symbol": fmt_sym,
                            "asset": sym,
                            "ticket": ticket,
                            "autonomous": True,
                            "candle_close": True,
                            "candle_time": new_bar["datetime"],
                        })
                elif model.position_status == "OPEN":
                    fc = (curr_close < m25_30) and (curr_close < m50_30) and ((m25_30 - curr_close) / m25_30 >= force_close_dist) and ((m50_30 - curr_close) / m50_30 >= force_close_dist)
                    if fc:
                        exit_trade = self._close_position(model, curr_close, "Force_Close_MA", exit_time=new_bar["datetime"])
                        logger.info(f"⏹️ [AUTONOMOUS SIGNAL EXIT] [{sym}] {model.name} closed by Force Close MA @ ${curr_close:,.2f}")
                        await binance_manager.broadcast({
                            "type": "SIGNAL_EXIT",
                            "symbol": fmt_sym,
                            "asset": sym,
                            "strategy_id": model.strat_id,
                            "strategy_name": model.name,
                            "trade": exit_trade,
                            "autonomous": True,
                            "candle_close": True,
                            "candle_time": new_bar["datetime"],
                        })
                continue

            # A. Evaluate Entry Breakout (When FLAT)
            if model.position_status == "FLAT":
                entry_triggered = False
                trigger_level = model.next_entry_trigger

                if model.config.get("entry") == "donchian":
                    # Close crosses the 48h high (each candle against its own prior-N-candle level).
                    lvl, prev_lvl = donchian_levels(highs, int(model.config.get("entry_hours", 48)), True)
                    if lvl is not None and curr_close > lvl and prev_close <= prev_lvl and model.regime_ok:
                        entry_triggered = True
                elif model.direction == "LONG":
                    # Breakout: close crosses above entry swing top and regime is bullish
                    if curr_close > trigger_level and prev_close <= trigger_level and model.regime_ok and model.entry_confluence_ok:
                        entry_triggered = True
                elif model.direction == "SHORT":
                    # Breakdown: close crosses below entry swing bottom and regime is bearish
                    if curr_close < trigger_level and prev_close >= trigger_level and model.regime_ok and model.entry_confluence_ok:
                        entry_triggered = True

                if entry_triggered:
                    ticket = self._open_position(model, curr_close, new_bar["datetime"])
                    logger.info(f"🚀 [AUTONOMOUS SIGNAL TRIGGERED] [{sym}] {model.direction} {model.name} @ ${curr_close:,.2f}")
                    

                    # Broadcast NEW_SIGNAL automatically to all frontend WebSocket clients
                    await binance_manager.broadcast({
                        "type": "NEW_SIGNAL",
                        "symbol": fmt_sym,
                        "asset": sym,
                        "ticket": ticket,
                        "autonomous": True,
                        "candle_close": True,
                        "candle_time": new_bar["datetime"],
                    })

            # B. Evaluate Structural Exit (When OPEN)
            elif model.position_status == "OPEN":
                struct_exit = False
                floor_level = model.structural_floor
                exit_reason = "Structure_Exit"

                if getattr(model, "trade_mode", "normal") == "strong_bull":
                    # Strong-bull trades ignore the structural floor.
                    struct_exit = self._strong_bull_exit_due(model)
                    exit_reason = "Daily_SMA50_Exit"
                elif model.config.get("entry") == "donchian":
                    # Normal mode: close crosses below the 168h low.
                    fl, prev_fl = donchian_levels(lows, int(model.config.get("floor_hours", 168)), False)
                    struct_exit = fl is not None and curr_close < fl and prev_close >= prev_fl
                elif model.direction == "LONG":
                    # Long structural exit: candle close breaks below exit swing floor
                    if curr_close < floor_level and prev_close >= floor_level and model.exit_confluence_ok:
                        struct_exit = True
                elif model.direction == "SHORT":
                    # Short structural exit: candle close breaks above exit swing ceiling
                    if curr_close > floor_level and prev_close <= floor_level and model.exit_confluence_ok:
                        struct_exit = True

                if struct_exit:
                    exit_trade = self._close_position(model, curr_close, exit_reason, exit_time=new_bar["datetime"])
                    logger.info(f"⏹️ [AUTONOMOUS SIGNAL EXIT] [{sym}] {model.name} closed by {exit_reason} @ ${curr_close:,.2f}")

                    # Broadcast SIGNAL_EXIT
                    await binance_manager.broadcast({
                        "type": "SIGNAL_EXIT",
                        "symbol": fmt_sym,
                        "asset": sym,
                        "strategy_id": model.strat_id,
                        "strategy_name": model.name,
                        "trade": exit_trade,
                        "autonomous": True,
                        "candle_close": True,
                        "candle_time": new_bar["datetime"],
                    })

        closed_at_ms = int(time.time() * 1000)
        self.last_closed_candle_update_ms[sym] = closed_at_ms
        if tf in SUPPORTED_TIMEFRAMES:
            self.last_closed_candle_update_ms_by_timeframe.setdefault(
                sym,
                {timeframe: 0 for timeframe in SUPPORTED_TIMEFRAMES},
            )[tf] = closed_at_ms
        if tf in CANDLE_SECONDS and not getattr(self, "_catching_up", False):
            self._store_processed_cursor(sym, {tf: _candle_close_ms(int(ts_ms), tf)})

    def _is_strong_bull(self, model: StrategyModel) -> bool:
        """Strong-bull regime from the latest closed daily candle (models with ``strong_bull`` only, i.e. Aurelis)."""
        cfg = model.config.get("strong_bull")
        if not cfg:
            return False
        macro = self.get_macro_state(getattr(model, "symbol", "BTCUSDT"))
        close, sma200 = macro.get("close_1d"), macro.get("sma200_1d")
        lookback = int(cfg.get("mom_lookback_days", 90))
        mom = macro.get("mom90_1d") if lookback == 90 else None
        if close is None or sma200 is None or mom is None:
            return False
        return close >= sma200 and mom > float(cfg.get("mom_min", 0.20))

    @staticmethod
    def _protection(model: StrategyModel, sl_pct: float, be_pct: float):
        """Stop and breakeven for the model's current trade mode."""
        sb = model.config.get("strong_bull")
        if sb and getattr(model, "trade_mode", "normal") == "strong_bull":
            return float(sb.get("sl_pct", sl_pct)), float(sb.get("be_pct", 0.0))
        return sl_pct, be_pct

    def _strong_bull_exit_due(self, model: StrategyModel) -> bool:
        """Strong-bull trades exit when the latest daily close is below the daily SMA50."""
        if getattr(model, "trade_mode", "normal") != "strong_bull":
            return False
        macro = self.get_macro_state(getattr(model, "symbol", "BTCUSDT"))
        close, sma50 = macro.get("close_1d"), macro.get("sma50_1d")
        return close is not None and sma50 is not None and close < sma50

    def _position_size_for(self, model: StrategyModel, entry_time: Optional[str]) -> float:
        """Volatility-targeted size for strategies configured with ``vol_target``."""
        target = float(model.config.get("vol_target", 0.0) or 0.0)
        if target <= 0:
            return 1.0
        buffer_4h = self.get_candle_buffers(getattr(model, "symbol", "BTCUSDT")).get("4h")
        if buffer_4h is None or buffer_4h.empty:
            return 1.0
        as_of_ms = int(_frame_open_ms(buffer_4h).iloc[-1]) + CANDLE_SECONDS["4h"] * 1000
        try:
            label = pd.Timestamp(str(entry_time).replace(" UTC", ""), tz="UTC")
            as_of_ms = int(label.value // 1_000_000) + CANDLE_SECONDS.get(model.timeframe, 0) * 1000
        except Exception:
            pass
        return vol_target_size(buffer_4h, as_of_ms, target, int(model.config.get("vol_lookback_days", 30)))

    def _open_position(self, model: StrategyModel, entry_p: float, entry_time: Optional[str] = None) -> dict:
        """Helper to open a position and construct the official live ticket."""
        cfg = model.config
        sl_pct = cfg.get("sl_pct", 0.05)
        tp_pct = cfg.get("tp_pct", 0.75)
        be_pct = cfg.get("be_pct", 0.03)
        model.trade_mode = "strong_bull" if self._is_strong_bull(model) else "normal"
        model.trail_extreme = entry_p
        sl_pct, be_pct = self._protection(model, sl_pct, be_pct)

        model.position_status = "OPEN"
        model.entry_price = entry_p
        model.entry_time = entry_time or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        model.peak_price = entry_p
        model.trough_price = entry_p
        model.be_active = False
        model.partial_taken = False
        model.partial_exit_price = 0.0
        model.position_size = self._position_size_for(model, model.entry_time)

        model.current_sl = 0.0
        if sl_pct > 0:
            if model.direction == "LONG":
                model.current_sl = round(entry_p * (1.0 - sl_pct), 2)
            else:
                model.current_sl = round(entry_p * (1.0 + sl_pct), 2)

        model.target_tp = round(entry_p * (1.0 + tp_pct if model.direction == "LONG" else 1.0 - tp_pct), 2) if tp_pct > 0 else 0.0
        be_trigger_val = round(entry_p * (1.0 + be_pct if model.direction == "LONG" else 1.0 - be_pct), 2)

        sym = getattr(model, "symbol", "BTCUSDT")
        fmt_sym = "ETH/USDT" if sym == "ETHUSDT" else "BTC/USDT"
        curr_price = self.get_last_price(sym) or entry_p

        ticket = {
            "symbol": fmt_sym,
            "asset": sym,
            "direction": model.direction,
            "action": "BUY" if model.direction == "LONG" else "SELL",
            "strategy_name": model.name,
            "strategy_id": model.strat_id,
            "timeframe": model.timeframe,
            "confidence_pct": 92 if model.direction == "LONG" else 88,
            "confidence_blocks": 9 if model.direction == "LONG" else 8,
            "entry_price": entry_p,
            "current_price": curr_price,
            "stop_loss": model.current_sl,
            "stop_loss_pct": -round(sl_pct * 100, 1) if model.direction == "LONG" else round(sl_pct * 100, 1),
            "breakeven_trigger": be_trigger_val if be_pct > 0 else None,
            "breakeven_trigger_pct": (round(be_pct * 100, 1) if model.direction == "LONG" else -round(be_pct * 100, 1)) if be_pct > 0 else 0.0,
            "take_profit": model.target_tp,
            "take_profit_pct": round(tp_pct * 100, 1) if model.direction == "LONG" else -round(tp_pct * 100, 1),
            "risk_reward_ratio": f"{round(tp_pct / sl_pct, 2)}x" if sl_pct > 0 and tp_pct > 0 else "Regime-managed",
            "partial_take_profit": round(entry_p * (1.0 + float(cfg.get("partial_tp", 0.0)) if model.direction == "LONG" else 1.0 - float(cfg.get("partial_tp", 0.0))), 2) if cfg.get("partial_tp", 0.0) else None,
            "partial_position_pct": round(float(cfg.get("partial_weight", 0.0)) * 100.0, 2) if cfg.get("partial_weight", 0.0) else 0.0,
            "partial_taken": False,
            "timestamp": model.entry_time,
            "entry_time": model.entry_time,
            "contributing_agents": ["quant", "trader", "informan"],
            "status": "LIVE_SIGNAL",
            "execution_mode": "AUTONOMOUS_ON_THE_FLY",
            "position_size": model.position_size,
        }
        if cfg.get("strong_bull"):
            ticket["trade_mode"] = model.trade_mode
            if model.trade_mode == "strong_bull":
                ticket["exit_rule"] = "Daily close below daily SMA50"
        model.active_ticket = ticket

        # Build chart active markers
        try:
            clean_time = str(model.entry_time).replace(" UTC", "")
            e_ts = int(pd.to_datetime(clean_time).timestamp())
        except Exception:
            e_ts = int(time.time())

        markers = [
            {
                "time": e_ts,
                "position": "belowBar" if model.direction == "LONG" else "aboveBar",
                "color": "#30D158" if model.direction == "LONG" else "#FF453A",
                "shape": "arrowUp" if model.direction == "LONG" else "arrowDown",
                "text": f"ACTIVE {model.direction} @ ${entry_p:,.2f}",
                "size": 3,
                "entryPrice": entry_p,
                "side": model.direction,
                "status": "OPEN",
                "isActive": True,
                "eventType": "entry",
            }
        ]
        if getattr(model, "be_active", False):
            tf_sec = {"30m": 1800, "1h": 3600, "4h": 14400, "1w": 604800}.get(model.timeframe, 3600)
            markers.append({
                "time": e_ts + tf_sec,
                "position": "aboveBar" if model.direction == "LONG" else "belowBar",
                "color": "#FF9F0A",
                "shape": "circle",
                "text": f"BE LOCKED @ ${model.current_sl:,.2f} (+0.2%)",
                "size": 2,
                "exitPrice": model.current_sl,
                "isBreakeven": True,
                "eventType": "breakeven",
            })
        model.active_markers = markers
        model.active_ticket = ticket

        # Auto-persist to disk so disk reflects the newly opened position
        try:
            self._persist_opened_trade(model, ticket)
        except Exception as e:
            logger.error(f"Error persisting opened trade for {model.strat_id}: {e}", exc_info=True)

        return ticket

    def _close_position(
        self,
        model: StrategyModel,
        exit_p: float,
        reason: str,
        exit_time: Optional[str] = None,
    ) -> dict:
        """Helper to close a position and calculate finalized trade metrics."""
        entry_p = model.entry_price
        if model.direction == "LONG":
            remaining_ret = (exit_p - entry_p) / entry_p
        else:
            remaining_ret = (entry_p - exit_p) / entry_p

        partial_weight = float(model.config.get("partial_weight", 0.0) or 0.0)
        if model.partial_taken and partial_weight > 0 and model.partial_exit_price > 0:
            if model.direction == "LONG":
                partial_ret = (model.partial_exit_price - entry_p) / entry_p
            else:
                partial_ret = (entry_p - model.partial_exit_price) / entry_p
            gross_ret = (partial_weight * partial_ret) + ((1.0 - partial_weight) * remaining_ret)
        else:
            gross_ret = remaining_ret

        fee = 0.0009 * 2 # roundtrip commission
        # Fees are paid on the notional actually traded, so a fractional
        # position scales both the price move and the commission.
        size = float(getattr(model, "position_size", 1.0) or 1.0)
        price_ret = gross_ret
        gross_ret = size * price_ret
        net_ret = size * (price_ret - fee) * 100.0

        sym = getattr(model, "symbol", "BTCUSDT")
        fmt_sym = "ETH/USDT" if sym == "ETHUSDT" else "BTC/USDT"

        trade_record = {
            "symbol": fmt_sym,
            "asset": sym,
            "strategy_id": model.strat_id,
            "strategy_name": model.name,
            "side": model.direction,
            "action": "CLOSE_BUY" if model.direction == "LONG" else "CLOSE_SELL",
            "entry_price": entry_p,
            "exit_price": exit_p,
            "entry_time": model.entry_time,
            "exit_time": exit_time or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            # Stored at full precision so compounded metrics (total return,
            # CAGR, drawdown, equity curves) carry no rounding drift; the UI
            # formats to two decimals for display.
            "net_return_pct": round(net_ret, 8),
            "gross_return_pct": round(gross_ret * 100.0, 8),
            "reason": reason,
            "status": "CLOSED",
            "partial_taken": bool(model.partial_taken),
            "partial_exit_price": model.partial_exit_price if model.partial_taken else None,
            "partial_position_pct": round(partial_weight * 100.0, 2) if model.partial_taken else 0.0,
            "position_size": size,
            "price_return_pct": round(price_ret * 100.0, 8),
            # Captured before the reset below; persistence used to read the
            # already-cleared model flag and recorded every trade as no-BE.
            "be_activated": bool(model.be_active),
        }
        if model.config.get("strong_bull"):
            trade_record["trade_mode"] = getattr(model, "trade_mode", "normal")
        model.recent_trades.append(trade_record)
        model.last_closed_trade = dict(trade_record)
        if hasattr(model, "synced_recent_trades"):
            model.synced_recent_trades.append(trade_record)

        # Reset model state to FLAT
        model.position_status = "FLAT"
        model.entry_price = 0.0
        model.entry_time = None
        model.be_active = False
        model.partial_taken = False
        model.partial_exit_price = 0.0
        model.position_size = 1.0
        model.trade_mode = "normal"
        model.trail_extreme = 0.0
        model.current_sl = 0.0
        model.target_tp = 0.0
        model.active_ticket = None
        model.active_markers = []

        # Auto-persist to disk so disk is always 1:1 with engine RAM (Countermeasure 1)
        try:
            self._persist_closed_trade(model, trade_record)
        except Exception as e:
            logger.error(f"Error persisting closed trade for {model.strat_id}: {e}", exc_info=True)

        return trade_record

    def _persist_closed_trade(self, model: StrategyModel, trade_record: dict):
        """
        Persist a closed trade into the mutable runtime catalog overlay.

        The source-controlled strategy catalogs and frontend fallback files are
        never modified by live execution.
        """
        if model.strat_id.startswith("test-"):
            return

        backend_dir = os.path.dirname(os.path.abspath(__file__))
        project_root = os.path.dirname(backend_dir)
        sym = getattr(model, "symbol", "BTCUSDT").upper()
        is_eth = (sym == "ETHUSDT")
        runtime_path = bootstrap_runtime_catalog(sym, project_root)
        paths_to_update = [str(runtime_path)]
        updated_any = False

        for path in paths_to_update:
            try:
                with locked_json_catalog(path) as strategies:
                    strat = next((s for s in strategies if s.get("id") == model.strat_id), None)
                    if not strat:
                        continue

                    strat["has_active_signal"] = False
                    strat["active_ticket"] = None

                    trades = list(strat.get("trades", []) or [])
                    markers = list(strat.get("markers", []) or [])
                    high_water_mark = _trade_number_high_water_mark(
                        trades,
                        markers,
                        strat.get("trade_no_high_water_mark"),
                    )
                    canonical_trades, canonical_markers, _ = canonicalize_trade_ledger(trades, markers)
                    if canonical_trades != trades or canonical_markers != markers:
                        strat["trades"] = canonical_trades
                        strat["markers"] = canonical_markers
                        trades = canonical_trades
                        markers = canonical_markers
                        updated_any = True
                    if strat.get("trade_no_high_water_mark") != high_water_mark:
                        strat["trade_no_high_water_mark"] = high_water_mark
                        updated_any = True

                    exit_time_str = trade_record.get("exit_time") or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
                    if " UTC" in exit_time_str:
                        exit_time_str = exit_time_str.replace(" UTC", ":00")

                    # First recognize an already-terminal lifecycle. This makes
                    # duplicate close deliveries a no-op on identity/number.
                    matching_trade = next(
                        (
                            trade for trade in reversed(trades)
                            if _trade_matches_terminal_lifecycle(trade, trade_record)
                        ),
                        None,
                    )
                    matched_open_trade = None
                    if matching_trade is None:
                        matched_open_trade = next(
                            (
                                trade for trade in reversed(trades)
                                if _trade_matches_lifecycle(trade, trade_record)
                            ),
                            None,
                        )
                        matching_trade = matched_open_trade

                    # Positional fallback is reserved for genuinely legacy close
                    # records with no entry identity at all. A populated but
                    # mismatched identity must never close the sole open row.
                    if matching_trade is None and not _has_lifecycle_identity(trade_record):
                        open_trades = [trade for trade in trades if is_open_trade_record(trade)]
                        if len(open_trades) == 1:
                            matched_open_trade = open_trades[0]
                            matching_trade = matched_open_trade

                    trade_no = (
                        _trade_number(matching_trade.get("trade_no"))
                        if matching_trade is not None
                        else 0
                    ) or _next_trade_number(trades, markers, high_water_mark)

                    if matching_trade:
                        persisted_trade = matching_trade
                        matching_trade["trade_no"] = trade_no
                        matching_trade["status"] = "CLOSED"
                        matching_trade["is_active"] = False
                        matching_trade["exit_price"] = trade_record["exit_price"]
                        matching_trade["exit_time"] = exit_time_str
                        matching_trade["net_return_pct"] = trade_record["net_return_pct"]
                        matching_trade["gross_return_pct"] = trade_record.get("gross_return_pct", round(trade_record["net_return_pct"] + 0.18, 2))
                        matching_trade["exit_reason"] = trade_record.get("reason", "Force Close MA (-0.5%)")
                        matching_trade["partial_taken"] = trade_record.get("partial_taken", False)
                        matching_trade["partial_exit_price"] = trade_record.get("partial_exit_price")
                        matching_trade["partial_position_pct"] = trade_record.get("partial_position_pct", 0.0)
                        if "be_activated" in trade_record:
                            matching_trade["be_activated"] = bool(trade_record["be_activated"])
                        if trade_record.get("position_size", 1.0) != 1.0:
                            matching_trade["position_size"] = trade_record["position_size"]
                            matching_trade["price_return_pct"] = trade_record.get("price_return_pct")
                        if "trade_mode" in trade_record:
                            matching_trade["trade_mode"] = trade_record["trade_mode"]
                    else:
                        new_trade = {
                            "trade_no": trade_no,
                            "side": trade_record.get("side") or trade_record.get("type") or model.direction,
                            "type": trade_record.get("type") or trade_record.get("side") or model.direction,
                            "entry_time": trade_record.get("entry_time") or exit_time_str,
                            "exit_time": exit_time_str,
                            "entry_price": trade_record.get("entry_price") or trade_record["exit_price"],
                            "exit_price": trade_record["exit_price"],
                            "gross_return_pct": trade_record.get("gross_return_pct", round(trade_record["net_return_pct"] + 0.18, 2)),
                            "net_return_pct": trade_record["net_return_pct"],
                            "exit_reason": trade_record.get("reason", "Force Close MA (-0.5%)"),
                            "be_activated": bool(trade_record.get("be_activated", getattr(model, "be_active", False))),
                            "status": "CLOSED",
                            "partial_taken": trade_record.get("partial_taken", False),
                            "partial_exit_price": trade_record.get("partial_exit_price"),
                            "partial_position_pct": trade_record.get("partial_position_pct", 0.0),
                        }
                        if trade_record.get("position_size", 1.0) != 1.0:
                            new_trade["position_size"] = trade_record["position_size"]
                            new_trade["price_return_pct"] = trade_record.get("price_return_pct")
                        if "trade_mode" in trade_record:
                            new_trade["trade_mode"] = trade_record["trade_mode"]
                        trades.append(new_trade)
                        persisted_trade = new_trade

                    high_water_mark = max(high_water_mark, trade_no)
                    strat["trade_no_high_water_mark"] = high_water_mark
                    strat["trades"] = trades

                    # Markers handling: deactivate only markers belonging to
                    # the matched lifecycle. A terminal duplicate or unmatched
                    # close must never deactivate another position's live marker.
                    markers = strat.get("markers", [])
                    for marker in markers:
                        marker_trade_no = _trade_number(marker.get("tradeNo"))
                        same_trade = trade_no > 0 and marker_trade_no == trade_no
                        legacy_active_match = (
                            matched_open_trade is not None
                            and marker.get("tradeNo") in (None, "")
                            and marker.get("isActive") is True
                        )
                        if same_trade or legacy_active_match:
                            marker["isActive"] = False
                            if marker.get("status") == "OPEN":
                                marker["status"] = "CLOSED"

                    markers = _upsert_closed_trade_entry_marker(
                        markers,
                        persisted_trade,
                        fallback_side=trade_record.get("side") or trade_record.get("type") or getattr(model, "direction", None),
                    )
                    exit_marker = _closed_trade_exit_marker(
                        persisted_trade,
                        exit_time=exit_time_str,
                        exit_price=trade_record["exit_price"],
                        pnl_pct=trade_record["net_return_pct"],
                        reason=trade_record.get("reason", "Exit"),
                        fallback_side=trade_record.get("side") or trade_record.get("type") or getattr(model, "direction", None),
                    )
                    markers = _upsert_closed_trade_exit_marker(markers, exit_marker)
                    strat["markers"] = deduplicate_markers(markers)

                    updated_any = True
                    logger.info(f"💾 [AUTO-PERSIST] Updated disk strategy file: {path} for {model.strat_id}")

            except Exception as e:
                logger.error(f"Error persisting trade to {path}: {e}", exc_info=True)

        if not updated_any:
            return

        # Recalculate the symbol's catalog immediately after a close.  This
        # keeps overview/detail/yearly metrics in sync with the trade log for
        # both BTC and ETH; previously ETH was persisted but never recalculated.
        try:
            from recalculate_btc_metrics import process_strategies
            # clean_pure_macro is a one-time legacy migration that drops every
            # weekly trade numbered above 6. Running it on each live close
            # deleted the BTC weekly regime trades opened after 2025-11.
            recalc_kwargs = {"clean_pure_macro": False} if not is_eth else {
                "clean_pure_macro": False,
                "apply_btc_metadata": False,
            }
            for path in paths_to_update:
                with locked_json_catalog(path) as strategies:
                    updated = process_strategies(path, strategies=strategies, **recalc_kwargs)
                    strategies[:] = updated
            logger.info(
                f"📊 [AUTO-RECALCULATE] Harmonized {sym} metrics across disk files for {model.strat_id}"
            )
        except Exception as e:
            logger.warning(f"Could not automatically recalculate {sym} metrics: {e}")

        # Fast in-memory catalog reload in main.py without network latency
        try:
            import main as backend_main
            if not getattr(self, "_catching_up", False) and hasattr(backend_main, "reload_local_catalog"):
                backend_main.reload_local_catalog(sym)
                logger.info("🔄 [AUTO-SYNC] Fast reloaded in-memory catalog for backend API")
        except Exception:
            pass

    @staticmethod
    def _replayed_trade_identity(trade: dict) -> tuple:
        def normalized_time(value):
            return str(value or "").replace(" UTC", "")

        def normalized_price(value):
            try:
                return round(float(value), 8)
            except (TypeError, ValueError):
                return None

        return (
            normalized_time(trade.get("entry_time")),
            normalized_time(trade.get("exit_time")),
            normalized_price(trade.get("entry_price")),
            normalized_price(trade.get("exit_price")),
            str(trade.get("side") or trade.get("type") or "").upper(),
        )

    def _persist_replayed_closed_trades(
        self,
        model: StrategyModel,
        replayed_trades: list[dict],
        symbol: Optional[str] = None,
    ) -> list[dict]:
        """Persist deterministic historical closes discovered during cold-start replay.

        Live closes normally reach ``_persist_closed_trade`` through the candle event
        path. A restart, however, can rediscover a valid terminal trade from the
        canonical candles before that live event exists in the runtime overlay. Keep
        that recovery idempotent: reuse an existing trade identity and append a new
        trade number only when the exact terminal record is absent.
        """
        if model.strat_id.startswith("test-") or not replayed_trades:
            return []

        backend_dir = os.path.dirname(os.path.abspath(__file__))
        project_root = os.path.dirname(backend_dir)
        sym = (symbol or getattr(model, "symbol", "BTCUSDT")).upper()
        runtime_path = bootstrap_runtime_catalog(sym, project_root)
        changed = False

        def trade_number(value):
            try:
                return int(value)
            except (TypeError, ValueError):
                return 0

        def build_trade(replayed: dict, trade_no: int) -> dict:
            side = str(replayed.get("side") or replayed.get("type") or model.direction).upper()
            entry_price = float(replayed.get("entry_price", 0.0))
            exit_price = float(replayed.get("exit_price", entry_price))
            sl_pct = float(model.config.get("sl_pct", 0.0) or 0.0)
            tp_pct = float(model.config.get("tp_pct", 0.0) or 0.0)
            exit_reason = replayed.get("exit_reason") or replayed.get("reason") or "Replay_Close"
            return {
                "trade_no": trade_no,
                "side": side,
                "type": side,
                "entry_time": replayed.get("entry_time"),
                "exit_time": replayed.get("exit_time"),
                "entry_price": entry_price,
                "exit_price": exit_price,
                "gross_return_pct": float(replayed.get("gross_return_pct", 0.0)),
                "net_return_pct": float(replayed.get("net_return_pct", 0.0)),
                "exit_reason": exit_reason,
                "reason": exit_reason,
                "be_activated": bool(replayed.get("be_activated", False)),
                "status": "CLOSED",
                "stop_loss": round(entry_price * (1.0 - sl_pct), 2) if side == "LONG" and sl_pct else round(entry_price * (1.0 + sl_pct), 2) if sl_pct else 0.0,
                "take_profit": round(entry_price * (1.0 + tp_pct), 2) if side == "LONG" and tp_pct else round(entry_price * (1.0 - tp_pct), 2) if tp_pct else 0.0,
                "is_active": False,
                "partial_taken": bool(replayed.get("partial_taken", False)),
                "partial_exit_price": replayed.get("partial_exit_price"),
                "partial_position_pct": float(replayed.get("partial_position_pct", 0.0) or 0.0),
            }

        def marker_pair(trade: dict) -> list[dict]:
            trade_no = trade.get("trade_no")
            side = str(trade.get("side") or trade.get("type") or model.direction).upper()
            entry_price = float(trade.get("entry_price", 0.0))
            exit_price = float(trade.get("exit_price", entry_price))
            exit_reason = trade.get("exit_reason") or trade.get("reason") or "Replay_Close"
            entry_marker = {
                "time": _marker_timestamp_seconds(trade.get("entry_time")),
                "position": "belowBar" if side == "LONG" else "aboveBar",
                "color": "#30D158" if side == "LONG" else "#FF453A",
                "shape": "arrowUp" if side == "LONG" else "arrowDown",
                "text": f"ENTRY {side} @ ${entry_price:,.2f}",
                "size": 3,
                "entryPrice": entry_price,
                "side": side,
                "status": "CLOSED",
                "isActive": False,
                "eventType": "entry",
                "tradeNo": trade_no,
            }
            exit_marker = {
                "time": _marker_timestamp_seconds(trade.get("exit_time")),
                "position": "aboveBar" if side == "LONG" else "belowBar",
                "color": "#39FF88" if float(trade.get("net_return_pct", 0.0) or 0.0) > 0 else "#EF4444",
                "shape": "arrowDown" if side == "LONG" else "arrowUp",
                "text": f"EXIT {exit_reason} #{trade_no}",
                "exitPrice": exit_price,
                "pnlPct": float(trade.get("net_return_pct", 0.0) or 0.0),
                "reason": exit_reason,
                "eventType": "exit",
                "tradeNo": trade_no,
                "isActive": False,
            }
            return [entry_marker, exit_marker]

        with locked_json_catalog(runtime_path) as strategies:
            strategy = next((item for item in strategies if item.get("id") == model.strat_id), None)
            if not strategy:
                return []

            trades = list(strategy.get("trades", []) or [])
            markers = list(strategy.get("markers", []) or [])
            high_water_mark = _trade_number_high_water_mark(
                trades,
                markers,
                strategy.get("trade_no_high_water_mark"),
            )
            canonical_trades, canonical_markers, _ = canonicalize_trade_ledger(
                trades,
                markers,
            )
            if canonical_trades != trades or canonical_markers != markers:
                changed = True
            trades = canonical_trades
            markers = canonical_markers
            if strategy.get("trade_no_high_water_mark") != high_water_mark:
                strategy["trade_no_high_water_mark"] = high_water_mark
                changed = True
            by_identity = {
                self._replayed_trade_identity(trade): trade
                for trade in trades
                if str(trade.get("status", "")).upper() in {"CLOSED", "EXITED", "FLAT"}
            }
            next_trade_no = high_water_mark
            latest_existing_exit = max(
                (
                    _marker_timestamp_seconds(trade.get("exit_time")) or 0
                    for trade in trades
                    if str(trade.get("status", "")).upper() in {"CLOSED", "EXITED", "FLAT"}
                ),
                default=0,
            )
            persisted = []

            for replayed in sorted(
                replayed_trades,
                key=lambda item: _marker_timestamp_seconds(item.get("exit_time")) or 0,
            ):
                identity = self._replayed_trade_identity(replayed)
                trade = by_identity.get(identity)
                replay_exit = _marker_timestamp_seconds(replayed.get("exit_time")) or 0
                # A bounded cold-start replay can contain older valid trades that
                # are absent from the catalog for historical reasons. Do not assign
                # those stale records a new number after the current latest trade;
                # only recover an exact identity or a close newer than the ledger.
                if trade is None and latest_existing_exit and replay_exit <= latest_existing_exit:
                    continue
                if trade is None:
                    next_trade_no += 1
                    trade = build_trade(replayed, next_trade_no)
                    trades.append(trade)
                    by_identity[identity] = trade
                    latest_existing_exit = max(latest_existing_exit, replay_exit)
                    high_water_mark = max(high_water_mark, next_trade_no)
                    strategy["trade_no_high_water_mark"] = high_water_mark
                    changed = True
                else:
                    trade["status"] = "CLOSED"
                    trade["is_active"] = False
                    trade.setdefault("exit_reason", replayed.get("exit_reason") or replayed.get("reason"))
                    trade.setdefault("reason", replayed.get("exit_reason") or replayed.get("reason"))

                trade_no = trade.get("trade_no")
                existing_trade_markers = [
                    marker for marker in markers
                    if marker.get("tradeNo") == trade_no
                ]
                existing_types = {_marker_event_type(marker) for marker in existing_trade_markers}
                for marker in marker_pair(trade):
                    if marker.get("time") is None or _marker_event_type(marker) in existing_types:
                        continue
                    markers.append(marker)
                    existing_types.add(_marker_event_type(marker))
                    changed = True
                persisted.append(dict(trade))

            if changed:
                strategy["trades"] = sorted(
                    trades,
                    key=lambda trade: trade_number(trade.get("trade_no")),
                )
                strategy["markers"] = deduplicate_markers(markers)

        if changed:
            try:
                from recalculate_btc_metrics import process_strategies
                with locked_json_catalog(runtime_path) as strategies:
                    updated = process_strategies(
                        runtime_path,
                        strategies=strategies,
                        clean_pure_macro=False,
                        apply_btc_metadata=(sym == "BTCUSDT"),
                    )
                    strategies[:] = updated
            except Exception as exc:
                logger.warning("Could not recalculate %s metrics after replay persistence: %s", sym, exc)

            try:
                import main as backend_main
                if not getattr(self, "_catching_up", False) and hasattr(backend_main, "reload_local_catalog"):
                    backend_main.reload_local_catalog(sym)
            except Exception:
                pass

        latest_catalog = {}
        try:
            with open(runtime_path, "r") as handle:
                catalog = json.load(handle)
            strategy = next((item for item in catalog if item.get("id") == model.strat_id), None)
            if strategy:
                latest_catalog = {
                    self._replayed_trade_identity(trade): dict(trade)
                    for trade in strategy.get("trades", [])
                    if str(trade.get("status", "")).upper() in {"CLOSED", "EXITED", "FLAT"}
                }
        except (OSError, TypeError, ValueError):
            pass

        persisted = [
            latest_catalog.get(self._replayed_trade_identity(trade), trade)
            for trade in persisted
        ]
        if persisted:
            model.last_closed_trade = dict(persisted[-1])
        model.recent_trades = [dict(trade) for trade in persisted]
        return persisted

    def _persist_opened_trade(self, model: StrategyModel, ticket: dict):
        """Persist an open trade into the mutable runtime catalog overlay."""
        if model.strat_id.startswith("test-"):
            return

        backend_dir = os.path.dirname(os.path.abspath(__file__))
        project_root = os.path.dirname(backend_dir)
        sym = getattr(model, "symbol", "BTCUSDT").upper()
        runtime_path = bootstrap_runtime_catalog(sym, project_root)
        paths_to_update = [str(runtime_path)]
        updated_any = False

        for path in paths_to_update:
            try:
                with locked_json_catalog(path) as strategies:
                    strat = next((s for s in strategies if s.get("id") == model.strat_id), None)
                    if not strat:
                        continue

                    trades = list(strat.get("trades", []) or [])
                    markers = list(strat.get("markers", []) or [])
                    high_water_mark = _trade_number_high_water_mark(
                        trades,
                        markers,
                        strat.get("trade_no_high_water_mark"),
                    )
                    canonical_trades, canonical_markers, _ = canonicalize_trade_ledger(trades, markers)
                    if canonical_trades != trades or canonical_markers != markers:
                        strat["trades"] = canonical_trades
                        strat["markers"] = canonical_markers
                        trades = canonical_trades
                        markers = canonical_markers
                        updated_any = True
                    if strat.get("trade_no_high_water_mark") != high_water_mark:
                        strat["trade_no_high_water_mark"] = high_water_mark
                        updated_any = True

                    # Check if a trade with this exact entry_time already exists
                    existing_entry = next((t for t in trades if t.get("entry_time") == model.entry_time), None)
                    open_trades = [trade for trade in trades if is_open_trade_record(trade)]
                    if existing_entry and not is_open_trade_record(existing_entry) and not open_trades:
                        # This trade was already closed in history; do not re-open or duplicate.
                        continue

                    strat["has_active_signal"] = True
                    strat["active_ticket"] = ticket

                    active_trade = existing_entry if is_open_trade_record(existing_entry or {}) else None
                    if active_trade is None and open_trades:
                        active_trade = open_trades[-1]
                    if active_trade is None:
                        trade_no = _next_trade_number(trades, markers, high_water_mark)
                        open_trade = {
                            "trade_no": trade_no,
                            "side": model.direction,
                            "type": model.direction,
                            "entry_time": model.entry_time,
                            "exit_time": "RUNNING",
                            "entry_price": model.entry_price,
                            "exit_price": model.entry_price,
                            "gross_return_pct": 0.0,
                            "net_return_pct": -0.18,
                            "exit_reason": f"Active Signal ({'BE Locked' if model.be_active else 'Trailing'})",
                            "be_activated": model.be_active,
                            "status": "OPEN",
                            "stop_loss": model.current_sl,
                            "take_profit": model.target_tp,
                            "is_active": True,
                            "partial_taken": model.partial_taken,
                            "partial_exit_price": model.partial_exit_price if model.partial_taken else None,
                            "partial_position_pct": round(float(model.config.get("partial_weight", 0.0) or 0.0) * 100.0, 2)
                        }
                        trades.append(open_trade)
                        active_trade = open_trade

                    # A strategy has one authoritative active position. Remove
                    # legacy duplicate OPEN/RUNNING ledger records before writing.
                    active_trade = next(
                        (
                            trade for trade in trades
                            if is_open_trade_record(trade)
                            and trade.get("entry_time") == model.entry_time
                            and abs(float(trade.get("entry_price", 0.0)) - float(model.entry_price)) < 0.01
                        ),
                        active_trade,
                    )
                    trades[:] = [
                        trade for trade in trades
                        if not is_open_trade_record(trade) or trade is active_trade
                    ]
                    high_water_mark = max(high_water_mark, _trade_number(active_trade.get("trade_no")))
                    strat["trade_no_high_water_mark"] = high_water_mark
                    strat["trades"] = trades
                    active_trade["status"] = "OPEN"
                    active_trade["exit_time"] = "RUNNING"
                    active_trade["is_active"] = True
                    active_trade["stop_loss"] = model.current_sl
                    active_trade["take_profit"] = model.target_tp
                    active_trade["be_activated"] = model.be_active
                    active_trade["exit_reason"] = f"Active Signal ({'BE Locked' if model.be_active else 'Trailing'})"
                    active_trade["partial_taken"] = model.partial_taken
                    active_trade["partial_exit_price"] = model.partial_exit_price if model.partial_taken else None
                    active_trade["partial_position_pct"] = round(float(model.config.get("partial_weight", 0.0) or 0.0) * 100.0, 2)
                    if getattr(model, "position_size", 1.0) != 1.0:
                        active_trade["position_size"] = model.position_size
                    if model.config.get("strong_bull"):
                        active_trade["trade_mode"] = getattr(model, "trade_mode", "normal")

                    # Add one canonical live entry and, when protected, one
                    # canonical breakeven marker. Never append runtime markers
                    # blindly: restart/tick persistence used to create duplicates.
                    if active_trade:
                        active_trade_no = active_trade.get("trade_no") if active_trade else None
                        model.active_markers = _canonical_active_markers(model, active_trade_no)
                        canonical_markers = model.active_markers
                        markers = []
                        for marker in strat.get("markers", []):
                            marker_no = marker.get("tradeNo")
                            same_trade = (
                                active_trade_no is not None
                                and marker_no is not None
                                and str(marker_no) == str(active_trade_no)
                            )
                            is_live_marker = (
                                marker.get("isActive") is True
                                or str(marker.get("status", "")).upper() == "OPEN"
                                or str(marker.get("text", "")).strip().upper().startswith("ACTIVE")
                            )
                            is_breakeven = marker.get("isBreakeven") is True
                            if same_trade or is_live_marker or is_breakeven:  # one position: older BE locks are over
                                continue
                            markers.append(marker)
                        for am in canonical_markers:
                            normalized = dict(am)
                            if active_trade:
                                normalized["tradeNo"] = active_trade.get("trade_no")
                            markers.append(normalized)
                        strat["markers"] = deduplicate_markers(markers)

                    updated_any = True
                    logger.info(f"💾 [AUTO-PERSIST] Persisted OPEN trade to {path} for {model.strat_id}")
            except Exception as e:
                logger.error(f"Error persisting open trade to {path}: {e}", exc_info=True)

        if not updated_any:
            return

        try:
            import main as backend_main
            if not getattr(self, "_catching_up", False) and hasattr(backend_main, "reload_local_catalog"):
                backend_main.reload_local_catalog(sym)
                logger.info("🔄 [AUTO-SYNC] Fast reloaded in-memory catalog for OPEN trade")
        except Exception:
            pass

    def _load_latest_persisted_closed_trades(self, symbol: str = "BTCUSDT") -> dict[str, dict]:
        """Read the latest terminal trade from the authoritative runtime overlay.

        The chart/catalog endpoints read this overlay directly. Telemetry must do
        the same so a process-local ``last_closed_trade`` cannot lag behind a
        persisted close after a worker restart or a separate writer update.
        """
        sym = symbol.upper()
        backend_dir = os.path.dirname(os.path.abspath(__file__))
        project_root = os.path.dirname(backend_dir)
        runtime_path = bootstrap_runtime_catalog(sym, project_root)
        # Parsing the ~2 MB overlay on every telemetry request took ~1 s.
        # The result only changes when the file does, so cache on its stat.
        try:
            st = os.stat(runtime_path)
            stamp = (str(runtime_path), st.st_mtime_ns, st.st_size)
        except OSError:
            stamp = None
        cache = getattr(self, "_persisted_closed_cache", {})
        if stamp is not None and cache.get(sym, (None,))[0] == stamp:
            return {k: dict(v) for k, v in cache[sym][1].items()}
        try:
            with open(runtime_path, "r") as handle:
                catalog = json.load(handle)
        except (OSError, TypeError, ValueError) as exc:
            logger.warning("Could not read persisted closed trades from %s: %s", runtime_path, exc)
            return {}

        latest_by_strategy = {}
        for strategy in catalog if isinstance(catalog, list) else []:
            strategy_id = strategy.get("id")
            if not strategy_id:
                continue
            closed_trades = [
                trade for trade in strategy.get("trades", []) or []
                if str(trade.get("status", "")).upper() in {"CLOSED", "EXITED", "FLAT"}
            ]
            if closed_trades:
                latest_by_strategy[strategy_id] = dict(
                    max(
                        closed_trades,
                        key=lambda trade: (
                            _trade_lifecycle_timestamp(trade),
                            _trade_number(trade.get("trade_no")),
                        ),
                    )
                )
        if stamp is not None:
            cache[sym] = (stamp, {k: dict(v) for k, v in latest_by_strategy.items()})
            self._persisted_closed_cache = cache
        return latest_by_strategy

    @staticmethod
    def _select_latest_closed_trade(current: Optional[dict], persisted: Optional[dict]) -> Optional[dict]:
        """Choose the newer trade record without trusting one state layer."""
        if not current:
            return dict(persisted) if persisted else None
        if not persisted:
            return dict(current)

        current_time = _trade_lifecycle_timestamp(current)
        persisted_time = _trade_lifecycle_timestamp(persisted)
        if current_time != persisted_time:
            return dict(persisted if persisted_time > current_time else current)

        current_no = _trade_number(current.get("trade_no"))
        persisted_no = _trade_number(persisted.get("trade_no"))
        return dict(persisted if persisted_no > current_no else current)

    def get_live_telemetry(self, symbol: str = "BTCUSDT") -> dict:
        """Returns the full autonomous engine status across all strategies for the symbol."""
        sym = symbol.upper()
        models = self.get_models(sym)
        persisted_closed = self._load_latest_persisted_closed_trades(sym)
        macro = self.get_macro_state(sym)
        last_p = self.get_last_price(sym)

        results = []
        for sid, m in models.items():
            latest_closed = self._select_latest_closed_trade(
                m.last_closed_trade,
                persisted_closed.get(sid),
            )
            if latest_closed:
                m.last_closed_trade = dict(latest_closed)
            flt_pnl = 0.0
            if m.position_status == "OPEN" and m.entry_price > 0:
                if m.direction == "LONG":
                    flt_pnl = ((last_p - m.entry_price) / m.entry_price) * 100.0
                else:
                    flt_pnl = ((m.entry_price - last_p) / m.entry_price) * 100.0

            results.append({
                "strategy_id": m.strat_id,
                "name": m.name,
                "timeframe": m.timeframe,
                "direction": m.direction,
                "position_status": m.position_status, # "FLAT" or "OPEN"
                "current_price": last_p,
                "entry_price": m.entry_price if m.position_status == "OPEN" else None,
                "entry_time": m.entry_time,
                "floating_pnl_pct": round(flt_pnl, 2),
                "stop_loss": m.current_sl if m.position_status == "OPEN" else None,
                "be_active": m.be_active,
                "partial_taken": m.partial_taken,
                "partial_exit_price": m.partial_exit_price if m.partial_taken else None,
                "take_profit": m.target_tp if m.position_status == "OPEN" else None,
                "next_entry_trigger": m.next_entry_trigger,
                "structural_floor": m.structural_floor,
                "major_swing_level": m.major_swing_level,
                "entry_confluence_ok": m.entry_confluence_ok,
                "exit_confluence_ok": m.exit_confluence_ok,
                "distance_to_trigger_pct": m.distance_to_trigger_pct,
                "regime_aligned": m.regime_ok,
                "recent_trades_count": len(m.recent_trades),
                "last_closed_trade": latest_closed or (
                    (m.recent_trades or m.synced_recent_trades)[-1]
                    if (m.recent_trades or m.synced_recent_trades)
                    else None
                )
            })

        return {
            "status": "AUTONOMOUS_ENGINE_LIVE",
            "symbol": sym,
            "current_price": last_p,
            "current_btc_price": self.last_price,
            "current_eth_price": self.last_price_eth,
            "engine_last_update_ms": self.last_ticker_update_ms.get(sym, 0),
            "engine_last_closed_update_ms": self.last_closed_candle_update_ms.get(sym, 0),
            "engine_last_closed_update_ms_by_timeframe": dict(
                self.last_closed_candle_update_ms_by_timeframe.get(
                    sym,
                    {timeframe: 0 for timeframe in SUPPORTED_TIMEFRAMES},
                )
            ),
            "macro_state": macro,
            "strategies": results,
            "timestamp": int(time.time() * 1000)
        }

    def get_active_or_latest_ticket(self, strategy_id: Optional[str] = None, symbol: str = "BTCUSDT") -> dict:
        """Get the active signal ticket or an intelligent watch ticket for the strategy."""
        sym = symbol.upper()
        models = self.get_models(sym)
        sid = strategy_id or "pippo-1h-enhanced"
        model = models.get(sid) or models["pippo-1h-enhanced"]
        last_p = self.get_last_price(sym)

        if model.active_ticket:
            ticket = dict(model.active_ticket)
            ticket["current_price"] = last_p
            return ticket

        curr_p = last_p
        sl_pct = model.config.get("sl_pct", 0.05)
        tp_pct = model.config.get("tp_pct", 0.75)
        be_pct = model.config.get("be_pct", 0.03)
        fmt_sym = "ETH/USDT" if sym == "ETHUSDT" else "BTC/USDT"

        return {
            "symbol": fmt_sym,
            "asset": sym,
            "direction": model.direction,
            "action": "BUY" if model.direction == "LONG" else "SELL",
            "strategy_name": model.name,
            "strategy_id": model.strat_id,
            "timeframe": model.timeframe,
            "confidence_pct": 88 if model.direction == "LONG" else 85,
            "confidence_blocks": 8,
            "entry_price": model.next_entry_trigger if model.next_entry_trigger > 0 else curr_p,
            "current_price": curr_p,
            "stop_loss": round((model.next_entry_trigger or curr_p) * (1.0 - sl_pct if model.direction == "LONG" else 1.0 + sl_pct), 2),
            "stop_loss_pct": -round(sl_pct * 100, 1) if model.direction == "LONG" else round(sl_pct * 100, 1),
            "breakeven_trigger": round((model.next_entry_trigger or curr_p) * (1.0 + be_pct if model.direction == "LONG" else 1.0 - be_pct), 2),
            "breakeven_trigger_pct": round(be_pct * 100, 1) if model.direction == "LONG" else -round(be_pct * 100, 1),
            "take_profit": round((model.next_entry_trigger or curr_p) * (1.0 + tp_pct if model.direction == "LONG" else 1.0 - tp_pct), 2),
            "take_profit_pct": round(tp_pct * 100, 1) if model.direction == "LONG" else -round(tp_pct * 100, 1),
            "risk_reward_ratio": f"{round(tp_pct / sl_pct, 2)}x" if sl_pct > 0 and tp_pct > 0 else "Regime-managed",
            "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            "contributing_agents": ["quant", "trader", "informan"],
            "status": "ACTIVE_WATCH",
            "execution_mode": "AUTONOMOUS_ON_THE_FLY",
            "trigger_distance_pct": model.distance_to_trigger_pct,
            "regime_aligned": model.regime_ok
        }

live_signal_engine = LiveSignalEngine()
