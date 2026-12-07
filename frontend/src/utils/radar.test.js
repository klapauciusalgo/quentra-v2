import test from 'node:test';
import assert from 'node:assert/strict';
import {
  groupEntries, needsText, distanceText, proximityFill, countdown, shouldNotify,
  passesSensitivity, loadRadarSettings, saveRadarSettings, DEFAULT_RADAR_SETTINGS, radarNotification,
} from './radar.js';

const row = (id, tf, extra = {}) => ({
  strategy_id: id, strategy_name: id.toUpperCase(), timeframe: tf, direction: 'LONG', side: 'BUY',
  kind: 'breakout', level: 61500, distance_pct: 3.0, distance_atr: 1.7, state: 'blocked',
  next_check: '2026-12-03T04:00:00Z',
  conditions: [{ code: 'regime', label: '4H close above SMA111', ok: false }, { code: 'confluence', label: 'c', ok: true }],
  ...extra,
});

test('algos waiting on the same level collapse into one row', () => {
  const groups = groupEntries([row('a', '30m', { distance_atr: 5.9 }), row('o', '4h'), row('v', '4h')], 'BTCUSDT');
  assert.equal(groups.length, 1);
  assert.deepEqual(groups[0].algos.map((a) => a.id), ['a', 'o', 'v']);
  assert.deepEqual(groups[0].timeframes, ['30m', '4h']);
  assert.equal(groups[0].distance_atr, 1.7);
  assert.deepEqual(groups[0].blockers.map((b) => b.code), ['regime']);
  assert.equal(needsText(groups[0]), 'Needs 30M / 4H close ≥ $61,500');
});

test('armed rows sort before blocked rows, then by distance', () => {
  const groups = groupEntries([
    row('far', '30m', { level: 1, state: 'armed', distance_atr: 1.9 }),
    row('near', '30m', { level: 2, state: 'armed', distance_atr: 0.3 }),
    row('blk', '30m', { level: 3, state: 'blocked', distance_atr: 0.1 }),
  ], 'BTCUSDT');
  assert.deepEqual(groups.map((g) => g.algos[0].id), ['near', 'far', 'blk']);
});

test('wording, distance, fill and countdown', () => {
  assert.equal(needsText({ timeframes: ['30m'], level: 1650, direction: 'SHORT', kind: 'breakdown' }), 'Needs 30M close ≤ $1,650');
  assert.equal(needsText({ timeframes: ['30m'], level: 1, kind: 'ma_squeeze', band: [100, 100.8], direction: 'LONG' }), 'Needs 30M close between $100 and $100.8');
  assert.equal(distanceText(-1.07, 1.77), '1.07% away · 1.8× ATR');
  assert.equal(proximityFill(0), 1);
  assert.equal(proximityFill(3.5), 0);
  const now = Date.parse('2026-12-03T02:48:00Z');
  assert.equal(countdown('2026-12-03T04:00:00Z', now), '1h 12m');
  assert.equal(countdown('2026-12-03T03:00:00Z', now), '12m');
});

test('notifications respect sensitivity and the watch list', () => {
  const ev = { type: 'RADAR_EVENT', event: 'ARMED', tier: 'early', algos: [{ id: 'a', name: 'Aurelis' }], asset: 'BTCUSDT', level: 61500, distance_pct: 1.2, needs: '4H close above' };
  assert.equal(shouldNotify(ev, { ...DEFAULT_RADAR_SETTINGS, sensitivity: 'normal' }), false);
  assert.equal(shouldNotify(ev, { ...DEFAULT_RADAR_SETTINGS, sensitivity: 'early' }), true);
  assert.equal(shouldNotify({ ...ev, tier: 'tight' }, { ...DEFAULT_RADAR_SETTINGS, watch: ['x'] }), false);
  assert.equal(shouldNotify({ ...ev, tier: 'tight' }, { ...DEFAULT_RADAR_SETTINGS, watch: ['a'] }), true);
  assert.equal(passesSensitivity('normal', 'tight'), false);
  assert.match(radarNotification(ev).title, /NEAR ENTRY · Aurelis/);
});

test('settings persist and fall back to defaults', () => {
  const store = new Map();
  const storage = { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, v) };
  assert.deepEqual(loadRadarSettings(storage), DEFAULT_RADAR_SETTINGS);
  saveRadarSettings({ ...DEFAULT_RADAR_SETTINGS, sensitivity: 'tight' }, storage);
  assert.equal(loadRadarSettings(storage).sensitivity, 'tight');
});
