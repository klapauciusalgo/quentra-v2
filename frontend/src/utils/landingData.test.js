import test from 'node:test';
import assert from 'node:assert/strict';
import { algosFromCatalog, algoKind, fmtPct, leaderboardScale, yearComparison } from './landingData.js';

test('catalog fallback is sorted by total return and keeps only public fields', () => {
  const out = algosFromCatalog([
    { id: 'a', name: 'A', type: 'LONG', timeframe: '30m', metrics: { total_return_pct: 100, total_trades: 9 }, trades: [1] },
    { id: 'b', short_name: 'Bee', type: 'SHORT', timeframe: '30m', metrics: { total_return_pct: 300 } },
    { id: 'c', type: 'LONG', metrics: {} },
  ]);
  assert.deepEqual(out.map((a) => a.id), ['b', 'a']);
  assert.equal(out[0].name, 'Bee');
  assert.equal('trades' in out[1], false);
});

test('kind labels and percentage formatting', () => {
  assert.equal(algoKind({ timeframe: '1W', type: 'LONG' }), 'Macro');
  assert.equal(algoKind({ timeframe: '30m', type: 'SHORT' }), 'Short');
  assert.equal(algoKind({ timeframe: '4h', type: 'LONG' }), 'Long');
  assert.equal(fmtPct(2135.98), '+2,136%');
  assert.equal(fmtPct(9.22), '+9.2%');
  assert.equal(fmtPct(-3.17), '−3.2%');
  assert.equal(fmtPct(null), '—');
});

test('leaderboard bars share one scale with the buy & hold marker', () => {
  const s = leaderboardScale([{ total_return_pct: 2000 }, { total_return_pct: -3 }], 500);
  assert.equal(s.width(2000), 100);
  assert.equal(s.width(-3), 0);
  assert.equal(s.marker, 25);
  assert.equal(leaderboardScale([{ total_return_pct: 10 }], null).marker, null);
});

test('year comparison: shared zero line, down years beaten, worst and latest year', () => {
  const y = yearComparison([
    { year: 2021, algo_pct: 40, buy_and_hold_pct: 60, ytd: false },
    { year: 2022, algo_pct: -10, buy_and_hold_pct: -60, ytd: false },
    { year: 2023, algo_pct: 5, buy_and_hold_pct: -5, ytd: true },
    { year: 2024, algo_pct: null, buy_and_hold_pct: 10 },
  ]);
  assert.equal(y.rows.length, 3);
  assert.equal(y.zero, 50);
  assert.deepEqual(y.rows[1].bhBar, { left: 0, width: 50 });
  assert.deepEqual(y.rows[0].algoBar, { left: 50, width: (40 / 120) * 100 });
  assert.equal(y.downYears, 2);
  assert.equal(y.downBeaten, 2);
  assert.equal(y.upBeaten, 0);
  assert.equal(y.worst.year, 2022);
  assert.equal(y.latest.year, 2023);
  assert.equal(yearComparison([]), null);
});
