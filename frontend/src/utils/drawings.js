// Chart drawings: what one is, where its points fall on the screen, and what the pointer hits.
// Pure (no DOM, no chart library), unit-tested. Stored per account by backend/market_drawings.py.
//
// A point is { t, p }: UTC seconds and price. `t` is the middle of the candle it was placed on, and
// the chart puts a time at the same fraction of its candle, so a line keeps its exact slope on every
// timeframe. A vertical line instead means "the candle that opens at t" and stays on that candle.

export const MAX_DRAWINGS = 100; // per coin, as on the server
export const STEP = { '30m': 1800, '1h': 3600, '4h': 14_400, '1d': 86_400, '1w': 604_800 };
export const FIB_LEVELS = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1];
export const MAGNET_PX = 24;

/** `points`: clicks it takes. `measure` is never stored. */
export const TOOLS = [
  { id: 'trend', label: 'Trend line', points: 2 },
  { id: 'ray', label: 'Ray', points: 2 },
  { id: 'hline', label: 'Horizontal line', points: 1 },
  { id: 'vline', label: 'Vertical line', points: 1 },
  { id: 'rect', label: 'Rectangle', points: 2 },
  { id: 'fib', label: 'Fibonacci retracement', points: 2 },
  { id: 'measure', label: 'Measure', points: 2 },
];
const POINTS = Object.fromEntries(TOOLS.map((t) => [t.id, t.points]));

export const COLORS = {
  blue: { label: 'Blue', light: '#0071E3', dark: '#0A84FF' },
  green: { label: 'Green', light: '#15803D', dark: '#30D158' },
  red: { label: 'Red', light: '#D70015', dark: '#FF453A' },
  orange: { label: 'Orange', light: '#C2570C', dark: '#FF9F0A' },
  purple: { label: 'Purple', light: '#8E44AD', dark: '#BF5AF2' },
  cyan: { label: 'Cyan', light: '#0E7490', dark: '#64D2FF' },
  yellow: { label: 'Yellow', light: '#A16207', dark: '#FFD60A' },
  ink: { label: 'Black / white', light: '#1D1D1F', dark: '#F5F5F7' },
};
export const DEFAULT_STYLE = { color: 'blue', width: 2, dash: false };

export function cleanStyle(v) {
  return {
    color: Object.hasOwn(COLORS, v?.color) ? v.color : DEFAULT_STYLE.color,
    width: [1, 2, 3, 4].includes(v?.width) ? v.width : DEFAULT_STYLE.width,
    dash: v?.dash === true,
  };
}

/** A drawing read from storage or the server, or null when it is not one. */
export function cleanDrawing(d) {
  if (typeof d?.id !== 'string' || !/^[A-Za-z0-9]{8,24}$/.test(d.id) || !Object.hasOwn(POINTS, d.tool) || d.tool === 'measure') return null;
  if (!Array.isArray(d.points) || d.points.length !== POINTS[d.tool]) return null;
  if (!d.points.every((q) => Number.isInteger(q?.t) && q.t >= 0 && Number.isFinite(q.p))) return null;
  return { id: d.id, tool: d.tool, points: d.points.map(({ t, p }) => ({ t, p })), ...cleanStyle(d), locked: d.locked === true };
}
export const cleanList = (list) => (Array.isArray(list) ? list.map(cleanDrawing).filter(Boolean) : []);

export function newId(random = (n) => crypto.getRandomValues(new Uint8Array(n))) {
  return Array.from(random(16), (b) => (b % 36).toString(36)).join('');
}

// ---- changes: { put: [drawing], del: [id] } ----

export function applyOp(list, { put = [], del = [] }) {
  const next = new Map(list.map((d) => [d.id, d]));
  del.forEach((id) => next.delete(id));
  put.forEach((d) => next.set(d.id, d)); // an edited drawing keeps its place
  return [...next.values()];
}

/** The change that takes back `op`, made to `list`. */
export function invertOp(list, { put = [], del = [] }) {
  const touched = new Set([...put.map((d) => d.id), ...del]);
  const before = list.filter((d) => touched.has(d.id));
  return { put: before, del: [...touched].filter((id) => !before.some((d) => d.id === id)) };
}

/** Two changes in a row as one. */
export function joinOps(a, b) {
  const put = applyOp(a.put || [], b);
  const again = new Set(put.map((d) => d.id));
  return { put, del: [...new Set([...(a.del || []), ...(b.del || [])])].filter((id) => !again.has(id)) };
}

