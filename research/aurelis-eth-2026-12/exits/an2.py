import numpy as np, pandas as pd
pd.set_option("display.width", 250); pd.set_option("display.max_rows", 200)
df = pd.read_csv("grid2.csv")
cols = ["IS", "OOS", "y2026", "total", "ddc", "ddm", "n"]
w = df[df.sym == "ETH"].set_index("key")[cols].join(df[df.sym == "BTC"].set_index("key")[cols], lsuffix="_E", rsuffix="_B")
base = "{'sl': 0.05, 'be': 0.03, 'bel': 0.002}"
b = w.loc[base]
# IS score: log growth relative to baseline, both assets, minus closed-DD penalty
w["isE"] = np.log1p(w.IS_E / 100) - np.log1p(b.IS_E / 100)
w["isB"] = np.log1p(w.IS_B / 100) - np.log1p(b.IS_B / 100)
w["oosE"] = np.log1p(w.OOS_E / 100) - np.log1p(b.OOS_E / 100)
w["oosB"] = np.log1p(w.OOS_B / 100) - np.log1p(b.OOS_B / 100)
w["is_min"] = w[["isE", "isB"]].min(axis=1)
print("baseline", b.round(1).to_dict())
show = ["IS_E", "OOS_E", "y2026_E", "total_E", "ddc_E", "ddm_E", "n_E", "IS_B", "OOS_B", "y2026_B", "total_B", "ddc_B", "n_B", "is_min"]
print("TOP by IS (min over ETH, BTC improvement in log IS growth)")
print(w.sort_values("is_min", ascending=False)[show].head(30).round(2).to_string())
print("TOP by ETH IS only")
print(w.sort_values("isE", ascending=False)[show].head(20).round(2).to_string())
# sl x be heat (bel 0.002) ETH IS, OOS
g = df[(df.bel == 0.002) & df.atr_k.isna() & df.be_atr_k.isna()]
for s in ("ETH", "BTC"):
    for c in ("IS", "OOS", "y2026"):
        print(s, c); print(g[g.sym == s].pivot_table(index="sl", columns="be", values=c).round(0).to_string())
