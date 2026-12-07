"""Exit/risk/sizing extension of tlib (engine-exact Aurelis simulator), long only.

bt2 = tlib.bt (d=+1, no partial, no trail) plus:
  * exit-type code per trade: 1 initial stop, 2 breakeven stop, 3 take-profit, 4 structure exit (96-bar floor),
    5 strong-bull exit (daily MA), 6 time stop
  * per-trade max holding bars (time stop at the bar close), per-trade TP
  * mode flag per trade (strong-bull or not)
Sizing / throttles are applied after the fact (trade sequence does not depend on size; fee scales with size).
"""
import numpy as np, pandas as pd
from numba import njit
import tlib as T
from tlib import A, q

FEE = T.FEE


@njit(cache=True)
def bt2(o, h, l, c, enter, exit_a, exit_b, use_b, sl_a, be_a, tp_a, mx_a, bel):
    n = len(c)
    te = np.empty(n, np.int64); tx = np.empty(n, np.int64); tr = np.empty(n)
    et = np.empty(n, np.int64); md = np.empty(n, np.int64); mae = np.empty(n); mfe = np.empty(n)
    nt = 0; inp = False
    ep = 0.0; stop = 0.0; tpl = 0.0; beon = False; ei = 0; mb = False; bp = 0.0; mx = 0
    lo_ = 0.0; hi_ = 0.0
    for i in range(1, n):
        if inp:
            px = -1.0; code = 0
            if l[i] < lo_:
                lo_ = l[i]
            if h[i] > hi_:
                hi_ = h[i]
            if stop > 0 and l[i] <= stop:
                px = o[i] if o[i] < stop else stop
                code = 2 if beon else 1
            if px < 0 and tpl > 0 and h[i] >= tpl:
                px = o[i] if o[i] > tpl else tpl
                code = 3
            if px < 0:
                sig = exit_b[i] if mb else exit_a[i]
                if sig:
                    px = c[i]; code = 5 if mb else 4
            if px < 0 and mx > 0 and i - ei >= mx:
                px = c[i]; code = 6
            if px > 0:
                te[nt] = ei; tx[nt] = i; tr[nt] = px / ep - 1.0 - 2 * FEE; et[nt] = code; md[nt] = 1 if mb else 0
                mae[nt] = lo_ / ep - 1; mfe[nt] = hi_ / ep - 1
                nt += 1; inp = False
                continue
            if bp > 0 and not beon and h[i] >= ep * (1 + bp):
                beon = True
                b = ep * (1 + bel)
                if b > stop:
                    stop = b
        elif enter[i]:
            inp = True; ep = c[i]; ei = i; beon = False; mb = use_b[i]; bp = be_a[i]; mx = mx_a[i]
            lo_ = c[i]; hi_ = c[i]
            stop = ep * (1 - sl_a[i]) if sl_a[i] > 0 else 0.0
            tpl = ep * (1 + tp_a[i]) if tp_a[i] > 0 else 0.0
    return te[:nt], tx[:nt], tr[:nt], et[:nt], md[:nt], mae[:nt], mfe[:nt]


class M2(T.Model):
    def __init__(self, sym):
        super().__init__("pippo-30m-alpha", sym)
        df, f = self.df, self.f
        nz = lambda x: np.nan_to_num(x).astype(bool)
        d1 = q.load(sym, "1d"); cl = d1.close.to_numpy(); self.d1 = d1
        self.mom = q.align(d1, cl / np.r_[np.full(90, np.nan), cl[:-90]] - 1, df)
        self.above200 = nz(f["cd"] >= f["sma200_d"])
        self.dma = {"sma50": q.sma(cl, 50), "ema21": q.ema(cl, 21), "sma100": q.sma(cl, 100), "sma20": q.sma(cl, 20),
                    "ema50": q.ema(cl, 50), "sma200": q.sma(cl, 200)}
        self._dexit = {}
        self.top_m = A.window_levels(df, 100)[0]
        self._ex = {}
        h4 = q.load(sym, "4h")
        self.atr4 = q.align(h4, q.atr(h4.high.to_numpy(), h4.low.to_numpy(), h4.close.to_numpy(), 14), df)
        r = np.log(d1.close).diff()
        self.vol30 = q.align(d1, (r.rolling(30).std() * np.sqrt(365)).to_numpy(), df)
        self.o, self.h, self.l = df.open.to_numpy(), df.high.to_numpy(), df.low.to_numpy()
        self.t = df.t

    def exit_struct(self, n):
        if n not in self._ex:
            btm = A.window_levels(self.df, n)[1]
            self._ex[n] = A.cross_dn(self.c, btm) & ~np.isclose(self.top_m, btm)
        return self._ex[n]

    def exit_daily(self, name):
        if name not in self._dexit:
            ma = q.align(self.d1, self.dma[name], self.df)
            self._dexit[name] = np.nan_to_num(self.f["cd"] < ma).astype(bool)
        return self._dexit[name]

    def sim(self, sl=0.05, be=0.03, bel=0.002, tp=0.75, ex=96, maxbars=0, atr_k=0.0, atr_min=0.0, atr_max=1.0,
            strong=True, mom_thr=0.20, sb_sl=0.15, sb_be=0.0, sb_exit="sma50", sb_tp=0.75, sb_maxbars=0,
            sb_need200=True, enter=None, be_atr_k=0.0, be_min=0.0, be_max=1.0):
        n = len(self.c)
        M = ((self.above200 if sb_need200 else True) & np.nan_to_num(self.mom > mom_thr).astype(bool)) if strong else np.zeros(n, bool)
        if atr_k > 0:
            sl_n = np.clip(atr_k * np.nan_to_num(self.atr4, nan=0.0) / self.c, atr_min, atr_max)
            sl_n = np.where(sl_n <= 0, sl, sl_n)
        else:
            sl_n = np.full(n, sl)
        sl_a = np.where(M, sb_sl, sl_n)
        be_n = np.full(n, be)
        if be_atr_k > 0:
            be_n = np.clip(be_atr_k * np.nan_to_num(self.atr4, nan=0.0) / self.c, be_min, be_max)
            be_n = np.where(be_n <= 0, be, be_n)
        be_a = np.where(M, sb_be, be_n).astype(float)
        tp_a = np.where(M, sb_tp, tp).astype(float)
        mx_a = np.where(M, sb_maxbars, maxbars).astype(np.int64)
        exb = self.exit_daily(sb_exit) if sb_exit in self.dma else self.exit_struct(int(sb_exit))
        te, tx, tr, et, md, mae, mfe = bt2(self.o, self.h, self.l, self.c, self.enter if enter is None else enter,
                                           self.exit_struct(ex), exb, M, sl_a, be_a, tp_a, mx_a, bel)
        keep = (self.t.iloc[te] >= self.start).to_numpy()
        return pd.DataFrame({"te": te[keep], "tx": tx[keep], "r": tr[keep], "type": et[keep], "strong": md[keep],
                             "mae": mae[keep], "mfe": mfe[keep], "year": self.years[te[keep]],
                             "entry": self.t.iloc[te[keep]].to_numpy(), "exit_t": self.t.iloc[tx[keep]].to_numpy(),
                             "vol30": self.vol30[te[keep]], "bars": tx[keep] - te[keep]})


