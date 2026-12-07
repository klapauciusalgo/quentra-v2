"""Combine the entry finding (mom30 gate, agent A) with the exit findings (breakeven 2.5%, ETH exit swing 144, agent B)."""
import sys, itertools
import numpy as np, pandas as pd
R = "/home/ubuntu/quentra/Quentra/research"
for p in ("aurelis-eth-2026-12/exits", "trailing-2026-12", "aurelis-2026-12", "quant-2026-12"): sys.path.insert(0, f"{R}/{p}")
import elib as E
from alib import q
pd.set_option("display.width", 260)
rows = []
for sym in ("ETHUSDT", "BTCUSDT"):
    m = E.M2(sym)
    d1 = m.d1; cl = d1.close.to_numpy()
    mom30 = q.align(d1, cl / np.r_[np.full(30, np.nan), cl[:-30]] - 1, m.df)
    def gate(thr):
        return m.enter & np.nan_to_num(mom30 >= thr).astype(bool) if thr is not None else m.enter
    for thr, be, ex in itertools.product((None, -0.08, -0.10, -0.12), (0.03, 0.0275, 0.025, 0.0225), (96, 144)):
        if sym == "BTCUSDT" and ex != 96:
            continue
        tt = m.sim(be=be, ex=ex, enter=gate(thr))
        r = E.metrics(m, tt); r.update(sym=sym[:3], mom30=thr, be=be, ex=ex); rows.append(r)
d = pd.DataFrame(rows); d.to_csv("combine.csv", index=False)
cols = ["sym", "mom30", "be", "ex", "n", "total", "IS", "OOS", "y2026", "ddc", "ddm", "y20", "y21", "y22", "y23", "y24", "y25", "y26"]
for s in ("ETH", "BTC"):
    print(f"\n===== {s}"); print(d[d.sym == s][cols].round(1).to_string(index=False))
