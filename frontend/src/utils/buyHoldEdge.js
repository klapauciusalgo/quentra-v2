// Algo vs buy-and-hold of the traded asset over the same window (Jan 2020 → now).
// Returns are total compounded percentages, e.g. 941.16 for +941.16%.

const isNum = (v) => typeof v === 'number' && Number.isFinite(v);

/**
 * Edge of an algo's total return over holding the asset.
 * - diffPct:  algo return minus buy-and-hold return (same convention as the YoY "vs" column)
 * - multiple: ending capital of the algo divided by ending capital of holding
 * - algoBar / bhBar: 0–100 bar widths proportional to ending capital
 */
export function buyHoldEdge(algoReturnPct, bhReturnPct) {
  if (!isNum(algoReturnPct) || !isNum(bhReturnPct)) return null;
  const algoWealth = Math.max(0, 1 + algoReturnPct / 100);
  const bhWealth = Math.max(0, 1 + bhReturnPct / 100);
  const top = Math.max(algoWealth, bhWealth) || 1;
  return {
    algoReturnPct,
    bhReturnPct,
    diffPct: algoReturnPct - bhReturnPct,
    multiple: bhWealth > 0 ? algoWealth / bhWealth : null,
    beats: algoReturnPct > bhReturnPct,
    algoBar: (algoWealth / top) * 100,
    bhBar: (bhWealth / top) * 100,
  };
}

/** "+941.16%" / "−12.5%" with thousands separators. */
export function formatReturn(v, digits = 2) {
  if (!isNum(v)) return '—';
  const sign = v > 0 ? '+' : v < 0 ? '−' : '';
  return `${sign}${Math.abs(v).toLocaleString('en-US', { maximumFractionDigits: digits })}%`;
}

/** "$104,116": what `amount` grows into at `returnPct`. */
export function growthOf(amount, returnPct) {
  if (!isNum(returnPct)) return '—';
  return `$${Math.round(amount * (1 + returnPct / 100)).toLocaleString('en-US')}`;
}
