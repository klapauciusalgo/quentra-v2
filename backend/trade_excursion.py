"""Mark-to-market path of each closed trade, rebuilt from verified 30m candles.

For every trade we replay the bars the position was open on and report:

* ``mtm_dd_pct``  deepest fall of the account (trade capital = 100%) from its
  running peak while the trade was open: entry fee, partial take-profit,
  position size and the exit fee are all included, so the final point equals
  the recorded ``net_return_pct``. Peaks are taken on bar closes (and on the
  partial fill), troughs on the bar's adverse extreme (low for longs, high for
  shorts), which keeps the ordering honest without guessing intrabar paths.
* ``mae_pct``  max adverse excursion: worst price move against the entry.
* ``mfe_pct``  max favourable excursion: best price move in the trade's favour.

Conventions follow ``LiveSignalEngine``: entries fill at the close of the bar
stamped ``entry_time``; the exit fills inside (stop / take-profit) or at the
close of the bar stamped ``exit_time``. A stop exit never experienced prices
beyond the stop fill, so that bar's adverse extreme is clipped to the fill.
"""
from __future__ import annotations

from typing import Optional

import numpy as np
import pandas as pd

FEE_PER_SIDE = 0.0009
BAR_MS = 30 * 60 * 1000
TF_MS = {
    "30m": BAR_MS,
    "1h": 60 * 60 * 1000,
    "4h": 4 * 60 * 60 * 1000,
    "1d": 24 * 60 * 60 * 1000,
    "1w": 7 * 24 * 60 * 60 * 1000,
}
STOP_EXITS = {"Stop_Loss", "Fast_Breakeven"}


def _ms(value) -> Optional[int]:
    if value in (None, "", "RUNNING"):
        return None
    try:
        ts = pd.Timestamp(str(value).replace(" UTC", ""))
    except (ValueError, TypeError):
        return None
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    return int(ts.timestamp() * 1000)


def trade_excursion(trade: dict, ts: np.ndarray, high: np.ndarray, low: np.ndarray,
                    close: np.ndarray, tf_ms: int) -> Optional[dict]:
    """Excursion stats for one closed trade, or None if candles don't cover it."""
    if str(trade.get("status", "")).upper() != "CLOSED":
        return None
    entry_ms, exit_ms = _ms(trade.get("entry_time")), _ms(trade.get("exit_time"))
    entry, exit_px = float(trade.get("entry_price") or 0), float(trade.get("exit_price") or 0)
    if entry_ms is None or exit_ms is None or entry <= 0 or exit_px <= 0:
        return None
    start, end = entry_ms + tf_ms, exit_ms + tf_ms  # bars opened in [start, end)
    if len(ts) == 0 or ts[-1] + BAR_MS < end or ts[0] > start:
        return None
    i0, i1 = np.searchsorted(ts, start), np.searchsorted(ts, end)
    short = str(trade.get("side") or trade.get("type") or "LONG").upper() == "SHORT"
    sign = -1.0 if short else 1.0
    size = float(trade.get("position_size") or 1.0)
    reason = str(trade.get("exit_reason") or trade.get("reason") or "")

    def ret(px: float) -> float:
        return sign * (px - entry) / entry

    partial_px = float(trade.get("partial_exit_price") or 0) if trade.get("partial_taken") else 0.0
    pw = float(trade.get("partial_position_pct") or 0) / 100.0 if partial_px > 0 else 0.0
    realized, weight, partial_done = 0.0, 1.0, pw <= 0

    def equity(px: float) -> float:
        return 1.0 + size * (realized + weight * ret(px) - FEE_PER_SIDE)

    peak = 1.0  # capital before the trade
    worst_dd = equity(entry) / peak - 1.0  # the entry fee
    peak = max(peak, equity(entry))
    mae = mfe = 0.0
    n = i1 - i0
    for k in range(i0, i1):
        last = k == i1 - 1
        adverse, favourable = (high[k], low[k]) if short else (low[k], high[k])
        if last:
            if reason in STOP_EXITS:
                adverse = exit_px
            elif reason == "Take_Profit":
                favourable = exit_px  # prices past the target came after the fill
        mae = min(mae, ret(adverse))
        mfe = max(mfe, ret(favourable))
        worst_dd = min(worst_dd, equity(adverse) / peak - 1.0)
        if not partial_done and ((not short and high[k] >= partial_px) or (short and low[k] <= partial_px)):
            realized, weight, partial_done = pw * ret(partial_px), 1.0 - pw, True
            peak = max(peak, 1.0 + size * (realized + weight * ret(partial_px) - FEE_PER_SIDE))
        if not last:
            peak = max(peak, equity(close[k]))
    final = 1.0 + float(trade.get("net_return_pct") or 0) / 100.0
    worst_dd = min(worst_dd, final / peak - 1.0)
    if n == 0:  # exited on the bar right after entry with no full bar in between
        mae, mfe = min(0.0, ret(exit_px)), max(0.0, ret(exit_px))
    return {
        "mtm_dd_pct": round(float(worst_dd) * 100.0, 4),
        "mae_pct": round(float(mae) * 100.0, 4),
        "mfe_pct": round(float(mfe) * 100.0, 4),
        "bars": int(n),
    }


def load_candles(path: str):
    df = pd.read_parquet(path, columns=["timestamp", "high", "low", "close"])
    df = df.sort_values("timestamp").drop_duplicates("timestamp")
    return (df["timestamp"].to_numpy(np.int64), df["high"].to_numpy(float),
            df["low"].to_numpy(float), df["close"].to_numpy(float))


def strategy_excursions(trades: list, timeframe: str, candles) -> dict:
    """{trade_no: stats} for every closed trade the candles cover."""
    tf_ms = TF_MS.get(str(timeframe or "30m").lower(), BAR_MS)
    ts, high, low, close = candles
    out = {}
    for t in trades or []:
        stats = trade_excursion(t, ts, high, low, close, tf_ms)
        if stats is not None and t.get("trade_no") is not None:
            out[str(t["trade_no"])] = stats
    return out
