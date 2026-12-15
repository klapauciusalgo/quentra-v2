import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Card, Segmented, tint } from '../portfolio/ui';
import {
  RANGES, filterRange, nearestIndex, holdWindows, extent, logTicks, linearTicks, yearTicks, parseDay,
  thresholdFor, fmtDate, fmtNum, fmtSigned, isNum,
} from '../../utils/altseason';

const PANELS = [
  { field: 'dom_dlo365', key: 'DOM_dlo365', label: 'BTC dominance above 1y low', unit: 'pp', fmt: (v) => `${fmtNum(v, 1)} pp` },
  { field: 'asi30', key: 'ASI30', label: 'Alts beating BTC, 30d', unit: '%', fmt: (v) => `${fmtNum(v, 0)}%` },
  { field: 'br200_chg30', key: 'BR200_chg30', label: 'USD breadth change, 30d', unit: 'pp', fmt: (v) => `${fmtSigned(v, 0)} pp` },
];

const EP_STYLE = {
  major: { cssVar: '--apple-purple', pct: 16, label: 'Major altseason' },
  minor: { cssVar: '--apple-blue', pct: 10, label: 'Minor altseason' },
  neutral: { cssVar: '--apple-muted', pct: 9, label: 'Bear-market relief rally' },
};

function useWidth() {
  const ref = useRef(null);
  const [w, setW] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    const ro = new ResizeObserver(([e]) => setW(Math.round(e.contentRect.width)));
    ro.observe(el);
    setW(el.clientWidth);
    return () => ro.disconnect();
  }, []);
  return [ref, w];
}

function path(rows, field, x, y, transform = (v) => v) {
  let d = '';
  let pen = false;
  for (const r of rows) {
    const raw = r[field];
    const v = isNum(raw) ? transform(raw) : null;
    if (!isNum(v)) { pen = false; continue; }
    d += `${pen ? 'L' : 'M'}${x(parseDay(r.d)).toFixed(1)},${y(v).toFixed(1)}`;
    pen = true;
  }
  return d;
}

function LegendItem({ swatch, children }) {
  return <span className="inline-flex items-center gap-1.5 whitespace-nowrap">{swatch}{children}</span>;
}

/**
 * Alt/BTC ratio (log) with altseason windows, alerts and the signal-on strip,
 * plus three indicator panels with their thresholds. Shared hover crosshair;
 * keyboard: ← → (Shift = 30 days), Home / End, Esc.
 */
