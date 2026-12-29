import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {
  COLORS, FIB_LEVELS, MAX_DRAWINGS, TOOLS, applyOp, barOf, cleanDrawing, cleanList, clipSegment, fibPrice, fmtSpan, hitDrawing, invertOp, joinOps,
  magnetPrice, measure, middleOfBar, moveDrawing, moveHandle, newId, openOfBar, positionOf, rayTo, shapeOf,
} from './drawings.js';

const H = 3600, D = 86_400, T0 = 20_000 * D;
const candles = (n, step, from = T0) => Array.from({ length: n }, (_, i) => ({ time: from + i * step, open: 100 + i, high: 105 + i, low: 95 + i, close: 102 + i }));
const line = (id, a, b, more = {}) => ({ id: id.padEnd(8, '0'), tool: 'trend', points: [a, b].filter(Boolean), color: 'blue', width: 2, dash: false, locked: false, ...more });

test('a point placed on a candle is drawn in its middle, also outside the loaded candles', () => {
  const c = candles(10, D);
  for (const bar of [-7, 0, 4, 9, 25]) {
    assert.equal(positionOf(c, middleOfBar(c, bar, D), D), bar);
    assert.equal(barOf(c, openOfBar(c, bar, D), D), bar);
  }
});

test('a line keeps its slope and place on every timeframe, and when older candles load', () => {
  const day = candles(40, D), hour = candles(40 * 24, H);
  const a = middleOfBar(day, 3, D), b = middleOfBar(day, 9, D);
  assert.equal((positionOf(hour, b, H) - positionOf(hour, a, H)) / 24, 6);
  // Drawn five hours long on 1H: still the same length in time on 1D, not a vertical line.
  const p = middleOfBar(hour, 50, H), q = middleOfBar(hour, 55, H);
  assert.ok(Math.abs(positionOf(day, q, D) - positionOf(day, p, D) - 5 / 24) < 1e-9);
  assert.equal(barOf(day, p, D), 2);
  const older = [...candles(10, D, T0 - 10 * D), ...day];
  assert.equal(positionOf(older, a, D), positionOf(day, a, D) + 10);
});

test('a hole in the data does not push a point past the next candle', () => {
  const c = [...candles(3, H), ...candles(3, H, T0 + 10 * H)];
  assert.equal(positionOf(c, T0 + 6 * H, H), 2.5);
  assert.equal(positionOf(c, middleOfBar(c, 3, H), H), 3);
});

test('magnet takes the nearest of open, high, low and close within reach', () => {
  const c = { open: 100, high: 110, low: 90, close: 105 }, y = (p) => 500 - p;
  assert.equal(magnetPrice(c, y(108.5), y), 110);
  assert.equal(magnetPrice(c, y(103), y), 105);
  assert.equal(magnetPrice(c, y(300), y), null);
  assert.equal(magnetPrice(undefined, 5, y), null);
});

test('moving keeps the place inside the candle; handles move only their own values', () => {
  const day = candles(20, D), t = T0 + 3 * D + 5 * H;
  const moved = moveDrawing(line('a', { t, p: 10 }, { t: t + D, p: 12 }), 4, 1.5, day, D);
  assert.deepEqual(moved.points, [{ t: t + 4 * D, p: 11.5 }, { t: t + 5 * D, p: 13.5 }]);
  const box = line('b', { t: 1, p: 10 }, { t: 2, p: 20 }, { tool: 'rect' });
  assert.deepEqual(moveHandle(box, 2, { t: 7, p: 9 }).points, [{ t: 7, p: 10 }, { t: 2, p: 9 }]);
  assert.deepEqual(moveHandle(box, 3, { t: 7, p: 9 }).points, [{ t: 1, p: 9 }, { t: 7, p: 20 }]);
  assert.deepEqual(moveHandle(line('c', { t: 1, p: 10 }, null, { tool: 'hline' }), 0, { t: 7, p: 9 }).points, [{ t: 1, p: 9 }]);
  assert.deepEqual(moveHandle(line('d', { t: 1, p: 10 }, null, { tool: 'vline' }), 0, { t: 7, p: 9 }).points, [{ t: 7, p: 10 }]);
});

test('lines are cut to the pane; a ray runs on to its edge', () => {
  assert.deepEqual(clipSegment([-100, 50, 300, 50], 200, 100), [0, 50, 200, 50]);
  assert.equal(clipSegment([-100, -5, 300, -5], 200, 100), null);
  const [x1, y1, x2, y2] = clipSegment(rayTo([10, 10, 20, 15], 200, 100), 200, 100);
  assert.deepEqual([x1, y1], [10, 10]);
  assert.ok(Math.abs(x2 - 190) < 1e-6 && Math.abs(y2 - 100) < 1e-6);
  assert.ok(rayTo([500, 50, 490, 50], 200, 100)[2] < 0); // starts outside, points into the pane
});

