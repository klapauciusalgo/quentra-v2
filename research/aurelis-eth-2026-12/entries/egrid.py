"""Entry-filter grid: every variant is a full re-simulation (one position at a time) on ETH and BTC."""
import time
from common import *
import feats

nz = lambda x: np.nan_to_num(x, nan=0).astype(bool)


def confirm(m, n, top_e):
    """Breakout must hold: enter n bars after the cross if every close since stayed above the crossed level."""
    if n == 0:
        return m.enter
    e = m.enter; c = m.c; out = np.zeros_like(e)
    idx = np.where(e)[0]; idx = idx[idx + n < len(c)]
    ok = np.ones(len(idx), bool)
    for k in range(1, n + 1):
        ok &= c[idx + k] > top_e[idx]
    out[idx[ok] + n] = True
    return out


def swing_entry(m, ent, maj=100):
    df, f = m.df, m.f; c = m.c
    top_m, _ = A.window_levels(df, maj); top_e, _ = A.window_levels(df, ent)
    reg = nz(f["c4"] >= f["sma111_4"]) & nz(f["c1"] >= f["ema50_1"])
    return A.cross_up(c, top_e) & ~np.isclose(top_m, top_e) & reg


def cooldown(m, enter, k, bars, bear=None):
    """After k consecutive losing trades, block new entries for `bars` 30m bars (optionally only when bear[i])."""
    blocked = np.zeros(len(enter), bool); done = -1
    for _ in range(200):
        te, tx, tr = run(m, enter & ~blocked)
        streak = 0; changed = False
        for a, b, r in zip(te, tx, tr):
            streak = streak + 1 if r < 0 else 0
            if streak >= k and b > done:
                sl = slice(b + 1, b + 1 + bars)
                blk = np.ones(len(blocked[sl]), bool) if bear is None else bear[sl]
                blocked[sl] |= blk; done = b; changed = True; streak = 0
                break
            elif streak >= k:
                streak = 0
        if not changed:
            return te, tx, tr
    return te, tx, tr


def variants(m, F):
    V = {"base": m.enter}
    e = m.enter
    bull200 = nz(F["d_sma200"] >= 0)
    for th in (-0.10, -0.05, 0.0, 0.05):
        V[f"d200>={th}"] = e & nz(F["d_sma200"] >= th)
        V[f"w55>={th}"] = e & nz(F["w_ma55"] >= th)
        V[f"oD200>={th}"] = e & nz(F["o_d200"] >= th)
        V[f"oW55>={th}"] = e & nz(F["o_w55"] >= th)
    V["d200|w55"] = e & (bull200 | nz(F["w_ma55"] >= 0))
    V["own_or_oth_w55"] = e & (nz(F["w_ma55"] >= 0) | nz(F["o_w55"] >= 0))
    V["sma200slope>=0"] = e & nz(F["sma200_slope20"] >= 0)
    V["d200|slope200"] = e & (bull200 | nz(F["sma200_slope20"] >= 0))
    for n in (20, 50, 100, 200):
        for th in (-0.05, 0.0):
            V[f"rs_ma{n}>={th}"] = e & nz(F[f"rs_ma{n}"] >= th)
    V["rs_ret30>=0"] = e & nz(F["rs_ret30"] >= 0); V["rs_ret90>=0"] = e & nz(F["rs_ret90"] >= 0)
    for th in (0.4, 0.5, 0.6): V[f"vol>={th}"] = e & nz(F["vol30"] >= th)
    for th in (0.9, 1.1, 1.3): V[f"vol<={th}"] = e & nz(F["vol30"] <= th)
    for th in (0.8, 0.9): V[f"volratio>={th}"] = e & nz(F["vol_ratio"] >= th)
    for k in ("mom30", "mom90", "d_sma50", "sma50_slope20"):
        for th in (-0.1, 0.0):
            V[f"{k}>={th}"] = e & nz(F[k] >= th)
    for th in (0.03, 0.05, 0.08, 0.12):
        V[f"ext4<={th}"] = e & nz(F["ext4"] <= th)
    for th in (0.02, 0.03, 0.05):
        V[f"ext1<={th}"] = e & nz(F["ext1"] <= th)
    for th in (0.001, 0.002, 0.004): V[f"bo>={th}"] = e & nz(F["bo_margin"] >= th)
    for th in (0.005, 0.01, 0.02): V[f"bo<={th}"] = e & nz(F["bo_margin"] <= th)
    for th in (0.06, 0.1, 0.15): V[f"risk96<={th}"] = e & nz(F["risk96"] <= th)
    for th in (0.03, 0.05): V[f"ret48<={th}"] = e & nz(F["ret48"] <= th)
    # bear-only extra conditions: in bear macro (daily < SMA200) require an extra condition
    for k, th in (("d_sma50", 0.0), ("sma50_slope20", 0.0), ("mom30", 0.0), ("rs_ma50", 0.0), ("o_d200", 0.0),
                  ("o_w55", 0.0), ("ext4", None), ("w_ma55", -0.2), ("w_ma55", -0.3)):
        cond = nz(F["ext4"] <= 0.05) if th is None else nz(F[k] >= th)
        V[f"bear200&{k}{'<=0.05' if th is None else '>=' + str(th)}"] = e & (bull200 | cond)
    top_e, _ = A.window_levels(m.df, 36)
    for n in (1, 2, 4):
        V[f"confirm{n}"] = confirm(m, n, top_e)
    for ent in (24, 30, 42, 48, 60):
        V[f"ent{ent}"] = swing_entry(m, ent)
    return V


if __name__ == "__main__":
    rows = []
    for sym in ("ETHUSDT", "BTCUSDT"):
        t0 = time.time(); m = T.Model(SID, sym); F = feats.build(m)
        for name, en in variants(m, F).items():
            s = summ(m, run(m, en)); s.update(sym=sym[:3], var=name); rows.append(s)
        bear = ~nz(F["d_sma200"] >= 0)
        for k in (2, 3, 4):
            for bars in (48 * 7, 48 * 14, 48 * 30):
                s = summ(m, cooldown(m, m.enter, k, bars)); s.update(sym=sym[:3], var=f"cool{k}L_{bars // 48}d"); rows.append(s)
                s = summ(m, cooldown(m, m.enter, k, bars, bear)); s.update(sym=sym[:3], var=f"coolbear{k}L_{bars // 48}d"); rows.append(s)
        print(sym, "done", round(time.time() - t0), "s", flush=True)
    R = pd.DataFrame(rows)
    cols = ["sym", "var", "trades", "is_", "oos2425", 2026, "total", "dd_closed", "dd_mtm", "pf", "win"] + list(range(2020, 2026))
    R = R[cols]; R.columns = [str(c) for c in R.columns]
    R.to_csv("egrid.csv", index=False)
    W = R.pivot(index="var", columns="sym")
    W.columns = [f"{s}_{c}" for c, s in W.columns]
    W.to_csv("egrid_wide.csv")
