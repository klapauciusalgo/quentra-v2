"""Engine replay ledger of Aurelis Short vs the research simulation (same candles)."""
import json, numpy as np, pandas as pd
import slib as S
V4 = "/tmp/claude-1000/-home-ubuntu/f28be248-cc0d-4ad4-8d43-7c482c8fdb69/scratchpad/klines_v4"
S.q.KL = V4; S.A.q.KL = V4
a = S.Asset("BTCUSDT")
nz = lambda x: np.nan_to_num(x).astype(bool)
flt = nz(((a.c / a.f["sma200_d"] - 1) > -0.25) & (a.f["vol30"] < 0.7))
res = a.run(short=a.short_signals(ent=48, ex=192, macro=a.w55bear & flt), longs=False, s_sl=0.05, s_be=0.03, s_tp=0.75, s_trail=0.10)
br, te, tx, tr, td, side = res
start = pd.Timestamp("2020-01-01", tz="UTC")
sim = {a.df.t.iloc[e]: (round(r * 100, 2), a.df.t.iloc[x]) for e, x, r in zip(te, tx, tr) if a.df.t.iloc[e] >= start}
eng = json.load(open("/tmp/claude-1000/-home-ubuntu/f28be248-cc0d-4ad4-8d43-7c482c8fdb69/scratchpad/work/ashort_BTCUSDT.json"))["strategies"]["pippo-30m-alpha-short"]
led = {pd.Timestamp(str(t["entry_time"]).replace(" UTC", ""), tz="UTC"): t for t in eng["closed"]}
common = set(sim) & set(led)
diff = [k for k in common if abs(sim[k][0] - led[k]["net_return_pct"]) > 0.02]
print(f"engine {len(led)} research {len(sim)} common {len(common)} return diffs {len(diff)} open at end: {bool(eng['open'])}")
print("only engine", sorted(set(led) - set(sim))[:5]); print("only research", sorted(set(sim) - set(led))[:5])
for k in sorted(diff)[:8]:
    print("diff", k, sim[k], {x: led[k][x] for x in ("exit_time", "exit_price", "net_return_pct", "reason")})
print("engine total compounded:", round((np.prod([1 + t["net_return_pct"] / 100 for t in eng["closed"]]) - 1) * 100, 1), "%")
