// Draws the user's drawings on the chart (as a Lightweight Charts series primitive) and turns the
// pointer into new, selected, moved and measured ones. The maths is in utils/drawings.js.
import {
  COLORS, TOOLS, barOf, clipSegment, hitDrawing, magnetPrice, measure, middleOfBar, moveDrawing, moveHandle, newId, openOfBar, positionOf, shapeOf,
} from '../../utils/drawings.js';
import { formatUtcPlus7Time } from '../../utils/chartTime.js';
import { fmtChange, fmtMarketPrice, fmtPriceDiff } from '../../utils/markets.js';

const FONT = '-apple-system, BlinkMacSystemFont, "SF Pro Text", "Geist", sans-serif';
const DRAG_PX = 4;
const pointsOf = Object.fromEntries(TOOLS.map((t) => [t.id, t.points]));
const alpha = (hex, a) => `${hex}${Math.round(a * 255).toString(16).padStart(2, '0')}`;
/** Straight lines sit on whole pixels, so that they stay sharp. */
const crisp = (v, width) => Math.round(v) + (width % 2 ? 0.5 : 0);

export class DrawingLayer {
  /**
   * `on`: { select(id|null), commit(op), finish(), phase(n), measured(shown) }. finish: a tool did its job;
   * phase: how many points the drawing in progress has (0 = waiting for the first).
   */
  constructor({ chart, series, element, on }) {
    Object.assign(this, { chart, series, element, on });
    this.state = { drawings: [], tool: null, selectedId: null, hidden: false, enabled: true, magnet: true, style: null, candles: [], step: 1800, decimals: 2, isDark: false };
    this.draft = null;     // being placed: { id, tool, points, ... }
    this.waiting = false;  // the first point is set by a click; the second follows the pointer
    this.gesture = null;   // the pointer is down
    this.measured = null;  // finished measurement, on the screen until the next click
    this.guide = null;     // touch: lines through the point that the finger covers
    this.hoverId = null;
    this.axis = { price: [], time: [], key: '' };
    this.paneView = [{ zOrder: () => 'normal', renderer: () => ({ draw: (target) => target.useMediaCoordinateSpace((scope) => this.draw(scope)) }) }];

    const listen = (target, type, fn, options) => { target.addEventListener(type, fn, options); return () => target.removeEventListener(type, fn, options); };
    // The chart listens to mouse and touch events. When a gesture is ours, those are stopped before they reach it.
    const own = (e) => { if (this.gesture?.ours) { e.stopPropagation(); if (e.cancelable) e.preventDefault(); } };
    this.off = [
      listen(element, 'pointerdown', (e) => this.down(e), true),
      listen(element, 'pointermove', (e) => this.hover(e)),
      listen(element, 'pointerleave', () => this.setHover(null)),
      listen(window, 'pointermove', (e) => this.move(e)),
      listen(window, 'pointerup', (e) => this.up(e)),
      listen(window, 'pointercancel', (e) => { if (e.pointerId === this.gesture?.id) this.cancel(); }),
      ...['mousedown', 'touchstart', 'touchmove', 'touchend'].map((type) => listen(element, type, own, { capture: true, passive: false })),
    ];
    series.attachPrimitive(this);
  }

  destroy() { this.off.forEach((fn) => fn()); }

  // ---- series primitive ----
  attached({ requestUpdate }) { this.repaint = requestUpdate; }
  detached() { this.repaint = null; }
  updateAllViews() {}
  paneViews() { return this.paneView; }
  priceAxisViews() { return this.axisViews().price; }
  timeAxisViews() { return this.axisViews().time; }
  /** The chart asks this on every mouse move: the cursor, and which drawing lights up. */
  hitTest(x, y) {
    if (this.state.tool) return this.ready() ? { externalId: 'tool', zOrder: 'top', cursorStyle: 'crosshair' } : null;
    if (this.gesture?.ours) return { externalId: 'drag', zOrder: 'top', cursorStyle: 'grabbing' };
    const hit = this.hit(x, y);
    return hit ? { externalId: hit.id, zOrder: 'top', cursorStyle: hit.handle >= 0 ? 'grab' : 'pointer' } : null;
  }

