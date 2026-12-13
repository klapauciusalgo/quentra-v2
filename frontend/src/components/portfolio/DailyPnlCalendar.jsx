import React, { useEffect, useMemo, useState } from 'react';
import { calendarWeeks, heatIntensity, summarizeDaily, monthLabel, shiftMonth, fmtUsd, fmtUsdCompact } from '../../utils/portfolio';
import { Card, signClass } from './ui';

const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

function cellStyle(day, maxAbs) {
  if (!day || day.future || day.empty || (!day.trades && !day.funding) || !day.pnl) return undefined;
  const v = day.pnl > 0 ? '--apple-green' : '--apple-red';
  const pct = Math.round(12 + heatIntensity(day.pnl, maxAbs) * 48);
  return { background: `color-mix(in srgb, var(${v}) ${pct}%, transparent)` };
}

/**
 * Daily PnL calendar (WIB / UTC+7 days). `daily` maps 'YYYY-MM' -> { days: [...] }.
 * Day PnL = realized PnL − fees + funding; unrealized moves are not attributed.
 */
export default function DailyPnlCalendar({ daily, months: allowedMonths, onNeedMonth, initialMonth }) {
  const months = useMemo(() => allowedMonths || Object.keys(daily).sort(), [allowedMonths, daily]);
  const [month, setMonth] = useState(initialMonth || months[months.length - 1]);
  const [selected, setSelected] = useState(null);

  const loaded = Boolean(daily[month]);
  useEffect(() => {
    if (!loaded) onNeedMonth?.(month);
  }, [loaded, month, onNeedMonth]);

  const days = daily[month]?.days || [];
  const weeks = useMemo(() => calendarWeeks(month, days), [month, days]);
  const s = useMemo(() => summarizeDaily(days), [days]);
  const sel = selected && days.find((d) => d.date === selected);
  const canPrev = months.includes(shiftMonth(month, -1));
  const canNext = months.includes(shiftMonth(month, 1));
  const go = (n) => { setMonth(shiftMonth(month, n)); setSelected(null); };

  return (
    <Card
      title="Daily PnL"
      note="Realized PnL − fees + funding, per WIB (UTC+7) day"
      className="lg:col-span-2"
      action={(
        <div className="flex items-center gap-1">
          <NavBtn label="Previous month" disabled={!canPrev} onClick={() => go(-1)}>‹</NavBtn>
          <span className="text-[13px] font-semibold text-apple-text min-w-[118px] text-center tabular-nums" aria-live="polite">{monthLabel(month)}</span>
          <NavBtn label="Next month" disabled={!canNext} onClick={() => go(1)}>›</NavBtn>
        </div>
      )}
    >
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 mb-4">
        <Stat label="Month PnL" value={fmtUsd(s.total, { sign: true })} cls={signClass(s.total)} />
        <Stat label="Green / red days" value={<><span className="text-apple-green">{s.greenDays}</span><span className="text-apple-dim"> / </span><span className="text-apple-red">{s.redDays}</span></>} />
        <Stat label="Best day" value={s.best ? fmtUsd(s.best.pnl, { sign: true }) : '—'} cls="text-apple-green" sub={s.best && dayName(s.best.date)} />
        <Stat label="Worst day" value={s.worst ? fmtUsd(s.worst.pnl, { sign: true }) : '—'} cls={s.worst?.pnl < 0 ? 'text-apple-red' : 'text-apple-text'} sub={s.worst && dayName(s.worst.date)} />
      </div>

      <div role="grid" aria-label={`Daily PnL for ${monthLabel(month)}`} aria-busy={!loaded}
        className={`grid grid-cols-7 gap-1 sm:gap-1.5 transition-opacity ${loaded ? '' : 'opacity-40 animate-pulse'}`}>
        {WEEKDAYS.map((w) => (
          <div key={w} role="columnheader" className="text-[10px] font-medium text-apple-dim text-center pb-1">
            <span className="sm:hidden">{w[0]}</span><span className="hidden sm:inline">{w}</span>
          </div>
        ))}
        {weeks.flat().map((day, i) => {
          if (!day) return <div key={`pad-${i}`} aria-hidden="true" />;
          const n = Number(day.date.slice(-2));
          const active = !day.future && (day.trades || day.funding);
          const isSel = selected === day.date;
          return (
            <button
              key={day.date}
              type="button"
              role="gridcell"
              disabled={day.future}
              aria-selected={isSel}
              aria-label={`${day.date}: ${active ? fmtUsd(day.pnl, { sign: true }) : 'no activity'}`}
              onClick={() => setSelected(isSel ? null : day.date)}
              style={cellStyle(day, s.maxAbs)}
              className={`relative aspect-square sm:aspect-auto sm:h-[64px] rounded-lg sm:rounded-xl p-1 sm:p-1.5 flex flex-col justify-between text-left transition-all focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue ${
                day.future ? 'opacity-35 cursor-default' : 'cursor-pointer hover:ring-1 hover:ring-apple-muted/40'
              } ${active ? '' : 'bg-black/[0.03] dark:bg-white/[0.04]'} ${isSel ? 'ring-2 ring-apple-blue' : ''}`}
            >
              <span className="text-[10px] sm:text-[11px] font-medium text-apple-muted leading-none">{n}</span>
              {active ? (
                <span className={`font-mono tabular-nums text-[9px] sm:text-[11px] font-semibold leading-none truncate ${signClass(day.pnl)}`}>
                  {fmtUsdCompact(day.pnl)}
                </span>
              ) : <span />}
            </button>
          );
        })}
      </div>

      <div className="mt-3 min-h-[44px] flex flex-wrap items-center justify-between gap-2">
        {sel ? (
          <div className="text-[12px] text-apple-muted flex flex-wrap gap-x-4 gap-y-1" aria-live="polite">
            <span className="font-semibold text-apple-text">{dayName(sel.date, true)}</span>
            <span>PnL <b className={`font-mono ${signClass(sel.pnl)}`}>{fmtUsd(sel.pnl, { sign: true })}</b></span>
            <span>Trades <b className="font-mono text-apple-text">{sel.trades}</b></span>
            <span>Fees <b className="font-mono text-apple-text">{fmtUsd(-(sel.fees || 0))}</b></span>
            <span>Funding <b className={`font-mono ${signClass(sel.funding)}`}>{fmtUsd(sel.funding || 0, { sign: true })}</b></span>
          </div>
        ) : (
          <span className="text-[11px] text-apple-dim">
            {!loaded ? 'Loading this month from Hyperliquid…'
              : s.activeDays ? `Tap a day for its breakdown · ${s.activeDays} active day${s.activeDays === 1 ? '' : 's'}`
              : 'No trades or funding this month.'}
          </span>
        )}
        <HeatLegend />
      </div>
    </Card>
  );
}

