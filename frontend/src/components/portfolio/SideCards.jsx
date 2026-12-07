import React from 'react';
import { fmtUsd, fmtPctSigned, monthLabel } from '../../utils/portfolio';
import { Card, signClass, tint, timeAgo } from './ui';

/** Donut of capital allocated per algo (enabled ones), plus long/short exposure. */
export function AllocationCard({ automation, exposure }) {
  const rows = automation.filter((a) => a.enabled && a.alloc_pct > 0);
  const total = rows.reduce((s, a) => s + a.alloc_pct, 0) || 1;
  const R = 42, C = 2 * Math.PI * R;
  let acc = 0;
  const gross = exposure.long + exposure.short || 1;
  if (!rows.length) {
    return (
      <Card title="Allocation" note="Capital budget per algo">
        <p className="text-[12px] text-apple-muted py-6 text-center">No algo has a capital budget yet. Budgets are set when you enable automated execution.</p>
      </Card>
    );
  }
  return (
    <Card title="Allocation" note="Capital budget per algo">
      <div className="flex items-center gap-4">
        <svg viewBox="0 0 100 100" className="w-28 h-28 shrink-0 -rotate-90" role="img" aria-label="Allocation by algo">
          <circle cx="50" cy="50" r={R} fill="none" stroke="var(--apple-muted)" strokeOpacity="0.12" strokeWidth="12" />
          {rows.map((a) => {
            const len = (a.alloc_pct / total) * C;
            const el = (
              <circle key={a.id} cx="50" cy="50" r={R} fill="none" stroke={`var(${a.color})`} strokeWidth="12"
                strokeDasharray={`${Math.max(0, len - 1.5)} ${C}`} strokeDashoffset={-acc} />
            );
            acc += len;
            return el;
          })}
        </svg>
        <ul className="flex-1 min-w-0 space-y-1.5">
          {rows.map((a) => (
            <li key={a.id} className="flex items-center gap-2 text-[12px] min-w-0">
              <span className="w-2 h-2 rounded-full shrink-0" style={{ background: `var(${a.color})` }} />
              <span className="text-apple-text truncate flex-1">{a.name} <span className="text-apple-dim">{a.asset}</span></span>
              <span className="font-mono tabular-nums text-apple-muted">{a.alloc_pct}%</span>
            </li>
          ))}
        </ul>
      </div>
      <div className="mt-4">
        <div className="flex justify-between text-[11px] mb-1.5">
          <span className="text-apple-green font-medium">Long {fmtUsd(exposure.long, { digits: 0 })}</span>
          <span className="text-apple-red font-medium">Short {fmtUsd(exposure.short, { digits: 0 })}</span>
        </div>
        <div className="flex h-2 rounded-full overflow-hidden gap-0.5" aria-hidden="true">
          <div style={{ width: `${(exposure.long / gross) * 100}%`, background: 'var(--apple-green)' }} />
          <div style={{ width: `${(exposure.short / gross) * 100}%`, background: 'var(--apple-red)' }} />
        </div>
        <div className="text-[11px] text-apple-dim mt-1.5">Net exposure <span className="font-mono text-apple-text">{fmtUsd(exposure.long - exposure.short, { digits: 0, sign: true })}</span></div>
      </div>
    </Card>
  );
}

const KIND_ICON = { open: '↗', close: '✓', stop: '⤓', block: '⦸', deposit: '＋' };

export function ActivityCard({ activity, note = 'Orders and decisions made by your algos' }) {
  return (
    <Card title="Activity" note={note}>
      {!activity.length && <p className="text-[12px] text-apple-muted py-6 text-center">No orders yet.</p>}
      <ol className="space-y-3">
        {activity.slice(0, 8).map((a, i) => (
          <li key={i} className="flex gap-3 min-w-0">
            <span className="w-7 h-7 rounded-full grid place-items-center text-[12px] font-bold shrink-0"
              style={{ color: `var(${a.tone})`, background: tint(a.tone, 14) }} aria-hidden="true">{KIND_ICON[a.kind] || '•'}</span>
            <div className="min-w-0 flex-1">
              <div className="text-[12.5px] font-medium text-apple-text leading-snug">{a.title}</div>
              <div className="text-[11px] text-apple-dim truncate">{a.detail} · {timeAgo(a.ago_ms)}</div>
            </div>
          </li>
        ))}
      </ol>
    </Card>
  );
}

