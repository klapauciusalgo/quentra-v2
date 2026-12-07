"""Generic engine-exact simulator for the swing-breakout algorithms, with an optional close-based trailing stop.

Rules as in LiveSignalEngine: entry on a close crossing the last entry-swing level (prev close on the other side),
regime + confluence; structural exit on a close crossing the last exit-swing level (+ confluence, which for LONG
compares the major TOP with the exit level and for SHORT the major BOTTOM with the exit level); stop/target/partial
checked on later bars with gap fills, stop first; breakeven and partial update at close, effective next bar; trailing
stop = best close since entry -/+ trail, only tightening, effective next bar. Swings from the engine's rolling
1000-candle window. Trade returns are static (no per-bar re-sizing) and fees are 0.18% round trip on the notional.
"""
import sys, json
import numpy as np, pandas as pd
from numba import njit
sys.path.insert(0, "/home/ubuntu/quentra/Quentra/research/aurelis-2026-12"); sys.path.insert(0, "/home/ubuntu/quentra/Quentra/research/quant-2026-12")
import alib as A
from alib import q

KL = "/tmp/claude-1000/-home-ubuntu/f28be248-cc0d-4ad4-8d43-7c482c8fdb69/scratchpad/klines_v4"
q.KL = KL; A.q.KL = KL
FEE = 0.0009
CATALOG = {"BTCUSDT": "/home/ubuntu/quentra/Quentra/backend/runtime/catalogs/strategies.json",
           "ETHUSDT": "/home/ubuntu/quentra/Quentra/backend/runtime/catalogs/strategies_eth.json"}

ALGOS = {
    "pippo-1h-enhanced": dict(name="Elaris", tf="1h", d=1, maj=50, ent=16, ex=48, sl=0.05, be=0.04, tp=0.75, reg="4h"),
    "pippo-30m-alpha": dict(name="Aurelis", tf="30m", d=1, maj=100, ent=36, ex=96, sl=0.05, be=0.03, tp=0.75, reg="4h_1h", strong=True),
    "pippo-4h-original": dict(name="Orvane", tf="4h", d=1, maj=50, ent=5, ex=5, sl=0.15, be=0.0, tp=0.75, reg="4h"),
    "pippo-30m-scalp": dict(name="Tessara", tf="30m", d=1, maj=100, ent=36, ex=96, sl=0.05, be=0.04, tp=0.75, reg="4h_1h", ptp=0.04, pw=0.30),
    "pippo-30m-short-v2-a": dict(name="Noxara", tf="30m", d=-1, maj=64, ent=32, ex=48, sl=0.05, be=0.015, tp=0.12, reg="w55_4h"),
    "pippo-30m-short-v2-b": dict(name="Velora", tf="30m", d=-1, maj=64, ent=28, ex=48, sl=0.05, be=0.025, tp=0.20, reg="w55"),
    "pippo-30m-short-v2-c": dict(name="Sorevia", tf="30m", d=-1, maj=64, ent=32, ex=16, sl=0.06, be=0.025, tp=0.50, reg="w55_4h"),
}


@njit(cache=True)
def bt(o, h, l, c, d, enter, exit_a, exit_b, use_b, sl_a, be_a, tp, ptp, pw, trail):
    n = len(c)
    te = np.empty(n, np.int64); tx = np.empty(n, np.int64); tr = np.empty(n)
    nt = 0; inp = False
    ep = 0.0; stop = 0.0; tpl = 0.0; beon = False; ei = 0; mb = False; ext = 0.0
    bp = 0.0; pdone = False; ppx = 0.0
    for i in range(1, n):
        if inp:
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
                sig = exit_b[i] if mb else exit_a[i]
                if sig:
                    px = c[i]
            # partial take-profit (fills inside the bar, also on an exit bar)
            if ptp > 0 and not pdone:
                lvl = ep * (1 + d * ptp)
                if (d == 1 and h[i] >= lvl) or (d == -1 and l[i] <= lvl):
                    pdone = True
                    if d == 1:
                        ppx = o[i] if o[i] > lvl else lvl
                    else:
                        ppx = o[i] if o[i] < lvl else lvl
                    if px < 0:
                        beon = True
                        b = ep * (1 + d * 0.002)
                        if (d == 1 and b > stop) or (d == -1 and b < stop):
                            stop = b
            if px > 0:
                rem = d * (px / ep - 1.0)
                if pdone:
                    g = pw * d * (ppx / ep - 1.0) + (1 - pw) * rem
                else:
                    g = rem
                te[nt] = ei; tx[nt] = i; tr[nt] = g - 2 * FEE
                nt += 1; inp = False
                continue
            if bp > 0 and not beon and ((d == 1 and h[i] >= ep * (1 + bp)) or (d == -1 and l[i] <= ep * (1 - bp))):
                beon = True
                b = ep * (1 + d * 0.002)
                if (d == 1 and b > stop) or (d == -1 and b < stop):
                    stop = b
            if trail > 0:
                if (d == 1 and c[i] > ext) or (d == -1 and c[i] < ext):
                    ext = c[i]
                lv = ext * (1 - d * trail)
                if (d == 1 and lv > stop) or (d == -1 and lv < stop):
                    stop = lv
        elif enter[i]:
            inp = True; ep = c[i]; ei = i; beon = False; mb = use_b[i]; ext = c[i]; pdone = False
            bp = be_a[i]
            stop = ep * (1 + d * (-sl_a[i])) if sl_a[i] > 0 else 0.0
            tpl = ep * (1 + d * tp) if tp > 0 else 0.0
    return te[:nt], tx[:nt], tr[:nt]