// ---- time <-> bar number. Bar 0 is the first loaded candle; bars outside the data are counted in steps. ----

function barAt(candles, t) {
  let lo = 0, hi = candles.length - 1;
  while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (candles[mid].time <= t) lo = mid; else hi = mid - 1; }
  return lo;
}

export function openOfBar(candles, bar, step) {
  const last = candles.length - 1;
  if (bar < 0) return candles[0].time + bar * step;
  return bar > last ? candles[last].time + (bar - last) * step : candles[bar].time;
}
export const middleOfBar = (candles, bar, step) => openOfBar(candles, bar, step) + step / 2;

/** Whole bar that contains `t`. */
export function barOf(candles, t, step) {
  const last = candles.length - 1;
  if (t < candles[0].time) return Math.floor((t - candles[0].time) / step);
  if (t >= candles[last].time) return last + Math.floor((t - candles[last].time) / step);
  return barAt(candles, t);
}

/** Position of `t` in bars; a whole number is the middle of a candle. */
export function positionOf(candles, t, step) {
  const bar = barOf(candles, t, step);
  // Binance has a few short outages: a time inside such a hole stays at the edge of the candle before it.
  return bar - 0.5 + Math.min(1, (t - openOfBar(candles, bar, step)) / step);
}

/** Open, high, low or close nearest to `y`, when one is close enough. */
export function magnetPrice(candle, y, priceToY, reach = MAGNET_PX) {
  let best = null, gap = reach;
  if (candle) {
    for (const p of [candle.open, candle.high, candle.low, candle.close]) {
      const d = Math.abs(priceToY(p) - y);
      if (d <= gap && (best == null || d < gap)) { gap = d; best = p; }
    }
  }
  return best;
}

export const fibPrice = ([a, b], level) => b.p + (a.p - b.p) * level;

/** Move a drawing by whole bars and by price. A point keeps its place inside its candle. */
export function moveDrawing(d, bars, price, candles, step) {
  const shift = ({ t, p }) => {
    if (!bars) return { t, p: p + price };
    const bar = barOf(candles, t, step);
    return { t: Math.max(0, Math.round(t + openOfBar(candles, bar + bars, step) - openOfBar(candles, bar, step))), p: p + price };
  };
  return { ...d, points: d.points.map(shift) };
}

/** Which point gives a handle its time, and which its price. */
export function handleSources(tool) {
  if (tool === 'hline') return [{ p: 0 }];
  if (tool === 'vline') return [{ t: 0 }];
  const ends = [{ t: 0, p: 0 }, { t: 1, p: 1 }];
  return tool === 'rect' ? [...ends, { t: 0, p: 1 }, { t: 1, p: 0 }] : ends;
}

/** Put handle `i` at { t, p }. */
export function moveHandle(d, i, to) {
  const from = handleSources(d.tool)[i];
  return { ...d, points: d.points.map((q, n) => ({ t: from.t === n ? to.t : q.t, p: from.p === n ? to.p : q.p })) };
}

// ---- geometry in pixels ----

/** Part of the segment inside the box, or null (Liang-Barsky). */
export function clipSegment([x1, y1, x2, y2], w, h, pad = 0) {
  const dx = x2 - x1, dy = y2 - y1;
  let from = 0, to = 1;
  for (const [d, room] of [[-dx, x1 + pad], [dx, w + pad - x1], [-dy, y1 + pad], [dy, h + pad - y1]]) {
    if (d === 0) { if (room < 0) return null; continue; }
    const k = room / d;
    if (d < 0) from = Math.max(from, k); else to = Math.min(to, k);
  }
  return from > to ? null : [x1 + from * dx, y1 + from * dy, x1 + to * dx, y1 + to * dy];
}

/** The segment from the first point through the second, on to the edge of the box. */
export function rayTo([x1, y1, x2, y2], w, h) {
  const dx = x2 - x1, dy = y2 - y1;
  if (!dx && !dy) return [x1, y1, x2, y2];
  const reach = (Math.abs(x1) + Math.abs(y1) + w + h) / Math.max(Math.abs(dx), Math.abs(dy)) + 1;
  return [x1, y1, x1 + dx * Math.max(1, reach), y1 + dy * Math.max(1, reach)];
}