# ---------- sizing / metrics on a trade table ----------

def size_vol(tt, target):
    if target <= 0:
        return np.ones(len(tt))
    return np.minimum(1.0, target / np.nan_to_num(tt.vol30.to_numpy(), nan=target))


def size_streak(r, nloss, frac):
    """size frac after nloss consecutive losing trades (by unsized result), back to 1 after a win."""
    s = np.ones(len(r)); k = 0
    for i, x in enumerate(r):
        s[i] = frac if (nloss > 0 and k >= nloss) else 1.0
        k = k + 1 if x < 0 else 0
    return s


def size_dd(r, base, ddx, frac):
    """size frac while the (sized) closed-trade equity is more than ddx below its peak."""
    s = np.ones(len(r)); eq = 1.0; pk = 1.0
    for i, x in enumerate(r):
        s[i] = base[i] * (frac if (ddx > 0 and eq / pk - 1 < -ddx) else 1.0)
        eq *= 1 + s[i] * x; pk = max(pk, eq)
    return s


@njit(cache=True)
def _mtm(c, lo, te, tx, r, s, fee):
    eq = 1.0; peak = 1.0; worst = 0.0
    for k in range(len(te)):
        a = te[k]; b = tx[k]; ep = c[a]; z = s[k]
        for i in range(a + 1, b + 1):
            v = eq * (1 + z * (lo[i] / ep - 1 - fee))
            if v / peak - 1 < worst:
                worst = v / peak - 1
            if i < b:
                v = eq * (1 + z * (c[i] / ep - 1 - fee))
                if v > peak:
                    peak = v
        eq *= 1 + z * r[k]
        if eq > peak:
            peak = eq
        if eq / peak - 1 < worst:
            worst = eq / peak - 1
    return worst


def mtm_dd(m, te, tx, r, s):
    """Sequential mark-to-market max drawdown (static position; bar low checked against the running peak).
    NB: tlib.Model.mtm_dd takes the trade's max close before checking its lows, i.e. it can compare an early
    low with a later peak, which overstates drawdown (ETH baseline -48.9% there vs -43.x% sequential)."""
    return _mtm(m.c, m.l, np.asarray(te, np.int64), np.asarray(tx, np.int64), np.asarray(r, float), np.asarray(s, float), FEE) * 100


def metrics(m, tt, s=None, mtm=True):
    r = tt.r.to_numpy(); s = np.ones(len(r)) if s is None else s
    x = r * s; y = tt.year.to_numpy()
    eq = np.cumprod(1 + x)
    P = lambda k: (np.prod(1 + x[k]) - 1) * 100
    out = {"n": len(x), "total": (eq[-1] - 1) * 100, "IS": P(y < 2024), "OOS": P(y >= 2024), "y2026": P(y == 2026),
           "ddc": ((eq / np.maximum.accumulate(eq)) - 1).min() * 100}
    out["ddm"] = mtm_dd(m, tt.te.to_numpy(), tt.tx.to_numpy(), r, s) if mtm else np.nan
    for yy in range(2020, 2027):
        out[f"y{yy % 100}"] = P(y == yy)
    out["n26"] = int((y == 2026).sum())
    return out
