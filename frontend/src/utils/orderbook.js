// Pure helpers for the Hyperliquid order book / trades feed (no React, no DOM).
//
// Wire formats (verified against wss://api.hyperliquid-testnet.xyz/ws):
//   l2Book: { channel: 'l2Book', data: { coin, time, levels: [bids, asks] } }
//           each level { px: '49150.0', sz: '0.09356', n: 1 }, 20 per side, best first.
//   trades: { channel: 'trades', data: [{ coin, side: 'B'|'A', px, sz, time, hash, tid, users }] }
//           side 'B' = buyer was the aggressor, 'A' = seller.

export const MAX_TRADES = 30;

const TICKS = {
  BTC: [1, 10, 50, 100],
  ETH: [0.1, 1, 5, 10],
};

/** Price-grouping options for a coin; the first one is the finest (the default). */
export function tickOptions(coin) {
  return TICKS[coin] || [0.01, 0.1, 1, 10];
}

/** Number of decimals needed to print a price at this tick (0.1 -> 1, 0.05 -> 2, 10 -> 0). */
export function tickDecimals(tick) {
  if (!(tick > 0)) return 2;
  for (let d = 0; d <= 8; d += 1) {
    if (Math.abs(Math.round(tick * 10 ** d) - tick * 10 ** d) < 1e-9) return d;
  }
  return 8;
}

const toNum = (v) => {
  const n = typeof v === 'number' ? v : parseFloat(v);
  return Number.isFinite(n) ? n : null;
};

/** One side of an l2Book message -> [{px, sz}] numbers, invalid / empty levels dropped. */
export function parseLevels(levels) {
  if (!Array.isArray(levels)) return [];
  const out = [];
  for (const l of levels) {
    const px = toNum(l?.px);
    const sz = toNum(l?.sz);
    if (px == null || sz == null || px <= 0 || sz <= 0) continue;
    out.push({ px, sz });
  }
  return out;
}

const roundTo = (v, decimals) => Number(v.toFixed(decimals));

/**
 * Aggregate levels into price buckets of `tick`. Bids round down and asks round
 * up (the conservative side, like Hyperliquid's own grouping), so a grouped bid
 * never shows a better price than is actually available. Output keeps the
 * side's natural order: bids high -> low, asks low -> high.
 */
export function groupLevels(levels, tick, side) {
  if (!(tick > 0)) return levels.map((l) => ({ ...l }));
  const dec = tickDecimals(tick);
  const buckets = new Map();
  for (const { px, sz } of levels) {
    const q = px / tick;
    // Tolerate float noise (49150 / 0.1 = 491499.99999...).
    const k = side === 'ask' ? Math.ceil(q - 1e-9) : Math.floor(q + 1e-9);
    const bpx = roundTo(k * tick, dec);
    buckets.set(bpx, (buckets.get(bpx) || 0) + sz);
  }
  const out = [...buckets.entries()].map(([px, sz]) => ({ px, sz }));
  out.sort((a, b) => (side === 'ask' ? a.px - b.px : b.px - a.px));
  return out;
}

/** Add the cumulative size (`total`), from the best level outward; keep `depth` levels. */
export function withTotals(levels, depth = Infinity) {
  let total = 0;
  const out = [];
  for (const l of levels.slice(0, depth)) {
    total += l.sz;
    out.push({ px: l.px, sz: l.sz, total: roundTo(total, 8) });
  }
  return out;
}

/** Mid price, absolute spread and spread as % of mid, from the best bid / ask. */
export function spreadInfo(bestBid, bestAsk) {
  const b = toNum(bestBid);
  const a = toNum(bestAsk);
  if (b == null && a == null) return { mid: null, spread: null, spreadPct: null };
  if (b == null || a == null) return { mid: b ?? a, spread: null, spreadPct: null };
  const mid = (a + b) / 2;
  const spread = roundTo(a - b, 8);
  return { mid, spread, spreadPct: mid > 0 ? (spread / mid) * 100 : null };
}

