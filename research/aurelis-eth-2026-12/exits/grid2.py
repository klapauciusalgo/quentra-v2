"""2-D/3-D grid of normal-mode risk parameters (stop, breakeven trigger, breakeven lock, ATR stop/BE) on ETH and BTC.
Selection is done on IS (2020-2023) only; OOS/2026 are reported for checking."""
import numpy as np, pandas as pd, elib as E, itertools, time
G = []
for sl, be, bel in itertools.product((0.03, 0.035, 0.04, 0.045, 0.05, 0.06, 0.07), (0.0, 0.015, 0.02, 0.025, 0.03, 0.035, 0.04, 0.05, 0.06),
                                     (-0.01, 0.0, 0.002, 0.005)):
    if be == 0 and bel != 0.002: continue
    G.append(dict(sl=sl, be=be, bel=bel))
for k, lo, hi in itertools.product((0.75, 1.0, 1.25, 1.5, 2.0, 2.5, 3.0), (0.0, 0.025, 0.03, 0.04), (0.06, 0.08, 1.0)):
    for be in (0.025, 0.03):
        G.append(dict(atr_k=k, atr_min=lo, atr_max=hi, be=be))
for k, lo in itertools.product((0.5, 0.75, 1.0, 1.25, 1.5, 2.0), (0.0, 0.02, 0.025)):
    G.append(dict(be_atr_k=k, be_min=lo, be_max=1.0))
rows = []
for sym in ("ETHUSDT", "BTCUSDT"):
    m = E.M2(sym); t0 = time.time()
    for p in G:
        rows.append(dict(sym=sym[:3], key=str(p), **p, **E.metrics(m, m.sim(**p))))
    print(sym, time.time() - t0, flush=True)
df = pd.DataFrame(rows); df.to_csv("grid2.csv", index=False)
