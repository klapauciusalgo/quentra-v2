import React, { useEffect, useMemo, useRef, useState } from 'react';
import { AlertTriangle, Bot, CalendarDays, ChevronLeft, ChevronRight, User, X } from 'lucide-react';
import {
  calendarWeeks, heatIntensity, summarizeDaily, monthLabel, shiftMonth, fmtUsd, fmtUsdCompact,
  dayBreakdown, fmtWibTime, stepActiveDay,
} from '../../utils/portfolio';
import { Card, signClass, tint } from './ui';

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

      <div className="mt-3 min-h-[28px] flex flex-wrap items-center justify-between gap-2">
        <span className="text-[11px] text-apple-dim" aria-live="polite">
          {!loaded ? 'Loading this month from Hyperliquid…'
            : sel ? `Showing ${dayName(sel.date, true)} · tap it again to close`
            : s.activeDays ? `Tap a day to see its trades · ${s.activeDays} active day${s.activeDays === 1 ? '' : 's'}`
            : 'No trades or funding this month.'}
        </span>
        <HeatLegend />
      </div>

      {sel && (
        <DayDetail
          key={sel.date}
          day={sel}
          prev={stepActiveDay(days, sel.date, -1)}
          next={stepActiveDay(days, sel.date, 1)}
          onStep={setSelected}
          onClose={() => setSelected(null)}
        />
      )}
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

// ------------------------------------------------------------------ day detail

const fmtSize = (v) => {
  const a = Math.abs(v);
  const d = a >= 100 ? 2 : a >= 1 ? 4 : 5;
  return Number(v).toLocaleString('en-US', { maximumFractionDigits: d });
};
const orderNotional = (o) => o.notional ?? (o.size || 0) * (o.price || 0);
const fmtPx = (v) => fmtUsd(v, { digits: Math.abs(v) < 10 ? 4 : 2 });
const isTyping = (el) => el && (el.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName));

