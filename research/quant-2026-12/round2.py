"""Round 2: funding gate + volatility targeting + ensembles, all selected in-sample.

Everything is evaluated on daily returns (strategy bar returns compounded per
UTC day) so strategies on different timeframes and assets can be combined.
"""
import json, itertools, time
import numpy as np, pandas as pd
import qlib as q
import search


def neighbour_score(row, frame):
    """Median IS score of configs that differ from this one in exactly one parameter."""
    p = json.loads(row.params)
    same = frame[(frame.family == row.family) & (frame.tf == row.tf)]
    scores = [o.is_score for o in same.itertuples()
              if sum(json.loads(o.params)[k] != p[k] for k in p) == 1]
    return float(np.median(scores)) if scores else np.nan

SYMS = ("BTCUSDT", "ETHUSDT")
DAY = pd.Timedelta("1D")


def daily(tc, bar_ret):
    s = pd.Series(bar_ret, index=tc.dt.tz_convert(None).to_numpy())
    return (1 + s).resample("1D").prod() - 1


def dmetrics(r: pd.Series, start, end):
    r = r[(r.index >= start.tz_convert(None)) & (r.index < end.tz_convert(None))].fillna(0)
    eq = (1 + r).cumprod()
    years = len(r) / 365.25
    mdd = float((eq / eq.cummax() - 1).min())
    cagr = float(eq.iloc[-1] ** (1 / years) - 1) if eq.iloc[-1] > 0 else -1
    sharpe = float(r.mean() / r.std() * np.sqrt(365)) if r.std() > 0 else 0
    yr = eq.resample("YE").last().pct_change()
    yr.iloc[0] = eq.resample("YE").last().iloc[0] - 1
    return {"cagr": cagr, "mdd": mdd, "calmar": cagr / abs(mdd) if mdd < 0 else 0, "sharpe": sharpe,
            "pos_years": int((yr > 0).sum()), "years": len(yr)}


ASSET_DAILY = {}


def asset_vol(sym):
    if sym not in ASSET_DAILY:
        d = q.load(sym, "1d")
        r = pd.Series(d.close.pct_change().to_numpy(), index=d.t.dt.tz_convert(None).to_numpy())
        ASSET_DAILY[sym] = r.rolling(30).std() * np.sqrt(365)
    return ASSET_DAILY[sym]


def vol_target(r: pd.Series, sym, target):
    """Scale day d by min(1, target / realised vol known at the start of day d); charge rebalance fees."""
    if not target:
        return r
    vol = asset_vol(sym).shift(1).reindex(r.index).ffill()
    w = np.minimum(1.0, target / vol).fillna(1.0)
    active = (r != 0).astype(float)
    turnover = (w.diff().abs().fillna(0)) * active
    return r * w - turnover * q.FEE


def strategy_daily(fam, tf, params, sym, fund_thr=None):
    df, ind = search.data(sym, tf)
    spec = search.FAMILY[fam](df, ind, **params)
    if fund_thr is not None:
        fr = ind["fund"]
        gate = ~(fr > fund_thr) if spec.get("direction", 1) == 1 else ~(fr < -fund_thr)
        spec["enter"] = np.nan_to_num(spec["enter"]).astype(bool) & gate
    spec["enter"] = np.nan_to_num(spec["enter"]).astype(bool)
    spec["exit_sig"] = np.nan_to_num(spec["exit_sig"]).astype(bool)
    br, *_ = q.run(df, **spec)
    return daily(df.tc, br)


def score(r_by_sym, period):
    a, b = (q.IS_START, q.IS_END) if period == "is" else (q.OOS_START, q.OOS_END)
    ms = {s: dmetrics(r, a, b) for s, r in r_by_sym.items()}
    return ms


