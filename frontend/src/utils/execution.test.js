import test from 'node:test';
import assert from 'node:assert/strict';
import { algosForCoin, coinConflict, allocationRows, algoStatus, logTone, validateAlgoEdit } from './execution.js';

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
