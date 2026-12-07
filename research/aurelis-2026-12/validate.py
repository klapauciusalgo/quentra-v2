import json
import numpy as np, pandas as pd
import alib as A
df, f = A.feats()
c = df.close.to_numpy()
te_, be_ = A.window_levels(df, 36); tx_, bx_ = A.window_levels(df, 96); tm_, bm_ = A.window_levels(df, 100)
reg = np.asarray(A.smc.regime(f, "4h_1h"), bool)
enter = A.cross_up(c, te_) & ~np.isclose(tm_, te_) & reg
exit_ = A.cross_dn(c, bx_) & ~np.isclose(tm_, bx_)
br, te, tx, tr, ts = A.run(df, enter, exit_, sl=0.05, be=0.03)
print(A.summary(df, br, tx, tr))
led = [t for t in next(s for s in json.load(open('/home/ubuntu/quentra/Quentra/backend/runtime/catalogs/strategies.json')) if s['id']=='pippo-30m-alpha')['trades']]
lk = {pd.Timestamp(t['entry_time'], tz='UTC'): t for t in led}
sim = {df.t.iloc[a]: (round(tr[k]*100, 2), df.t.iloc[b]) for k, (a, b) in enumerate(zip(te, tx)) if df.t.iloc[a] >= pd.Timestamp('2020-01-01', tz='UTC')}
common = set(lk) & set(sim)
diff = [k for k in common if abs(sim[k][0] - lk[k]['net_return_pct']) > 0.02]
print('ledger', len(lk), 'sim', len(sim), 'common', len(common), 'ret diffs', len(diff))
print('only ledger', sorted(set(lk) - set(sim))[:5]); print('only sim', sorted(set(sim) - set(lk))[:5])
print('bh', {k: round(v, 1) for k, v in A.bh_yearly().items()})
