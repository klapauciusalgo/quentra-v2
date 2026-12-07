import React from 'react';
import { Activity } from 'lucide-react';
import { formatPercent } from '../utils/formatters';

function Tile({ label, value, sub, rows, tone = 'neg', title }) {
  const color = tone === 'neg' ? 'text-apple-red' : tone === 'pos' ? 'text-apple-green' : 'text-apple-text';
  return (
    <div
      className="flex flex-col rounded-2xl border border-black/[0.06] dark:border-white/[0.08] bg-black/[0.015] dark:bg-white/[0.02] p-3 min-w-0"
      title={title}
    >
      <div className="text-[10px] font-medium uppercase tracking-wider text-apple-muted truncate">{label}</div>
      <div className={`mt-1 font-mono text-base font-bold tabular-nums truncate ${color}`}>{value}</div>
      {sub ? <div className="mt-0.5 text-[11px] leading-snug text-apple-muted truncate">{sub}</div> : null}
      {rows ? (
        <dl className="mt-1 space-y-0.5">
          {rows.map((r) => (
            <div key={r.label} className="flex items-baseline justify-between gap-2 text-[11px] leading-snug min-w-0" title={r.title}>
              <dt className="text-apple-muted shrink-0">{r.label}</dt>
              <dd className="font-mono tabular-nums truncate text-right">
                <span className={r.strong ? color : 'text-apple-text'}>{r.value}</span>
                {r.hint ? <span className="ml-1 text-apple-dim">{r.hint}</span> : null}
              </dd>
            </div>
          ))}
        </dl>
      ) : null}
    </div>
  );
}

// Tiny values print as 0.00% instead of -0.00%.
const pct = (v) => (v === null || v === undefined ? '—' : formatPercent(Math.abs(v) < 0.005 ? 0 : v));

// Bucket colours go from calm to severe.
// (Inline styles: this Tailwind setup does not generate opacity variants of the CSS-variable colours.)
const BUCKET_TONES = [
  { background: 'var(--apple-green)', opacity: 0.75 },
  { background: 'var(--apple-orange)', opacity: 0.45 },
  { background: 'var(--apple-orange)', opacity: 0.9 },
  { background: 'var(--apple-red)', opacity: 0.7 },
  { background: 'var(--apple-red)', opacity: 1 },
];

