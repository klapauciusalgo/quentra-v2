import json, numpy as np, pandas as pd
import slib as S
a = S.Asset("BTCUSDT")
res = a.run(short=None)
st = S.stats(a, res)
br, te, tx, tr, td, side = res
led = [t for t in next(s for s in json.load(open('/home/ubuntu/quentra/Quentra/backend/runtime/catalogs/strategies.json')) if s['id']=='pippo-30m-alpha')['trades']]
lk = {pd.Timestamp(t['entry_time'], tz='UTC'): t['net_return_pct'] for t in led}
sim = {a.df.t.iloc[e]: r*100 for e, r in zip(te, tr) if a.df.t.iloc[e] >= pd.Timestamp('2020-01-01', tz='UTC')}
common = set(lk) & set(sim)
print('ledger', len(lk), 'sim', len(sim), 'common', len(common), 'diffs', sum(abs(lk[k]-sim[k])>0.02 for k in common))
print({k: round(v, 2) for k, v in st.items() if k.startswith(('total','cagr','mdd','L_'))})
