// Portfolio dashboard: data contract helpers, calendar/heatmap maths and the
// demo dataset. The demo uses the same shape as the backend portfolio report
// (backend/portfolio_report.py) so the page can switch to live data without
// changing any component.

const isNum = (v) => typeof v === 'number' && Number.isFinite(v);
const DAY_MS = 86_400_000;

/** "$48,215.40" / "−$96.30"; `sign` forces a leading + on positives. */
export function fmtUsd(v, { digits = 2, sign = false } = {}) {
  if (!isNum(v)) return '—';
  const s = v < 0 ? '−' : sign && v > 0 ? '+' : '';
  return `${s}$${Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;
}

/** "+8.83%" / "−0.3%". */
export function fmtPctSigned(v, digits = 2) {
  if (!isNum(v)) return '—';
  const s = v < 0 ? '−' : v > 0 ? '+' : '';
  return `${s}${Math.abs(v).toFixed(digits)}%`;
}

/** Compact USD for tight cells: $1.2k, $15k, $1.3M. */
export function fmtUsdCompact(v) {
  if (!isNum(v)) return '—';
  const a = Math.abs(v), s = v < 0 ? '−' : v > 0 ? '+' : '';
  if (a >= 1e6) return `${s}$${(a / 1e6).toFixed(1)}M`;
  if (a >= 1e4) return `${s}$${Math.round(a / 1e3)}k`;
  if (a >= 1e3) return `${s}$${(a / 1e3).toFixed(1)}k`;
  return `${s}$${Math.round(a)}`;
}

// Months/days follow WIB (UTC+7), the terminal's display time zone. Dates built
// with Date.UTC(y, m, 1) stay in the same month after the +7h shift.
const WIB_MS = 7 * 3600 * 1000;
export const monthKey = (d) => {
  const w = new Date(d.getTime() + WIB_MS);
  return `${w.getUTCFullYear()}-${String(w.getUTCMonth() + 1).padStart(2, '0')}`;
};

/** Shift a 'YYYY-MM' key by n months. */
export function shiftMonth(key, n) {
  const [y, m] = key.split('-').map(Number);
  const d = new Date(Date.UTC(y, m - 1 + n, 1));
  return monthKey(d);
}

export function monthLabel(key) {
  const [y, m] = key.split('-').map(Number);
  return new Date(Date.UTC(y, m - 1, 1)).toLocaleDateString('en-US', { month: 'long', year: 'numeric', timeZone: 'UTC' });
}

/**
 * Monday-first calendar grid for a month: an array of weeks, each 7 cells of
 * either null (padding) or the day object from `days` (matched by date).
 */
export function calendarWeeks(monthKeyStr, days = []) {
  const [y, m] = monthKeyStr.split('-').map(Number);
  const first = new Date(Date.UTC(y, m - 1, 1));
  const daysInMonth = new Date(Date.UTC(y, m, 0)).getUTCDate();
  const lead = (first.getUTCDay() + 6) % 7; // Monday = 0
  const byDate = new Map(days.map((d) => [d.date, d]));
  const cells = Array(lead).fill(null);
  for (let d = 1; d <= daysInMonth; d += 1) {
    const date = `${monthKeyStr}-${String(d).padStart(2, '0')}`;
    cells.push(byDate.get(date) || { date, pnl: 0, trades: 0, empty: true });
  }
  while (cells.length % 7) cells.push(null);
  const weeks = [];
  for (let i = 0; i < cells.length; i += 7) weeks.push(cells.slice(i, i + 7));
  return weeks;
}

/** 0..1 colour intensity for a PnL cell relative to the month's largest move. */
export function heatIntensity(value, maxAbs) {
  if (!isNum(value) || !value || !isNum(maxAbs) || maxAbs <= 0) return 0;
  return Math.min(1, Math.abs(value) / maxAbs);
}

/** Summary of a month of daily PnL rows (only days with activity count). */
export function summarizeDaily(days = []) {
  const active = days.filter((d) => !d.future && (d.trades || d.funding));
  const total = active.reduce((a, d) => a + d.pnl, 0);
  const best = active.reduce((a, d) => (!a || d.pnl > a.pnl ? d : a), null);
  const worst = active.reduce((a, d) => (!a || d.pnl < a.pnl ? d : a), null);
  return {
    total,
    activeDays: active.length,
    greenDays: active.filter((d) => d.pnl > 0).length,
    redDays: active.filter((d) => d.pnl < 0).length,
    best,
    worst,
    maxAbs: active.reduce((a, d) => Math.max(a, Math.abs(d.pnl)), 0),
  };
}

/** SVG polyline points for a numeric series inside a w×h box (top padding pt). */
export function linePoints(values, w, h, { min, max, pt = 4 } = {}) {
  const vals = values.filter(isNum);
  if (!vals.length) return '';
  const lo = isNum(min) ? min : Math.min(...vals);
  const hi = isNum(max) ? max : Math.max(...vals);
  const span = hi - lo || 1;
  const n = values.length;
  return values
    .map((v, i) => `${((i / Math.max(1, n - 1)) * w).toFixed(1)},${(pt + (1 - (v - lo) / span) * (h - pt)).toFixed(1)}`)
    .join(' ');
}

/** Drawdown series (≤ 0, in %) of an equity curve. */
export function drawdowns(values) {
  let peak = -Infinity;
  return values.map((v) => {
    peak = Math.max(peak, v);
    return peak > 0 ? (v / peak - 1) * 100 : 0;
  });
}

// ------------------------------------------------------------------ demo data
function rng(seed) {
  let s = seed;
  return () => (s = (s * 16807) % 2147483647) / 2147483647;
}

/**
 * Deterministic demo portfolio (Option A design). `now` defaults to the real
 * clock; tests pass a fixed date.
 */
export function demoPortfolio(now = new Date()) {
  const r = rng(7);
  const nowMs = now.getTime();
  const N = 180;
  const series = [];
  let e = 30000, b = 30000;
  for (let i = 0; i < N; i += 1) {
    const btc = (r() - 0.53) * 0.045 - (i > 120 ? 0.004 : 0);
    b *= 1 + btc;
    e *= 1 + (i < 120 ? btc * 0.55 + 0.0016 : -btc * 0.35 + 0.0012) + (r() - 0.5) * 0.006;
    series.push({ t: nowMs - (N - 1 - i) * DAY_MS, value: e, btc: b });
  }
  const scale = 48215.4 / series[N - 1].value;
  series.forEach((p) => { p.value *= scale; });
  const btc0 = series[0].btc;
  series.forEach((p) => { p.btc_pct = (p.btc / btc0 - 1) * 100; p.btc_value = (p.btc / btc0) * series[0].value; delete p.btc; });

  // daily PnL: the current month (up to today) and the 11 before it
  const daily = {};
  let month = monthKey(now);
  for (let k = 0; k < 12; k += 1) {
    const [y, m] = month.split('-').map(Number);
    const dim = new Date(Date.UTC(y, m, 0)).getUTCDate();
    const dr = rng(100 + y * 12 + m);
    const days = [];
    for (let d = 1; d <= dim; d += 1) {
      const date = `${month}-${String(d).padStart(2, '0')}`;
      const t = Date.UTC(y, m - 1, d);
      const future = t > nowMs;
      const traded = !future && dr() < 0.62;
      const pnl = traded ? Math.round((dr() - 0.44) * 900 * 100) / 100 : 0;
      const fees = traded ? Math.round(dr() * 12 * 100) / 100 : 0;
      const funding = traded ? Math.round((dr() - 0.4) * 6 * 100) / 100 : 0;
      const trades = traded ? 1 + Math.floor(dr() * 3) : 0;
      days.push({ date, pnl, fees, funding, trades, future, ...demoDayOrders(t, pnl, fees, funding, trades, dr) });
    }
    daily[month] = { month, days };
    month = shiftMonth(month, -1);
  }

  return {
    source: 'demo',
    as_of: nowMs,
    wallet: { network: 'Hyperliquid', address: '0x7a3f…9c21', agent: { active: true, expires_days: 162 } },
    account: { value: 48215.4, deposits: 30000, margin_used: 15236.07, margin_usage_pct: 31.6, leverage: 1.4, unrealized_pnl: 2058.41, withdrawable: 32979.33 },
    period: { name: 'month', pnl: 3912.18, return_pct: 8.83, realized_pnl: 1853.77, closed_trades: 14, win_rate_pct: 57, btc_return_pct: -18.6, vs_btc_pct: 27.4, max_drawdown_pct: -9.4, sharpe: 2.1, best_day_pct: 4.8, worst_day_pct: -3.1, series },
    positions: [
      { coin: 'BTC', side: 'SHORT', size: 0.12, entry: 58728.64, mark: 43250.0, leverage: 2, leverage_type: 'isolated', liquidation: 86940, liq_distance_pct: 101, unrealized_pnl: 1857.24, roe_pct: 26.4, funding_since_open: 31.4, algo: 'Aurelis Short' },
      { coin: 'ETH', side: 'LONG', size: 4.2, entry: 1512.1, mark: 1560.05, leverage: 2, leverage_type: 'isolated', liquidation: 768.2, liq_distance_pct: 51, unrealized_pnl: 201.17, roe_pct: 3.2, funding_since_open: -4.1, algo: 'Aurelis' },
    ],
    exposure: { long: 6552.21, short: 5190.0, net: -3320, gross: 11722 },
    automation: [
      { id: 'pippo-30m-alpha-short', name: 'Aurelis Short', asset: 'BTC', color: '--apple-purple', alloc_pct: 34, leverage: 2, status: 'In position', tone: 'green', note: 'Trailing stop → $45,460.92', enabled: true, experimental: true, pnl_30d: 1857.2 },
      { id: 'pippo-30m-alpha', name: 'Aurelis', asset: 'ETH', color: '--apple-blue', alloc_pct: 22, leverage: 2, status: 'In position', tone: 'green', note: 'Long 4.2 ETH @ $1,512.10', enabled: true, pnl_30d: 201.2 },
      { id: 'pippo-30m-alpha-v2', name: 'Aurelis V2', asset: 'BTC', color: '--apple-cyan', alloc_pct: 18, leverage: 2, status: 'Blocked · momentum', tone: 'orange', note: '30-day change −22% (limit −10%)', enabled: true, pnl_30d: -96.3 },
      { id: 'pippo-1h-enhanced', name: 'Elaris', asset: 'BTC', color: '--apple-green', alloc_pct: 14, leverage: 1, status: 'Watching', tone: 'muted', note: 'Next trigger $55,059', enabled: true, pnl_30d: -74.8 },
      { id: 'pure-macro-weekly-ma55', name: 'Mavora', asset: 'BTC', color: '--apple-orange', alloc_pct: 12, leverage: 1, status: 'Paused', tone: 'dim', note: 'Paused by you', enabled: false, pnl_30d: 0 },
    ],
    activity: [
      { kind: 'stop', tone: '--apple-purple', title: 'Trailing stop moved to $45,460.92', detail: 'Aurelis Short · BTC-PERP', ago_ms: 2 * 3600e3 },
      { kind: 'open', tone: '--apple-green', title: 'Opened long 4.20 ETH @ $1,512.10', detail: 'Aurelis · market (IOC) filled · fee $3.18', ago_ms: 6 * 3600e3 },
      { kind: 'block', tone: '--apple-orange', title: 'Entry blocked: 30-day change −22% (limit −10%)', detail: 'Aurelis V2 · BTC', ago_ms: 9 * 3600e3 },
      { kind: 'close', tone: '--apple-green', title: 'Closed short 0.11 BTC +18.8%', detail: 'Aurelis Short · trailing stop · +$1,102.40', ago_ms: 14 * DAY_MS },
      { kind: 'open', tone: '--apple-red', title: 'Opened short 0.12 BTC @ $58,728.64', detail: 'Aurelis Short · market (IOC) filled', ago_ms: 7 * DAY_MS },
      { kind: 'deposit', tone: '--apple-cyan', title: 'Deposit 10,000 USDC', detail: 'Arbitrum → Hyperliquid', ago_ms: 21 * DAY_MS },
    ],
    monthly: [3.1, -1.8, 5.4, -0.6, 2.2, 7.9, -2.4, 0.8, -3.6, 4.1, 6.2, 8.8].map((v, i) => ({ month: shiftMonth(monthKey(now), i - 11), return_pct: v })),
    costs: { fees: -212.4, funding: 38.15, fee_rate_pct: 0.035 },
    daily,
  };
}

const DEMO_ALGOS = [['BTC', 'Aurelis Short', 43250], ['ETH', 'Aurelis', 1560], ['BTC', 'Kairon', 44100], ['ETH', null, 1548]];

/** Demo orders for one day whose realized PnL, fees and funding add up to the day's PnL. */
function demoDayOrders(dayStartUtc, pnl, fees, funding, trades, dr) {
  if (!trades) return { orders: [], funding_by_coin: [] };
  const realized = pnl + fees - funding;
  const orders = [];
  const closes = Math.max(1, Math.ceil(trades / 2));
  let left = realized;
  for (let k = 0; k < trades; k += 1) {
    const [coin, algo, px0] = DEMO_ALGOS[Math.floor(dr() * DEMO_ALGOS.length)];
    const isClose = k < closes;
    const long = dr() < 0.6;
    const closedPnl = !isClose ? 0 : k === closes - 1 ? left : Math.round(realized / closes * 100) / 100;
    left -= closedPnl;
    const size = coin === 'BTC' ? Math.round((0.02 + dr() * 0.1) * 1000) / 1000 : Math.round((0.5 + dr() * 3) * 100) / 100;
    const price = Math.round(px0 * (1 + (dr() - 0.5) * 0.04) * 100) / 100;
    const time = dayStartUtc - 7 * 3600e3 + Math.floor((2 + dr() * 20) * 3600e3);
    const fee = Math.round(fees / trades * 100) / 100;
    orders.push({
      oid: Math.floor(dr() * 1e9), time, last_time: time, coin, dir: `${isClose ? 'Close' : 'Open'} ${long ? 'Long' : 'Short'}`,
      side: (isClose ? !long : long) ? 'BUY' : 'SELL', size, price, notional: size * price, fee, closed_pnl: closedPnl,
      net: closedPnl - fee, fills: 1 + Math.floor(dr() * 2), taker: dr() < 0.8, liquidation: false, kind: isClose ? 'close' : 'open', algo,
    });
  }
  orders.sort((a, b) => a.time - b.time);
  return { orders, funding_by_coin: funding ? [{ coin: orders[0].coin, usdc: funding, payments: 1 + Math.floor(dr() * 20) }] : [] };
}

// ------------------------------------------------------------- day detail

/** Exchange time (ms) as a WIB clock time, e.g. "14:05:32". */
export function fmtWibTime(ms) {
  const d = new Date(Number(ms) + WIB_MS);
  return [d.getUTCHours(), d.getUTCMinutes(), d.getUTCSeconds()].map((v) => String(v).padStart(2, '0')).join(':');
}

/** Totals for one calendar day of the daily PnL report. */
export function dayBreakdown(day = {}) {
  const orders = day.orders || [];
  const closes = orders.filter((o) => o.kind !== 'open');
  const realized = day.realized ?? closes.reduce((a, o) => a + (o.closed_pnl || 0), 0);
  const fees = day.fees ?? orders.reduce((a, o) => a + (o.fee || 0), 0);
  const funding = day.funding || 0;
  const sum = (list) => list.reduce((a, o) => a + (o.net || 0), 0);
  return {
    realized, fees, funding, net: day.pnl ?? realized - fees + funding,
    orders: orders.length, opens: orders.length - closes.length, closes: closes.length,
    wins: closes.filter((o) => o.net > 0).length, losses: closes.filter((o) => o.net < 0).length,
    volume: orders.reduce((a, o) => a + (o.notional ?? (o.size || 0) * (o.price || 0)), 0),
    algoNet: sum(orders.filter((o) => o.algo)), manualNet: sum(orders.filter((o) => !o.algo)),
    coins: [...new Set(orders.map((o) => o.coin))],
  };
}

/** The nearest earlier (dir < 0) or later (dir > 0) day with trades or funding, or null. */
export function stepActiveDay(days = [], date, dir) {
  const active = days.filter((d) => !d.future && (d.trades || d.funding)).map((d) => d.date);
  if (dir < 0) return [...active].reverse().find((d) => d < date) || null;
  return active.find((d) => d > date) || null;
}

// ------------------------------------------------------------- live adapter
const ALGO_SLOTS = [
  { id: 'pippo-30m-alpha-short', name: 'Aurelis Short', asset: 'BTC', color: '--apple-purple', experimental: true },
  { id: 'pippo-30m-alpha', name: 'Aurelis', asset: 'ETH', color: '--apple-blue' },
  { id: 'pippo-30m-alpha-v2', name: 'Aurelis V2', asset: 'BTC', color: '--apple-cyan' },
  { id: 'pippo-1h-enhanced', name: 'Elaris', asset: 'BTC', color: '--apple-green' },
  { id: 'pure-macro-weekly-ma55', name: 'Mavora', asset: 'BTC', color: '--apple-orange' },
];

/** Equity series of one period: trading equity (start value + PnL, so deposits
 *  and withdrawals don't show up as gains) and the BTC hold benchmark. */
function liveSeries(period) {
  const v0 = period?.start_value;
  return (period?.series || []).map((p) => ({
    t: p.t,
    value: isNum(v0) ? v0 + p.pnl : p.value,
    btc_pct: p.btc_pct,
    btc_value: isNum(v0) && isNum(p.btc_pct) ? v0 * (1 + p.btc_pct / 100) : null,
  }));
}

function liveActivity(rows, nowMs) {
  return (rows || []).map((a) => {
    const dir = String(a.dir || '');
    const opening = /^open/i.test(dir);
    const closing = /^close/i.test(dir);
    const tone = opening ? (/short/i.test(dir) ? '--apple-red' : '--apple-green')
      : closing ? (a.closed_pnl >= 0 ? '--apple-green' : '--apple-red') : '--apple-orange';
    return {
      kind: opening ? 'open' : closing ? 'close' : 'stop',
      tone,
      title: `${dir || a.side} ${a.size} ${a.coin} @ ${fmtUsd(a.price)}`,
      detail: closing
        ? `PnL ${fmtUsd(a.closed_pnl, { sign: true })} · fee ${fmtUsd(a.fee)}`
        : `fee ${fmtUsd(a.fee)}${a.fills > 1 ? ` · ${a.fills} fills` : ''}`,
      ago_ms: Math.max(0, nowMs - a.time),
    };
  });
}

/**
 * Backend report (backend/portfolio_report.py) -> dashboard model. Fields the
 * exchange cannot know yet (algo allocation, per-algo PnL) are left empty
 * rather than invented.
 */
export function fromHyperliquidReport(report, nowMs = Date.now()) {
  const d = report.daily || {};
  const month = report.period || {};
  const closed = d.closed_trades ?? 0;
  const periods = {};
  for (const [k, p] of Object.entries(report.periods || {})) periods[k] = { ...p, series: liveSeries(p) };
  return {
    source: 'live',
    network: report.network,
    as_of: report.as_of,
    account: report.account,
    period: {
      ...month,
      series: liveSeries(month),
      realized_pnl: d.realized ?? 0,
      closed_trades: closed,
      win_rate_pct: closed ? Math.round(((d.winning_trades ?? 0) / closed) * 100) : null,
      sharpe: null,
    },
    periods,
    positions: report.positions || [],
    exposure: report.exposure || { long: 0, short: 0 },
    automation: ALGO_SLOTS.map((a) => ({
      ...a, alloc_pct: 0, leverage: 1, enabled: false, status: 'Not live yet', tone: 'dim',
      note: 'Order execution arrives in the next stage', pnl_30d: null,
    })),
    activity: liveActivity(report.activity, nowMs),
    monthly: report.monthly || [],
    costs: { fees: -(d.fees ?? 0), funding: d.funding ?? 0, fee_rate_pct: null },
    daily: d.month ? { [d.month]: { month: d.month, days: d.days || [] } } : {},
  };
}

/** The last `n` month keys up to and including `now`'s month, oldest first. */
export function recentMonths(now = new Date(), n = 12) {
  const cur = monthKey(now);
  return Array.from({ length: n }, (_, i) => shiftMonth(cur, i - (n - 1)));
}
