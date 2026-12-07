import test from 'node:test';
import assert from 'node:assert/strict';
import { buyHoldEdge, formatReturn, growthOf } from './buyHoldEdge.js';

test('edge over buy and hold: difference, capital multiple and bars', () => {
  const e = buyHoldEdge(941.16, 719.11);
  assert.ok(Math.abs(e.diffPct - 222.05) < 1e-9);
  assert.ok(Math.abs(e.multiple - 10.4116 / 8.1911) < 1e-12);
  assert.equal(e.beats, true);
  assert.equal(e.algoBar, 100);
  assert.ok(Math.abs(e.bhBar - (8.1911 / 10.4116) * 100) < 1e-9);
});

test('trailing algo and missing data', () => {
  const e = buyHoldEdge(100, 300);
  assert.equal(e.beats, false);
  assert.equal(e.multiple, 0.5);
  assert.equal(e.bhBar, 100);
  assert.equal(e.algoBar, 50);
  assert.equal(buyHoldEdge(100, null), null);
  assert.equal(buyHoldEdge(undefined, 10), null);
});

test('formatting', () => {
  assert.equal(formatReturn(1777.091), '+1,777.09%');
  assert.equal(formatReturn(-12.5), '−12.5%');
  assert.equal(formatReturn(null), '—');
  assert.equal(growthOf(10000, 941.16), '$104,116');
});
