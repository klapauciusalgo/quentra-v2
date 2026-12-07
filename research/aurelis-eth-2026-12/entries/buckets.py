"""Bucket analysis of baseline trades by macro state (compounded return per bucket and year)."""
import pandas as pd, numpy as np
D = pd.read_csv("trades_context.csv", parse_dates=["entry"]); D["year"] = D.entry.dt.year
cp = lambda x: (np.prod(1 + x / 100) - 1) * 100
for sym in ("ETH", "BTC"):
    S = D[D.sym == sym]
    for col in ("d_sma200", "w_ma55", "o_d200", "o_w55", "sma200_slope20", "rs_ma50", "rs_ma200", "mom90", "d_sma50", "sma50_slope20"):
        t = S.assign(b=np.where(S[col] >= 0, "pos", "neg")).groupby(["b", "year"]).ret.agg(["size", cp]).round(1)
        t = t.unstack("year")
        tot = S.assign(b=np.where(S[col] >= 0, "pos", "neg")).groupby("b").ret.agg(["size", cp]).round(1)
        print(f"\n{sym} {col}  total: {tot.to_dict('index')}")
        print(t.to_string())
