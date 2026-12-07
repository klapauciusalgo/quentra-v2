import itertools, numpy as np, pandas as pd
import alib as A
from finalists import build, evaluate
rows = []
for sym in ("BTCUSDT", "ETHUSDT"):
    S = build(sym)
    rows.append(dict(evaluate(S, sym, macro=None), sym=sym[:3], macro="baseline", exA=96, be=0.03, sl=0.05, hold=0))
    for macro, exA, be, sl, hold in itertools.product(("gc", "d200", "w55"), (96, 144, 192), (0.0, 0.05), (0.08, 0.10, 0.12, 0.15), (0, 1)):
        r = evaluate(S, sym, macro=macro, exA=exA, be_b=be, sl_b=sl, hold=hold)
        rows.append(dict(r, sym=sym[:3], macro=macro, exA=exA, be=be, sl=sl, hold=hold))
d = pd.DataFrame(rows); d.to_csv("robust.csv", index=False)
pd.set_option("display.width", 300)
for col in ("macro", "exA", "be", "sl", "hold"):
    print(d[d.macro != "baseline"].groupby(["sym", col])[["is_calmar", "oos_calmar", "calmar", "total", "mdd", "beat_yrs"]].mean().round(2).unstack(0), "\n")
# a config is robust if it beats baseline Calmar on BOTH assets and in BOTH IS and OOS
b = d[d.macro == "baseline"].set_index("sym")
w = d[d.macro != "baseline"].pivot_table(index=["macro", "exA", "be", "sl", "hold"], columns="sym",
                                         values=["is_calmar", "oos_calmar", "calmar", "total", "mdd", "beat_yrs"])
ok = np.ones(len(w), bool)
for s in ("BTC", "ETH"):
    for m in ("is_calmar", "oos_calmar"):
        ok &= (w[(m, s)] > b.loc[s, m]).to_numpy()
print("configs beating baseline IS+OOS calmar on BTC and ETH:", ok.sum(), "of", len(w))
w["score"] = w[("calmar", "BTC")] + w[("calmar", "ETH")]
print(w[ok].sort_values("score", ascending=False).head(15).round(2).to_string())
