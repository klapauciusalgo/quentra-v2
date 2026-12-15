import test from 'node:test';
import assert from 'node:assert/strict';
import {
  normalizeState, stateMeta, conditionProgress, gapLabel, readiness, daysBetween, fmtDate, fmtDaysAgo,
  fmtValue, fmtMultiple, fmtSigned, leadLabel, plainReading, filterRange, nearestIndex, runs, holdWindows,
  extent, logTicks, linearTicks, yearTicks, episodeRows, verdictMeta, lastAlertInfo, normalizeAltseason,
  thresholdFor, parseDay,
} from './altseason.js';
import { ALTSEASON_FIXTURE } from './altseason.fixture.js';

const data = normalizeAltseason(ALTSEASON_FIXTURE);
const [dom, asi, br] = data.watch.conditions;

test('state meta covers the four states and falls back to OFF', () => {
  assert.equal(normalizeState('watch'), 'WATCH');
  assert.equal(normalizeState('bogus'), 'OFF');
  assert.equal(normalizeState(null), 'OFF');
  assert.equal(stateMeta('CONFIRM').tone, 'green');
  assert.equal(stateMeta('HOLD').tone, 'blue');
  assert.notEqual(stateMeta('WATCH').cssVar, stateMeta('OFF').cssVar);
});

test('condition progress: ">" condition below threshold', () => {
  const p = conditionProgress(dom); // 2.194 vs > 8.4786
  assert.equal(p.met, false);
  assert.ok(Math.abs(p.gap - 6.2846) < 1e-6);
  assert.ok(p.progress > 0.2 && p.progress < 0.3);
  assert.ok(p.valuePos < p.thresholdPos);
  assert.equal(gapLabel(dom), 'Needs +6.3 pp to trigger');
});

test('condition progress: "<" condition above threshold', () => {
  const p = conditionProgress(asi); // 76 vs < 30
  assert.equal(p.met, false);
  assert.equal(p.gap, 46);
  assert.ok(Math.abs(p.progress - 24 / 70) < 1e-9);
  assert.equal(gapLabel(asi), 'Needs −46 to trigger');
});

test('condition progress: met, negative values and missing data', () => {
  const met = conditionProgress({ key: 'BR200_chg30', op: '>', threshold: 4, value: 9, met: true });
  assert.equal(met.met, true);
  assert.equal(met.progress, 1);
  assert.ok(met.gap < 0);
  assert.equal(gapLabel({ key: 'ASI30', op: '<', threshold: 30, value: 12 }), 'Condition met');
  const neg = conditionProgress(br); // -12 vs > 4 on [-30, 30]
  assert.ok(Math.abs(neg.progress - 18 / 34) < 1e-9);
  // value outside the default domain widens it instead of falling off the gauge
  const far = conditionProgress({ key: 'BR200_chg30', op: '>', threshold: 4, value: -55 });
  assert.equal(far.domain[0], -55);
  assert.equal(far.valuePos, 0);
  const none = conditionProgress({ key: 'ASI30', op: '<', threshold: 30, value: null });
  assert.equal(none.known, false);
  assert.equal(gapLabel({ key: 'ASI30', value: null }), 'No data');
  // unknown keys still get a sensible domain around the threshold
  const other = conditionProgress({ key: 'X', op: '>', threshold: 10, value: 5 });
  assert.ok(other.valuePos > 0 && other.valuePos < other.thresholdPos);
});

test('readiness counts met conditions', () => {
  assert.deepEqual(readiness(data.watch.conditions, 0), { met: 0, total: 3, share: 0 });
  const two = [{ ...dom, met: true }, { ...asi, met: true }, br];
  assert.equal(readiness(two).met, 2);
  assert.ok(Math.abs(readiness(two).share - 2 / 3) < 1e-9);
  assert.equal(readiness([], 1).met, 3);
});

test('dates and day maths', () => {
  assert.equal(daysBetween('2025-06-29', '2026-12-14'), 533);
  assert.equal(daysBetween('bad', '2026-12-14'), null);
  assert.equal(fmtDate('2025-06-29'), '29 Jun 2025');
  assert.equal(fmtDate('2025-06-29', { short: true }), 'Jun 25');
  assert.equal(fmtDate(null), '—');
  assert.equal(fmtDaysAgo(0), 'today');
  assert.equal(fmtDaysAgo(1), '1 day ago');
  assert.equal(fmtDaysAgo(45), '45 days ago');
  assert.equal(fmtDaysAgo(533), '18 months ago');
  assert.equal(fmtDaysAgo(900), '2.5 years ago');
});

