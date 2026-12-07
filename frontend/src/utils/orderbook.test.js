import test from 'node:test';
import assert from 'node:assert/strict';
import {
  parseLevels, groupLevels, withTotals, spreadInfo, buildBook, normalizeTrade, mergeTrades,
  serverSigFigs, tickOptions, sizeDecimals, tickDecimals, fmtBookPx, fmtBookSz, fmtTradeTime, MAX_TRADES,
} from './orderbook.js';

// Shape captured from wss://api.hyperliquid-testnet.xyz/ws (l2Book, BTC).
const RAW = [
  [{ px: '49150.0', sz: '0.09356', n: 1 }, { px: '49141.0', sz: '0.00046', n: 1 }, { px: '49103.0', sz: '0.00035', n: 1 }],
  [{ px: '49160.0', sz: '0.5', n: 2 }, { px: '49175.0', sz: '0.25', n: 1 }, { px: '49210.0', sz: '1', n: 1 }],
];

test('parseLevels converts strings and drops junk', () => {
  assert.deepEqual(parseLevels(RAW[0]).map((l) => l.px), [49150, 49141, 49103]);
  assert.deepEqual(parseLevels([{ px: 'x', sz: '1' }, { px: '1', sz: '0' }, null, { px: '2', sz: '3' }]), [{ px: 2, sz: 3 }]);
  assert.deepEqual(parseLevels(undefined), []);
});

test('withTotals accumulates from the best level and respects depth', () => {
  const t = withTotals([{ px: 3, sz: 1 }, { px: 2, sz: 0.1 }, { px: 1, sz: 0.2 }], 2);
  assert.equal(t.length, 2);
  assert.equal(t[1].total, 1.1); // no float noise
});

test('spreadInfo computes mid, spread and %', () => {
  const s = spreadInfo(99, 101);
  assert.equal(s.mid, 100);
  assert.equal(s.spread, 2);
  assert.equal(s.spreadPct, 2);
  assert.deepEqual(spreadInfo(null, null), { mid: null, spread: null, spreadPct: null });
  assert.equal(spreadInfo('5', null).mid, 5);
  assert.equal(spreadInfo('5', null).spread, null);
});

test('groupLevels floors bids and ceils asks into tick buckets', () => {
  const bids = groupLevels(parseLevels(RAW[0]), 50, 'bid');
  assert.deepEqual(bids.map((l) => l.px), [49150, 49100]);
  assert.ok(Math.abs(bids[1].sz - 0.00081) < 1e-12);
  const asks = groupLevels(parseLevels(RAW[1]), 50, 'ask');
  assert.deepEqual(asks, [{ px: 49200, sz: 0.75 }, { px: 49250, sz: 1 }]);
  // Decimal ticks are float-safe.
  const eth = groupLevels([{ px: 1486.5, sz: 1 }, { px: 1486.3, sz: 1 }, { px: 1485.9, sz: 2 }], 0.1, 'bid');
  assert.deepEqual(eth.map((l) => l.px), [1486.5, 1486.3, 1485.9]);
  assert.deepEqual(groupLevels([{ px: 1486.5, sz: 1 }, { px: 1486.3, sz: 1 }], 1, 'ask'), [{ px: 1487, sz: 2 }]);
});

test('buildBook sorts sides, adds totals and keeps raw mid/spread', () => {
  const b = buildBook([[...RAW[0]].reverse(), [...RAW[1]].reverse()], { tick: 50, depth: 12 });
  assert.equal(b.bids[0].px, 49150);
  assert.equal(b.asks[0].px, 49200);
  assert.equal(b.mid, 49155); // from raw 49150 / 49160, not grouped 49150 / 49200
  assert.equal(b.spread, 10);
  assert.equal(b.asks[b.asks.length - 1].total, 1.75);
  assert.deepEqual(buildBook(undefined).bids, []);
});

test('normalizeTrade maps side and numbers', () => {
  const t = normalizeTrade({ coin: 'BTC', side: 'A', px: '49150.0', sz: '0.00408', time: 1796629315834, tid: 391644493640119 });
  assert.deepEqual(t, { px: 49150, sz: 0.00408, side: 'sell', time: 1796629315834, id: '391644493640119' });
  assert.equal(normalizeTrade({ side: 'B', px: '1', sz: '2', time: 5 }).side, 'buy');
  assert.equal(normalizeTrade({ px: 'nope', sz: '1' }), null);
});

test('mergeTrades keeps newest first, dedupes and caps', () => {
  let list = mergeTrades([], [{ side: 'B', px: '1', sz: '1', time: 1, tid: 1 }, { side: 'A', px: '2', sz: '1', time: 2, tid: 2 }]);
  assert.deepEqual(list.map((t) => t.id), ['2', '1']);
  list = mergeTrades(list, [{ side: 'B', px: '3', sz: '1', time: 3, tid: 3 }, { side: 'A', px: '2', sz: '1', time: 2, tid: 2 }]);
  assert.deepEqual(list.map((t) => t.id), ['3', '2', '1']);
  const many = Array.from({ length: 50 }, (_, i) => ({ side: 'B', px: '1', sz: '1', time: i, tid: i }));
  const capped = mergeTrades(list, many);
  assert.equal(capped.length, MAX_TRADES);
  assert.equal(capped[0].id, '49');
  assert.equal(mergeTrades(list, []), list); // unchanged reference -> no re-render
});

test('serverSigFigs picks server-side grouping for a tick', () => {
  assert.equal(serverSigFigs(1, 47843), null);
  assert.equal(serverSigFigs(10, 47843), 4);
  assert.equal(serverSigFigs(50, 47843), 4);
  assert.equal(serverSigFigs(100, 47843), 3);
  assert.equal(serverSigFigs(0.1, 1486.5), null);
  assert.equal(serverSigFigs(5, 1486.5), 4);
  assert.equal(serverSigFigs(10, 1486.5), 3);
  assert.equal(serverSigFigs(10, null), null);
});

test('tick helpers and formatters', () => {
  assert.deepEqual(tickOptions('BTC'), [1, 10, 50, 100]);
  assert.deepEqual(tickOptions('ETH'), [0.1, 1, 5, 10]);
  assert.equal(tickDecimals(0.1), 1);
  assert.equal(tickDecimals(0.05), 2);
  assert.equal(tickDecimals(50), 0);
  assert.equal(fmtBookPx(49150, 1), '49,150');
  assert.equal(fmtBookPx(1486.5, 0.1), '1,486.5');
  assert.equal(fmtBookPx(null, 1), '—');
  assert.equal(fmtBookSz(0.0003, sizeDecimals('BTC')), '0.00030');
  assert.equal(fmtBookSz(1234.5, sizeDecimals('ETH')), '1,234.5000');
  assert.match(fmtTradeTime(Date.now()), /^\d\d:\d\d:\d\d$/);
});
