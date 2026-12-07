"""Corrected figures: compound real trade returns (static short position), grouped by entry year as in the app,
plus a mark-to-market curve that marks an open short as (entry - price)/entry (no per-bar rebalancing)."""
import json, numpy as np, pandas as pd
import slib as S
from alib import bh_yearly
V4 = "/tmp/claude-1000/-home-ubuntu/f28be248-cc0d-4ad4-8d43-7c482c8fdb69/scratchpad/klines_v4"
S.q.KL = V4; S.A.q.KL = V4
a = S.Asset("BTCUSDT")
nz = lambda x: np.nan_to_num(x).astype(bool)
flt = nz(((a.c / a.f["sma200_d"] - 1) > -0.25) & (a.f["vol30"] < 0.7))
sig = a.short_signals(ent=48, ex=192, macro=a.w55bear & flt)
start = pd.Timestamp("2020-01-01", tz="UTC")
price_now = float(a.c[-1])


def summarize(name, res):
    br, te, tx, tr, td, side = res
    keep = a.df.t.iloc[te].values >= start.tz_localize(None).to_datetime64() if False else (a.df.t.iloc[te] >= start).to_numpy()
    te, tx, tr, td = te[keep], tx[keep], tr[keep], td[keep]
    yrs = a.df.t.iloc[te].dt.year.to_numpy()
    by = {y: (np.prod(1 + tr[yrs == y]) - 1) * 100 for y in range(2020, 2027)}
    eq = np.cumprod(1 + tr); cdd = ((eq / np.maximum.accumulate(eq)) - 1).min() * 100
    total = (eq[-1] - 1) * 100
    # open position at the end (short only here)
    open_ret = 0.0
    if side[-1] == -1:
        last_entry = np.where(np.diff(np.r_[0, (side != 0).astype(int)]) == 1)[0][-1]
        ep = a.c[last_entry]; open_ret = (ep - price_now) / ep - 2 * S.FEE
    yrs_n = (a.df.tc.iloc[-1] - start).total_seconds() / 31557600
    tot_open = ((eq[-1]) * (1 + open_ret) - 1) * 100
    print(f"\n{name}: closed total {total:,.1f}% | incl. open position {tot_open:,.1f}% | CAGR (incl. open) {((1 + tot_open / 100) ** (1 / yrs_n) - 1) * 100:.1f}% "
          f"| closed-trade max DD {cdd:.1f}% | trades {len(tr)} (short {int((td == -1).sum())})")
    return by, open_ret


bh = bh_yearly("BTCUSDT")
long_y, _ = summarize("Aurelis long only", a.run(short=None, funding=False))
short_y, o = summarize("Aurelis Short alone", a.run(short=sig, longs=False, funding=False, s_sl=0.05, s_be=0.03, s_tp=0.75, s_trail=0.10))
comb_y, o2 = summarize("Long + Short, one account", a.run(short=sig, funding=False, s_sl=0.05, s_be=0.03, s_tp=0.75, s_trail=0.10))
print("\nyear  BTC  long-only  short-alone  long+short   (closed trades by entry year; 2026 short open trade not included)")
for y in range(2020, 2027):
    print(y, f"{bh[y]:6.1f} {long_y[y]:9.1f} {short_y[y]:11.1f} {comb_y[y]:11.1f}")
print(f"\nopen short (entry 2026-11-29 @ 58,728.64) at {price_now:,.2f}: {o * 100:+.1f}%")
