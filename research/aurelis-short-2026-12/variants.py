import itertools, numpy as np, pandas as pd
import slib as S
from alib import bh_yearly
pd.set_option("display.width", 250)
rows = []
for sym in ("BTCUSDT", "ETHUSDT"):
    a = S.Asset(sym)
    sig = a.short_signals(ent=48, ex=192, macro=a.w55bear)
    configs = [("LONG ONLY (live)", dict(short=None))]
    for flip, trail in itertools.product((False, True), (0.0, 0.06, 0.10, 0.15)):
        configs.append((f"+short flip={int(flip)} trail={trail}", dict(short=sig, s_sl=0.05, s_be=0.03, s_tp=0.75, flip=flip, s_trail=trail)))
    configs.append(("+short flip=1 trail=0.10 NO funding", dict(short=sig, s_sl=0.05, s_be=0.03, s_tp=0.75, flip=True, s_trail=0.10, funding=False)))
    for name, kw in configs:
        res = a.run(**kw)
        r = dict(sym=sym[:3], cfg=name)
        for p in (None, "is", "oos"):
            st = S.stats(a, res, p)
            r.update({f"{k}_{p or 'full'}": v for k, v in st.items()})
        y = S.yearly(a, res); bh = bh_yearly(sym)
        r.update({f"y{yy%100}": y[yy] for yy in y})
        r["beat_yrs"] = sum(y[yy] > bh[yy] for yy in y if yy in bh)
        rows.append(r)
d = pd.DataFrame(rows)
cols = ["sym", "cfg", "total_full", "cagr_full", "mdd_full", "calmar_is", "calmar_oos", "L_n_full", "S_n_full", "S_win_full", "S_pf_full", "beat_yrs", "y20", "y21", "y22", "y23", "y24", "y25", "y26"]
print(d[cols].round(1).to_string(index=False))
d.to_csv("variants.csv", index=False)
