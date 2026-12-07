// Mark-to-market drawdown analytics for the Trade Logs tab.
// Per-trade stats come from /api/strategies/{id}/excursions, keyed by trade_no:
//   mtm_dd_pct  deepest fall of the trade's capital from its running peak (<= 0)
//   mae_pct     worst price move against the entry (<= 0)
//   mfe_pct     best price move in the trade's favour (>= 0)

export const DD_BUCKETS = [
  { id: 'lt1', label: '< 1%', min: 0, max: 1 },
  { id: '1to3', label: '1–3%', min: 1, max: 3 },
  { id: '3to5', label: '3–5%', min: 3, max: 5 },
  { id: '5to10', label: '5–10%', min: 5, max: 10 },
  { id: 'gt10', label: '≥ 10%', min: 10, max: Infinity },
];

export function excursionFor(trade, excursions) {
  if (!trade || !excursions) return null;
  return excursions[String(trade.trade_no)] || null;
}

const mean = (xs) => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : null);

function median(xs) {
  if (!xs.length) return null;
  const s = [...xs].sort((a, b) => a - b);
  const mid = Math.floor(s.length / 2);
  return s.length % 2 ? s[mid] : (s[mid - 1] + s[mid]) / 2;
}

/** Bucket index for a drawdown magnitude (uses |dd|). */
export function bucketOf(ddPct) {
  const mag = Math.abs(Number(ddPct) || 0);
  return DD_BUCKETS.findIndex((b) => mag >= b.min && mag < b.max);
}

/**
 * Summary of the trades currently shown (respects the tab's filters).
 * Trades without excursion data (open trades, or candles not yet covering
 * them) are left out and counted in `missing`.
 */
export function summarizeExcursions(trades = [], excursions = {}) {
  const rows = [];
  let missing = 0;
  for (const t of Array.isArray(trades) ? trades : []) {
    if (String(t?.status || '').toUpperCase() !== 'CLOSED') continue;
    const ex = excursionFor(t, excursions);
    if (!ex) { missing += 1; continue; }
    rows.push({ trade: t, ...ex, net: Number(t.net_return_pct) || 0 });
  }
  if (!rows.length) return { count: 0, missing };

  const dds = rows.map((r) => r.mtm_dd_pct);
  const worst = rows.reduce((a, b) => (b.mtm_dd_pct < a.mtm_dd_pct ? b : a));
  const worstMae = rows.reduce((a, b) => (b.mae_pct < a.mae_pct ? b : a));
  const bestMfe = rows.reduce((a, b) => (b.mfe_pct > a.mfe_pct ? b : a));
  const maes = rows.map((r) => r.mae_pct);
  const mfes = rows.map((r) => r.mfe_pct);
  const wins = rows.filter((r) => r.net > 0);
  const losses = rows.filter((r) => r.net <= 0);
  const buckets = DD_BUCKETS.map((b) => ({ ...b, count: 0 }));
  for (const r of rows) {
    const i = bucketOf(r.mtm_dd_pct);
    if (i >= 0) buckets[i].count += 1;
  }
  // Winners that went deeper than 3% before closing green: the "pain" hidden
  // behind a positive result in a closed-trade-only view.
  const painfulWins = wins.filter((r) => r.mtm_dd_pct <= -3).length;

  return {
    count: rows.length,
    missing,
    avgDd: mean(dds),
    medianDd: median(dds),
    worstDd: worst.mtm_dd_pct,
    worstTradeNo: worst.trade.trade_no,
    avgDdWins: mean(wins.map((r) => r.mtm_dd_pct)),
    avgDdLosses: mean(losses.map((r) => r.mtm_dd_pct)),
    avgMae: mean(maes),
    medianMae: median(maes),
    worstMae: worstMae.mae_pct,
    worstMaeTradeNo: worstMae.trade.trade_no,
    avgMfe: mean(mfes),
    medianMfe: median(mfes),
    bestMfe: bestMfe.mfe_pct,
    bestMfeTradeNo: bestMfe.trade.trade_no,
    wins: wins.length,
    losses: losses.length,
    painfulWins,
    buckets,
  };
}