/**
 * Full book model from a raw l2Book `data.levels` pair. Mid and spread come from
 * the raw best prices (grouping would widen the spread artificially).
 */
export function buildBook(rawLevels, { tick = 0, depth = 12 } = {}) {
  const [rawBids, rawAsks] = Array.isArray(rawLevels) ? rawLevels : [[], []];
  const bids = parseLevels(rawBids).sort((x, y) => y.px - x.px);
  const asks = parseLevels(rawAsks).sort((x, y) => x.px - y.px);
  const info = spreadInfo(bids[0]?.px, asks[0]?.px);
  return {
    bids: withTotals(groupLevels(bids, tick, 'bid'), depth),
    asks: withTotals(groupLevels(asks, tick, 'ask'), depth),
    ...info,
  };
}

/** Hyperliquid trade -> {px, sz, side: 'buy'|'sell', time, id}; null when malformed. */
export function normalizeTrade(t) {
  const px = toNum(t?.px);
  const sz = toNum(t?.sz);
  if (px == null || sz == null) return null;
  const time = toNum(t.time) ?? Date.now();
  return {
    px,
    sz,
    side: t.side === 'B' ? 'buy' : 'sell',
    time,
    id: t.tid != null ? String(t.tid) : `${time}-${px}-${sz}-${t.side}`,
  };
}

/** Prepend new trades (newest first), de-duplicated by id, capped at `max`. */
export function mergeTrades(prev, incoming, max = MAX_TRADES) {
  const fresh = (Array.isArray(incoming) ? incoming : []).map(normalizeTrade).filter(Boolean);
  if (!fresh.length) return prev;
  const seen = new Set();
  const out = [];
  for (const t of [...fresh.sort((a, b) => b.time - a.time), ...prev]) {
    if (seen.has(t.id)) continue;
    seen.add(t.id);
    out.push(t);
    if (out.length >= max) break;
  }
  return out;
}

/**
 * Server-side aggregation (l2Book `nSigFigs`, 2..5, null = full precision) to
 * request for a tick, so a coarse tick still fills ~20 levels instead of
 * grouping the 20 finest levels into one or two buckets. Picks the coarsest
 * power-of-ten server bucket that does not exceed the tick; the client groups
 * the rest (e.g. tick 50 -> server 10 + client 50).
 */
export function serverSigFigs(tick, refPx) {
  const p = toNum(refPx);
  if (!(tick > 0) || p == null || p <= 0) return null;
  const intDigits = Math.floor(Math.log10(p)) + 1; // 47843 -> 5, 1486 -> 4, 0.5 -> 0
  const pow = Math.floor(Math.log10(tick) + 1e-9); // 50 -> 1, 0.1 -> -1
  const sig = intDigits - pow;
  if (sig >= 5) return null;
  return Math.max(2, sig);
}

/** Price formatter for a tick (thousands separators, fixed decimals). */
export function fmtBookPx(px, tick) {
  if (px == null || !Number.isFinite(px)) return '—';
  const d = tickDecimals(tick);
  return px.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
}

// Hyperliquid szDecimals (size precision) per coin.
const SZ_DECIMALS = { BTC: 5, ETH: 4 };

/** Size decimals for a coin (fixed, so columns line up). */
export function sizeDecimals(coin) {
  return SZ_DECIMALS[coin] ?? 4;
}

/** Size formatter with fixed decimals (thousands separators for big sizes). */
export function fmtBookSz(sz, decimals = 4) {
  if (sz == null || !Number.isFinite(sz)) return '—';
  return sz.toLocaleString('en-US', { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
}

/** Local wall-clock HH:MM:SS. */
export function fmtTradeTime(ms) {
  const d = new Date(ms);
  if (Number.isNaN(d.getTime())) return '—';
  const p = (n) => String(n).padStart(2, '0');
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}
