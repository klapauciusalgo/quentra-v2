import numpy as np, pandas as pd
import slib as S
pd.set_option("display.width", 220)
for sym in ("BTCUSDT", "ETHUSDT"):
    a = S.Asset(sym)
    br, te, tx, tr, td, side = a.run(short=None)
    c = a.c; m = a.mask
    r = np.r_[0, c[1:] / c[:-1] - 1]
    flat = (side == 0) & m
    bear = np.r_[False, (~a.bull4 & ~a.bull1)[:-1]]  # state known at the previous close
    d = pd.DataFrame({"y": a.years, "r": r, "flat": flat, "bear": bear, "w55b": np.r_[False, a.w55bear[:-1]], "d200b": np.r_[False, a.d200bear[:-1]], "m": m})
    d = d[d.m]
    rows = []
    for y, g in d.groupby("y"):
        f = g[g.flat]
        rows.append({"year": y, "flat_time%": len(f) / len(g) * 100,
                     "asset_while_flat%": (np.prod(1 + f.r) - 1) * 100,
                     "flat&4h1h_bear_time%": (f.bear).mean() * 100,
                     "asset_flat&bear%": (np.prod(1 + f.r[f.bear]) - 1) * 100,
                     "asset_flat&notbear%": (np.prod(1 + f.r[~f.bear]) - 1) * 100,
                     "asset_flat&bear&D200bear%": (np.prod(1 + f.r[f.bear & f.d200b]) - 1) * 100})
    print(f"\n=== {sym}: what the market did while Aurelis was flat ===")
    print(pd.DataFrame(rows).round(1).to_string(index=False))
    # theoretical ceiling: perfect short of every flat & bear bar (no costs)
    f = d[d.flat & d.bear]
    print("ceiling: compounded short of all flat&bear bars (no costs, perfect):", round((np.prod(1 - f.r) - 1) * 100, 1), "%",
          "| same but only when D200 bear:", round((np.prod(1 - f.r[f.d200b]) - 1) * 100, 1), "%")
