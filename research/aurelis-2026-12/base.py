"""Shared Aurelis signal builders (engine-exact)."""
import numpy as np
import alib as A

df, f = A.feats()
c = df.close.to_numpy()
_L = {}


def lv(n):
    if n not in _L:
        _L[n] = A.window_levels(df, n)
    return _L[n]


def entry(ent=36, maj=100, reg="4h_1h"):
    top_e, _ = lv(ent); top_m, _ = lv(maj)
    r = np.ones(len(c), bool) if reg == "none" else np.asarray(A.smc.regime(f, reg), bool)
    return A.cross_up(c, top_e) & ~np.isclose(top_m, top_e) & r


def struct_exit(ex=96, maj=100):
    _, btm_x = lv(ex); top_m, _ = lv(maj)
    return A.cross_dn(c, btm_x) & ~np.isclose(top_m, btm_x)


MACRO = {
    "w55": np.nan_to_num(f["cw"] >= f["ma55_w"]).astype(bool),
    "d200": np.nan_to_num(f["cd"] >= f["sma200_d"]).astype(bool),
    "gc": np.nan_to_num(f["sma50_d"] >= f["sma200_d"]).astype(bool),
    "w55_d200": np.nan_to_num((f["cw"] >= f["ma55_w"]) & (f["cd"] >= f["sma200_d"])).astype(bool),
}
STATE_EXIT = {
    "4h111": np.nan_to_num(f["c4"] < f["sma111_4"]).astype(bool),
    "d21": np.nan_to_num(f["cd"] < f["ema21_d"]).astype(bool),
    "d50": np.nan_to_num(f["cd"] < f["sma50_d"]).astype(bool),
    "w55": np.nan_to_num(f["cw"] < f["ma55_w"]).astype(bool),
}
