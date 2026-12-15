"""Step 4: clean + assemble the altcoin dataset.

Outputs (data/altseason/):
  universe.csv              one row per series (symbol): base, sources, listing/last dates, excluded flag+reason, cg id
  daily_long.parquet        long table: date, symbol, open, high, low, close, volume_usd, close_btc, mcap_proxy, src, filled
  close_wide.parquet        wide close (USD) matrix, dates x symbols (incl. BTC, ETH; excluded symbols dropped)
  volume_wide.parquet       wide USD volume matrix (same shape)
  mcap_wide.parquet         wide mcap-proxy matrix (NaN where no supply info)
  weekly_close_wide.parquet weekly (W-SUN, last close) version of close_wide
Notes on construction are in docs/altseason_data.md.
"""
import os, re, json, glob, numpy as np, pandas as pd

from paths import D, end_date
RAW = D + 'raw_klines/'
CG = D + 'coingecko/'
END = end_date()  # last complete daily candle (ALTSEASON_END or yesterday UTC)

# ---------------------------------------------------------------- exclusions
STABLE = set('''USDT USDC BUSD TUSD PAX USDP USDS USDSB DAI FDUSD USD1 UST USTC EUR EURI AEUR GBP AUD RLUSD PYUSD XUSD
BKRW IDRT BIDR BFUSD RWUSD KGST USDEB SUSD USDE FRAX LUSD GUSD BVND NGN RUB TRY BRL UAH ZAR VAI USDD USDJ BGBP ERD_OLD'''.split())
GOLD = {'PAXG', 'XAUT'}
WRAPPED = set('WBTC WETH WBETH BETH STETH BNSOL BTCB RENBTC HBTC BBTC WSTETH SOLVBTC CBBTC LBTC'.split())
LEVER_RE = re.compile(r'^[A-Z0-9]{2,}(UP|DOWN|BULL|BEAR)$')
LEVER_WHITELIST = {'SYRUP', 'JUP', 'SUPER', 'WOOUP'}  # real tokens that happen to match


def exclusion(base):
    if base in STABLE: return 'stablecoin/fiat'
    if base in GOLD: return 'gold-pegged'
    if base in WRAPPED: return 'wrapped/staked'
    if LEVER_RE.match(base) and base not in LEVER_WHITELIST and base not in {'SKYUP'}:
        return 'leveraged token'
    return ''


# ---------------------------------------------------------------- load raw
syms = pd.read_csv(D + 'binance_symbols_raw.csv')
raw = {}
for f in glob.glob(RAW + '*.parquet'):
    s = os.path.basename(f)[:-8]
    raw[s] = pd.read_parquet(f).set_index('date')
btc = raw['BTCUSDT']
btc = btc[btc.index <= END]
days = pd.date_range(btc.index.min(), END, freq='D')
btc = btc.reindex(days).ffill()

meta = syms.drop_duplicates('symbol').set_index('symbol')
bases = sorted(set(meta.base[meta.index.isin(raw.keys())]))


def to_daily(df):
    df = df[df.index <= END]
    return df


def segments(idx, max_gap=7):
    """split a DatetimeIndex into contiguous segments; gaps <= max_gap days are kept (forward-filled)."""
    if len(idx) == 0: return []
    d = np.diff(idx.values).astype('timedelta64[D]').astype(int)
    cut = np.where(d > max_gap)[0]
    starts = np.r_[0, cut + 1]; ends = np.r_[cut, len(idx) - 1]
    return [(idx[a], idx[b]) for a, b in zip(starts, ends)]


