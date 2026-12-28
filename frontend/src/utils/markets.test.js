import test from 'node:test';
import assert from 'node:assert/strict';
import {
  DEFAULT_FAVORITES, FILTERS, MARKET_TIMEFRAMES, changeClass, filterCoins, fmtChange, fmtMarketPrice, fmtVolume,
  mergeCandles, parseFavorites, parseKlineMessage, searchCoins, sortCoins, sparkPoints,
} from './markets.js';

const coin = (base, o = {}) => ({ symbol: `${base}USDT`, base, change: 0, volume: 1, rsi: null, ...o });
const names = (rows) => rows.map((c) => c.base).join(' ');

test('timeframes are unique Binance intervals', () => {
  assert.deepEqual(MARKET_TIMEFRAMES.map((t) => t.id), ['30m', '1h', '4h', '1d', '1w']);
});

test('fmtMarketPrice uses the decimals of the pair', () => {
  assert.equal(fmtMarketPrice(48324.88, 2), '$48,324.88');
  assert.equal(fmtMarketPrice(0.00000378, 8), '$0.00000378');
  assert.equal(fmtMarketPrice(836, 1), '$836.0');
  assert.equal(fmtMarketPrice(12, 0), '$12');
  assert.equal(fmtMarketPrice(1.5), '$1.50');
  assert.equal(fmtMarketPrice(0, 2), '$0.00');
  assert.equal(fmtMarketPrice(1, -3), '$1');
  assert.equal(fmtMarketPrice(1, 40), '$1.000000000000');
  for (const v of [null, undefined, NaN, Infinity, '5']) assert.equal(fmtMarketPrice(v), '—');
});

test('fmtChange and changeClass agree on the rounded sign', () => {
  assert.equal(fmtChange(1.2), '+1.20%');
  assert.equal(fmtChange(-3.1), '−3.10%');
  for (const v of [0, -0, 0.004, -0.001]) {
    assert.equal(fmtChange(v), '0.00%');
    assert.equal(changeClass(v), 'text-apple-muted');
  }
  assert.equal(fmtChange(1234.5), '+1234.50%');
  assert.equal(changeClass(0.01), 'text-apple-green');
  assert.equal(changeClass(-0.01), 'text-apple-red');
  for (const v of [null, undefined, NaN]) {
    assert.equal(fmtChange(v), '—');
    assert.equal(changeClass(v), 'text-apple-dim');
  }
});

test('fmtVolume never shows 1000 of a smaller unit', () => {
  const cases = [
    [0, '$0'], [930.4, '$930'], [999, '$999'], [1000, '$1.0K'], [85100, '$85.1K'], [999_949, '$999.9K'], [999_950, '$1.0M'],
    [914.9e6, '$914.9M'], [999.94e6, '$999.9M'], [999.995e6, '$1.00B'], [1.24e9, '$1.24B'], [2.5e12, '$2500.00B'],
  ];
  for (const [v, s] of cases) assert.equal(fmtVolume(v), s);
  assert.equal(fmtVolume(null), '—');
  assert.equal(fmtVolume(NaN), '—');
  for (const v of [999.6, 999.96e6]) assert.doesNotMatch(fmtVolume(v), /1000/, `volume ${v}`);
});

test('searchCoins matches base, symbol and pair, best match first', () => {
  const list = [coin('ISOL'), coin('SOLV'), coin('SOL'), coin('BTC')];
  assert.equal(names(searchCoins(list, 'sol')), 'SOL SOLV ISOL');
  assert.equal(names(searchCoins(list, ' sol/usdt ')), 'SOL ISOL');
  assert.equal(names(searchCoins(list, 'SOLUSDT')), 'SOL ISOL');
  assert.equal(names(searchCoins(list, 'usdt')), 'ISOL SOLV SOL BTC');
  assert.equal(names(searchCoins(list, 'zzz')), '');
  for (const q of ['', '  ', null, undefined, '/']) assert.equal(searchCoins(list, q), list);
});

