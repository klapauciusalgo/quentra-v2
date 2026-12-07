"""Aurelis (pippo-30m-alpha) research library.

Extends the quant-2026-12 backtester with per-trade parameters fixed at entry
(stop, breakeven, size, exit mode) so regime-adaptive variants can be tested.
Execution model = LiveSignalEngine: fill at signal close, stop/target on later
bars (gap fill at open, stop first), breakeven/trailing updated at close and
effective next bar, fee 0.09% per side, mark-to-market equity every bar.
"""
import sys
import numpy as np, pandas as pd
from numba import njit
sys.path.insert(0, "../quant-2026-12")
import qlib as q
q.KL = "/tmp/claude-1000/-home-ubuntu/f28be248-cc0d-4ad4-8d43-7c482c8fdb69/scratchpad/klines_v2"
import smc

FEE = 0.0009
YEARS = list(range(2020, 2027))


@njit(cache=True)
def bt(o, h, l, c, enter, exit_a, exit_b, use_b, sl, be, size, tp, trail_atr, trail_k, fee):
    """Long-only. At entry bar i the trade fixes sl[i], be[i], size[i], use_b[i] (exit mode)
    and trail_k[i]. Exit signal = exit_b if the trade uses mode B else exit_a."""
    n = len(c)
    br = np.zeros(n)
    te = np.empty(n, np.int64); tx = np.empty(n, np.int64); tr = np.empty(n); ts = np.empty(n)
    nt = 0
    inp = False
    ep = 0.0; stop = 0.0; tpl = 0.0; beon = False; ext = 0.0; ei = 0
    bp = 0.0; sz = 1.0; mb = False; tk = 0.0
    for i in range(1, n):
        if inp:
            px = -1.0
            if stop > 0 and l[i] <= stop:
                px = o[i] if o[i] < stop else stop
            if px < 0 and tpl > 0 and h[i] >= tpl:
                px = o[i] if o[i] > tpl else tpl
            sig = exit_b[i] if mb else exit_a[i]
            if px < 0 and sig:
                px = c[i]
            if px > 0:
                br[i] += sz * ((px / c[i - 1] - 1.0) - fee)
                te[nt] = ei; tx[nt] = i; tr[nt] = sz * (px / ep - 1.0 - 2 * fee); ts[nt] = sz
                nt += 1
                inp = False
                continue
            br[i] += sz * (c[i] / c[i - 1] - 1.0)
            if c[i] > ext:
                ext = c[i]
            if bp > 0 and not beon and h[i] >= ep * (1 + bp):
                beon = True
                lvl = ep * 1.002
                if lvl > stop:
                    stop = lvl
            if tk > 0 and trail_atr[i] == trail_atr[i]:
                lvl = ext - tk * trail_atr[i]
                if lvl > stop:
                    stop = lvl
        elif enter[i]:
            inp = True
            ep = c[i]; ei = i; ext = c[i]; beon = False
            sz = size[i]; bp = be[i]; mb = use_b[i]; tk = trail_k[i]
            stop = ep * (1 - sl[i]) if sl[i] > 0 else 0.0
            tpl = ep * (1 + tp) if tp > 0 else 0.0
            br[i] -= sz * fee
    return br, te[:nt], tx[:nt], tr[:nt], ts[:nt]


_F = {}


def feats(sym="BTCUSDT", tf="30m"):
    if (sym, tf) in _F:
        return _F[(sym, tf)]
    df, f = smc.features(sym, tf)
    h4, d1 = q.load(sym, "4h"), q.load(sym, "1d")
    f["atr4"] = q.align(h4, q.atr(h4.high.to_numpy(), h4.low.to_numpy(), h4.close.to_numpy(), 14), df)
    f["sma50_d"] = q.align(d1, q.sma(d1.close.to_numpy(), 50), df)
    f["ema21_d"] = q.align(d1, q.ema(d1.close.to_numpy(), 21), df)
    r = np.log(d1.close).diff()
    f["vol30"] = q.align(d1, (r.rolling(30).std() * np.sqrt(365)).to_numpy(), df)
    _F[(sym, tf)] = (df, f)
    return df, f


def levels(df, f, n):
    return smc.swing_levels(df, f, n)


def cross_up(c, lvl):
    prev = np.r_[np.nan, c[:-1]]
    return np.nan_to_num((c > lvl) & (prev <= lvl)).astype(bool)


def cross_dn(c, lvl):
    prev = np.r_[np.nan, c[:-1]]
    return np.nan_to_num((c < lvl) & (prev >= lvl)).astype(bool)


