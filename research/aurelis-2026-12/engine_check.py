"""Compare the engine replay ledger of Aurelis v2 with the research simulation (same candles)."""
import json, sys
import numpy as np, pandas as pd
import alib as A
from alib import q

S = "/tmp/claude-1000/-home-ubuntu/f28be248-cc0d-4ad4-8d43-7c482c8fdb69/scratchpad"
q.KL = f"{S}/klines_v3"
A.q.KL = q.KL
from finalists import build

for sym in sys.argv[1:] or ["BTCUSDT", "ETHUSDT"]:
    A._F.clear(); A.smc._cache.clear()
    S_ = build(sym); df, f, c = S_["df"], S_["f"], S_["c"]
    d1 = q.load(sym, "1d"); cl = d1.close.to_numpy()
    mom = q.align(d1, cl / np.r_[np.full(90, np.nan), cl[:-90]] - 1, df)
    M = np.nan_to_num((f["cd"] >= f["sma200_d"]) & (mom > 0.2)).astype(bool)
    br, te, tx, tr, ts = A.run(df, S_["entry"](), S_["sx"](96), exit_b=S_["d50"], use_b=M,
                               sl=np.where(M, 0.15, 0.05), be=np.where(M, 0.0, 0.03))
    start = pd.Timestamp("2020-01-01", tz="UTC")
    sim = {df.t.iloc[a]: (round(r * 100, 2), df.t.iloc[b], bool(M[a])) for a, b, r in zip(te, tx, tr) if df.t.iloc[a] >= start}
    eng = json.load(open(f"{S}/work/av2_{sym}.json"))["strategies"]["pippo-30m-alpha-v2"]["closed"]
    led = {pd.Timestamp(str(t["entry_time"]).replace(" UTC", ""), tz="UTC"): t for t in eng}
    common = set(sim) & set(led)
    diff = [k for k in common if abs(sim[k][0] - led[k]["net_return_pct"]) > 0.02]
    mode = [k for k in common if sim[k][2] != (led[k].get("trade_mode") == "strong_bull")]
    print(f"{sym}: engine {len(led)} research {len(sim)} common {len(common)} return diffs {len(diff)} mode diffs {len(mode)}")
    print("  only engine", sorted(set(led) - set(sim))[:5], "\n  only research", sorted(set(sim) - set(led))[:5])
    for k in sorted(diff)[:5]:
        print("  diff", k, sim[k], {x: led[k][x] for x in ("exit_time", "net_return_pct", "reason", "trade_mode")})
