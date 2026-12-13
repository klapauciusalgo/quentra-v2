import test from 'node:test';
import assert from 'node:assert/strict';
import { formatWib, formatWibDate, formatTradeTimeWib, candleCloseTime } from './chartTime.js';
import { formatDateTime } from './formatters.js';
import { fmtTradeTime } from './orderbook.js';
import { monthKey } from './portfolio.js';

test('formatWib shifts UTC labels to UTC+7', () => {
  assert.equal(formatWib('2026-12-09 04:30:00'), '2026-12-09 11:30');
  assert.equal(formatWib('2026-12-09 20:15 UTC', { suffix: true }), '2026-12-10 03:15 WIB');
  assert.equal(formatWib(Date.UTC(2026, 11, 9, 4, 30, 5), { seconds: true, date: false }), '11:30:05');
  assert.equal(formatWib('not a date'), '');
});

test('trade times are the candle close in WIB', () => {
  // Kairon #698: entry candle opens 04:30 UTC, closes 05:00 UTC = 12:00 WIB.
  assert.equal(formatTradeTimeWib('2026-12-09 04:30:00', '30m'), '2026-12-09 12:00');
  assert.equal(formatTradeTimeWib('2026-12-10 01:30:00', '30m'), '2026-12-10 09:00');
  assert.equal(formatTradeTimeWib('2026-12-09 20:00:00', '4h'), '2026-12-10 07:00');
  assert.equal(candleCloseTime('2026-12-09 00:00:00', '1d').toISOString(), '2026-12-10T00:00:00.000Z');
  assert.equal(formatWibDate('2026-12-09 18:00:00'), '2026-12-10');
});

test('shared formatters render WIB', () => {
  assert.equal(formatDateTime('2026-12-09T04:30:00Z'), '2026-12-09 11:30:00 WIB');
  assert.equal(fmtTradeTime(Date.UTC(2026, 11, 9, 23, 59, 59)), '06:59:59');
  assert.equal(monthKey(new Date(Date.UTC(2026, 10, 30, 18, 0))), '2026-12');
  assert.equal(monthKey(new Date(Date.UTC(2026, 11, 1))), '2026-12');
});