  // ---- state from React ----
  set(patch) {
    const before = this.state;
    this.state = { ...before, ...patch };
    if (this.state.tool !== before.tool) { 
      this.draft = null; this.waiting = false; this.guide = null; this.gesture = null;
      if (this.state.tool) this.setMeasured(null); // a measurement outlives its tool
      this.on.phase(0);
    }
    this.repaint?.();
  }
  /** Another coin or timeframe. */
  reset() { this.cancel(); this.draft = null; this.waiting = false; this.setMeasured(null); this.hoverId = null; this.on.phase(0); this.repaint?.(); }

  setMeasured(d) { if (d !== this.measured) { this.measured = d; this.on.measured(Boolean(d)); } }
  ready() { return this.state.candles.length > 0; }
  get visible() { return this.state.hidden || !this.ready() ? [] : this.state.drawings; }
  get size() { return { w: this.chart.timeScale().width(), h: this.chart.panes()[0].getHeight() }; }

  // ---- chart <-> pixels ----
  at = {
    x: (t, wholeBar) => {
      const { candles, step } = this.state;
      const at = wholeBar ? barOf(candles, t, step) : positionOf(candles, t, step), bar = Math.floor(at);
      // The chart answers 0 for anything but whole bars, so places between two are worked out here.
      const scale = this.chart.timeScale(), x = scale.logicalToCoordinate(bar);
      return at === bar || x == null ? x : x + (at - bar) * (scale.logicalToCoordinate(bar + 1) - x);
    },
    y: (p) => this.series.priceToCoordinate(p),
  };
  shape = (d) => { const { w, h } = this.size; return shapeOf(d, this.at, w, h); };
  hit(x, y, touch) {
    return this.state.enabled ? hitDrawing(this.visible, this.state.selectedId, this.shape, x, y, touch) : null;
  }

  /** The point under a pixel: on a candle, with the price rounded or taken from the candle (magnet). */
  pointAt(x, y, tool) {
    const { candles, step, magnet, decimals } = this.state, { w, h } = this.size;
    const cx = Math.max(0, Math.min(w - 1, x)), cy = Math.max(0, Math.min(h - 1, y));
    const bar = this.chart.timeScale().coordinateToLogical(cx);
    const raw = this.series.coordinateToPrice(cy);
    if (bar == null || raw == null) return null;
    const caught = magnet ? magnetPrice(candles[bar], cy, this.at.y) : null;
    const t = tool === 'vline' ? openOfBar(candles, bar, step) : middleOfBar(candles, bar, step);
    return { bar, t: Math.max(0, Math.round(t)), p: caught ?? Number(raw.toFixed(Math.min(12, decimals))) };
  }

  // ---- pointer ----
  local(e) { const r = this.element.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; }

  down(e) {
    if (!e.isPrimary) { if (this.gesture) this.gesture.moved = true; return; }
    if (e.button !== 0 || !this.ready()) return;
    const { x, y } = this.local(e), { w, h } = this.size, touch = e.pointerType !== 'mouse';
    if (x < 0 || y < 0 || x > w || y > h) return; // axes and RSI belong to the chart
    const g = { id: e.pointerId, x, y, touch, moved: false, ours: false };
    const { tool, style, selectedId } = this.state;
    if (this.measured) { this.setMeasured(null); this.repaint?.(); }
    if (tool) {
      const q = this.pointAt(x, y, tool);
      if (!q) return;
      const point = { t: q.t, p: q.p };
      if (this.waiting && this.draft) { g.second = true; this.draft.points[1] = point; } else {
        this.draft = { id: newId(), tool, points: pointsOf[tool] === 1 ? [point] : [point, point], ...style, locked: false };
        this.waiting = false;
        this.on.phase(1);
      }
      this.gesture = { ...g, ours: true, kind: 'place' };
      if (touch) this.guide = point;
      this.repaint?.();
      return;
    }
    const hit = this.hit(x, y, touch);
    const target = hit && this.state.drawings.find((d) => d.id === hit.id);
    // A finger first selects with a tap, then moves: sliding the chart must not drag a line along.
    if (!target || target.locked || (touch && hit.id !== selectedId)) { this.gesture = { ...g, kind: 'tap', target: hit?.id ?? null }; return; }
    // A line with one point moves the same way wherever it is taken.
    const handle = target.points.length === 1 ? 0 : hit.handle;
    const shape = this.shape(target), start = this.pointAt(x, y);
    if (!shape || !start) return;
    this.gesture = { ...g, ours: true, kind: 'drag', target: hit.id, handle, grab: handle >= 0 ? shape.handles[handle] : null, start, from: target, now: target };
    if (hit.id !== selectedId) this.on.select(hit.id);
  }

