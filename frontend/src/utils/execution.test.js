import test from 'node:test';
import assert from 'node:assert/strict';
import { algosForCoin, coinConflict, allocationRows, algoStatus, logTone, validateAlgoEdit,
  algoChecks, algoReadiness, automationAlert, missedRunningTrade } from './execution.js';

const algos = [
  { strategy_id: 'x', coin: 'BTC', name: 'Zeta', direction: 'SHORT', enabled: false, alloc_usd: 0 },
  { strategy_id: 'pippo-30m-alpha', coin: 'BTC', name: 'Aurelis', direction: 'LONG', enabled: false, alloc_usd: 0 },
  { strategy_id: 'pippo-1h-enhanced', coin: 'BTC', name: 'Elaris', direction: 'LONG', enabled: true, alloc_usd: 300, leverage: 2 },
  { strategy_id: 'pippo-30m-alpha', coin: 'ETH', name: 'Aurelis', direction: 'LONG', enabled: true, alloc_usd: 100, leverage: 1 },
];

test('algos sort enabled first, then flagships, filtered by coin', () => {
  assert.deepEqual(algosForCoin(algos, 'BTC').map((a) => a.name), ['Elaris', 'Aurelis', 'Zeta']);
});

test('one long and one short algo per coin', () => {
  assert.equal(coinConflict(algos, 'BTC', 'pippo-30m-alpha', 'LONG').name, 'Elaris');
  assert.equal(coinConflict(algos, 'BTC', 'pippo-1h-enhanced', 'LONG'), null);
  assert.equal(coinConflict(algos, 'BTC', 'x', 'SHORT'), null); // a short may run next to the long
});

test('allocation shares come from budgets', () => {
  const rows = allocationRows(algos);
  assert.deepEqual(rows.map((r) => [r.name, r.asset, r.alloc_pct]), [['Elaris', 'BTC', 75], ['Aurelis', 'ETH', 25]]);
});

test('status, log tone and edit validation', () => {
  assert.equal(algoStatus({ ...algos[2], position: { side: 'LONG', size: 0.01 } }, true).label, 'Long 0.01 BTC');
  assert.equal(algoStatus(algos[2], false).label, 'Armed · trading off');
  assert.equal(algoStatus(algos[0], true).tone, 'dim');
  assert.equal(logTone({ ok: false, action: 'open' }), '--apple-red');
  assert.equal(validateAlgoEdit({ alloc_usd: 5, leverage: 1 }), 'Budget must be at least $10');
  assert.match(validateAlgoEdit({ alloc_usd: 50, leverage: 11 }), /Leverage/);
  assert.equal(validateAlgoEdit({ alloc_usd: 50, leverage: 3 }), null);
  assert.match(validateAlgoEdit({ alloc_usd: 50, leverage: 1 }), /at least \$100/);
  assert.equal(validateAlgoEdit({ alloc_usd: 10, leverage: 10 }), null);
  assert.match(validateAlgoEdit({ alloc_usd: 99, leverage: 1 }, 10, 100), /at least \$100/);
});

const kairon = { strategy_id: 'pippo-30m-grd', coin: 'BTC', name: 'Kairon', direction: 'LONG', enabled: true, alloc_usd: 100, leverage: 5, position: null };
const snapOf = (over = {}) => ({
  network: 'testnet', execution_available: true, agent_active: true, settings: { trading_enabled: true }, min_position_usd: 100,
  algos: [kairon], missed: [], ...over,
});

test('readiness: ready when every check passes', () => {
  const r = algoReadiness(kairon, snapOf());
  assert.equal(r.state, 'ready');
  assert.equal(r.checks.every((c) => c.ok), true);
});

test('readiness: the first hard failure is the blocker', () => {
  const r = algoReadiness(kairon, snapOf({ agent_active: false, settings: { trading_enabled: false } }));
  assert.equal(r.state, 'blocked');
  assert.equal(r.blocker.id, 'agent');
  assert.equal(algoReadiness({ ...kairon, alloc_usd: 10, leverage: 1 }, snapOf()).blocker.id, 'size');
  assert.equal(algoReadiness({ ...kairon, enabled: false }, snapOf()).state, 'off');
});

