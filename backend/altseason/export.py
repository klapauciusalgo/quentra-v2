"""Export the altseason early-warning state + research tables as one JSON for the dashboard (GET /api/altseason).
Read-only on the data dir; writes only the --out file.

  python3 export.py                  # data dir -> backend/runtime/altseason.json (what refresh.py does)
  python3 export.py --seed           # -> backend/data/altseason.json (committed fallback), with the research score
  python3 export.py --data DIR --out F

Rule (docs/altseason_early_warning_rules.md, final_rules.json; thresholds frozen as absolute values so a data
refresh does not move them):
  WATCH state   = DOM_dlo365 > 8.4786 & ASI30 < 30 & BR_usd200_chg30 > 4         alert: first on-day after 90 quiet days
  CONFIRM state = WATCH alert within the last 90 days & ASI14_chg7 > 4             alert: cooldown 60 days
  HOLD          = not WATCH today but < 60 days since the last WATCH on-day
Static research tables (episodes, validation, benchmarks, trading) always come from research/ (frozen, committed).
"""
import argparse, json, math, os, re, sys
from datetime import datetime, timezone
import numpy as np, pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from paths import D as DATA, RESEARCH, SEED_OUT, LIVE_OUT  # noqa: E402
SERIES_START = '2017-10-01'
EVAL_START = pd.Timestamp('2017-10-15')  # as_engine.EVAL_START: no signal before this date
WATCH_COOL, CONFIRM_COOL, RECENT_WATCH, HOLD_DAYS = 90, 60, 90, 60

WATCH_CONDS = [
    dict(key='DOM_dlo365', feature='DOM_dlo365', label='BTC dominance above 1y low', unit='pp', op='>', threshold=8.4786,
         safe_range=[8.5, 9.9], meaning='BTC season has matured'),
    dict(key='ASI30', feature='ASI30', label='Alts beating BTC (30d)', unit='%', op='<', threshold=30.0,
         safe_range=[24, 38], meaning='Alts are still losing to BTC (capitulation)'),
    dict(key='BR200_chg30', feature='BR_usd200_chg30', label='USD breadth change (30d)', unit='pp', op='>', threshold=4.0,
         safe_range=[4, None], meaning='Alt breadth in USD is starting to recover'),
]
CONFIRM_CONDS = [
    dict(key='ASI14_chg7', feature='ASI14_chg7', label='Short-term breadth vs BTC (7d change of ASI14)', unit='pts', op='>',
         threshold=4.0, safe_range=None, meaning='Short-term breadth vs BTC is turning up'),
]
CYCLE_LABEL = {'C1_2017-18': '2017–18', 'C2_2019-21': '2019–21', 'C3_2022-24': '2022–24', 'C4_2025-26': '2025–26'}
VERDICT = {'C1_2017-18': 'works', 'C2_2019-21': 'works', 'C3_2022-24': 'weak', 'C4_2025-26': 'random'}  # doc §10
HYP_LABEL = {
    'H1 ETH/BTC trend': 'ETH/BTC trend (SMA50>SMA200, 30d ROC>+10%, BTC>SMA200)',
    'H2 BTC.D >=3pp': 'BTC.D ≥3 pp below 180d high + BTC > SMA200',
    'H3 breadth thrust': 'Breadth thrust (ASI30 > 60 and ASI90 < 50)',
    'H4 stable.D': 'Stablecoin dominance falling',
    'H5 BTC ATH': 'BTC volatility compression after ATH',
    'BC-style ASI90': 'Altcoin Season Index 90d ≥ 75',
    'ETH/BTC 90d breakout': 'ETH/BTC 90d breakout',
    'Alt basket/BTC 90d breakout': 'Alt/BTC ratio at 90d high',
}
TRADE_LABEL = {
    'signal -> ETH, else BTC': 'WATCH → ETH, else BTC',
    'signal -> TOTAL3 idx, else BTC': 'WATCH → TOTAL3 index, else BTC',
    'signal -> EW top-50 alt basket, else BTC': 'WATCH → top-50 alt basket, else BTC',
    'buy & hold BTC': 'Buy & hold BTC',
    'buy & hold ETH': 'Buy & hold ETH',
    'buy & hold TOTAL3 idx': 'Buy & hold TOTAL3 index',
    'buy & hold EW top-50 alt basket': 'Buy & hold top-50 alt basket',
}
LIMITATIONS = [
    'Very small sample: only 3 major and 9 minor altseasons. This rule is the best of 10.8 million rules tested, '
    'so in-sample results are certainly too optimistic.',
    'Weak since 2022: altseasons since 2022 have been shorter and narrower (new-token dilution, token unlocks, '
    'flows into BTC ETFs, concentration in the top-10 alts).',
    'Proxy data: market cap and dominance are proxies, and the universe comes from Binance only.',
    'Thin early data: the December 2017 alert used a "365-day low" built from only ~110 days of data, and the 2017 '
    'universe was still small.',
    'Lead-time credit is generous: an alert whose hold window runs into the next episode is credited for that episode '
    'too (Jul → Oct 2021, Nov 2020 → Jan 2021).',
    'No reliable exit signal: the 60-day time-based exit is only an illustration.',
    'Rebalancing costs are not modelled: an equal-weight top-50 basket needs daily rebalancing.',
    'This is a research tool, not investment advice. It is best used as an alarm to start watching for rotation into '
    'alts, with ETH as the primary instrument.',
]