class Model:
    def __init__(self, sid, sym):
        cfg = ALGOS[sid]; self.sid, self.sym, self.cfg = sid, sym, cfg
        A._F.clear(); A.smc._cache.clear()
        df, f = A.smc.features(sym, cfg["tf"]); self.df, self.f = df, f
        c = df.close.to_numpy(); self.c = c
        lv = lambda n: A.window_levels(df, n)
        top_m, btm_m = lv(cfg["maj"]); top_e, btm_e = lv(cfg["ent"]); top_x, btm_x = lv(cfg["ex"])
        nz = lambda x: np.nan_to_num(x).astype(bool)
        bull4 = nz(f["c4"] >= f["sma111_4"]); bull1 = nz(f["c1"] >= f["ema50_1"]); wbull = nz(f["cw"] >= f["ma55_w"])
        reg = {"4h": bull4, "4h_1h": bull4 & bull1, "w55": ~wbull, "w55_4h": ~wbull & ~bull4}[cfg["reg"]]
        if cfg["d"] == 1:
            self.enter = A.cross_up(c, top_e) & ~np.isclose(top_m, top_e) & reg
            self.exit = A.cross_dn(c, btm_x) & ~np.isclose(top_m, btm_x)
        else:
            self.enter = A.cross_dn(c, btm_e) & ~np.isclose(btm_m, btm_e) & reg
            self.exit = A.cross_up(c, top_x) & ~np.isclose(btm_m, top_x)
        n = len(c)
        self.use_b = np.zeros(n, bool); self.exit_b = self.exit
        self.sl = np.full(n, cfg["sl"]); self.be = np.full(n, cfg["be"])
        if cfg.get("strong"):
            d1 = q.load(sym, "1d"); cl = d1.close.to_numpy()
            mom = q.align(d1, cl / np.r_[np.full(90, np.nan), cl[:-90]] - 1, df)
            M = nz((f["cd"] >= f["sma200_d"]) & (mom > 0.2))
            d1df = A.feats(sym)[1] if False else None
            sma50 = q.align(d1, q.sma(cl, 50), df)
            self.exit_b = nz(f["cd"] < sma50); self.use_b = M
            self.sl = np.where(M, 0.15, cfg["sl"]); self.be = np.where(M, 0.0, cfg["be"])
        self.years = df.t.dt.year.to_numpy()
        self.start = pd.Timestamp("2020-01-01", tz="UTC")

    def run(self, trail=0.0):
        cfg = self.cfg; df = self.df
        te, tx, tr = bt(df.open.to_numpy(), df.high.to_numpy(), df.low.to_numpy(), self.c, cfg["d"], self.enter, self.exit,
                        self.exit_b, self.use_b, self.sl, self.be, cfg["tp"], cfg.get("ptp", 0.0), cfg.get("pw", 0.0), trail)
        keep = (df.t.iloc[te] >= self.start).to_numpy()
        return te[keep], tx[keep], tr[keep]

    def mtm_dd(self, te, tx, tr):
        """Max drawdown of equity marked to market with static positions (worst adverse extreme inside each trade)."""
        d = self.cfg["d"]; eq = 1.0; peak = 1.0; worst = 0.0
        hi, lo, c = self.df.high.to_numpy(), self.df.low.to_numpy(), self.c
        for a, b, r in zip(te, tx, tr):
            ep = c[a]
            seg_close = c[a + 1:b]; seg_adv = (lo if d == 1 else hi)[a + 1:b + 1]
            if len(seg_close):
                peak = max(peak, (eq * (1 + d * (seg_close / ep - 1) - FEE)).max())
            if len(seg_adv):
                worst = min(worst, (eq * (1 + d * (seg_adv / ep - 1) - FEE)).min() / peak - 1)
            eq *= 1 + r; peak = max(peak, eq); worst = min(worst, eq / peak - 1)
        return worst

    def metrics(self, res):
        te, tx, tr = res
        yrs = self.df.t.iloc[te].dt.year.to_numpy()
        eq = np.cumprod(1 + tr); cdd = ((eq / np.maximum.accumulate(eq)) - 1).min() if len(tr) else 0
        isn, oos = yrs < 2024, yrs >= 2024
        w, ls = tr[tr > 0.001], tr[tr < -0.001]
        return {"trades": len(tr), "total": (eq[-1] - 1) * 100 if len(tr) else 0,
                "is": (np.prod(1 + tr[isn]) - 1) * 100, "oos": (np.prod(1 + tr[oos]) - 1) * 100,
                "dd_closed": cdd * 100, "dd_mtm": self.mtm_dd(te, tx, tr) * 100,
                "pf": w.sum() / -ls.sum() if ls.sum() < 0 else 99.0, "win": len(w) / max(len(tr), 1) * 100}

    def validate(self, res):
        te, tx, tr = res
        led = next(s for s in json.load(open(CATALOG[self.sym])) if s["id"] == self.sid)["trades"]
        lk = {pd.Timestamp(str(t["entry_time"]).replace(" UTC", ""), tz="UTC"): t["net_return_pct"] for t in led if t["status"] == "CLOSED"}
        sim = {self.df.t.iloc[e]: r * 100 for e, r in zip(te, tr)}
        common = set(lk) & set(sim)
        return len(lk), len(sim), len(common), sum(abs(lk[k] - sim[k]) > 0.05 for k in common)
