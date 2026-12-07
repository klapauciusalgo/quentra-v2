"""Round 3: stricter bull definitions for the loose (bull-mode) exit."""
import itertools, numpy as np, pandas as pd
import alib as A
from alib import q
from finalists import build, evaluate


def strict_macros(sym, S):
    df, f = S["df"], S["f"]
    d1 = q.load(sym, "1d"); cl = d1.close.to_numpy()
    s200 = q.sma(cl, 200)
    slope = q.align(d1, s200 / np.r_[np.full(20, np.nan), s200[:-20]] - 1, df)
    mom90 = q.align(d1, cl / np.r_[np.full(90, np.nan), cl[:-90]] - 1, df)
    d200 = f["cd"] >= f["sma200_d"]; gc = f["sma50_d"] >= f["sma200_d"]
    nz = lambda x: np.nan_to_num(x).astype(bool)
    return {"d200_rising": nz(d200 & (slope > 0)), "d200_gc": nz(d200 & gc),
            "d200_gc_rising": nz(d200 & gc & (slope > 0)), "d200_mom90": nz(d200 & (mom90 > 0.2)),
            "w55_gc_rising": nz((f["cw"] >= f["ma55_w"]) & gc & (slope > 0))}


rows = []
for sym in ("BTCUSDT", "ETHUSDT"):
    S = build(sym); S["macro"].update(strict_macros(sym, S))
    rows.append(dict(evaluate(S, sym, macro=None), sym=sym[:3], macro="baseline"))
    for m in ["d200", "gc"] + list(strict_macros(sym, S)):
        for exA, sl, hold in itertools.product((96, 192), (0.12, 0.15), (0, 1)):
            rows.append(dict(evaluate(S, sym, macro=m, exA=exA, be_b=0.0, sl_b=sl, hold=hold), sym=sym[:3], macro=m, exA=exA, sl=sl, hold=hold))
d = pd.DataFrame(rows); d.to_csv("strict.csv", index=False)
b = d[d.macro == "baseline"].set_index("sym")
w = d[d.macro != "baseline"].pivot_table(index=["macro", "exA", "sl", "hold"], columns="sym",
                                         values=["is_calmar", "oos_calmar", "total", "mdd", "beat_yrs"])
ok = np.ones(len(w), bool)
for s in ("BTC", "ETH"):
    for m in ("is_calmar", "oos_calmar"):
        ok &= (w[(m, s)] >= b.loc[s, m] * 0.98).to_numpy()
pd.set_option("display.width", 300)
print("baseline\n", b[["is_calmar", "oos_calmar", "total", "mdd", "beat_yrs"]].round(2))
print("\npass (>= baseline IS & OOS calmar on both assets, 2% tolerance):", ok.sum(), "of", len(w))
w["minratio"] = np.minimum.reduce([w[(m, s)] / b.loc[s, m] for s in ("BTC", "ETH") for m in ("is_calmar", "oos_calmar")])
print(w.sort_values("minratio", ascending=False).head(15).round(2).to_string())
