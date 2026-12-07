import numpy as np, pandas as pd
import alib as A
from alib import q
from finalists import build, evaluate
for sym in ("BTCUSDT", "ETHUSDT"):
    S = build(sym); df, f = S["df"], S["f"]
    d1 = q.load(sym, "1d"); cl = d1.close.to_numpy()
    mom = q.align(d1, cl / np.r_[np.full(90, np.nan), cl[:-90]] - 1, df)
    M = np.nan_to_num((f["cd"] >= f["sma200_d"]) & (mom > 0.2)).astype(bool)
    S["macro"]["strong"] = M
    b = evaluate(S, sym, macro=None); n = evaluate(S, sym, macro="strong", exA=96, be_b=0.0, sl_b=0.15, hold=0)
    bh = A.bh_yearly(sym)
    t = pd.DataFrame({"B&H": bh, "Aurelis now": {y: b[f"y{y%100}"] for y in A.YEARS}, "Aurelis v2": {y: n[f"y{y%100}"] for y in A.YEARS}})
    t["bull-mode time %"] = [M[(df.tc.dt.year == y).to_numpy()].mean() * 100 for y in t.index]
    t["now beats"] = np.where(t["Aurelis now"] > t["B&H"], "✓", "")
    t["v2 beats"] = np.where(t["Aurelis v2"] > t["B&H"], "✓", "")
    print(f"\n{sym}"); print(t.round(1).to_string())
    for lab, r in (("now", b), ("v2", n)):
        print(f"  {lab}: total {r['total']:.0f}% cagr {r['cagr']:.1f}% mdd {r['mdd']:.1f}% IS/OOS calmar {r['is_calmar']:.2f}/{r['oos_calmar']:.2f} trades {r['trades']} win {r['win']:.0f}% sharpe {r['sharpe']:.2f}")
