"""Validate the simulator against the live ledgers and decompose results by exit type / mode / year."""
import numpy as np, pandas as pd, elib as E
pd.set_option("display.width", 200)
NAMES = {1: "stop", 2: "breakeven", 3: "tp", 4: "struct96", 5: "sb_sma50", 6: "time"}
for sym in ("ETHUSDT", "BTCUSDT"):
    m = E.M2(sym)
    print(sym, "validate (ledger, sim, common, diffs):", m.validate(m.run()))
    tt = m.sim()
    a = m.run(); assert np.allclose(a[2], tt.r.to_numpy()), "elib != tlib"
    print({k: round(v, 1) for k, v in E.metrics(m, tt).items()})
    tt["exit"] = tt.type.map(NAMES); tt["lr"] = np.log1p(tt.r)
    g = tt.groupby(["year", "exit"]).agg(n=("r", "size"), sum_logret_pct=("lr", lambda v: v.sum() * 100)).unstack("exit").round(1)
    print(g.fillna(0))
    g2 = tt.groupby(["year", "strong"]).agg(n=("r", "size"), comp=("r", lambda v: (np.prod(1 + v) - 1) * 100)).unstack("strong").round(1)
    print(g2.fillna(0))
    tt.to_csv(f"trades_base_{sym[:3]}.csv", index=False)
    if sym == "ETHUSDT":
        print(tt[tt.year >= 2025][["entry", "exit_t", "r", "exit", "strong", "mae", "mfe", "bars", "vol30"]].round(3).to_string())
