"""Finalists: full metrics, yearly (by entry year), IS halves, extra-cost stress, and path robustness vs baseline."""
import numpy as np, pandas as pd, elib as E
F = {"base": {}, "be2.5": dict(be=0.025), "be2.0": dict(be=0.02), "ex144": dict(ex=144),
     "be2.5_ex144": dict(be=0.025, ex=144), "be2.5_ex192": dict(be=0.025, ex=192), "be2.0_ex144": dict(be=0.02, ex=144),
     "be2.5_ex168": dict(be=0.025, ex=168), "be2.0_ex192": dict(be=0.02, ex=192), "noBE": dict(be=0.0),
     "atr1.5_be2.5": dict(atr_k=1.5, be=0.025)}
rng = np.random.default_rng(11); K = 200
L = lambda r: np.log(np.prod(1 + r))
rows = []
for sym in ("ETHUSDT", "BTCUSDT"):
    m = E.M2(sym); n = len(m.c); masks = [rng.random(n) > 0.10 for _ in range(K)]
    bl = []
    for mk in masks:
        tt = m.sim(enter=m.enter & mk); y = tt.year.to_numpy(); bl.append((L(tt.r[y < 2024]), L(tt.r[y >= 2024]), L(tt.r[y == 2026])))
    bl = np.array(bl)
    for name, p in F.items():
        tt = m.sim(**p); r = tt.r.to_numpy(); y = tt.year.to_numpy()
        row = dict(sym=sym[:3], cand=name, **E.metrics(m, tt))
        row["IS_20_21"] = (np.prod(1 + r[y <= 2021]) - 1) * 100; row["IS_22_23"] = (np.prod(1 + r[(y >= 2022) & (y < 2024)]) - 1) * 100
        row["total_cost+0.1%"] = (np.prod(1 + r - 0.001) - 1) * 100
        row["full_stops_26"] = int(((tt.type == 1) & (y == 2026)).sum())
        if name != "base":
            cl = []
            for mk in masks:
                t2 = m.sim(enter=m.enter & mk, **p); y2 = t2.year.to_numpy(); cl.append((L(t2.r[y2 < 2024]), L(t2.r[y2 >= 2024]), L(t2.r[y2 == 2026])))
            d = np.array(cl) - bl
            row.update(rob_IS=(d[:, 0] > 0).mean(), rob_OOS=(d[:, 1] > 0).mean(), rob_26=(d[:, 2] > 0).mean())
        rows.append(row)
        if name in ("base", "be2.5", "be2.5_ex144"): tt.to_csv(f"trades_{name}_{sym[:3]}.csv", index=False)
    print(sym, flush=True)
df = pd.DataFrame(rows); df.to_csv("final.csv", index=False)
pd.set_option("display.width", 300); pd.set_option("display.max_columns", 40)
c1 = ["sym", "cand", "n", "IS", "OOS", "y2026", "total", "ddc", "ddm", "rob_IS", "rob_OOS", "rob_26", "total_cost+0.1%", "full_stops_26", "n26"]
c2 = ["sym", "cand", "IS_20_21", "IS_22_23", "y20", "y21", "y22", "y23", "y24", "y25", "y26"]
print(df[c1].round(2).to_string(index=False)); print(df[c2].round(1).to_string(index=False))
