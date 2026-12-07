import numpy as np, pandas as pd
import slib as S
from alib import bh_yearly
pd.set_option("display.width", 230)
out = []
for sym in ("BTCUSDT", "ETHUSDT"):
    a = S.Asset(sym)
    nz = lambda x: np.nan_to_num(x).astype(bool)
    flt = nz(((a.c / a.f["sma200_d"] - 1) > -0.25) & (a.f["vol30"] < 0.7))
    bh = bh_yearly(sym)
    for name, macro in (("Aurelis Short (final filter)", a.w55bear & flt), ("Short, weekly MA55 bear only", a.w55bear)):
        sig = a.short_signals(ent=48, ex=192, macro=macro)
        res = a.run(short=sig, longs=False, s_sl=0.05, s_be=0.03, s_tp=0.75, s_trail=0.10)
        br, te, tx, tr, td, side = res
        st = {p: S.stats(a, res, p) for p in (None, "is", "oos")}
        m = np.isin(tx, np.where(a.mask)[0]); r = tr[m]
        eq = np.cumprod(1 + r); cdd = ((eq / np.maximum.accumulate(eq)) - 1).min() * 100 if len(r) else 0
        rng = np.random.default_rng(5); pv = np.mean(rng.choice(r, (30000, len(r))).mean(1) <= 0) if len(r) else 1
        y = S.yearly(a, res)
        exposure = np.mean(side[a.mask] != 0) * 100
        wins, losses = r[r > 0.001], r[r < -0.001]
        out.append(dict(sym=sym[:3], cfg=name, total=st[None]["total"], cagr=st[None]["cagr"], mdd_mtm=st[None]["mdd"], mdd_closed=cdd,
                        calmar=st[None]["calmar"], trades=len(r), win=len(wins) / len(r) * 100, avg_win=wins.mean() * 100, avg_loss=losses.mean() * 100,
                        pf=st[None]["S_pf"], exp=r.mean() * 100, p=pv, exposure=exposure, is_total=st["is"]["total"], oos_total=st["oos"]["total"],
                        **{f"y{k % 100}": v for k, v in y.items()}, **{f"btc{k % 100}": bh[k] for k in y}))
d = pd.DataFrame(out)
print(d[["sym", "cfg", "total", "cagr", "mdd_mtm", "mdd_closed", "calmar", "trades", "win", "avg_win", "avg_loss", "pf", "exp", "p", "exposure", "is_total", "oos_total"]].round(2).to_string(index=False))
print()
print(d[["sym", "cfg"] + [c for c in d.columns if c.startswith("y")] ].round(1).to_string(index=False))
print(d[["sym"] + [c for c in d.columns if c.startswith("btc")]].drop_duplicates("sym").round(1).to_string(index=False))
# $10k growth path of final BTC config (year-end equity)
a = S.Asset("BTCUSDT"); nz = lambda x: np.nan_to_num(x).astype(bool)
flt = nz(((a.c / a.f["sma200_d"] - 1) > -0.25) & (a.f["vol30"] < 0.7))
res = a.run(short=a.short_signals(ent=48, ex=192, macro=a.w55bear & flt), longs=False, s_sl=0.05, s_be=0.03, s_tp=0.75, s_trail=0.10)
s = pd.Series(res[0][a.mask], index=a.df.tc[a.mask].dt.tz_convert(None).to_numpy())
eq = 10000 * (1 + s).cumprod()
print("\n$10k, BTC Aurelis Short, year-end equity:", {int(k): round(v) for k, v in eq.groupby(eq.index.year).last().items()})
