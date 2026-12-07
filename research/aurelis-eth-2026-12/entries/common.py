"""Shared helpers for the Aurelis ETH entry-side research. Imports the engine-exact simulator read-only."""
import sys, os
HERE = os.path.dirname(os.path.abspath(__file__))
TL = os.path.join(HERE, "../../trailing-2026-12")
sys.path.insert(0, TL); os.chdir(TL)  # tlib uses relative imports
import tlib as T
from tlib import A, q
import numpy as np, pandas as pd
os.chdir(HERE)
SID = "pippo-30m-alpha"


def run(m, enter):
    df = m.df
    te, tx, tr = T.bt(df.open.to_numpy(), df.high.to_numpy(), df.low.to_numpy(), m.c, 1, enter, m.exit,
                      m.exit_b, m.use_b, m.sl, m.be, m.cfg["tp"], 0.0, 0.0, 0.0)
    keep = (df.t.iloc[te] >= m.start).to_numpy()
    return te[keep], tx[keep], tr[keep]


def summ(m, res):
    te, tx, tr = res
    yrs = m.df.t.iloc[te].dt.year.to_numpy()
    out = m.metrics(res)
    for y in range(2020, 2027):
        out[y] = (np.prod(1 + tr[yrs == y]) - 1) * 100
    out["is_"] = (np.prod(1 + tr[yrs < 2024]) - 1) * 100
    out["oos2425"] = (np.prod(1 + tr[(yrs >= 2024) & (yrs < 2026)]) - 1) * 100
    return out
