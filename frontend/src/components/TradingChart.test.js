import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const source = fs.readFileSync(path.join(here, 'TradingChart.jsx'), 'utf8');

test('protected floor ticket never formats missing execution levels', () => {
  assert.match(source, /status === 'PROTECTED'/);
  assert.match(source, /Live execution levels are available to verified Pro users\./);
  assert.doesNotMatch(source, /direction \|\| 'LONG'/);
});

test('latest focus uses the first item in the newest-first timeline', () => {
  assert.match(source, /setFocusedTradeIndex\(0\)/);
  assert.doesNotMatch(source, /setFocusedTradeIndex\(timelineTrades\.length - 1\)/);
});

test('last-bar action focuses the newest timeline item', () => {
  assert.match(source, /const latestIdx = 0/);
  assert.doesNotMatch(source, /const latestIdx = timelineTrades\.length - 1/);
});

test('signal timeline uses lifecycle time instead of trade number for newest order', () => {
  assert.match(source, /sortTradesByLifecycle/);
  assert.match(source, /tradeLifecycleTimestamp/);
  assert.doesNotMatch(source, /const diff = \(a\.trade_no \|\| 0\) - \(b\.trade_no \|\| 0\)/);
});

test('MA25 and MA50 start hidden; every moving average is opt-in', () => {
  const block = source.match(/useState\(\{\s*ma8:[\s\S]*?volume: true\s*\}\)/)[0];
  for (const key of ['ma8', 'ma25', 'ma50', 'ma55', 'ma111']) {
    assert.match(block, new RegExp(`${key}: false`));
  }
});

test('candles are monochrome: white up, black down, black wicks on light theme', () => {
  const light = source.match(/light: \{[\s\S]*?\}/)[0];
  assert.match(light, /upColor: '#FFFFFF'/);
  assert.match(light, /downColor: '#111111'/);
  assert.match(light, /wickUpColor: '#111111'/);
  assert.match(light, /wickDownColor: '#111111'/);
  assert.match(source, /\.\.\.CANDLE_COLORS\[isDark \? 'dark' : 'light'\]/);
  assert.doesNotMatch(source, /upColor: isDark \? '#30D158'/);
});

test('last-price line is blue and volume bars follow the monochrome candles', () => {
  assert.match(source, /priceLineColor: PRICE_LINE_COLOR\[isDark \? 'dark' : 'light'\]/);
  assert.match(source, /PRICE_LINE_COLOR = \{ light: '#0071E3', dark: '#0A84FF' \}/);
  assert.equal((source.match(/color: volumeColor\(c, isDark\)/g) || []).length, 2);
  assert.doesNotMatch(source, /rgba\(48, 209, 88, 0\.25\)/);
  assert.doesNotMatch(source, /rgba\(229, 57, 53, 0\.3\)/);
});

test('a replaced dataset jumps to the latest candle instead of restoring an old logical range', () => {
  assert.match(source, /const datasetReplaced = prevCount < 20 \|\| Math\.abs\(candles\.length - prevCount\) > 5;/);
  assert.match(source, /if \(shouldResetViewportRef\.current \|\| !previousRange \|\| datasetReplaced\) \{\s*anchorToLatest\(chart\);/);
});

test('chart canvas follows its container height so the RSI pane is not clipped on phones', () => {
  assert.doesNotMatch(source, /height:\s*650,/);
  assert.match(source, /height: initialHeight/);
  assert.match(source, /setHeight\(rsiPaneHeight\(initialHeight\)\)/);
  assert.match(source, /rsiPaneRef\.current\.setHeight\(rsiPaneHeight\(entryHeight\)\)/);
});
