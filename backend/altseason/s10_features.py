"""Step 10 (agent 3): point-in-time feature matrix + target episodes for altseason early-warning search.

Outputs (data/altseason/search/):
  features.parquet   date x feature, float32. Every value at date t uses data <= t only (signal at the close of t).
  feature_meta.csv   name, group, description
  targets.csv        target episodes (trough, peak, class major/minor/neutral, gains)
Rolling windows use min_periods = min(window, 60) so long-window features exist (with a shorter effective window)
early in 2017-18; this is still point-in-time.
"""
import numpy as np, pandas as pd

from paths import D
O = D + 'search/'
import os; os.makedirs(O, exist_ok=True)

mk = pd.read_parquet(D + 'market_daily.parquet')
close = pd.read_parquet(D + 'close_wide.parquet')
cbtc = pd.read_parquet(D + 'close_btc_wide.parquet')
vol = pd.read_parquet(D + 'volume_wide.parquet')
days = mk.index
alts = [c for c in close.columns if c != 'BTC']

F = {}; META = []


def add(name, s, group, desc):
    F[name] = s.astype('float32'); META.append((name, group, desc))


def mp(w):
    return min(w, 60)


def sma(s, w):
    return s.rolling(w, min_periods=mp(w)).mean()


def rsi(s, n):
    d = s.diff(); up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean(); dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


# ------------------------------------------------------------------ ratio-type series (log-domain features)
SER = {
    'A50': (mk.basket_ew50v_btc, 'EW top-50 (vol) alt basket / BTC'),
    'A100': (mk.basket_ew100v_btc, 'EW top-100 (vol) alt basket / BTC'),
    'AM': (mk.basket_mw50m_btc, 'mcap-weighted top-50 alt basket / BTC'),
    'T3': (mk.total3_idx_btc, 'TOTAL3 chain-linked index / BTC'),
    'E': (mk.ethbtc, 'ETH/BTC'),
    'OTH': (mk.others_proxy / mk.btc_mcap, 'OTHERS proxy / BTC mcap'),
    'AUSD': (mk.basket_ew50v, 'EW top-50 alt basket in USD'),
    'B': (mk.btc_close, 'BTC/USD'),
}
for k, (s, d) in SER.items():
    ls = np.log(s.astype('float64'))
    for n in [7, 14, 30, 60, 90]:
        add(f'{k}_roc{n}', ls - ls.shift(n), k, f'log change of {d} over {n}d')
    for n in [30, 90, 180, 365]:
        add(f'{k}_dhi{n}', ls - ls.rolling(n, min_periods=mp(n)).max(), k, f'log distance of {d} below its {n}d high (0 = at high)')
        add(f'{k}_dlo{n}', ls - ls.rolling(n, min_periods=mp(n)).min(), k, f'log distance of {d} above its {n}d low')
    for n in [20, 50, 100, 140, 200, 350]:
        add(f'{k}_sma{n}', ls - np.log(sma(s, n)), k, f'log({d} / SMA{n})')
    for a, b in [(20, 50), (20, 100), (50, 100), (50, 200), (100, 200)]:
        add(f'{k}_x{a}_{b}', np.log(sma(s, a) / sma(s, b)), k, f'log(SMA{a}/SMA{b}) of {d}')
    add(f'{k}_rsi14', rsi(ls, 14), k, f'RSI14 of {d}')
    add(f'{k}_rsi30', rsi(ls, 30), k, f'RSI30 of {d}')
    macd = ls.ewm(span=12, adjust=False).mean() - ls.ewm(span=26, adjust=False).mean()
    add(f'{k}_macdh', macd - macd.ewm(span=9, adjust=False).mean(), k, f'MACD(12,26,9) histogram of log {d}')
    # weekly RSI (approx: RSI on 7-day sampled closes, forward filled point-in-time)
    add(f'{k}_wrsi14', rsi(ls.rolling(1).mean().resample('W-SUN').last(), 14).reindex(days, method='ffill').shift(1), k,
        f'weekly RSI14 of {d} (last completed week)')

# ------------------------------------------------------------------ dominance-type series (pp features)
DOM = {'DOM': (mk.btc_dom_ex_stables, 'BTC dominance ex-stables (proxy)'),
       'DOMS': (mk.btc_dom, 'BTC dominance incl. stables (proxy)'),
       'STD': (mk.stable_dom, 'stablecoin dominance (proxy)'),
       'ETD': (mk.eth_dom, 'ETH dominance (proxy)')}