# ------------------------------------------------------------------ helpers
def num(x, nd=2):
    if x is None: return None
    try: x = float(x)
    except (TypeError, ValueError): return None
    if not math.isfinite(x): return None
    r = round(x, nd)
    return int(r) if nd == 0 else r


def sig(x, n=4):
    """Round to n significant figures (ratios such as alt/BTC ~0.009)."""
    x = num(x, 12)
    if x is None or x == 0: return x
    return round(x, n - 1 - int(math.floor(math.log10(abs(x)))))


def dstr(d):
    if d is None or (isinstance(d, float) and math.isnan(d)) or (not isinstance(d, str) and pd.isna(d)): return None
    return str(pd.Timestamp(d).date())


def cmp(v, op, th):
    return (v > th) if op == '>' else (v < th)


def fires(S, cool):
    """Alert = on-day with no on-day in the previous `cool` days (13_report.fires_of)."""
    cs = np.cumsum(S); prev = np.r_[0, cs[:-1]].copy(); prev[cool + 1:] -= cs[:-cool - 1]
    return S & (prev == 0)


# ------------------------------------------------------------------ signal engine
def compute_signals(X, days):
    em = np.asarray(days >= EVAL_START)
    S_w = em.copy()
    for c in WATCH_CONDS:
        v = X[c['feature']].values.astype('float64')
        S_w &= cmp(v, c['op'], c['threshold']) & ~np.isnan(v)
    f_w = fires(S_w, WATCH_COOL)
    idx = np.arange(len(days)); lastw = np.maximum.accumulate(np.where(f_w, idx, -10 ** 6))
    recent = (idx - lastw) <= RECENT_WATCH
    S_c = recent & em
    for c in CONFIRM_CONDS:
        v = X[c['feature']].values.astype('float64')
        S_c &= cmp(v, c['op'], c['threshold']) & ~np.isnan(v)
    f_c = fires(S_c, CONFIRM_COOL)
    # hold window: < HOLD_DAYS since the last WATCH on-day (each on-day re-arms it), shown only when WATCH is off
    lasto = np.maximum.accumulate(np.where(S_w, idx, -10 ** 6))
    in_win = (idx - lasto) < HOLD_DAYS
    hold = in_win & ~S_w
    return dict(S_w=S_w, f_w=f_w, S_c=S_c, f_c=f_c, recent=recent, hold=hold, lasto=lasto)


