"""Calibrate Signal Radar tiers on history (SMC algos, 2020 -> now).

For every closed candle where an SMC algo is ARMED (regime + confluence OK and
the close still on the near side of the entry level), bucket the distance to
the level in ATR(14) and record whether the engine's entry fired within the
next HORIZON candles. Output: backend/data/radar_calibration.json.
Note: the live radar measures from the live price inside a forming candle;
this study measures from candle closes, a close approximation.
"""
import json, sys
import numpy as np, pandas as pd
import qlib as q
import smc

HORIZON = 6
ALGOS = {
    "pippo-30m-alpha": ("30m", dict(ent=36, ex=96, maj=100, reg="4h_1h", sl=0.05, be=0.03, tp=0.75)),
    "pippo-30m-scalp": ("30m", dict(ent=36, ex=96, maj=100, reg="4h_1h", sl=0.05, be=0.04, tp=0.75)),
    "pippo-1h-enhanced": ("1h", dict(ent=16, ex=48, maj=50, reg="4h", sl=0.08, be=0.05, tp=0.75)),
    "pippo-4h-original": ("4h", dict(ent=5, ex=5, maj=50, reg="4h", sl=0.15, be=0.0, tp=0.75)),
    "pippo-4h-original-vt": ("4h", dict(ent=5, ex=5, maj=50, reg="4h", sl=0.15, be=0.0, tp=0.75)),
    "pippo-30m-short-v2-a": ("30m", dict(ent=32, ex=48, maj=64, reg="bear_w_4h", sl=0.05, be=0.015, tp=0.12, direction=-1)),
    "pippo-30m-short-v2-b": ("30m", dict(ent=28, ex=48, maj=64, reg="bear_w", sl=0.05, be=0.025, tp=0.20, direction=-1)),
    "pippo-30m-short-v2-c": ("30m", dict(ent=32, ex=16, maj=64, reg="bear_w_4h", sl=0.06, be=0.025, tp=0.50, direction=-1)),
}
BUCKETS = (("tight", 0.0, 0.5), ("normal", 0.5, 1.0), ("early", 1.0, 2.0), ("far", 2.0, np.inf))


def study(sym, tf, p):
    df, f = smc.features(sym, tf)
    p = dict(p)
    d = p.pop("direction", 1)
    spec = smc.smc_spec(df, f, direction=d, **p)
    c = df.close.to_numpy()
    top_e, btm_e = smc.swing_levels(df, f, p["ent"])
    top_m, btm_m = smc.swing_levels(df, f, p["maj"])
    lvl, lvl_m = (top_e, top_m) if d == 1 else (btm_e, btm_m)
    a = q.atr(df.high.to_numpy(), df.low.to_numpy(), c, 14)
    reg = np.asarray(smc.regime(f, p["reg"]), bool) if not isinstance(smc.regime(f, p["reg"]), bool) else np.ones(len(c), bool)
    near_side = (c <= lvl) if d == 1 else (c >= lvl)
    armed = reg & ~np.isclose(lvl_m, lvl) & near_side & np.isfinite(lvl) & np.isfinite(a)
    gap = np.where(d == 1, lvl - c, c - lvl) / a
    # Only executed entries count, and only while the algo is flat (the
    # radar never evaluates an algo that already holds a position).
    _, te, tx, _ = q.run(df, **spec)
    enter = np.zeros(len(c), bool)
    enter[te] = True
    in_pos = np.zeros(len(c), bool)
    for a_i, b_i in zip(te, tx):
        in_pos[a_i:b_i] = True
    armed &= ~in_pos
    fut = np.zeros(len(c), bool)
    first = np.full(len(c), np.nan)
    for k in range(HORIZON, 0, -1):
        hit = np.r_[enter[k:], np.zeros(k, bool)]
        first = np.where(hit, k, first)
        fut |= hit
    since = (df.t >= pd.Timestamp("2020-01-01", tz="UTC")).to_numpy()
    out = {}
    for name, lo, hi in BUCKETS:
        m = armed & since & (gap >= lo) & (gap < hi)
        n = int(m.sum())
        out[name] = {"n": n, "hit_rate": round(float(fut[m].mean()), 4) if n else None,
                     "median_candles": float(np.nanmedian(first[m & fut])) if (m & fut).any() else None}
    return out


if __name__ == "__main__":
    result = {"horizon_candles": HORIZON, "method": __doc__.strip().splitlines()[0], "algos": {}}
    for sid, (tf, p) in ALGOS.items():
        result["algos"][sid] = {sym: study(sym, tf, p) for sym in ("BTCUSDT", "ETHUSDT")}
        for sym in ("BTCUSDT", "ETHUSDT"):
            r = result["algos"][sid][sym]
            print(f"{sid:22} {sym} " + " | ".join(f"{k}: {v['hit_rate']:.0%} (n={v['n']})" if v["hit_rate"] is not None else f"{k}: -" for k, v in r.items()))
    out = sys.argv[1] if len(sys.argv) > 1 else "/home/ubuntu/quentra/Quentra/backend/data/radar_calibration.json"
    json.dump(result, open(out, "w"), indent=2)
    print("written", out)