test('readiness: another algo holding the coin only delays', () => {
  const short = { strategy_id: 's', coin: 'BTC', name: 'Aurelis Short', enabled: true, position: { side: 'SHORT', size: 0.01 } };
  const r = algoReadiness(kairon, snapOf({ algos: [kairon, short] }));
  assert.equal(r.state, 'waiting');
  assert.match(r.blocker.hint, /Aurelis Short holds a BTC position/);
  assert.equal(algoChecks(short, snapOf({ algos: [kairon, short] })).find((c) => c.id === 'slot').ok, true); // its own position is fine
});

test('alert: armed algos with the master switch off', () => {
  assert.equal(automationAlert(snapOf()), null);
  assert.equal(automationAlert(snapOf({ algos: [{ ...kairon, enabled: false }], settings: { trading_enabled: false } })), null);
  const off = automationAlert(snapOf({ settings: { trading_enabled: false }, missed: [{ id: 1 }, { id: 2 }] }));
  assert.equal(off.action, 'enable');
  assert.equal(off.title, '1 algo armed, but automated trading is off');
  assert.match(off.body, /^2 signals missed in the last 7 days/);
  assert.equal(automationAlert(snapOf({ agent_active: false, settings: { trading_enabled: false } })).action, null);
});

test('a running engine trade without a position is flagged', () => {
  assert.equal(missedRunningTrade({ ...kairon, engine_status: 'OPEN', engine_entry_time: '2026-12-13 04:30:00' }), true);
  assert.equal(missedRunningTrade({ ...kairon, engine_status: 'OPEN', engine_entry_time: 'x', position: { side: 'LONG' } }), false);
  assert.equal(missedRunningTrade({ ...kairon, engine_status: 'FLAT' }), false);
});


test('percent-of-equity budgets: validation, labels, margin and allocation weights', async () => {
  const { budgetLabel, algoMargin, otherPctCommitted, isPctAlgo } = await import('./execution.js');
  const pct = (p, lev = 1) => ({ alloc_mode: 'pct', alloc_pct: p, leverage: lev });
  assert.match(validateAlgoEdit(pct(0.5)), /at least 1%/);
  assert.match(validateAlgoEdit(pct(120)), /more than 100%/);
  assert.match(validateAlgoEdit(pct(10, 11)), /Leverage/);
  assert.equal(validateAlgoEdit(pct(10)), null); // equity unknown: the server checks on save
  assert.match(validateAlgoEdit(pct(5), 10, 100, 1000), /\$50\.00; position size must be at least \$100/);
  assert.equal(validateAlgoEdit(pct(5, 2), 10, 100, 1000), null);

  const a = { strategy_id: 'k', coin: 'BTC', name: 'Kairon', enabled: true, alloc_mode: 'pct', alloc_pct: 25, alloc_usd: 0, leverage: 2 };
  const b = { strategy_id: 'n', coin: 'BTC', name: 'Novera', enabled: true, alloc_usd: 500, leverage: 1 };
  assert.ok(isPctAlgo(a) && !isPctAlgo(b));
  assert.equal(budgetLabel(a), '25% equity × 2');
  assert.equal(budgetLabel(b), '$500 × 1');
  assert.equal(algoMargin(a, 2000), 500);
  assert.equal(algoMargin(a, null), null);
  assert.equal(algoMargin(b, null), 500);
  assert.equal(otherPctCommitted([a, { ...a, strategy_id: 'z', alloc_pct: 40 }], a), 40);
  // allocation: with the equity known both algos weigh $500; without it, % algos still show up
  assert.deepEqual(allocationRows([a, b], 2000).map((r) => r.alloc_pct), [50, 50]);
  assert.equal(allocationRows([a]).length, 1);
});
