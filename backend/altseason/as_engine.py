"""Shared engine for the altseason early-warning search (agent 3).

Signal semantics (point-in-time): a rule is a boolean state S[t] computed from features at the close of day t.
  * persistence k-of-n: S'[t] = (sum of raw[t-n+1..t]) >= k
  * fire: S'[t] & no S' day in the previous `cool` days  -> an alert (rising edge after a quiet period)
Per target episode e (trough tr, peak pk, detection window [tr-PRE, pk]):
  * the episode is detected if S' is on at some day in the window; its signal date s = the last fire at or before
    the first on-day in the window (so an alert that fired shortly before the window and stayed on counts)
  * capture_e = log(R[pk]/R[s]) / log(R[pk]/R[tr]) clipped to [0, 1]   (R = EW top-50 alt basket / BTC)
    -> 1 = fired at the trough, 0.5 = half of the log move still ahead, 0 = fired after the move / missed
  * lead_tr = tr - s, lead_pk = pk - s (days)
False positive = a fire that is neither inside any episode window nor assigned to an episode.
Score = sum_e w_e * capture_e - LAMBDA * FP - LAMBDA_ON * (share of non-episode days with state ON);  w = 3 major, 1 minor, 0 neutral (neutral windows never give FP).
"""
import numpy as np, pandas as pd

from paths import D
O = D + 'search/'
PRE = 60
LAMBDA = 0.5
LAMBDA_ON = 4.0  # penalty x share of all non-episode eval days on which the state is ON (false-alarm exposure)
W = {'major': 3.0, 'minor': 1.0, 'neutral': 0.0}
EVAL_START = pd.Timestamp('2017-10-15')
CYCLES = [('C1_2017-18', '2017-08-01', '2018-12-31'), ('C2_2019-21', '2019-01-01', '2021-12-31'),
          ('C3_2022-24', '2022-01-01', '2024-12-31'), ('C4_2025-26', '2025-01-01', '2026-12-31')]
QLO = [0.05, 0.1, 0.2, 0.3, 0.4, 0.5]
QHI = [0.5, 0.6, 0.7, 0.8, 0.9, 0.95]


class Ctx:
    def __init__(self):
        self.X = pd.read_parquet(O + 'features.parquet')
        self.mk = pd.read_parquet(D + 'market_daily.parquet')
        self.days = self.X.index
        self.T = len(self.days)
        self.R = self.mk.basket_ew50v_btc.values.astype('float64')
        tg = pd.read_csv(O + 'targets.csv', parse_dates=['trough', 'peak'])
        self.tg = tg
        idx = {d: i for i, d in enumerate(self.days)}
        self.tr = np.array([idx[d] for d in tg.trough]); self.pk = np.array([idx[d] for d in tg.peak])
        self.a = np.maximum(self.tr - PRE, 0); self.b = self.pk
        self.w = np.array([W[c] for c in tg.cls])
        self.neutral = (tg.cls == 'neutral').values
        self.logmove = np.log(self.R[self.pk] / self.R[self.tr])
        win = np.zeros(self.T, bool)
        for a, b in zip(self.a, self.b): win[a:b + 1] = True
        self.win = win
        self.eval_mask = (self.days >= EVAL_START)
        cyc = np.zeros(self.T, np.int8) - 1
        for ci, (_, s, e) in enumerate(CYCLES):
            cyc[(self.days >= pd.Timestamp(s)) & (self.days <= pd.Timestamp(e))] = ci
        self.cyc = cyc
        self.ep_cyc = cyc[self.tr]
        self.years = self.eval_mask.sum() / 365.25
        self.out = self.eval_mask & ~win
        self.n_out = self.out.sum()

    def conditions(self):
        """Quantile-threshold conditions for every feature; duplicates removed. Returns (bool N x T, meta DataFrame)."""
        X = self.X.loc[self.eval_mask]
        conds, meta, seen = [], [], set()
        for f in self.X.columns:
            v = self.X[f].values
            qv = X[f].dropna()
            if len(qv) < 500: continue
            for op, qs in (('<', QLO), ('>', QHI)):
                for q in qs:
                    th = float(qv.quantile(q))
                    c = (v < th) if op == '<' else (v > th)
                    c = c & ~np.isnan(v) & self.eval_mask
                    fr = c[self.eval_mask].mean()
                    if fr < 0.01 or fr > 0.96: continue
                    key = np.packbits(c).tobytes()
                    if key in seen: continue
                    seen.add(key)
                    conds.append(c); meta.append((f, op, q, th, fr))
        import os
        if os.environ.get('AS_QUICK'):
            conds, meta = conds[::15], meta[::15]
        return np.array(conds), pd.DataFrame(meta, columns=['feature', 'op', 'q', 'thr', 'frac_on'])


