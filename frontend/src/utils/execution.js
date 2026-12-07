// Automated-execution view helpers (pure, unit-tested).

const PREFERRED = ['pippo-30m-alpha-v2', 'pippo-30m-alpha', 'pippo-1h-enhanced', 'pure-macro-weekly-ma55', 'pippo-30m-alpha-short'];
const PALETTE = ['--apple-blue', '--apple-purple', '--apple-cyan', '--apple-green', '--apple-orange', '--apple-red'];

/** Algos for one coin: enabled first, then the flagship algos, then by name. */
export function algosForCoin(algos = [], coin) {
  const rank = (a) => (a.enabled ? 0 : 1) * 100 + (PREFERRED.includes(a.strategy_id) ? PREFERRED.indexOf(a.strategy_id) : 50);
  return algos.filter((a) => a.coin === coin).sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name));
}

/**
 * The other enabled algo already trading `coin` in the same direction, if any.
 * Each coin runs at most one long algo and one short algo.
 */
export function coinConflict(algos = [], coin, strategyId, direction) {
  return algos.find((a) => a.enabled && a.coin === coin && a.strategy_id !== strategyId && a.direction === direction) || null;
}

/** Enabled algos in the shape the allocation donut expects (share of total budget). */
export function allocationRows(algos = []) {
  const on = algos.filter((a) => a.enabled && a.alloc_usd > 0);
  const total = on.reduce((s, a) => s + a.alloc_usd, 0);
  return on.map((a, i) => ({
    id: `${a.strategy_id}:${a.coin}`, name: a.name, asset: a.coin, color: PALETTE[i % PALETTE.length],
    alloc_pct: total ? Math.round((a.alloc_usd / total) * 100) : 0, enabled: true,
  }));
}

/** Status pill for an algo row. */
export function algoStatus(a, tradingOn) {
  if (a.position) return { label: `${a.position.side === 'LONG' ? 'Long' : 'Short'} ${a.position.size} ${a.coin}`, tone: 'green' };
  if (!a.enabled) return { label: 'Off', tone: 'dim' };
  if (!tradingOn) return { label: 'Armed · trading off', tone: 'orange' };
  return { label: a.engine_status === 'OPEN' ? 'Waiting for next entry' : 'Watching', tone: 'blue' };
}

export const LOG_TONE = { open: '--apple-green', close: '--apple-blue', partial: '--apple-cyan', stop: '--apple-purple', settings: '--apple-muted', manual: '--apple-orange' };
export const logTone = (row) => (row.ok ? LOG_TONE[row.action] || '--apple-muted' : '--apple-red');

/** Validate a budget/leverage edit; returns an error string or null. */
export function validateAlgoEdit({ alloc_usd: alloc, leverage }, maxLeverage = 10, minPosition = 100) {
  if (!Number.isFinite(alloc) || alloc < 10) return 'Budget must be at least $10';
  if (alloc > 1_000_000) return 'Budget is too large';
  if (!Number.isInteger(leverage) || leverage < 1 || leverage > maxLeverage) return `Leverage must be 1–${maxLeverage}×`;
  if (alloc * leverage < minPosition) return `Position size (budget × leverage) must be at least $${minPosition}`;
  return null;
}