rows = []; uni = []
for b in bases:
    u = raw.get(b + 'USDT'); x = raw.get(b + 'BTC')
    if b == 'BTC':
        x = None
    u = to_daily(u) if u is not None else None
    x = to_daily(x) if x is not None else None
    if (u is None or u.empty) and (x is None or x.empty): continue
    # USD-from-BTC-pair candles (approximate for open/high/low: multiplied by BTCUSDT same-day O/H/L)
    parts = []
    if x is not None and not x.empty:
        bb = btc.reindex(x.index)
        xb = pd.DataFrame({'open': x.open * bb.open, 'high': x.high * bb.high, 'low': x.low * bb.low,
                           'close': x.close * bb.close}, index=x.index)
        xb['high'] = xb[['high', 'open', 'close']].max(axis=1); xb['low'] = xb[['low', 'open', 'close']].min(axis=1)
        xb['vol_btcpair_usd'] = x.quote_volume * bb.close
        xb['close_btc_native'] = x.close
    else:
        xb = None
    if u is not None and not u.empty:
        out = u[['open', 'high', 'low', 'close']].copy(); out['src'] = 'USDT'
        if xb is not None:
            pre = xb[xb.index < u.index.min()][['open', 'high', 'low', 'close']].copy(); pre['src'] = 'BTCx'
            # also fill post-USDT-delisting tail from the BTC pair? no: keep USDT as master once listed
            out = pd.concat([pre, out])
    else:
        out = xb[['open', 'high', 'low', 'close']].copy(); out['src'] = 'BTCx'
    out = out[~out.index.duplicated()].sort_index()
    vol = pd.Series(0.0, index=out.index)
    if u is not None and not u.empty: vol = vol.add(u.quote_volume.reindex(out.index).fillna(0), fill_value=0)
    if xb is not None: vol = vol.add(xb.vol_btcpair_usd.reindex(out.index).fillna(0), fill_value=0)
    out['volume_usd'] = vol
    out['close_btc'] = (out.close / btc.close.reindex(out.index)) if b != 'BTC' else 1.0
    if xb is not None:  # prefer the native BTC-pair close where it exists
        out.loc[xb.index.intersection(out.index), 'close_btc'] = xb.close_btc_native
    # drop dead tails: trailing days with zero volume (delisted but still returned)
    nz = out.index[out.volume_usd > 0]
    if len(nz) == 0: continue
    out = out.loc[:nz.max()]
    segs = segments(out.index)
    for k, (s0, s1) in enumerate(segs):
        seg = out.loc[s0:s1]
        if len(seg) < 14: continue
        name = b if k == len(segs) - 1 else f'{b}~{s0:%Y%m%d}'  # older segments of a re-used ticker get a suffix
        full = pd.date_range(s0, s1, freq='D')
        filled = ~full.isin(seg.index)
        seg = seg.reindex(full)
        seg['close'] = seg.close.ffill(); seg['close_btc'] = seg.close_btc.ffill(); seg['src'] = seg.src.ffill()
        for c in ['open', 'high', 'low']: seg[c] = seg[c].fillna(seg.close)
        seg['volume_usd'] = seg.volume_usd.fillna(0)
        seg['filled'] = filled.astype('int8')
        seg['symbol'] = name; seg['base'] = b
        seg.index.name = 'date'
        # redenomination / token-swap back-adjustment: one-day close ratio > 8x or < 1/50 (not real crashes)
        r = seg.close.pct_change()
        n_adj = 0
        if not name.startswith('LUNA~'):
            for d in r.index[(r > 7) | (r < -0.98)]:
                q = seg.close[d] / seg.close.shift(1)[d]
                pre = seg.index < d
                for c in ['open', 'high', 'low', 'close', 'close_btc']:
                    seg.loc[pre, c] = seg.loc[pre, c] * q
                n_adj += 1
        rows.append(seg.reset_index())
        r = seg.close.pct_change()
        uni.append({'symbol': name, 'base': b, 'first_date': s0.date(), 'last_date': s1.date(), 'n_days': len(seg),
                    'has_usdt': u is not None and not u.empty, 'has_btc_pair': x is not None and not x.empty,
                    'usdt_status': meta.status.get(b + 'USDT', ''), 'btc_status': meta.status.get(b + 'BTC', ''),
                    'n_filled': int(filled.sum()), 'max_abs_daily_ret': float(r.abs().max()),
                    'n_jumps_gt_10x': int(((r > 9) | (r < -0.9)).sum()),
                    'median_vol_usd': float(seg.volume_usd.median()), 'n_redenom_adjusted': n_adj})

long = pd.concat(rows, ignore_index=True)
del rows
for c in ['symbol', 'base', 'src']: long[c] = long[c].astype('category')
for c in ['open', 'high', 'low', 'close', 'volume_usd', 'close_btc']: long[c] = long[c].astype('float32')
GIDX = long.groupby('symbol', observed=True).indices
uni = pd.DataFrame(uni)
uni['excluded'] = uni.base.map(exclusion)
# Binance "bStocks" tokenized equities/ETFs (listed from 2026-06, ticker = stock + 'B')
stk = (pd.to_datetime(uni.first_date) >= '2026-06-01') & uni.base.str.endswith('B') & (uni.excluded == '')
uni.loc[stk, 'excluded'] = 'tokenized stock'
uni['active_at_end'] = pd.to_datetime(uni.last_date) >= END - pd.Timedelta(days=3)

