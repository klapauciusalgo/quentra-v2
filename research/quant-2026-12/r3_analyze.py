"""Selection rules and walk-forward portfolios on the round-3 daily matrix."""
import json
import numpy as np, pandas as pd

z = np.load("r3_daily.npz")
DAYS = pd.to_datetime(z["days"], unit="us")
R = {"BTCUSDT": z["btc"].astype(np.float64), "ETHUSDT": z["eth"].astype(np.float64)}
meta = pd.read_parquet("r3_meta.parquet")
ok_trades = (meta[["btc_trades", "eth_trades"]].min(axis=1) >= np.where(meta.tf == "1d", 12, 25))
YEARS = DAYS.year.to_numpy()


def span(a, b):
    return (DAYS >= pd.Timestamp(a)) & (DAYS < pd.Timestamp(b))


def stats(r):
    """r: (..., days) daily returns -> cagr, mdd, calmar, sharpe along last axis."""
    eq = np.cumprod(1 + r, axis=-1)
    years = r.shape[-1] / 365.25
    cagr = np.where(eq[..., -1] > 0, eq[..., -1] ** (1 / years) - 1, -1)
    mdd = (eq / np.maximum.accumulate(eq, axis=-1) - 1).min(axis=-1)
    calmar = np.where(mdd < 0, cagr / np.abs(mdd), 0)
    sd = r.std(axis=-1)
    sharpe = np.where(sd > 0, r.mean(axis=-1) / np.where(sd > 0, sd, 1) * np.sqrt(365), 0)
    return cagr, mdd, calmar, sharpe


def score_window(a, b, rule):
    m = span(a, b)
    out = []
    for sym in R:
        cagr, mdd, calmar, sharpe = stats(R[sym][:, m])
        if rule == "calmar":
            out.append(calmar)
        elif rule == "sharpe":
            out.append(sharpe)
        elif rule == "consistency":
            yrs = np.unique(YEARS[m])
            yr = np.stack([np.prod(1 + R[sym][:, m & (YEARS == y)], axis=1) - 1 for y in yrs], axis=1)
            out.append((yr > 0).mean(axis=1) + 0.1 * np.clip(calmar, -2, 4))
    s = np.minimum(*out)
    return np.where(ok_trades.to_numpy(), s, -9)


def pick(score, k, per_family=2):
    chosen, fams = [], {}
    for i in np.argsort(-score):
        key = (meta.family[i], meta.tf[i])
        if fams.get(key, 0) >= per_family:
            continue
        chosen.append(i)
        fams[key] = fams.get(key, 0) + 1
        if len(chosen) == k:
            break
    return chosen


def portfolio(idx, mask):
    per = {s: R[s][idx][:, mask].mean(axis=0) for s in R}
    return per, (per["BTCUSDT"] + per["ETHUSDT"]) / 2


def report(label, per, port, mask):
    row = {"portfolio": label}
    for name, r in (*per.items(), ("PORT", port)):
        cagr, mdd, calmar, sharpe = stats(r)
        row.update({f"{name[:4]}_calmar": calmar, f"{name[:4]}_sharpe": sharpe, f"{name[:4]}_cagr": cagr, f"{name[:4]}_mdd": mdd})
    return row


def baseline_rows(mask_days, label_suffix):
    bd = pd.read_pickle("baseline_daily.pkl")
    groups = {"7 longs": {"Aurelis", "Novera", "Kairon", "Elaris", "Tessara", "Mavora", "Orvane"},
              "Orvane": {"Orvane"}, "Orvane+Tessara+Elaris": {"Orvane", "Tessara", "Elaris"}}
    rows = []
    for g, members in groups.items():
        per = {}
        for sym in R:
            cols = [v for (s, n), v in bd.items() if s == sym and n in members]
            per[sym] = pd.concat(cols, axis=1).fillna(0).mean(axis=1).reindex(DAYS).fillna(0).to_numpy()[mask_days]
        rows.append(report(f"EXISTING {g} {label_suffix}", per, (per["BTCUSDT"] + per["ETHUSDT"]) / 2, mask_days))
    return rows


if __name__ == "__main__":
    pd.set_option("display.width", 250)
    oos = span("2024-01-01", "2026-12-03")
    rows = []
    # --- static selection on 2018-2023, held fixed through 2024-2026
    for rule in ("calmar", "sharpe", "consistency"):
        s = score_window("2018-01-01", "2024-01-01", rule)
        for k in (1, 5, 10):
            idx = pick(s, k)
            per, port = portfolio(idx, oos)
            rows.append(report(f"static {rule} top{k}", per, port, oos))
            if k == 10:
                print(f"\n[{rule}] top-10 picked on 2018-2023:")
                for i in idx:
                    print(f"   {meta.family[i]:9} {meta.tf[i]:3} {meta.params[i]}")
    # --- walk-forward: re-pick every January on the trailing 3 years
    wf_mask = span("2021-01-01", "2026-12-03")
    for rule in ("calmar", "sharpe", "consistency"):
        for k in (5, 10):
            per = {s: np.zeros(len(DAYS)) for s in R}
            log = []
            for y in range(2021, 2027):
                s = score_window(f"{y - 3}-01-01", f"{y}-01-01", rule)
                idx = pick(s, k)
                ym = span(f"{y}-01-01", f"{y + 1}-01-01")
                for sym in R:
                    per[sym][ym] = R[sym][idx][:, ym].mean(axis=0)
                log.append((y, [f"{meta.family[i]}/{meta.tf[i]}" for i in idx]))
            for win_label, mask in (("2021-26", wf_mask), ("OOS 2024-26", oos)):
                p = {s: per[s][mask] for s in R}
                rows.append(report(f"walkfwd {rule} top{k} [{win_label}]", p, (p["BTCUSDT"] + p["ETHUSDT"]) / 2, mask))
            if rule == "sharpe" and k == 10:
                print("\nwalk-forward (sharpe, top10) yearly picks:")
                for y, picks in log:
                    print(f"   {y}: {', '.join(sorted(set(picks)))}")
    rows += baseline_rows(oos, "[OOS 2024-26]") + baseline_rows(wf_mask, "[2021-26]")
    out = pd.DataFrame(rows)
    out.to_csv("r3_report.csv", index=False)
    cols = ["portfolio", "BTCU_calmar", "ETHU_calmar", "PORT_calmar", "PORT_sharpe", "PORT_cagr", "PORT_mdd"]
    print()
    print(out[cols].round(2).to_string(index=False))
