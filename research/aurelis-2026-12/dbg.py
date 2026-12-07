import json, numpy as np, pandas as pd
import alib as A
df, f = A.feats()
led = next(s for s in json.load(open('/home/ubuntu/quentra/Quentra/backend/runtime/catalogs/strategies.json')) if s['id']=='pippo-30m-alpha')['trades']
for t in led[:4]:
    print({k: t[k] for k in ('trade_no','entry_time','exit_time','entry_price','exit_price','net_return_pct','exit_reason')})
    hit = df[np.isclose(df.close, t['entry_price'])][['t','open','high','low','close']]
    print(hit[(hit.t > pd.Timestamp(t['entry_time'],tz='UTC')-pd.Timedelta(days=3)) & (hit.t < pd.Timestamp(t['entry_time'],tz='UTC')+pd.Timedelta(days=3))])
c = df.close.to_numpy()
te_, _ = A.window_levels(df, 36); tm_, _ = A.window_levels(df, 100)
reg = np.asarray(A.smc.regime(f, "4h_1h"), bool)
i = df.index[df.t == pd.Timestamp('2020-01-26 17:00', tz='UTC')][0]
for k in range(i-2, i+2):
    print(df.t[k], c[k], 'lvl', te_[k], 'maj', tm_[k], 'reg', reg[k], 'c4', f['c4'][k], f['sma111_4'][k], 'c1', f['c1'][k], f['ema50_1'][k])
print('----- sim')
tx_, bx_ = A.window_levels(df, 96); _, bm_ = A.window_levels(df, 100)
enter = A.cross_up(c, te_) & ~np.isclose(tm_, te_) & reg
exit_ = A.cross_dn(c, bx_) & ~np.isclose(bm_, bx_)
br, te, tx, tr, ts = A.run(df, enter, exit_, sl=0.05, be=0.03)
for a, b, r in zip(te, tx, tr):
    if pd.Timestamp('2019-12-20', tz='UTC') <= df.t[a] <= pd.Timestamp('2020-04-01', tz='UTC'):
        print(df.t[a], c[a], '->', df.t[b], round(r*100, 2))
j = df.index[df.t == pd.Timestamp('2020-01-23 09:00', tz='UTC')][0]
for k in range(j-1, j+2):
    print(df.t[k], c[k], 'exitlvl', bx_[k], 'maj_btm', bm_[k], 'exit', exit_[k])
