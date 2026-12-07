"""Equal-weight portfolios of the existing Quentra algos, same daily metrics as round 2."""
import json
import pandas as pd
import qlib as q
from baseline import CAT, ledger_bar_returns
from round2 import daily, dmetrics, vol_target

LONGS = {"Aurelis", "Novera", "Kairon", "Elaris", "Tessara", "Mavora", "Orvane"}
series = {}
for sym, path in CAT.items():
    df = q.load(sym, "30m")
    for s in json.load(open(path)):
        br, _, _ = ledger_bar_returns(df, s)
        series[(sym, s["name"])] = daily(df.tc, br)
pd.to_pickle(series, "baseline_daily.pkl")

rows = []
groups = {"all 10": None, "7 longs": LONGS, "Orvane": {"Orvane"}, "Tessara": {"Tessara"},
          "Orvane+Tessara+Elaris": {"Orvane", "Tessara", "Elaris"}}
for label, members in groups.items():
    for vt in (None, 0.6):
        per = {}
        for sym in CAT:
            cols = [vol_target(v, sym, vt) for (s, n), v in series.items() if s == sym and (members is None or n in members)]
            per[sym] = pd.concat(cols, axis=1).fillna(0).mean(axis=1)
        port = pd.concat(per.values(), axis=1).fillna(0).mean(axis=1)
        out = {"portfolio": label, "vt": vt}
        for name, ser in (*per.items(), ("PORT", port)):
            for p, (a, b) in (("is", (q.IS_START, q.IS_END)), ("oos", (q.OOS_START, q.OOS_END))):
                m = dmetrics(ser, a, b)
                for k in ("calmar", "sharpe", "cagr", "mdd"):
                    out[f"{name[:4]}_{p}_{k}"] = m[k]
        rows.append(out)
out = pd.DataFrame(rows)
out.to_csv("baseline_ens.csv", index=False)
pd.set_option("display.width", 250)
print(out.round(2).to_string(index=False))
