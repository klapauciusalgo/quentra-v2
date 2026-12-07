"""Final round: exact (float64) re-runs of the in-sample-selected candidates,
vol targeting chosen in-sample, and blends with the existing algos."""
import json
import numpy as np, pandas as pd
import qlib as q
import search, round3, smc
from sel import Pool
from round2 import vol_target

pd.set_option("display.width", 250)
DAYS = pd.date_range("2018-01-01", "2026-12-02", freq="D")
SYMS = ("BTCUSDT", "ETHUSDT")
IS = (pd.Timestamp("2018-01-01"), pd.Timestamp("2024-01-01"))
WINDOWS = {"IS 2018-23": IS, "OOS 2024-26": (pd.Timestamp("2024-01-01"), pd.Timestamp("2026-12-03")),
           "2021-26": (pd.Timestamp("2021-01-01"), pd.Timestamp("2026-12-03"))}


def exact_daily(family, tf, params, sym):
    if family in ("smc", "smc_short"):
        df, f = smc.features(sym, tf)
        spec = smc.smc_spec(df, f, **params)
    else:
        df, ind = search.data(sym, tf)
        spec = round3.FAMILY[family](df, ind, **params)
        spec["enter"] = np.nan_to_num(spec["enter"]).astype(bool)
        spec["exit_sig"] = np.nan_to_num(spec["exit_sig"]).astype(bool)
    br, *_ = q.run(df, **spec)
    s = pd.Series(br, index=df.tc.dt.tz_convert(None).to_numpy())
    return ((1 + s).resample("1D").prod() - 1).reindex(DAYS).fillna(0)


def sleeve(members):
    return {sym: pd.concat([exact_daily(f, tf, p, sym) for f, tf, p in members], axis=1).mean(axis=1) for sym in SYMS}


def stats(r):
    eq = (1 + r).cumprod()
    yrs = len(r) / 365.25
    cagr = eq.iloc[-1] ** (1 / yrs) - 1 if eq.iloc[-1] > 0 else -1
    mdd = (eq / eq.cummax() - 1).min()
    return {"calmar": cagr / abs(mdd) if mdd < 0 else 0, "sharpe": r.mean() / r.std() * np.sqrt(365), "cagr": cagr, "mdd": mdd}


def evaluate(label, per):
    port = (per["BTCUSDT"] + per["ETHUSDT"]) / 2
    rows = []
    for w, (a, b) in WINDOWS.items():
        m = (port.index >= a) & (port.index < b)
        row = {"portfolio": label, "window": w}
        for name, r in (("BTC", per["BTCUSDT"]), ("ETH", per["ETHUSDT"]), ("PORT", port)):
            for k, v in stats(r[m]).items():
                row[f"{name}_{k}"] = v
        rows.append(row)
    return rows


def with_vt(per, vt):
    return {s: vol_target(per[s], s, vt) for s in SYMS}


def best_vt_in_sample(per):
    best = None
    for vt in (None, 0.4, 0.5, 0.6, 0.8):
        p = with_vt(per, vt)
        port = (p["BTCUSDT"] + p["ETHUSDT"]) / 2
        m = (port.index >= IS[0]) & (port.index < IS[1])
        c = stats(port[m])["calmar"]
        if best is None or c > best[1]:
            best = (vt, c)
    return best[0]


if __name__ == "__main__":
    pool = Pool([("smc_daily.npz", "smc_meta.parquet"), ("r3_daily.npz", "r3_meta.parquet")])
    smc_pool = Pool([("smc_daily.npz", "smc_meta.parquet")])
    picks = {
        "NEW-A: SMC IS top3": [smc_pool.meta.iloc[i] for i in smc_pool.pick(smc_pool.score("2018-01-01", "2024-01-01"), 3)],
        "NEW-B: SMC+classic IS top10": [pool.meta.iloc[i] for i in pool.pick(pool.score("2018-01-01", "2024-01-01"), 10)],
    }
    sleeves = {}
    for name, rows_ in picks.items():
        members = []
        for r in rows_:
            p = json.loads(r.params)
            members.append((r.family, r.tf, p))
        print(f"\n{name}:")
        for f, tf, p in members:
            print(f"   {f:9} {tf:3} {json.dumps(p)}")
        sleeves[name] = sleeve(members)

    bd = pd.read_pickle("baseline_daily.pkl")
    def existing(names):
        return {s: pd.concat([v for (sy, n), v in bd.items() if sy == s and n in names], axis=1).fillna(0)
                .mean(axis=1).reindex(DAYS).fillna(0) for s in SYMS}
    sleeves["EXISTING Orvane"] = existing({"Orvane"})
    sleeves["EXISTING Orvane+Tessara+Elaris"] = existing({"Orvane", "Tessara", "Elaris"})
    sleeves["EXISTING 7 longs"] = existing({"Aurelis", "Novera", "Kairon", "Elaris", "Tessara", "Mavora", "Orvane"})
    ex3, newa, newb = sleeves["EXISTING Orvane+Tessara+Elaris"], sleeves["NEW-A: SMC IS top3"], sleeves["NEW-B: SMC+classic IS top10"]
    sleeves["BLEND ex3 + NEW-A"] = {s: (ex3[s] + newa[s]) / 2 for s in SYMS}
    sleeves["BLEND ex3 + NEW-B"] = {s: (ex3[s] + newb[s]) / 2 for s in SYMS}

    corr = pd.concat({k: (v["BTCUSDT"] + v["ETHUSDT"]) / 2 for k, v in sleeves.items()}, axis=1)
    m = corr.index >= pd.Timestamp("2024-01-01")
    print("\nOOS daily-return correlation:")
    print(corr[m].corr().round(2).to_string())

    rows = []
    for name, per in sleeves.items():
        rows += evaluate(name, per)
        vt = best_vt_in_sample(per)
        if vt:
            rows += evaluate(f"{name} + volTarget {int(vt * 100)}%", with_vt(per, vt))
    out = pd.DataFrame(rows)
    out.to_csv("final_report.csv", index=False)
    pd.to_pickle(sleeves, "final_sleeves.pkl")
    for w in WINDOWS:
        print(f"\n=== {w} ===")
        print(out[out.window == w][["portfolio", "BTC_calmar", "ETH_calmar", "PORT_calmar", "PORT_sharpe", "PORT_cagr", "PORT_mdd"]]
              .round(2).to_string(index=False))
