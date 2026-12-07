"""Per-year anatomy of the baseline (normal-mode and strong-bull trades), ETH and BTC."""
import numpy as np, pandas as pd
pd.set_option("display.width", 250)
for s in ("ETH", "BTC"):
    t = pd.read_csv(f"trades_base_{s}.csv")
    g = t.groupby("year")
    out = pd.DataFrame({
        "n": g.size(), "n_strong": g.strong.sum(),
        "comp%": g.r.apply(lambda v: (np.prod(1 + v) - 1) * 100),
        "full_stops": g.type.apply(lambda v: (v == 1).sum()),
        "stops_comp%": g.apply(lambda d: (np.prod(1 + d.r[d.type == 1]) - 1) * 100),
        "struct_loss_comp%": g.apply(lambda d: (np.prod(1 + d.r[(d.type == 4) & (d.r < 0)]) - 1) * 100),
        "sb_loss_comp%": g.apply(lambda d: (np.prod(1 + d.r[(d.type == 5) & (d.r < 0)]) - 1) * 100),
        "BE_exits": g.type.apply(lambda v: (v == 2).sum()),
        "winners>3%": g.r.apply(lambda v: (v > 0.03).sum()),
        "winners_comp%": g.r.apply(lambda v: (np.prod(1 + v[v > 0.03]) - 1) * 100),
        "best%": g.r.max() * 100,
        "stop_mfe_med%": g.apply(lambda d: d.mfe[d.type == 1].median() * 100),
        "be_mfe_med%": g.apply(lambda d: d.mfe[d.type == 2].median() * 100),
        "vol30_med": g.vol30.median(),
    }).round(1)
    print(s); print(out.to_string()); print()
