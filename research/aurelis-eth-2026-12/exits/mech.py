"""Mechanism check for the breakeven trigger: normal-mode trades by max favourable excursion (MFE) bucket, all years.
Uses the baseline trade list (BE at +3%). Shows what happens to trades that reached +2..3% but not +3%."""
import numpy as np, pandas as pd, elib as E
pd.set_option("display.width", 250)
for sym in ("ETHUSDT", "BTCUSDT"):
    m = E.M2(sym)
    b = m.sim(); a = m.sim(be=0.025)
    full = b; b = b[b.strong == 0].copy()
    bins = [-1, 0.01, 0.02, 0.025, 0.03, 0.04, 0.06, 0.1, 10]
    b["mfe_b"] = pd.cut(b.mfe, bins)
    print(sym, "normal-mode trades, baseline, by MFE bucket (IS = entry 2020-23)")
    print(b.groupby(["mfe_b", b.year < 2024], observed=True).r.agg(["size", "mean", "sum"]).round(3).to_string())
    # trade-by-trade diff
    j = full.set_index("te")[["r", "year", "mfe"]].join(a.set_index("te")[["r"]], rsuffix="_be25", how="outer")
    d = j[(j.r - j.r_be25).abs().fillna(1) > 1e-9]
    print(sym, "trades that differ (te index): n=", len(d), "IS n=", (d.year < 2024).sum())
    both = d.dropna()
    print("same entry, different result (direct BE effect): n=%d, IS sum %.3f, OOS sum %.3f; entries only in one variant: base %d, be2.5 %d" % (
        len(both), (both.r_be25 - both.r)[both.year < 2024].sum(), (both.r_be25 - both.r)[both.year >= 2024].sum(), d.r_be25.isna().sum(), d.r.isna().sum()))
    print(both.round(4).to_string())
