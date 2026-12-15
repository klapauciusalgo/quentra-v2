import test from 'node:test';
import assert from 'node:assert/strict';
import { monthlyFromTrades, buildMonthlyView, availableYears, tintStrength } from './monthlyPerformance.js';

const t = (entry, ret, status = 'CLOSED') => ({ entry_time: entry, net_return_pct: ret, status });
const trades = [
  t('2026-01-05 10:00:00', 10),
  t('2026-01-20 10:00:00', -5),
  t('2026-03-02 00:00:00', 2),
  t('2026-03-15 00:00:00', 0, 'OPEN'),
  t('2025-12-30 00:00:00', 4),
];
const market = [
  { year: 2026, month: 1, return_pct: 3, partial: false },
  { year: 2026, month: 2, return_pct: -8, partial: false },
  { year: 2026, month: 3, return_pct: 1, partial: true },
];

test('trades group by entry month and compound inside the month', () => {
  const m = monthlyFromTrades(trades);
  assert.ok(Math.abs(m['2026-1'].ret - 4.5) < 1e-9); // 1.10 * 0.95 - 1
  assert.deepEqual([m['2026-1'].trades, m['2026-1'].wins, m['2026-1'].losses], [2, 1, 1]);
  assert.equal(m['2026-3'].trades, 1); // open trades are excluded
  assert.deepEqual(availableYears(trades, market), [2025, 2026]);
});

test('twelve rows with buy-and-hold, difference, and upcoming months', () => {
  const view = buildMonthlyView(trades, market, 2026, [], new Date('2026-03-20T00:00:00Z'));
  assert.equal(view.rows.length, 12);
  const [jan, feb, mar, apr] = view.rows;
  assert.ok(Math.abs(jan.vsBh - 1.5) < 1e-9);
  assert.equal(feb.algoReturn, null);
  assert.equal(feb.bh, -8);
  assert.equal(mar.partial, true);
  assert.equal(apr.upcoming, true);
  assert.equal(view.summary.tradedMonths, 2);
  assert.equal(view.summary.positiveMonths, 2);
  assert.equal(view.summary.best.label, 'Jan');
  assert.equal(view.summary.worst.label, 'Mar');
  assert.ok(Math.abs(view.summary.yearReturn - (1.045 * 1.02 - 1) * 100) < 1e-9);
});

test('compare algos add a column, a best marker and a yearly total', () => {
  const other = { id: 'x', name: 'Other', trades: [t('2026-01-10 00:00:00', 20)] };
  const view = buildMonthlyView(trades, market, 2026, [other], new Date('2026-12-01T00:00:00Z'));
  assert.equal(view.rows[0].best, 'x');
  assert.equal(view.rows[2].best, null);
  assert.ok(Math.abs(view.summary.compareTotals.x - 20) < 1e-9);
});

test('tint grows with magnitude and is capped', () => {
  assert.equal(tintStrength(null), 0);
  assert.equal(tintStrength(12.5), 0.5);
  assert.equal(tintStrength(-40), 1);
});

test('drawdown starts from flat equity and follows exit order', async () => {
  const { drawdownPct, yearlyDrawdowns } = await import('./monthlyPerformance.js');
  assert.equal(drawdownPct([]), 0);
  assert.ok(Math.abs(drawdownPct([-10]) - -10) < 1e-9);
  assert.ok(Math.abs(drawdownPct([20, -10, -10, 50]) - (0.81 - 1) * 100) < 1e-9);
  const tr = [
    { entry_time: '2026-01-01 00:00:00', exit_time: '2026-01-09 00:00:00', net_return_pct: 10, status: 'CLOSED' },
    { entry_time: '2026-01-02 00:00:00', exit_time: '2026-01-03 00:00:00', net_return_pct: -20, status: 'CLOSED' },
  ];
  // realised order: -20% first, then +10% -> drawdown is the -20% from the starting peak
  assert.ok(Math.abs(yearlyDrawdowns(tr)[2026] - -20) < 1e-9);
});

test('monthly rows carry algo and buy-and-hold drawdown, plus the year drawdown', () => {
  const mk = [{ year: 2026, month: 1, return_pct: 3, max_drawdown_pct: -7.5, partial: false }];
  const view = buildMonthlyView(trades, mk, 2026, [], new Date('2026-12-01T00:00:00Z'));
  assert.ok(Math.abs(view.rows[0].dd - -5) < 1e-9); // +10% then -5% within January
  assert.equal(view.rows[0].bhDd, -7.5);
  assert.equal(view.rows[1].dd, null);
  assert.ok(view.summary.yearDrawdown <= 0);
});

test('open positions are marked into their entry month only when included', async () => {
  const { buildMonthlyView, availableYears, openTrades } = await import('./monthlyPerformance.js');
  const trades = [
    { status: 'CLOSED', entry_time: '2026-09-21 00:00:00', exit_time: '2026-10-26 00:00:00', net_return_pct: -7.42 },
    { status: 'OPEN', entry_time: '2026-10-26 00:00:00', exit_time: 'RUNNING', net_return_pct: 40 },
    { status: 'OPEN', entry_time: '2026-10-27 00:00:00', net_return_pct: 'n/a' },
  ];
  assert.equal(openTrades(trades).length, 1);
  const now = new Date(Date.UTC(2026, 11, 15));
  const off = buildMonthlyView(trades, [], 2026, [], now);
  assert.equal(off.rows[9].algoReturn, null);
  assert.equal(off.summary.openCount, 0);
  const on = buildMonthlyView(trades, [], 2026, [], now, true);
  const oct = on.rows[9];
  assert.equal(oct.algoReturn, 40);
  assert.equal(oct.stats.trades, 0);
  assert.equal(oct.stats.openCount, 1);
  assert.equal(on.summary.yearRealized, -7.42);
  assert.equal(on.summary.yearOpen, 40);
  assert.ok(Math.abs(on.summary.yearReturn - ((0.9258 * 1.4 - 1) * 100)) < 1e-9);
  assert.equal(on.summary.trades, 1);
  assert.deepEqual(availableYears([{ status: 'OPEN', entry_time: '2027-02-01', net_return_pct: 1 }], []), [2027]);
});
