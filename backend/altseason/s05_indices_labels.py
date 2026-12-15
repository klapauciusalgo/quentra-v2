"""Step 5: market-structure proxies (TOTAL, TOTAL2, TOTAL3, OTHERS, dominance), alt baskets and ALTSEASON labels.

Outputs (data/altseason/):
  market_daily.parquet   date-indexed: btc/eth close, ethbtc, mcap proxies, dominance proxies, stablecoins, baskets, universe sizes
  labels_daily.parquet   date-indexed label columns (see docs/altseason_data.md)
  labels_weekly.parquet  weekly (W-SUN) last value of labels_daily (forward labels: max within week)
  episodes.csv           distinct episodes for every forward-label definition
All "top-N" memberships are point-in-time (rank on information available at date t only).
"""
import numpy as np, pandas as pd

from paths import D
close = pd.read_parquet(D + 'close_wide.parquet')
vol = pd.read_parquet(D + 'volume_wide.parquet')
mcap = pd.read_parquet(D + 'mcap_wide.parquet')
days = close.index
alts = [c for c in close.columns if c != 'BTC']
REAL_START = pd.Timestamp('2018-01-01')  # before this the Binance alt universe is too thin (< ~50 alts w/ 90d history)

# ---------------------------------------------------------------- point-in-time eligibility / ranks
age = close.notna().cumsum()  # days of history so far
ret1 = close.pct_change(fill_method=None).clip(-0.9, 3.0)  # clip glitches (redenominations, dead-tail prints)
vol30 = vol.rolling(30, min_periods=20).median()  # trailing 30d median USD volume (no look-ahead)
elig90 = (age >= 90) & close.notna()
elig30 = (age >= 30) & close.notna()


def topn(score, elig, n, cols):
    s = score[cols].where(elig[cols])
    rk = s.rank(axis=1, ascending=False, method='first')
    return rk <= n


vrank = vol30[alts].where(elig30[alts]).rank(axis=1, ascending=False, method='first')
mrank = mcap[alts].where(elig30[alts] & mcap[alts].notna()).rank(axis=1, ascending=False, method='first')

# ---------------------------------------------------------------- market-cap proxies / dominance
btc_m = mcap['BTC']; eth_m = mcap['ETH']
st = pd.read_parquet(D + 'stablecoins_defillama.parquet').set_index('date').reindex(days).ffill()
# DefiLlama misses Omni-layer USDT before ~mid-2019 -> patch USDT with approximate public supply anchors until 2020-03
USDT_ANCH = {'2017-07-01': 0.10e9, '2017-10-01': 0.44e9, '2017-12-31': 1.37e9, '2018-01-31': 2.2e9, '2018-06-30': 2.6e9,
             '2018-09-30': 2.8e9, '2018-12-31': 1.9e9, '2019-03-31': 2.0e9, '2019-06-30': 3.3e9, '2019-09-30': 4.0e9,
             '2019-12-31': 4.1e9, '2020-03-31': 4.6e9}
ua = pd.Series(USDT_ANCH); ua.index = pd.to_datetime(ua.index)
ua = ua.reindex(ua.index.union(days)).interpolate('time').reindex(days)
patch = (days <= pd.Timestamp('2020-03-31'))
usdt_adj = st.usdt.copy(); usdt_adj[patch] = np.fmax(st.usdt[patch].fillna(0), ua[patch])
st['stable_total'] = st.stable_total.fillna(0) - st.usdt.fillna(0) + usdt_adj
st['usdt'] = usdt_adj
alt_m = mcap[alts].sum(axis=1, min_count=1)
total_ex_st = btc_m + alt_m
total = total_ex_st + st.stable_total.fillna(0)
mtop10 = mcap.where(mcap.rank(axis=1, ascending=False, method='first') <= 10).sum(axis=1)
mk = pd.DataFrame(index=days)
mk['btc_close'] = close['BTC']; mk['eth_close'] = close['ETH']; mk['ethbtc'] = close['ETH'] / close['BTC']
mk['btc_mcap'] = btc_m; mk['eth_mcap'] = eth_m
mk['stable_mcap'] = st.stable_total; mk['usdt_mcap'] = st.usdt; mk['usdc_mcap'] = st.usdc
mk['total_proxy'] = total; mk['total2_proxy'] = total - btc_m; mk['total3_proxy'] = total - btc_m - eth_m
mk['total3_ex_stables'] = total_ex_st - btc_m - eth_m
mk['others_proxy'] = total_ex_st - mtop10  # TOTAL minus top-10 (ex stables), point-in-time top-10 by mcap proxy
mk['btc_dom'] = btc_m / total; mk['eth_dom'] = eth_m / total; mk['stable_dom'] = st.stable_total / total
mk['btc_dom_ex_stables'] = btc_m / total_ex_st
mk['n_alts_listed'] = close[alts].notna().sum(axis=1)
mk['n_alts_90d'] = elig90[alts].sum(axis=1)
mk['n_alts_with_mcap'] = mcap[alts].notna().sum(axis=1)