/** Trades, fees and funding of one WIB day (opens below the calendar when a day is selected). */
function DayDetail({ day, prev, next, onStep, onClose }) {
  const b = useMemo(() => dayBreakdown(day), [day]);
  const orders = day.orders || [];
  const funding = day.funding_by_coin || [];
  const ref = useRef(null);

  useEffect(() => {
    ref.current?.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' });
  }, []);
  useEffect(() => {
    const onKey = (e) => {
      if (isTyping(e.target) || e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === 'Escape') onClose();
      else if (e.key === 'ArrowLeft' && prev) { e.preventDefault(); onStep(prev); }
      else if (e.key === 'ArrowRight' && next) { e.preventDefault(); onStep(next); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [prev, next, onStep, onClose]);

  const title = dayName(day.date, true);
  const both = orders.some((o) => o.algo) && orders.some((o) => !o.algo);
  return (
    <section ref={ref} aria-label={`Trades on ${title}`}
      className="day-detail-in mt-4 rounded-2xl border border-black/[0.07] dark:border-white/[0.08] overflow-hidden scroll-mt-24"
      style={{ background: 'var(--apple-card)' }}>
      <header className="flex items-center gap-2 px-3 sm:px-4 py-3 border-b border-black/[0.06] dark:border-white/[0.07]">
        <StepBtn label="Previous active day" disabled={!prev} onClick={() => onStep(prev)}><ChevronLeft size={16} /></StepBtn>
        <div className="min-w-0 flex-1">
          <h3 className="text-[14px] font-semibold text-apple-text truncate" aria-live="polite">{title}</h3>
          <p className="text-[11px] text-apple-dim truncate">
            {b.orders ? `${b.orders} order${b.orders === 1 ? '' : 's'} · ${b.closes} close${b.closes === 1 ? '' : 's'}`
              + (b.closes ? ` · ${b.wins} win${b.wins === 1 ? '' : 's'}` : '') + (b.coins.length ? ` · ${b.coins.join(', ')}` : '')
              : funding.length ? 'Funding only, no trades' : 'No activity'}
            <span className="hidden sm:inline"> · times in WIB</span>
          </p>
        </div>
        <StepBtn label="Next active day" disabled={!next} onClick={() => onStep(next)}><ChevronRight size={16} /></StepBtn>
        <span className="w-px h-6 bg-black/[0.08] dark:bg-white/[0.1] mx-0.5" aria-hidden="true" />
        <StepBtn label="Close day details" onClick={onClose}><X size={16} /></StepBtn>
      </header>

      <div className="grid grid-cols-2 sm:grid-cols-5 gap-px bg-black/[0.05] dark:bg-white/[0.06] border-b border-black/[0.06] dark:border-white/[0.07]">
        <Metric label="Net PnL" value={fmtUsd(b.net, { sign: true })} cls={signClass(b.net)} strong />
        <Metric label="Realized" value={fmtUsd(b.realized, { sign: true })} cls={signClass(b.realized)} />
        <Metric label="Fees" value={fmtUsd(-b.fees)} cls={b.fees ? 'text-apple-red' : 'text-apple-text'} />
        <Metric label="Funding" value={fmtUsd(b.funding, { sign: true })} cls={signClass(b.funding)} />
        <Metric label="Volume" value={fmtUsd(b.volume)} className="col-span-2 sm:col-span-1" />
      </div>

      {both && (
        <div className="flex flex-wrap gap-2 px-3 sm:px-4 pt-3">
          <SourceSplit icon={<Bot size={12} />} label="Quentra algos" value={b.algoNet} tone="--apple-blue" />
          <SourceSplit icon={<User size={12} />} label="Manual" value={b.manualNet} tone="--apple-muted" />
        </div>
      )}

      {orders.length ? (
        <div className="px-1.5 sm:px-2 py-2" role="table" aria-label={`Orders on ${title}`}>
          <div role="row" className="hidden md:grid grid-cols-[76px_minmax(150px,1.4fr)_minmax(110px,1fr)_minmax(96px,.9fr)_minmax(92px,.9fr)_70px_minmax(96px,1fr)] gap-3 px-2.5 pb-1.5 text-[10px] font-medium uppercase tracking-wide text-apple-dim">
            <span role="columnheader">Time</span><span role="columnheader">Market</span><span role="columnheader">Source</span>
            <span role="columnheader" className="text-right">Size (USD)</span><span role="columnheader" className="text-right">Avg price</span>
            <span role="columnheader" className="text-right">Fee</span><span role="columnheader" className="text-right">Net PnL</span>
          </div>
          <ul className="space-y-1">
            {orders.map((o) => <OrderRow key={`${o.oid}-${o.dir}-${o.time}`} o={o} />)}
          </ul>
        </div>
      ) : (
        <div className="flex flex-col items-center text-center gap-1.5 px-4 py-6">
          <span className="w-9 h-9 rounded-full flex items-center justify-center text-apple-muted bg-black/[0.04] dark:bg-white/[0.06]"><CalendarDays size={17} /></span>
          <p className="text-[13px] font-medium text-apple-text">No trades on this day</p>
          <p className="text-[11px] text-apple-dim max-w-[320px]">{funding.length ? 'Only funding was paid or received on open positions.' : 'Nothing was filled and no funding was settled.'}</p>
        </div>
      )}

      {funding.length > 0 && (
        <div className="mx-3 sm:mx-4 mb-3 mt-1 rounded-xl px-3 py-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-[12px] bg-black/[0.03] dark:bg-white/[0.04]">
          <span className="font-medium text-apple-muted">Funding</span>
          {funding.map((f) => (
            <span key={f.coin} className="inline-flex items-center gap-1.5">
              <b className="text-apple-text">{f.coin}</b>
              <span className="text-apple-dim">{f.payments} payment{f.payments === 1 ? '' : 's'}</span>
              <b className={`font-mono tabular-nums ${signClass(f.usdc)}`}>{fmtUsd(f.usdc, { sign: true })}</b>
            </span>
          ))}
        </div>
      )}

      <p className="px-3 sm:px-4 pb-3 text-[10px] text-apple-dim leading-relaxed">
        Partial fills of one order are merged. Net PnL is the closed PnL of the order minus its fee. Orders placed by Quentra automation carry the algo name.
      </p>
    </section>
  );
}

function OrderRow({ o }) {
  const buy = o.side === 'BUY';
  const sideVar = buy ? '--apple-green' : '--apple-red';
  const open = o.kind === 'open';
  return (
    <li role="row"
      className="grid grid-cols-[1fr_auto] md:grid-cols-[76px_minmax(150px,1.4fr)_minmax(110px,1fr)_minmax(96px,.9fr)_minmax(92px,.9fr)_70px_minmax(96px,1fr)] gap-x-3 gap-y-1.5 items-center rounded-xl px-2.5 py-2 hover:bg-black/[0.025] dark:hover:bg-white/[0.035] transition-colors">
      <span role="cell" className="order-1 md:order-none font-mono tabular-nums text-[12px] text-apple-muted" title={o.last_time && o.last_time !== o.time ? `Filled ${fmtWibTime(o.time)}–${fmtWibTime(o.last_time)} WIB` : `${fmtWibTime(o.time)} WIB`}>
        {fmtWibTime(o.time)}
      </span>
      <span role="cell" className="order-3 md:order-none flex items-center gap-1.5 min-w-0">
        <span className="font-semibold text-[13px] text-apple-text">{o.coin}</span>
        <span className="rounded-md px-1.5 py-0.5 text-[10px] font-semibold whitespace-nowrap" style={{ color: `var(${sideVar})`, background: tint(sideVar, 12) }}>
          {o.dir || o.side}
        </span>
        {o.liquidation && (
          <span className="inline-flex items-center gap-0.5 rounded-md px-1.5 py-0.5 text-[10px] font-semibold text-apple-red" style={{ background: tint('--apple-red', 14) }}>
            <AlertTriangle size={10} />Liquidation
          </span>
        )}
      </span>
      <span role="cell" className="order-4 md:order-none justify-self-end md:justify-self-start min-w-0">
        {o.algo ? (
          <span className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium max-w-full" style={{ color: 'var(--apple-blue)', background: tint('--apple-blue', 10) }} title="Placed by Quentra automation">
            <Bot size={11} className="shrink-0" /><span className="truncate">{o.algo}</span>
          </span>
        ) : (
          <span className="inline-flex items-center gap-1 text-[11px] text-apple-dim" title="Placed manually"><User size={11} />Manual</span>
        )}
      </span>
      <span role="cell" className="order-5 md:order-none md:text-right leading-tight" title={`${fmtSize(o.size)} ${o.coin}`}>
        <b className="font-mono tabular-nums text-[12px] font-semibold text-apple-text">{fmtUsd(orderNotional(o))}</b>
        <span className="block text-[10px] text-apple-dim font-mono tabular-nums">
          {fmtSize(o.size)} {o.coin}
          {o.fills > 1 && <span className="ml-1" title={`${o.fills} partial fills merged`}>· {o.fills} fills</span>}
        </span>
      </span>
      <span role="cell" className="order-6 md:order-none text-right font-mono tabular-nums text-[12px] text-apple-text">
        <span className="text-apple-dim md:hidden">@ </span>{fmtPx(o.price)}
      </span>
      <span role="cell" className="hidden md:block text-right font-mono tabular-nums text-[12px] text-apple-muted" title={o.taker ? 'Taker fee' : 'Maker fee'}>
        {fmtUsd(-o.fee)}
      </span>
      <span role="cell" className="order-2 md:order-none text-right">
        {open ? (
          <span className="text-[11px] text-apple-dim">Opened</span>
        ) : (
          <span className="inline-flex flex-col items-end leading-tight">
            <b className={`font-mono tabular-nums text-[13px] ${signClass(o.net)}`}>{fmtUsd(o.net, { sign: true })}</b>
            <span className="text-[10px] text-apple-dim font-mono tabular-nums">gross {fmtUsd(o.closed_pnl, { sign: true })}</span>
          </span>
        )}
      </span>
    </li>
  );
}

function Metric({ label, value, cls = 'text-apple-text', strong = false, className = '' }) {
  return (
    <div className={`px-3 sm:px-4 py-2.5 min-w-0 ${className}`} style={{ background: 'var(--apple-card)' }}>
      <div className="text-[10px] text-apple-muted truncate">{label}</div>
      <div className={`font-mono tabular-nums ${strong ? 'text-[16px]' : 'text-[14px]'} font-bold truncate ${cls}`}>{value}</div>
    </div>
  );
}

function SourceSplit({ icon, label, value, tone }) {
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px]" style={{ background: tint(tone, 9) }}>
      <span style={{ color: `var(${tone})` }}>{icon}</span>
      <span className="text-apple-muted">{label}</span>
      <b className={`font-mono tabular-nums ${signClass(value)}`}>{fmtUsd(value, { sign: true })}</b>
    </span>
  );
}

function StepBtn({ label, disabled, onClick, children }) {
  return (
    <button type="button" aria-label={label} title={label} disabled={disabled} onClick={onClick}
      className="w-8 h-8 shrink-0 rounded-full flex items-center justify-center text-apple-text hover:bg-black/[0.06] dark:hover:bg-white/[0.08] disabled:opacity-25 disabled:cursor-not-allowed cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue">
      {children}
    </button>
  );
}
