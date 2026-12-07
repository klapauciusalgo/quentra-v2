"""Combination grid: exit swing length x breakeven trigger x stop mode (fixed % or 4H-ATR multiple), ETH and BTC."""
import numpy as np, pandas as pd, elib as E, itertools
rows = []
for sym in ("ETHUSDT", "BTCUSDT"):
    m = E.M2(sym)
    tt = m.sim(); x = (m.atr4 / m.c)[tt.te]
    print(sym, "4H ATR/price at entries: median %.4f  p10 %.4f p90 %.4f" % tuple(np.nanpercentile(x, [50, 10, 90])),
          " 2026 median %.4f" % np.nanmedian(x[tt.year == 2026]))
    for ex, be, st in itertools.product((96, 120, 144, 168, 192, 240), (0.02, 0.025, 0.03), ("sl5", "atr1", "atr1.5", "atr2")):
        p = dict(ex=ex, be=be)
        if st != "sl5": p["atr_k"] = float(st[3:])
        rows.append(dict(sym=sym[:3], ex=ex, be=be, stop=st, **E.metrics(m, m.sim(**p))))
df = pd.DataFrame(rows); df.to_csv("grid3.csv", index=False)
pd.set_option("display.width", 250); pd.set_option("display.max_rows", 300)
for s in ("ETH", "BTC"):
    for c in ("IS", "OOS", "y2026", "ddm"):
        print(s, c); print(df[df.sym == s].pivot_table(index=["stop", "be"], columns="ex", values=c).round(0).to_string())
