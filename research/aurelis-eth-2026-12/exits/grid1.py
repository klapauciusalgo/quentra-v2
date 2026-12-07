"""One-factor sweeps of exit / risk / sizing parameters on ETH and BTC (all else = live config)."""
import numpy as np, pandas as pd, elib as E, time
rows = []
SW = [("sl", v) for v in (0.03, 0.035, 0.04, 0.045, 0.05, 0.055, 0.06, 0.07, 0.08, 0.10)] + \
     [("be", v) for v in (0.0, 0.015, 0.02, 0.025, 0.03, 0.035, 0.04, 0.05, 0.06, 0.08)] + \
     [("bel", v) for v in (-0.02, -0.01, 0.0, 0.002, 0.005, 0.01, 0.015)] + \
     [("ex", v) for v in (48, 72, 96, 120, 144, 192, 240)] + \
     [("tp", v) for v in (0.15, 0.2, 0.3, 0.5, 0.75, 1.0, 0.0)] + \
     [("maxbars", v) for v in (0, 24, 48, 96, 144, 192, 336, 672)] + \
     [("atr_k", v) for v in (0.75, 1.0, 1.25, 1.5, 2.0, 2.5, 3.0)] + \
     [("strong", False)] + [("mom_thr", v) for v in (0.1, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5)] + \
     [("sb_sl", v) for v in (0.05, 0.08, 0.10, 0.12, 0.15, 0.20)] + \
     [("sb_exit", v) for v in ("sma20", "ema21", "sma50", "ema50", "sma100", "sma200", 96, 192)] + \
     [("sb_be", v) for v in (0.0, 0.03, 0.05, 0.08, 0.10)] + [("sb_need200", False)] + \
     [("sb_maxbars", v) for v in (0, 480, 960, 1440)]
SZ = [("vol", v) for v in (0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 1.0)] + [("streak", (n, f)) for n in (2, 3, 4) for f in (0.5, 0.25)] + \
     [("dd", (x, f)) for x in (0.08, 0.12, 0.16, 0.2, 0.25) for f in (0.5,)]
for sym in ("ETHUSDT", "BTCUSDT"):
    m = E.M2(sym); t0 = time.time()
    for k, v in SW:
        tt = m.sim(**{k: v}); rows.append(dict(sym=sym[:3], param=k, val=str(v), **E.metrics(m, tt)))
    tt = m.sim(); r = tt.r.to_numpy()
    for k, v in SZ:
        if k == "vol": s = E.size_vol(tt, v)
        elif k == "streak": s = E.size_streak(r, *v)
        else: s = E.size_dd(r, np.ones(len(r)), *v)
        rows.append(dict(sym=sym[:3], param="size_" + k, val=str(v), avg_size=s.mean(), **E.metrics(m, tt, s)))
    print(sym, "done", time.time() - t0, flush=True)
df = pd.DataFrame(rows); df.to_csv("grid1.csv", index=False)
pd.set_option("display.width", 250); pd.set_option("display.max_rows", 500)
cols = ["param", "val", "n", "total", "IS", "OOS", "y2026", "ddc", "ddm", "y20", "y21", "y22", "y23", "y24", "y25", "n26", "avg_size"]
for s in ("ETH", "BTC"):
    print(s); print(df[df.sym == s][cols].round(1).to_string(index=False))
