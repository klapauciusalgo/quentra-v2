"""Elaris (pippo-1h-enhanced) improvement study.

Baseline = engine config: 1H, entry swing 16, exit swing 48, major 50, regime 4H close >= SMA111,
SL 8%, breakeven at +5% -> +0.2%, TP 75%, fee 0.09%/side. Metrics are mark-to-market.
IS = 2020-2023 (selection), OOS = 2024-2026-12 (verification only).
"""
import json, sys, itertools
import numpy as np, pandas as pd
sys.path.insert(0, "../quant-2026-12")
import qlib as q
q.KL = "/tmp/claude-1000/-home-ubuntu/f28be248-cc0d-4ad4-8d43-7c482c8fdb69/scratchpad/klines"  # Binance candles from 2017 (warm-up before 2020)
import smc

BASE = dict(ent=16, ex=48, maj=50, reg="4h", sl=0.08, be=0.05, tp=0.75)


def vol_size(df, target, lookback=30):
    d1 = q.load(df.attrs["sym"], "1d")
    r = np.log(d1.close).diff()
    vol = (r.rolling(lookback).std() * np.sqrt(365)).to_numpy()
    v = q.align(d1, vol, df)
    return np.clip(target / v, 0, 1)


def simulate(sym, regime_exit=False, trail_k=0.0, vt=0.0, max_hold=0, reg_override=None, **kw):
    p = dict(BASE); p.update(kw)
    df, f = smc.features(sym, "1h"); df.attrs["sym"] = sym
    spec = smc.smc_spec(df, f, **p)
    if reg_override is not None:
        _, lvl_x = None, None
        spec["enter"] &= reg_override(f)
    if regime_exit:
        bull = np.asarray(smc.regime(f, "4h"), bool)
        spec["exit_sig"] |= ~bull
    ta = None
    if trail_k:
        h4 = q.load(sym, "4h"); ta = q.align(h4, q.atr(h4.high.to_numpy(), h4.low.to_numpy(), h4.close.to_numpy(), 14), df)
    br, te, tx, tr = q.run(df, spec["enter"], spec["exit_sig"], 1, spec["sl"], spec["tp"], spec["be"],
                           trail_atr=ta, trail_k=trail_k, max_hold=max_hold)
    if vt:
        size = vol_size(df, vt)
        scale = np.ones(len(br))
        for a, b in zip(te, tx):
            scale[a:b + 1] = size[a] if size[a] == size[a] else 1.0
        br = br * scale
        tr = tr * scale[te]
    return {k: q.metrics(df.tc, br, tx, tr, s, e) for k, (s, e) in
            {"is": (q.IS_START, q.IS_END), "oos": (q.OOS_START, q.OOS_END), "full": (q.IS_START, q.OOS_END)}.items()}


def row(name, sym="BTCUSDT", **kw):
    m = simulate(sym, **kw)
    out = {"variant": name, "sym": sym[:3]}
    for k in ("is", "oos", "full"):
        out.update({f"{k}_cagr": m[k]["cagr"] * 100, f"{k}_mdd": m[k]["mdd"] * 100, f"{k}_calmar": m[k]["calmar"],
                    f"{k}_sharpe": m[k]["sharpe"]})
    out.update({"trades": m["full"]["trades"], "win": m["full"]["win"] * 100, "pf": m["full"]["pf"],
                "total": m["full"]["total"] * 100})
    return out


w55 = lambda f: np.asarray(f["cw"] >= f["ma55_w"], bool)

VARIANTS = [("baseline", {})]
VARIANTS += [(f"ent={v}", {"ent": v}) for v in (8, 12, 20, 24, 32)]
VARIANTS += [(f"ex={v}", {"ex": v}) for v in (24, 36, 72, 96, 120)]
VARIANTS += [(f"sl={v}", {"sl": v}) for v in (0.05, 0.06, 0.10, 0.12, 0.0)]
VARIANTS += [(f"be={v}", {"be": v}) for v in (0.0, 0.03, 0.04, 0.07, 0.10, 0.15)]
VARIANTS += [(f"reg={v}", {"reg": v}) for v in ("none", "4h_1h", "d200", "4h_d200")]
VARIANTS += [("reg+weeklyMA55", {"reg_override": w55})]
VARIANTS += [("regime_exit", {"regime_exit": True})]
VARIANTS += [(f"trail4hATRx{k}", {"trail_k": k}) for k in (3, 4, 5, 6, 8)]
VARIANTS += [(f"voltarget={v}", {"vt": v}) for v in (0.3, 0.4, 0.5, 0.6)]
VARIANTS += [(f"max_hold={v}h", {"max_hold": v}) for v in (240, 480)]

if __name__ == "__main__":
    rows = []
    for sym in ("BTCUSDT", "ETHUSDT"):
        for name, kw in VARIANTS:
            rows.append(row(name, sym, **kw))
    df = pd.DataFrame(rows)
    df.to_csv("one_factor.csv", index=False)
    pd.set_option("display.width", 250)
    cols = ["variant", "sym", "is_cagr", "is_mdd", "is_calmar", "oos_cagr", "oos_mdd", "oos_calmar", "full_calmar", "full_sharpe", "trades", "win", "pf"]
    print(df[cols].round(2).to_string(index=False))
