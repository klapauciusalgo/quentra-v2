import test from 'node:test';
import assert from 'node:assert/strict';
import { DrawingLayer } from './markets/drawingLayer.js';

const D = 86_400, T0 = 20_000 * D, BAR = 10;
globalThis.window ??= new EventTarget();

/** A chart of 40 candles, 10 px each, 1 px per dollar, 200 px high. Like the real one it answers 0 for a fractional bar. */
function setup(state = {}) {
  const log = { ops: [], selected: null, finished: [] };
  const scale = {
    width: () => 400,
    logicalToCoordinate: (i) => (Number.isInteger(i) ? i * BAR + BAR / 2 : 0),
    coordinateToLogical: (x) => Math.floor(x / BAR),
  };
  const element = Object.assign(new EventTarget(), { getBoundingClientRect: () => ({ left: 0, top: 0 }) });
  const layer = new DrawingLayer({
    chart: { timeScale: () => scale, panes: () => [{ getHeight: () => 200 }] },
    series: { priceToCoordinate: (p) => 200 - p, coordinateToPrice: (y) => 200 - y, attachPrimitive() {} },
    element,
    on: {
      select: (id) => { log.selected = id; layer.set({ selectedId: id }); }, phase() {}, measured: (v) => { log.measured = v; },
      commit: (op) => { log.ops.push(op); layer.set({ drawings: [...layer.state.drawings.filter((d) => !op.put.some((n) => n.id === d.id)), ...op.put] }); },
      finish: (id) => { log.finished.push(id); layer.set({ tool: null, selectedId: id }); },
    },
  });
  const candles = Array.from({ length: 40 }, (_, i) => ({ time: T0 + i * D, open: 100, high: 120, low: 80, close: 110 }));
  layer.set({ candles, step: D, decimals: 2, magnet: false, style: { color: 'blue', width: 2, dash: false }, ...state });
  const fire = (target, type, x, y, pointerType = 'mouse') => target.dispatchEvent(Object.assign(new Event(type, { cancelable: true }), { clientX: x, clientY: y, pointerId: 1, pointerType, isPrimary: true, button: 0 }));
  const stroke = (a, b, kind) => { fire(element, 'pointerdown', ...a, kind); fire(window, 'pointermove', ...b, kind); fire(window, 'pointerup', ...b, kind); };
  const click = (x, y, kind) => { fire(element, 'pointerdown', x, y, kind); fire(window, 'pointerup', x, y, kind); };
  return { layer, log, fire, stroke, click, element };
}
const mid = (n) => T0 + n * D + D / 2;
const trend = { id: 'aaaaaaaa', tool: 'trend', points: [{ t: mid(5), p: 50 }, { t: mid(15), p: 50 }], color: 'blue', width: 2, dash: false, locked: false };

test('a place between two candles is worked out, not left at the chart\'s 0', () => {
  const { layer } = setup();
  assert.equal(layer.at.x(mid(7)), 75);
  assert.equal(layer.at.x(mid(7) + D / 4), 77.5);
  assert.equal(layer.at.x(mid(60) + D / 2), 610);
  assert.equal(layer.at.x(T0 + 7 * D + 3600, true), 75); // vertical line: on its candle
});

test('two clicks, or one stroke, make a line', () => {
  const { layer, log, click, stroke, fire, element } = setup({ tool: 'trend' });
  click(55, 150);
  assert.equal(log.ops.length, 0);
  fire(element, 'pointermove', 100, 100); // the open end follows the mouse
  assert.deepEqual(layer.draft.points[1], { t: mid(10), p: 100 });
  click(155, 120);
  assert.deepEqual(log.ops[0].put[0].points, [{ t: mid(5), p: 50 }, { t: mid(15), p: 80 }]);
  assert.equal(log.finished[0], log.ops[0].put[0].id);
  layer.set({ tool: 'rect' });
  stroke([200, 50], [250, 90]);
  assert.equal(log.ops[1].put[0].tool, 'rect');
});

test('the mouse moves a line at once, a finger only after a tap; a locked one stays', () => {
  const m = setup({ drawings: [trend] });
  m.stroke([100, 150], [130, 140]);
  assert.deepEqual(m.log.ops[0].put[0].points, [{ t: mid(8), p: 60 }, { t: mid(18), p: 60 }]);
  const f = setup({ drawings: [trend] });
  f.stroke([100, 150], [130, 140], 'touch');
  assert.deepEqual([f.log.ops.length, f.log.selected], [0, null]);
  f.click(100, 150, 'touch');
  assert.equal(f.log.selected, trend.id);
  f.stroke([100, 150], [130, 140], 'touch');
  assert.equal(f.log.ops.length, 1);
  const l = setup({ drawings: [{ ...trend, locked: true }], selectedId: trend.id });
  l.stroke([100, 150], [130, 140]);
  assert.equal(l.log.ops.length, 0);
});

test('our gestures are kept from the chart, others pass', () => {
  const { fire, element } = setup({ drawings: [trend] });
  let seen = 0;
  element.addEventListener('mousedown', () => { seen += 1; });
  fire(element, 'pointerdown', 300, 50);
  assert.equal(fire(element, 'mousedown', 300, 50), true);
  fire(window, 'pointerup', 300, 50);
  fire(element, 'pointerdown', 100, 150);
  assert.equal(fire(element, 'mousedown', 100, 150), false);
});

test('a measurement is shown but not stored, and goes at the next click', () => {
  const { layer, log, stroke, click } = setup({ tool: 'measure' });
  stroke([50, 150], [90, 100]);
  assert.equal(log.ops.length, 0);
  assert.ok(layer.measured && log.measured);
  click(300, 20);
  assert.equal(layer.measured, null);
});

test('cancel gives up the line in progress; the closed toolbar and hidden drawings do not react', () => {
  const { layer, click, log } = setup({ tool: 'trend' });
  click(55, 150);
  assert.equal(layer.cancel(), true);
  assert.equal(layer.cancel(), false);
  assert.equal(log.ops.length, 0);
  assert.equal(setup({ drawings: [trend], enabled: false }).layer.hitTest(100, 150), null);
  assert.equal(setup({ drawings: [trend], hidden: true }).layer.hitTest(100, 150), null);
  assert.equal(setup({ drawings: [trend] }).layer.hitTest(100, 150).externalId, trend.id);
});
