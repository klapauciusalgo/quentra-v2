import React from 'react';
import { TrendingUp, TrendingDown } from 'lucide-react';
import { buyHoldEdge, formatReturn, growthOf } from '../utils/buyHoldEdge';

// Tints via color-mix: this Tailwind setup does not generate opacity variants
// of the CSS-variable colours (bg-apple-green/10 renders nothing).
const tint = (v, pct) => `color-mix(in srgb, var(${v}) ${pct}%, transparent)`;

function Bar({ label, value, width, color, strong }) {
  return (
    <div className="grid grid-cols-[2.75rem_1fr_auto] items-center gap-2">
      <span className={`text-[10px] uppercase tracking-wider truncate ${strong ? 'text-apple-text font-semibold' : 'text-apple-dim'}`}>
        {label}
      </span>
      <div className="h-1.5 rounded-full overflow-hidden" style={{ background: tint('--apple-muted', 14) }}>
        <div
          className="h-full rounded-full transition-[width] duration-700 ease-out"
          style={{ width: `${Math.max(2, width)}%`, background: color }}
        />
      </div>
      <span className={`font-mono tabular-nums text-[11px] text-right min-w-[4.5rem] ${strong ? 'text-apple-text font-semibold' : 'text-apple-muted'}`}>
        {value}
      </span>
    </div>
  );
}

/**
 * Card strip: the algo's total return against simply holding the asset over
 * the same window. `market` is `since_start` from /api/market/yearly.
 */
export default function BuyHoldEdge({ algoReturnPct, market, assetLabel = 'BTC', state = 'ready' }) {
  if (state === 'loading') {
    return (
      <div className="rounded-xl border border-black/[0.06] dark:border-white/[0.06] p-3 mb-3 h-[115px] animate-pulse"
        style={{ background: tint('--apple-muted', 5) }} aria-hidden="true" />
    );
  }
  const edge = buyHoldEdge(Number(algoReturnPct), market?.return_pct);
  if (state !== 'ready' || !edge) return null;

  const good = edge.beats;
  const accent = good ? '--apple-green' : '--apple-orange';
  const since = market.start_date ? new Date(`${market.start_date}T00:00:00Z`) : null;
  const sinceLabel = since
    ? since.toLocaleDateString('en-US', { month: 'short', year: 'numeric', timeZone: 'UTC' })
    : 'Jan 2020';
  const title = [
    `$10,000 since ${sinceLabel}: ${growthOf(10000, edge.algoReturnPct)} with this algo`,
    `vs ${growthOf(10000, edge.bhReturnPct)} holding ${assetLabel} (as of ${market.as_of}).`,
    edge.multiple ? `Ending capital ${edge.multiple.toFixed(2)}× buy & hold.` : '',
  ].join(' ');

  return (
    <div
      className="rounded-xl border p-3 mb-3 space-y-2"
      style={{ background: tint(accent, 6), borderColor: tint(accent, 22) }}
      title={title}
      aria-label={`${good ? 'Outperforms' : 'Trails'} ${assetLabel} buy and hold by ${formatReturn(edge.diffPct)}`}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="text-[10px] font-medium uppercase tracking-wider text-apple-dim truncate">
          vs {assetLabel} Buy &amp; Hold
        </span>
        <span
          className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold font-mono tabular-nums whitespace-nowrap"
          style={{ color: `var(${accent})`, background: tint(accent, 14) }}
        >
          {good ? <TrendingUp className="w-3 h-3" /> : <TrendingDown className="w-3 h-3" />}
          {formatReturn(edge.diffPct)}
        </span>
      </div>
      <div className="space-y-1">
        <Bar label="Algo" value={formatReturn(edge.algoReturnPct)} width={edge.algoBar} strong
          color={`var(${good ? '--apple-green' : '--apple-blue'})`} />
        <Bar label={assetLabel} value={formatReturn(edge.bhReturnPct)} width={edge.bhBar}
          color={tint('--apple-muted', 55)} />
      </div>
      <div className="flex items-center justify-between gap-2 text-[10px] text-apple-dim">
        <span className="truncate">Since {sinceLabel} · ending capital</span>
        {edge.multiple ? (
          <span className="font-mono tabular-nums whitespace-nowrap" style={{ color: `var(${accent})` }}>
            {edge.multiple.toFixed(2)}× B&amp;H
          </span>
        ) : null}
      </div>
    </div>
  );
}
