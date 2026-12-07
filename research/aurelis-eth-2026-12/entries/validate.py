from common import *
for sym in ("ETHUSDT", "BTCUSDT"):
    m = T.Model(SID, sym); r = m.run(); r2 = run(m, m.enter)
    assert (r[2] == r2[2]).all()
    print(sym, "validate (ledger, sim, common, diffs):", m.validate(r))
    s = summ(m, r); print({k: round(v, 1) for k, v in s.items()})
