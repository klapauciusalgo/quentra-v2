import React from 'react';
import { Check, X } from 'lucide-react';
import { Pill, tint } from '../portfolio/ui';
import { conditionProgress, gapLabel, fmtValue, fmtNum, isNum } from '../../utils/altseason';

const HINTS = {
  DOM_dlo365: 'How far BTC dominance (ex-stablecoins) has risen above its 1-year low.',
  ASI30: 'Share of the top-50 alts that beat BTC over the last 30 days.',
  BR200_chg30: '30-day change in the share of top-50 alts trading above their own 200-day average (USD).',
  ASI14_chg7: '7-day change of the 14-day alt-vs-BTC breadth.',
};

const fmtThreshold = (c) => {
  const t = isNum(c.threshold) ? c.threshold : null;
  if (t === null) return '—';
  const v = Math.abs(t) < 10 && !Number.isInteger(t) ? fmtNum(t, 2) : fmtNum(t, 0);
  return `${c.op === '<' ? '<' : '>'} ${v}${c.unit === '%' ? '%' : c.unit ? ` ${c.unit}` : ''}`;
};

/** Horizontal gauge: domain track, trigger zone, safe range, threshold tick and today's value. */
function Gauge({ cond, p }) {
  const [lo, hi] = p.domain;
  const pos = (v) => `${Math.min(100, Math.max(0, ((v - lo) / (hi - lo || 1)) * 100))}%`;
  const zoneLeft = p.op === '>' ? p.thresholdPos : 0;
  const zoneRight = p.op === '>' ? 1 : p.thresholdPos;
  const safe = Array.isArray(cond.safe_range) ? cond.safe_range : null;
  const safeLo = safe && isNum(safe[0]) ? safe[0] : lo;
  const safeHi = safe && isNum(safe[1]) ? safe[1] : hi;
  const tone = p.met ? '--apple-green' : '--apple-orange';
  return (
    <div className="mt-4" aria-hidden="true">
      <div className="relative h-2.5 rounded-full" style={{ background: tint('--apple-muted', 16) }}>
        {isNum(p.thresholdPos) && (
          <div className="absolute inset-y-0 rounded-full" style={{ left: `${zoneLeft * 100}%`, width: `${(zoneRight - zoneLeft) * 100}%`, background: tint('--apple-green', 26) }} />
        )}
        {safe && (
          <div className="absolute -inset-y-1 rounded-md border border-dashed"
            style={{ left: pos(safeLo), width: `calc(${pos(safeHi)} - ${pos(safeLo)})`, borderColor: tint('--apple-green', 60) }} />
        )}
        {isNum(p.thresholdPos) && (
          <div className="absolute -top-1.5 -bottom-1.5 w-0.5 rounded-full bg-apple-text" style={{ left: `calc(${p.thresholdPos * 100}% - 1px)` }} />
        )}
        {isNum(p.valuePos) && (
          <div className="absolute top-1/2 w-4 h-4 -mt-2 -ml-2 rounded-full border-2 border-white dark:border-apple-card shadow"
            style={{ left: `${p.valuePos * 100}%`, background: `var(${tone})` }} />
        )}
      </div>
      <div className="mt-1.5 flex justify-between text-[10px] tabular-nums text-apple-dim">
        <span>{fmtNum(lo, 0)}</span>
        <span>{fmtNum(hi, 0)}</span>
      </div>
    </div>
  );
}

