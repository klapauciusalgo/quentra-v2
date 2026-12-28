// Markets and Screener helpers (pure, unit-tested). Data: GET /api/markets/*.

export const MARKET_TIMEFRAMES = [
  { id: '30m', label: '30M' },
  { id: '1h', label: '1H' },
  { id: '4h', label: '4H' },
  { id: '1d', label: '1D' },
  { id: '1w', label: '1W' },
];
export const RSI_OVERSOLD = 30;
export const RSI_OVERBOUGHT = 70;
export const FAVORITES_KEY = 'quentra_market_favorites';
export const DEFAULT_FAVORITES = ['BTCUSDT', 'ETHUSDT', 'SOLUSDT'];

const isNum = (v) => typeof v === 'number' && Number.isFinite(v);

/** "$0.00000378": as many decimals as the pair trades in on Binance. */
export function fmtMarketPrice(v, decimals = 2) {
  if (!isNum(v)) return '—';
  const d = Math.min(12, Math.max(0, decimals));
  return `$${v.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d })}`;
}

/** "+1.20%" / "−3.10%". Rounds first, so −0.001 is "0.00%", never "−0.00%". */
export function fmtChange(v) {
  if (!isNum(v)) return '—';
  const r = Number(v.toFixed(2));
  return `${r > 0 ? '+' : r < 0 ? '−' : ''}${Math.abs(r).toFixed(2)}%`;
}

export function changeClass(v) {
  if (!isNum(v)) return 'text-apple-dim';
  const r = Number(v.toFixed(2));
  return r > 0 ? 'text-apple-green' : r < 0 ? 'text-apple-red' : 'text-apple-muted';
}

/** "$1.24B", "$914.9M", "$85.1K", "$930". */
export function fmtVolume(v) {
  if (!isNum(v)) return '—';
  if (v >= 999.95e6) return `$${(v / 1e9).toFixed(2)}B`;
  if (v >= 999.95e3) return `$${(v / 1e6).toFixed(1)}M`;
  if (v >= 999.5) return `$${(v / 1e3).toFixed(1)}K`;
  return `$${Math.round(v)}`;
}

/** Case-insensitive match on "sol", "SOLUSDT", "sol/usdt". Base-name prefix matches rank first. */
export function searchCoins(coins, query) {
  const q = String(query || '').toUpperCase().replace(/[^A-Z0-9]/g, '');
  if (!q) return coins;
  const rank = (c) => (c.base === q || c.symbol === q ? 0 : c.symbol.startsWith(q) ? 1 : c.symbol.includes(q) ? 2 : -1);
  return coins.map((c) => [rank(c), c]).filter(([r]) => r >= 0).sort((a, b) => a[0] - b[0]).map(([, c]) => c);
}

export const FILTERS = ['all', 'favorites', 'gainers', 'losers', 'oversold', 'overbought'];
const last = (v, dir) => (isNum(v) ? v : dir * Infinity);

/** Filter and order the list. Every filter except gainers/losers/RSI keeps volume order. */
export function filterCoins(coins, filter, favorites = new Set()) {
  const byVolume = (a, b) => last(b.volume, -1) - last(a.volume, -1);
  switch (filter) {
    case 'favorites': return coins.filter((c) => favorites.has(c.symbol)).sort(byVolume);
    case 'gainers': return coins.filter((c) => c.change > 0).sort((a, b) => b.change - a.change);
    case 'losers': return coins.filter((c) => c.change < 0).sort((a, b) => a.change - b.change);
    case 'oversold': return coins.filter((c) => isNum(c.rsi) && c.rsi <= RSI_OVERSOLD).sort((a, b) => a.rsi - b.rsi);
    case 'overbought': return coins.filter((c) => isNum(c.rsi) && c.rsi >= RSI_OVERBOUGHT).sort((a, b) => b.rsi - a.rsi);
    default: return [...coins].sort(byVolume);
  }
}

