// Screener conditions: what the user can filter on (pure, unit-tested in ScreenerConditions.test.js).
// Data per coin (GET /api/markets/coins?signals=1):
//   tf[timeframe] = [distance to EMA 25, 50, 111 in %, candles since the cross 25, 50, 111, RSI 14] or null
import { MARKET_TIMEFRAMES } from '../../utils/markets.js';

export const EMA_PERIODS = [25, 50, 111];
export const TIMEFRAMES = MARKET_TIMEFRAMES.map((t) => t.id);
export const DEFAULT_RSI_TF = '4h';
export const MAX_CONDITIONS = 12;
export const MAX_SAVED = 20;
export const STORAGE_KEY = 'quentra_screener_filters';
export const WITHIN = [1, 3, 5, 10, 20];
export const DAYS = [7, 30];

const isNum = (v) => typeof v === 'number' && Number.isFinite(v);
export const tfLabel = (id) => MARKET_TIMEFRAMES.find((t) => t.id === id)?.label ?? id;

/** Distance to an EMA in %, null while the coin has too little history. */
export const emaGap = (coin, tf, ema) => coin.tf?.[tf]?.[EMA_PERIODS.indexOf(ema)] ?? null;
export const emaAge = (coin, tf, ema) => coin.tf?.[tf]?.[3 + EMA_PERIODS.indexOf(ema)] ?? null;
export const rsiOn = (coin, tf) => coin.tf?.[tf]?.[6] ?? (tf === DEFAULT_RSI_TF ? coin.rsi ?? null : null);
/** Performance against BTC in percent: +5 means 5% better than BTC. */
export function versusBtc(coin, btc, days) {
  const own = coin[`change${days}`], ref = btc?.[`change${days}`];
  return isNum(own) && isNum(ref) && ref > -100 ? ((1 + own / 100) / (1 + ref / 100) - 1) * 100 : null;
}

const oneOf = (list, v, fallback) => (list.includes(v) ? v : fallback);
/** A number typed by the user: '' and '-' stay as typed and count as "not filled in". */
const typed = (v, low, high) => {
  if (v === '' || v === '-' || v == null) return '';
  const n = Number(v);
  return Number.isFinite(n) ? Math.min(high, Math.max(low, n)) : '';
};