# ---------------------------------------------------------------- alt baskets (daily rebalanced, membership decided at t-1)
def basket(member, weights=None):
    m = member.shift(1).fillna(False).astype(bool)
    r = ret1[alts].where(m)
    if weights is None:
        br = r.mean(axis=1)
    else:
        w = weights[alts].shift(1).where(m)
        br = (r * w).sum(axis=1) / w.where(r.notna()).sum(axis=1)
    return (1 + br.fillna(0)).cumprod()


btc_idx = (1 + ret1['BTC'].fillna(0)).cumprod()
top50v = topn(vol30, elig30, 50, alts); top100v = topn(vol30, elig30, 100, alts)
top50m = (mrank <= 50)
mk['basket_ew50v'] = basket(top50v)            # equal-weight top-50 by 30d volume
mk['basket_ew100v'] = basket(top100v)
mk['basket_mw50m'] = basket(top50m, mcap)      # mcap-proxy weighted top-50 by mcap proxy
for b in ['basket_ew50v', 'basket_ew100v', 'basket_mw50m']:
    mk[b + '_btc'] = mk[b] / btc_idx           # basket relative to BTC (the main altseason ratio)
# chain-linked (divisor-adjusted) TOTAL3 index: cap-weighted return of all alts ex-ETH with an mcap proxy;
# immune to the level jumps that new listings cause in the raw total3 sum
a3 = [c for c in alts if c != 'ETH']
w3 = mcap[a3].shift(1)
r3 = ret1[a3]
tr3 = (w3 * r3).sum(axis=1) / w3.where(r3.notna()).sum(axis=1)
mk['total3_idx'] = (1 + tr3.fillna(0)).cumprod()
mk['total3_idx_btc'] = mk['total3_idx'] / btc_idx
mk['total3_btc'] = mk['total3_ex_stables'] / btc_m  # raw level ratio (affected by listings; informational only)
mk.to_parquet(D + 'market_daily.parquet', compression='zstd')

# ---------------------------------------------------------------- labels
L = pd.DataFrame(index=days)
# (a) blockchaincenter-style index (lagging): share of top-50 alts whose 90d return beats BTC
r90 = close / close.shift(90) - 1
for nm, rank in [('vol', vrank), ('mcap', mrank)]:
    mem = (rank <= 50) & elig90[alts]
    beat = (r90[alts].gt(r90['BTC'], axis=0)) & mem
    L[f'bc_index_{nm}'] = 100 * beat.sum(axis=1) / mem.sum(axis=1).replace(0, np.nan)
    L[f'bc_n_{nm}'] = mem.sum(axis=1)
    # forward version: membership fixed at t, return t -> t+90 (delisted coins: last price carried forward)
    cf = close.ffill(limit=None)
    f90 = cf.shift(-90) / cf - 1
    fbeat = (f90[alts].gt(f90['BTC'], axis=0)) & mem
    valid = f90['BTC'].notna()
    L[f'bc_fwd_index_{nm}'] = (100 * fbeat.sum(axis=1) / mem.sum(axis=1).replace(0, np.nan)).where(valid)
for nm in ['vol', 'mcap']:
    L[f'bc_altseason_{nm}'] = (L[f'bc_index_{nm}'] >= 75).astype('int8')
    L[f'bc_btcseason_{nm}'] = (L[f'bc_index_{nm}'] <= 25).astype('int8')
    L[f'bc_fwd_altseason_{nm}'] = (L[f'bc_fwd_index_{nm}'] >= 75).astype('float32').where(L[f'bc_fwd_index_{nm}'].notna())


# (b) forward-looking basket/BTC onset labels: max gain of ratio over next N days >= X
def fwd_max_gain(s, n):
    a = s.values; out = np.full(len(a), np.nan)
    for i in range(len(a) - n):
        out[i] = np.nanmax(a[i + 1:i + n + 1]) / a[i] - 1
    return pd.Series(out, index=s.index)


def fwd_max_drop(s, n):  # for dominance (level, not ratio): max decline in pp over next n days
    a = s.values; out = np.full(len(a), np.nan)
    for i in range(len(a) - n):
        out[i] = a[i] - np.nanmin(a[i + 1:i + n + 1])
    return pd.Series(out, index=s.index)


SPECS = []
for ser in ['basket_ew50v_btc', 'basket_mw50m_btc', 'total3_idx_btc', 'ethbtc']:
    for n in (30, 60, 90):
        g = fwd_max_gain(mk[ser], n)
        L[f'fwdgain_{ser}_{n}d'] = g.astype('float32')
        xs = (0.5, 1.0) if ser != 'ethbtc' else (0.25, 0.5)
        if ser.startswith('basket'): xs = (0.3, 0.5, 1.0)
        for x in xs:
            col = f'onset_{ser}_{int(x * 100)}pct_{n}d'
            L[col] = (g >= x).astype('float32').where(g.notna())
            SPECS.append((col, ser, n, x))
