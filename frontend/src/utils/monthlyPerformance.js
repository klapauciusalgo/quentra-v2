// Month-by-month performance of an algo vs buy-and-hold and other algos.
// Months group trades by ENTRY month (same convention as the YoY table). An
// open position is marked to market (its live net_return_pct) and, when
// `includeOpen` is on, compounds into its entry month after the closed trades.

export const MONTH_LABELS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

function isClosed(trade) {
  return ['CLOSED', 'EXITED', 'FLAT'].includes(String(trade?.status || '').toUpperCase());
}

const OPEN_STATUSES = ['OPEN', 'RUNNING', 'ACTIVE', 'IN_POSITION'];

export function isOpenTrade(trade) {
  return OPEN_STATUSES.includes(String(trade?.status || '').toUpperCase())
    && Number.isFinite(Number(trade?.net_return_pct));
}

/** Open (marked-to-market) trades, oldest entry first. */
export function openTrades(trades = []) {
  return (Array.isArray(trades) ? trades : [])
    .filter(isOpenTrade)
    .slice()
    .sort((a, b) => String(a.entry_time).localeCompare(String(b.entry_time)));
}

function entryYm(trade) {
  const m = /^(\d{4})-(\d{2})/.exec(String(trade?.entry_time || ''));
  return m ? [Number(m[1]), Number(m[2])] : null;
}

/** Deepest peak-to-trough fall (%, <= 0) of compounded returns, starting from flat equity. */
export function drawdownPct(returnsPct = []) {
  let equity = 1;
  let peak = 1;
  let worst = 0;
  for (const r of returnsPct) {
    equity *= 1 + (Number(r) || 0) / 100;
    peak = Math.max(peak, equity);
    worst = Math.min(worst, equity / peak - 1);
  }
  return worst * 100;
}

/** Closed trades in the order their result was realised (exit time). */
export function closedByExit(trades = []) {
  return (Array.isArray(trades) ? trades : [])
    .filter(isClosed)
    .slice()
    .sort((a, b) => String(a.exit_time || a.entry_time).localeCompare(String(b.exit_time || b.entry_time)));
}

/** Closed trades by exit, then (optionally) open trades marked to market. */
function realisedThenOpen(trades = [], includeOpen = false) {
  return includeOpen ? [...closedByExit(trades), ...openTrades(trades)] : closedByExit(trades);
}

/** {year: drawdown%} for trades grouped by entry year (same grouping as the YoY table). */
export function yearlyDrawdowns(trades = [], includeOpen = false) {
  const byYear = new Map();
  for (const t of realisedThenOpen(trades, includeOpen)) {
    const ym = entryYm(t);
    if (!ym) continue;
    if (!byYear.has(ym[0])) byYear.set(ym[0], []);
    byYear.get(ym[0]).push(t.net_return_pct);
  }
  return Object.fromEntries([...byYear].map(([y, rs]) => [y, drawdownPct(rs)]));
}

function compoundPct(returnsPct) {
  if (returnsPct.length === 1) return Number(returnsPct[0]) || 0;
  return (returnsPct.reduce((acc, r) => acc * (1 + (Number(r) || 0) / 100), 1) - 1) * 100;
}

/**
 * {`${year}-${month}`: {ret, dd, trades, wins, losses, realized, open, openCount, openTrades}}.
 * trades/wins/losses count closed trades only; `ret` adds open positions when includeOpen.
 */
export function monthlyFromTrades(trades = [], includeOpen = false) {
  const buckets = new Map();
  const bucket = (t) => {
    const ym = entryYm(t);
    if (!ym) return null;
    const key = `${ym[0]}-${ym[1]}`;
    if (!buckets.has(key)) buckets.set(key, { returns: [], open: [], openTrades: [], wins: 0, losses: 0 });
    return buckets.get(key);
  };
  for (const t of closedByExit(trades)) {
    const b = bucket(t);
    if (!b) continue;
    const r = Number(t.net_return_pct) || 0;
    b.returns.push(r);
    if (r > 0) b.wins += 1; else b.losses += 1;
  }
  if (includeOpen) {
    for (const t of openTrades(trades)) {
      const b = bucket(t);
      if (!b) continue;
      b.open.push(Number(t.net_return_pct));
      b.openTrades.push(t);
    }
  }
  const out = {};
  for (const [key, b] of buckets) {
    const all = [...b.returns, ...b.open];
    out[key] = {
      ret: compoundPct(all),
      dd: drawdownPct(all),
      trades: b.returns.length,
      wins: b.wins,
      losses: b.losses,
      realized: b.returns.length ? compoundPct(b.returns) : null,
      open: b.open.length ? compoundPct(b.open) : null,
      openCount: b.open.length,
      openTrades: b.openTrades,
    };
  }
  return out;
}

