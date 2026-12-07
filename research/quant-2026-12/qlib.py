"""Quant research library: data, indicators, numba backtester, metrics.

Execution model (matches the Quentra live engine):
  * signals are decided on a closed candle and filled at that candle's close
  * protective stop / target / breakeven are evaluated on later candles using
    high/low; when both stop and target touch, the stop is assumed first
  * a level the candle opened beyond fills at the open (gap fill)
  * trailing / breakeven updates made at a close apply from the next candle
  * fee 0.09% per side (0.18% round trip)
Equity is marked to market every candle (closed-trade-only drawdown hides
open-trade pain).
"""

from __future__ import annotations

import os
import numpy as np
import pandas as pd
from numba import njit

KL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "klines")
HERE = os.path.dirname(os.path.abspath(__file__))
FEE = 0.0009
TF_HOURS = {"30m": 0.5, "1h": 1, "4h": 4, "1d": 24, "1w": 168}
IS_START, IS_END = pd.Timestamp("2020-01-01", tz="UTC"), pd.Timestamp("2024-01-01", tz="UTC")
OOS_START, OOS_END = pd.Timestamp("2024-01-01", tz="UTC"), pd.Timestamp("2026-12-03", tz="UTC")


def load(sym: str, tf: str) -> pd.DataFrame:
    df = pd.read_parquet(os.path.join(KL, f"{sym}_{tf}.parquet"))
    df["t"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    df["tc"] = df["t"] + pd.Timedelta(hours=TF_HOURS[tf])  # close time
    return df.reset_index(drop=True)


def funding(sym: str, df: pd.DataFrame, window_hours: int = 72) -> np.ndarray:
    """Average funding over the trailing window, aligned to each candle close (no lookahead)."""
    f = pd.read_parquet(os.path.join(HERE, f"funding_{sym}.parquet"))
    f["ft"] = pd.to_datetime(f["fundingTime"], unit="ms", utc=True).dt.as_unit("us")
    f = f.set_index("ft")["fundingRate"].sort_index()
    roll = f.rolling(f"{window_hours}h").mean()
    left = df[["tc"]].copy()
    left["tc"] = left["tc"].dt.as_unit("us")
    out = pd.merge_asof(left, roll.rename("fr").reset_index(), left_on="tc", right_on="ft", direction="backward")
    return out["fr"].to_numpy()


# ---------------------------------------------------------------- indicators
def sma(x, n):
    return pd.Series(x).rolling(n).mean().to_numpy()


def ema(x, n):
    return pd.Series(x).ewm(span=n, adjust=False).mean().to_numpy()


def atr(h, l, c, n):
    pc = np.r_[np.nan, c[:-1]]
    tr = np.nanmax(np.vstack([h - l, np.abs(h - pc), np.abs(l - pc)]), axis=0)
    return pd.Series(tr).rolling(n).mean().to_numpy()


def rsi(c, n):
    d = np.diff(c, prepend=np.nan)
    up = pd.Series(np.where(d > 0, d, 0.0)).ewm(alpha=1 / n, adjust=False).mean()
    dn = pd.Series(np.where(d < 0, -d, 0.0)).ewm(alpha=1 / n, adjust=False).mean()
    return (100 - 100 / (1 + up / dn.replace(0, np.nan))).to_numpy()


def hh(x, n):  # highest of the previous n bars (excludes current)
    return pd.Series(x).shift(1).rolling(n).max().to_numpy()


def ll(x, n):
    return pd.Series(x).shift(1).rolling(n).min().to_numpy()


def align(src_df: pd.DataFrame, values: np.ndarray, dst_df: pd.DataFrame) -> np.ndarray:
    """Higher-timeframe value known at each destination candle close (closed HTF bars only)."""
    s = pd.DataFrame({"tc": src_df["tc"], "v": values})
    out = pd.merge_asof(dst_df[["tc"]], s, on="tc", direction="backward")
    return out["v"].to_numpy()


# ---------------------------------------------------------------- backtester
@njit(cache=True)
def backtest(o, h, l, c, enter, exit_sig, direction, sl_pct, tp_pct, be_pct,
             trail_atr, trail_k, max_hold, fee):
    """Single-position backtest. Returns per-bar MTM returns and trade list."""
    n = len(c)
    bar_ret = np.zeros(n)
    tr_entry = np.empty(n, np.int64)
    tr_exit = np.empty(n, np.int64)
    tr_ret = np.empty(n)
    nt = 0
    in_pos = False
    ep = 0.0
    stop = 0.0
    tp = 0.0
    be_on = False
    extreme = 0.0
    ei = 0
    d = direction
    for i in range(1, n):
        if in_pos:
            # --- protective levels from the previous close
            exit_px = -1.0
            if stop > 0:
                if d == 1 and l[i] <= stop:
                    exit_px = o[i] if o[i] < stop else stop
                elif d == -1 and h[i] >= stop:
                    exit_px = o[i] if o[i] > stop else stop
            if exit_px < 0 and tp > 0:
                if d == 1 and h[i] >= tp:
                    exit_px = o[i] if o[i] > tp else tp
                elif d == -1 and l[i] <= tp:
                    exit_px = o[i] if o[i] < tp else tp
            if exit_px < 0 and (exit_sig[i] or (max_hold > 0 and i - ei >= max_hold)):
                exit_px = c[i]
            if exit_px > 0:
                bar_ret[i] += d * (exit_px / c[i - 1] - 1.0) - fee
                tr_entry[nt] = ei
                tr_exit[nt] = i
                tr_ret[nt] = d * (exit_px / ep - 1.0) - 2 * fee
                nt += 1
                in_pos = False
                continue
            bar_ret[i] += d * (c[i] / c[i - 1] - 1.0)
            # --- updates at close, effective next bar
            if d == 1:
                if c[i] > extreme:
                    extreme = c[i]
            else:
                if c[i] < extreme:
                    extreme = c[i]
            if be_pct > 0 and not be_on:
                if (d == 1 and h[i] >= ep * (1 + be_pct)) or (d == -1 and l[i] <= ep * (1 - be_pct)):
                    be_on = True
                    lvl = ep * (1 + d * 0.002)
                    if stop == 0 or (d == 1 and lvl > stop) or (d == -1 and lvl < stop):
                        stop = lvl
            if trail_k > 0 and trail_atr[i] == trail_atr[i]:
                lvl = extreme - d * trail_k * trail_atr[i]
                if stop == 0 or (d == 1 and lvl > stop) or (d == -1 and lvl < stop):
                    stop = lvl
        elif enter[i]:
            in_pos = True
            ep = c[i]
            ei = i
            extreme = c[i]
            be_on = False
            stop = ep * (1 - d * sl_pct) if sl_pct > 0 else 0.0
            tp = ep * (1 + d * tp_pct) if tp_pct > 0 else 0.0
            if trail_k > 0 and trail_atr[i] == trail_atr[i]:
                lvl = ep - d * trail_k * trail_atr[i]
                if stop == 0 or (d == 1 and lvl > stop) or (d == -1 and lvl < stop):
                    stop = lvl
            bar_ret[i] -= fee
    return bar_ret, tr_entry[:nt], tr_exit[:nt], tr_ret[:nt]


# ---------------------------------------------------------------- metrics
def metrics(tc: pd.Series, bar_ret: np.ndarray, tr_exit: np.ndarray, tr_ret: np.ndarray,
            start: pd.Timestamp, end: pd.Timestamp) -> dict:
    m = ((tc >= start) & (tc < end)).to_numpy()
    r = bar_ret[m]
    if len(r) == 0:
        return {}
    eq = np.cumprod(1 + r)
    years = (tc[m].iloc[-1] - tc[m].iloc[0]).total_seconds() / (365.25 * 86400)
    peak = np.maximum.accumulate(eq)
    mdd = float(((eq - peak) / peak).min())
    total = float(eq[-1] - 1)
    cagr = float(eq[-1] ** (1 / max(years, 1e-9)) - 1) if eq[-1] > 0 else -1.0
    daily = pd.Series(eq, index=tc[m].to_numpy()).resample("1D").last().ffill()
    dr = daily.pct_change().dropna()
    sharpe = float(dr.mean() / dr.std() * np.sqrt(365)) if dr.std() > 0 else 0.0
    tc_ns = tc.dt.as_unit("ns").astype("int64").to_numpy()
    exit_ns = tc_ns[tr_exit] if len(tr_exit) else np.array([], dtype=np.int64)
    tm = (exit_ns >= start.value) & (exit_ns < end.value) if len(tr_exit) else np.array([], bool)
    tr = tr_ret[tm] if len(tr_ret) else tr_ret
    wins = tr[tr > 0]
    losses = tr[tr <= 0]
    pf = float(wins.sum() / -losses.sum()) if losses.sum() < 0 else (99.0 if len(wins) else 0.0)
    yearly = pd.Series(eq, index=tc[m].to_numpy()).resample("YE").last()
    yr = yearly.pct_change()
    yr.iloc[0] = yearly.iloc[0] - 1
    return {
        "cagr": cagr, "mdd": mdd, "calmar": cagr / abs(mdd) if mdd < 0 else 0.0, "sharpe": sharpe,
        "total": total, "trades": int(len(tr)), "win": float(len(wins) / len(tr)) if len(tr) else 0.0,
        "pf": pf, "exposure": float((r != 0).mean()), "pos_years": int((yr > 0).sum()), "years": int(len(yr)),
    }


def run(df, enter, exit_sig, direction=1, sl=0.0, tp=0.0, be=0.0, trail_atr=None, trail_k=0.0, max_hold=0):
    ta = trail_atr if trail_atr is not None else np.full(len(df), np.nan)
    br, te, tx, trr = backtest(df.open.to_numpy(), df.high.to_numpy(), df.low.to_numpy(), df.close.to_numpy(),
                               np.asarray(enter, np.bool_), np.asarray(exit_sig, np.bool_), direction,
                               sl, tp, be, ta, trail_k, max_hold, FEE)
    return br, te, tx, trr


def evaluate(df, enter, exit_sig, **kw):
    br, te, tx, trr = run(df, np.nan_to_num(enter).astype(bool), np.nan_to_num(exit_sig).astype(bool), **kw)
    return {"is": metrics(df.tc, br, tx, trr, IS_START, IS_END),
            "oos": metrics(df.tc, br, tx, trr, OOS_START, OOS_END),
            "full": metrics(df.tc, br, tx, trr, IS_START, OOS_END)}, br
