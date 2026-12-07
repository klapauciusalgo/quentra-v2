import numpy as np, pandas as pd
import slib as S
from alib import bh_yearly
a = S.Asset("BTCUSDT")
nz = lambda x: np.nan_to_num(x).astype(bool)
flt = nz(((a.c / a.f["sma200_d"] - 1) > -0.25) & (a.f["vol30"] < 0.7))
sig = a.short_signals(ent=48, ex=192, macro=a.w55bear & flt)
fin = a.run(short=sig, s_sl=0.05, s_be=0.03, s_tp=0.75, s_trail=0.10)
base = a.run(short=None)
bh = bh_yearly("BTCUSDT")
yb, yf = S.yearly(a, base), S.yearly(a, fin)
print("year  BTC     long-only  long+short")
for y in yb: print(y, f"{bh[y]:7.1f} {yb[y]:9.1f} {yf[y]:10.1f}")
for lab, res in (("long-only", base), ("long+short", fin)):
    st = S.stats(a, res); print(lab, {k: round(st[k], 2) for k in ("total", "cagr", "mdd", "calmar", "L_n", "S_n", "S_win", "S_pf", "S_exp")})
br, te, tx, tr, td, side = fin
m = (td == -1) & np.isin(tx, np.where(a.mask)[0]); r = tr[m]
rng = np.random.default_rng(11); boots = rng.choice(r, (50000, len(r))).mean(1)
print(f"short trades n={len(r)} win {np.mean(r>0.001)*100:.0f}% exp {r.mean()*100:.2f}% P(mean<=0)={np.mean(boots<=0):.3f} "
      f"90% CI [{np.percentile(boots,5)*100:.2f}, {np.percentile(boots,95)*100:.2f}]")
t = pd.DataFrame({"entry": a.df.t.iloc[te[m]].dt.strftime("%Y-%m-%d").values, "exit": a.df.t.iloc[tx[m]].dt.strftime("%Y-%m-%d").values, "ret%": (r*100).round(2)})
print(t.to_string(index=False))
# closed-trade drawdown (app method)
eq = np.cumprod(1 + tr[np.isin(tx, np.where(a.mask)[0])]); print("closed-trade MDD long+short:", round(((eq/np.maximum.accumulate(eq))-1).min()*100, 1))
eqb = np.cumprod(1 + base[3][np.isin(base[2], np.where(a.mask)[0])]); print("closed-trade MDD long-only:", round(((eqb/np.maximum.accumulate(eqb))-1).min()*100, 1))