# ---------------------------------------------------------------- CoinGecko mapping + supply proxy
mk = pd.read_parquet(CG + 'markets_now.parquet')
mk['SYM'] = mk.symbol.str.upper()
mk = mk.sort_values('market_cap', ascending=False).drop_duplicates('SYM')
ALIAS = {'BCC': None, 'BCHABC': None, 'BCHSV': None}  # handled by MANUAL_SUP
uni['cg_id'] = None
for i, r in uni.iterrows():
    if '~' in r.symbol: continue  # old ticker segment: current CG supply not applicable
    sym = ALIAS.get(r.base, r.base)
    if sym is None: continue
    hit = mk[mk.SYM == sym]
    if len(hit) and r.active_at_end:
        uni.at[i, 'cg_id'] = hit.id.iloc[0]
# extra exclusions from CoinGecko category lists (only if the CG id matches -> no ticker collisions)
catid = {}
for f in glob.glob(CG + 'cat_*.json'):
    c = os.path.basename(f)[4:-5]
    for x in json.load(open(f)): catid.setdefault(x['id'], c)
m = uni.cg_id.isin([k for k, v in catid.items() if v not in ('liquid-staking-tokens', 'liquid-restaking-tokens')]) & (uni.excluded == '')
uni.loc[m, 'excluded'] = 'cg:' + uni.loc[m, 'cg_id'].map(catid)

# supply: CG implied supply (mcap/price) over last 365d, back-filled with earliest observed value;
# BTC and ETH from hard-coded supply anchors (interpolated).
BTC_SUP = {'2017-07-01': 16.43e6, '2018-01-01': 16.77e6, '2019-01-01': 17.45e6, '2020-01-01': 18.13e6, '2020-05-11': 18.37e6,
           '2021-01-01': 18.58e6, '2022-01-01': 18.91e6, '2023-01-01': 19.25e6, '2024-01-01': 19.58e6, '2024-04-20': 19.69e6,
           '2025-01-01': 19.80e6, '2026-01-01': 19.965e6, '2026-12-14': 20.12e6}
ETH_SUP = {'2017-07-01': 93.3e6, '2018-01-01': 97.0e6, '2019-01-01': 104.2e6, '2020-01-01': 109.0e6, '2021-01-01': 114.0e6,
           '2022-01-01': 118.9e6, '2022-09-15': 120.5e6, '2023-01-01': 120.5e6, '2024-01-01': 120.1e6, '2025-01-01': 120.5e6,
           '2026-12-14': 120.7e6}

# Approximate circulating-supply anchors (public figures, +-15%) for large coins that are delisted / renamed on Binance
# and therefore have no CoinGecko mapping. Without them the dominance proxy would be biased toward BTC in 2018-2022.
MANUAL_SUP = {
    'BCC': 1.0, 'BCHABC': 1.0, 'BCHSV': 1.0,  # Bitcoin Cash / BSV: same issuance as BTC (multiplier of BTC anchors)
    'LUNA~20200819': {'2020-08-19': 0.40e9, '2021-06-01': 0.385e9, '2022-04-01': 0.35e9, '2022-05-13': 0.35e9},
    'MATIC': {'2019-04-26': 2.6e9, '2020-06-01': 3.6e9, '2021-01-01': 4.8e9, '2021-06-01': 6.3e9, '2022-01-01': 7.0e9,
              '2022-06-01': 8.0e9, '2023-06-01': 9.3e9, '2024-09-10': 9.3e9},
    'FTM': {'2018-10-01': 1.8e9, '2020-01-01': 1.9e9, '2021-06-01': 2.55e9, '2023-01-01': 2.8e9, '2025-01-01': 2.8e9},
    'EOS': {'2017-10-01': 0.5e9, '2018-06-01': 0.9e9, '2020-01-01': 0.95e9, '2022-01-01': 1.0e9, '2025-05-26': 1.2e9},
    'FTT~20191220': {'2019-12-20': 0.095e9, '2021-06-01': 0.094e9, '2022-11-15': 0.133e9},
    'VEN~20171107': {'2017-11-07': 0.5e9, '2018-07-23': 0.55e9},
    'BTT': {'2019-02-01': 212e9, '2021-01-01': 660e9, '2022-02-01': 990e9},
    'XMR': {'2017-07-01': 15.2e6, '2020-01-01': 17.4e6, '2022-01-01': 18.0e6, '2024-02-20': 18.4e6},
    'TON': {'2024-08-01': 2.5e9, '2026-07-01': 2.5e9},
    'RNDR': {'2023-01-01': 0.37e9, '2024-07-01': 0.39e9},
    'OMG': {'2017-07-01': 0.10e9, '2018-01-01': 0.14e9, '2024-01-01': 0.14e9},
    'WAVES': {'2017-07-01': 0.1e9, '2021-01-01': 0.105e9, '2024-06-01': 0.12e9},
    'MKR': {'2017-07-01': 0.9e6, '2024-01-01': 0.92e6},
}


