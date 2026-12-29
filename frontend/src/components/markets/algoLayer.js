// Trades of an algo on the chart (a Lightweight Charts series primitive): an arrow at the entry, a
// dot at the exit, a line between them in the colour of the result, and the result beside the exit.
import { fmtChange } from '../../utils/markets.js';
import { clipSegment } from '../../utils/drawings.js';

const FONT = '-apple-system, BlinkMacSystemFont, "SF Pro Text", "Geist", sans-serif';
export const ALGO_COLORS = {
  long: { light: '#0071E3', dark: '#0A84FF' }, short: { light: '#C2570C', dark: '#FF9F0A' },
  win: { light: '#15803D', dark: '#30D158' }, loss: { light: '#D70015', dark: '#FF453A' },
};

export class AlgoLayer {
  constructor({ chart, series }) {
    Object.assign(this, { chart, series });
    this.state = { trades: [], candles: [], price: null, isDark: false };
    this.views = [{ zOrder: () => 'normal', renderer: () => ({ draw: (target) => target.useMediaCoordinateSpace((scope) => this.draw(scope)) }) }];
    series.attachPrimitive(this);
  }

  attached({ requestUpdate }) { this.repaint = requestUpdate; }
  detached() { this.repaint = null; }
  updateAllViews() {}
  paneViews() { return this.views; }
  set(patch) { this.state = { ...this.state, ...patch }; this.repaint?.(); }

  draw({ context: c, mediaSize: { width: w, height: h } }) {
    const { trades, candles, price, isDark } = this.state;
    if (!trades.length || !candles.length) return;
    const scale = this.chart.timeScale(), x = (bar) => scale.logicalToCoordinate(bar), y = (p) => this.series.priceToCoordinate(p);
    const color = (k) => ALGO_COLORS[k][isDark ? 'dark' : 'light'];
    c.save();
    c.font = `600 11px ${FONT}`;
    c.textAlign = 'center'; c.textBaseline = 'middle'; c.lineJoin = 'round'; c.lineCap = 'round';
    let labelled = -Infinity;
    for (const t of trades) {
      const out = t.open ? price : t.exit, x1 = x(t.from), x2 = x(t.to), y1 = y(t.entry), y2 = y(out);
      if ([x1, x2, y1, y2].some((v) => v == null) || x2 < -40 || x1 > w + 40) continue;
      const up = t.side !== 'SHORT', result = color((t.open ? (up ? out >= t.entry : out <= t.entry) : t.net > 0) ? 'win' : 'loss');
      const s = clipSegment([x1, y1, x2, y2], w, h, 20);
      if (s) {
        c.strokeStyle = result; c.lineWidth = 1.5; c.setLineDash([4, 4]);
        c.beginPath(); c.moveTo(s[0], s[1]); c.lineTo(s[2], s[3]); c.stroke();
        c.setLineDash([]);
      }
      // The arrow points at the entry candle from the side the trade bets on.
      const bar = candles[t.from], edge = bar && y(up ? bar.low : bar.high);
      if (edge != null) {
        const d = up ? 1 : -1, tip = edge + d * 5;
        c.fillStyle = color(up ? 'long' : 'short');
        c.beginPath(); c.moveTo(x1, tip); c.lineTo(x1 - 5.5, tip + d * 9); c.lineTo(x1 + 5.5, tip + d * 9); c.closePath(); c.fill();
      }
      if (t.open) continue;
      c.fillStyle = result; c.strokeStyle = isDark ? '#1C1C1E' : '#FFFFFF'; c.lineWidth = 1.5;
      c.beginPath(); c.arc(x2, y2, 4, 0, Math.PI * 2); c.fill(); c.stroke();
      const last = candles[t.to], text = fmtChange(t.net), half = c.measureText(text).width / 2;
      if (x2 - half < labelled + 6) continue; // too crowded to read; hovering the candle still tells
      const top = last && y(up ? last.high : last.low);
      if (top == null) continue;
      labelled = x2 + half;
      const ly = up ? Math.min(top, y2) - 12 : Math.max(top, y2) + 12;
      c.lineWidth = 3; c.strokeStyle = isDark ? 'rgba(28,28,30,0.85)' : 'rgba(255,255,255,0.92)';
      c.strokeText(text, x2, ly); c.fillText(text, x2, ly);
    }
    c.restore();
  }
}
