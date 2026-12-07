"""Grid search across strategy families. Selection uses in-sample (2020-2023) only."""
import itertools, sys, time, json
import numpy as np, pandas as pd
import qlib as q

SYMS = ("BTCUSDT", "ETHUSDT")
CACHE = {}


def data(sym, tf):
    key = (sym, tf)
    if key not in CACHE:
        df = q.load(sym, tf)
        c, h, l = df.close.to_numpy(), df.high.to_numpy(), df.low.to_numpy()
        d1 = q.load(sym, "1d")
        w1 = q.load(sym, "1w")
        ind = {
            "atr14": q.atr(h, l, c, 14),
            "w55": q.align(w1, q.sma(w1.close.to_numpy(), 55), df),
            "wclose": q.align(w1, w1.close.to_numpy(), df),
            "d200": q.align(d1, q.sma(d1.close.to_numpy(), 200), df),
            "dclose": q.align(d1, d1.close.to_numpy(), df),
            "fund": q.funding(sym, df, 72),
        }
        CACHE[key] = (df, ind)
    return CACHE[key]


def regime(name, df, ind):
    c = df.close.to_numpy()
    if name == "none":
        return np.ones(len(c), bool)
    if name == "w55":
        return ind["wclose"] >= ind["w55"]
    if name == "d200":
        return ind["dclose"] >= ind["d200"]
    if name.startswith("sma"):
        return c >= q.sma(c, int(name[3:]))
    raise ValueError(name)


# ------------------------------------------------------------ families
def fam_donchian(df, ind, N, M, reg, k, direction=1):
    c, h, l = df.close.to_numpy(), df.high.to_numpy(), df.low.to_numpy()
    if direction == 1:
        enter = (c > q.hh(h, N)) & regime(reg, df, ind)
        exit_ = c < q.ll(l, M)
    else:
        enter = (c < q.ll(l, N)) & ~(ind["wclose"] >= ind["w55"])
        exit_ = c > q.hh(h, M)
    return dict(enter=enter, exit_sig=exit_, direction=direction, trail_atr=ind["atr14"], trail_k=k)


def fam_ema(df, ind, f, s, reg, k):
    c = df.close.to_numpy()
    ef, es = q.ema(c, f), q.ema(c, s)
    enter = (ef > es) & regime(reg, df, ind)
    exit_ = ef < es
    return dict(enter=enter, exit_sig=exit_, trail_atr=ind["atr14"], trail_k=k)


def fam_tsmom(df, ind, looks, need, reg):
    c = df.close.to_numpy()
    votes = sum((c / pd.Series(c).shift(L).to_numpy() - 1 > 0).astype(int) for L in looks)
    on = (votes >= need) & regime(reg, df, ind)
    return dict(enter=on, exit_sig=~on)


def fam_meanrev(df, ind, n, x, y, sl, reg):
    c = df.close.to_numpy()
    r = q.rsi(c, n)
    enter = (r < x) & regime(reg, df, ind)
    exit_ = r > y
    return dict(enter=enter, exit_sig=exit_, sl=sl)


def fam_squeeze(df, ind, p, reg, k):
    c = df.close.to_numpy()
    mid = q.sma(c, 20)
    sd = pd.Series(c).rolling(20).std().to_numpy()
    width = 4 * sd / mid
    pct = pd.Series(width).rolling(120).rank(pct=True).shift(1).to_numpy()
    enter = (c > mid + 2 * sd) & (pct < p / 100) & regime(reg, df, ind)
    exit_ = c < mid
    return dict(enter=enter, exit_sig=exit_, trail_atr=ind["atr14"], trail_k=k)


def grid():
    for tf in ("4h", "1d"):
        for N, M, reg, k in itertools.product((10, 20, 30, 55, 90, 120), (5, 10, 20, 40), ("none", "sma100", "sma200", "d200", "w55"), (0, 2.5, 4)):
            if M < N:
                yield "donchian", tf, dict(N=N, M=M, reg=reg, k=k)
        for f, s, reg, k in itertools.product((10, 20, 30, 50), (50, 100, 150, 200, 300), ("none", "w55", "d200"), (0, 3)):
            if f < s:
                yield "ema", tf, dict(f=f, s=s, reg=reg, k=k)
        for p, reg, k in itertools.product((10, 20, 30, 50), ("none", "w55", "d200"), (0, 2.5, 4)):
            yield "squeeze", tf, dict(p=p, reg=reg, k=k)
    looks_all = (14, 30, 60, 90, 120, 180, 365)
    for reg in ("none", "w55"):
        for L in looks_all:
            yield "tsmom", "1d", dict(looks=(L,), need=1, reg=reg)
        for combo in itertools.combinations(looks_all, 3):
            for need in (2, 3):
                yield "tsmom", "1d", dict(looks=combo, need=need, reg=reg)
    for tf in ("1h", "4h"):
        for n, x, y, sl, reg in itertools.product((2, 3, 4), (5, 10, 15, 20, 25, 30), (50, 65, 80), (0.03, 0.05, 0.08), ("d200", "w55")):
            yield "meanrev", tf, dict(n=n, x=x, y=y, sl=sl, reg=reg)
    for N, M, k in itertools.product((10, 20, 30, 55), (5, 10, 20), (0, 2.5, 4)):
        if M < N:
            yield "donchian_short", "4h", dict(N=N, M=M, reg="bear", k=k)


FAMILY = {"donchian": fam_donchian, "ema": fam_ema, "tsmom": fam_tsmom, "meanrev": fam_meanrev,
          "squeeze": fam_squeeze, "donchian_short": lambda df, ind, **p: fam_donchian(df, ind, p["N"], p["M"], p["reg"], p["k"], direction=-1)}

if __name__ == "__main__":
    configs = list(grid())
    print(f"{len(configs)} configs x {len(SYMS)} assets = {2 * len(configs)} backtests", flush=True)
    rows = []
    t0 = time.time()
    for i, (fam, tf, params) in enumerate(configs):
        row = {"family": fam, "tf": tf, "params": json.dumps(params)}
        for sym in SYMS:
            df, ind = data(sym, tf)
            spec = FAMILY[fam](df, ind, **params)
            res, _ = q.evaluate(df, **spec)
            a = sym[:3].lower()
            for per in ("is", "oos", "full"):
                for key in ("cagr", "mdd", "calmar", "sharpe", "trades", "pf", "win", "exposure", "pos_years", "years"):
                    row[f"{a}_{per}_{key}"] = res[per].get(key)
        rows.append(row)
        if i % 200 == 0:
            print(f"{i}/{len(configs)} {time.time() - t0:.0f}s", flush=True)
    out = pd.DataFrame(rows)
    out.to_parquet("results.parquet", index=False)
    print(f"done {len(out)} configs in {time.time() - t0:.0f}s", flush=True)