/** Sort by a column; coins without a value always stay at the bottom. */
export function sortCoins(coins, key, dir = 'desc') {
  const s = dir === 'asc' ? 1 : -1;
  return [...coins].sort((a, b) => {
    const x = a[key], y = b[key];
    if (typeof x === 'string' && typeof y === 'string') return s * x.localeCompare(y);
    if (!isNum(x) || !isNum(y)) return isNum(x) ? -1 : isNum(y) ? 1 : 0;
    return s * (x - y);
  });
}

/** Favorites from storage: known-shaped symbols only; the defaults on first use or bad data. */
export function parseFavorites(raw) {
  try {
    const v = JSON.parse(raw);
    if (Array.isArray(v)) return new Set(v.filter((s) => typeof s === 'string' && /^[A-Z0-9]{1,30}$/.test(s)));
  } catch { /* fall through */ }
  return new Set(DEFAULT_FAVORITES);
}

/** SVG polyline points for a sparkline, or null with fewer than two values. */
export function sparkPoints(values, w, h, pad = 2) {
  const v = (values || []).filter(isNum);
  if (v.length < 2) return null;
  const lo = Math.min(...v), hi = Math.max(...v), span = hi - lo;
  return v.map((x, i) => `${((i / (v.length - 1)) * w).toFixed(1)},${(span ? h - pad - ((x - lo) / span) * (h - 2 * pad) : h / 2).toFixed(1)}`).join(' ');
}

/** Newer bars replace or extend older ones; result is sorted and unique by time. */
export function mergeCandles(current, incoming) {
  if (!incoming?.length) return current;
  const map = new Map(current.map((c) => [c.time, c]));
  incoming.forEach((c) => map.set(c.time, c));
  return [...map.values()].sort((a, b) => a.time - b.time);
}

/** Binance kline stream message -> { symbol, interval, candle } or null. */
export function parseKlineMessage(raw) {
  try {
    const k = (typeof raw === 'string' ? JSON.parse(raw) : raw)?.k;
    if (!k) return null;
    const candle = { time: Math.floor(k.t / 1000), open: +k.o, high: +k.h, low: +k.l, close: +k.c, volume: +k.v };
    return Object.values(candle).every(Number.isFinite) ? { symbol: k.s, interval: k.i, candle } : null;
  } catch {
    return null;
  }
}

/** Close of candle `i` against the close before it: { pct, diff }, or null for the first candle. */
export function candleChange(candles, i) {
  const close = candles[i]?.close, before = candles[i - 1]?.close;
  return isNum(close) && isNum(before) && before > 0 ? { pct: (close / before - 1) * 100, diff: close - before } : null;
}

/** "+$203.10" / "−$0.00012" */
export function fmtPriceDiff(v, decimals = 2) {
  if (!isNum(v)) return '—';
  const text = fmtMarketPrice(Math.abs(v), decimals);
  return `${/[1-9]/.test(text) ? (v > 0 ? '+' : '−') : ''}${text}`;
}

/** Simple moving average of the closes, aligned to the candles. */
export function movingAverage(candles, period) {
  const out = [];
  let sum = 0;
  candles.forEach((c, i) => {
    sum += c.close;
    if (i >= period) sum -= candles[i - period].close;
    if (i >= period - 1) out.push({ time: c.time, value: sum / period });
  });
  return out;
}

/** Today's change and the 24h range moved along with a newer live price, so the header and the chart never disagree. */
export function withLivePrice(coin, livePrice) {
  if (!coin || !isNum(livePrice) || livePrice <= 0) return coin;
  const open = isNum(coin.change) && coin.change > -100 ? coin.price / (1 + coin.change / 100) : null;
  return {
    ...coin,
    price: livePrice,
    change: open ? (livePrice / open - 1) * 100 : coin.change,
    high: isNum(coin.high) ? Math.max(coin.high, livePrice) : coin.high,
    low: isNum(coin.low) ? Math.min(coin.low, livePrice) : coin.low,
  };
}

/** Decimals for a price whose tick size is not known yet: about four significant digits. */
export function guessDecimals(price) {
  if (!isNum(price) || price <= 0 || price >= 100) return 2;
  return Math.min(8, 3 - Math.floor(Math.log10(price)));
}
