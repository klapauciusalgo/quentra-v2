import json
import numpy as np, pandas as pd
from sel import Pool

pd.set_option("display.width", 250)
smc = Pool([("smc_daily.npz", "smc_meta.parquet")])
both = Pool([("smc_daily.npz", "smc_meta.parquet"), ("r3_daily.npz", "r3_meta.parquet")])
IS = ("2018-01-01", "2024-01-01")
OOS = smc.span("2024-01-01", "2026-12-03")

EXISTING = {
    "Orvane": ("4h", dict(ent=5, ex=5, maj=50, reg="4h", sl=0.15, be=0.0)),
    "Aurelis": ("30m", dict(ent=36, ex=96, maj=100, reg="4h_1h", sl=0.05, be=0.03)),
    "Elaris": ("1h", dict(ent=16, ex=48, maj=50, reg="4h", sl=0.08, be=0.05)),
}

s_is = smc.score(*IS)
rank = (-s_is).argsort().argsort()
valid = int((s_is > -9).sum())
print(f"SMC long+short configs: {len(s_is)}, with enough trades: {valid}")
for name, (tf, p) in EXISTING.items():
    hit = smc.meta.index[(smc.meta.tf == tf) & smc.meta.params.map(lambda x: all(json.loads(x).get(k) == v for k, v in p.items()))]
    i = int(hit[0])
    print(f"  {name:8} IS(2018-23) score {s_is[i]:.2f}  rank {rank[i] + 1}/{valid}  -> top {100 * (rank[i] + 1) / valid:.1f}%")

rows = []
for pool_name, pool in (("SMC", smc), ("SMC+classic", both)):
    sc = pool.score(*IS)
    for k in (1, 3, 5, 10):
        idx = pool.pick(sc, k)
        per, port = pool.port(idx, OOS)
        rows.append(pool.row(f"{pool_name} static top{k} [OOS]", per, port))
        if pool_name == "SMC" and k == 5:
            print("\nSMC static top-5 chosen on 2018-2023:")
            for i in idx:
                print(f"   {pool.meta.tf[i]:3} {pool.meta.params[i]}  IS {sc[i]:.2f}")
    for k in (3, 5, 10):
        per, log = pool.walk_forward(k)
        for label, a in (("2021-26", "2021-01-01"), ("OOS 2024-26", "2024-01-01")):
            m = pool.span(a, "2026-12-03")
            p = {s: per[s][m] for s in per}
            rows.append(pool.row(f"{pool_name} walkfwd top{k} [{label}]", p, (p["BTCUSDT"] + p["ETHUSDT"]) / 2))
        if pool_name == "SMC+classic" and k == 5:
            print("\nwalk-forward SMC+classic top-5 picks per year:")
            for y, idx in log:
                print(f"   {y}: " + "; ".join(f"{pool.meta.family[i]}/{pool.meta.tf[i]}" for i in idx))

# existing algos on identical windows
bd = pd.read_pickle("baseline_daily.pkl")
groups = {"Orvane": {"Orvane"}, "Orvane+Tessara+Elaris": {"Orvane", "Tessara", "Elaris"},
          "7 longs": {"Aurelis", "Novera", "Kairon", "Elaris", "Tessara", "Mavora", "Orvane"}}
for label, a in (("OOS 2024-26", "2024-01-01"), ("2021-26", "2021-01-01")):
    m = smc.span(a, "2026-12-03")
    for g, members in groups.items():
        per = {s: pd.concat([v for (sy, n), v in bd.items() if sy == s and n in members], axis=1).fillna(0)
               .mean(axis=1).reindex(smc.days).fillna(0).to_numpy()[m] for s in ("BTCUSDT", "ETHUSDT")}
        rows.append(smc.row(f"EXISTING {g} [{label}]", per, (per["BTCUSDT"] + per["ETHUSDT"]) / 2))
out = pd.DataFrame(rows)
out.to_csv("smc_report.csv", index=False)
print()
print(out[["portfolio", "BTCU_calmar", "ETHU_calmar", "PORT_calmar", "PORT_sharpe", "PORT_cagr", "PORT_mdd"]].round(2).to_string(index=False))
