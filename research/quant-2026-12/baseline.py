"""Mark-to-market metrics of the 10 existing Quentra algos from their verified ledgers."""
import json, sys
import numpy as np, pandas as pd
import qlib as q

CAT = {"BTCUSDT": "/home/ubuntu/quentra/Quentra/backend/runtime/catalogs/strategies.json",
       "ETHUSDT": "/home/ubuntu/quentra/Quentra/backend/runtime/catalogs/strategies_eth.json"}


def ledger_bar_returns(df, strategy):
    tf = str(strategy["timeframe"]).lower()
    step = pd.Timedelta(hours=q.TF_HOURS[tf])
    idx = pd.Series(np.arange(len(df)), index=df.tc)
    c, h, l = df.close.to_numpy(), df.high.to_numpy(), df.low.to_numpy()
    br = np.zeros(len(df))
    exits, rets = [], []
    for t in strategy["trades"]:
        if t["status"] != "CLOSED":
            continue
        ei = idx.get(pd.Timestamp(t["entry_time"], tz="UTC") + step)
        xi = idx.get(pd.Timestamp(t["exit_time"], tz="UTC") + step)
        if ei is None or xi is None or xi <= ei:
            continue
        d = 1 if t["side"] == "LONG" else -1
        ep, xp = float(t["entry_price"]), float(t["exit_price"])
        w = 1.0
        part_i, pp = None, None
        if t.get("partial_taken") and t.get("partial_exit_price"):
            pp = float(t["partial_exit_price"])
            pw = float(t.get("partial_position_pct") or 30) / 100
            seg = np.arange(ei + 1, xi + 1)
            hit = seg[(h[seg] >= pp) if d == 1 else (l[seg] <= pp)]
            part_i = int(hit[0]) if len(hit) else None
        br[ei] -= q.FEE
        for i in range(ei + 1, xi + 1):
            px = xp if i == xi else c[i]
            if part_i is not None and i == part_i and i != xi:
                br[i] += w * d * (pp / c[i - 1] - 1) * pw + w * (1 - pw) * d * (px / c[i - 1] - 1)
                w *= (1 - pw)
                continue
            br[i] += w * d * (px / c[i - 1] - 1)
        br[xi] -= q.FEE
        exits.append(xi)
        rets.append(float(t["net_return_pct"]) / 100)
    return br, np.array(exits, np.int64), np.array(rets)


if __name__ == "__main__":
    rows = []
    for sym, path in CAT.items():
        df = q.load(sym, "30m")
        for s in json.load(open(path)):
            br, tx, tr = ledger_bar_returns(df, s)
            for period, (a, b) in {"is": (q.IS_START, q.IS_END), "oos": (q.OOS_START, q.OOS_END), "full": (q.IS_START, q.OOS_END)}.items():
                m = q.metrics(df.tc, br, tx, tr, a, b)
                rows.append({"asset": sym, "algo": s["name"], "id": s["id"], "period": period, **m})
    out = pd.DataFrame(rows)
    out.to_csv("baseline.csv", index=False)
    piv = out.pivot_table(index=["algo"], columns=["period", "asset"], values=["calmar"]).round(2)
    print(out[out.period != "full"].pivot_table(index="algo", columns=["period", "asset"], values="calmar").round(2).to_string())
    print()
    print(out[out.period == "oos"][["asset", "algo", "cagr", "mdd", "sharpe", "trades"]].round(3).to_string(index=False))
