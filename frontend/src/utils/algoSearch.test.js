import test from 'node:test';
import assert from 'node:assert/strict';
import { matchesAlgo, searchAlgos, highlightParts } from './algoSearch.js';

const roster = [
  { id: 'pippo-30m-grd', name: 'Kairon', type: 'LONG', timeframe: '30m', category: 'MA Squeeze & Volatility Grid', total_return_pct: 393 },
  { id: 'pippo-30m-alpha-short', name: 'Aurelis Short', type: 'SHORT', timeframe: '30m', experimental: true, total_return_pct: 40, has_active_signal: true },
  { id: 'pippo-30m-alpha', name: 'Aurelis', type: 'LONG', timeframe: '30m', total_return_pct: 900 },
  { id: 'b48-1h-breakout-runner', name: 'B48 Runner', type: 'LONG', timeframe: '1h', total_return_pct: 3421 },
  { id: 'pippo-30m-alpha-v2', name: 'Aurelis V2', type: 'LONG', timeframe: '30m', total_return_pct: 1200 },
];
const names = (q) => searchAlgos(roster, q).map((a) => a.name);

test('empty query lists every algo by total return', () => {
  assert.deepEqual(names(''), ['B48 Runner', 'Aurelis V2', 'Aurelis', 'Kairon', 'Aurelis Short']);
});

test('matches name, side, timeframe and category, case-insensitively', () => {
  assert.deepEqual(names('  KAI '), ['Kairon']);
  assert.deepEqual(names('short'), ['Aurelis Short']);
  assert.deepEqual(names('1h'), ['B48 Runner']);
  assert.deepEqual(names('squeeze'), ['Kairon']);
  assert.deepEqual(names('30m short'), ['Aurelis Short']); // every word must match
  assert.deepEqual(names('zzz'), []);
});

test('name-prefix hits rank above other hits', () => {
  assert.deepEqual(names('run'), ['B48 Runner']);
  assert.deepEqual(names('au'), ['Aurelis V2', 'Aurelis', 'Aurelis Short']); // all prefix: by return
  assert.deepEqual(names('v2'), ['Aurelis V2']);
});

test('state words filter by state', () => {
  assert.deepEqual(names('live'), ['Aurelis Short']);
  assert.deepEqual(names('exp'), ['Aurelis Short']);
  assert.equal(matchesAlgo(roster[0], 'live'), false);
});

test('highlight marks every hit and merges overlaps', () => {
  assert.deepEqual(highlightParts('Aurelis Short', 'au sh'), [
    { text: 'Au', hit: true }, { text: 'relis ', hit: false }, { text: 'Sh', hit: true }, { text: 'ort', hit: false }]);
  assert.deepEqual(highlightParts('Kairon', ''), [{ text: 'Kairon', hit: false }]);
  assert.deepEqual(highlightParts('aaa', 'aa'), [{ text: 'aaa', hit: true }]);
});
