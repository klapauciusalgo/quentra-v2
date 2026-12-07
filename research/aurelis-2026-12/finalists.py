"""Finalists on BTC and ETH, with perpetual funding charged on the full notional of leveraged trades."""
import numpy as np, pandas as pd
import alib as A
from alib import q

FUND_DIR = "../quant-2026-12"


def build(sym):
    df, f = A.feats(sym)
    c = df.close.to_numpy()
    L = {}
    lv = lambda n: L.setdefault(n, A.window_levels(df, n))
    top_m = lv(100)[0]
    entry = lambda ent=36, reg="4h_1h": A.cross_up(c, lv(ent)[0]) & ~np.isclose(top_m, lv(ent)[0]) & np.asarray(A.smc.regime(f, reg), bool)
    sx = lambda ex: A.cross_dn(c, lv(ex)[1]) & ~np.isclose(top_m, lv(ex)[1])
    fr = pd.read_parquet(f"{FUND_DIR}/funding_{sym}.parquet")
    fr["ft"] = pd.to_datetime(fr.fundingTime, unit="ms", utc=True).dt.as_unit("ns")
    left = df[["tc"]].copy(); left["tc"] = left.tc.dt.as_unit("ns")
    rate = pd.merge_asof(left, fr[["ft", "fundingRate"]].sort_values("ft"), left_on="tc", right_on="ft").fundingRate.fillna(0).to_numpy()
    macro = {"w55": np.nan_to_num(f["cw"] >= f["ma55_w"]).astype(bool), "d200": np.nan_to_num(f["cd"] >= f["sma200_d"]).astype(bool),
             "gc": np.nan_to_num(f["sma50_d"] >= f["sma200_d"]).astype(bool)}
    return dict(df=df, f=f, c=c, entry=entry, sx=sx, rate=rate / 16.0, macro=macro,
                reg4=np.nan_to_num(f["c4"] >= f["sma111_4"]).astype(bool), d50=np.nan_to_num(f["cd"] < f["sma50_d"]).astype(bool))


def evaluate(S, sym, macro=None, exA=96, be_b=0.0, sl_b=0.12, hold=1, szB=1.0, szA=1.0, fund=True):
    df = S["df"]; E0 = S["entry"]()
    if macro is None:
        br, te, tx, tr, ts = A.run(df, E0, S["sx"](exA), sl=0.05, be=0.03)
    else:
        M = S["macro"][macro]
        enter = E0 | (M & S["reg4"] & ~S["d50"]) if hold else E0
        br, te, tx, tr, ts = A.run(df, enter, S["sx"](exA), exit_b=S["d50"], use_b=M, sl=np.where(M, sl_b, 0.05),
                                   be=np.where(M, be_b, 0.03), size=np.where(M, szB, szA))
    if fund:  # perpetual funding on the full notional while a leveraged trade is open
        cost = np.zeros(len(br))
        for a, b, s in zip(te, tx, ts):
            if s > 1:
                cost[a + 1:b + 1] += s * S["rate"][a + 1:b + 1]
        br = br - cost
    return A.summary(df, br, tx, tr, sym)


CANDS = [("baseline (live)", dict(macro=None)),
         ("exit swing 192 only", dict(macro=None, exA=192)),
         ("1x gc adaptive", dict(macro="gc")),
         ("1x d200 adaptive", dict(macro="d200")),
         ("1x w55 adaptive", dict(macro="w55")),
         ("1.5x d200 bull", dict(macro="d200", szB=1.5)),
         ("1.5x gc bull", dict(macro="gc", szB=1.5)),
         ("1.5x w55 bull", dict(macro="w55", szB=1.5)),
         ("1.25x d200 bull", dict(macro="d200", szB=1.25)),
         ("2x d200 bull", dict(macro="d200", szB=2.0))]

if __name__ == "__main__":
    pd.set_option("display.width", 300)
    cols = ["cand", "sym", "total", "cagr", "mdd", "calmar", "is_calmar", "oos_calmar", "trades", "beat_up", "beat_dn", "beat_yrs",
            "y20", "y21", "y22", "y23", "y24", "y25", "y26"]
    out = []
    for sym in ("BTCUSDT", "ETHUSDT"):
        S = build(sym)
        for name, kw in CANDS:
            r = evaluate(S, sym, **kw); r.update(cand=name, sym=sym[:3]); out.append(r)
        print(sym, "B&H", {k: round(v, 1) for k, v in A.bh_yearly(sym).items()}, flush=True)
    d = pd.DataFrame(out); d.to_csv("final.csv", index=False)
    print(d[cols].round(1).to_string(index=False))
