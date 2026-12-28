import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  EMA_PERIODS, KINDS, MAX_CONDITIONS, MAX_SAVED, PRESETS, TIMEFRAMES, applyConditions, breadth, conditionText, countFor,
  matches, parseSettings, rsiColumnTf, sameFilter, saveFilter, trendOf, versusBtc, withColumns,
} from './markets/ScreenerConditions.js';
import { emptyState, sameCoin, selectCoins } from './markets/ScreenerLogic.js';

const here = path.dirname(fileURLToPath(import.meta.url));
/** gaps: distance in % for EMA 25/50/111, the same on every timeframe unless `tf` overrides it. */
const coin = (base, gaps, { rsi = 50, ages = [9, 9, 9], tf = {}, ...o } = {}) => ({
  symbol: `${base}USDT`, base, price: 1, change: 0, volume: 1e6, rsi, change7: 0, change30: 0,
  tf: Object.fromEntries(TIMEFRAMES.map((t) => [t, t in tf ? tf[t] : [...gaps, ...ages, rsi]])), ...o,
});
const COINS = [
  coin('BTC', [1, 2, 3], { change7: 10, change30: -20 }),
  coin('UP', [2, 4, 8], { rsi: 65, change7: 21, ages: [0, 2, 3] }),
  coin('DOWN', [-2, -4, -8], { rsi: 25, change7: -12, ages: [1, null, 5] }),
  coin('MIX', [-1, 1, 2], { rsi: 38, tf: { '1w': null, '1d': [5, null, null, null, null, null, 71.5] } }),
  coin('NEW', [null, null, null], { rsi: null, ages: [null, null, null], change7: null, change30: null }),
];
const names = (match, ...conditions) => applyConditions(COINS, { match, conditions }).map((c) => c.base).join(' ');
const ema = (op, n = 50, tf = '4h', within = 3) => ({ kind: 'ema', op, ema: n, tf, within });
const rsi = (op, value, tf = '4h') => ({ kind: 'rsi', op, value, tf });

test('EMA above and below on every period and timeframe', () => {
  for (const n of EMA_PERIODS) {
    for (const tf of ['30m', '1h', '4h']) {
      assert.equal(names('all', ema('above', n, tf)), n === 25 ? 'BTC UP' : 'BTC UP MIX', `${n} ${tf}`);
      assert.equal(names('all', ema('below', n, tf)), n === 25 ? 'DOWN MIX' : 'DOWN');
    }
  }
  assert.equal(names('all', ema('above', 25, '1d')), 'BTC UP MIX');
  assert.equal(names('all', ema('above', 50, '1d')), 'BTC UP'); // MIX has no EMA 50 yet on 1D
  assert.equal(names('all', ema('above', 25, '1w')), 'BTC UP');
});

test('each condition has its own side, joined by all or any', () => {
  const mixed = [ema('below', 25), ema('above', 50)];
  assert.equal(names('all', ...mixed), 'MIX');
  assert.equal(names('any', ...mixed), 'BTC UP DOWN MIX');
  assert.equal(names('any', ema('below', 111), rsi('above', 60)), 'UP DOWN');
  assert.equal(names('all', ema('below', 111), rsi('above', 60)), '');
  assert.equal(names('all'), 'BTC UP DOWN MIX NEW');
});

test('RSI compares with the typed value on the chosen timeframe', () => {
  assert.equal(names('all', rsi('below', 38)), 'DOWN'); // 38 is not below 38
  assert.equal(names('all', rsi('below', 38.5)), 'DOWN MIX');
  assert.equal(names('all', rsi('above', 50)), 'UP');
  assert.equal(names('all', rsi('above', 71, '1d')), 'MIX');
  assert.equal(names('all', rsi('above', 0)), 'BTC UP DOWN MIX');
});