  move(e) {
    const g = this.gesture;
    if (!g || e.pointerId !== g.id) return;
    const { x, y } = this.local(e);
    if (!g.moved && Math.hypot(x - g.x, y - g.y) < DRAG_PX) return;
    g.moved = true;
    if (g.kind === 'place') this.follow(x, y, g.touch);
    if (g.kind === 'drag') {
      const { candles, step } = this.state;
      if (g.handle >= 0) {
        // The handle moves as far as the pointer did: it need not lie under the finger.
        const q = this.pointAt(g.from.tool === 'hline' ? x : g.grab.x + x - g.x, g.grab.y + y - g.y, g.from.tool);
        if (!q) return;
        const old = g.from.points[handleTime(g.from, g.handle)];
        const same = barOf(candles, old.t, step) === q.bar; // made on a finer timeframe: keep its exact time
        g.now = moveHandle(g.from, g.handle, { t: same ? old.t : q.t, p: q.p });
        if (g.touch) this.guide = { t: same ? old.t : q.t, p: q.p };
      } else {
        const bar = this.chart.timeScale().coordinateToLogical(x), price = this.series.coordinateToPrice(y), was = this.series.coordinateToPrice(g.y);
        if (bar == null || price == null || was == null) return;
        const by = Number((price - was).toFixed(Math.min(12, this.state.decimals)));
        g.now = tidy(moveDrawing(g.from, bar - g.start.bar, by, candles, step), this.state.decimals);
      }
      this.repaint?.();
    }
  }

  up(e) {
    const g = this.gesture;
    if (!g || e.pointerId !== g.id) return;
    this.gesture = null;
    this.guide = null;
    if (g.kind === 'tap') { if (!g.moved && g.target !== this.state.selectedId) this.on.select(g.target); return; }
    if (g.kind === 'drag') {
      if (g.now !== g.from) this.on.commit({ put: [g.now] });
      this.repaint?.();
      return;
    }
    const d = this.draft, [a, b] = d.points;
    if (b && a.t === b.t && a.p === b.p) { this.waiting = true; this.repaint?.(); return; } // a click: now the other end
    this.draft = null;
    this.waiting = false;
    if (d.tool === 'measure') this.setMeasured(d); else this.on.commit({ put: [d] });
    this.on.finish(d.tool === 'measure' ? null : d.id);
  }

  /** Mouse without a button: the open end of a drawing follows it. */
  hover(e) {
    const { x, y } = this.local(e);
    if (e.pointerType === 'mouse' && this.waiting && !this.gesture) this.follow(x, y);
    if (e.pointerType === 'mouse' && !this.gesture) this.setHover(this.state.tool ? null : this.hit(x, y)?.id ?? null);
  }
  setHover(id) { if (id !== this.hoverId) { this.hoverId = id; this.repaint?.(); } }

  follow(x, y, touch) {
    if (!this.draft) return;
    const q = this.pointAt(x, y, this.draft.tool);
    if (!q) return;
    const points = [...this.draft.points];
    points[points.length - 1] = { t: q.t, p: q.p };
    this.draft = { ...this.draft, points };
    if (touch) this.guide = points.at(-1);
    this.repaint?.();
  }

  /** Give up what the pointer is doing. True when there was something. */
  cancel() {
    const active = Boolean(this.draft || this.measured || this.gesture?.kind === 'drag');
    this.gesture = null; this.draft = null; this.waiting = false; this.setMeasured(null); this.guide = null;
    if (active) this.on.phase(0);
    this.repaint?.();
    return active;
  }

  // ---- drawing ----
  color(d) { return (COLORS[d.color] || COLORS.blue)[this.state.isDark ? 'dark' : 'light']; }
  current() {
    const g = this.gesture;
    return g?.kind === 'drag' ? this.visible.map((d) => (d.id === g.target ? g.now : d)) : this.visible;
  }

  draw({ context: c, mediaSize: { width: w, height: h } }) {
    if (!this.ready()) return;
    c.save();
    c.lineCap = 'round';
    for (const d of this.current()) this.paint(c, d, w, h, d.id === this.state.selectedId ? 2 : d.id === this.hoverId ? 1 : 0);
    if (this.draft && this.draft.tool !== 'measure') this.paint(c, this.draft, w, h, 2);
    const m = this.draft?.tool === 'measure' ? this.draft : this.measured;
    if (m) this.paintMeasure(c, m, w, h);
    if (this.guide) this.paintGuide(c, w, h);
    c.restore();
  }