def research_score(S_w):
    """Score of the WATCH state with the research engine (as_engine.evaluate). None if unavailable."""
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from as_engine import Ctx, evaluate
        ctx = Ctx()
        n = min(ctx.T, len(S_w))
        S = np.zeros(ctx.T, bool); S[:n] = S_w[:n]
        return float(evaluate(ctx, S[None, :], WATCH_COOL)['score'][0])
    except Exception as e:  # pragma: no cover
        print('research score unavailable:', e, file=sys.stderr)
        return None


# ------------------------------------------------------------------ static research tables
def research_tables(R):
    O = R
    EP = pd.read_csv(O + 'final_episode_table.csv')
    episodes, neutral = [], []
    for r in EP.itertuples():
        if r.cls == 'neutral':
            neutral.append(dict(trough=dstr(r.trough), peak=dstr(r.peak), gain_pct=num(r.gain_pct, 0)))
            continue
        episodes.append(dict(cls=r.cls, trough=dstr(r.trough), peak=dstr(r.peak), gain_pct=num(r.gain_pct, 0),
                             watch_date=dstr(r.watch_date), lead_trough=num(r.watch_lead_trough, 0),
                             lead_peak=num(r.watch_lead_peak, 0), capture=num(r.watch_capture),
                             confirm_date=dstr(r.confirm_date),
                             confirm_capture=num(r.confirm_capture) if dstr(r.confirm_date) else None,
                             remaining_gain_pct=num(r.watch_gain_ahead_pct, 0)))
    FP = pd.read_csv(O + 'final_false_positives.csv')
    fp = {(r.stage, dstr(r.date)) for r in FP.itertuples()}

    L = pd.read_csv(O + 'loco.csv').set_index('heldout'); NL = pd.read_csv(O + 'nested_loco.csv').set_index('heldout')
    validation = []
    for c in NL.index:
        validation.append(dict(cycle=CYCLE_LABEL.get(c, c), score=num(NL.loc[c, 'heldout_score']),
                               percentile=num(L.loc[c, 'pctile_best_vs_random'], 0) if c in L.index else None,
                               max=num(NL.loc[c, 'heldout_max_possible']),
                               random_median=num(L.loc[c, 'random_rules_median']) if c in L.index else None,
                               verdict=VERDICT.get(c, 'random')))

    H = pd.read_csv(O + 'hypotheses.csv')
    bench = []
    for r in H.itertuples():
        lab = next((v for k, v in HYP_LABEL.items() if r.hypothesis.startswith(k)), r.hypothesis)
        bench.append(dict(rule=lab, score=num(r.score), false_alarms=int(r.fp), ours=False))

    T = pd.read_csv(O + 'final_trading.csv')
    trading, cycles = [], []
    for r in T.itertuples():
        m = re.match(r'(C\d_[\d-]+): signal->ETH ([\d.]+)x \| signal->EW50 ([\d.]+)x \| BTC ([\d.]+)x', r.strategy)
        if m:
            se, sb = float(m.group(2)), float(m.group(4))
            cycles.append(dict(cycle=CYCLE_LABEL.get(m.group(1), m.group(1)), signal_eth=se, signal_basket=float(m.group(3)),
                               btc=sb, winner='signal' if se > sb else 'btc'))
        else:
            trading.append(dict(strategy=TRADE_LABEL.get(r.strategy, r.strategy), multiple=num(r.final_x),
                                max_dd=num(r.maxdd, 1), cagr=num(r.cagr, 1),
                                time_in_alts=num(r.time_in_alts, 3)))
    trading.sort(key=lambda t: (not t['strategy'].startswith('WATCH'), -(t['multiple'] or 0)))
    return dict(episodes=episodes, neutral=neutral, fp=fp, validation=validation, bench=bench, trading=trading,
                cycles=cycles)


