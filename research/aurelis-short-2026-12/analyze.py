import numpy as np, pandas as pd
d = pd.read_csv("grid.csv")
pd.set_option("display.width", 260); pd.set_option("display.max_colwidth", 60)
base = d[d.cfg.str.startswith("LONG")].set_index("sym")
g = d[~d.cfg.str.startswith("LONG")].copy()
print("BASE long-only:\n", base[["total_full", "cagr_full", "mdd_full", "calmar_is", "calmar_oos"]].round(2))
# Short sleeve quality (from trades inside the combined account)
for s in ("BTC", "ETH"):
    x = g[g.sym == s]
    print(f"\n{s}: share of configs whose SHORT trades are profitable (compounded) — IS {np.mean(x.S_sum_is > 0)*100:.0f}% | OOS {np.mean(x.S_sum_oos > 0)*100:.0f}% | full {np.mean(x.S_sum_full > 0)*100:.0f}%")
    print("short PF median IS/OOS:", round(x.S_pf_is.median(), 2), round(x.S_pf_oos.median(), 2))
# factor table on BTC (short sleeve compounded return and combined calmar delta)
for s in ("BTC", "ETH"):
    x = g[g.sym == s].copy()
    x["dCal_is"] = x.calmar_is - base.loc[s, "calmar_is"]; x["dCal_oos"] = x.calmar_oos - base.loc[s, "calmar_oos"]
    print(f"\n===== {s} factor means: short sleeve compounded % (IS / OOS), short PF, Δ combined Calmar")
    for col in ("macro", "ent", "ex", "sl", "be", "tp"):
        print(x.groupby(col)[["S_sum_is", "S_sum_oos", "S_pf_is", "S_pf_oos", "S_n_full", "dCal_is", "dCal_oos"]].median().round(2), "\n")