export default function SignalChart({ data }) {
  const [range, setRange] = useState('ALL');
  const [hover, setHover] = useState(null);
  const [wrapRef, W] = useWidth();
  const rows = useMemo(() => filterRange(data.series, range), [data.series, range]);
  useEffect(() => setHover(null), [range]);

  const narrow = W > 0 && W < 640;
  const L = narrow ? 34 : 46;
  const R = narrow ? 8 : 14;
  const mainTop = 18;
  const mainH = narrow ? 190 : 260;
  const stripY = mainTop + mainH + 8;
  const stripH = 8;
  const panelH = narrow ? 54 : 66;
  const panelGap = 30;
  const panelsTop = stripY + stripH + 10;
  const axisH = 22;
  const H = panelsTop + PANELS.length * (panelGap + panelH) + axisH;

  const model = useMemo(() => {
    if (!rows.length || W < 50) return null;
    const t0 = parseDay(rows[0].d);
    const t1 = parseDay(rows[rows.length - 1].d);
    const span = t1 - t0 || 1;
    const x = (t) => L + ((t - t0) / span) * (W - L - R);
    const base = rows.find((r) => isNum(r.alt_btc) && r.alt_btc > 0)?.alt_btc || 1;
    const rebase = (v) => (v > 0 ? (v / base) * 100 : null);
    const ext = extent(rows.map((r) => ({ v: isNum(r.alt_btc) ? rebase(r.alt_btc) : null })), 'v', { positive: true }) || [1, 100];
    const lo = Math.log10(ext[0] / 1.15);
    const hi = Math.log10(ext[1] * 1.15);
    const y = (v) => mainTop + (1 - (Math.log10(v) - lo) / (hi - lo || 1)) * mainH;
    const panels = PANELS.map((p, i) => {
      const th = thresholdFor(data, p.key);
      const e = extent(rows, p.field) || [0, 1];
      let pLo = Math.min(e[0], th?.threshold ?? e[0]);
      let pHi = Math.max(e[1], th?.threshold ?? e[1]);
      const pad = (pHi - pLo) * 0.08 || 1;
      pLo -= pad; pHi += pad;
      const top = panelsTop + i * (panelGap + panelH) + panelGap;
      const py = (v) => top + (1 - (v - pLo) / (pHi - pLo)) * panelH;
      return { ...p, th, top, py, lo: pLo, hi: pHi, d: path(rows, p.field, x, py), ticks: linearTicks(pLo, pHi, 2) };
    });
    return {
      t0, t1, x, y, rebase, panels,
      d: path(rows, 'alt_btc', x, y, rebase),
      yTicks: logTicks(10 ** lo, 10 ** hi, narrow ? 4 : 6),
      xTicks: yearTicks(t0, t1),
    };
  }, [rows, W, L, R, mainH, panelsTop, panelH, data, narrow]);

  const inRange = useCallback((a, b) => {
    if (!model) return null;
    const s = Math.max(parseDay(a), model.t0);
    const e = Math.min(parseDay(b), model.t1);
    return Number.isFinite(s) && Number.isFinite(e) && e >= s ? [model.x(s), model.x(e)] : null;
  }, [model]);

  const bands = useMemo(() => {
    if (!model) return [];
    const eps = [
      ...data.episodes.map((e) => ({ ...e, style: EP_STYLE[e.cls] || EP_STYLE.minor })),
      ...data.neutral_episodes.map((e) => ({ ...e, cls: 'neutral', style: EP_STYLE.neutral })),
    ];
    return eps.map((e) => ({ ...e, px: inRange(e.trough, e.peak) })).filter((e) => e.px);
  }, [model, data.episodes, data.neutral_episodes, inRange]);

  const windows = useMemo(() => (model ? holdWindows(rows).map((w) => inRange(w.start, w.end)).filter(Boolean) : []), [model, rows, inRange]);
  const alerts = useMemo(() => (model ? data.alerts.filter((a) => { const t = parseDay(a.date); return t >= model.t0 && t <= model.t1; }) : []), [model, data.alerts]);

  const onMove = (e) => {
    if (!model) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const px = e.clientX - rect.left;
    const t = model.t0 + ((px - L) / (W - L - R)) * (model.t1 - model.t0);
    setHover(nearestIndex(rows, t));
  };
  const onKey = (e) => {
    if (!rows.length) return;
    const step = e.shiftKey ? 30 : 1;
    const cur = hover ?? rows.length - 1;
    let next = null;
    if (e.key === 'ArrowLeft') next = Math.max(0, cur - step);
    else if (e.key === 'ArrowRight') next = Math.min(rows.length - 1, cur + step);
    else if (e.key === 'Home') next = 0;
    else if (e.key === 'End') next = rows.length - 1;
    else if (e.key === 'Escape') { setHover(null); return; }
    if (next !== null) { e.preventDefault(); setHover(next); }
  };

  const hv = hover !== null ? rows[hover] : null;
  const hx = hv && model ? model.x(parseDay(hv.d)) : null;
  const hvState = hv ? (hv.confirm ? 'CONFIRM' : hv.watch ? 'WATCH' : hv.hold ? 'HOLD' : 'OFF') : null;
  const hvEpisode = hv ? bands.find((b) => hv.d >= b.trough && hv.d <= b.peak) : null;
  const plotBottom = H - axisH;
  const muted = { stroke: 'var(--apple-border)' };
  const label = { fill: 'var(--apple-dim)', fontSize: 10 };

  return (
    <Card
      title="Signal history"
      note="Top-50 alts ÷ BTC (log, rebased to 100 at range start) with every alert since 2017"
      action={<Segmented size="sm" label="Chart range" value={range} onChange={setRange} options={RANGES.map((r) => ({ value: r.value, label: r.label }))} />}
    >
      <div className="flex flex-wrap gap-x-4 gap-y-1.5 text-[11px] text-apple-muted mb-3" aria-hidden="true">
        <LegendItem swatch={<span className="w-4 h-0.5 rounded-full" style={{ background: 'var(--apple-text)' }} />}>Alt/BTC ratio</LegendItem>
        {['major', 'minor', 'neutral'].map((k) => (
          <LegendItem key={k} swatch={<span className="w-3 h-3 rounded-[3px]" style={{ background: tint(EP_STYLE[k].cssVar, EP_STYLE[k].pct + 10) }} />}>{EP_STYLE[k].label}</LegendItem>
        ))}
        <LegendItem swatch={<svg width="10" height="9"><path d="M0 0H10L5 8Z" style={{ fill: 'var(--apple-orange)' }} /></svg>}>WATCH</LegendItem>
        <LegendItem swatch={<span className="w-2.5 h-2.5 rounded-full" style={{ background: 'var(--apple-green)' }} />}>CONFIRM</LegendItem>
        <LegendItem swatch={<svg width="10" height="9"><path d="M0 0H10L5 8Z" style={{ fill: 'var(--apple-red)' }} /></svg>}>False alarm</LegendItem>
        <LegendItem swatch={<span className="w-4 h-2 rounded-sm" style={{ background: 'var(--apple-green)' }} />}>Signal on (in alts)</LegendItem>
      </div>

      <div ref={wrapRef} className="relative w-full select-none">
        {!rows.length ? (
          <p className="py-16 text-center text-[13px] text-apple-muted">No history in this snapshot.</p>
        ) : model && (
          <>
            <svg
              width={W}
              height={H}
              role="img"
              tabIndex={0}
              aria-label={`Altseason signal history, ${fmtDate(rows[0].d)} to ${fmtDate(rows[rows.length - 1].d)}. ${alerts.length} alerts in range. Use the arrow keys to inspect days.`}
              onPointerMove={onMove}
              onPointerDown={onMove}
              onPointerLeave={(e) => { if (e.pointerType === 'mouse') setHover(null); }}
              onKeyDown={onKey}
              onBlur={() => setHover(null)}
              className="block rounded-xl outline-none focus-visible:ring-2 focus-visible:ring-apple-blue touch-pan-y"
            >
              {/* episode bands across all panels */}
              {bands.map((b) => (
                <g key={`${b.cls}-${b.trough}`}>
                  <rect x={b.px[0]} y={mainTop} width={Math.max(2, b.px[1] - b.px[0])} height={plotBottom - mainTop}
                    style={{ fill: tint(b.style.cssVar, b.style.pct) }} />
                  {b.cls === 'major' && isNum(b.gain_pct) && b.px[1] - b.px[0] > 22 && (
                    <text x={(b.px[0] + b.px[1]) / 2} y={mainTop + 12} textAnchor="middle" style={{ fill: `var(${b.style.cssVar})`, fontSize: 10, fontWeight: 600 }}>
                      +{Math.round(b.gain_pct)}%
                    </text>
                  )}
                </g>
              ))}

              {/* main: grid + ratio */}
              {model.yTicks.map((v) => (
                <g key={v}>
                  <line x1={L} x2={W - R} y1={model.y(v)} y2={model.y(v)} style={muted} />
                  <text x={L - 6} y={model.y(v) + 3} textAnchor="end" style={label}>{v >= 1 ? fmtNum(v, 0) : v}</text>
                </g>
              ))}
              <path d={model.d} fill="none" style={{ stroke: 'var(--apple-text)', strokeWidth: 1.5, strokeLinejoin: 'round' }} />

              {/* alerts */}
              {alerts.map((a) => {
                const ax = model.x(parseDay(a.date));
                const color = a.false_positive ? '--apple-red' : a.stage === 'confirm' ? '--apple-green' : '--apple-orange';
                return a.stage === 'confirm' ? (
                  <circle key={`c-${a.date}`} cx={ax} cy={mainTop + mainH - 6} r={3.5} style={{ fill: `var(${color})`, stroke: 'var(--apple-card)', strokeWidth: 1 }}>
                    <title>{`CONFIRM ${fmtDate(a.date)}`}</title>
                  </circle>
                ) : (
                  <g key={`w-${a.date}`}>
                    <line x1={ax} x2={ax} y1={mainTop} y2={mainTop + mainH} style={{ stroke: `var(${color})`, strokeWidth: 1, strokeDasharray: '3 3', opacity: 0.8 }} />
                    <path d={`M${ax - 5},${mainTop - 10}H${ax + 5}L${ax},${mainTop - 2}Z`} style={{ fill: `var(${color})` }}>
                      <title>{`${a.false_positive ? 'False alarm' : 'WATCH'} ${fmtDate(a.date)}`}</title>
                    </path>
                  </g>
                );
              })}

              {/* signal-on strip */}
              <rect x={L} y={stripY} width={W - L - R} height={stripH} rx={3} style={{ fill: tint('--apple-muted', 12) }} />
              {windows.map(([a, b]) => (
                <rect key={a} x={a} y={stripY} width={Math.max(2, b - a)} height={stripH} rx={2} style={{ fill: 'var(--apple-green)' }} />
              ))}

              {/* indicator panels */}
              {model.panels.map((p) => {
                const th = p.th;
                const ty = th ? p.py(th.threshold) : null;
                const zoneTop = th ? (th.op === '>' ? p.top : ty) : null;
                const zoneH = th ? (th.op === '>' ? ty - p.top : p.top + panelH - ty) : 0;
                const last = [...rows].reverse().find((r) => isNum(r[p.field]));
                return (
                  <g key={p.key}>
                    <text x={L} y={p.top - 9} style={{ fill: 'var(--apple-text)', fontSize: 11, fontWeight: 600 }}>
                      {p.label}
                      <tspan style={{ fill: 'var(--apple-dim)', fontWeight: 400 }}>
                        {th && !narrow ? `  trigger ${th.op} ${fmtNum(th.threshold, th.threshold % 1 ? 2 : 0)}` : ''}
                      </tspan>
                    </text>
                    {last && (
                      <text x={W - R} y={p.top - 9} textAnchor="end" style={{ fill: 'var(--apple-muted)', fontSize: 11, fontWeight: 600 }}>
                        now {p.fmt(last[p.field])}
                      </text>
                    )}
                    <rect x={L} y={p.top} width={W - L - R} height={panelH} style={{ fill: 'none', stroke: 'var(--apple-border)' }} />
                    {th && zoneH > 0 && <rect x={L} y={zoneTop} width={W - L - R} height={zoneH} style={{ fill: tint('--apple-green', 12) }} />}
                    {p.ticks.map((v) => (
                      <text key={v} x={L - 6} y={p.py(v) + 3} textAnchor="end" style={label}>{fmtNum(v, 0)}</text>
                    ))}
                    {th && <line x1={L} x2={W - R} y1={ty} y2={ty} style={{ stroke: 'var(--apple-green)', strokeWidth: 1, strokeDasharray: '4 3' }} />}
                    <path d={p.d} fill="none" style={{ stroke: 'var(--apple-blue)', strokeWidth: 1.25, strokeLinejoin: 'round' }} />
                  </g>
                );
              })}

              {/* time axis */}
              {model.xTicks.map((t) => (
                <g key={t.t}>
                  <line x1={model.x(t.t)} x2={model.x(t.t)} y1={plotBottom} y2={plotBottom + 4} style={muted} />
                  <text x={model.x(t.t)} y={plotBottom + 15} textAnchor="middle" style={label}>{t.label}</text>
                </g>
              ))}

              {/* crosshair */}
              {hv && (
                <g pointerEvents="none">
                  <line x1={hx} x2={hx} y1={mainTop} y2={plotBottom} style={{ stroke: 'var(--apple-text)', strokeWidth: 1, opacity: 0.45 }} />
                  {isNum(hv.alt_btc) && hv.alt_btc > 0 && <circle cx={hx} cy={model.y(model.rebase(hv.alt_btc))} r={4} style={{ fill: 'var(--apple-text)', stroke: 'var(--apple-card)', strokeWidth: 2 }} />}
                  {model.panels.map((p) => isNum(hv[p.field]) && (
                    <circle key={p.key} cx={hx} cy={p.py(hv[p.field])} r={3} style={{ fill: 'var(--apple-blue)', stroke: 'var(--apple-card)', strokeWidth: 1.5 }} />
                  ))}
                </g>
              )}
            </svg>

            {hv && (
              <div
                role="status"
                aria-live="polite"
                className="absolute top-8 z-10 w-[210px] rounded-2xl apple-glass px-3 py-2.5 text-[11px] pointer-events-none"
                style={hx > W / 2 ? { right: W - hx + 12 } : { left: hx + 12 }}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[12px] font-semibold text-apple-text">{fmtDate(hv.d)}</span>
                  <span className="text-[10px] font-bold" style={{ color: `var(${hvState === 'OFF' ? '--apple-dim' : hvState === 'CONFIRM' ? '--apple-green' : hvState === 'WATCH' ? '--apple-orange' : '--apple-blue'})` }}>{hvState}</span>
                </div>
                {hvEpisode && <div className="mt-0.5 font-medium" style={{ color: `var(${hvEpisode.style.cssVar})` }}>{hvEpisode.style.label}</div>}
                <dl className="mt-1.5 grid grid-cols-[1fr_auto] gap-x-3 gap-y-0.5 tabular-nums">
                  <dt className="text-apple-muted">Alt/BTC (rebased)</dt><dd className="text-right text-apple-text">{isNum(hv.alt_btc) ? fmtNum(model.rebase(hv.alt_btc), 1) : '—'}</dd>
                  {PANELS.map((p) => (
                    <React.Fragment key={p.key}>
                      <dt className="text-apple-muted">{p.key}</dt>
                      <dd className="text-right text-apple-text">{isNum(hv[p.field]) ? p.fmt(hv[p.field]) : '—'}</dd>
                    </React.Fragment>
                  ))}
                  <dt className="text-apple-muted">BTC.D ex-stables</dt><dd className="text-right text-apple-text">{isNum(hv.btc_d) ? `${fmtNum(hv.btc_d, 1)}%` : '—'}</dd>
                  <dt className="text-apple-muted">BTC</dt><dd className="text-right text-apple-text">{isNum(hv.btc_usd) && hv.btc_usd > 0 ? `$${fmtNum(hv.btc_usd, 0)}` : '—'}</dd>
                </dl>
              </div>
            )}
          </>
        )}
      </div>
      <p className="mt-2 text-[11px] text-apple-dim">
        Shaded windows run from the alt/BTC trough to its peak. Green areas in the lower panels are the trigger zones. Tap or hover to inspect a day; focus the chart and use the arrow keys.
      </p>
    </Card>
  );
}
