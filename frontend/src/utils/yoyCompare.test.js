import test from 'node:test';
import assert from 'node:assert/strict';
import { buildYoyComparison, toggleCompare } from './yoyCompare.js';

const algo = [
  { year: 2024, total_return_pct: 50, win_rate: 60, profit_factor: 2, trades: 10, wins: 6, losses: 4 },
  { year: 2025, total_return_pct: -10, win_rate: 40, profit_factor: 0.8, trades: 10, wins: 4, losses: 6 },
];
const market = [
  { year: 2024, return_pct: 100, ytd: false },
  { year: 2025, return_pct: -20, ytd: false },
  { year: 2026, return_pct: -30, ytd: true },
];

test('rows pair the algo with buy-and-hold and show the difference', () => {
  const { rows, summary } = buildYoyComparison(algo, market, []);
  assert.deepEqual(rows.map((r) => [r.year, r.algoReturn, r.bh, r.vsBh]), [[2024, 50, 100, -50], [2025, -10, -20, 10]]);
  assert.equal(summary.beatYears, 1);
  assert.equal(summary.comparedYears, 2);
  assert.ok(Math.abs(summary.algoTotal - 35) < 1e-9); // 1.5 * 0.9 - 1
  assert.ok(Math.abs(summary.bhTotal - 60) < 1e-9); // 2.0 * 0.8 - 1
});

test('compare algos add columns, totals and the best performer per year', () => {
  const other = { id: 'x', name: 'Other', yearly_stats: [{ year: 2024, total_return_pct: 80 }, { year: 2026, total_return_pct: 5 }] };
  const { rows, summary } = buildYoyComparison(algo, market, [other]);
  assert.deepEqual(rows.map((r) => r.year), [2024, 2025, 2026]);
  assert.equal(rows[0].best, 'x');
  assert.equal(rows[1].best, null); // only one contender has a 2025 result
  assert.equal(rows[2].algoReturn, null);
  assert.equal(rows[2].ytd, true);
  assert.ok(Math.abs(summary.compareTotals.x - 89) < 1e-9); // 1.8 * 1.05 - 1
  assert.deepEqual(summary.wins, { algo: 0, x: 1 });
});

test('compare selection toggles and caps at three algos', () => {
  assert.deepEqual(toggleCompare([], 'a'), ['a']);
  assert.deepEqual(toggleCompare(['a'], 'a'), []);
  assert.deepEqual(toggleCompare(['a', 'b', 'c'], 'd'), ['a', 'b', 'c']);
});

test('yearly rows include algo and buy-and-hold drawdown', () => {
  const tr = [
    { entry_time: '2024-02-01 00:00:00', exit_time: '2024-02-02 00:00:00', net_return_pct: 30, status: 'CLOSED' },
    { entry_time: '2024-03-01 00:00:00', exit_time: '2024-03-02 00:00:00', net_return_pct: -10, status: 'CLOSED' },
  ];
  const { rows } = buildYoyComparison(algo, [{ year: 2024, return_pct: 100, max_drawdown_pct: -26 }], [], tr);
  assert.ok(Math.abs(rows[0].dd - -10) < 1e-9);
  assert.equal(rows[0].bhDd, -26);
  assert.equal(rows[1].dd, null);
});

test('an open position is marked to market into its entry year when included', () => {
  const yearly = [{ year: 2026, total_return_pct: -7.42, trades: 1, wins: 0, losses: 1 }];
  const trades = [
    { status: 'CLOSED', entry_time: '2026-09-21 00:00:00', exit_time: '2026-10-26 00:00:00', net_return_pct: -7.42 },
    { status: 'OPEN', entry_time: '2026-10-26 00:00:00', exit_time: 'RUNNING', net_return_pct: 40 },
  ];
  const off = buildYoyComparison(yearly, market, [], trades);
  assert.equal(off.rows[0].algoReturn, -7.42);
  assert.equal(off.rows[0].openReturn, null);
  assert.equal(off.summary.openCount, 0);

  const on = buildYoyComparison(yearly, market, [], trades, true);
  const row = on.rows[0];
  assert.equal(row.realized, -7.42);
  assert.equal(row.openReturn, 40);
  assert.ok(Math.abs(row.algoReturn - ((0.9258 * 1.4 - 1) * 100)) < 1e-9);
  assert.ok(Math.abs(row.vsBh - (row.algoReturn + 30)) < 1e-9);
  assert.equal(row.stats.trades, 1); // closed-trade stats stay realized-only
  assert.equal(on.summary.openCount, 1);
  assert.ok(Math.abs(on.summary.realizedTotal + 7.42) < 1e-9);
  assert.ok(Math.abs(row.dd + 7.42) < 1e-9); // the open gain comes after the loss: no deeper trough
});

test('a year with only an open position gets its own row', () => {
  const trades = [{ status: 'OPEN', entry_time: '2027-01-05 00:00:00', net_return_pct: -3 }];
  const { rows } = buildYoyComparison([], [], [], trades, true);
  assert.deepEqual(rows.map((r) => [r.year, r.realized, r.openReturn, r.algoReturn]), [[2027, null, -3, -3]]);
});
