import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { FILTERS } from '../utils/markets.js';
import {
  NATURAL_SORT, PAGE_SIZE, SORT_OPTIONS, activeSort, agoLabel, defaultDir, emptyState, isRsiPending, keepOrder,
  nextSort, pickHighlights, rsiZone, sameCoin, selectCoins,
} from './markets/ScreenerLogic.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const read = (f) => fs.readFileSync(path.join(here, 'markets', f), 'utf8');
const coin = (base, o = {}) => ({ symbol: `${base}USDT`, base, price: 1, change: 0, high: 1, low: 1, volume: 5e6, decimals: 2, rsi: 50, spark: [1, 2], ...o });
const names = (rows) => rows.map((c) => c.base).join(' ');
const LIST = [
  coin('BTC', { volume: 9e8, change: -2, rsi: 45, price: 48000 }),
  coin('SOL', { volume: 1e8, change: 4, rsi: 72, price: 59 }),
  coin('SOLV', { volume: 2e6, change: 9, rsi: 28, price: 0.1 }),
  coin('ISOL', { volume: 3e8, change: -7, rsi: null, price: 3 }),
  coin('DUST', { volume: 1e3, change: 300, rsi: 4, price: 0.001 }),
];
const view = (o = {}) => names(selectCoins(LIST, { filter: 'all', favorites: new Set(['SOLUSDT', 'GONEUSDT']), query: '', sort: null, ...o }));

test('each filter shows its rows in its natural order', () => {
  assert.equal(view(), 'BTC ISOL SOL SOLV DUST');
  assert.equal(view({ filter: 'favorites' }), 'SOL');
  assert.equal(view({ filter: 'gainers' }), 'DUST SOLV SOL');
  assert.equal(view({ filter: 'losers' }), 'ISOL BTC');
  assert.equal(view({ filter: 'oversold' }), 'DUST SOLV');
  assert.equal(view({ filter: 'overbought' }), 'SOL');
});

test('the declared natural sort matches what each filter really returns', () => {
  assert.deepEqual(Object.keys(NATURAL_SORT), FILTERS);
  for (const filter of FILTERS) assert.equal(view({ filter, sort: NATURAL_SORT[filter] }), view({ filter }), filter);
});

test('a search ranks by match until a column is chosen', () => {
  assert.equal(view({ query: 'sol' }), 'SOL SOLV ISOL');
  assert.equal(activeSort(null, 'all', 'sol'), null);
  assert.equal(view({ query: 'sol', sort: { key: 'volume', dir: 'desc' } }), 'ISOL SOL SOLV');
  assert.equal(view({ query: 'sol', filter: 'losers' }), 'ISOL');
  assert.equal(view({ query: 'zzz' }), '');
  assert.deepEqual(activeSort(null, 'losers', '  '), { key: 'change', dir: 'asc' });
  assert.deepEqual(activeSort({ key: 'rsi', dir: 'asc' }, 'all', 'sol'), { key: 'rsi', dir: 'asc' });
});

test('column sort: missing RSI stays last in both directions', () => {
  assert.equal(view({ sort: { key: 'rsi', dir: 'asc' } }), 'DUST SOLV BTC SOL ISOL');
  assert.equal(view({ sort: { key: 'rsi', dir: 'desc' } }), 'SOL BTC SOLV DUST ISOL');
  assert.equal(view({ sort: { key: 'base', dir: 'asc' } }), 'BTC DUST ISOL SOL SOLV');
});

test('header clicks flip the active column and start others in their default direction', () => {
  assert.deepEqual(nextSort({ key: 'volume', dir: 'desc' }, 'volume'), { key: 'volume', dir: 'asc' });
  assert.deepEqual(nextSort({ key: 'volume', dir: 'asc' }, 'volume'), { key: 'volume', dir: 'desc' });
  assert.deepEqual(nextSort({ key: 'volume', dir: 'asc' }, 'price'), { key: 'price', dir: 'desc' });
  assert.deepEqual(nextSort(null, 'base'), { key: 'base', dir: 'asc' });
  for (const o of SORT_OPTIONS) assert.match(defaultDir(o.key), /^(asc|desc)$/);
});

test('cards ignore coins under $1M volume', () => {
  const h = pickHighlights(LIST);
  assert.deepEqual([h.gainer.base, h.loser.base, h.traded.base, h.rsi.base], ['SOLV', 'ISOL', 'BTC', 'SOLV']);
});

