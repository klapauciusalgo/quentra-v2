import itertools, time, sys
import numpy as np, pandas as pd
import slib as S

rows = []
t0 = time.time()
for sym in ("BTCUSDT", "ETHUSDT"):
    a = S.Asset(sym)
    base = {p: S.stats(a, a.run(short=None), p) for p in (None, "is", "oos")}
    rows.append(dict(sym=sym[:3], cfg="LONG ONLY (live Aurelis)", **{f"{k}_{p or 'full'}": v for p, st in base.items() for k, v in st.items()}))
    nz = lambda x: np.nan_to_num(x).astype(bool)
    MACRO = {
        "none": None,
        "w55bear": a.w55bear,
        "d200bear": a.d200bear,
        "d200bear_mom90neg": nz(a.d200bear & (a.mom90 < 0)),
        "d200bear_mom90<-20": nz(a.d200bear & (a.mom90 < -0.2)),
        "w55bear_d200bear": nz(a.w55bear & a.d200bear),
    }
    for ent, ex, mname in itertools.product((16, 24, 36, 48), (48, 96, 192), MACRO):
        sig = a.short_signals(ent=ent, ex=ex, macro=MACRO[mname])
        for sl, be, tp in itertools.product((0.03, 0.05, 0.08), (0.0, 0.02, 0.03), (0.10, 0.20, 0.75)):
            res = a.run(short=sig, s_sl=sl, s_be=be, s_tp=tp)
            r = dict(sym=sym[:3], cfg=f"ent{ent}|ex{ex}|{mname}|sl{sl}|be{be}|tp{tp}", ent=ent, ex=ex, macro=mname, sl=sl, be=be, tp=tp)
            for p in (None, "is", "oos"):
                r.update({f"{k}_{p or 'full'}": v for k, v in S.stats(a, res, p).items()})
            rows.append(r)
    print(sym, "done", len(rows), f"{time.time()-t0:.0f}s", flush=True)
pd.DataFrame(rows).to_csv("grid.csv", index=False)
print("saved", len(rows))
