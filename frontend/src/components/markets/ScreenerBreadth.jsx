import React, { useMemo } from 'react';
import { tint } from '../portfolio/ui';
import { FilterTabs } from './parts';
import { EMA_PERIODS, breadth, tfLabel } from './ScreenerConditions';

const OPTIONS = EMA_PERIODS.map((value) => ({ value, label: `EMA ${value}` }));

/** How much of the market is above its EMA, per timeframe. The chosen EMA also drives the Trend column. */
export default function ScreenerBreadth({ coins, ema, onEma, loading }) {
  const rows = useMemo(() => breadth(coins, ema), [coins, ema]);
  return (
    <section aria-label="Market breadth" className="apple-glass rounded-[20px] p-4">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5">
        <div className="min-w-0">
          <h2 className="text-[14px] font-semibold text-apple-text">Coins above EMA {ema}</h2>
          <p className="text-[12px] text-apple-muted">Share of the crypto market in an uptrend. Tokenized stocks are not counted.</p>
        </div>
        <div className="max-sm:[&_button]:min-h-[40px]"><FilterTabs value={ema} onChange={onEma} options={OPTIONS} label="EMA for breadth and the Trend column" /></div>
      </div>
      <dl className="mt-3.5 grid grid-cols-5 gap-2.5 sm:gap-5">
        {rows.map(({ tf, pct, above, total }) => (
          <div key={tf} className="min-w-0" title={pct == null ? undefined : `${above} of ${total} coins`}>
            <dt className="text-[12px] font-medium text-apple-muted">{tfLabel(tf)}</dt>
            <dd>
              <span className="block mt-0.5 font-mono text-[16px] sm:text-[20px] font-semibold tabular-nums text-apple-text">
                {pct == null ? (loading ? '…' : '—') : `${pct}%`}
              </span>
              <span aria-hidden="true" className="mt-1.5 block h-1.5 rounded-full overflow-hidden" style={{ background: pct == null ? tint('--apple-muted', 16) : tint('--apple-red', 70) }}>
                {pct != null && <span className="block h-full" style={{ width: `${pct}%`, background: 'var(--apple-green)', boxShadow: '2px 0 0 var(--apple-surface)' }} />}
              </span>
              <span className="mt-1 hidden sm:block text-[12px] tabular-nums text-apple-muted">{pct == null ? '\u00a0' : `${above} of ${total}`}</span>
            </dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