def run(df, enter, exit_a, exit_b=None, use_b=None, sl=0.05, be=0.03, size=1.0, tp=0.75, trail_k=0.0, trail=None):
    n = len(df)
    arr = lambda v, dt=float: np.asarray(v, dt) if np.ndim(v) else np.full(n, v, dt)
    exit_b = exit_a if exit_b is None else exit_b
    use_b = np.zeros(n, bool) if use_b is None else np.asarray(use_b, bool)
    ta = trail if trail is not None else np.full(n, np.nan)
    return bt(df.open.to_numpy(), df.high.to_numpy(), df.low.to_numpy(), df.close.to_numpy(),
              np.asarray(enter, bool), np.asarray(exit_a, bool), np.asarray(exit_b, bool), use_b,
              arr(sl), arr(be), arr(size), tp, ta, arr(trail_k), FEE)


def yearly(df, br):
    s = pd.Series(br, index=df.tc.dt.tz_convert(None).to_numpy())
    s = s[(s.index >= "2020-01-01") & (s.index < "2026-12-04")]
    eq = (1 + s).cumprod()
    ye = eq.resample("YE").last()
    yr = ye.pct_change(); yr.iloc[0] = ye.iloc[0] - 1
    return {int(k.year): float(v) * 100 for k, v in yr.items()}


def bh_yearly(sym="BTCUSDT"):
    d = q.load(sym, "1d"); d = d[d.t >= pd.Timestamp("2020-01-01", tz="UTC")]
    out = {}
    for y, g in d.groupby(d.t.dt.year):
        out[int(y)] = (g.close.iloc[-1] / g.open.iloc[0] - 1) * 100
    return out


def summary(df, br, tx, tr, sym="BTCUSDT"):
    m = {k: q.metrics(df.tc, br, tx, tr, s, e) for k, (s, e) in
         {"is": (q.IS_START, q.IS_END), "oos": (q.OOS_START, q.OOS_END), "full": (q.IS_START, q.OOS_END)}.items()}
    y = yearly(df, br); b = bh_yearly(sym)
    ex = {yy: y.get(yy, 0) - b[yy] for yy in YEARS}
    up = [yy for yy in YEARS if b[yy] > 0]; dn = [yy for yy in YEARS if b[yy] <= 0]
    row = {"total": m["full"]["total"] * 100, "cagr": m["full"]["cagr"] * 100, "mdd": m["full"]["mdd"] * 100,
           "calmar": m["full"]["calmar"], "sharpe": m["full"]["sharpe"], "is_calmar": m["is"]["calmar"],
           "oos_calmar": m["oos"]["calmar"], "oos_cagr": m["oos"]["cagr"] * 100, "trades": m["full"]["trades"],
           "win": m["full"]["win"] * 100, "beat_yrs": sum(ex[yy] > 0 for yy in YEARS),
           "beat_up": sum(ex[yy] > 0 for yy in up), "beat_dn": sum(ex[yy] > 0 for yy in dn),
           "pos_yrs": sum(y.get(yy, 0) > 0 for yy in YEARS)}
    row.update({f"y{yy % 100}": y.get(yy, 0) for yy in YEARS})
    return row


def window_levels(df, n, win=1000):
    """Engine-exact last swing top/bottom per bar: LiveSignalEngine recomputes
    compute_swings_arr on its rolling 1000-candle buffer, so a swing is only
    known if it (and the opposite swing before it) lies inside the window;
    otherwise the engine falls back to the current bar's high / low."""
    hi, lo = df.high.to_numpy(float), df.low.to_numpy(float)
    N = len(hi)
    from numpy.lib.stride_tricks import sliding_window_view
    idx = np.arange(n, N)
    upper = sliding_window_view(hi, n).max(axis=1)[idx - n + 1]
    lower = sliding_window_view(lo, n).min(axis=1)[idx - n + 1]
    hl, ll_ = hi[idx - n], lo[idx - n]
    ev = np.full(N, -1)
    e = np.full(len(idx), -1); e[ll_ < lower] = 1; e[hl > upper] = 0
    ev[idx] = e
    piv_hi = np.full(N, np.nan); piv_lo = np.full(N, np.nan)
    piv_hi[idx] = hl; piv_lo[idx] = ll_
    return _window_levels(ev, piv_hi, piv_lo, hi, lo, n, win)


@njit(cache=True)
def _window_levels(ev, piv_hi, piv_lo, hi, lo, n, win):
    N = len(ev)
    top = np.empty(N); btm = np.empty(N)
    prev_ev_idx = -1; prev_ev = -1
    last_top_j = -1; last_top_p = -1; last_btm_j = -1; last_btm_p = -1
    for i in range(N):
        if ev[i] >= 0:
            if ev[i] == 0 and prev_ev == 1:
                last_top_j = i; last_top_p = prev_ev_idx
            if ev[i] == 1 and prev_ev == 0:
                last_btm_j = i; last_btm_p = prev_ev_idx
            prev_ev = ev[i]; prev_ev_idx = i
        ws = i - win + 1
        if ws < 0:
            ws = 0
        lim = ws + n  # first bar whose event is computable inside the window
        top[i] = piv_hi[last_top_j] if last_top_j >= 0 and last_top_p >= lim else hi[i]
        btm[i] = piv_lo[last_btm_j] if last_btm_j >= 0 and last_btm_p >= lim else lo[i]
    return top, btm