export function availableYears(trades = [], market = []) {
  const years = new Set();
  for (const t of trades || []) {
    const ym = isClosed(t) || isOpenTrade(t) ? entryYm(t) : null;
    if (ym) years.add(ym[0]);
  }
  for (const m of market || []) years.add(Number(m.year));
  return [...years].filter(Number.isFinite).sort((a, b) => a - b);
}

/**
 * Twelve rows for one year plus a summary.
 * @param {Array} trades          this algo's trades
 * @param {Array} market          [{year, month, return_pct, partial}]
 * @param {number} year
 * @param {Array} compareAlgos    [{id, name, trades}]
 * @param {Date} now              months after `now` are "upcoming"
 * @param {boolean} includeOpen   mark open positions to market into their entry month
 */
export function buildMonthlyView(trades, market, year, compareAlgos = [], now = new Date(), includeOpen = false) {
  const mine = monthlyFromTrades(trades, includeOpen);
  const others = compareAlgos.map((a) => ({ id: a.id, name: a.name, data: monthlyFromTrades(a.trades) }));
  const bh = new Map((market || []).filter((m) => Number(m.year) === Number(year)).map((m) => [Number(m.month), m]));
  const nowYm = now.getUTCFullYear() * 12 + now.getUTCMonth();

  const rows = MONTH_LABELS.map((label, i) => {
    const month = i + 1;
    const key = `${year}-${month}`;
    const stats = mine[key] || null;
    const market_ = bh.get(month) || null;
    const upcoming = Number(year) * 12 + i > nowYm;
    const algoReturn = stats ? stats.ret : null;
    const compares = Object.fromEntries(others.map((o) => [o.id, o.data[key] ? o.data[key].ret : null]));
    const contenders = [['algo', algoReturn], ...Object.entries(compares)].filter(([, v]) => v !== null);
    const best = contenders.length > 1 ? contenders.reduce((a, b) => (b[1] > a[1] ? b : a))[0] : null;
    return {
      month,
      label,
      upcoming,
      partial: Boolean(market_?.partial),
      stats,
      algoReturn,
      bh: market_ ? Number(market_.return_pct) : null,
      dd: stats ? stats.dd : null,
      bhDd: market_ && market_.max_drawdown_pct !== undefined ? Number(market_.max_drawdown_pct) : null,
      vsBh: algoReturn !== null && market_ ? algoReturn - Number(market_.return_pct) : null,
      compares,
      best,
    };
  });

  const traded = rows.filter((r) => r.algoReturn !== null);
  const bhRows = rows.filter((r) => r.bh !== null);
  const yearReturn = traded.length ? compoundPct(traded.map((r) => r.algoReturn)) : null;
  const bhReturn = bhRows.length ? compoundPct(bhRows.map((r) => r.bh)) : null;
  const sorted = [...traded].sort((a, b) => b.algoReturn - a.algoReturn);
  const totals = traded.reduce((acc, r) => ({
    trades: acc.trades + r.stats.trades, wins: acc.wins + r.stats.wins, losses: acc.losses + r.stats.losses,
  }), { trades: 0, wins: 0, losses: 0 });
  const yearTrades = realisedThenOpen(trades, includeOpen).filter((t) => (entryYm(t) || [])[0] === Number(year));
  const yearOpen = traded.filter((r) => r.stats.openCount);
  const realizedMonths = traded.filter((r) => r.stats.realized !== null);
  return {
    rows,
    summary: {
      yearReturn,
      yearDrawdown: yearTrades.length ? drawdownPct(yearTrades.map((t) => t.net_return_pct)) : null,
      yearRealized: realizedMonths.length ? compoundPct(realizedMonths.map((r) => r.stats.realized)) : null,
      yearOpen: yearOpen.length ? compoundPct(yearOpen.map((r) => r.stats.open)) : null,
      openCount: yearOpen.reduce((n, r) => n + r.stats.openCount, 0),
      bhReturn,
      vsBh: yearReturn !== null && bhReturn !== null ? yearReturn - bhReturn : null,
      positiveMonths: traded.filter((r) => r.algoReturn > 0).length,
      tradedMonths: traded.length,
      beatMonths: rows.filter((r) => r.vsBh !== null && r.vsBh > 0).length,
      comparableMonths: rows.filter((r) => r.vsBh !== null).length,
      best: sorted[0] || null,
      worst: sorted.length ? sorted[sorted.length - 1] : null,
      ...totals,
      compareTotals: Object.fromEntries(others.map((o) => {
        const vals = rows.map((r) => r.compares[o.id]).filter((v) => v !== null);
        return [o.id, vals.length ? compoundPct(vals) : null];
      })),
    },
  };
}

/** Background tint strength for a return cell: 0 (none) .. 1 (strong), capped at ±25%. */
export function tintStrength(returnPct) {
  if (returnPct === null || returnPct === undefined) return 0;
  return Math.min(1, Math.abs(Number(returnPct)) / 25);
}