test('an empty value is ignored, never treated as zero', () => {
  assert.equal(names('all', rsi('above', '')), 'BTC UP DOWN MIX NEW');
  assert.equal(names('all', rsi('above', ''), ema('below', 50)), 'DOWN');
  assert.equal(names('any', rsi('above', ''), ema('below', 50)), 'DOWN');
  assert.deepEqual(countFor(rsi('above', ''), COINS), { pass: 0, unknown: 0 });
});

test('a cross needs the right side and a recent change', () => {
  assert.equal(names('all', ema('crossUp', 25, '4h', 1)), 'UP');
  assert.equal(names('all', ema('crossUp', 50, '4h', 1)), '');
  assert.equal(names('all', ema('crossUp', 50, '4h', 3)), 'UP');
  assert.equal(names('all', ema('crossUp', 111, '4h', 3)), '');
  assert.equal(names('all', ema('crossDown', 25, '4h', 3)), 'DOWN');
  assert.equal(names('all', ema('crossDown', 50, '4h', 20)), ''); // never seen crossing
});

test('EMA order and return against BTC', () => {
  assert.equal(names('all', { kind: 'stack', op: 'up', tf: '4h' }), 'BTC UP MIX');
  assert.equal(names('all', { kind: 'stack', op: 'down', tf: '4h' }), 'DOWN');
  assert.ok(Math.abs(versusBtc(COINS[1], COINS[0], 7) - 10) < 1e-9);
  assert.equal(names('all', { kind: 'btc', op: 'above', value: 5, days: 7 }), 'UP');
  assert.equal(names('all', { kind: 'btc', op: 'below', value: -5, days: 7 }), 'DOWN MIX');
  assert.equal(versusBtc(COINS[4], COINS[0], 7), null);
  assert.equal(versusBtc(COINS[1], null, 7), null);
});

test('counts separate "does not match" from "no data"', () => {
  assert.deepEqual(countFor(ema('above', 50, '1d'), COINS), { pass: 2, unknown: 2 });
  assert.equal(matches(COINS[4], { match: 'any', conditions: [ema('above'), ema('below')] }), false);
});

test('breadth ignores coins without data and tokenized stocks', () => {
  const rows = breadth([...COINS, coin('NVDAB', [9, 9, 9], { stock: true })], 50);
  assert.deepEqual(rows[2], { tf: '4h', above: 3, total: 4, pct: 75 });
  assert.deepEqual(rows[3], { tf: '1d', above: 2, total: 3, pct: 67 });
  assert.equal(breadth([COINS[4]], 50)[0].pct, null);
});

test('columns: trend, RSI timeframe and return vs BTC', () => {
  assert.deepEqual(trendOf(COINS[3], 25), [-1, -1, -1, 1, 0]);
  const rows = withColumns(COINS, { ema: 25, rsiTf: '1d' });
  assert.deepEqual(rows.map((c) => c.trendScore), [5, 5, -5, -2, null]);
  assert.equal(rows[3].rsiShown, 71.5);
  assert.equal(rows[0].btc7, 0);
  assert.equal(sameCoin(rows[1], { ...rows[1], trend: '1,1,1,1,-1' }), false);
  assert.equal(rsiColumnTf([ema('above'), rsi('below', '', '1h'), rsi('below', 30, '1d')]), '1d');
  assert.equal(rsiColumnTf([]), '4h');
  const byRsi = selectCoins(rows, { filter: 'all', favorites: new Set(), query: '', sort: { key: 'rsi', dir: 'desc' } });
  assert.equal(byRsi[0].base, 'MIX');
});

test('conditions work together with the tabs and the search', () => {
  const screen = { match: 'all', conditions: [ema('above', 50)] };
  const rows = selectCoins(COINS, { filter: 'favorites', favorites: new Set(['UPUSDT', 'DOWNUSDT']), query: '', sort: null, screen });
  assert.deepEqual(rows.map((c) => c.base), ['UP']);
  assert.match(emptyState({ filter: 'all', query: '', screen: { match: 'all', conditions: [1, 2] } }).text, /Any/);
  assert.equal(emptyState({ filter: 'all', query: 'x', screen }).action, 'conditions');
  assert.match(emptyState({ filter: 'all', query: '', screen, loading: true }).text, /loading/);
  assert.equal(emptyState({ filter: 'favorites', query: '', screen: { match: 'all', conditions: [] } }).title, 'No favorites yet');
});

