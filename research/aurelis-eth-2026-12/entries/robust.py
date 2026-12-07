"""Robustness: start-date jitter, confirm with regime re-check, BTC 4H gate, shared weekly gate on BTC."""
from common import *
import feats
from egrid import confirm, nz
from egrid2 import mom
pd.set_option("display.width", 250)
for sym in ("ETHUSDT", "BTCUSDT"):
    m = T.Model(SID, sym); F = feats.build(m); e = m.enter; f = m.f
    top_e, _ = A.window_levels(m.df, 36); M30 = mom(m, 30)
    reg = nz(f["c4"] >= f["sma111_4"]) & nz(f["c1"] >= f["ema50_1"])
    V = {"base": e, "mom30>=-0.1": e & nz(M30 >= -0.1), "confirm3": confirm(m, 3, top_e),
         "confirm3+regime@confirm": confirm(m, 3, top_e) & reg,
         "confirm3&mom30>=-0.1": confirm(m, 3, top_e) & nz(M30 >= -0.1),
         "oth4h>=0": e & nz(F["o_4h"] >= 0), "ownW55>=-0.1": e & nz(F["w_ma55"] >= -0.1),
         "btcW55>=-0.1": e & nz((F["o_w55"] if sym == "ETHUSDT" else F["w_ma55"]) >= -0.1)}
    res = {k: run(m, v) for k, v in V.items()}
    print(f"\n{sym}: total return when the backtest starts at a later date (ratio vs base in brackets)")
    starts = pd.date_range("2020-01-01", "2021-12-01", freq="2MS", tz="UTC")
    tab = {}
    for k, (te, tx, tr) in res.items():
        t = m.df.t.iloc[te].reset_index(drop=True)
        tab[k] = [(np.prod(1 + tr[(t >= s).to_numpy()]) - 1) * 100 for s in starts]
    D = pd.DataFrame(tab, index=starts.strftime("%Y-%m")).T
    print(D.round(0).to_string())
    print("share of start dates beating base:", (D.gt(D.loc["base"], axis=1)).mean(axis=1).round(2).to_dict())
    for k in ("confirm3+regime@confirm", "oth4h>=0", "ownW55>=-0.1", "btcW55>=-0.1"):
        s = summ(m, res[k]); print(k, {x: round(float(s[x]), 1) for x in ("trades", "is_", "oos2425", 2026, "total", "dd_closed", "dd_mtm")})
    if sym == "ETHUSDT":
        te, tx, tr = res["base"]; keep = set(res["mom30>=-0.1"][0])
        print("\n2026 base trades removed by mom30>=-0.1:")
        for a, r in zip(te, tr):
            if m.df.t.iloc[a].year == 2026 and a not in keep:
                print("  ", m.df.t.iloc[a], f"{r*100:.2f}%  mom30={M30[a]:.3f}")
        print("removed in all years: n, compounded ret by year")
        yr = m.df.t.iloc[te].dt.year.to_numpy(); rm = np.array([a not in keep for a in te])
        for y in range(2020, 2027):
            k = rm & (yr == y); print("  ", y, k.sum(), round((np.prod(1 + tr[k]) - 1) * 100, 1))