for k, (s, d) in DOM.items():
    s = 100 * s.astype('float64')
    for n in [7, 14, 30, 60, 90]:
        add(f'{k}_chg{n}', s - s.shift(n), k, f'change of {d} over {n}d, pp')
    for n in [30, 90, 180, 365]:
        add(f'{k}_dhi{n}', s - s.rolling(n, min_periods=mp(n)).max(), k, f'{d} minus its {n}d max, pp')
        add(f'{k}_dlo{n}', s - s.rolling(n, min_periods=mp(n)).min(), k, f'{d} minus its {n}d min, pp')
    for n in [20, 50, 100, 140, 200, 350]:
        add(f'{k}_sma{n}', s - sma(s, n), k, f'{d} minus SMA{n}, pp')
    for a, b in [(20, 50), (50, 100), (50, 200)]:
        add(f'{k}_x{a}_{b}', sma(s, a) - sma(s, b), k, f'SMA{a}-SMA{b} of {d}, pp')
    add(f'{k}_rsi14', rsi(s, 14), k, f'RSI14 of {d}')
    add(f'{k}_lvl', s, k, f'{d} level, %')
add('STABLE_roc30', np.log(mk.stable_mcap).diff(30), 'STD', 'log 30d change of total stablecoin supply')
add('STABLE_roc90', np.log(mk.stable_mcap).diff(90), 'STD', 'log 90d change of total stablecoin supply')

# ------------------------------------------------------------------ BTC state
b = mk.btc_close.astype('float64'); lb = np.log(b)
ath = b.cummax()
add('BTC_dath', np.log(b / ath), 'BTC', 'log distance of BTC below its running ATH')
dsath = pd.Series(np.nan, index=days); last = None
for i, (x, a) in enumerate(zip(b.values, ath.values)):
    if x >= a: last = i
    dsath.iloc[i] = i - last if last is not None else np.nan
add('BTC_days_since_ath', dsath, 'BTC', 'days since BTC last made an ATH')
rv30 = lb.diff().rolling(30).std() * np.sqrt(365)
add('BTC_rv30', rv30, 'BTC', 'BTC 30d realized vol (annualised)')
add('BTC_rv30_pct', rv30.rolling(365, min_periods=120).rank(pct=True), 'BTC', 'percentile of BTC 30d RV within trailing 365d')
add('BTC_rv7_30', lb.diff().rolling(7).std() / lb.diff().rolling(30).std(), 'BTC', 'BTC 7d/30d vol ratio (compression <1)')
HALV = pd.to_datetime(['2016-07-09', '2020-05-11', '2024-04-20'])
dsh = pd.Series([(d - HALV[HALV <= d].max()).days for d in days], index=days)
add('HALV_days', dsh, 'CAL', 'days since last BTC halving')

# ------------------------------------------------------------------ breadth (point-in-time top-50 alts by 30d median volume)
age = close.notna().cumsum()
vol30 = vol.rolling(30, min_periods=20).median()
elig = ((age >= 60) & close.notna())[alts]
vrank = vol30[alts].where(elig).rank(axis=1, ascending=False, method='first')
mem50 = (vrank <= 50); mem10 = (vrank <= 10); memS = (vrank > 10) & (vrank <= 50)
n50 = mem50.sum(axis=1).replace(0, np.nan)


def share(cond, mem=mem50):
    return 100 * (cond & mem).sum(axis=1) / mem.sum(axis=1).replace(0, np.nan)


ca = close[alts]; cb = cbtc[alts]
for n in [50, 200]:
    add(f'BR_usd_sma{n}', share(ca > ca.rolling(n, min_periods=mp(n)).mean()), 'BR', f'% top-50 alts above own SMA{n} (USD)')
    add(f'BR_btc_sma{n}', share(cb > cb.rolling(n, min_periods=mp(n)).mean()), 'BR', f'% top-50 alts above own SMA{n} in BTC terms')