/** Every kind of condition: its defaults, how it is cleaned, and its test (true, false, or null = unknown). */
export const KINDS = {
  ema: {
    label: 'EMA', hint: 'Price above or below EMA 25, 50 or 111',
    make: () => ({ kind: 'ema', op: 'above', ema: 50, tf: '4h', within: 3 }),
    clean: (c) => ({ kind: 'ema', op: oneOf(['above', 'below', 'crossUp', 'crossDown'], c.op, 'above'), ema: oneOf(EMA_PERIODS, c.ema, 50), tf: oneOf(TIMEFRAMES, c.tf, '4h'), within: oneOf(WITHIN, c.within, 3) }),
    test: (c, coin) => {
      const gap = emaGap(coin, c.tf, c.ema);
      if (gap == null) return null;
      if (c.op === 'above') return gap > 0;
      if (c.op === 'below') return gap < 0;
      const age = emaAge(coin, c.tf, c.ema);
      // "within the last 3 candles" = the running candle and the two before it
      return (c.op === 'crossUp' ? gap > 0 : gap < 0) && age != null && age < c.within;
    },
    text: (c) => {
      const line = `EMA ${c.ema} on ${tfLabel(c.tf)}`;
      if (c.op === 'above' || c.op === 'below') return `Price ${c.op} ${line}`;
      return `Crossed ${c.op === 'crossUp' ? 'above' : 'below'} ${line} within ${c.within} ${c.within === 1 ? 'candle' : 'candles'}`;
    },
  },
  rsi: {
    label: 'RSI', hint: 'RSI 14 above or below the value you enter',
    make: () => ({ kind: 'rsi', op: 'below', value: 30, tf: '4h' }),
    clean: (c) => ({ kind: 'rsi', op: oneOf(['above', 'below'], c.op, 'below'), value: typed(c.value, 0, 100), tf: oneOf(TIMEFRAMES, c.tf, '4h') }),
    test: (c, coin) => {
      const rsi = rsiOn(coin, c.tf);
      return rsi == null ? null : c.op === 'above' ? rsi > c.value : rsi < c.value;
    },
    text: (c) => `RSI 14 ${c.op} ${c.value === '' ? '…' : c.value} on ${tfLabel(c.tf)}`,
  },
  stack: {
    label: 'EMA order', hint: 'EMA 25, 50 and 111 lined up in one direction',
    make: () => ({ kind: 'stack', op: 'up', tf: '1d' }),
    clean: (c) => ({ kind: 'stack', op: oneOf(['up', 'down'], c.op, 'up'), tf: oneOf(TIMEFRAMES, c.tf, '1d') }),
    test: (c, coin) => {
      const [a, b, d] = EMA_PERIODS.map((n) => emaGap(coin, c.tf, n));
      if (a == null || b == null || d == null) return null;
      // A smaller distance means a higher average.
      return c.op === 'up' ? a < b && b < d : a > b && b > d;
    },
    text: (c) => `EMA ${c.op === 'up' ? '25 > 50 > 111' : '25 < 50 < 111'} on ${tfLabel(c.tf)}`,
  },
  btc: {
    label: 'vs BTC', hint: 'Return compared with BTC over 7 or 30 days',
    make: () => ({ kind: 'btc', op: 'above', value: 0, days: 7 }),
    clean: (c) => ({ kind: 'btc', op: oneOf(['above', 'below'], c.op, 'above'), value: typed(c.value, -100, 10000), days: oneOf(DAYS, c.days, 7) }),
    test: (c, coin, btc) => {
      const v = versusBtc(coin, btc, c.days);
      return v == null ? null : c.op === 'above' ? v > c.value : v < c.value;
    },
    text: (c) => `${c.days}D vs BTC ${c.op} ${c.value === '' ? '…' : `${c.value}%`}`,
  },
};

/** A condition whose number is still empty takes no part. */
export const isComplete = (c) => c.value !== '';
export const conditionText = (c) => KINDS[c.kind].text(c);
export const findBtc = (coins) => coins.find((c) => c.symbol === 'BTCUSDT') || null;

/** True when the coin passes. `match`: 'all' conditions or 'any' one of them. Missing data never passes. */
export function matches(coin, { match, conditions }, btc) {
  const active = conditions.filter(isComplete);
  if (!active.length) return true;
  const pass = (c) => KINDS[c.kind].test(c, coin, btc) === true;
  return match === 'any' ? active.some(pass) : active.every(pass);
}

export function applyConditions(coins, filter, btc = findBtc(coins)) {
  return filter.conditions.some(isComplete) ? coins.filter((c) => matches(c, filter, btc)) : coins;
}

/** For the builder: how many coins pass this one condition, and how many have too little data for it. */
export function countFor(condition, coins, btc = findBtc(coins)) {
  let pass = 0, unknown = 0;
  if (isComplete(condition)) {
    for (const coin of coins) {
      const r = KINDS[condition.kind].test(condition, coin, btc);
      if (r === true) pass += 1; else if (r == null) unknown += 1;
    }
  }
  return { pass, unknown };
}

export const PRESETS = [
  { name: 'Strong uptrend', match: 'all', conditions: [{ kind: 'ema', op: 'above', ema: 50, tf: '4h' }, { kind: 'ema', op: 'above', ema: 50, tf: '1d' }, { kind: 'stack', op: 'up', tf: '1d' }] },
  { name: 'Dip in an uptrend', match: 'all', conditions: [{ kind: 'ema', op: 'above', ema: 111, tf: '1d' }, { kind: 'rsi', op: 'below', value: 40, tf: '4h' }] },
  { name: 'Fresh breakout', match: 'any', conditions: [{ kind: 'ema', op: 'crossUp', ema: 50, tf: '4h', within: 3 }, { kind: 'ema', op: 'crossUp', ema: 50, tf: '1d', within: 3 }] },
  { name: 'Beating BTC', match: 'all', conditions: [{ kind: 'btc', op: 'above', value: 5, days: 7 }, { kind: 'btc', op: 'above', value: 10, days: 30 }] },
  { name: 'Downtrend', match: 'all', conditions: [{ kind: 'ema', op: 'below', ema: 50, tf: '4h' }, { kind: 'ema', op: 'below', ema: 50, tf: '1d' }, { kind: 'stack', op: 'down', tf: '1d' }] },
].map((p) => ({ ...p, conditions: p.conditions.map((c) => KINDS[c.kind].clean(c)) }));

