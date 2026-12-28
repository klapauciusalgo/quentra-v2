// Pure Screener logic (unit-tested in ScreenerDashboard.test.js).
import { RSI_OVERBOUGHT, RSI_OVERSOLD, filterCoins, searchCoins, sortCoins } from '../../utils/markets.js';
import { applyConditions, findBtc } from './ScreenerConditions.js';

export const PAGE_SIZE = 50;
export const MIN_CARD_VOLUME = 1e6;

const isNum = (v) => typeof v === 'number' && Number.isFinite(v);

/** The order each filter starts in. */
export const NATURAL_SORT = {
  all: { key: 'volume', dir: 'desc' },
  favorites: { key: 'volume', dir: 'desc' },
  gainers: { key: 'change', dir: 'desc' },
  losers: { key: 'change', dir: 'asc' },
  oversold: { key: 'rsi', dir: 'asc' },
  overbought: { key: 'rsi', dir: 'desc' },
};

export const SORT_OPTIONS = [
  { key: 'volume', label: '24h volume' },
  { key: 'change', label: '24h change' },
  { key: 'rsi', label: 'RSI 14' },
  { key: 'trendScore', label: 'Trend' },
  { key: 'btc7', label: '7D vs BTC' },
  { key: 'price', label: 'Price' },
  { key: 'base', label: 'Coin name' },
];

export const defaultDir = (key) => (key === 'base' ? 'asc' : 'desc');

/** The sort shown as active. null while a search is ordered by best match. */
export const activeSort = (sort, filter, query) => sort || (query.trim() ? null : NATURAL_SORT[filter]);

/** Click on a header: flip the active column, otherwise start the new one in its default direction. */
export const nextSort = (active, key) => (
  active?.key === key ? { key, dir: active.dir === 'asc' ? 'desc' : 'asc' } : { key, dir: defaultDir(key) }
);

/** Rows for the current tab, conditions, search and sort. Without a chosen sort the tab (or search) order stays. */
export function selectCoins(coins, { filter, favorites, query, sort, screen = null, btc = findBtc(coins) }) {
  const pool = screen ? applyConditions(coins, screen, btc) : coins;
  const rows = searchCoins(filterCoins(pool, filter, favorites), query);
  // The RSI column can show another timeframe than the 4H of the tabs: sort by what is shown.
  return sort ? sortCoins(rows, sort.key === 'rsi' && rows[0] && 'rsiShown' in rows[0] ? 'rsiShown' : sort.key, sort.dir) : rows;
}

/** Same rows in the same order with fresh values; coins that left the list are dropped. */
export function keepOrder(symbols, coins) {
  const bySymbol = new Map(coins.map((c) => [c.symbol, c]));
  return symbols.map((s) => bySymbol.get(s)).filter(Boolean);
}

/** The coin of each card, or null. Thin markets count only when nothing reaches the minimum volume. */
export function pickHighlights(coins) {
  const liquid = coins.filter((c) => c.volume >= MIN_CARD_VOLUME);
  const pool = liquid.length ? liquid : coins;
  const best = (list, better) => list.reduce((a, c) => (a && !better(c, a) ? a : c), null);
  return {
    gainer: best(pool.filter((c) => c.change > 0), (c, a) => c.change > a.change),
    loser: best(pool.filter((c) => c.change < 0), (c, a) => c.change < a.change),
    traded: best(coins.filter((c) => isNum(c.volume)), (c, a) => c.volume > a.volume),
    rsi: best(pool.filter((c) => isNum(c.rsi)), (c, a) => c.rsi < a.rsi),
  };
}

/** True until the server has finished its first RSI run. */
export const isRsiPending = (data) => data.rsi_as_of == null || !data.coins.some((c) => isNum(c.rsi));

export const rsiZone = (rsi) => (!isNum(rsi) ? null : rsi <= RSI_OVERSOLD ? 'Oversold' : rsi >= RSI_OVERBOUGHT ? 'Overbought' : null);

/** What to say when the list is empty; `action` is the button: clear the search or show all coins. */
export function emptyState({ filter, query, rsiPending, screen = null, loading = false }) {
  const q = query.trim();
  if (screen?.conditions.length) {
    const many = screen.conditions.length > 1 && screen.match === 'all';
    return {
      title: q ? `No match for “${q}” with your conditions` : `No coin matches ${many ? 'all your conditions' : 'your conditions'}`,
      text: loading ? 'EMA data is still loading, so matches may appear in a few minutes.'
        : many ? 'Remove a condition, or choose “Any” so that one match is enough.' : 'Try another value or timeframe.',
      action: 'conditions',
    };
  }
  if (q) {
    return filter === 'all'
      ? { title: `No coin matches “${q}”`, text: 'Check the spelling or try the ticker, like SOL.', action: 'clear' }
      : { title: `No match for “${q}” in this filter`, text: 'The coin may be in the full list.', action: 'all' };
  }
  switch (filter) {
    case 'favorites': return { title: 'No favorites yet', text: 'Tap the star next to a coin to keep it here.', action: 'all' };
    case 'gainers': return { title: 'No gainers right now', text: 'No coin is up over the last 24 hours.', action: 'all' };
    case 'losers': return { title: 'No losers right now', text: 'No coin is down over the last 24 hours.', action: 'all' };
    case 'oversold':
    case 'overbought':
      if (rsiPending) return { title: 'RSI is still being calculated', text: 'This list fills in by itself in a few minutes.', action: 'all' };
      return filter === 'oversold'
        ? { title: 'No oversold coins right now', text: `No coin has a 4H RSI of ${RSI_OVERSOLD} or lower.`, action: 'all' }
        : { title: 'No overbought coins right now', text: `No coin has a 4H RSI of ${RSI_OVERBOUGHT} or higher.`, action: 'all' };
    default: return { title: 'No coins to show', text: 'The list fills in by itself when Binance sends data.', action: null };
  }
}

const FIELDS = ['symbol', 'price', 'change', 'high', 'low', 'volume', 'decimals', 'rsi', 'rsiShown', 'trend', 'btc7'];

/** True when a row would look the same, so a refresh can skip it. */
export function sameCoin(a, b) {
  if (a === b) return true;
  if (FIELDS.some((f) => a[f] !== b[f])) return false;
  if (a.spark === b.spark) return true;
  return !!a.spark && !!b.spark && a.spark.length === b.spark.length && a.spark.every((v, i) => v === b.spark[i]);
}

/** "just now", "12 min ago", "3 h ago" for a unix time in seconds. */
export function agoLabel(sec, nowMs = Date.now()) {
  if (!isNum(sec)) return null;
  const min = Math.floor((nowMs / 1000 - sec) / 60);
  if (min < 1) return 'just now';
  return min < 60 ? `${min} min ago` : `${Math.floor(min / 60)} h ago`;
}
