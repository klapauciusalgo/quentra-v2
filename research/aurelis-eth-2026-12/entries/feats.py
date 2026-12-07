"""Entry-context features aligned to the 30m candles (closed higher-TF bars only, no lookahead)."""
from common import *

OTHER = {"ETHUSDT": "BTCUSDT", "BTCUSDT": "ETHUSDT"}


def build(m):
    sym = m.sym; df, f = m.df, m.f; c = m.c
    oth = OTHER[sym]
    d1, o1 = q.load(sym, "1d"), q.load(oth, "1d")
    j = d1[["tc", "close"]].merge(o1[["tc", "close"]], on="tc", suffixes=("", "_o"))
    ratio = (j.close / j.close_o).to_numpy()
    F = {}
    al = lambda src, v: q.align(src, v, df)
    for n in (20, 50, 100, 200):
        F[f"rs_ma{n}"] = al(j, ratio / q.sma(ratio, n) - 1)          # own/other ratio vs its SMA
    for n in (30, 90):
        F[f"rs_ret{n}"] = al(j, ratio / np.r_[np.full(n, np.nan), ratio[:-n]] - 1)
    cl = d1.close.to_numpy()
    F["d_sma50"] = al(d1, cl / q.sma(cl, 50) - 1)
    F["d_sma200"] = al(d1, cl / q.sma(cl, 200) - 1)
    F["sma50_slope20"] = al(d1, q.sma(cl, 50) / np.r_[np.full(20, np.nan), q.sma(cl, 50)[:-20]] - 1)
    F["sma200_slope20"] = al(d1, q.sma(cl, 200) / np.r_[np.full(20, np.nan), q.sma(cl, 200)[:-20]] - 1)
    for n in (7, 30, 90):
        F[f"mom{n}"] = al(d1, cl / np.r_[np.full(n, np.nan), cl[:-n]] - 1)
    r = np.log(d1.close).diff()
    F["vol30"] = al(d1, (r.rolling(30).std() * np.sqrt(365)).to_numpy())
    F["vol_ratio"] = al(d1, (r.rolling(30).std() / r.rolling(180).std()).to_numpy())
    F["w_ma55"] = f["cw"] / f["ma55_w"] - 1
    F["ext4"] = c / f["sma111_4"] - 1
    F["ext1"] = c / f["ema50_1"] - 1
    top_e, btm_e = A.window_levels(df, 36)
    F["bo_margin"] = c / top_e - 1
    F["range36"] = top_e / btm_e - 1
    top_x, btm_x = A.window_levels(df, 96)
    F["risk96"] = c / btm_x - 1            # distance to the structural exit level
    # other-asset regime
    oc = q.load(oth, "4h"); occ = oc.close.to_numpy()
    F["o_4h"] = al(oc, occ / q.sma(occ, 111) - 1)
    ocl = o1.close.to_numpy()
    F["o_d200"] = al(o1, ocl / q.sma(ocl, 200) - 1)
    F["o_d50"] = al(o1, ocl / q.sma(ocl, 50) - 1)
    F["o_mom30"] = al(o1, ocl / np.r_[np.full(30, np.nan), ocl[:-30]] - 1)
    ow = q.load(oth, "1w"); owc = ow.close.to_numpy()
    F["o_w55"] = al(ow, owc / q.sma(owc, 55) - 1)
    # 30m local momentum / ATR
    h, l = df.high.to_numpy(), df.low.to_numpy()
    F["atr30m_pct"] = q.atr(h, l, c, 48) / c
    F["ret48"] = c / np.r_[np.full(48, np.nan), c[:-48]] - 1   # last 24h
    F["strong"] = m.use_b.astype(float)
    return F
