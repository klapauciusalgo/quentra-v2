"""Locate the mark-to-market max drawdown (which trade sets the peak and trough)."""
import numpy as np, pandas as pd, elib as E
for sym in ("ETHUSDT", "BTCUSDT"):
    m = E.M2(sym)
    for name, p in (("base", {}), ("be2.5_ex144", dict(be=0.025, ex=144))):
        tt = m.sim(**p); eq = 1.0; peak = 1.0; pk_t = None; worst = (0, None, None)
        for a, b, x in zip(tt.te, tt.tx, tt.r):
            ep = m.c[a]
            for i in range(a + 1, b + 1):
                v_lo = eq * (1 + m.l[i] / ep - 1 - E.FEE) if i < b + 1 else None
                if v_lo / peak - 1 < worst[0]: worst = (v_lo / peak - 1, pk_t, m.t.iloc[i])
                if i < b:
                    v = eq * (1 + m.c[i] / ep - 1 - E.FEE)
                    if v > peak: peak, pk_t = v, m.t.iloc[i]
            eq *= 1 + x
            if eq > peak: peak, pk_t = eq, m.t.iloc[b]
        print(sym, name, "MTM DD %.1f%% peak %s trough %s" % (worst[0] * 100, worst[1], worst[2]))
        eqc = np.cumprod(1 + tt.r.to_numpy()); dd = eqc / np.maximum.accumulate(eqc) - 1; j = dd.argmin()
        k = np.argmax(eqc[:j + 1]); print("   closed DD %.1f%% from exit %s to exit %s" % (dd[j] * 100, tt.exit_t.iloc[k], tt.exit_t.iloc[j]))
