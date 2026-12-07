"""Trade-by-trade diagnosis: entry context of every baseline trade (ETH and BTC)."""
from common import *
import feats
pd.set_option("display.width", 250); pd.set_option("display.max_columns", 40); pd.set_option("display.max_rows", 300)
rows = []
for sym in ("ETHUSDT", "BTCUSDT"):
    m = T.Model(SID, sym); F = feats.build(m); te, tx, tr = m.run()
    for a, b, r in zip(te, tx, tr):
        d = {"sym": sym[:3], "entry": m.df.t.iloc[a], "exit": m.df.t.iloc[b], "ret": r * 100, "bars": b - a}
        d.update({k: v[a] for k, v in F.items()})
        rows.append(d)
D = pd.DataFrame(rows); D["year"] = D.entry.dt.year
D.to_csv("trades_context.csv", index=False)
E = D[D.sym == "ETH"]
print(E[E.year == 2026][["entry", "exit", "ret", "bars", "strong", "rs_ma50", "rs_ret30", "d_sma50", "d_sma200", "w_ma55",
                         "mom30", "vol30", "ext4", "ext1", "bo_margin", "o_4h", "o_d200"]].round(3).to_string())
cols = [c for c in D.columns if c not in ("sym", "entry", "exit", "year", "ret", "bars")]
for sym in ("ETH", "BTC"):
    S = D[D.sym == sym]
    print(f"\n{sym}: medians by year (n, sum ret, win%)")
    g = S.groupby("year")
    t = g[cols].median().round(3); t.insert(0, "n", g.size()); t.insert(1, "sumret", g.ret.sum().round(1))
    t.insert(2, "win", g.ret.apply(lambda x: (x > 0.1).mean() * 100).round(0))
    print(t.T.to_string())
    print(f"\n{sym}: winners vs losers medians, IS 2020-23 / 2024-25 / 2026")
    for lab, msk in (("IS", S.year < 2024), ("24-25", S.year.between(2024, 2025)), ("2026", S.year == 2026)):
        X = S[msk]; print(lab, "W", X[X.ret > 0.1][cols].median().round(3).to_dict())
        print(lab, "L", X[X.ret <= 0.1][cols].median().round(3).to_dict())
