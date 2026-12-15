import React, { useEffect, useState } from 'react';
import { Activity } from 'lucide-react';
import { formatPercent, formatPrice } from '../utils/formatters';

/** Small pulsing "LIVE" chip for figures that include an open, marked-to-market position. */
export function LiveChip({ className = '', title = 'Includes an open position marked to market at the live price' }) {
  return (
    <span
      title={title}
      className={`inline-flex items-center gap-1 rounded-full bg-apple-green/10 px-1.5 py-px text-[9px] font-bold uppercase tracking-wider text-apple-green align-middle ${className}`}
    >
      <span className="relative flex h-1.5 w-1.5" aria-hidden="true">
        <span className="absolute inline-flex h-full w-full rounded-full bg-apple-green opacity-60 motion-safe:animate-ping" />
        <span className="relative inline-flex h-1.5 w-1.5 rounded-full bg-apple-green" />
      </span>
      Live
    </span>
  );
}

const tone = (v) => (v >= 0 ? 'text-apple-green/90' : 'text-apple-red/90');

/** "−7.42% realized · +41.20% open" line under a combined return. */
export function OpenBreakdown({ realized, open, align = 'right' }) {
  if (open === null || open === undefined) return null;
  return (
    <div className={`mt-0.5 space-y-px text-[10px] font-normal leading-tight text-apple-muted ${align === 'right' ? 'text-right' : ''}`}>
      {realized !== null && realized !== undefined ? (
        <div className="whitespace-nowrap"><span className={tone(realized)}>{formatPercent(realized)}</span> realized</div>
      ) : null}
      <div className="whitespace-nowrap"><span className={tone(open)}>{formatPercent(open)}</span> {realized !== null && realized !== undefined ? 'open' : 'unrealized'}</div>
    </div>
  );
}

function sinceLabel(iso) {
  const ms = Date.parse(String(iso || '').replace(' ', 'T') + (String(iso || '').endsWith('Z') ? '' : 'Z'));
  if (!Number.isFinite(ms)) return null;
  const s = Math.max(0, Math.round((Date.now() - ms) / 1000));
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  return `${Math.floor(s / 3600)} h ago`;
}

function entryDate(label) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(label || ''));
  if (!m) return String(label || '');
  return new Date(Date.UTC(+m[1], +m[2] - 1, +m[3])).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });
}

/**
 * Banner above the YoY table: what is open, its unrealized result, when it was
 * marked, and a switch between "realized + open" and "realized only".
 */
export function OpenPositionBanner({ trades = [], include, onToggle, assetLabel = 'BTC', refreshing = false }) {
  const [, tick] = useState(0);
  useEffect(() => {
    const id = setInterval(() => tick((n) => n + 1), 15000);
    return () => clearInterval(id);
  }, []);
  if (!trades.length) return null;
  const switchId = 'include-open-switch';
  return (
    <div className="rounded-2xl border border-apple-green/25 bg-gradient-to-r from-apple-green/[0.07] via-apple-green/[0.03] to-transparent p-3.5 sm:p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-0 items-start gap-3">
          <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-apple-green/15 text-apple-green">
            <Activity className="h-4 w-4" aria-hidden="true" />
          </div>
          <div className="min-w-0 space-y-1.5">
            <div className="flex flex-wrap items-center gap-2 text-xs font-semibold text-apple-text">
              {trades.length === 1 ? 'Open position' : `${trades.length} open positions`}
              <LiveChip />
            </div>
            {trades.map((t) => {
              const net = Number(t.net_return_pct);
              const side = String(t.side || t.type || '').toUpperCase();
              const marked = sinceLabel(t.marked_at);
              return (
                <div key={`${t.trade_no}-${t.entry_time}`} className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-apple-muted">
                  <span className={`rounded-md px-1.5 py-px text-[10px] font-bold ${side === 'SHORT' ? 'bg-apple-red/10 text-apple-red' : 'bg-apple-green/10 text-apple-green'}`}>
                    {side || 'OPEN'}
                  </span>
                  <span>since <span className="font-medium text-apple-text">{entryDate(t.entry_time)}</span></span>
                  <span>
                    Unrealized{' '}
                    <span className={`font-mono text-sm font-bold tabular-nums ${net >= 0 ? 'text-apple-green' : 'text-apple-red'}`}>{formatPercent(net)}</span>
                  </span>
                  {Number(t.exit_price) > 0 ? (
                    <span>
                      {assetLabel} mark <span className="font-mono tabular-nums text-apple-text">{formatPrice(t.exit_price)}</span>
                    </span>
                  ) : null}
                  {marked ? <span className="text-apple-dim">{refreshing ? 'updating…' : `updated ${marked}`}</span> : null}
                </div>
              );
            })}
          </div>
        </div>

        <label htmlFor={switchId} className="flex cursor-pointer select-none items-center gap-2.5 text-[11px] font-medium text-apple-muted">
          <span className="text-right leading-tight">
            Include in results
            <span className="block text-[10px] font-normal text-apple-dim">{include ? 'Realized + unrealized' : 'Realized only'}</span>
          </span>
          <button
            id={switchId}
            type="button"
            role="switch"
            aria-checked={include}
            onClick={onToggle}
            className={`relative inline-flex h-6 w-10 shrink-0 items-center rounded-full transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue/60 ${
              include ? 'bg-apple-green' : 'bg-black/15 dark:bg-white/20'
            }`}
          >
            <span className={`inline-block h-5 w-5 transform rounded-full bg-white shadow transition-transform ${include ? 'translate-x-[18px]' : 'translate-x-0.5'}`} />
          </button>
        </label>
      </div>
    </div>
  );
}
