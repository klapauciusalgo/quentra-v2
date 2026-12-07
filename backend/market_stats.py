"""Buy-and-hold performance of the underlying asset, for comparing algos against."""

from __future__ import annotations

from typing import List

import pandas as pd


def _path_drawdown_pct(start: float, closes) -> float:
    """Deepest peak-to-trough fall of a price path that starts at ``start``."""
    peak, worst = float(start), 0.0
    for c in closes:
        c = float(c)
        peak = max(peak, c)
        worst = min(worst, c / peak - 1.0)
    return round(worst * 100.0, 2)


def yearly_buy_and_hold(daily: pd.DataFrame, first_year: int = 2020) -> List[dict]:
    """Calendar-year buy-and-hold return from closed daily candles.

    Each year runs from the open of its first daily candle (1 January) to
    the close of its last daily candle (31 December). The current year is
    year-to-date up to the latest closed day and flagged ``ytd``.
    """
    if daily is None or daily.empty:
        return []
    df = daily.copy()
    ts = df["timestamp"] if "timestamp" in df.columns else df["time"] * 1000
    df["date"] = pd.to_datetime(ts, unit="ms", utc=True)
    df = df.sort_values("date")
    df["year"] = df["date"].dt.year
    last_year = int(df["year"].iloc[-1])
    rows = []
    for year in range(first_year, last_year + 1):
        this = df[df["year"] == year]
        if this.empty:
            continue
        start = float(this["open"].iloc[0])
        end = float(this["close"].iloc[-1])
        rows.append({
            "year": year,
            "start_price": round(start, 2),
            "end_price": round(end, 2),
            "return_pct": round((end / start - 1.0) * 100.0, 2),
            "max_drawdown_pct": _path_drawdown_pct(start, this["close"]),
            "ytd": year == last_year,
            "as_of": this["date"].iloc[-1].strftime("%Y-%m-%d"),
        })
    return rows


def period_buy_and_hold(daily: pd.DataFrame, first_year: int = 2020) -> dict | None:
    """Buy-and-hold from the first daily open of ``first_year`` to the latest daily close.

    Same window as the algo ledgers (all start in January 2020), so the two
    total returns compare like for like.
    """
    if daily is None or daily.empty:
        return None
    df = daily.copy()
    ts = df["timestamp"] if "timestamp" in df.columns else df["time"] * 1000
    df["date"] = pd.to_datetime(ts, unit="ms", utc=True)
    df = df[df["date"].dt.year >= first_year].sort_values("date")
    if df.empty:
        return None
    start, end = float(df["open"].iloc[0]), float(df["close"].iloc[-1])
    return {
        "start_date": df["date"].iloc[0].strftime("%Y-%m-%d"),
        "as_of": df["date"].iloc[-1].strftime("%Y-%m-%d"),
        "start_price": round(start, 2),
        "end_price": round(end, 2),
        "return_pct": round((end / start - 1.0) * 100.0, 2),
    }


def merge_closed_daily(daily: pd.DataFrame, live_candles, now_ms: int) -> pd.DataFrame:
    """Append live daily candles newer than ``daily`` that have fully closed.

    ``daily`` is the parquet frame loaded at start-up; ``live_candles`` is the
    live cache (dicts with ``time`` in seconds) the engine keeps current.
    """
    if not live_candles:
        return daily
    day_ms = 86_400_000
    last = int(daily["timestamp"].iloc[-1]) if daily is not None and not daily.empty else -1
    extra = [
        {"timestamp": int(c["time"]) * 1000, "open": float(c["open"]), "high": float(c["high"]),
         "low": float(c["low"]), "close": float(c["close"]), "volume": float(c.get("volume") or 0.0)}
        for c in live_candles
        if int(c["time"]) * 1000 > last and int(c["time"]) * 1000 + day_ms <= now_ms
    ]
    if not extra:
        return daily
    add = pd.DataFrame(extra).drop_duplicates("timestamp").sort_values("timestamp")
    base = daily[["timestamp", "open", "high", "low", "close", "volume"]] if daily is not None and not daily.empty else None
    return add.reset_index(drop=True) if base is None else pd.concat([base, add], ignore_index=True)


def monthly_buy_and_hold(daily: pd.DataFrame, first_year: int = 2020) -> List[dict]:
    """Calendar-month buy-and-hold return: first daily open to last daily close of the month.

    The current month is month-to-date and flagged ``partial``.
    """
    if daily is None or daily.empty:
        return []
    df = daily.copy()
    ts = df["timestamp"] if "timestamp" in df.columns else df["time"] * 1000
    df["date"] = pd.to_datetime(ts, unit="ms", utc=True)
    df = df[df["date"].dt.year >= first_year].sort_values("date")
    if df.empty:
        return []
    last = df["date"].iloc[-1]
    rows = []
    for (year, month), g in df.groupby([df["date"].dt.year, df["date"].dt.month], sort=True):
        start, end = float(g["open"].iloc[0]), float(g["close"].iloc[-1])
        rows.append({
            "year": int(year), "month": int(month),
            "start_price": round(start, 2), "end_price": round(end, 2),
            "return_pct": round((end / start - 1.0) * 100.0, 2),
            "max_drawdown_pct": _path_drawdown_pct(start, g["close"]),
            "partial": bool(year == last.year and month == last.month and last.day < last.days_in_month),
        })
    return rows


def period_drawdown(daily: pd.DataFrame, first_year: int = 2020) -> float | None:
    """Buy-and-hold max drawdown from the first open of ``first_year`` to the latest close."""
    if daily is None or daily.empty:
        return None
    ts = daily["timestamp"] if "timestamp" in daily.columns else daily["time"] * 1000
    dates = pd.to_datetime(ts, unit="ms", utc=True)
    d = daily.loc[dates.dt.year >= first_year].sort_values(ts.name)
    if d.empty:
        return None
    return _path_drawdown_pct(float(d["open"].iloc[0]), d["close"])