  line(c, seg, w, h, width) {
    let s = clipSegment(seg, w, h, 8);
    if (!s) return;
    if (s[1] === s[3]) { const y = crisp(s[1], width); s = [s[0], y, s[2], y]; } else if (s[0] === s[2]) { const x = crisp(s[0], width); s = [x, s[1], x, s[3]]; }
    c.beginPath(); c.moveTo(s[0], s[1]); c.lineTo(s[2], s[3]); c.stroke();
  }

  /** `level`: 0 normal, 1 under the mouse, 2 selected. */
  paint(c, d, w, h, level) {
    const s = shapeOf(d, this.at, w, h);
    if (!s) return;
    const color = this.color(d), width = d.width;
    c.strokeStyle = c.fillStyle = color;
    c.lineWidth = width;
    if (d.tool === 'rect') { c.fillStyle = alpha(color, 0.12); c.fillRect(s.box.x, s.box.y, s.box.w, s.box.h); }
    if (d.tool === 'fib') this.paintFib(c, s, color, w);
    if (level) {
      c.save(); c.setLineDash([]); c.strokeStyle = alpha(color, 0.2); c.lineWidth = width + 6;
      if (d.tool !== 'fib') s.lines.forEach((l) => this.line(c, l, w, h, width));
      c.restore();
    }
    c.setLineDash(d.dash ? [width * 3 + 2, width * 2 + 3] : []);
    c.lineWidth = d.tool === 'fib' ? Math.max(1, width - 1) : width;
    s.lines.forEach((l) => this.line(c, l, w, h, c.lineWidth));
    c.setLineDash([]);
    if (level === 2) this.paintHandles(c, s.handles, color, d.locked);
  }

  paintHandles(c, handles, color, locked) {
    c.lineWidth = 2;
    c.strokeStyle = color;
    c.fillStyle = locked ? color : this.state.isDark ? '#1C1C1E' : '#FFFFFF';
    for (const { x, y } of handles) { c.beginPath(); c.arc(x, y, locked ? 3 : 5, 0, Math.PI * 2); c.fill(); if (!locked) c.stroke(); }
  }

  paintFib(c, s, color, w) {
    const { box, levels, trend } = s, { decimals } = this.state;
    levels.slice(1).forEach((l, i) => {
      c.fillStyle = alpha(color, i % 2 ? 0.05 : 0.1);
      c.fillRect(box.x, Math.min(l.y, levels[i].y), box.w, Math.abs(l.y - levels[i].y));
    });
    c.save();
    c.setLineDash([4, 4]); c.lineWidth = 1; c.strokeStyle = alpha(color, 0.6);
    c.beginPath(); c.moveTo(trend[0], trend[1]); c.lineTo(trend[2], trend[3]); c.stroke();
    c.restore();
    if (box.x + box.w < 0 || box.x > w) return;
    // Labels go beside the levels: to the left, or inside when there is no room.
    c.font = `500 11px ${FONT}`;
    c.textBaseline = 'middle';
    let last = null;
    for (const l of [...levels].sort((a, b) => a.y - b.y)) {
      if (last != null && l.y - last < 12) continue; // too close together to read
      last = l.y;
      const text = `${l.level} (${fmtMarketPrice(l.p, decimals)})`, tw = c.measureText(text).width;
      const inside = box.x - tw - 8 < 0;
      const x = inside ? Math.max(4, Math.min(box.x + 6, w - tw - 4)) : box.x - tw - 6, y = inside ? l.y - 8 : l.y;
      c.lineWidth = 3; c.lineJoin = 'round';
      c.strokeStyle = this.state.isDark ? 'rgba(28,28,30,0.85)' : 'rgba(255,255,255,0.9)';
      c.strokeText(text, x, y);
      c.fillStyle = color;
      c.fillText(text, x, y);
    }
    c.strokeStyle = color;
  }

