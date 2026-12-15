import React from 'react';
import { AlertTriangle } from 'lucide-react';
import { Card, Pill, tint } from '../portfolio/ui';
import { episodeRows, fmtDate, fmtPctInt, leadLabel, isNum, fmtNum } from '../../utils/altseason';

function CaptureBar({ value, confirm }) {
  if (!isNum(value)) return <span className="text-apple-dim">—</span>;
  const tone = value >= 0.7 ? '--apple-green' : value >= 0.4 ? '--apple-orange' : '--apple-red';
  return (
    <div className="flex items-center gap-2 min-w-[120px]">
      <div className="relative h-1.5 flex-1 rounded-full" style={{ background: tint('--apple-muted', 16) }}>
        <div className="absolute inset-y-0 left-0 rounded-full" style={{ width: `${Math.max(2, value * 100)}%`, background: `var(${tone})` }} />
        {isNum(confirm) && confirm !== value && (
          <div className="absolute -top-1 -bottom-1 w-0.5 rounded-full" title={`CONFIRM captured ${fmtPctInt(confirm)}`}
            style={{ left: `calc(${confirm * 100}% - 1px)`, background: 'var(--apple-green)' }} />
        )}
      </div>
      <span className="w-9 text-right font-semibold tabular-nums" style={{ color: `var(${tone})` }}>{fmtPctInt(value)}</span>
    </div>
  );
}

function SummaryChip({ label, value, className = '' }) {
  return (
    <div className={`rounded-2xl px-3 py-2 ${className}`} style={{ background: tint('--apple-muted', 7) }}>
      <div className="text-[10px] uppercase tracking-wider text-apple-dim">{label}</div>
      <div className="text-[15px] font-semibold tabular-nums text-apple-text">{value}</div>
    </div>
  );
}