const dayName = (date, long = false) => new Date(`${date}T00:00:00Z`).toLocaleDateString('en-US', {
  weekday: long ? 'long' : undefined, day: 'numeric', month: 'short', timeZone: 'UTC',
});

function NavBtn({ label, disabled, onClick, children }) {
  return (
    <button type="button" aria-label={label} disabled={disabled} onClick={onClick}
      className="w-8 h-8 rounded-full text-lg leading-none text-apple-text hover:bg-black/[0.06] dark:hover:bg-white/[0.08] disabled:opacity-30 disabled:cursor-not-allowed cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue">
      {children}
    </button>
  );
}

function Stat({ label, value, cls = 'text-apple-text', sub }) {
  return (
    <div className="rounded-2xl px-3 py-2.5 bg-black/[0.03] dark:bg-white/[0.04] min-w-0">
      <div className="text-[10px] text-apple-muted truncate">{label}</div>
      <div className={`font-mono tabular-nums text-[15px] font-bold truncate ${cls}`}>{value}</div>
      {sub && <div className="text-[10px] text-apple-dim truncate">{sub}</div>}
    </div>
  );
}

function HeatLegend() {
  const steps = [-48, -24, 0, 24, 48];
  return (
    <div className="flex items-center gap-1 text-[10px] text-apple-dim" aria-hidden="true">
      <span>Loss</span>
      {steps.map((p) => (
        <span key={p} className="w-3.5 h-3.5 rounded"
          style={{ background: p === 0 ? 'color-mix(in srgb, var(--apple-muted) 10%, transparent)' : `color-mix(in srgb, var(${p > 0 ? '--apple-green' : '--apple-red'}) ${Math.abs(p) + 12}%, transparent)` }} />
      ))}
      <span>Profit</span>
    </div>
  );
}
