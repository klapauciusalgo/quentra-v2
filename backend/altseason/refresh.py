"""Daily refresh of the altseason early-warning dashboard (no API keys needed).

  python3 backend/altseason/refresh.py                     # daily run (cron 00:20 UTC, see ops/altseason-refresh.cron)
  python3 backend/altseason/refresh.py --seed-from DIR     # first run: copy an existing data dir (raw_klines, coingecko, ...)
  python3 backend/altseason/refresh.py --bootstrap         # first run on a new server: download everything (slow, ~1-2 h)
  python3 backend/altseason/refresh.py --skip-fetch        # rebuild + export from the data already on disk

Steps:
  1. incremental Binance daily klines: append closed candles since each file's last date for pairs still TRADING
     (one REST call per pair); new TRADING alt pairs get their full history
  2. DefiLlama stablecoin supply (free endpoint)
  3. s04_build_dataset / s05_indices_labels / s10_features on the data dir (ALTSEASON_END = last closed UTC day)
  4. export.py -> backend/runtime/altseason.json (served by GET /api/altseason, no restart needed)

Data dir: ALTSEASON_DATA_DIR, default backend/runtime/altseason_data/ (gitignored).
The CoinGecko supply snapshot is only fetched at bootstrap (free tier, slow); new days reuse the last known supply.
"""
import argparse, os, re, shutil, subprocess, sys, time
import numpy as np, pandas as pd, requests

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from paths import D as LIVE, LIVE_OUT as OUT  # noqa: E402

API = 'https://api.binance.com/api/v3'
DAY_MS = 86400000


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


def seed(src=None):
    """Make sure the data dir has the raw inputs: copy them from src, or fail with a hint."""
    os.makedirs(LIVE + 'search', exist_ok=True)
    if src:
        src = os.path.join(src, '')
        for name in ('raw_klines', 'coingecko'):
            if not os.path.isdir(LIVE + name) and os.path.isdir(src + name):
                shutil.copytree(src + name, LIVE + name)
        for name in ('binance_symbols_raw.csv', 'stablecoins_defillama.parquet'):
            if not os.path.exists(LIVE + name) and os.path.exists(src + name):
                shutil.copy2(src + name, LIVE + name)
    missing = [n for n in ('raw_klines', 'coingecko', 'binance_symbols_raw.csv') if not os.path.exists(LIVE + n)]
    if missing:
        raise SystemExit(f'{LIVE} is missing {missing}: run once with --bootstrap (full download) or --seed-from DIR')


def bootstrap():
    """Full download for an empty data dir: symbol universe, all daily klines, CoinGecko snapshot, stablecoins."""
    for s in ('s01_symbols.py', 's02_fetch_klines.py', 's03_coingecko.py', 's03b_stablecoins.py'):
        run_step(s, None)


def klines(S, sym, start_ms):
    out = []
    while True:
        for _ in range(5):
            try:
                r = S.get(API + '/klines', params={'symbol': sym, 'interval': '1d', 'startTime': start_ms, 'limit': 1000}, timeout=30)
                if r.status_code in (418, 429): time.sleep(60); continue
                if r.status_code == 400: return out
                r.raise_for_status(); break
            except requests.RequestException:
                time.sleep(5)
        else:
            return out
        js = r.json()
        if not js: return out
        out += js
        if len(js) < 1000: return out
        start_ms = js[-1][0] + DAY_MS; time.sleep(0.15)


def to_frame(data):
    df = pd.DataFrame({'date': pd.to_datetime([int(x[0]) for x in data], unit='ms').normalize()})
    for i, c in [(1, 'open'), (2, 'high'), (3, 'low'), (4, 'close'), (5, 'volume'), (7, 'quote_volume')]:
        df[c] = pd.to_numeric([x[i] for x in data]).astype('float64')
    df['trades'] = pd.to_numeric([x[8] for x in data]).astype('int32')
    return df


