// Landing-page data helpers. The page renders instantly from the bundled
// public catalog, then switches to /api/landing/summary (live figures).

const isNum = (v) => typeof v === 'number' && Number.isFinite(v);

/** Normalise the bundled public catalog into the summary's algo shape. */
export function algosFromCatalog(catalog = []) {
  return (Array.isArray(catalog) ? catalog : [])
    .map((s) => {
      const m = s.metrics || {};
      const total = Number(m.total_return_pct ?? s.total_return_pct);
      return {
        id: s.id,
        name: s.short_name || s.name,
        type: s.type,
        timeframe: s.timeframe,
        total_return_pct: total,
        max_drawdown_pct: isNum(Number(m.max_drawdown_pct)) ? Number(m.max_drawdown_pct) : null,
        profit_factor: isNum(Number(m.profit_factor)) ? Number(m.profit_factor) : null,
        total_trades: Number(m.total_trades || 0),
        experimental: Boolean(s.experimental),
        beats_buy_and_hold: false,
      };
    })
    .filter((a) => isNum(a.total_return_pct))
    .sort((a, b) => b.total_return_pct - a.total_return_pct);
}

/** Group label used in the leaderboard. */
export function algoKind(algo) {
  if (algo?.timeframe?.toLowerCase() === '1w') return 'Macro';
  return algo?.type === 'SHORT' ? 'Short' : 'Long';
}

/** "+2,136%" for |v| >= 100, "+9.2%" below; unicode minus for negatives. */
export function fmtPct(v) {
  if (!isNum(v)) return '—';
  const digits = Math.abs(v) >= 100 ? 0 : 1;
  const sign = v > 0 ? '+' : v < 0 ? '−' : '';
  return `${sign}${Math.abs(v).toLocaleString('en-US', { maximumFractionDigits: digits, minimumFractionDigits: digits })}%`;
}

/** Leaderboard bar widths (0-100) on one linear scale shared with buy & hold. */
export function leaderboardScale(algos = [], bhPct = null) {
  const top = Math.max(1, ...algos.map((a) => Math.max(0, a.total_return_pct)), isNum(bhPct) ? bhPct : 0);
  return {
    width: (v) => (isNum(v) && v > 0 ? Math.max(1.5, (v / top) * 100) : 0),
    marker: isNum(bhPct) && bhPct > 0 ? (bhPct / top) * 100 : null,
  };
}

/**
 * Year rows for the "bull vs bear years" block: bar geometry on one shared
 * scale around zero, plus the story numbers (down years beaten, worst year).
 */
export function yearComparison(years = []) {
  const rows = (Array.isArray(years) ? years : []).filter((y) => isNum(y.algo_pct) && isNum(y.buy_and_hold_pct));
  if (!rows.length) return null;
  const values = rows.flatMap((y) => [y.algo_pct, y.buy_and_hold_pct]);
  const max = Math.max(1, ...values);
  const min = Math.min(0, ...values);
  const span = max - min;
  const zero = (-min / span) * 100;
  const bar = (v) => ({ left: v >= 0 ? zero : zero - (-v / span) * 100, width: (Math.abs(v) / span) * 100 });
  const down = rows.filter((y) => y.buy_and_hold_pct < 0);
  const up = rows.filter((y) => y.buy_and_hold_pct >= 0);
  const worst = rows.reduce((a, b) => (b.buy_and_hold_pct < a.buy_and_hold_pct ? b : a));
  const latest = rows[rows.length - 1];
  return {
    zero,
    rows: rows.map((y) => ({ ...y, algoBar: bar(y.algo_pct), bhBar: bar(y.buy_and_hold_pct), beat: y.algo_pct > y.buy_and_hold_pct })),
    downYears: down.length,
    downBeaten: down.filter((y) => y.algo_pct > y.buy_and_hold_pct).length,
    upYears: up.length,
    upBeaten: up.filter((y) => y.algo_pct > y.buy_and_hold_pct).length,
    worst,
    latest,
  };
}

const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const sum = (counts) => Object.values(counts || {}).reduce((a, b) => a + b, 0);
const perCoin = (counts) => Object.entries(counts).map(([coin, n]) => `${n || 'none'} on ${coin}`).join(', ');
const ALTSEASON_COLOR = { WATCH: '--apple-orange', CONFIRM: '--apple-green', HOLD: '--apple-blue' };

/**
 * The four readings under the hero, from GET /api/landing/now. `now` is null while it loads.
 * A part the server could not read says so: a gap must never look like a zero.
 */
export function landingReadings(now) {
  const { radar, breadth, altseason } = now || {};
  const near = sum(radar?.near);
  const open = sum(radar?.positions);
  const share = breadth?.total ? (breadth.above / breadth.total) * 100 : null;
  const reading = (id, label, known, value, sub, color) => (known
    ? { id, label, value, sub, color }
    : { id, label, value: null, sub: now ? 'Not available right now' : '', color: '--apple-muted' });
  return [
    reading('near', 'Close to a signal', radar, near ? plural(near, 'setup') : 'None',
      near && isNum(radar?.nearest_pct) ? `nearest ${radar.nearest_pct.toFixed(2)}% away` : 'on BTC and ETH', '--apple-blue'),
    reading('positions', 'In a position', radar, open ? plural(open, 'algo') : 'None',
      open ? perCoin(radar.positions) : 'on BTC and ETH', open ? '--apple-green' : '--apple-muted'),
    reading('breadth', 'Above daily EMA 50', share !== null, `${Math.round(share)}% of coins`,
      `${breadth?.above} of ${breadth?.total}`, share >= 50 ? '--apple-green' : '--apple-red'),
    reading('altseason', 'Altseason', altseason, altseason && altseason.state.charAt(0) + altseason.state.slice(1).toLowerCase(),
      `${altseason?.met} of ${altseason?.conditions} conditions met`, ALTSEASON_COLOR[altseason?.state] || '--apple-muted'),
  ];
}
