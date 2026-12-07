// Year-by-year comparison of an algo against buy-and-hold and other algos.
import { yearlyDrawdowns } from './monthlyPerformance.js';

export const MAX_COMPARE_ALGOS = 3;

function compound(returnsPct) {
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
 */
export function buildYoyComparison(yearly = [], market = [], compareAlgos = [], trades = []) {
  const ddByYear = yearlyDrawdowns(trades);
  const bhDdByYear = byYear(market, 'max_drawdown_pct');
  const algoByYear = new Map((Array.isArray(yearly) ? yearly : []).map((row) => [Number(row.year), row]));
  const bhByYear = byYear(market, 'return_pct');
  const ytdYears = new Set((Array.isArray(market) ? market : []).filter((r) => r.ytd).map((r) => Number(r.year)));
  const compareByYear = compareAlgos.map((algo) => ({ id: algo.id, name: algo.name, byYear: byYear(algo.yearly_stats) }));

  const years = [...new Set([...algoByYear.keys(), ...compareByYear.flatMap((c) => [...c.byYear.keys()])])]
    .filter((y) => Number.isFinite(y))
    .sort((a, b) => a - b);

  const rows = years.map((year) => {
    const stats = algoByYear.get(year) || null;
    const algoReturn = stats ? Number(stats.total_return_pct || 0) : null;
    const bh = bhByYear.has(year) ? bhByYear.get(year) : null;
    const compares = Object.fromEntries(compareByYear.map((c) => [c.id, c.byYear.has(year) ? c.byYear.get(year) : null]));
    const contenders = [['algo', algoReturn], ...Object.entries(compares)].filter(([, v]) => v !== null);
    const best = contenders.length > 1 ? contenders.reduce((a, b) => (b[1] > a[1] ? b : a))[0] : null;
    return {
      year,
      ytd: ytdYears.has(year),
      stats,
      algoReturn,
      bh,
      vsBh: algoReturn !== null && bh !== null ? algoReturn - bh : null,
      dd: ddByYear[year] !== undefined ? ddByYear[year] : null,
      bhDd: bhDdByYear.has(year) ? bhDdByYear.get(year) : null,
      compares,
      best,
    };
  });

  const commonBhYears = rows.filter((r) => r.algoReturn !== null && r.bh !== null);
  const summary = {
    algoTotal: compound(rows.filter((r) => r.algoReturn !== null).map((r) => r.algoReturn)),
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