def fetch_klines(end):
    """Append closed candles (date <= end) for TRADING USDT/BTC pairs; add new TRADING pairs."""
    S = requests.Session()
    ei = S.get(API + '/exchangeInfo', timeout=120).json()
    live = {s['symbol']: s['baseAsset'] for s in ei['symbols']
            if s['status'] == 'TRADING' and s['quoteAsset'] in ('USDT', 'BTC')}
    syms = pd.read_csv(LIVE + 'binance_symbols_raw.csv')
    new = sorted(set(live) - set(syms.symbol))
    lev = re.compile(r'^[A-Z0-9]{2,}(UP|DOWN|BULL|BEAR)$')
    new = [s for s in new if not lev.match(live[s])]
    if new:  # keep the symbol list in step so 04_build_dataset sees the new pairs
        add = pd.DataFrame([{'symbol': s, 'base': live[s], 'quote': 'USDT' if s.endswith('USDT') else 'BTC',
                             'status': 'TRADING', 'src': 'exchangeInfo', 'in_vision': False} for s in new])
        pd.concat([syms, add], ignore_index=True).to_csv(LIVE + 'binance_symbols_raw.csv', index=False)
    raw = LIVE + 'raw_klines/'
    n_upd = n_new = 0
    start_all = int(pd.Timestamp('2017-07-01', tz='UTC').timestamp() * 1000)
    for sym in sorted(live):
        f = raw + sym + '.parquet'
        old = pd.read_parquet(f) if os.path.exists(f) else None
        if old is None and sym not in new and not os.path.exists(f + '.empty'):
            continue  # pair the research universe never had and that is not new: skip
        if old is not None and len(old):
            # re-fetch the last stored day too: it may be a partial candle (the research files were cut mid-day)
            last = old.date.max()
            if last > end: old = old[old.date <= end]; last = old.date.max()
            st = int(pd.Timestamp(last).tz_localize('UTC').timestamp() * 1000)
        else:
            st = start_all
        data = klines(S, sym, st)
        if not data: continue
        df = to_frame(data)
        df = df[df.date <= end]
        if not len(df): continue
        out = pd.concat([old[old.date < df.date.min()], df]) if old is not None else df
        out = out.drop_duplicates('date', keep='last').sort_values('date')
        out.to_parquet(f, index=False)
        if os.path.exists(f + '.empty'): os.remove(f + '.empty')
        n_upd += old is not None; n_new += old is None
        time.sleep(0.05)
    log(f'klines: {n_upd} updated, {n_new} new pairs')


def fetch_stables():
    L = 'https://stablecoins.llama.fi'; S = requests.Session()

    def ser(js, name):
        return pd.DataFrame({'date': pd.to_datetime([int(x['date']) for x in js], unit='s').normalize(),
                             name: [x.get('totalCirculatingUSD', {}).get('peggedUSD', np.nan) for x in js]}).drop_duplicates('date', keep='last')
    try:
        st = ser(S.get(L + '/stablecoincharts/all', timeout=120).json(), 'stable_total')
        for sid, name in [(1, 'usdt'), (2, 'usdc')]:
            st = st.merge(ser(S.get(L + '/stablecoincharts/all', params={'stablecoin': sid}, timeout=120).json(), name), on='date', how='left')
        st.to_parquet(LIVE + 'stablecoins_defillama.parquet', index=False)
        log('stablecoins', st.date.max().date())
    except Exception as e:  # stale stablecoin supply only affects context fields, not the rule
        log('stablecoins fetch failed, keeping previous file:', e)


def run_step(script, end):
    """Run one pipeline step on the data dir; end (last daily candle) is passed via ALTSEASON_END."""
    env = dict(os.environ, ALTSEASON_DATA_DIR=LIVE)
    if end is not None:
        env['ALTSEASON_END'] = str(end.date())
    t = time.time()
    r = subprocess.run([sys.executable, os.path.join(HERE, script)], cwd=HERE, env=env, capture_output=True, text=True)
    if r.returncode != 0:
        sys.stderr.write(r.stdout[-3000:] + r.stderr[-3000:])
        raise SystemExit(f'{script} failed')
    log(f'{script} {time.time() - t:.0f}s')


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=OUT)
    ap.add_argument('--skip-fetch', action='store_true')
    ap.add_argument('--bootstrap', action='store_true', help='full download into an empty data dir')
    ap.add_argument('--seed-from', default=None, help='copy raw inputs from an existing data dir')
    a = ap.parse_args()
    t0 = time.time()
    end = pd.Timestamp.now(tz='UTC').tz_localize(None).normalize() - pd.Timedelta(days=1)  # last closed daily candle
    if a.bootstrap:
        os.makedirs(LIVE, exist_ok=True)
        bootstrap()
    seed(a.seed_from)
    if not a.skip_fetch:
        fetch_klines(end); fetch_stables()
    have = pd.read_parquet(LIVE + 'raw_klines/BTCUSDT.parquet').date.max()
    end = min(end, have)
    for s in ('s04_build_dataset.py', 's05_indices_labels.py', 's10_features.py'):
        run_step(s, end)
    r = subprocess.run([sys.executable, os.path.join(HERE, 'export.py'), '--data', LIVE, '--out', a.out, '--no-score'],
                       capture_output=True, text=True)
    sys.stdout.write(r.stdout); sys.stderr.write(r.stderr)
    if r.returncode != 0: raise SystemExit('export failed')
    log(f'done in {time.time() - t0:.0f}s')