/**
 * Lines, box and handles of a drawing on a pane of w x h pixels.
 * `at.x(t, wholeBar)` and `at.y(p)` give pixels, or null while the chart is empty.
 */
export function shapeOf(d, at, w, h) {
  const xs = d.points.map((q) => at.x(q.t, d.tool === 'vline')), ys = d.points.map((q) => at.y(q.p));
  if ([...xs, ...ys].some((v) => v == null || !Number.isFinite(v))) return null;
  const [x1, x2] = xs, [y1, y2] = ys;
  const handles = handleSources(d.tool).map((s) => ({ x: s.t == null ? w / 2 : xs[s.t], y: s.p == null ? h / 2 : ys[s.p] }));
  const box = { x: Math.min(x1, x2), y: Math.min(y1, y2), w: Math.abs(x2 - x1), h: Math.abs(y2 - y1) };
  const across = (y) => [box.x, y, box.x + box.w, y];
  switch (d.tool) {
    case 'hline': return { lines: [[0, y1, w, y1]], handles };
    case 'vline': return { lines: [[x1, 0, x1, h]], handles };
    case 'ray': return { lines: [rayTo([x1, y1, x2, y2], w, h)], handles };
    case 'rect': return {
      lines: [across(box.y), across(box.y + box.h), [box.x, box.y, box.x, box.y + box.h], [box.x + box.w, box.y, box.x + box.w, box.y + box.h]], handles, box,
    };
    case 'fib': {
      const levels = FIB_LEVELS.map((level) => { const p = fibPrice(d.points, level); return { level, p, y: at.y(p) }; });
      return { lines: levels.map((l) => across(l.y)), handles, box, levels, trend: [x1, y1, x2, y2] };
    }
    default: return { lines: [[x1, y1, x2, y2]], handles, box };
  }
}

export function distanceToSegment(x, y, [x1, y1, x2, y2]) {
  const dx = x2 - x1, dy = y2 - y1, length2 = dx * dx + dy * dy;
  const k = length2 ? Math.max(0, Math.min(1, ((x - x1) * dx + (y - y1) * dy) / length2)) : 0;
  return Math.hypot(x - x1 - k * dx, y - y1 - k * dy);
}

/**
 * What lies under the pointer: { id, handle } (handle -1: the drawing itself), or null.
 * Handles of the selected drawing come first, then the nearest line, the newest winning a tie.
 * The inside of a box counts only when it is selected, so that a large zone does not block the chart.
 */
export function hitDrawing(list, selectedId, shape, x, y, touch = false) {
  const chosen = list.find((d) => d.id === selectedId);
  const own = chosen && shape(chosen);
  if (own && !chosen.locked) {
    let handle = -1, gap = touch ? 24 : 9;
    own.handles.forEach((q, i) => { const d = Math.hypot(q.x - x, q.y - y); if (d <= gap) { gap = d; handle = i; } });
    if (handle >= 0) return { id: selectedId, handle };
  }
  let best = null, gap = touch ? 16 : 6;
  for (const d of list) {
    const s = shape(d);
    if (!s) continue;
    const near = Math.min(...[...s.lines, ...(s.trend ? [s.trend] : [])].map((line) => distanceToSegment(x, y, line)));
    if (near <= gap) { gap = near; best = { id: d.id, handle: -1 }; }
  }
  if (!best && own?.box && ['rect', 'fib'].includes(chosen.tool)) {
    const b = own.box;
    if (x >= b.x && x <= b.x + b.w && y >= b.y && y <= b.y + b.h) return { id: selectedId, handle: -1 };
  }
  return best;
}

// ---- measuring ----

export function fmtSpan(seconds) {
  const minutes = Math.round(Math.abs(seconds) / 60);
  const parts = [[Math.floor(minutes / 1440), 'd'], [Math.floor(minutes / 60) % 24, 'h'], [minutes % 60, 'm']].filter(([n]) => n);
  return parts.slice(0, 2).map(([n, unit]) => `${n}${unit}`).join(' ') || '0m';
}

/** Price and time between two points; `pct` is null when the start price is not positive. */
export function measure([a, b], candles, step) {
  const bars = barOf(candles, b.t, step) - barOf(candles, a.t, step);
  return { diff: b.p - a.p, pct: a.p > 0 ? ((b.p - a.p) / a.p) * 100 : null, bars, span: fmtSpan(b.t - a.t) };
}