test('fibonacci: 1 at the first point, 0 at the last', () => {
  const pts = [{ t: 0, p: 100 }, { t: 1, p: 200 }];
  assert.deepEqual([0, 0.5, 1].map((l) => fibPrice(pts, l)), [200, 150, 100]);
  assert.ok(Math.abs(fibPrice(pts, 0.618) - 138.2) < 1e-9);
  assert.deepEqual(FIB_LEVELS, [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1]);
});

test('what the pointer hits', () => {
  const at = { x: (t) => t, y: (p) => p };
  const shape = (d) => shapeOf(d, at, 400, 300);
  const a = line('a', { t: 50, p: 50 }, { t: 150, p: 50 }), box = line('b', { t: 200, p: 100 }, { t: 300, p: 200 }, { tool: 'rect' });
  const list = [a, box], hit = (id, x, y, touch) => hitDrawing(list, id, shape, x, y, touch);
  assert.deepEqual(hit(null, 100, 53), { id: a.id, handle: -1 });
  assert.equal(hit(null, 100, 62), null);
  assert.deepEqual(hit(null, 100, 62, true), { id: a.id, handle: -1 });
  assert.equal(hit(null, 250, 150), null); // the inside of a box does not block the chart
  assert.deepEqual(hit(box.id, 250, 150), { id: box.id, handle: -1 });
  assert.deepEqual(hit(box.id, 299, 101), { id: box.id, handle: 3 });
  assert.deepEqual(hitDrawing([{ ...a, locked: true }], a.id, shape, 50, 50), { id: a.id, handle: -1 });
  assert.equal(shapeOf(a, { x: () => null, y: (p) => p }, 400, 300), null);
});

test('undo restores what a change touched; joined changes equal both in a row', () => {
  const a = line('a', { t: 1, p: 1 }, { t: 2, p: 2 }), b = line('b', { t: 1, p: 1 }, { t: 2, p: 2 }), red = { ...a, color: 'red' };
  for (const op of [{ put: [red] }, { put: [b] }, { del: [a.id] }, { put: [b], del: [a.id] }]) {
    assert.deepEqual(applyOp(applyOp([a], op), invertOp([a], op)), [a]);
    for (const next of [{ del: [b.id] }, { put: [a] }, { del: [a.id], put: [b] }]) {
      const sort = (l) => [...l].sort((x, y) => x.id.localeCompare(y.id));
      assert.deepEqual(sort(applyOp([a], joinOps(op, next))), sort(applyOp(applyOp([a], op), next)));
    }
  }
  assert.deepEqual(applyOp([a, b], { put: [red] }).map((d) => d.color), ['red', 'blue']); // keeps its place
});

test('measure and time spans', () => {
  const c = candles(30, D);
  assert.deepEqual(measure([{ t: middleOfBar(c, 2, D), p: 200 }, { t: middleOfBar(c, 14, D), p: 150 }], c, D), { diff: -50, pct: -25, bars: 12, span: '12d' });
  assert.equal(measure([{ t: T0, p: 0 }, { t: T0, p: 5 }], c, D).pct, null);
  assert.deepEqual([1800, 5400, 90_000, 0, -7200].map(fmtSpan), ['30m', '1h 30m', '1d 1h', '0m', '2h']);
});

test('stored drawings are checked, and agree with the server', () => {
  const a = line('a', { t: 1, p: 1 }, { t: 2, p: 2 });
  assert.deepEqual(cleanDrawing({ ...a, extra: 1 }), a);
  assert.equal(cleanDrawing({ ...a, color: 'constructor' }).color, 'blue');
  for (const bad of [null, {}, { ...a, id: '<b>' }, { ...a, tool: 'measure' }, { ...a, tool: 'toString' }, { ...a, points: [a.points[0]] }, { ...a, points: [{ t: 1.5, p: 1 }, a.points[1]] }, { ...a, points: [{ t: 1, p: null }, a.points[1]] }]) assert.equal(cleanDrawing(bad), null);
  assert.deepEqual(cleanList('x'), []);
  assert.match(newId(), /^[a-z0-9]{16}$/);
  const py = fs.readFileSync(new URL('../../../backend/market_drawings.py', import.meta.url), 'utf8');
  assert.match(py, new RegExp(`MAX_PER_COIN = ${MAX_DRAWINGS}\\b`));
  for (const t of TOOLS.filter((x) => x.id !== 'measure')) assert.ok(py.includes(`"${t.id}": ${t.points}`));
  for (const c of Object.keys(COLORS)) assert.ok(py.includes(`"${c}"`));
});
