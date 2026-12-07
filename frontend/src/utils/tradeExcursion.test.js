import test from 'node:test';
import assert from 'node:assert/strict';
import { summarizeExcursions, bucketOf, excursionFor } from './tradeExcursion.js';

const tr = (no, net, status = 'CLOSED') => ({ trade_no: no, net_return_pct: net, status });
const ex = {
  1: { mtm_dd_pct: -3.8, mae_pct: -1.1, mfe_pct: 5.9 },
  2: { mtm_dd_pct: -5.2, mae_pct: -5.0, mfe_pct: 0.2 },
  3: { mtm_dd_pct: -0.4, mae_pct: -0.2, mfe_pct: 2.0 },
};

test('summary averages, worst trade and win/loss split', () => {
  const s = summarizeExcursions([tr(1, 1.16), tr(2, -5.18), tr(3, 0.5), tr(4, 0, 'OPEN'), tr(5, 2)], ex);
  assert.equal(s.count, 3);
  assert.equal(s.missing, 1); // #5 closed but not covered; open #4 ignored
  assert.ok(Math.abs(s.avgDd - (-3.8 - 5.2 - 0.4) / 3) < 1e-9);
  assert.equal(s.medianDd, -3.8);
  assert.equal(s.worstDd, -5.2);
  assert.equal(s.worstTradeNo, 2);
  assert.ok(Math.abs(s.avgDdWins - -2.1) < 1e-9);
  assert.equal(s.avgDdLosses, -5.2);
  assert.equal(s.painfulWins, 1);
  assert.ok(Math.abs(s.avgMae - (-1.1 - 5.0 - 0.2) / 3) < 1e-9);
  assert.equal(s.medianMae, -1.1);
  assert.equal(s.worstMae, -5.0);
  assert.equal(s.worstMaeTradeNo, 2);
  assert.equal(s.medianMfe, 2.0);
  assert.equal(s.bestMfe, 5.9);
  assert.equal(s.bestMfeTradeNo, 1);
  assert.deepEqual(s.buckets.map((b) => b.count), [1, 0, 1, 1, 0]);
});

test('empty input and bucket edges', () => {
  assert.deepEqual(summarizeExcursions([], ex), { count: 0, missing: 0 });
  assert.equal(bucketOf(-0.99), 0);
  assert.equal(bucketOf(-1), 1);
  assert.equal(bucketOf(-10), 4);
  assert.equal(excursionFor({ trade_no: 9 }, ex), null);
});
