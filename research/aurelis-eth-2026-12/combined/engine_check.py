"""Engine replay ledgers (ETH Aurelis new rules, BTC Aurelis V2) vs the research simulation on the same candles."""
import sys, json
import numpy as np, pandas as pd
R = "/home/ubuntu/quentra/Quentra/research"
for p in ("aurelis-eth-2026-12/exits", "trailing-2026-12", "aurelis-2026-12", "quant-2026-12"):
    sys.path.insert(0, f"{R}/{p}")
import tlib as T
V5 = "/tmp/claude-1000/-home-ubuntu/f28be248-cc0d-4ad4-8d43-7c482c8fdb69/scratchpad/klines_v5"
T.q.KL = V5; T.A.q.KL = V5
import elib as E
W = "/tmp/claude-1000/-home-ubuntu/f28be248-cc0d-4ad4-8d43-7c482c8fdb69/scratchpad/work"
for sym, sid, f in (("ETHUSDT", "pippo-30m-alpha", "aeth_ETHUSDT.json"), ("BTCUSDT", "pippo-30m-alpha-v2", "av2b_BTCUSDT.json")):
    m = E.M2(sym)
    cl = m.d1.close.to_numpy()
    mom30 = T.q.align(m.d1, cl / np.r_[np.full(30, np.nan), cl[:-30]] - 1, m.df)
    tt = m.sim(be=0.025, enter=m.enter & np.nan_to_num(mom30 >= -0.10).astype(bool))
    sim = {pd.Timestamp(e).tz_localize("UTC") if pd.Timestamp(e).tzinfo is None else pd.Timestamp(e): r * 100 for e, r in zip(tt.entry, tt.r)}
    eng = json.load(open(f"{W}/{f}"))["strategies"][sid]
    led = {pd.Timestamp(str(t["entry_time"]).replace(" UTC", ""), tz="UTC"): t["net_return_pct"] for t in eng["closed"]}
    common = set(sim) & set(led)
    diff = [k for k in common if abs(sim[k] - led[k]) > 0.02]
    print(f"{sym} {sid}: engine {len(led)} research {len(sim)} common {len(common)} return diffs {len(diff)} open at end: {bool(eng['open'])}")
    print("  only engine", sorted(set(led) - set(sim))[:4], " only research", sorted(set(sim) - set(led))[:4])
    print("  engine compounded:", round((np.prod([1 + v / 100 for v in led.values()]) - 1) * 100, 1), "% | research:", round(E.metrics(m, tt, mtm=False)["total"], 1), "%")
