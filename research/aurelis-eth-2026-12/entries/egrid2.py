"""Neighbourhood check of the promising entry filters + combinations (ETH and BTC)."""
from common import *
import feats
from egrid import confirm, nz

def mom(m, n):
    d1 = q.load(m.sym, "1d"); cl = d1.close.to_numpy()
    return q.align(d1, cl / np.r_[np.full(n, np.nan), cl[:-n]] - 1, m.df)

def dsma(m, n):
    d1 = q.load(m.sym, "1d"); cl = d1.close.to_numpy()
    return q.align(d1, cl / q.sma(cl, n) - 1, m.df)

if __name__ == "__main__":
    rows = []
    for sym in ("ETHUSDT", "BTCUSDT"):
        m = T.Model(SID, sym); F = feats.build(m); e = m.enter
        top_e, _ = A.window_levels(m.df, 36)
        V = {"base": e}
        C = {n: confirm(m, n, top_e) for n in range(1, 9)}
        for n in range(1, 9): V[f"confirm{n}"] = C[n]
        M = {n: mom(m, n) for n in (14, 21, 30, 45, 60)}
        S = {n: dsma(m, n) for n in (30, 50, 75, 100)}
        for n in M:
            for th in (-0.2, -0.15, -0.1, -0.05, 0.0):
                V[f"mom{n}>={th}"] = e & nz(M[n] >= th)
        for n in S:
            for th in (-0.2, -0.15, -0.1, -0.05, 0.0):
                V[f"dsma{n}>={th}"] = e & nz(S[n] >= th)
        for th in (-0.15, -0.1, -0.05, 0.0, 0.05):
            V[f"oW55>={th}"] = e & nz(F["o_w55"] >= th)
        for n in (1, 2, 3, 4):
            for th in (-0.15, -0.1, -0.05):
                V[f"confirm{n}&mom30>={th}"] = C[n] & nz(M[30] >= th)
                V[f"confirm{n}&dsma50>={th}"] = C[n] & nz(S[50] >= th)
        for th in (-0.1, -0.05):
            V[f"confirm2&oW55>={th}"] = C[2] & nz(F["o_w55"] >= th)
            V[f"mom30>=-0.1&oW55>={th}"] = e & nz(M[30] >= -0.1) & nz(F["o_w55"] >= th)
        for name, en in V.items():
            s = summ(m, run(m, en)); s.update(sym=sym[:3], var=name); rows.append(s)
        print(sym, "done", flush=True)
    R = pd.DataFrame(rows)
    cols = ["sym", "var", "trades", "is_", "oos2425", 2026, "total", "dd_closed", "dd_mtm", "pf", "win"] + list(range(2020, 2026))
    R = R[cols]; R.columns = [str(c) for c in R.columns]
    R.to_csv("egrid2.csv", index=False)
    W = R.pivot(index="var", columns="sym"); W.columns = [f"{s}_{c}" for c, s in W.columns]
    W.to_csv("egrid2_wide.csv")
