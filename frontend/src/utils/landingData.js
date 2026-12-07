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