# ------------------------------------------------------------------ build
def build(data_dir=DATA, research_dir=RESEARCH, score=True):
    mk = pd.read_parquet(data_dir + 'market_daily.parquet')
    X = pd.read_parquet(data_dir + 'search/features.parquet').reindex(mk.index)
    days = mk.index
    sg = compute_signals(X, days)
    last = len(days) - 1
    last_date = days[last]
    tb = research_tables(research_dir)

    btc_d = 100 * mk.btc_dom_ex_stables.astype('float64')
    dlo = X['DOM_dlo365'].astype('float64')
    btc = mk.btc_close.astype('float64')
    btc_sma200 = btc.rolling(200, min_periods=60).mean()

    def cond_block(defs, on_now_mask):
        out = []
        for c in defs:
            v = float(X[c['feature']].values[last])
            met = bool(cmp(v, c['op'], c['threshold'])) if math.isfinite(v) else False
            out.append(dict(key=c['key'], label=c['label'], unit=c['unit'], op=c['op'], threshold=c['threshold'],
                            value=num(v), met=met, safe_range=c['safe_range'], meaning=c['meaning']))
        return out

    def last_alert(f):
        w = np.where(f)[0]
        return dstr(days[w[-1]]) if len(w) else None

    w_conds = cond_block(WATCH_CONDS, sg['S_w'])
    c_conds = cond_block(CONFIRM_CONDS, sg['S_c'])
    watch_on, confirm_on, hold_on = bool(sg['S_w'][last]), bool(sg['S_c'][last]), bool(sg['hold'][last])
    state = 'CONFIRM' if confirm_on else 'WATCH' if watch_on else 'HOLD' if hold_on else 'OFF'

    lo = sg['lasto'][last]
    if lo >= 0:
        lt = days[lo]; until = lt + pd.Timedelta(days=HOLD_DAYS)
        days_left = max(0, (until - last_date).days) if (watch_on or hold_on) else 0
        hold = dict(active=hold_on, last_trigger=dstr(lt), until=dstr(until), days_left=days_left, hold_days=HOLD_DAYS)
    else:
        hold = dict(active=False, last_trigger=None, until=None, days_left=0, hold_days=HOLD_DAYS)

    a30 = X['ASI30'].astype('float64'); a90 = X['ASI90'].astype('float64') if 'ASI90' in X else None
    context = dict(btc_d=num(btc_d.iloc[last]), btc_d_low365=num(btc_d.iloc[last] - dlo.iloc[last]),
                   br200=num(X['BR_usd_sma200'].iloc[last]), asi30=num(a30.iloc[last]),
                   asi90=num(a90.iloc[last]) if a90 is not None else None, btc_usd=num(btc.iloc[last]),
                   btc_vs_sma200_pct=num(100 * (btc.iloc[last] / btc_sma200.iloc[last] - 1), 1),
                   eth_btc=sig(mk.ethbtc.iloc[last], 5))

    # daily series
    sel = np.where(days >= pd.Timestamp(SERIES_START))[0]
    cols = dict(btc_d=btc_d.values, dom_dlo365=dlo.values, asi30=a30.values,
                asi14_chg7=X['ASI14_chg7'].astype('float64').values,
                br200=X['BR_usd_sma200'].astype('float64').values,
                br200_chg30=X['BR_usd200_chg30'].astype('float64').values)
    alt_btc = mk.basket_ew50v_btc.astype('float64').values
    eth_btc = mk.ethbtc.astype('float64').values
    series = []
    for i in sel:
        row = {'d': dstr(days[i])}
        for k, v in cols.items(): row[k] = num(v[i])
        row['alt_btc'] = sig(alt_btc[i]); row['btc_usd'] = num(btc.values[i]); row['eth_btc'] = sig(eth_btc[i])
        row['watch'] = int(sg['S_w'][i]); row['confirm'] = int(sg['S_c'][i]); row['hold'] = int(sg['hold'][i])
        series.append(row)

    alerts = []
    for stage, f in (('watch', sg['f_w']), ('confirm', sg['f_c'])):
        for i in np.where(f)[0]:
            alerts.append(dict(date=dstr(days[i]), stage=stage, false_positive=(stage, dstr(days[i])) in tb['fp']))
    alerts.sort(key=lambda a: (a['date'], a['stage'] != 'watch'))

    eps = tb['episodes']
    caps = lambda cls: [e['capture'] for e in eps if e['cls'] == cls and e['capture'] is not None]
    lt_ = [e['lead_trough'] for e in eps if e['lead_trough'] is not None]
    lp_ = [e['lead_peak'] for e in eps if e['lead_peak'] is not None]
    n_watch = int(sg['f_w'].sum()); n_conf = int(sg['f_c'].sum())
    summary = dict(major_capture=num(np.mean(caps('major'))) if caps('major') else None,
                   minor_capture=num(np.mean(caps('minor'))) if caps('minor') else None,
                   median_lead_trough=int(np.median(lt_)) if lt_ else None,  # truncated like the docs (3.5 -> 3)
                   median_lead_peak=int(np.median(lp_)) if lp_ else None,
                   false_alarms_watch=sum(1 for a in alerts if a['stage'] == 'watch' and a['false_positive']),
                   false_alarms_confirm=sum(1 for a in alerts if a['stage'] == 'confirm' and a['false_positive']),
                   alerts_total=n_watch, alerts_confirm=n_conf,
                   n_major=sum(1 for e in eps if e['cls'] == 'major'), n_minor=sum(1 for e in eps if e['cls'] == 'minor'),
                   years=num((last_date - EVAL_START).days / 365.25, 0))

    sc = research_score(sg['S_w']) if score else None
    bench = [dict(rule='WATCH (this rule)', score=num(sc) if sc is not None else 13.02,
                  false_alarms=summary['false_alarms_watch'], ours=True)] + tb['bench']
    bench.sort(key=lambda b: -(b['score'] or -1e9))

    def stage_block(S, f, conds, cool, extra=None):
        b = dict(on_now=bool(S[last]), last_alert=last_alert(f), on_days_last30=int(S[max(0, last - 29):].sum()),
                 cooldown_days=cool)
        b.update(extra or {}); b['conditions'] = conds
        return b

    return {
        'generated_at': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
        'last_date': dstr(last_date),
        'data_source': 'Binance daily, top-50 alts by 30d median volume, BTC.D ex-stablecoins (proxy)',
        'state': state,
        'readiness': num(sum(c['met'] for c in w_conds) / len(w_conds)),
        'watch': stage_block(sg['S_w'], sg['f_w'], w_conds, WATCH_COOL),
        'confirm': stage_block(sg['S_c'], sg['f_c'], c_conds, CONFIRM_COOL, dict(recent_watch=bool(sg['recent'][last]))),
        'hold': hold,
        'context': context,
        'series': series,
        'alerts': alerts,
        'episodes': eps,
        'neutral_episodes': tb['neutral'],
        'summary': summary,
        'validation': tb['validation'],
        'benchmarks': bench,
        'trading': tb['trading'],
        'trading_cycles': tb['cycles'],
        'limitations': LIMITATIONS,
    }


