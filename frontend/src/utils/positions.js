// Positions panel helpers (pure, unit-tested). Mirrors the server rules in
// backend/position_api.py so the form can explain a problem before sending.

export const MIN_ORDER_USD = 10;
const MIN_ORDER = MIN_ORDER_USD * 1.05;

/** '' -> null (no level), invalid -> NaN, else a positive number. */
export function parsePrice(raw) {
  const s = String(raw ?? '').replace(/[$,\s]/g, '');
  if (!s) return null;
  const v = Number(s);
  return Number.isFinite(v) && v > 0 ? v : NaN;
}

/** Error text for a TP/SL level, or null when it is acceptable. */
export function validateLevel(kind, px, { side, mark }) {
  if (px == null) return null;
  if (Number.isNaN(px)) return 'Enter a valid price';
  const long = side === 'LONG';
  const below = (kind === 'sl') === long; // a long's stop / a short's take-profit sit below the price
  const name = kind === 'sl' ? 'Stop-loss' : 'Take-profit';
  if (below && px >= mark) return `${name} must be below the current price`;
  if (!below && px <= mark) return `${name} must be above the current price`;
  return null;
}

/** What hitting `px` means for the position: % move from entry and PnL in USD. */
export function levelPreview(p, px) {
  if (px == null || Number.isNaN(px) || !p.entry) return null;
  const dir = p.side === 'LONG' ? 1 : -1;
  return { pct: ((px / p.entry) - 1) * 100 * dir, pnl: (px - p.entry) * p.size * dir };
}

/** Price `pct` % away from the mark, on the stop (risk) or target (reward) side. */
export function levelFromMark(p, kind, pct) {
  const down = (kind === 'sl') === (p.side === 'LONG');
  return Number((p.mark * (1 + (down ? -pct : pct) / 100)).toPrecision(5));
}

/**
 * Level price from a distance to the entry: SL takes a loss %, TP a gain %
 * (price move, before leverage). A negative loss % puts the stop in profit.
 * Rounded to 5 significant figures, as Hyperliquid prices are.
 */
export function priceFromPct(p, kind, pct) {
  if (!p.entry || !Number.isFinite(pct)) return null;
  const dir = p.side === 'LONG' ? 1 : -1;
  const move = kind === 'sl' ? -pct : pct;
  const px = p.entry * (1 + (dir * move) / 100);
  return px > 0 ? Number(px.toPrecision(5)) : null;
}

/** Inverse of priceFromPct: loss % for a stop, gain % for a take-profit. */
export function pctFromPrice(p, kind, px) {
  if (!p.entry || px == null || Number.isNaN(px)) return null;
  const dir = p.side === 'LONG' ? 1 : -1;
  const move = ((px / p.entry) - 1) * 100 * dir;
  return kind === 'sl' ? -move : move;
}

/** Text for the % field (2 decimals, no trailing zeros). */
export const fmtPctInput = (v) => (v == null || !Number.isFinite(v) ? '' : String(Number(v.toFixed(2))));

/** '' -> null, invalid -> NaN. */
export function parsePct(raw) {
  const s = String(raw ?? '').replace(/[%\s]/g, '').replace(',', '.');
  if (!s || s === '-') return null;
  const v = Number(s);
  return Number.isFinite(v) ? v : NaN;
}

/**
 * Request body with only the levels that changed: a number sets it, null removes it.
 * Returns null when nothing changed.
 */
export function tpslChanges(draft, current) {
  const body = {};
  for (const kind of ['sl', 'tp']) {
    const next = parsePrice(draft[kind]);
    const now = current[kind] ?? null;
    if (next === now || (next == null && now == null)) continue;
    body[`${kind}_px`] = next;
  }
  return Object.keys(body).length ? body : null;
}

/** Preview of closing `fraction` of a position at the mark. */
export function closePreview(p, fraction) {
  const full = fraction >= 1;
  const qty = p.size * fraction;
  const value = qty * p.mark;
  const dir = p.side === 'LONG' ? 1 : -1;
  const tooSmall = !full && value < MIN_ORDER;
  const closesAll = full || (!tooSmall && (p.size - qty) * p.mark < MIN_ORDER);
  const q = closesAll ? p.size : qty;
  return { qty: q, value: q * p.mark, pnl: (p.mark - p.entry) * q * dir, tooSmall, closesAll };
}

/** Dollar value of a position at the live mark price, or null when a price is missing. */
export function positionValue(p) {
  const v = Math.abs(p.size) * p.mark;
  return Number.isFinite(v) && v > 0 ? v : null;
}

/** Decimal places for a coin amount (keeps sizes readable without losing precision). */
export function fmtSize(v) {
  if (!v) return '0';
  const d = v >= 100 ? 2 : v >= 1 ? 4 : 6;
  return String(Number(v.toFixed(d)));
}