test('cards fall back to thin coins, and to null when nothing qualifies', () => {
  const thin = pickHighlights([coin('A', { volume: 10, change: 3, rsi: 20 }), coin('B', { volume: 20, change: -3 })]);
  assert.deepEqual([thin.gainer.base, thin.loser.base, thin.traded.base, thin.rsi.base], ['A', 'B', 'B', 'A']);
  assert.deepEqual(pickHighlights([]), { gainer: null, loser: null, traded: null, rsi: null });
  const flat = pickHighlights([coin('A', { rsi: null })]);
  assert.deepEqual([flat.gainer, flat.loser, flat.rsi, flat.traded.base], [null, null, null, 'A']);
  assert.equal(pickHighlights([coin('A', { rsi: 0 })]).rsi.base, 'A');
});

test('keepOrder keeps the order, takes fresh values and drops missing coins', () => {
  const rows = keepOrder(['SOLUSDT', 'GONEUSDT', 'BTCUSDT'], LIST);
  assert.equal(names(rows), 'SOL BTC');
  assert.equal(rows[0], LIST[1]);
  assert.deepEqual(keepOrder([], LIST), []);
});

test('sameCoin detects every visible change', () => {
  const a = coin('A');
  assert.ok(sameCoin(a, { ...a, spark: [1, 2] }));
  for (const f of ['price', 'change', 'high', 'low', 'volume', 'decimals', 'rsi']) assert.equal(sameCoin(a, { ...a, [f]: 7.5 }), false, f);
  assert.equal(sameCoin(a, { ...a, spark: [1, 3] }), false);
  assert.equal(sameCoin(a, { ...a, spark: [1, 2, 3] }), false);
  assert.equal(sameCoin(a, { ...a, spark: null }), false);
  assert.ok(sameCoin({ ...a, spark: null }, { ...a, spark: null }));
});

test('RSI state: pending until the first run, zones include the limits', () => {
  assert.equal(isRsiPending({ rsi_as_of: null, coins: LIST }), true);
  assert.equal(isRsiPending({ rsi_as_of: 1, coins: [coin('A', { rsi: null })] }), true);
  assert.equal(isRsiPending({ rsi_as_of: 1, coins: LIST }), false);
  assert.deepEqual([30, 30.1, 69.9, 70, null].map(rsiZone), ['Oversold', null, null, 'Overbought', null]);
});

test('every empty list explains itself', () => {
  const title = (o) => emptyState({ filter: 'all', query: '', rsiPending: false, ...o }).title;
  assert.match(title({ query: ' abc ' }), /No coin matches “abc”/);
  assert.equal(emptyState({ filter: 'all', query: 'x' }).action, 'clear');
  assert.equal(emptyState({ filter: 'gainers', query: 'x' }).action, 'all');
  assert.equal(title({ filter: 'favorites' }), 'No favorites yet');
  assert.equal(title({ filter: 'oversold' }), 'No oversold coins right now');
  assert.equal(title({ filter: 'overbought' }), 'No overbought coins right now');
  assert.equal(title({ filter: 'oversold', rsiPending: true }), 'RSI is still being calculated');
  assert.equal(new Set(FILTERS.map((filter) => title({ filter }))).size, FILTERS.length);
});

test('agoLabel', () => {
  const now = 1_800_000_000;
  const ago = (s) => agoLabel(now - s, now * 1000);
  assert.deepEqual([ago(-5), ago(59), ago(60), ago(3599), ago(3600), ago(7300)], ['just now', 'just now', '1 min ago', '59 min ago', '1 h ago', '2 h ago']);
  assert.equal(agoLabel(null), null);
  assert.equal(agoLabel(undefined), null);
});

test('the page wires cards, table, phone list, states and accessible sorting', () => {
  const dash = read('ScreenerDashboard.jsx');
  for (const c of ['ScreenerCards', 'ScreenerTable', 'ScreenerList', 'PhoneSort', 'Skeleton', 'ErrorState', 'DelayBanner', 'LiveBadge', 'FilterTabs', 'SearchBox']) {
    assert.match(dash, new RegExp(`<${c}\\b`), c);
  }
  assert.match(dash, /export default function ScreenerDashboard\(\{ onOpenCoin \}\)/);
  assert.match(dash, /motion-reduce:animate-none/);
  const rows = read('ScreenerRows.jsx');
  assert.match(rows, /aria-sort=/);
  assert.equal(rows.match(/= memo\(/g).length, 2);
  assert.equal(PAGE_SIZE, 50);
});
