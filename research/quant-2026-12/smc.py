"""SMC structure family: the Quentra engine's swing logic ported to the research backtester.

Engine rules reproduced (live_signal_engine.on_kline_closed):
  * swing tops/bottoms via the LuxAlgo-style state machine (compute_swings_arr)
  * entry  (LONG): close crosses above the latest entry-swing top, regime OK,
                   major swing level != entry swing level (confluence)
  * exit   (LONG): close crosses below the latest exit-swing bottom (+ confluence)
  * protection: fixed SL %, breakeven at +x% -> entry +0.2%, TP %
  * regimes: 4H close >= SMA111, 1H close >= EMA50, weekly close >= MA55
SHORT mirrors it with bottoms/tops and bearish regimes.
"""
import itertools, json, sys, time
import numpy as np, pandas as pd
import qlib as q

sys.path.insert(0, "/home/ubuntu/quentra/Quentra/backend")
from live_signal_engine import compute_swings_arr  # the engine's own implementation

SYMS = ("BTCUSDT", "ETHUSDT")
DAYS = pd.date_range("2018-01-01", "2026-12-02", freq="D")
_cache = {}


def last_level(arr):
    s = pd.Series(np.where(arr > 0, arr, np.nan)).ffill()
    return s.to_numpy()


def features(sym, tf):
    if (sym, tf) in _cache:
        return _cache[(sym, tf)]
    df = q.load(sym, tf)
    c = df.close.to_numpy()
    h4, h1, w1, d1 = q.load(sym, "4h"), q.load(sym, "1h"), q.load(sym, "1w"), q.load(sym, "1d")
    f = {
        "c4": q.align(h4, h4.close.to_numpy(), df), "sma111_4": q.align(h4, q.sma(h4.close.to_numpy(), 111), df),
        "c1": q.align(h1, h1.close.to_numpy(), df), "ema50_1": q.align(h1, q.ema(h1.close.to_numpy(), 50), df),
        "cw": q.align(w1, w1.close.to_numpy(), df), "ma55_w": q.align(w1, q.sma(w1.close.to_numpy(), 55), df),
        "cd": q.align(d1, d1.close.to_numpy(), df), "sma200_d": q.align(d1, q.sma(d1.close.to_numpy(), 200), df),
        "swings": {},
    }
    _cache[(sym, tf)] = (df, f)
    return df, f


def swing_levels(df, f, n):
    if n not in f["swings"]:
        top, btm = compute_swings_arr(df.high.to_numpy(), df.low.to_numpy(), n)
        f["swings"][n] = (last_level(top), last_level(btm))
    return f["swings"][n]


def regime(f, name):
    if name == "none":
        return True
    bull4 = f["c4"] >= f["sma111_4"]
    if name == "4h":
        return bull4
    if name == "4h_1h":
        return bull4 & (f["c1"] >= f["ema50_1"])
    if name == "d200":
        return f["cd"] >= f["sma200_d"]
    if name == "4h_d200":
        return bull4 & (f["cd"] >= f["sma200_d"])
    # short-side regimes
    bearw = f["cw"] < f["ma55_w"]
    if name == "bear_w":
        return bearw
    if name == "bear_w_4h":
        return bearw & ~bull4
    raise ValueError(name)


def smc_spec(df, f, ent, ex, maj, reg, sl, be, tp, direction=1):
    c = df.close.to_numpy()
    prev = np.r_[np.nan, c[:-1]]
    top_e, btm_e = swing_levels(df, f, ent)
    top_x, btm_x = swing_levels(df, f, ex)
    top_m, btm_m = swing_levels(df, f, maj)
    if direction == 1:
        lvl_e, lvl_x, lvl_m = top_e, btm_x, top_m
        enter = (c > lvl_e) & (prev <= lvl_e)
        exit_ = (c < lvl_x) & (prev >= lvl_x)
    else:
        lvl_e, lvl_x, lvl_m = btm_e, top_x, btm_m
        enter = (c < lvl_e) & (prev >= lvl_e)
        exit_ = (c > lvl_x) & (prev <= lvl_x)
    enter &= ~np.isclose(lvl_m, lvl_e) & regime(f, reg)
    exit_ &= ~np.isclose(lvl_m, lvl_x)
    return dict(enter=np.nan_to_num(enter).astype(bool), exit_sig=np.nan_to_num(exit_).astype(bool),
                direction=direction, sl=sl, be=be, tp=tp)


def grid():
    for tf, ent, ex, maj, reg, sl, be in itertools.product(
            ("30m", "1h", "4h"), (5, 10, 16, 24, 36), (5, 16, 24, 48, 96), (50, 100),
            ("none", "4h", "4h_1h", "d200"), (0.05, 0.08, 0.15), (0.0, 0.03, 0.05)):
        yield dict(tf=tf, ent=ent, ex=ex, maj=maj, reg=reg, sl=sl, be=be, tp=0.75, direction=1)
    for tf, ent, ex, reg, sl, be in itertools.product(
            ("30m", "1h", "4h"), (16, 28, 32, 48), (16, 48), ("bear_w", "bear_w_4h"), (0.05, 0.08), (0.015, 0.03)):
        yield dict(tf=tf, ent=ent, ex=ex, maj=64, reg=reg, sl=sl, be=be, tp=0.2, direction=-1)


def to_daily(df, br):
    s = pd.Series(br, index=df.tc.dt.tz_convert(None).to_numpy())
    return ((1 + s).resample("1D").prod() - 1).reindex(DAYS).fillna(0).to_numpy(np.float32).astype(np.float16)


if __name__ == "__main__":
    configs = list(grid())
    print(f"{len(configs)} SMC configs x 2 assets = {2 * len(configs)} backtests", flush=True)
    mats = {s: np.zeros((len(configs), len(DAYS)), np.float16) for s in SYMS}
    ntr = {s: np.zeros(len(configs), np.int32) for s in SYMS}
    t0 = time.time()
    for i, cfg in enumerate(configs):
        p = dict(cfg)
        tf = p.pop("tf")
        for sym in SYMS:
            df, f = features(sym, tf)
            br, te, tx, tr = q.run(df, **smc_spec(df, f, **p))
            mats[sym][i] = to_daily(df, br)
            ntr[sym][i] = int((df.tc.iloc[tx] >= pd.Timestamp("2018-01-01", tz="UTC")).sum()) if len(tx) else 0
        if i % 500 == 0:
            print(f"{i}/{len(configs)} {time.time() - t0:.0f}s", flush=True)
    meta = pd.DataFrame([{"family": "smc" if c["direction"] == 1 else "smc_short", "tf": c["tf"],
                          "params": json.dumps({k: v for k, v in c.items() if k != "tf"})} for c in configs])
    meta["btc_trades"], meta["eth_trades"] = ntr["BTCUSDT"], ntr["ETHUSDT"]
    meta.to_parquet("smc_meta.parquet", index=False)
    np.savez_compressed("smc_daily.npz", btc=mats["BTCUSDT"], eth=mats["ETHUSDT"], days=DAYS.astype("int64").to_numpy())
    print(f"done {len(configs)} in {time.time() - t0:.0f}s", flush=True)
