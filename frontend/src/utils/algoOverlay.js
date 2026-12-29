// An algo laid over a coin's chart (GET /api/markets/algo): where its trades go and what they say. Pure.
import { barOf } from './drawings.js';

/**
 * Candle of the chart that shows an entry or exit. Times are the open of the algo's own candle and
 * the algo acts when that candle closes: on a finer chart that is the last small candle inside it.
 */
export function barOfTrade(candles, time, algoStep, step) {
  return barOf(candles, time + Math.max(0, algoStep - step), step);
}

/** Trades with their bars; those that ended before the first loaded candle are left out. */
export function placeTrades(answer, candles, step) {
  if (!answer || !candles.length) return [];
  const last = candles.length - 1, bar = (t) => barOfTrade(candles, t, answer.algo.step, step);
  const placed = answer.trades.map((x) => ({ ...x, from: bar(x.entry_t), to: bar(x.exit_t) }));
  if (answer.open) placed.push({ ...answer.open, open: true, from: Math.min(last, bar(answer.open.entry_t)), to: last });
  return placed.filter((x) => x.to >= 0);
}

/** Result of the open position at `price`, in percent of the account like the closed trades. */
export function openResult(open, price) {
  if (!open || !(price > 0) || !(open.entry > 0)) return null;
  return (open.side === 'SHORT' ? -1 : 1) * (price / open.entry - 1) * 100 * (open.size ?? 1);
}

/** What happened on `bar`: at most one exit and one entry, the latest of each. */
export function eventsAt(placed, bar) {
  const exit = placed.findLast((x) => !x.open && x.to === bar), entry = placed.findLast((x) => x.from === bar);
  return exit || entry ? { exit, entry } : null;
}

/** Milliseconds until the algo's next candle has closed and can be read. Weekly candles open on Monday. */
export function untilNextClose(step, now = Date.now(), settle = 8000) {
  const offset = step === 604_800 ? 4 * 86_400_000 : 0, ms = step * 1000;
  return ms - ((now - offset) % ms) + settle;
}

export const sideText = (direction) => ({ LONG: 'Long', SHORT: 'Short' }[direction] || 'Long / short');
export const tfText = (tf) => tf.toUpperCase();
