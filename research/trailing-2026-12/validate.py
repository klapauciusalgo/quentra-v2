import tlib as T
for sym in ("BTCUSDT", "ETHUSDT"):
    for sid in T.ALGOS:
        m = T.Model(sid, sym); led, sim, com, diff = m.validate(m.run())
        print(f"{sym[:3]} {T.ALGOS[sid]['name']:8} ledger {led:4} sim {sim:4} common {com:4} return diffs {diff}", flush=True)
