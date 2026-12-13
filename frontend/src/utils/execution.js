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

// --------------------------------------------------------------- readiness

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;

/**
 * What must hold for an enabled algo to place orders, as a checklist.
 * Each item: { id, ok, label, hint }. `wait` items do not block, they delay.
 */
export function algoChecks(algo, snap) {
  const min = snap?.min_position_usd || 100;
  const size = (algo.alloc_usd || 0) * (algo.leverage || 1);
  const holder = (snap?.algos || []).find((o) => o.coin === algo.coin && o.strategy_id !== algo.strategy_id && o.position);
  return [
    { id: 'platform', ok: Boolean(snap?.execution_available), label: 'Execution available',
      hint: `Automated execution is not enabled on ${snap?.network || 'this network'} yet.` },
    { id: 'agent', ok: Boolean(snap?.agent_active), label: 'Trading agent approved', hint: 'Approve the trading agent in the wallet card.' },
    { id: 'trading', ok: Boolean(snap?.settings?.trading_enabled), label: 'Automated trading on',
      hint: 'Turn on Automated trading at the top of this card.' },
    { id: 'size', ok: size >= min, label: `Position size at least $${min}`,
      hint: `Budget × leverage is $${size.toFixed(0)}. Edit the algo to raise it.` },
    { id: 'slot', ok: !holder, wait: true, label: `${algo.coin} slot free`,
      hint: holder ? `${holder.name} holds a ${algo.coin} position; entries are skipped until it closes.` : '' },
  ];
}

/**
 * state: 'off' (not enabled) | 'ready' | 'waiting' (only a wait item fails) | 'blocked'.
 * blocker: the first failing check, the one to fix first.
 */
export function algoReadiness(algo, snap) {
  const checks = algoChecks(algo, snap);
  if (!algo.enabled) return { state: 'off', checks, blocker: null };
  const failed = checks.filter((c) => !c.ok);
  const hard = failed.find((c) => !c.wait);
  if (hard) return { state: 'blocked', checks, blocker: hard };
  if (failed.length) return { state: 'waiting', checks, blocker: failed[0] };
  return { state: 'ready', checks, blocker: null };
}

/** The algo is in a trade Quentra did not open for this account (it joins at the next entry). */
export const missedRunningTrade = (algo) => Boolean(algo.enabled && algo.engine_status === 'OPEN' && algo.engine_entry_time && !algo.position);

/**
 * Card-level warning when armed algos cannot trade, or null.
 * action: 'enable' when one click on the master switch fixes it.
 */
export function automationAlert(snap) {
  const armed = (snap?.algos || []).filter((a) => a.enabled);
  if (!armed.length) return null;
  const n = armed.length;
  const missed = snap?.missed || [];
  if (!snap.execution_available) {
    return { tone: 'orange', title: `Automated execution is not available on ${snap.network || 'this network'} yet`,
      body: `${plural(n, 'algo')} armed, but no orders can be placed.`, action: null, missed };
  }
  if (!snap.agent_active) {
    return { tone: 'orange', title: `${plural(n, 'algo')} armed, but the trading agent is not approved`,
      body: 'Approve the agent in the wallet card so Quentra can place orders.', action: null, missed };
  }
  if (!snap.settings?.trading_enabled) {
    return {
      tone: 'orange',
      title: `${plural(n, 'algo')} armed, but automated trading is off`,
      body: missed.length
        ? `${plural(missed.length, 'signal')} missed in the last 7 days. No orders are placed until you turn it on.`
        : 'Signals still arrive, but no orders are placed until you turn it on.',
      action: 'enable',
      missed,
    };
  }
  return null;
}