test('settings survive a round trip and bad storage is cleaned', () => {
  const s = { match: 'any', conditions: [ema('crossUp', 111, '1w', 5), rsi('above', 62.5, '30m'), rsi('below', '')], ema: 111, hideStocks: true, saved: [{ name: 'A', match: 'all', conditions: [rsi('below', 30)] }] };
  assert.deepEqual(parseSettings(JSON.stringify(s)), s);
  const empty = { match: 'all', conditions: [], ema: 50, hideStocks: false, saved: [] };
  for (const raw of [null, '', '{', '5', '[]', '{"conditions":3,"saved":{}}']) assert.deepEqual(parseSettings(raw), empty);
  const bad = parseSettings(JSON.stringify({ conditions: [{ kind: 'constructor' }, null, { kind: 'ema', ema: 7, tf: '5m', op: 'x' }, { kind: 'rsi', value: 900 }, { kind: 'rsi', value: 'abc' }], saved: [{ name: ' ', conditions: [rsi('above', 1)] }, { name: 'a', conditions: [] }] }));
  assert.deepEqual(bad.conditions, [ema('above', 50, '4h', 3), rsi('below', 100), rsi('below', '')]);
  assert.deepEqual(bad.saved, []);
  assert.equal(parseSettings(JSON.stringify({ conditions: Array(50).fill(ema('above')) })).conditions.length, MAX_CONDITIONS);
});

test('saving replaces a filter with the same name and keeps a limit', () => {
  const f = { match: 'all', conditions: [ema('above')] };
  const one = saveFilter([], '  My   filter ', f);
  assert.equal(one[0].name, 'My filter');
  assert.equal(saveFilter(one, 'MY FILTER', f).length, 1);
  assert.equal(saveFilter(one, '  ', f), one);
  let many = [];
  for (let i = 0; i < MAX_SAVED + 5; i += 1) many = saveFilter(many, `f${i}`, f);
  assert.equal(many.length, MAX_SAVED);
  assert.ok(sameFilter({ match: 'any', conditions: [ema('above')] }, f)); // with one condition both mean the same
  assert.ok(!sameFilter({ match: 'any', conditions: [ema('above'), rsi('below', 30)] }, { match: 'all', conditions: [ema('above'), rsi('below', 30)] }));
});

test('presets and new conditions are valid and described in plain English', () => {
  for (const f of PRESETS) assert.deepEqual(parseSettings(JSON.stringify(f)).conditions, f.conditions, f.name);
  for (const k of Object.values(KINDS)) assert.deepEqual(k.clean(k.make()), k.make());
  assert.equal(conditionText(ema('above', 111, '1w')), 'Price above EMA 111 on 1W');
  assert.equal(conditionText(ema('crossDown', 25, '30m', 1)), 'Crossed below EMA 25 on 30M within 1 candle');
  assert.equal(conditionText(rsi('below', 35.5, '1h')), 'RSI 14 below 35.5 on 1H');
});

test('the page asks for signals and shows the builder', () => {
  const read = (f) => fs.readFileSync(path.join(here, 'markets', f), 'utf8');
  const dash = read('ScreenerDashboard.jsx');
  assert.match(dash, /useMarketCoins\(\{ signals: true \}\)/);
  for (const c of ['FilterBuilder', 'ActiveConditions', 'ScreenerBreadth']) assert.match(dash, new RegExp(`<${c}\\b`));
  assert.doesNotMatch(read('MarketsDashboard.jsx'), /signals: true/);
});
