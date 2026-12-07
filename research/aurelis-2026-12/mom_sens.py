import itertools, numpy as np, pandas as pd
import alib as A
from alib import q
from finalists import build, evaluate

rows = []
for sym in ("BTCUSDT", "ETHUSDT"):
    S = build(sym); df, f = S["df"], S["f"]
    d1 = q.load(sym, "1d"); cl = d1.close.to_numpy()
    base = evaluate(S, sym, macro=None)
    rows.append(dict(base, sym=sym[:3], lb=0, thr=0, sl=0.05))
    for lb, thr, sl in itertools.product((60, 90, 120), (0.10, 0.15, 0.20, 0.25, 0.30), (0.12, 0.15)):
        mom = q.align(d1, cl / np.r_[np.full(lb, np.nan), cl[:-lb]] - 1, df)
        S["macro"]["m"] = np.nan_to_num((f["cd"] >= f["sma200_d"]) & (mom > thr)).astype(bool)
        r = evaluate(S, sym, macro="m", exA=96, be_b=0.0, sl_b=sl, hold=0)
        r["bull_time"] = S["macro"]["m"][(df.tc >= "2020-01-01").to_numpy()].mean() * 100
        rows.append(dict(r, sym=sym[:3], lb=lb, thr=thr, sl=sl))
d = pd.DataFrame(rows); d.to_csv("mom_sens.csv", index=False)
pd.set_option("display.width", 250)
for s in ("BTC", "ETH"):
    x = d[d.sym == s]
    b = x[x.lb == 0].iloc[0]
    print(f"\n{s} baseline IS {b.is_calmar:.2f} OOS {b.oos_calmar:.2f} total {b.total:.0f} mdd {b.mdd:.1f}")
    for m in ("is_calmar", "oos_calmar", "mdd"):
        print(m); print(x[(x.lb > 0) & (x.sl == 0.15)].pivot(index="lb", columns="thr", values=m).round(2))