function ConditionCard({ cond, stage, extra }) {
  const p = conditionProgress(cond);
  const tone = p.met ? 'green' : 'muted';
  const pct = isNum(p.progress) ? Math.round(p.progress * 100) : null;
  const titleId = `cond-${cond.key}`;
  return (
    <article aria-labelledby={titleId} className="apple-glass rounded-3xl p-4 min-w-0 flex flex-col">
      <header className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex items-center gap-1.5">
            <span className="text-[10px] font-bold tracking-wider" style={{ color: `var(${stage === 'CONFIRM' ? '--apple-green' : '--apple-orange'})` }}>{stage}</span>
            <code className="text-[10px] text-apple-dim font-mono truncate">{cond.key}</code>
          </div>
          <h3 id={titleId} className="mt-0.5 text-[14px] font-semibold leading-snug text-apple-text">{cond.label || cond.key}</h3>
        </div>
        <Pill tone={tone} className="mt-0.5">
          {p.met ? <Check className="w-3 h-3" aria-hidden="true" /> : <X className="w-3 h-3" aria-hidden="true" />}
          {p.met ? 'Met' : 'Not met'}
        </Pill>
      </header>

      <div className="mt-3 flex items-end justify-between gap-3">
        <div>
          <div className="text-[10px] uppercase tracking-wider text-apple-dim">Now</div>
          <div className="text-[26px] font-bold tracking-tight tabular-nums leading-tight" style={{ color: `var(${p.met ? '--apple-green' : '--apple-text'})` }}>
            {fmtValue(cond.value, cond.unit)}
          </div>
        </div>
        <div className="text-right">
          <div className="text-[10px] uppercase tracking-wider text-apple-dim">Trigger</div>
          <div className="text-[15px] font-semibold tabular-nums text-apple-text">{fmtThreshold(cond)}</div>
        </div>
      </div>

      <Gauge cond={cond} p={p} />

      <div className="mt-2 flex items-center justify-between gap-2 text-[12px]">
        <span className="font-medium" style={{ color: `var(${p.met ? '--apple-green' : '--apple-orange'})` }}>{gapLabel(cond)}</span>
        {pct !== null && <span className="tabular-nums text-apple-dim">{pct}% of the way</span>}
      </div>
      <span className="sr-only">
        {`${cond.label}: now ${fmtValue(cond.value, cond.unit)}, trigger ${fmtThreshold(cond)}, ${p.met ? 'met' : 'not met'}. ${gapLabel(cond)}.`}
      </span>

      <div className="mt-3 pt-3 border-t border-apple-border space-y-1.5 text-[12px] leading-relaxed">
        {cond.meaning && <p className="text-apple-text"><span className="text-apple-dim">When met: </span>{cond.meaning}</p>}
        <p className="text-apple-muted">{HINTS[cond.key] || ''}</p>
        {Array.isArray(cond.safe_range) && (
          <p className="text-apple-dim">
            Robust range: {isNum(cond.safe_range[0]) ? fmtNum(cond.safe_range[0], 1) : '…'}
            {isNum(cond.safe_range[1]) ? `–${fmtNum(cond.safe_range[1], 1)}` : '+'}
            {cond.unit === '%' ? '' : ` ${cond.unit || ''}`} <span className="text-apple-dim">(dashed box)</span>
          </p>
        )}
        {extra}
      </div>
    </article>
  );
}

/** The 3 WATCH conditions + the CONFIRM condition, each vs its threshold. */
export default function ConditionCards({ data }) {
  const watch = data.watch.conditions;
  const confirm = data.confirm.conditions;
  if (!watch.length && !confirm.length) {
    return <p className="apple-glass rounded-3xl p-5 text-[13px] text-apple-muted">No condition data in this snapshot.</p>;
  }
  return (
    <section aria-labelledby="altseason-conditions" className="space-y-3">
      <div className="flex items-end justify-between gap-3 flex-wrap px-1">
        <div>
          <h2 id="altseason-conditions" className="text-[17px] font-semibold tracking-tight text-apple-text">Conditions today</h2>
          <p className="text-[12px] text-apple-muted">WATCH fires when all three are met on the same daily close. CONFIRM adds a fourth.</p>
        </div>
        <div className="flex items-center gap-3 text-[11px] text-apple-dim">
          <span className="inline-flex items-center gap-1.5"><span className="w-3 h-2 rounded-sm" style={{ background: tint('--apple-green', 26) }} />Trigger zone</span>
          <span className="inline-flex items-center gap-1.5"><span className="w-0.5 h-3 rounded-full bg-apple-text" />Threshold</span>
        </div>
      </div>
      <div className="grid sm:grid-cols-2 xl:grid-cols-4 gap-3">
        {watch.map((c) => <ConditionCard key={c.key} cond={c} stage="WATCH" />)}
        {confirm.map((c) => (
          <ConditionCard key={c.key} cond={c} stage="CONFIRM"
            extra={<p className="text-apple-dim">Also requires a WATCH alert in the last 90 days{data.confirm.recent_watch ? ' (yes)' : ' (not now)'} and all WATCH conditions met.</p>} />
        ))}
      </div>
    </section>
  );
}
