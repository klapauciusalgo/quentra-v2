import numpy as np, pandas as pd
import alib as A
from base import df, f, c, entry, struct_exit, MACRO
br, te, tx, tr, ts = A.run(df, entry(), struct_exit(), sl=0.05, be=0.03)
inpos = np.zeros(len(c), bool)
for a, b in zip(te, tx): inpos[a + 1:b + 1] = True
r = np.r_[0, c[1:] / c[:-1] - 1]
d = pd.DataFrame({"t": df.tc, "r": r, "in": inpos, "w55": MACRO["w55"]})
d = d[(d.t >= "2020-01-01") & (d.t < "2026-12-04")]
d["y"] = d.t.dt.year
rows = []
for y, g in d.groupby("y"):
    rows.append({"year": y, "exposure%": g["in"].mean() * 100,
                 "BTC_in_market%": (np.prod(1 + g.r[g["in"]]) - 1) * 100,
                 "BTC_while_flat%": (np.prod(1 + g.r[~g["in"]]) - 1) * 100,
                 "macro_bull_time%": g.w55.mean() * 100,
                 "BTC_flat&macro_bull%": (np.prod(1 + g.r[(~g["in"]) & g.w55]) - 1) * 100})
print(pd.DataFrame(rows).round(1).to_string(index=False))
ex = pd.DataFrame({"a": te, "b": tx, "r": tr})
ex["reason"] = "Struct/Stop"
# BE exits: trade ret ~ +0.02% (0.2% - fees)
ex.loc[np.isclose(ex.r, 0.002 - 0.0018, atol=2e-4), "reason"] = "BE"
ex["y"] = df.tc.iloc[ex.a].dt.year.to_numpy()
# BTC move over the 10 days after each exit
fwd = [(c[min(b + 480, len(c) - 1)] / c[b] - 1) * 100 for b in ex.b]
ex["btc_next10d%"] = fwd
print(ex[ex.y >= 2020].groupby("reason").agg(n=("r", "size"), avg_ret=("r", lambda x: x.mean() * 100), btc_next10d=("btc_next10d%", "mean")).round(2))
