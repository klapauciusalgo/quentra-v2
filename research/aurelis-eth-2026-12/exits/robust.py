"""Path-robustness: drop a random 10% of entry signals (same mask for baseline and candidate), 300 masks,
and count how often the candidate beats the baseline in IS / OOS / 2026 (compounded closed-trade returns).
Separates genuine exit effects from lucky one-position-at-a-time path effects."""
import numpy as np, pandas as pd, elib as E, time
C = {"be2.5": dict(be=0.025), "be2.0": dict(be=0.02), "noBE": dict(be=0.0), "be5": dict(be=0.05),
     "sl6": dict(sl=0.06), "sl4": dict(sl=0.04), "sl7_be4_bel.5": dict(sl=0.07, be=0.04, bel=0.005),
     "atr1.0": dict(atr_k=1.0), "atr1.0_be2.5": dict(atr_k=1.0, be=0.025), "atr2.0_be2.5": dict(atr_k=2.0, be=0.025),
     "ex144": dict(ex=144), "ex192": dict(ex=192), "mom0.25": dict(mom_thr=0.25), "sb_sl12": dict(sb_sl=0.12)}
rng = np.random.default_rng(7); K = 300
P = lambda tt, k: np.log(np.prod(1 + tt.r[k]))
rows = []
for sym in ("ETHUSDT", "BTCUSDT"):
    m = E.M2(sym); t0 = time.time(); n = len(m.c)
    masks = [rng.random(n) > 0.10 for _ in range(K)]
    res = {name: [] for name in ["base"] + list(C)}
    for mk in masks:
        en = m.enter & mk
        for name, p in [("base", {})] + list(C.items()):
            tt = m.sim(enter=en, **p); y = tt.year
            res[name].append((P(tt, y < 2024), P(tt, y >= 2024), P(tt, y == 2026)))
    b = np.array(res["base"])
    for name in C:
        a = np.array(res[name]); d = a - b
        rows.append(dict(sym=sym[:3], cand=name, win_IS=(d[:, 0] > 0).mean(), win_OOS=(d[:, 1] > 0).mean(), win_26=(d[:, 2] > 0).mean(),
                         med_dIS_log=np.median(d[:, 0]), med_dOOS_log=np.median(d[:, 1]), med_d26_log=np.median(d[:, 2])))
    print(sym, time.time() - t0, flush=True)
df = pd.DataFrame(rows).round(3); df.to_csv("robust.csv", index=False)
pd.set_option("display.width", 200); print(df.to_string(index=False))