export function MonthlyReturnsCard({ monthly }) {
  const max = Math.max(1, ...monthly.map((m) => Math.abs(m.return_pct ?? 0)));
  const ytd = monthly.reduce((acc, m) => acc * (1 + (m.return_pct ?? 0) / 100), 1);
  return (
    <Card title="Monthly returns" note={`Last 12 months · compounded ${fmtPctSigned((ytd - 1) * 100, 1)}`}>
      <div className="flex items-end gap-1 h-32" role="img" aria-label="Monthly returns bar chart">
        {monthly.map((m) => {
          const v = m.return_pct ?? 0;
          const h = (Math.abs(v) / max) * 50;
          return (
            <div key={m.month} className="flex-1 h-full flex flex-col justify-center relative group" title={`${monthLabel(m.month)}: ${fmtPctSigned(v, 1)}`}>
              <div className="h-1/2 flex items-end">
                {v > 0 && <div className="w-full rounded-t-[4px]" style={{ height: `${h * 2}%`, background: 'var(--apple-green)' }} />}
              </div>
              <div className="h-1/2 flex items-start">
                {v < 0 && <div className="w-full rounded-b-[4px]" style={{ height: `${h * 2}%`, background: 'var(--apple-red)' }} />}
              </div>
            </div>
          );
        })}
      </div>
      <div className="flex gap-1 mt-1.5">
        {monthly.map((m) => (
          <span key={m.month} className="flex-1 text-center text-[9px] text-apple-dim">
            {new Date(`${m.month}-01T00:00:00Z`).toLocaleDateString('en-US', { month: 'narrow', timeZone: 'UTC' })}
          </span>
        ))}
      </div>
    </Card>
  );
}

export function CostsCard({ costs, period }) {
  const rows = [
    { label: 'Trading fees', value: costs.fees },
    { label: 'Funding (net)', value: costs.funding },
  ];
  const net = costs.fees + costs.funding;
  return (
    <Card title="Costs & funding" note="This month">
      <dl className="space-y-2.5 text-[13px]">
        {rows.map((r) => (
          <div key={r.label} className="flex justify-between">
            <dt className="text-apple-muted">{r.label}</dt>
            <dd className={`font-mono tabular-nums font-semibold ${signClass(r.value)}`}>{fmtUsd(r.value, { sign: true })}</dd>
          </div>
        ))}
        <div className="flex justify-between pt-2.5 border-t border-black/[0.06] dark:border-white/[0.08]">
          <dt className="text-apple-text font-medium">Net cost</dt>
          <dd className={`font-mono tabular-nums font-bold ${signClass(net)}`}>{fmtUsd(net, { sign: true })}</dd>
        </div>
      </dl>
      <div className="grid grid-cols-3 gap-2 mt-4">
        {[
          ['Max DD', fmtPctSigned(period.max_drawdown_pct, 1), 'text-apple-red'],
          ['Sharpe', period.sharpe?.toFixed(1) ?? '—', 'text-apple-text'],
          ['Taker fee', costs.fee_rate_pct == null ? '—' : `${costs.fee_rate_pct}%`, 'text-apple-text'],
        ].map(([l, v, c]) => (
          <div key={l} className="rounded-xl px-2.5 py-2 bg-black/[0.03] dark:bg-white/[0.04] min-w-0">
            <div className="text-[10px] text-apple-dim">{l}</div>
            <div className={`font-mono tabular-nums text-[13px] font-semibold ${c}`}>{v}</div>
          </div>
        ))}
      </div>
    </Card>
  );
}