const cleanFilter = (f) => ({
  match: f?.match === 'any' ? 'any' : 'all',
  conditions: (Array.isArray(f?.conditions) ? f.conditions : [])
    .filter((c) => c && Object.hasOwn(KINDS, c.kind)).slice(0, MAX_CONDITIONS).map((c) => KINDS[c.kind].clean(c)),
});
export const cleanName = (name) => String(name ?? '').replace(/\s+/g, ' ').trim().slice(0, 40);

/** Settings from storage; anything unknown falls back to its default. */
export function parseSettings(raw) {
  let v = null;
  try { v = JSON.parse(raw); } catch { /* defaults */ }
  const names = new Set();
  const saved = (Array.isArray(v?.saved) ? v.saved : [])
    .map((s) => ({ name: cleanName(s?.name), ...cleanFilter(s) }))
    .filter((s) => s.name && s.conditions.length && !names.has(s.name.toLowerCase()) && names.add(s.name.toLowerCase()))
    .slice(0, MAX_SAVED);
  return { ...cleanFilter(v), ema: oneOf(EMA_PERIODS, v?.ema, 50), hideStocks: v?.hideStocks === true, saved };
}

const key = (f) => JSON.stringify([f.conditions.length > 1 ? f.match : 'all', f.conditions]);
export const sameFilter = (a, b) => key(a) === key(b);

/** The saved list with this filter added; a filter with the same name is replaced. */
export function saveFilter(saved, name, { match, conditions }) {
  const clean = cleanName(name);
  const rest = saved.filter((s) => s.name.toLowerCase() !== clean.toLowerCase());
  return clean && conditions.length ? [...rest, { name: clean, match, conditions }].slice(-MAX_SAVED) : saved;
}

/** Sides of the five timeframes for one EMA: 1 above, -1 below, 0 no data. */
export const trendOf = (coin, ema) => TIMEFRAMES.map((tf) => Math.sign(emaGap(coin, tf, ema) ?? 0));

/** Share of coins above the EMA per timeframe. Tokenized stocks are not part of the crypto market. */
export function breadth(coins, ema) {
  const own = coins.filter((c) => !c.stock);
  return TIMEFRAMES.map((tf) => {
    const gaps = own.map((c) => emaGap(c, tf, ema)).filter((g) => g != null);
    const above = gaps.filter((g) => g > 0).length;
    return { tf, above, total: gaps.length, pct: gaps.length ? Math.round((above / gaps.length) * 100) : null };
  });
}

/** The RSI column follows the first RSI condition, so the table shows the number that was filtered on. */
export const rsiColumnTf = (conditions) => conditions.find((c) => c.kind === 'rsi' && isComplete(c))?.tf || DEFAULT_RSI_TF;

const oneDecimal = (v) => (v == null ? null : Math.round(v * 10) / 10 || 0);

/** Coins with the values of the chosen columns, ready to sort and show. */
export function withColumns(coins, { ema, rsiTf }) {
  const btc = findBtc(coins);
  return coins.map((c) => {
    const sides = trendOf(c, ema);
    const known = sides.some(Boolean);
    return {
      ...c,
      trend: known ? sides.join() : null,
      trendScore: known ? sides.reduce((a, b) => a + b, 0) : null,
      rsiShown: rsiOn(c, rsiTf),
      btc7: oneDecimal(versusBtc(c, btc, 7)),
    };
  });
}
