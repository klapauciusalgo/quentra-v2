// Year-by-year comparison of an algo against buy-and-hold and other algos.
import { yearlyDrawdowns, openTrades } from './monthlyPerformance.js';

export const MAX_COMPARE_ALGOS = 3;

function compound(returnsPct) {
  if (returnsPct.length === 1) return Number(returnsPct[0]) || 0;
  return (returnsPct.reduce((acc, r) => acc * (1 + (Number(r) || 0) / 100), 1) - 1) * 100;
}

function byYear(list, key = 'total_return_pct') {
  const out = new Map();
  for (const row of Array.isArray(list) ? list : []) {
    if (row && row.year !== undefined && row[key] !== undefined && row[key] !== null) {
      out.set(Number(row.year), Number(row[key]));
    }
  }
  return out;
}

/**
 * @param {Array} yearly       algo yearly_stats [{year,total_return_pct,win_rate,...}]
 * @param {Array} market       buy-and-hold [{year,return_pct,ytd}]
 * @param {Array} compareAlgos [{id,name,yearly_stats}]
 * @param {Array} trades       this algo's trades (closed + an optional OPEN one marked to market)
 * @param {boolean} includeOpen compound open positions into their entry year
 *
 * yearly_stats only hold closed trades. With includeOpen, each year's return is
 * the realized return compounded with the unrealized return of positions opened
 * that year (row.realized / row.open keep the parts apart).
 */
export function buildYoyComparison(yearly = [], market = [], compareAlgos = [], trades = [], includeOpen = false) {
  const ddByYear = yearlyDrawdowns(trades, includeOpen);
  const openByYear = new Map();
  if (includeOpen) {
    for (const t of openTrades(trades)) {
      const y = Number(String(t.entry_time || '').slice(0, 4));
      if (!Number.isFinite(y) || y < 1970) continue;
      if (!openByYear.has(y)) openByYear.set(y, []);
      openByYear.get(y).push(t);
    }
  }
  const bhDdByYear = byYear(market, 'max_drawdown_pct');
  const algoByYear = new Map((Array.isArray(yearly) ? yearly : []).map((row) => [Number(row.year), row]));
  const bhByYear = byYear(market, 'return_pct');
  const ytdYears = new Set((Array.isArray(market) ? market : []).filter((r) => r.ytd).map((r) => Number(r.year)));
  const compareByYear = compareAlgos.map((algo) => ({ id: algo.id, name: algo.name, byYear: byYear(algo.yearly_stats) }));

  const years = [...new Set([...algoByYear.keys(), ...openByYear.keys(), ...compareByYear.flatMap((c) => [...c.byYear.keys()])])]
    .filter((y) => Number.isFinite(y))
    .sort((a, b) => a - b);

  const rows = years.map((year) => {
    const stats = algoByYear.get(year) || null;
    const realized = stats ? Number(stats.total_return_pct || 0) : null;
    const open = openByYear.get(year) || [];
    const openReturn = open.length ? compound(open.map((t) => t.net_return_pct)) : null;
    const algoReturn = realized === null && openReturn === null
      ? null
      : compound([realized, openReturn].filter((v) => v !== null));
    const bh = bhByYear.has(year) ? bhByYear.get(year) : null;
    const compares = Object.fromEntries(compareByYear.map((c) => [c.id, c.byYear.has(year) ? c.byYear.get(year) : null]));
    const contenders = [['algo', algoReturn], ...Object.entries(compares)].filter(([, v]) => v !== null);
    const best = contenders.length > 1 ? contenders.reduce((a, b) => (b[1] > a[1] ? b : a))[0] : null;
    return {
      year,
      ytd: ytdYears.has(year),
      stats,
      algoReturn,
      realized,
      openReturn,
      openTrades: open,
      bh,
      vsBh: algoReturn !== null && bh !== null ? algoReturn - bh : null,
      dd: ddByYear[year] !== undefined ? ddByYear[year] : null,
      bhDd: bhDdByYear.has(year) ? bhDdByYear.get(year) : null,
      compares,
      best,
    };
  });

  const commonBhYears = rows.filter((r) => r.algoReturn !== null && r.bh !== null);
  const openRows = rows.filter((r) => r.openReturn !== null);
  const summary = {
    algoTotal: compound(rows.filter((r) => r.algoReturn !== null).map((r) => r.algoReturn)),
    realizedTotal: compound(rows.filter((r) => r.realized !== null).map((r) => r.realized)),
    openReturn: openRows.length ? compound(openRows.map((r) => r.openReturn)) : null,
    openCount: openRows.reduce((n, r) => n + r.openTrades.length, 0),
    bhTotal: compound(commonBhYears.map((r) => r.bh)),
    beatYears: commonBhYears.filter((r) => r.algoReturn > r.bh).length,
    comparedYears: commonBhYears.length,
    compareTotals: Object.fromEntries(compareByYear.map((c) => [c.id, compound([...c.byYear.values()])])),
    wins: Object.fromEntries(['algo', ...compareByYear.map((c) => c.id)].map((id) => [id, rows.filter((r) => r.best === id).length])),
  };
  return { rows, summary };
}

export function toggleCompare(selected = [], id, max = MAX_COMPARE_ALGOS) {
  if (selected.includes(id)) return selected.filter((x) => x !== id);
  if (selected.length >= max) return selected;
  return [...selected, id];
}
