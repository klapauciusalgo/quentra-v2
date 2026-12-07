import numpy as np, pandas as pd
import elaris_study as e, qlib as q, smc

def yearly(sym, sl, be, vt):
    p = dict(e.BASE, sl=sl, be=be)
    df, f = smc.features(sym, "1h"); df.attrs["sym"] = sym
    sp = smc.smc_spec(df, f, **p)
    br, te, tx, tr = q.run(df, sp["enter"], sp["exit_sig"], 1, sp["sl"], sp["tp"], sp["be"])
    if vt:
        size = e.vol_size(df, vt); scale = np.ones(len(br))
        for a, b in zip(te, tx): scale[a:b + 1] = size[a]
        br = br * scale
    s = pd.Series(br, index=df.tc.dt.tz_convert(None).to_numpy())["2020":]
    eq = (1 + s).cumprod()
    out = {}
    for y, g in s.groupby(s.index.year):
        ey = (1 + g).cumprod(); out[y] = (round((ey.iloc[-1] - 1) * 100, 1), round(((ey / np.maximum.accumulate(np.r_[1.0, ey.values][1:].clip(min=0)) .max() if False else ey / ey.cummax().clip(lower=1)) - 1).min() * 100, 1))
    return out

for sym in ("BTCUSDT", "ETHUSDT"):
    print(sym)
    for name, sl, be, vt in [("baseline", .08, .05, 0), ("v2 sl5 be4", .05, .04, 0), ("v2 + VT40", .05, .04, .4)]:
        print(f"  {name:12s}", "  ".join(f"{y}:{r:+.1f}/{d:.1f}" for y, (r, d) in yearly(sym, sl, be, vt).items()))