# (c) ETH/BTC lagging + dominance labels
L['ethbtc_ret90'] = (mk.ethbtc / mk.ethbtc.shift(90) - 1).astype('float32')
L['ethbtc_up30_90d'] = (L.ethbtc_ret90 >= 0.30).astype('int8')
L['btc_dom_chg30_pp'] = (100 * (mk.btc_dom - mk.btc_dom.shift(30))).astype('float32')
L['dom_drop_lag_3pp_30d'] = (L.btc_dom_chg30_pp <= -3).astype('int8')
for n in (30, 60, 90):
    dd = 100 * fwd_max_drop(mk.btc_dom_ex_stables, n)
    L[f'fwd_domdrop_pp_{n}d'] = dd.astype('float32')
    for x in (5, 10):
        col = f'onset_domdrop_{x}pp_{n}d'
        L[col] = (dd >= x).astype('float32').where(dd.notna())
        SPECS.append((col, 'btc_dom_ex_stables', n, x))
L = L[L.index >= pd.Timestamp('2017-10-01')]
L.to_parquet(D + 'labels_daily.parquet', compression='zstd')
wk = L.resample('W-SUN').last()
fcols = [c for c in L.columns if c.startswith('onset_') or c.startswith('bc_fwd_altseason')]
wk[fcols] = L[fcols].resample('W-SUN').max()
wk.to_parquet(D + 'labels_weekly.parquet', compression='zstd')


# ---------------------------------------------------------------- episodes
def episodes(flag, ser, n, merge_gap=21):
    f = flag.fillna(0).values.astype(bool); idx = flag.index
    on = np.where(f)[0]
    if len(on) == 0: return []
    groups = [[on[0], on[0]]]
    for i in on[1:]:
        if i - groups[-1][1] <= merge_gap: groups[-1][1] = i
        else: groups.append([i, i])
    out = []
    s = mk[ser].reindex(idx)  # same index as the flag (label-aligned)
    dom = ser == 'btc_dom_ex_stables'
    for a, b in groups:
        t0 = idx[a]; t1 = idx[min(b + n, len(idx) - 1)]
        win = s.loc[t0:t1]
        pk = win.idxmin() if dom else win.idxmax()
        after = s.loc[pk:]
        # end = first day after peak where the move is clearly over: ratio -20% from peak, or dominance +3pp from trough
        brk = after[(after >= s[pk] + 0.03)] if dom else after[(after <= 0.8 * s[pk])]
        end = brk.index[0] if len(brk) else after.index[-1]
        if n == 0: end = idx[b]
        g = lambda c, t: mk[c].get(t, np.nan)
        out.append(dict(onset=t0.date(), last_signal=idx[b].date(), peak=pk.date(), end=end.date(),
                        days_onset_to_peak=(pk - t0).days,
                        magnitude=(100 * (s[pk] - s[t0])) if dom else (s[pk] / s[t0] - 1),
                        btc_dom_onset=g('btc_dom', t0), btc_dom_peak=g('btc_dom', pk), btc_dom_end=g('btc_dom', end),
                        ethbtc_chg=g('ethbtc', pk) / g('ethbtc', t0) - 1, btc_usd_chg=g('btc_close', pk) / g('btc_close', t0) - 1,
                        ew50_btc_chg=g('basket_ew50v_btc', pk) / g('basket_ew50v_btc', t0) - 1))
    # merge consecutive episodes that share the same peak / start before the previous peak
    merged = []
    for e in out:
        if merged and pd.Timestamp(e['onset']) <= pd.Timestamp(merged[-1]['peak']) and n > 0:
            merged[-1]['last_signal'] = e['last_signal']
            continue
        merged.append(e)
    return merged


ep = []
for col, ser, n, x in SPECS:
    for e in episodes(L[col], ser, n):
        ep.append(dict(label=col, series=ser, horizon_d=n, threshold=x, **e))
# lagging bc index episodes (runs of index >= 75)
for nm in ['vol', 'mcap']:
    for e in episodes(L[f'bc_altseason_{nm}'], 'basket_ew50v_btc', 0, merge_gap=14):
        ep.append(dict(label=f'bc_altseason_{nm}', series='bc_index', horizon_d=90, threshold=75, **e))
ep = pd.DataFrame(ep)
ep['pre2018_thin_universe'] = pd.to_datetime(ep.onset) < REAL_START
ep.to_csv(D + 'episodes.csv', index=False, float_format='%.4f')
print(ep.groupby('label').size().to_string())
