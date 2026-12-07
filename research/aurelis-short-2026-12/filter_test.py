"""Out-of-sample test of an 'early-bear only' short filter whose thresholds come from IS trades only."""
import itertools, numpy as np, pandas as pd
import slib as S
pd.set_option("display.width", 220)
a = S.Asset("BTCUSDT")
sig = a.short_signals(ent=48, ex=192, macro=a.w55bear)
res = a.run(short=sig, s_sl=0.05, s_be=0.03, s_tp=0.75, s_trail=0.10)
br, te, tx, tr, td, side = res
f = a.f
m_is = (td == -1) & np.isin(tx, np.where(a.mask & (a.years < 2024))[0])
e = te[m_is]; r = tr[m_is]
d200 = (a.c / f["sma200_d"] - 1)
feat = pd.DataFrame({"r": r, "d200": d200[e], "vol": f["vol30"][e]})
# choose thresholds on IS trades only: maximise IS expectancy with >= 10 trades kept
best = None
for t_d, t_v in itertools.product((-0.10, -0.15, -0.20, -0.25, -0.30), (0.5, 0.6, 0.7, 0.8, 1.0)):
    k = feat[(feat.d200 > t_d) & (feat.vol < t_v)]
    if len(k) >= 10 and (best is None or k.r.mean() > best[0]):
        best = (k.r.mean(), t_d, t_v, len(k))
print("IS-chosen filter: price above D200 by more than", best[1], "and 30d vol below", best[2], f"(IS kept {best[3]} trades, IS expectancy {best[0]*100:.2f}%)")
rows = []
for sym in ("BTCUSDT", "ETHUSDT"):
    b = a if sym == "BTCUSDT" else S.Asset(sym)
    nz = lambda x: np.nan_to_num(x).astype(bool)
    flt = nz(((b.c / b.f["sma200_d"] - 1) > best[1]) & (b.f["vol30"] < best[2]))
    for name, macro in (("w55bear (no quality filter)", b.w55bear), ("w55bear + IS quality filter", b.w55bear & flt)):
        s = b.short_signals(ent=48, ex=192, macro=macro)
        rr = b.run(short=s, s_sl=0.05, s_be=0.03, s_tp=0.75, s_trail=0.10)
        row = dict(sym=sym[:3], cfg=name)
        for p in ("is", "oos"):
            st = S.stats(b, rr, p); row.update({f"S_n_{p}": st["S_n"], f"S_exp_{p}": st["S_exp"], f"S_sum_{p}": st["S_sum"], f"cal_{p}": st["calmar"], f"mdd_{p}": st["mdd"]})
        rows.append(row)
    base = b.run(short=None)
    rows.append(dict(sym=sym[:3], cfg="LONG ONLY", **{f"cal_{p}": S.stats(b, base, p)["calmar"] for p in ("is", "oos")}, **{f"mdd_{p}": S.stats(b, base, p)["mdd"] for p in ("is", "oos")}))
print(pd.DataFrame(rows).round(2).to_string(index=False))