/** Historic altseasons (trough -> peak) with the alert that preceded each, plus false alarms. */
export default function EpisodeTable({ data }) {
  const rows = episodeRows(data.episodes, data.alerts);
  const s = data.summary || {};
  const lead = isNum(s.median_lead_trough) ? `${Math.abs(s.median_lead_trough)}d ${s.median_lead_trough >= 0 ? 'before' : 'after'}` : '—';
  return (
    <Card title="Historic altseasons" note="Alt/BTC trough → peak, and how much of the move was still ahead when WATCH fired">
      <div className="grid grid-cols-2 sm:grid-cols-5 gap-2 mb-4">
        <SummaryChip label="Captured, major" value={fmtPctInt(s.major_capture)} />
        <SummaryChip label="Captured, minor" value={fmtPctInt(s.minor_capture)} />
        <SummaryChip label="Median vs trough" value={lead} />
        <SummaryChip label="Median before peak" value={isNum(s.median_lead_peak) ? `${s.median_lead_peak}d` : '—'} />
        <SummaryChip className="col-span-2 sm:col-span-1" label="False alarms" value={`${s.false_alarms_watch ?? '—'} WATCH · ${s.false_alarms_confirm ?? '—'} CONFIRM`} />
      </div>
      {!rows.length ? (
        <p className="py-8 text-center text-[13px] text-apple-muted">No episodes in this snapshot.</p>
      ) : (
        <>
        <ul className="sm:hidden space-y-2" aria-label="Historic altseason episodes">
          {rows.map((r) => (r.kind === 'false' ? (
            <li key={`mf-${r.watch_date}`} className="rounded-2xl p-3" style={{ background: tint('--apple-red', 8) }}>
              <div className="flex items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 text-[13px] font-semibold text-apple-red"><AlertTriangle className="w-3.5 h-3.5" aria-hidden="true" />No altseason followed</span>
                <Pill tone="red">False alarm</Pill>
              </div>
              <div className="mt-1 text-[12px] text-apple-muted">WATCH {fmtDate(r.watch_date)} · CONFIRM filtered it out</div>
            </li>
          ) : (
            <li key={`m-${r.trough}-${r.peak}`} className="rounded-2xl p-3" style={{ background: tint('--apple-muted', 7) }}>
              <div className="flex items-center justify-between gap-2">
                <span className="text-[13px] font-semibold tabular-nums text-apple-text">{fmtDate(r.trough)} → {fmtDate(r.peak)}</span>
                <Pill tone={r.cls === 'major' ? 'purple' : 'blue'}>{r.cls === 'major' ? 'Major' : 'Minor'}</Pill>
              </div>
              <div className="mt-1 flex items-center justify-between gap-2 text-[12px] tabular-nums">
                <span className="text-apple-muted">WATCH {fmtDate(r.watch_date)} · {leadLabel(r.lead_trough)}</span>
                <span className="font-semibold text-apple-green">{isNum(r.gain_pct) ? `+${fmtNum(r.gain_pct, 0)}%` : '—'}</span>
              </div>
              <div className="mt-2"><CaptureBar value={r.capture} confirm={r.confirm_capture} /></div>
            </li>
          )))}
        </ul>
        <div className="hidden sm:block overflow-x-auto" tabIndex={0} role="region" aria-label="Historic altseason episodes (scrollable)">
          <table className="w-full min-w-[760px] text-[12px]">
            <caption className="sr-only">Altseason episodes, newest first, with the WATCH alert, its timing and the share of the move captured.</caption>
            <thead>
              <tr className="text-left text-[10px] uppercase tracking-wider text-apple-dim">
                <th scope="col" className="font-medium py-2 pr-3">Episode (trough → peak)</th>
                <th scope="col" className="font-medium py-2 pr-3">Type</th>
                <th scope="col" className="font-medium py-2 pr-3 text-right">Alt/BTC gain</th>
                <th scope="col" className="font-medium py-2 pr-3">WATCH alert</th>
                <th scope="col" className="font-medium py-2 pr-3">vs trough</th>
                <th scope="col" className="font-medium py-2 pr-3 text-right">Before peak</th>
                <th scope="col" className="font-medium py-2">Move captured</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (r.kind === 'false' ? (
                <tr key={`f-${r.watch_date}`} className="border-t border-apple-border" style={{ background: tint('--apple-red', 7) }}>
                  <td className="py-2.5 pr-3 font-medium text-apple-red">
                    <span className="inline-flex items-center gap-1.5"><AlertTriangle className="w-3.5 h-3.5" aria-hidden="true" />No altseason followed</span>
                  </td>
                  <td className="py-2.5 pr-3"><Pill tone="red">False alarm</Pill></td>
                  <td className="py-2.5 pr-3 text-right text-apple-dim">—</td>
                  <td className="py-2.5 pr-3 tabular-nums text-apple-text">{fmtDate(r.watch_date)}</td>
                  <td className="py-2.5 pr-3 text-apple-dim" colSpan={3}>Alt/BTC kept falling. CONFIRM did not fire, which is why it filters this one out.</td>
                </tr>
              ) : (
                <tr key={`${r.trough}-${r.peak}`} className="border-t border-apple-border">
                  <td className="py-2.5 pr-3 tabular-nums text-apple-text whitespace-nowrap">{fmtDate(r.trough)} → {fmtDate(r.peak)}</td>
                  <td className="py-2.5 pr-3"><Pill tone={r.cls === 'major' ? 'purple' : 'blue'}>{r.cls === 'major' ? 'Major' : 'Minor'}</Pill></td>
                  <td className="py-2.5 pr-3 text-right font-semibold tabular-nums text-apple-green">{isNum(r.gain_pct) ? `+${fmtNum(r.gain_pct, 0)}%` : '—'}</td>
                  <td className="py-2.5 pr-3 tabular-nums text-apple-text whitespace-nowrap">
                    {fmtDate(r.watch_date)}
                    {r.confirm_date && r.confirm_date !== r.watch_date && (
                      <div className="text-[10px] text-apple-dim">CONFIRM {fmtDate(r.confirm_date)}</div>
                    )}
                  </td>
                  <td className="py-2.5 pr-3 whitespace-nowrap" style={{ color: `var(${isNum(r.lead_trough) && r.lead_trough < 0 ? '--apple-orange' : '--apple-text'})` }}>{leadLabel(r.lead_trough)}</td>
                  <td className="py-2.5 pr-3 text-right tabular-nums text-apple-text">{isNum(r.lead_peak) ? `${Math.round(r.lead_peak)}d` : '—'}</td>
                  <td className="py-2.5"><CaptureBar value={r.capture} confirm={r.confirm_capture} /></td>
                </tr>
              )))}
            </tbody>
          </table>
        </div>
        </>
      )}
      <p className="mt-3 text-[11px] text-apple-dim">
        Captured = share of the trough-to-peak log gain still ahead when the alert fired (100% = alert at the trough). The green tick marks the CONFIRM capture when it differs.
      </p>
    </Card>
  );
}