for n in [7, 14, 30, 60, 90]:
    lr = np.log(cb / cb.shift(n))
    asi = share(lr > 0)
    add(f'ASI{n}', asi, 'BR', f'% top-50 alts beating BTC over {n}d (BC-style index, window {n})')
    if n in (7, 14, 30):
        for c in [7, 14, 30]:
            add(f'ASI{n}_chg{c}', asi - asi.shift(c), 'BR', f'change of ASI{n} over {c}d')
    add(f'BR_med_rs{n}', lr.where(mem50).median(axis=1), 'BR', f'median log return vs BTC of top-50 alts over {n}d')
for n in [30, 90]:
    add(f'BR_hi{n}_btc', share(cb >= cb.rolling(n, min_periods=mp(n)).max()), 'BR', f'% top-50 alts at {n}d high vs BTC')
    add(f'BR_hi{n}_btc_m7', share(cb >= cb.rolling(n, min_periods=mp(n)).max()).rolling(7).mean(), 'BR',
        f'7d mean of % top-50 alts at {n}d high vs BTC')
u200 = F['BR_usd_sma200'].astype('float64')
add('BR_usd200_min120', u200.rolling(120, min_periods=30).min(), 'BR', 'min over last 120d of % alts above SMA200 USD (washout)')
add('BR_usd200_chg30', u200 - u200.shift(30), 'BR', '30d change of % alts above SMA200 USD')
# rotation: large caps (vol rank 1-10) vs small (11-50) relative strength vs BTC over 30d
lr30 = np.log(cb / cb.shift(30))
add('ROT_large_small30', lr30.where(mem10).mean(axis=1) - lr30.where(memS).mean(axis=1), 'ROT', '30d RS of top-10 alts minus ranks 11-50 (vs BTC)')
add('ROT_eth_basket30', F['E_roc30'].astype('float64') - F['A50_roc30'].astype('float64'), 'ROT', '30d ETH/BTC change minus alt basket/BTC change')
# volume share of alts
va = vol[alts].sum(axis=1); vb = vol['BTC']
vs = (va / (va + vb)).rolling(7, min_periods=3).mean()
add('VOL_altshare7', 100 * vs, 'VOL', '7d mean alt share of Binance USD volume, %')
add('VOL_altshare_chg30', 100 * (vs - vs.shift(30)), 'VOL', '30d change of alt volume share, pp')
add('VOL_altshare_sma90', 100 * (vs - vs.rolling(90, min_periods=60).mean()), 'VOL', 'alt volume share minus its 90d mean, pp')

X = pd.DataFrame(F, index=days)
X = X.replace([np.inf, -np.inf], np.nan).astype('float32')
X.to_parquet(O + 'features.parquet', compression='zstd')
pd.DataFrame(META, columns=['name', 'group', 'desc']).to_csv(O + 'feature_meta.csv', index=False)
print('features', X.shape)

# ------------------------------------------------------------------ target episodes
ep = pd.read_csv(D + 'episodes.csv', parse_dates=['onset', 'peak', 'end'])
ep = ep[ep.label == 'onset_basket_ew50v_btc_30pct_60d'].reset_index(drop=True)
r = mk.basket_ew50v_btc
rows = []
for _, e in ep.iterrows():
    seg = r.loc[e.onset - pd.Timedelta(days=30):e.peak]; tr = seg.idxmin(); pk = e.peak
    g = r[pk] / r[tr] - 1
    gusd = mk.basket_ew50v[pk] / mk.basket_ew50v[tr] - 1
    gbtc = mk.btc_close[pk] / mk.btc_close[tr] - 1
    gt3 = mk.total3_idx_btc[pk] / mk.total3_idx_btc[tr] - 1
    # neutral = bear-market relief rallies inside an ongoing bear (BTC < SMA200, >50% below ATH, BTC made lower lows
    # afterwards): 2018-03 and 2022-06. Hard-coded (2 cases) because a generic rule also catches 2019-01/2022-12 bottoms.
    cls = 'major' if g >= 0.9 else ('neutral' if str(tr.date()) in ('2018-03-18', '2022-06-12') else 'minor')
    rows.append(dict(trough=tr.date(), peak=pk.date(), label_onset=e.onset.date(), days_tr_pk=(pk - tr).days,
                     gain_ew50_btc=round(g, 3), gain_t3_btc=round(gt3, 3), gain_alt_usd=round(gusd, 3),
                     btc_usd_chg=round(gbtc, 3), cls=cls))
T = pd.DataFrame(rows)
T.to_csv(O + 'targets.csv', index=False)
print(T.to_string())