test('filterCoins: rows, order and limits of every filter', () => {
  const list = [
    coin('A', { volume: 1, change: 5, rsi: 30 }), coin('B', { volume: 3, change: -5, rsi: 70 }), coin('C', { volume: 2, change: 9, rsi: 12 }),
    coin('D', { volume: null, change: null, rsi: null }), coin('E', { volume: 5, change: -1, rsi: 88 }), coin('F', { volume: 4, change: 0, rsi: 50 }),
  ];
  const before = names(list);
  const run = (f, fav) => names(filterCoins(list, f, fav));
  assert.equal(run('all'), 'E F B C A D');
  assert.equal(run('unknown'), 'E F B C A D');
  assert.equal(run('favorites', new Set(['AUSDT', 'BUSDT', 'XUSDT'])), 'B A');
  assert.equal(run('favorites'), '');
  assert.equal(run('gainers'), 'C A');
  assert.equal(run('losers'), 'B E');
  assert.equal(run('oversold'), 'C A');
  assert.equal(run('overbought'), 'E B');
  assert.equal(names(list), before, 'input is not changed');
  for (const f of FILTERS) assert.deepEqual(filterCoins([], f), []);
});

test('filterCoins stays stable when several coins have no volume', () => {
  const list = [coin('A', { volume: null }), coin('B', { volume: null }), coin('C', { volume: 2 }), coin('D', { volume: null })];
  assert.equal(names(filterCoins(list, 'all')), 'C A B D');
});

test('sortCoins sorts both ways and keeps missing values last', () => {
  const list = [coin('B', { rsi: 40 }), coin('A', { rsi: null }), coin('C', { rsi: 20 }), coin('D', { rsi: NaN })];
  assert.equal(names(sortCoins(list, 'rsi', 'asc')), 'C B A D');
  assert.equal(names(sortCoins(list, 'rsi')), 'B C A D');
  assert.equal(names(sortCoins(list, 'base', 'asc')), 'A B C D');
  assert.equal(names(sortCoins(list, 'base', 'desc')), 'D C B A');
  assert.equal(names(sortCoins(list, 'volume', 'desc')), 'B A C D', 'ties keep their order');
  assert.equal(names(list), 'B A C D', 'input is not changed');
});

test('parseFavorites keeps valid symbols, an empty choice, and defaults on bad data', () => {
  assert.deepEqual([...parseFavorites('["BTCUSDT","1INCHUSDT","BTCUSDT"]')], ['BTCUSDT', '1INCHUSDT']);
  assert.equal(parseFavorites('[]').size, 0);
  assert.deepEqual([...parseFavorites('["btc","<b>",5,null,"OKUSDT"]')], ['OKUSDT']);
  for (const raw of [null, undefined, '', '{', '{}', '5', 'null']) assert.deepEqual([...parseFavorites(raw)], DEFAULT_FAVORITES);
  assert.notEqual(parseFavorites(null), parseFavorites(null));
});

test('sparkPoints scales into the box', () => {
  assert.equal(sparkPoints([1, 3, 2], 100, 24), '0.0,22.0 50.0,2.0 100.0,12.0');
  assert.equal(sparkPoints([5, 5], 10, 20), '0.0,10.0 10.0,10.0');
  assert.equal(sparkPoints([1, null, NaN, 2], 10, 10, 0), '0.0,10.0 10.0,0.0');
  for (const v of [null, undefined, [], [1], [1, null]]) assert.equal(sparkPoints(v, 10, 10), null);
});

test('mergeCandles replaces, extends and sorts', () => {
  const cur = [{ time: 1, close: 1 }, { time: 2, close: 2 }];
  assert.deepEqual(mergeCandles(cur, [{ time: 3, close: 3 }, { time: 2, close: 9 }]).map((c) => [c.time, c.close]), [[1, 1], [2, 9], [3, 3]]);
  assert.deepEqual(mergeCandles(cur, [{ time: 0, close: 0 }]).map((c) => c.time), [0, 1, 2]);
  assert.equal(mergeCandles(cur, []), cur);
  assert.equal(mergeCandles(cur, null), cur);
  assert.deepEqual(cur.map((c) => c.close), [1, 2]);
  assert.deepEqual(mergeCandles([], [{ time: 1 }]), [{ time: 1 }]);
});

test('parseKlineMessage reads Binance klines and rejects everything else', () => {
  const k = { t: 1700000000000, s: 'BTCUSDT', i: '1h', o: '1.5', h: '2', l: '1', c: '1.8', v: '10' };
  const want = { symbol: 'BTCUSDT', interval: '1h', candle: { time: 1700000000, open: 1.5, high: 2, low: 1, close: 1.8, volume: 10 } };
  assert.deepEqual(parseKlineMessage(JSON.stringify({ e: 'kline', k })), want);
  assert.deepEqual(parseKlineMessage({ k }), want);
  for (const bad of ['', '{', '{}', 'null', null, undefined, '{"result":null,"id":1}', { k: { ...k, c: 'x' } }, { k: { ...k, t: undefined } }]) assert.equal(parseKlineMessage(bad), null);
});
