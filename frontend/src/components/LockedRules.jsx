import React from 'react';
import { LockKeyhole, Sparkles } from 'lucide-react';
import { useAuth } from '../context/AuthContext';

/** Gold "PRO" tag shown on cards whose content is part of the Pro plan. */
export function ProTag({ className = '' }) {
  return (
    <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-extrabold tracking-[0.08em] border
      text-[#7A4A00] border-[#E08A1E]/35 bg-gradient-to-br from-[#FFE9A8] to-[#F5C451]
      dark:text-[#FFD98A] dark:border-[#F5C451]/30 dark:from-[#F5C451]/[0.18] dark:to-[#E08A1E]/[0.12] ${className}`}>
      <LockKeyhole className="w-2.5 h-2.5" strokeWidth={2.6} aria-hidden="true" />
      PRO
    </span>
  );
}

function LockTile() {
  return (
    <span className="w-10 h-10 shrink-0 rounded-xl grid place-items-center border border-[#E08A1E]/35 text-[#C77100] dark:text-[#FFC966]
      bg-gradient-to-br from-[#F5C451]/30 to-[#E08A1E]/[0.18]" aria-hidden="true">
      <LockKeyhole className="w-[18px] h-[18px]" strokeWidth={2.2} />
    </span>
  );
}

const footer = 'flex flex-wrap items-center justify-between gap-3 mt-4 pt-4 border-t border-black/[0.05] dark:border-white/[0.06]';

/** Regular plan: the strategy thesis is replaced by a short explanation. */
export function LockedThesis() {
  const { openUpgrade } = useAuth();
  return (
    <div>
      <div className="flex gap-3.5 items-start rounded-2xl p-3.5 sm:p-4 border border-dashed border-black/[0.1] dark:border-white/[0.1] bg-black/[0.02] dark:bg-white/[0.03]">
        <LockTile />
        <div className="min-w-0">
          <div className="text-[13px] font-semibold text-apple-text">Full thesis is for Pro members</div>
          <p className="text-[12px] text-apple-muted leading-snug mt-1">
            Entry logic, the market regime it trades in, risk management and the trader profile it suits.
          </p>
        </div>
      </div>
      <div className={footer}>
        <span className="text-[12px] text-apple-muted">Regular plan · included with Pro</span>
        <button type="button" onClick={openUpgrade}
          className="inline-flex items-center justify-center gap-2 min-h-[40px] px-4 rounded-xl text-[13px] font-semibold text-white bg-apple-blue shadow-[0_6px_16px_rgba(0,113,227,0.25)] hover:brightness-105 active:scale-[0.98] transition cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-apple-blue w-full sm:w-auto">
          <Sparkles className="w-4 h-4" aria-hidden="true" />
          Unlock with Pro
        </button>
      </div>
    </div>
  );
}

const label = (key) => String(key).replace(/_/g, ' ');

/**
 * Regular plan: parameter names stay visible, values are locked. `parameters`
 * holds only the public ones (timeframe, commission) and `locked` the names of
 * the rest; the server never sends locked values.
 */
export function LockedParameters({ parameters = {}, locked = [] }) {
  const { openUpgrade } = useAuth();
  const rows = [
    ...('timeframe' in parameters ? [['timeframe', parameters.timeframe]] : []),
    ...locked.map((k) => [k, null]),
    ...Object.entries(parameters).filter(([k]) => k !== 'timeframe'),
  ];
  const total = rows.length;
  return (
    <div>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-x-7 text-xs">
        {rows.map(([key, value]) => (
          <div key={key} className="flex items-center justify-between gap-3 min-h-[40px] border-b border-black/[0.04] dark:border-white/[0.05]">
            <span className="text-apple-dim uppercase text-[11px] truncate">{label(key)}</span>
            {value === null ? (
              <span className="inline-flex items-center gap-1.5 px-2 py-1 rounded-lg border border-black/[0.07] dark:border-white/[0.09] bg-black/[0.03] dark:bg-white/[0.04] text-apple-dim shrink-0"
                aria-label={`${label(key)}: locked, Pro only`}>
                <LockKeyhole className="w-3 h-3" aria-hidden="true" />
                <span className="tracking-[2px] text-[10px] opacity-70" aria-hidden="true">••••••</span>
              </span>
            ) : (
              <span className="text-apple-text font-semibold font-mono tabular-nums text-right truncate max-w-[60%]">{String(value)}</span>
            )}
          </div>
        ))}
      </div>
      <div className={footer}>
        <span className="text-[12px] text-apple-muted">
          {locked.length > 0 ? `${locked.length} of ${total} parameters locked` : 'Parameters are part of Pro'}
        </span>
        <button type="button" onClick={openUpgrade}
          className="inline-flex items-center justify-center min-h-[40px] px-4 rounded-xl text-[12.5px] font-semibold text-apple-muted hover:text-apple-text border border-black/[0.08] dark:border-white/[0.1] hover:bg-black/[0.03] dark:hover:bg-white/[0.05] transition-colors cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue w-full sm:w-auto">
          What&apos;s in Pro?
        </button>
      </div>
    </div>
  );
}
