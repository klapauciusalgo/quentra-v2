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
