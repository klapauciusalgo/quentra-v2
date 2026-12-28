import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { dayChange } from './dayChange.js';

const DAY = 86_400_000;
const D = 20_815;
const noon = D * DAY + DAY / 2;

test('change today is measured from the start of the UTC day', () => {
  assert.equal(dayChange(null, noon), null);
  assert.equal(dayChange({ symbol: 'BTCUSDT', price: 100, change_24h_pct: -2.8 }, noon), null); // never a 24h figure instead
  assert.equal(dayChange({ symbol: 'BTCUSDT', price: 110, day: D, day_open: 100 }, noon).toFixed(6), '10.000000');
  // a direct exchange feed has no reference price: today's is remembered, per coin
  assert.equal(dayChange({ symbol: 'BTCUSDT', price: 95 }, noon).toFixed(6), '-5.000000');
  assert.equal(dayChange({ symbol: 'ETHUSDT', price: 95 }, noon), null);
  assert.equal(dayChange({ symbol: 'BTCUSDT', price: 95, day: D, day_open: null }, noon).toFixed(6), '-5.000000');
});

test('at 00:00 UTC yesterday\'s price is dropped, and a late tick does not bring it back', () => {
  const next = (D + 1) * DAY;
  assert.equal(dayChange({ symbol: 'BTCUSDT', price: 95 }, next), null);
  assert.equal(dayChange({ symbol: 'BTCUSDT', price: 95, day: D + 1, day_open: 95 }, next), 0);
  assert.equal(dayChange({ symbol: 'BTCUSDT', price: 95, day: D, day_open: 100 }, next), 0);
  assert.equal(dayChange({ symbol: 'BTCUSDT', price: 0, day: D + 1, day_open: 95 }, next), null);
});

test('header, chart and landing page show the same figure', () => {
  for (const f of ['Header', 'TradingChart', 'LandingPage']) {
    const src = fs.readFileSync(new URL(`../components/${f}.jsx`, import.meta.url), 'utf8');
    assert.match(src, /dayChange\((ticker|liveTicker)\)/);
    assert.doesNotMatch(src, /change_24h_pct/);
  }
});
