"""Aurelis long + short research library (engine-exact long side, mirrored short side).

Single account, one position at a time. Long = Aurelis as live (incl. strong-bull mode).
Short = mirror of Aurelis: close breaks below the last N-bar swing low while the 4H close
is below SMA111 and the 1H close below EMA50, plus optional macro filters; exits on a close
above the last M-bar swing high, a hard stop, breakeven (entry -0.2%) and take-profit.
Fills at signal close; stop/target on later bars with gap fill; stop first when both touch;
fee 0.09%/side; optional perpetual funding (shorts receive positive funding).
"""
import sys
import numpy as np, pandas as pd
from numba import njit
sys.path.insert(0, "../aurelis-2026-12")
import alib as A
from alib import q

KL = "/tmp/claude-1000/-home-ubuntu/f28be248-cc0d-4ad4-8d43-7c482c8fdb69/scratchpad/klines_v3"
q.KL = KL
A.q.KL = KL
FEE = 0.0009


@njit(cache=True)
def bt(o, h, l, c, le, lx_a, lx_b, l_useb, l_sl, l_be, se, sx, s_sl, s_be, s_tp, fund, l_tp, flip, s_trail):
    """Combined single-position backtest. Returns per-bar MTM returns, trade arrays and per-bar side."""
    n = len(c)
    br = np.zeros(n); side = np.zeros(n, np.int8)
    te = np.empty(n, np.int64); tx = np.empty(n, np.int64); tr = np.empty(n); td = np.empty(n, np.int8)
    nt = 0
    pos = 0  # 1 long, -1 short
    ep = 0.0; stop = 0.0; tpl = 0.0; beon = False; ei = 0; bp = 0.0; mb = False; ext = 0.0
    for i in range(1, n):
        if pos != 0:
            d = pos
            px = -1.0
            if stop > 0 and ((d == 1 and l[i] <= stop) or (d == -1 and h[i] >= stop)):
                if d == 1:
                    px = o[i] if o[i] < stop else stop
                else:
                    px = o[i] if o[i] > stop else stop
            if px < 0 and tpl > 0 and ((d == 1 and h[i] >= tpl) or (d == -1 and l[i] <= tpl)):
                if d == 1:
                    px = o[i] if o[i] > tpl else tpl
                else:
                    px = o[i] if o[i] < tpl else tpl
            if px < 0:
                if d == 1:
                    sig = lx_b[i] if mb else lx_a[i]
                else:
                    sig = sx[i] or (flip and le[i])
                if sig:
                    px = c[i]
            if d == -1:
                br[i] += fund[i]  # short perp receives positive funding (pays negative); long is spot
            if px > 0:
                br[i] += d * (px / c[i - 1] - 1.0) - FEE
                te[nt] = ei; tx[nt] = i; tr[nt] = d * (px / ep - 1.0) - 2 * FEE; td[nt] = d
                nt += 1
                pos = 0
                if flip and d == -1 and le[i] and px == c[i]:
                    # flip: the long signal that closed the short opens the long on the same close
                    pos = 1; ep = c[i]; ei = i; beon = False
                    bp = l_be[i]; mb = l_useb[i]
                    stop = ep * (1 - l_sl[i]) if l_sl[i] > 0 else 0.0
                    tpl = ep * 1.75
                    br[i] -= FEE; side[i] = 1
                continue
            br[i] += d * (c[i] / c[i - 1] - 1.0)
            side[i] = d
            if d == -1 and s_trail > 0:
                if c[i] < ext:
                    ext = c[i]
                lvl = ext * (1 + s_trail)
                if lvl < stop:
                    stop = lvl
            if bp > 0 and not beon and ((d == 1 and h[i] >= ep * (1 + bp)) or (d == -1 and l[i] <= ep * (1 - bp))):
                beon = True
                lvl = ep * (1 + d * 0.002)
                if (d == 1 and lvl > stop) or (d == -1 and (stop == 0 or lvl < stop)):
                    stop = lvl
        else:
            if le[i]:
                pos = 1; ep = c[i]; ei = i; beon = False
                bp = l_be[i]; mb = l_useb[i]
                stop = ep * (1 - l_sl[i]) if l_sl[i] > 0 else 0.0
                tpl = ep * (1 + l_tp) if l_tp > 0 else 0.0
                br[i] -= FEE; side[i] = 1
            elif se[i]:
                pos = -1; ep = c[i]; ei = i; beon = False; ext = c[i]
                bp = s_be; mb = False
                stop = ep * (1 + s_sl) if s_sl > 0 else 0.0
                tpl = ep * (1 - s_tp) if s_tp > 0 else 0.0
                br[i] -= FEE; side[i] = -1
    return br, te[:nt], tx[:nt], tr[:nt], td[:nt], side


