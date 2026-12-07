"""Round 3: wider grid, daily-return matrix for every config so selection rules
and walk-forward portfolios can be evaluated without re-running backtests."""
import itertools, json, time
import numpy as np, pandas as pd
import qlib as q
import search

SYMS = ("BTCUSDT", "ETHUSDT")
DAYS = pd.date_range("2018-01-01", "2026-12-02", freq="D")


def fam_pullback(df, ind, trend_f, trend_s, rsi_n, rsi_x, k):
    """Buy a dip inside an established uptrend; exit on ATR trail or trend break."""
    c = df.close.to_numpy()
    up = q.ema(c, trend_f) > q.ema(c, trend_s)
    r = q.rsi(c, rsi_n)
    return dict(enter=up & (r < rsi_x), exit_sig=~up, trail_atr=ind["atr14"], trail_k=k)


def fam_keltner(df, ind, n, mult, reg, k):
    c = df.close.to_numpy()
    mid = q.ema(c, n)
    upper = mid + mult * ind["atr14"]
    return dict(enter=(c > upper) & search.regime(reg, df, ind), exit_sig=c < mid, trail_atr=ind["atr14"], trail_k=k)


def fam_funding(df, ind, thr, trend, hold_exit):
    """Contrarian: crowded shorts (negative funding) in a non-bear regime."""
    c = df.close.to_numpy()
    fr = ind["fund"]
    ok = search.regime(trend, df, ind)
    enter = (fr < -thr) & ok
    exit_ = fr > hold_exit
    return dict(enter=enter, exit_sig=exit_, trail_atr=ind["atr14"], trail_k=3.0)


FAMILY = dict(search.FAMILY, pullback=fam_pullback, keltner=fam_keltner, funding=fam_funding)


def grid():
    yield from search.grid()
    for tf in ("4h", "1d"):
        for tfast, tslow, n, x, k in itertools.product((20, 50), (100, 200), (2, 3, 5, 14), (10, 20, 30, 40), (2.5, 4)):
            if tfast < tslow:
                yield "pullback", tf, dict(trend_f=tfast, trend_s=tslow, rsi_n=n, rsi_x=x, k=k)
        for n, mult, reg, k in itertools.product((20, 50, 100), (1.5, 2.0, 3.0), ("none", "d200", "w55"), (0, 3)):
            yield "keltner", tf, dict(n=n, mult=mult, reg=reg, k=k)
    for tf in ("4h", "1d"):
        for thr, trend, hx in itertools.product((0.00005, 0.0001, 0.0002), ("none", "d200", "sma100"), (0.0001, 0.0003)):
            yield "funding", tf, dict(thr=thr, trend=trend, hold_exit=hx)


def to_daily(df, br):
    s = pd.Series(br, index=df.tc.dt.tz_convert(None).to_numpy())
    return ((1 + s).resample("1D").prod() - 1).reindex(DAYS).fillna(0).to_numpy(np.float32)


if __name__ == "__main__":
    configs = list(grid())
    print(f"{len(configs)} configs x 2 assets = {2 * len(configs)} backtests", flush=True)
    meta, mats = [], {s: np.zeros((len(configs), len(DAYS)), np.float32) for s in SYMS}
    trades = {s: np.zeros(len(configs), np.int32) for s in SYMS}
    t0 = time.time()
    for i, (fam, tf, params) in enumerate(configs):
        meta.append({"family": fam, "tf": tf, "params": json.dumps(params)})
        for sym in SYMS:
            df, ind = search.data(sym, tf)
            spec = FAMILY[fam](df, ind, **params)
            spec["enter"] = np.nan_to_num(spec["enter"]).astype(bool)
            spec["exit_sig"] = np.nan_to_num(spec["exit_sig"]).astype(bool)
            br, te, tx, tr = q.run(df, **spec)
            mats[sym][i] = to_daily(df, br)
            trades[sym][i] = int((df.tc.iloc[tx] >= pd.Timestamp("2018-01-01", tz="UTC")).sum()) if len(tx) else 0
        if i % 250 == 0:
            print(f"{i}/{len(configs)} {time.time() - t0:.0f}s", flush=True)
    m = pd.DataFrame(meta)
    m["btc_trades"] = trades["BTCUSDT"]
    m["eth_trades"] = trades["ETHUSDT"]
    m.to_parquet("r3_meta.parquet", index=False)
    np.savez_compressed("r3_daily.npz", btc=mats["BTCUSDT"], eth=mats["ETHUSDT"], days=DAYS.astype("int64").to_numpy())
    print(f"done {len(configs)} configs in {time.time() - t0:.0f}s", flush=True)