  paintMeasure(c, d, w, h) {
    const s = shapeOf({ ...d, tool: 'rect' }, this.at, w, h);
    if (!s) return;
    const { candles, step, decimals, isDark } = this.state;
    const m = measure(d.points, candles, step), color = COLORS[m.diff < 0 ? 'red' : 'green'][isDark ? 'dark' : 'light'];
    const [a, b] = s.handles;
    c.fillStyle = alpha(color, 0.12);
    c.fillRect(s.box.x, s.box.y, s.box.w, s.box.h);
    c.strokeStyle = color; c.lineWidth = 1; c.setLineDash([]);
    const midX = (a.x + b.x) / 2, midY = (a.y + b.y) / 2;
    const arrow = (x1, y1, x2, y2) => {
      if (Math.hypot(x2 - x1, y2 - y1) < 8) return;
      const angle = Math.atan2(y2 - y1, x2 - x1);
      c.beginPath(); c.moveTo(x1, y1); c.lineTo(x2, y2);
      for (const turn of [-0.5, 0.5]) { c.moveTo(x2, y2); c.lineTo(x2 - 7 * Math.cos(angle + turn), y2 - 7 * Math.sin(angle + turn)); }
      c.stroke();
    };
    arrow(crisp(midX, 1), a.y, crisp(midX, 1), b.y);
    arrow(a.x, crisp(midY, 1), b.x, crisp(midY, 1));
    if (!m.bars && !m.diff) return;
    const rows = [
      `${m.pct == null ? '' : `${fmtChange(m.pct)}  `}${fmtPriceDiff(m.diff, decimals)}`,
      `${m.bars} ${Math.abs(m.bars) === 1 ? 'candle' : 'candles'}  ${m.span}`,
    ];
    c.font = `600 12px ${FONT}`;
    const bw = Math.max(...rows.map((t) => c.measureText(t).width)) + 20, bh = 42;
    const x = Math.max(4, Math.min(midX - bw / 2, w - bw - 4));
    const beyond = m.diff < 0 ? s.box.y + s.box.h + 8 : s.box.y - bh - 8;
    const y = Math.max(4, Math.min(beyond, h - bh - 4));
    c.fillStyle = color;
    c.beginPath(); c.roundRect(x, y, bw, bh, 8); c.fill();
    c.fillStyle = isDark ? '#000000' : '#FFFFFF';
    c.textBaseline = 'middle'; c.textAlign = 'center';
    rows.forEach((t, i) => c.fillText(t, x + bw / 2, y + 13 + i * 17));
    c.textAlign = 'start';
  }

  paintGuide(c, w, h) {
    const x = this.at.x(this.guide.t, this.draft?.tool === 'vline' || this.gesture?.from?.tool === 'vline'), y = this.at.y(this.guide.p);
    if (x == null || y == null) return;
    c.setLineDash([3, 3]);
    c.lineWidth = 1;
    c.strokeStyle = this.state.isDark ? 'rgba(255,255,255,0.45)' : 'rgba(0,0,0,0.4)';
    this.line(c, [x, 0, x, h], w, h, 1);
    this.line(c, [0, y, w, y], w, h, 1);
    c.setLineDash([]);
  }

  // ---- labels on the axes: horizontal and vertical lines, and the point under the finger ----
  axisViews() {
    const list = this.ready() ? [...this.current(), ...(this.draft ? [this.draft] : [])] : [];
    const price = list.filter((d) => d.tool === 'hline').map((d) => [d.points[0].p, this.color(d)]);
    const time = list.filter((d) => d.tool === 'vline').map((d) => [d.points[0].t, this.color(d)]);
    if (this.guide && this.ready()) price.push([this.guide.p, this.state.isDark ? '#3A3C48' : '#4A4A50', '#FFFFFF']);
    // The chart compares arrays: hand out the same ones while nothing changed.
    const key = JSON.stringify([price, time, this.state.decimals, this.state.isDark]);
    if (key !== this.axis.key) {
      const view = (coordinate, text, back, front) => ({
        coordinate: () => coordinate() ?? -100, text: () => text, visible: () => coordinate() != null,
        backColor: () => back, textColor: () => front || (this.state.isDark ? '#000000' : '#FFFFFF'),
      });
      this.axis = {
        key,
        price: price.map(([p, back, front]) => view(() => this.at.y(p), p.toFixed(this.state.decimals), back, front)),
        time: time.map(([t, back]) => view(() => (this.ready() ? this.at.x(t, true) : null), formatUtcPlus7Time(t), back)),
      };
    }
    return this.axis;
  }
}

/** Index of the point a handle takes its time from (0 when it has none). */
function handleTime(d, handle) {
  return ['rect', 'trend', 'ray', 'fib'].includes(d.tool) ? handle % 2 : 0;
}

const tidy = (d, decimals) => ({ ...d, points: d.points.map((q) => ({ t: q.t, p: Number(q.p.toFixed(Math.min(12, decimals))) })) });
