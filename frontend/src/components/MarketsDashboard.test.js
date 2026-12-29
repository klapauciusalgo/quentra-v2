import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { guessDecimals, movingAverage, withLivePrice, candleChange, fmtPriceDiff } from '../utils/markets.js';
import { parseAppLink } from '../utils/pwa.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const read = (...p) => fs.readFileSync(path.join(here, ...p), 'utf8');
const app = read('..', 'App.jsx');
const dash = read('markets', 'MarketsDashboard.jsx');
const hook = read('markets', 'useMarketCandles.js');
const chart = read('markets', 'MarketChart.jsx');

test('App shows Markets and Screener right after Portfolio, each on its own', () => {
  const at = ['portfolio', 'markets', 'screener'].map((v) => app.indexOf(`setActiveView('${v}');\n              }}`));
  assert.ok(at[0] > 0 && at[0] < at[1] && at[1] < at[2]);
  assert.match(app, /activeView === 'markets' && \(\s*<section>\s*<MarketsDashboard symbol=\{marketSymbol\}/);
  assert.match(app, /activeView === 'screener' && \(\s*<section>\s*<ScreenerDashboard onOpenCoin=\{openMarket\}/);
  assert.doesNotMatch(app, /activeView === 'all' \|\| activeView === '(markets|screener)'/);
  assert.equal(parseAppLink('/app?view=markets').view, 'markets');
  assert.equal(parseAppLink('/app?view=screener').view, 'screener');
});

test('the BTC/ETH engine chart and the coin charts keep separate data sources', () => {
  assert.match(hook, /\/api\/markets\/klines\?/);
  assert.doesNotMatch(hook, /\/api\/klines/);
  assert.match(read('TradingChart.jsx'), /\/api\/klines\?symbol=/);
  assert.match(hook, /body\.symbol !== symbol \|\| body\.interval !== interval/);
});

test('coin charts share the look of the Execution Chart', () => {
  assert.match(chart, /import \{ CANDLE_COLORS, PRICE_LINE_COLOR, calculateRsiData, volumeColor \} from '\.\.\/TradingChart'/);
  assert.match(chart, /formatUtcPlus7Tick/);
});

test('coin picker, states and controls are there', () => {
  assert.match(read('markets', 'parts.jsx'), /showModal\(\)/);
  assert.match(dash, /Try again/);
  assert.match(dash, /No favorites yet/);
  assert.match(dash, /aria-pressed=\{interval === t\.id\}/);
});

test('moving average: aligned to the candle that completes the window', () => {
  const c = [1, 2, 3, 4, 5].map((close, i) => ({ time: i, close }));
  assert.deepEqual(movingAverage(c, 3), [{ time: 2, value: 2 }, { time: 3, value: 3 }, { time: 4, value: 4 }]);
  assert.deepEqual(movingAverage(c, 6), []);
  assert.deepEqual(movingAverage([], 3), []);
});

test('live price moves today\'s change, high and low along', () => {
  const coin = { symbol: 'XUSDT', price: 110, change: 10, high: 112, low: 95, volume: 5 };
  const up = withLivePrice(coin, 120);
  assert.equal(up.price, 120);
  assert.equal(up.change.toFixed(6), '20.000000');
  assert.equal(up.high, 120);
  assert.equal(withLivePrice(coin, 90).low, 90);
  assert.equal(withLivePrice(coin, undefined), coin);
  assert.equal(withLivePrice(coin, 0), coin);
  assert.equal(withLivePrice(null, 5), null);
  assert.equal(withLivePrice({ ...coin, change: null }, 120).change, null);
  assert.equal(withLivePrice({ ...coin, change: -100 }, 120).change, -100);
});

test('decimals for a price without a known tick size', () => {
  assert.equal(guessDecimals(48_000), 2);
  assert.equal(guessDecimals(59.07), 2);
  assert.equal(guessDecimals(2.119), 3);
  assert.equal(guessDecimals(0.1219), 4);
  assert.equal(guessDecimals(0.00000378), 8);
  assert.equal(guessDecimals(null), 2);
});

test('candle change is measured against the close before it, not its own open', () => {
  const c = [{ open: 90, close: 100 }, { open: 120, close: 110 }, { open: 100, close: 99 }, { open: 99, close: 99 }];
  assert.equal(candleChange(c, 0), null);
  assert.equal(candleChange(c, 1).pct.toFixed(6), '10.000000'); // a falling candle can still close higher
  assert.equal(candleChange(c, 1).diff, 10);
  assert.equal(candleChange(c, 2).pct.toFixed(6), '-10.000000');
  assert.deepEqual(candleChange(c, 3), { pct: 0, diff: 0 });
  assert.equal(candleChange([], 0), null);
  assert.equal(candleChange(c, 9), null);
});

test('price difference keeps the decimals of the pair', () => {
  assert.equal(fmtPriceDiff(203.1), '+$203.10');
  assert.equal(fmtPriceDiff(-1203.456), '−$1,203.46');
  assert.equal(fmtPriceDiff(-0.00000012, 8), '−$0.00000012');
  assert.equal(fmtPriceDiff(0), '$0.00');
  assert.equal(fmtPriceDiff(-0.001), '$0.00');
  assert.equal(fmtPriceDiff(null), '—');
});
