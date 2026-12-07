import React from 'react';
import { FlaskConical } from 'lucide-react';

// Tints via color-mix: this Tailwind setup does not generate opacity variants
// of the CSS-variable colours.
const tint = (pct) => `color-mix(in srgb, var(--apple-purple) ${pct}%, transparent)`;

export const EXPERIMENTAL_TOOLTIP =
  'Experimental algorithm: backtested on a small number of trades. Treat its signals as paper trades until it has a live track record.';

/** Small "Experimental" chip; `size` = 'xs' (pills), 'sm' (cards, tables) or 'md' (headers). */
export function ExperimentalChip({ size = 'sm', className = '' }) {
  const sizes = {
    xs: 'text-[9px] px-1.5 py-0.5 gap-0.5 rounded-md',
    sm: 'text-[10px] px-2 py-0.5 gap-1 rounded-lg',
    md: 'text-xs px-2.5 py-0.5 gap-1 rounded-full',
  };
  const icon = size === 'md' ? 'w-3.5 h-3.5' : 'w-3 h-3';
  return (
    <span
      className={`inline-flex items-center font-semibold uppercase tracking-wide whitespace-nowrap shrink-0 border ${sizes[size] || sizes.sm} ${className}`}
      style={{ color: 'var(--apple-purple)', background: tint(11), borderColor: tint(30) }}
      title={EXPERIMENTAL_TOOLTIP}
    >
      {size !== 'xs' && <FlaskConical className={icon} aria-hidden="true" />}
      <span>{size === 'xs' ? 'Exp' : 'Experimental'}</span>
      {size === 'xs' && <span className="sr-only">Experimental</span>}
    </span>
  );
}

/** Explanation box shown at the top of an experimental strategy's overview. */
export function ExperimentalNotice({ strategy }) {
  const trades = Number(strategy?.metrics?.total_trades || 0);
  return (
    <div
      role="note"
      className="rounded-2xl border p-4 flex gap-3"
      style={{ background: tint(7), borderColor: tint(24) }}
    >
      <span className="w-9 h-9 rounded-xl flex items-center justify-center shrink-0" style={{ background: tint(16), color: 'var(--apple-purple)' }}>
        <FlaskConical className="w-4.5 h-4.5" aria-hidden="true" />
      </span>
      <div className="min-w-0 space-y-1">
        <div className="text-sm font-semibold text-apple-text">Experimental · BTC only</div>
        <p className="text-xs text-apple-muted leading-relaxed">
          This algorithm only shorts early in a Bitcoin bear market (weekly close below its MA55, price not yet far below the
          daily SMA200, volatility not extreme), so it can sit out for long stretches.
          {trades ? ` Its ledger has ${trades} trade${trades === 1 ? '' : 's'} since 2020, a small sample. ` : ' '}
          Treat its signals as paper trades until it builds a live record. It does not run on ETH, where the same rules lost money in testing.
        </p>
      </div>
    </div>
  );
}