def anchors(dct):
    s = pd.Series(dct); s.index = pd.to_datetime(s.index)
    return s.reindex(s.index.union(days)).interpolate('time').reindex(days).bfill().ffill()


long['mcap_proxy'] = np.nan
long['supply_src'] = ''
long['mcap_proxy'] = long['mcap_proxy'].astype('float64')
sup_rows = []
for r in uni.itertuples():
    if r.base == 'BTC': sup = anchors(BTC_SUP); src = 'anchors'
    elif r.base == 'ETH': sup = anchors(ETH_SUP); src = 'anchors'
    elif r.symbol in MANUAL_SUP:
        ms = MANUAL_SUP[r.symbol]
        sup = anchors(ms) if isinstance(ms, dict) else anchors(BTC_SUP) * ms; src = 'manual_anchors'
    else:
        sup = None
        if r.cg_id:
            f = CG + f'mc365_{r.cg_id}.parquet'
            if os.path.exists(f):
                c = pd.read_parquet(f).set_index('date')
                c = c[(c.mcap > 0) & (c.price > 0)]
                if len(c) > 20:
                    s = (c.mcap / c.price).rolling(7, min_periods=1).median()
                    sup = s.reindex(days).ffill().bfill(); src = 'cg365_backfilled'
            if sup is None:
                cs = mk.set_index('id').circulating_supply.get(r.cg_id)
                if cs and cs > 0: sup = pd.Series(cs, index=days); src = 'cg_current_const'
    if sup is None: continue
    m = GIDX[r.symbol]
    long.iloc[m, long.columns.get_loc('mcap_proxy')] = long['close'].values[m] * sup.reindex(long['date'].values[m]).values
    long.iloc[m, long.columns.get_loc('supply_src')] = src
uni['supply_src'] = uni.symbol.map(long.groupby('symbol').supply_src.first())

# ---------------------------------------------------------------- save
long = long[['date', 'symbol', 'base', 'open', 'high', 'low', 'close', 'volume_usd', 'close_btc', 'mcap_proxy', 'src', 'filled', 'supply_src']]
for c in ['open', 'high', 'low', 'close', 'volume_usd', 'close_btc', 'mcap_proxy']:
    long[c] = long[c].astype('float32')
long['excluded'] = long.symbol.map(uni.set_index('symbol').excluded)
long = long.sort_values(['symbol', 'date'])
long.to_parquet(D + 'daily_long.parquet', index=False, compression='zstd')
uni.sort_values('first_date').to_csv(D + 'universe.csv', index=False)
keep = long[long.excluded == '']
for col, name in [('close', 'close_wide'), ('volume_usd', 'volume_wide'), ('mcap_proxy', 'mcap_wide'), ('close_btc', 'close_btc_wide')]:
    w = keep.pivot(index='date', columns='symbol', values=col).reindex(days).astype('float32')
    w.index.name = 'date'
    w.columns = pd.Index([str(c) for c in w.columns], name='symbol')
    w.to_parquet(D + name + '.parquet', compression='zstd')
    if name == 'close_wide':
        w.resample('W-SUN').last().to_parquet(D + 'weekly_close_wide.parquet', compression='zstd')
print('series', len(uni), 'kept', (uni.excluded == '').sum(), 'rows', len(long))
print(uni.excluded.value_counts())
print(uni[uni.excluded != ''][['symbol', 'excluded']].to_string())
