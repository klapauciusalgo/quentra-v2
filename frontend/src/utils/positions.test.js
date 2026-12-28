import test from 'node:test';
import assert from 'node:assert/strict';
import { parsePrice, validateLevel, levelPreview, levelFromMark, priceFromPct, pctFromPrice, fmtPctInput, parsePct, tpslChanges, closePreview, fmtSize, positionValue } from './positions.js';

const long = { coin: 'BTC', side: 'LONG', size: 0.01, entry: 48_000, mark: 50_000 };
const short = { coin: 'ETH', side: 'SHORT', size: 1, entry: 2_000, mark: 1_900 };

test('price parsing', () => {
  assert.equal(parsePrice(''), null);
  assert.equal(parsePrice('$47,500.5'), 47_500.5);
  assert.ok(Number.isNaN(parsePrice('abc')));
  assert.ok(Number.isNaN(parsePrice('-5')));
});

test('levels must sit on the right side of the price', () => {
  assert.match(validateLevel('sl', 51_000, long), /below/);
  assert.match(validateLevel('tp', 49_000, long), /above/);
  assert.equal(validateLevel('sl', 47_000, long), null);
  assert.match(validateLevel('sl', 1_800, short), /above/);
  assert.equal(validateLevel('tp', 1_700, short), null);
  assert.equal(validateLevel('sl', null, long), null);
  assert.match(validateLevel('sl', NaN, long), /valid price/);
});

test('level preview: % from entry and PnL, mirrored for shorts', () => {
  const l = levelPreview(long, 52_800);
  assert.equal(l.pct.toFixed(6), '10.000000');
  assert.equal(l.pnl.toFixed(6), '48.000000');
  const s = levelPreview(short, 2_100);
  assert.equal(Math.round(s.pct), -5);
  assert.equal(Math.round(s.pnl), -100);
});

test('quick levels from the mark', () => {
  assert.equal(levelFromMark(long, 'sl', 2), 49_000);
  assert.equal(levelFromMark(long, 'tp', 5), 52_500);
  assert.equal(levelFromMark(short, 'sl', 2), 1_938);
});

test('only changed levels are sent; clearing removes', () => {
  assert.equal(tpslChanges({ sl: '48000', tp: '' }, { sl: 48_000, tp: null }), null);
  assert.deepEqual(tpslChanges({ sl: '47000', tp: '' }, { sl: 48_000, tp: 55_000 }), { sl_px: 47_000, tp_px: null });
  assert.deepEqual(tpslChanges({ sl: '', tp: '56000' }, { sl: null, tp: null }), { tp_px: 56_000 });
});

test('close preview enforces the $10 minimum and folds dust into a full close', () => {
  assert.equal(closePreview(long, 0.01).tooSmall, true); // $5
  const half = closePreview(long, 0.5);
  assert.equal(half.closesAll, false);
  assert.equal(Math.round(half.value), 250);
  assert.equal(Math.round(half.pnl), 10);
  const most = closePreview({ ...long, size: 0.0004 }, 0.75); // remainder $5
  assert.equal(most.closesAll, true);
  assert.equal(most.qty, 0.0004);
  assert.equal(closePreview(short, 1).pnl, 100);
});

test('size formatting', () => {
  assert.equal(fmtSize(0.01042), '0.01042');
  assert.equal(fmtSize(1.234567), '1.2346');
  assert.equal(fmtSize(0), '0');
});

test('percentage fields: loss % for SL, gain % for TP, from the entry', () => {
  // long entry 48,000
  assert.equal(priceFromPct(long, 'sl', 2), 47_040);
  assert.equal(priceFromPct(long, 'tp', 5), 50_400);
  assert.equal(priceFromPct(long, 'sl', -1), 48_480); // stop locked in profit
  // short entry 2,000: stop above, target below
  assert.equal(priceFromPct(short, 'sl', 3), 2_060);
  assert.equal(priceFromPct(short, 'tp', 10), 1_800);
  // round trip
  assert.equal(fmtPctInput(pctFromPrice(long, 'sl', 47_040)), '2');
  assert.equal(fmtPctInput(pctFromPrice(short, 'tp', 1_800)), '10');
  assert.equal(fmtPctInput(pctFromPrice(long, 'tp', 50_105)), '4.39');
  assert.equal(priceFromPct(long, 'sl', 150), null); // below zero
  assert.equal(parsePct('2,5%'), 2.5);
  assert.equal(parsePct(''), null);
  assert.ok(Number.isNaN(parsePct('x')));
});

test('position value uses the live mark, and is blank without a price', () => {
  assert.equal(positionValue(long), 500);
  assert.equal(positionValue(short), 1_900);
  assert.equal(positionValue({ size: 1, mark: null }), null);
  assert.equal(positionValue({ size: 1 }), null);
});