if __name__ == "__main__":
    t0 = time.time()
    res = pd.read_parquet("results.parquet")
    ok = res[["btc_is_trades", "eth_is_trades"]].min(axis=1) >= res.tf.map({"1h": 20, "4h": 15, "1d": 6})
    res["is_score"] = np.where(ok, res[["btc_is_calmar", "eth_is_calmar"]].min(axis=1), -9)
    pool = res[res.is_score > 0.8].sort_values("is_score", ascending=False).head(200).copy()
    pool["neighbour_is"] = [neighbour_score(r, res) for r in pool.itertuples()]
    # Robust pick: the weaker of the config's own score and its parameter plateau.
    pool["robust_is"] = pool[["is_score", "neighbour_is"]].min(axis=1)
    cands = pool.sort_values("robust_is", ascending=False).head(40)
    print(f"candidate pool: {len(cands)} (from {len(pool)} with IS score > 0.8)", flush=True)

    rows, series = [], {}
    variants = list(itertools.product((None, 0.0003, 0.0005), (None, 0.6, 0.9)))
    for c in cands.itertuples():
        params = json.loads(c.params)
        for fthr, vt in variants:
            per = {}
            for sym in SYMS:
                base = series.get((c.Index, sym, fthr))
                if base is None:
                    base = strategy_daily(c.family, c.tf, params, sym, fthr)
                    series[(c.Index, sym, fthr)] = base
                per[sym] = vol_target(base, sym, vt)
            ism, oosm = score(per, "is"), score(per, "oos")
            rows.append({"cid": c.Index, "family": c.family, "tf": c.tf, "params": c.params, "fund": fthr, "vt": vt,
                         "is_score": min(m["calmar"] for m in ism.values()),
                         "oos_score": min(m["calmar"] for m in oosm.values()),
                         **{f"{s[:3].lower()}_{p}_{k}": m[k] for p, mm in (("is", ism), ("oos", oosm))
                            for s, m in mm.items() for k in ("calmar", "sharpe", "cagr", "mdd")}})
    r2 = pd.DataFrame(rows)
    r2.to_parquet("round2.parquet", index=False)
    print(f"round2 single-strategy variants: {len(r2)} in {time.time() - t0:.0f}s", flush=True)

    # Effect of each overlay, judged in-sample, with OOS shown alongside
    print(r2.groupby(["fund", "vt"], dropna=False)[["is_score", "oos_score"]].median().round(2).to_string())

    # --- ensembles chosen in-sample: best variant per candidate, then greedy diverse pick
    best_var = r2.sort_values("is_score", ascending=False).groupby("cid").head(1).set_index("cid")
    order = best_var.sort_values("is_score", ascending=False)
    ens_rows = []
    for K in (2, 3, 4, 5, 6, 8):
        picked, fams = [], {}
        for cid, row in order.iterrows():
            key = (row.family, row.tf)
            if fams.get(key, 0) >= 2:
                continue
            picked.append((cid, row.fund if row.fund == row.fund else None, row.vt if row.vt == row.vt else None))
            fams[key] = fams.get(key, 0) + 1
            if len(picked) == K:
                break
        per = {}
        for sym in SYMS:
            mats = [vol_target(series[(cid, sym, f)], sym, v) for cid, f, v in picked]
            per[sym] = pd.concat(mats, axis=1).fillna(0).mean(axis=1)
        port = pd.concat(per.values(), axis=1).fillna(0).mean(axis=1)
        out = {"K": K, "members": [order.loc[cid, ["family", "tf", "params"]].tolist() + [f, v] for cid, f, v in picked]}
        for name, ser in (*per.items(), ("PORT", port)):
            for p in ("is", "oos"):
                a, b = (q.IS_START, q.IS_END) if p == "is" else (q.OOS_START, q.OOS_END)
                m = dmetrics(ser, a, b)
                for k in ("calmar", "sharpe", "cagr", "mdd", "pos_years"):
                    out[f"{name[:4]}_{p}_{k}"] = m[k]
        ens_rows.append(out)
        pd.to_pickle({k: v for k, v in per.items()} | {"PORT": port}, f"ens_K{K}.pkl")
    ens = pd.DataFrame(ens_rows)
    ens.to_pickle("ensembles.pkl")
    show = [c for c in ens.columns if c != "members" and any(x in c for x in ("calmar", "sharpe", "mdd", "cagr"))]
    print(ens[["K"] + show].round(2).to_string(index=False))
    print(f"total {time.time() - t0:.0f}s")
