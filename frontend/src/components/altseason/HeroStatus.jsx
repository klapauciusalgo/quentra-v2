import React from 'react';
import { BellRing, CalendarClock, Database, Hourglass } from 'lucide-react';
import { tint } from '../portfolio/ui';
import {
  STATES, STATE_META, stateMeta, readiness, plainReading, lastAlertInfo, fmtDate, fmtDaysAgo, daysBetween, isNum,
} from '../../utils/altseason';

function ReadinessMeter({ met, total, cssVar }) {
  return (
    <div>
      <div className="flex items-baseline justify-between gap-2">
        <span className="text-[11px] font-medium uppercase tracking-wider text-apple-dim">WATCH readiness</span>
        <span className="text-[13px] font-semibold tabular-nums text-apple-text">{met}/{total} conditions</span>
      </div>
      <div
        role="meter"
        aria-label="WATCH conditions met today"
        aria-valuemin={0}
        aria-valuemax={total}
        aria-valuenow={met}
        aria-valuetext={`${met} of ${total} conditions met`}
        className="mt-2 grid gap-1.5"
        style={{ gridTemplateColumns: `repeat(${total}, minmax(0, 1fr))` }}
      >
        {Array.from({ length: total }, (_, i) => (
          <span
            key={i}
            className="h-2.5 rounded-full transition-colors motion-reduce:transition-none"
            style={{ background: i < met ? `var(${met === total ? '--apple-green' : cssVar === '--apple-muted' ? '--apple-orange' : cssVar})` : tint('--apple-muted', 18) }}
          />
        ))}
      </div>
    </div>
  );
}

function Fact({ icon: Icon, label, value, sub }) {
  return (
    <div className="rounded-2xl px-3 py-2.5 min-w-0" style={{ background: tint('--apple-muted', 7) }}>
      <div className="flex items-center gap-1.5 text-[10px] font-medium uppercase tracking-wider text-apple-dim">
        <Icon className="w-3 h-3 shrink-0" aria-hidden="true" />
        <span className="truncate">{label}</span>
      </div>
      <div className="mt-1 text-[14px] font-semibold text-apple-text tabular-nums truncate">{value}</div>
      {sub && <div className="text-[11px] text-apple-muted truncate">{sub}</div>}
    </div>
  );
}

/** Top card: today's state, readiness and the one-sentence reading. */
export default function HeroStatus({ data }) {
  const meta = stateMeta(data.state);
  const r = readiness(data.watch.conditions, data.readiness);
  const alert = lastAlertInfo(data);
  const hold = data.hold || {};
  const reading = plainReading(data);
  const live = data.state !== 'OFF';
  const asOfAge = data.last_date ? daysBetween(data.last_date, new Date().toISOString().slice(0, 10)) : null;

  return (
    <section
      aria-labelledby="altseason-state-title"
      className="apple-glass rounded-3xl p-4 sm:p-6 relative overflow-hidden"
      style={{ backgroundImage: `radial-gradient(120% 140% at 0% 0%, ${tint(meta.cssVar, data.state === 'OFF' ? 6 : 14)} 0%, transparent 55%)` }}
    >
      <div className="grid lg:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)] gap-5 lg:gap-8 items-start">
        <div className="min-w-0">
          <div className="flex items-center gap-3 flex-wrap">
            <span
              className="inline-flex items-center gap-2 rounded-2xl px-4 py-2 text-[22px] sm:text-[26px] font-bold tracking-tight leading-none"
              style={{ color: `var(${meta.cssVar})`, background: tint(meta.cssVar, 14), boxShadow: `inset 0 0 0 1px ${tint(meta.cssVar, 28)}` }}
              aria-label={`Signal state: ${meta.label}`}
            >
              <span className="relative flex w-2.5 h-2.5" aria-hidden="true">
                {live && <span className="absolute inline-flex w-full h-full rounded-full opacity-60 animate-ping motion-reduce:animate-none" style={{ background: `var(${meta.cssVar})` }} />}
                <span className="relative inline-flex w-2.5 h-2.5 rounded-full" style={{ background: `var(${meta.cssVar})` }} />
              </span>
              {meta.label}
            </span>
            <ol className="flex items-center gap-1 text-[10px] font-semibold" aria-label="Signal stages">
              {STATES.map((s) => {
                const m = STATE_META[s];
                const on = s === data.state;
                return (
                  <li key={s} aria-current={on ? 'step' : undefined}
                    className="rounded-full px-2 py-0.5"
                    style={on ? { color: `var(${m.cssVar})`, background: tint(m.cssVar, 16) } : { color: 'var(--apple-dim)' }}>
                    {s}
                  </li>
                );
              })}
            </ol>
          </div>
          <h2 id="altseason-state-title" className="mt-4 text-[19px] sm:text-[22px] font-semibold tracking-tight text-apple-text">{meta.title}</h2>
          <p className="mt-1.5 text-[14px] sm:text-[15px] leading-relaxed text-apple-text max-w-2xl">{reading}</p>
          <p className="mt-1 text-[12px] text-apple-muted max-w-2xl">{meta.blurb}</p>
        </div>

        <div className="space-y-4 min-w-0">
          <ReadinessMeter met={r.met} total={r.total} cssVar={meta.cssVar} />
          <div className="grid grid-cols-2 gap-2">
            <Fact icon={BellRing} label="Last alert" value={fmtDate(alert.latest)} sub={alert.latest ? fmtDaysAgo(alert.daysSince) : 'No alert yet'} />
            <Fact icon={Database} label="Data as of" value={fmtDate(data.last_date)}
              sub={isNum(asOfAge) && asOfAge > 2 ? `${asOfAge} days old` : 'Daily close, UTC'} />
            <Fact icon={Hourglass} label="Hold window"
              value={hold.active ? `${hold.days_left ?? '—'} days left` : 'Not active'}
              sub={hold.active ? `until ${fmtDate(hold.until)}` : `${hold.hold_days || 60}-day hold after a trigger`} />
            <Fact icon={CalendarClock} label="CONFIRM filter"
              value={data.confirm.on_now ? 'On today' : data.confirm.recent_watch ? 'Armed' : 'Not armed'}
              sub={data.confirm.recent_watch ? 'WATCH fired in the last 90 days' : 'Needs a WATCH in the last 90 days'} />
          </div>
        </div>
      </div>
    </section>
  );
}