export default function TradeDrawdownPanel({ summary, state, filtered }) {
  if (state === 'loading') {
    return (
      <div className="rounded-2xl border border-black/[0.06] dark:border-white/[0.08] p-4 text-xs text-apple-muted animate-pulse">
        Replaying every trade against 30-minute candles…
      </div>
    );
  }
  if (state === 'error' || state === 'locked') {
    return (
      <div className="rounded-2xl border border-black/[0.06] dark:border-white/[0.08] p-4 text-xs text-apple-muted">
        {state === 'locked'
          ? 'Mark-to-market drawdown is available to Pro users.'
          : 'Mark-to-market drawdown is unavailable right now.'}
      </div>
    );
  }
  if (!summary || !summary.count) {
    return (
      <div className="rounded-2xl border border-black/[0.06] dark:border-white/[0.08] p-4 text-xs text-apple-muted">
        No closed trades with candle coverage in this selection.
      </div>
    );
  }

  const total = summary.count;
  return (
    <section
      aria-label="Mark-to-market drawdown analytics"
      className="rounded-2xl border border-black/[0.08] dark:border-white/[0.08] bg-black/[0.01] dark:bg-white/[0.02] p-4 space-y-3"
    >
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div className="flex items-center gap-2">
          <Activity className="w-4 h-4 text-apple-red" />
          <h4 className="text-sm font-semibold text-apple-text whitespace-nowrap">Drawdown while in the trade</h4>
          <span className="text-[11px] text-apple-dim font-mono whitespace-nowrap">
            {total} trade{total === 1 ? '' : 's'}{filtered ? ' · filtered' : ''}
          </span>
        </div>
        <span className="text-[11px] text-apple-dim">Mark-to-market · 30m candles · fees &amp; partial TP included</span>
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2">
        <Tile
          label="Avg MTM DD"
          value={pct(summary.avgDd)}
          sub={`Median ${pct(summary.medianDd)}`}
          title="Average of each trade's deepest fall from its running peak while open"
        />
        <Tile
          label="Worst trade"
          value={pct(summary.worstDd)}
          sub={`Trade #${summary.worstTradeNo}`}
          title="Deepest mark-to-market fall of any single trade"
        />
        <Tile
          label="Avg DD · winners"
          value={pct(summary.avgDdWins)}
          sub={`${summary.painfulWins} of ${summary.wins} fell ≥3%`}
          title="How far winning trades fell before they closed in profit"
        />
        <Tile
          label="Avg DD · losers"
          value={pct(summary.avgDdLosses)}
          sub={`${summary.losses} losses`}
          title="Average mark-to-market drawdown of losing trades"
        />
        <Tile
          label="Avg MAE"
          value={pct(summary.avgMae)}
          title="Maximum adverse excursion: the worst price move against the entry price while the trade was open"
          rows={[
            { label: 'Median', value: pct(summary.medianMae), title: 'Typical worst move against the entry' },
            {
              label: 'Worst',
              value: pct(summary.worstMae),
              hint: `#${summary.worstMaeTradeNo}`,
              strong: true,
              title: `Deepest move against the entry of any trade (trade #${summary.worstMaeTradeNo})`,
            },
          ]}
        />
        <Tile
          label="Avg MFE"
          value={pct(summary.avgMfe)}
          tone="pos"
          title="Maximum favourable excursion: the best price move in the trade's favour while it was open"
          rows={[
            { label: 'Median', value: pct(summary.medianMfe), title: 'Typical best move in the trade\'s favour' },
            {
              label: 'Best',
              value: pct(summary.bestMfe),
              hint: `#${summary.bestMfeTradeNo}`,
              strong: true,
              title: `Largest move in favour of any trade (trade #${summary.bestMfeTradeNo})`,
            },
          ]}
        />
      </div>

      <div>
        <div className="flex items-center justify-between text-[11px] text-apple-muted mb-1.5">
          <span>How deep trades fell while open</span>
          <span className="font-mono text-apple-dim hidden sm:inline">share of trades</span>
        </div>
        <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-black/[0.05] dark:bg-white/[0.06]" role="img"
          aria-label={summary.buckets.map((b) => `${b.label}: ${b.count}`).join(', ')}>
          {summary.buckets.map((b, i) => (b.count ? (
            <div key={b.id} className="h-full" style={{ ...BUCKET_TONES[i], width: `${(b.count / total) * 100}%` }}
              title={`${b.label}: ${b.count} trades (${Math.round((b.count / total) * 100)}%)`} />
          ) : null))}
        </div>
        <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1">
          {summary.buckets.map((b, i) => (
            <div key={b.id} className="flex items-center gap-1.5 text-[11px] text-apple-muted">
              <span className="inline-block w-2 h-2 rounded-full" style={BUCKET_TONES[i]} />
              <span>{b.label}</span>
              <span className="font-mono tabular-nums text-apple-text">{Math.round((b.count / total) * 100)}%</span>
              <span className="font-mono tabular-nums text-apple-dim">({b.count})</span>
            </div>
          ))}
        </div>
      </div>

      <p className="text-[11px] leading-snug text-apple-dim">
        MTM DD = deepest fall of the position from its own peak while open.
        MAE / MFE = worst / best price move against / in favour of the entry price.
      </p>

      {summary.missing ? (
        <p className="text-[11px] text-apple-dim">
          {summary.missing} closed trade{summary.missing === 1 ? '' : 's'} not yet covered by stored candles.
        </p>
      ) : null}
    </section>
  );
}