class Asset:
    def __init__(self, sym):
        self.sym = sym
        A._F.clear(); A.smc._cache.clear()
        df, f = A.feats(sym)
        self.df, self.f, self.c = df, f, df.close.to_numpy()
        self._lv = {}
        d1 = q.load(sym, "1d"); cl = d1.close.to_numpy()
        self.mom90 = q.align(d1, cl / np.r_[np.full(90, np.nan), cl[:-90]] - 1, df)
        self.mom30 = q.align(d1, cl / np.r_[np.full(30, np.nan), cl[:-30]] - 1, df)
        nz = lambda x: np.nan_to_num(x).astype(bool)
        self.bull4 = nz(f["c4"] >= f["sma111_4"]); self.bull1 = nz(f["c1"] >= f["ema50_1"])
        self.w55bear = nz(f["cw"] < f["ma55_w"]); self.d200bear = nz(f["cd"] < f["sma200_d"])
        self.d50 = nz(f["cd"] < f["sma50_d"])
        self.strong = nz((f["cd"] >= f["sma200_d"]) & (self.mom90 > 0.2))
        fr = pd.read_parquet(f"../quant-2026-12/funding_{sym}.parquet")
        fr["ft"] = pd.to_datetime(fr.fundingTime, unit="ms", utc=True).dt.as_unit("ns")
        left = df[["tc"]].copy(); left["tc"] = left.tc.dt.as_unit("ns")
        self.fund = pd.merge_asof(left, fr[["ft", "fundingRate"]].sort_values("ft"), left_on="tc", right_on="ft").fundingRate.fillna(0).to_numpy() / 16.0
        years = df.tc.dt.year.to_numpy(); self.years = years
        self.mask = (df.tc >= pd.Timestamp("2020-01-01", tz="UTC")).to_numpy() & (df.tc < pd.Timestamp("2026-12-06", tz="UTC")).to_numpy()
        # Aurelis long (live config)
        top_m = self.lv(100)[0]
        self.top_m = top_m
        self.long_entry = A.cross_up(self.c, self.lv(36)[0]) & ~np.isclose(top_m, self.lv(36)[0]) & self.bull4 & self.bull1
        self.long_exit = A.cross_dn(self.c, self.lv(96)[1]) & ~np.isclose(top_m, self.lv(96)[1])

    def lv(self, n):
        if n not in self._lv:
            self._lv[n] = A.window_levels(self.df, n)
        return self._lv[n]

    def short_signals(self, ent=36, ex=96, maj=100, macro=None):
        btm_m = self.lv(maj)[1]
        btm_e = self.lv(ent)[1]; top_x = self.lv(ex)[0]
        enter = A.cross_dn(self.c, btm_e) & ~np.isclose(btm_m, btm_e) & ~self.bull4 & ~self.bull1
        if macro is not None:
            enter &= macro
        exit_ = A.cross_up(self.c, top_x) & ~np.isclose(btm_m, top_x)
        return enter, exit_

    def run(self, short=None, longs=True, funding=True, s_sl=0.05, s_be=0.03, s_tp=0.75, flip=False, s_trail=0.0):
        n = len(self.c)
        none = np.zeros(n, bool)
        le = self.long_entry if longs else none
        se, sx = short if short is not None else (none, none)
        M = self.strong
        return bt(self.df.open.to_numpy(), self.df.high.to_numpy(), self.df.low.to_numpy(), self.c,
                  le, self.long_exit, self.d50, M, np.where(M, 0.15, 0.05), np.where(M, 0.0, 0.03),
                  se, sx, s_sl, s_be, s_tp, self.fund if funding else np.zeros(n), 0.75, flip, s_trail)


def stats(asset, res, period=None):
    br, te, tx, tr, td, side = res
    df = asset.df
    m = asset.mask.copy()
    if period == "is":
        m &= asset.years < 2024
    elif period == "oos":
        m &= asset.years >= 2024
    r = br[m]; eq = np.cumprod(1 + r)
    peak = np.maximum.accumulate(eq); mdd = ((eq - peak) / peak).min()
    yrs = max((df.tc[m].iloc[-1] - df.tc[m].iloc[0]).total_seconds() / 31557600, 1e-9)
    cagr = eq[-1] ** (1 / yrs) - 1
    tcs = df.tc.iloc[tx].to_numpy() if len(tx) else np.array([])
    tm = np.isin(tx, np.where(m)[0])
    out = {"total": (eq[-1] - 1) * 100, "cagr": cagr * 100, "mdd": mdd * 100, "calmar": cagr / abs(mdd) if mdd < 0 else 0}
    for lab, d in (("L", 1), ("S", -1)):
        rr = tr[tm & (td == d)]
        w = rr[rr > 0]; lo = rr[rr <= 0]
        out[f"{lab}_n"] = len(rr); out[f"{lab}_win"] = len(w) / len(rr) * 100 if len(rr) else 0
        out[f"{lab}_pf"] = w.sum() / -lo.sum() if lo.sum() < 0 else (99 if len(w) else 0)
        out[f"{lab}_exp"] = rr.mean() * 100 if len(rr) else 0
        out[f"{lab}_sum"] = (np.prod(1 + rr) - 1) * 100 if len(rr) else 0
    return out


def yearly(asset, res):
    br = res[0]
    s = pd.Series(br[asset.mask], index=asset.df.tc[asset.mask].dt.tz_convert(None).to_numpy())
    ye = (1 + s).groupby(s.index.year).prod() - 1
    return {int(k): v * 100 for k, v in ye.items()}
