import test from 'node:test';
import assert from 'node:assert/strict';
import { barOfTrade, eventsAt, openResult, placeTrades, untilNextClose } from './algoOverlay.js';

const H = 3600, T0 = 20_000 * 86_400;
const candles = (n, step) => Array.from({ length: n }, (_, i) => ({ time: T0 + i * step }));

test('a signal sits on the candle that closes with it, on every timeframe', () => {
  const t = T0 + 8 * H; // 4H candle 08:00-12:00: decided at 12:00
  assert.equal(barOfTrade(candles(50, 4 * H), t, 4 * H, 4 * H), 2);
  assert.equal(barOfTrade(candles(50, H), t, 4 * H, H), 11);
  assert.equal(barOfTrade(candles(50, 24 * H), t, 4 * H, 24 * H), 0);
});

test('trades get their bars; an open one runs to the last candle', () => {
  const answer = {
    algo: { step: H },
    trades: [{ entry_t: T0 - 9 * H, exit_t: T0 - 5 * H }, { entry_t: T0 - 2 * H, exit_t: T0 + 3 * H }, { entry_t: T0 + 3 * H, exit_t: T0 + 5 * H }],
    open: { entry_t: T0 + 7 * H },
  };
  const placed = placeTrades(answer, candles(10, H), H);
  assert.deepEqual(placed.map((x) => [x.from, x.to]), [[-2, 3], [3, 5], [7, 9]]);
  const at = eventsAt(placed, 3);
  assert.deepEqual([at.exit.to, at.entry.to], [3, 5]);
  assert.equal(eventsAt(placed, 9), null); // the last candle is not an exit of the open trade
  assert.equal(eventsAt(placed, 4), null);
  assert.deepEqual(placeTrades(null, candles(3, H), H), []);
  assert.deepEqual(placeTrades(answer, [], H), []);
});

test('open result follows side and size', () => {
  assert.ok(Math.abs(openResult({ side: 'LONG', entry: 100 }, 110) - 10) < 1e-9);
  assert.ok(Math.abs(openResult({ side: 'SHORT', entry: 100, size: 0.5 }, 110) + 5) < 1e-9);
  assert.equal(openResult({ side: 'LONG', entry: 100 }, undefined), null);
});

test('the next close, also for weekly candles', () => {
  assert.equal(untilNextClose(1800, 1800_000 * 5 + 60_000, 0), 1740_000);
  const monday = Date.UTC(2026, 11, 28);
  assert.equal(untilNextClose(604_800, monday - 1000, 0), 1000);
});
