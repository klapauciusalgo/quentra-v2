"""Rank configs by in-sample robustness only; then reveal out-of-sample."""
import json, sys
import numpy as np, pandas as pd

MIN_TRADES = {"30m": 20, "1h": 20, "4h": 15, "1d": 6}
res = pd.read_parquet(sys.argv[1] if len(sys.argv) > 1 else "results.parquet")
base = pd.read_csv("baseline.csv")

res["min_trades_is"] = res[["btc_is_trades", "eth_is_trades"]].min(axis=1)
ok = res["min_trades_is"] >= res["tf"].map(MIN_TRADES)
res["is_score"] = np.where(ok, res[["btc_is_calmar", "eth_is_calmar"]].min(axis=1), -9)
res["oos_score"] = res[["btc_oos_calmar", "eth_oos_calmar"]].min(axis=1)
res["oos_sharpe_min"] = res[["btc_oos_sharpe", "eth_oos_sharpe"]].min(axis=1)


def neighbour_score(row, frame):
    """Median IS score of configs that differ from this one in exactly one parameter."""
    p = json.loads(row.params)
    same = frame[(frame.family == row.family) & (frame.tf == row.tf)]
    scores = []
    for other in same.itertuples():
        o = json.loads(other.params)
        if sum(o[k] != p[k] for k in p) == 1:
            scores.append(other.is_score)
    return float(np.median(scores)) if scores else np.nan


top = res.sort_values("is_score", ascending=False).head(int(sys.argv[2]) if len(sys.argv) > 2 else 25).copy()
top["neighbour_is"] = [neighbour_score(r, res) for r in top.itertuples()]
cols = ["family", "tf", "params", "is_score", "neighbour_is", "btc_is_calmar", "eth_is_calmar",
        "btc_oos_calmar", "eth_oos_calmar", "oos_score", "btc_oos_sharpe", "eth_oos_sharpe",
        "btc_oos_cagr", "eth_oos_cagr", "btc_oos_mdd", "eth_oos_mdd", "btc_oos_trades", "eth_oos_trades"]
pd.set_option("display.width", 250)
pd.set_option("display.max_colwidth", 60)
print(top[cols].round(2).to_string(index=False))

print("\nPer-family best IS score and how that pick did OOS:")
best = res.sort_values("is_score", ascending=False).groupby(["family", "tf"]).head(1)
print(best[["family", "tf", "params", "is_score", "oos_score", "oos_sharpe_min"]].round(2).to_string(index=False))

b = base.pivot_table(index="algo", columns=["period", "asset"], values="calmar")
b["is_score"] = b[("is", "BTCUSDT")].combine(b[("is", "ETHUSDT")], min)
b["oos_score"] = b[("oos", "BTCUSDT")].combine(b[("oos", "ETHUSDT")], min)
print("\nExisting algos (same metric): IS score / OOS score")
print(b[["is_score", "oos_score"]].round(2).sort_values("oos_score", ascending=False).to_string())
print(f"\nconfigs: {len(res)}, passing trade minimum: {int(ok.sum())}")
print(f"top-{len(top)} by IS: median OOS score {top.oos_score.median():.2f}, share beating best existing OOS score "
      f"({b['oos_score'].max():.2f}): {(top.oos_score > b['oos_score'].max()).mean():.0%}")