def write(doc, out):
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    tmp = out + '.tmp'
    with open(tmp, 'w') as fh:
        json.dump(doc, fh, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    os.replace(tmp, out)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--data', default=DATA, help='dir with market_daily.parquet and search/features.parquet')
    ap.add_argument('--research', default=RESEARCH, help='dir with the static research tables (*.csv)')
    ap.add_argument('--out', default=None, help=f'default {LIVE_OUT} (or {SEED_OUT} with --seed)')
    ap.add_argument('--seed', action='store_true', help='write the committed seed file')
    ap.add_argument('--no-score', action='store_true', help='skip the research-engine score (benchmarks)')
    a = ap.parse_args()
    a.out = a.out or (SEED_OUT if a.seed else LIVE_OUT)
    d = a.data if a.data.endswith('/') else a.data + '/'
    r = a.research if a.research.endswith('/') else a.research + '/'
    doc = build(d, r, score=not a.no_score)
    write(doc, a.out)
    w = doc['watch']
    print(f"{a.out}: {os.path.getsize(a.out) / 1024:.0f} KB | last {doc['last_date']} | state {doc['state']} | "
          + ', '.join(f"{c['key']}={c['value']}" for c in w['conditions'] + doc['confirm']['conditions'])
          + f" | alerts {len(doc['alerts'])} (watch {doc['summary']['alerts_total']})")