test('number formatting', () => {
  assert.equal(fmtValue(2.194, 'pp'), '+2.19 pp');
  assert.equal(fmtValue(-12, 'pp'), '−12 pp');
  assert.equal(fmtValue(76, '%'), '76%');
  assert.equal(fmtValue(null, '%'), '—');
  assert.equal(fmtMultiple(69.8), '69.8x');
  assert.equal(fmtMultiple(0.06), '0.06x');
  assert.equal(fmtSigned(0), '0.0');
  assert.equal(leadLabel(1), '1d before');
  assert.equal(leadLabel(-14), '14d after');
  assert.equal(leadLabel(0), 'on the trough');
  assert.equal(leadLabel(null), '—');
});

test('plain reading explains a relative "season" inside a bear market', () => {
  assert.match(plainReading(data), /bear market/);
  assert.match(plainReading({ ...data, state: 'WATCH' }), /Early warning/);
  assert.match(plainReading({ ...data, state: 'HOLD', hold: { days_left: 12 } }), /12 days left/);
  assert.match(plainReading({ ...data, context: {}, watch: { conditions: [{ ...dom, met: true }, { ...asi, met: true }, br] } }), /2 of 3/);
  assert.equal(plainReading(null), '');
});

test('range filter, nearest index and runs', () => {
  const rows = [];
  for (let i = 0; i < 800; i += 1) rows.push({ d: new Date(Date.UTC(2024, 0, 1) + i * 86_400_000).toISOString().slice(0, 10), v: i, watch: i >= 10 && i < 13 ? 1 : 0, hold: i >= 13 && i < 20 ? 1 : 0 });
  assert.equal(filterRange(rows, 'ALL').length, 800);
  const y = filterRange(rows, '1Y');
  assert.equal(y.length, 366);
  assert.equal(y[y.length - 1].d, rows[799].d);
  assert.deepEqual(filterRange([], '1Y'), []);
  assert.equal(nearestIndex(rows, parseDay('2024-01-05')), 4);
  assert.equal(nearestIndex(rows, parseDay('2020-01-01')), 0);
  assert.equal(nearestIndex([], 0), -1);
  assert.deepEqual(holdWindows(rows), [{ start: '2024-01-11', end: '2024-01-20' }]);
  assert.deepEqual(runs(rows, (r) => r.v >= 798), [{ start: rows[798].d, end: rows[799].d }]);
});

test('extent and ticks', () => {
  assert.deepEqual(extent([{ a: 1 }, { a: null }, { a: -2 }, { a: 5 }], 'a'), [-2, 5]);
  assert.deepEqual(extent([{ a: -1 }, { a: 0.5 }], 'a', { positive: true }), [0.5, 0.5]);
  assert.equal(extent([], 'a'), null);
  assert.deepEqual(logTicks(0.008, 0.6), [0.01, 0.02, 0.05, 0.1, 0.2, 0.5]);
  assert.ok(logTicks(0.001, 100, 6).length <= 6);
  assert.deepEqual(logTicks(0, 1), []);
  assert.deepEqual(linearTicks(0, 100, 4), [0, 25, 50, 75, 100]);
  const ys = yearTicks(Date.UTC(2017, 9, 1), Date.UTC(2026, 11, 14));
  assert.ok(ys.every((t) => Number(t.label) % 2 === 0));
  const qs = yearTicks(Date.UTC(2025, 11, 14), Date.UTC(2026, 11, 14));
  assert.ok(qs.some((t) => t.label === '2026'));
  assert.ok(qs.some((t) => t.label === 'Apr'));
});

test('episode rows include the false alarm, newest first', () => {
  const rows = episodeRows(data.episodes, data.alerts);
  assert.equal(rows.length, data.episodes.length + 1);
  const f = rows.find((r) => r.kind === 'false');
  assert.equal(f.watch_date, '2023-04-02');
  assert.ok(parseDay(rows[0].trough) >= parseDay(rows[rows.length - 1].trough));
  assert.deepEqual(episodeRows(undefined, undefined), []);
});

test('verdicts, last alert and thresholds', () => {
  assert.equal(verdictMeta('works').tone, 'green');
  assert.equal(verdictMeta('random').tone, 'red');
  assert.equal(verdictMeta('other').tone, 'muted');
  const la = lastAlertInfo(data);
  assert.equal(la.latest, '2025-06-29');
  assert.equal(la.daysSince, 533);
  assert.deepEqual(thresholdFor(data, 'ASI30'), { op: '<', threshold: 30 });
  assert.deepEqual(thresholdFor({}, 'BR200_chg30'), { op: '>', threshold: 4 });
  assert.equal(thresholdFor({}, 'nope'), null);
});

test('normalize tolerates partial payloads', () => {
  assert.equal(normalizeAltseason(null), null);
  const n = normalizeAltseason({ state: 'hold', series: [{ d: '2020-01-02' }, { d: 'x' }, { d: '2020-01-01' }] });
  assert.equal(n.state, 'HOLD');
  assert.deepEqual(n.series.map((r) => r.d), ['2020-01-01', '2020-01-02']);
  assert.deepEqual(n.episodes, []);
  assert.deepEqual(n.watch.conditions, []);
});