def persist(S, k, n):
    if n == 1: return S
    cs = np.cumsum(S, axis=1, dtype=np.int16)
    out = cs.copy(); out[:, n:] -= cs[:, :-n]
    return out >= k


def evaluate(ctx, S, cool):
    """S: bool B x T (already persisted). Returns dict of per-combo metrics (numpy arrays)."""
    B, T = S.shape
    cs = np.cumsum(S, axis=1, dtype=np.int16)
    prev = np.zeros_like(cs)  # number of on-days in [t-cool, t-1]
    prev[:, 1:] = cs[:, :-1]
    if cool < T:
        prev[:, cool + 1:] -= cs[:, :-cool - 1]
    fire = S & (prev == 0)
    idx = np.arange(T, dtype=np.int16)
    lastfire = np.maximum.accumulate(np.where(fire, idx, np.int16(-1)), axis=1)
    E = len(ctx.tr)
    cap = np.zeros((B, E), np.float32); sdate = np.full((B, E), -1, np.int32)
    assigned = np.zeros((B, T), bool)
    rows = np.arange(B)
    for e in range(E):
        a, b = ctx.a[e], ctx.b[e]
        sub = S[:, a:b + 1]
        has = sub.any(1)
        j = a + sub.argmax(1)
        s = lastfire[rows, j]
        ok = has & (s >= 0)
        s = np.where(ok, s, 0)
        c = np.log(ctx.R[ctx.pk[e]] / ctx.R[s]) / ctx.logmove[e]
        cap[:, e] = np.where(ok, np.clip(c, 0, 1), 0)
        sdate[:, e] = np.where(ok, s, -1)
        assigned[rows[ok], s[ok]] = True
    fp_mat = fire & ~ctx.win & ~assigned
    fp_cyc = np.stack([fp_mat[:, ctx.cyc == ci].sum(1) for ci in range(len(CYCLES))], 1).astype(np.int16)
    nfire = fire.sum(1).astype(np.int16)
    on = S[:, ctx.eval_mask].mean(1).astype(np.float32)
    # per-cycle score
    sc_cyc = np.zeros((B, len(CYCLES)), np.float32)
    for ci in range(len(CYCLES)):
        m = ctx.ep_cyc == ci
        onout = S[:, ctx.out & (ctx.cyc == ci)].sum(1) / ctx.n_out
        sc_cyc[:, ci] = (cap[:, m] * ctx.w[m]).sum(1) - LAMBDA * fp_cyc[:, ci] - LAMBDA_ON * onout
    return dict(cap=cap, sdate=sdate, fp_cyc=fp_cyc, nfire=nfire, on=on, sc_cyc=sc_cyc, score=sc_cyc.sum(1))


class TopK:
    """Keep the K best rows for several objectives (overall + each leave-one-cycle-out train score)."""

    def __init__(self, K=400, ncyc=4):
        self.K = K; self.store = {o: [] for o in ['all'] + [f'loco{c}' for c in range(ncyc)]}
        self.thr = {o: -1e9 for o in self.store}

    def push(self, ids, m):
        sc = m['sc_cyc']; tot = sc.sum(1)
        for o in self.store:
            obj = tot if o == 'all' else tot - sc[:, int(o[4:])]
            sel = np.where(obj > self.thr[o])[0]
            if len(sel) == 0: continue
            if len(sel) > self.K:
                sel = sel[np.argpartition(-obj[sel], self.K)[:self.K]]
            self.store[o].append((obj[sel], ids[sel], {k: v[sel] for k, v in m.items()}))
            if sum(len(x[0]) for x in self.store[o]) > 4 * self.K: self._trim(o)

    def _trim(self, o):
        obj = np.concatenate([x[0] for x in self.store[o]])
        ids = np.concatenate([x[1] for x in self.store[o]])
        mm = {k: np.concatenate([x[2][k] for x in self.store[o]]) for k in self.store[o][0][2]}
        keep = np.argsort(-obj, kind='stable')[:self.K]
        self.store[o] = [(obj[keep], ids[keep], {k: v[keep] for k, v in mm.items()})]
        if len(keep) >= self.K: self.thr[o] = obj[keep[-1]]

    def result(self):
        for o in self.store:
            if self.store[o]: self._trim(o)
        return self.store
