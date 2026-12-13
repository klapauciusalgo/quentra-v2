import React, { useMemo, useState } from 'react';
import { fmtUsd, fmtPctSigned, linePoints, drawdowns } from '../../utils/portfolio';
import { Card, Segmented, signClass } from './ui';
import { DISPLAY_TZ } from '../../utils/chartTime';

const W = 600, H = 200, DD_H = 44;

/**
 * `ranges`: [{ value, label, series }] — one series per selectable range
 * (demo: slices of one curve; live: Hyperliquid's day/week/month/allTime).
 */
export default function EquityCurveCard({ ranges, defaultRange, note }) {
  const [range, setRange] = useState(defaultRange ?? ranges[0]?.value);
  const [hover, setHover] = useState(null);

  const view = useMemo(() => (ranges.find((r) => r.value === range) || ranges[0])?.series || [], [ranges, range]);
  const model = useMemo(() => {
    if (view.length < 2) return null;
    const values = view.map((p) => p.value);
    const bench = view.map((p) => p.btc_value).filter((v) => typeof v === 'number');
    const all = values.concat(bench);
    const lo = Math.min(...all), hi = Math.max(...all);
    const dd = drawdowns(values);
    const ddMin = Math.min(-1, ...dd);
    const first = view[0], last = view[view.length - 1];
    return {
      equity: linePoints(values, W, H, { min: lo, max: hi, pt: 8 }),
      btc: bench.length === values.length ? linePoints(bench, W, H, { min: lo, max: hi, pt: 8 }) : '',
      dd: linePoints(dd, W, DD_H, { min: ddMin, max: 0, pt: 0 }),
      maxDd: Math.min(...dd),
      ret: first.value ? (last.value / first.value - 1) * 100 : null,
      btcRet: first.btc_value ? (last.btc_value / first.btc_value - 1) * 100 : null,
      pnl: last.value - first.value,
    };
  }, [view]);

  const rangeControl = (
    <Segmented size="sm" label="Equity range" options={ranges.map(({ value, label }) => ({ value, label }))} value={range}
      onChange={(v) => { setRange(v); setHover(null); }} />
  );
  if (!model) {
    return (
      <Card title="Equity curve" note={note} action={rangeControl} className="lg:col-span-2">
        <p className="text-sm text-apple-muted py-16 text-center">Not enough account history for this range yet.</p>
      </Card>
    );
  }

  const onMove = (e) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const x = Math.min(1, Math.max(0, (e.clientX - rect.left) / rect.width));
    setHover(Math.round(x * (view.length - 1)));
  };
  const hp = hover == null ? null : view[hover];

  return (
    <Card
      title="Equity curve"
      note={note}
      action={rangeControl}
      className="lg:col-span-2"
    >
      <div className="flex flex-wrap items-end gap-x-6 gap-y-2 mb-3">
        <div>
          <div className="text-[11px] text-apple-muted">{hp ? new Date(hp.t).toLocaleString('en-US', { day: 'numeric', month: 'short', year: 'numeric', hour: range === 'day' ? '2-digit' : undefined, minute: range === 'day' ? '2-digit' : undefined, timeZone: DISPLAY_TZ, hourCycle: 'h23' }) + (range === 'day' ? ' WIB' : '') : 'Range PnL'}</div>
          <div className={`font-mono tabular-nums text-lg font-bold ${hp ? 'text-apple-text' : signClass(model.pnl)}`}>
            {hp ? fmtUsd(hp.value) : `${fmtUsd(model.pnl, { sign: true })}`}
          </div>
        </div>
        <Legend color="var(--apple-blue)" label="Portfolio" value={fmtPctSigned(hp && view[0].value ? (hp.value / view[0].value - 1) * 100 : model.ret, 1)} />
        {model.btc && <Legend color="var(--apple-muted)" dashed label="BTC hold" value={fmtPctSigned(hp && view[0].btc_value ? (hp.btc_value / view[0].btc_value - 1) * 100 : model.btcRet, 1)} />}
        <Legend color="var(--apple-red)" label="Max drawdown" value={fmtPctSigned(model.maxDd, 1)} />
      </div>

      <div className="relative select-none" onMouseMove={onMove} onMouseLeave={() => setHover(null)}
        onTouchMove={(e) => onMove(e.touches[0] ? { currentTarget: e.currentTarget, clientX: e.touches[0].clientX } : e)}
        onTouchEnd={() => setHover(null)}>
        <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="w-full h-[180px] sm:h-[220px] block" role="img"
          aria-label={`Equity ${fmtPctSigned(model.ret, 1)} over the selected range`}>
          <defs>
            <linearGradient id="pf-eq-fill" x1="0" x2="0" y1="0" y2="1">
              <stop offset="0%" stopColor="var(--apple-blue)" stopOpacity="0.22" />
              <stop offset="100%" stopColor="var(--apple-blue)" stopOpacity="0" />
            </linearGradient>
          </defs>
          {[0.25, 0.5, 0.75].map((f) => (
            <line key={f} x1="0" x2={W} y1={H * f} y2={H * f} stroke="var(--apple-muted)" strokeOpacity="0.15" strokeDasharray="3 5" vectorEffect="non-scaling-stroke" />
          ))}
          <polygon points={`0,${H} ${model.equity} ${W},${H}`} fill="url(#pf-eq-fill)" />
          {model.btc && <polyline points={model.btc} fill="none" stroke="var(--apple-muted)" strokeWidth="1.5" strokeDasharray="5 4" vectorEffect="non-scaling-stroke" />}
          <polyline points={model.equity} fill="none" stroke="var(--apple-blue)" strokeWidth="2.25" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
          {hp && (
            <line x1={(hover / Math.max(1, view.length - 1)) * W} x2={(hover / Math.max(1, view.length - 1)) * W} y1="0" y2={H}
              stroke="var(--apple-text)" strokeOpacity="0.35" vectorEffect="non-scaling-stroke" />
          )}
        </svg>
        <svg viewBox={`0 0 ${W} ${DD_H}`} preserveAspectRatio="none" className="w-full h-11 block mt-1" aria-hidden="true">
          <polygon points={`0,0 ${model.dd} ${W},0`} fill="var(--apple-red)" fillOpacity="0.18" />
          <polyline points={model.dd} fill="none" stroke="var(--apple-red)" strokeWidth="1.25" vectorEffect="non-scaling-stroke" />
        </svg>
        <div className="flex justify-between text-[10px] text-apple-dim mt-1">
          <span>{fmtDate(view[0].t)}</span><span>Drawdown</span><span>{fmtDate(view[view.length - 1].t)}</span>
        </div>
      </div>
    </Card>
  );
}

const fmtDate = (t) => new Date(t).toLocaleDateString('en-US', { day: 'numeric', month: 'short', timeZone: DISPLAY_TZ });

function Legend({ color, label, value, dashed }) {
  return (
    <div className="min-w-0">
      <div className="flex items-center gap-1.5 text-[11px] text-apple-muted">
        <span className="inline-block w-3.5 h-0 border-t-2" style={{ borderColor: color, borderStyle: dashed ? 'dashed' : 'solid' }} />
        {label}
      </div>
      <div className="font-mono tabular-nums text-sm font-semibold text-apple-text">{value}</div>
    </div>
  );
}
