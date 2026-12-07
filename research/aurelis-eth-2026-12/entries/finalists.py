"""Finalist entry variants: yearly returns (entry-year, compounded static), IS-only DD, OOS 2024-26, years beaten."""
from common import *
import feats
from egrid import confirm, nz
from egrid2 import mom, dsma

def closed_dd(tr):
    if not len(tr): return 0.0
    eq = np.cumprod(1 + tr); return ((eq / np.maximum.accumulate(eq)) - 1).min() * 100

rows = []
for sym in ("ETHUSDT", "BTCUSDT"):
    m = T.Model(SID, sym); F = feats.build(m); e = m.enter
    top_e, _ = A.window_levels(m.df, 36); M30 = mom(m, 30); S50 = dsma(m, 50)
    oW = nz(F["o_w55"] >= -0.1)
    V = {"base": e, "confirm2": confirm(m, 2, top_e), "confirm3": confirm(m, 3, top_e),
         "mom30>=-0.1": e & nz(M30 >= -0.1), "dsma50>=-0.1": e & nz(S50 >= -0.1),
         "confirm3&mom30>=-0.1": confirm(m, 3, top_e) & nz(M30 >= -0.1),
         "confirm2&mom30>=-0.1": confirm(m, 2, top_e) & nz(M30 >= -0.1),
         "confirm3&dsma50>=-0.1": confirm(m, 3, top_e) & nz(S50 >= -0.1),
         "btcW55>=-0.1 (ETH-only)": e & oW,
         "confirm3&mom30>=-0.1&btcW55>=-0.1": confirm(m, 3, top_e) & nz(M30 >= -0.1) & oW}
    base = None
    for name, en in V.items():
        te, tx, tr = run(m, en); yrs = m.df.t.iloc[te].dt.year.to_numpy()
        s = summ(m, (te, tx, tr))
        s["oos2426"] = (np.prod(1 + tr[yrs >= 2024]) - 1) * 100
        s["dd_is"] = closed_dd(tr[yrs < 2024]); s["dd_oos"] = closed_dd(tr[yrs >= 2024])
        if base is None: base = s
        s["yrs_beaten"] = sum(s[y] > base[y] + 1e-9 for y in range(2020, 2027))
        s.update(sym=sym[:3], var=name); rows.append(s)
R = pd.DataFrame(rows)
cols = ["sym", "var", "trades", "is_", "dd_is", "oos2425", 2026, "oos2426", "dd_oos", "total", "dd_closed", "dd_mtm", "pf", "win", "yrs_beaten"] + list(range(2020, 2027))
R = R[cols].round(1); R.to_csv("finalists.csv", index=False)
pd.set_option("display.width", 250); print(R.to_string(index=False))
