import React, { useState } from 'react';
import { fmtUsd, fmtPctSigned } from '../../utils/portfolio';
import { validateLevel, levelPreview, priceFromPct, pctFromPrice, fmtPctInput, parsePct, tpslChanges, closePreview, parsePrice, fmtSize, positionValue } from '../../utils/positions';
import { Card, SideTag, Pill, Segmented, signClass, tint } from './ui';

const fmtPx = (v) => fmtUsd(v, { digits: v >= 1 ? 2 : 4 });
const QUICK = { sl: [1, 2, 5], tp: [2, 5, 10] };
const FRACTIONS = [{ value: 0.25, label: '25%' }, { value: 0.5, label: '50%' }, { value: 0.75, label: '75%' }, { value: 1, label: '100%' }];
const keyOf = (p) => `${p.coin}-${p.side}`;

function LiqMeter({ pct }) {
  // ≥ 50% away is comfortable; under 15% is dangerous.
  const v = pct == null ? null : pct;
  const tone = v == null ? '--apple-muted' : v < 15 ? '--apple-red' : v < 30 ? '--apple-orange' : '--apple-green';
  return (
    <div className="min-w-[88px]">
      <div className="font-mono tabular-nums text-[12px] text-apple-text">{v == null ? '—' : `${v.toFixed(0)}% away`}</div>
      <div className="h-1 rounded-full mt-1 overflow-hidden" style={{ background: tint('--apple-muted', 16) }} aria-hidden="true">
        <div className="h-full rounded-full" style={{ width: `${Math.min(100, v ?? 0)}%`, background: `var(${tone})` }} />
      </div>
    </div>
  );
}

/** Position value in dollars at the live mark price, with the coin amount below. */
function PositionSize({ p }) {
  const value = positionValue(p);
  return (
    <div className="font-mono tabular-nums whitespace-nowrap">
      <div className="font-semibold text-apple-text">{value == null ? '—' : fmtUsd(value)}</div>
      <div className="text-[11px] text-apple-muted">{fmtSize(p.size)} {p.coin}</div>
    </div>
  );
}

function Levels({ p }) {
  return (
    <div className="font-mono tabular-nums text-[12px] leading-5 whitespace-nowrap">
      <div><span className="text-apple-dim">TP </span>{p.tp ? <span className="text-apple-green">{fmtPx(p.tp)}</span> : <span className="text-apple-dim">—</span>}</div>
      <div><span className="text-apple-dim">SL </span>{p.sl ? <span className="text-apple-red">{fmtPx(p.sl)}</span> : <span className="text-apple-dim">—</span>}</div>
    </div>
  );
}

const btn = 'rounded-full px-2.5 min-h-[30px] text-[12px] font-semibold cursor-pointer disabled:opacity-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue';

export function LevelField({ kind, p, value, onChange, error, locked, touch = false, idPrefix }) {
  const label = kind === 'sl' ? 'Stop-loss' : 'Take-profit';
  const pctLabel = kind === 'sl' ? 'Loss' : 'Gain';
  const tone = kind === 'sl' ? '--apple-red' : '--apple-green';
  // The % field keeps its own text so typing "2." is not reformatted mid-edit.
  const [pctText, setPctText] = useState(() => fmtPctInput(pctFromPrice(p, kind, parsePrice(value))));
  const px = parsePrice(value);
  const prev = error ? null : levelPreview(p, px);
  const lev = Number(p.leverage) || 1;

  const fromPrice = (raw) => {
    onChange(raw);
    setPctText(fmtPctInput(pctFromPrice(p, kind, parsePrice(raw))));
  };
  const fromPct = (raw) => {
    setPctText(raw);
    const pct = parsePct(raw);
    if (pct == null) { onChange(''); return; }
    const next = Number.isNaN(pct) ? null : priceFromPct(p, kind, pct);
    onChange(next == null ? 'invalid' : String(next));
  };
  const field = 'flex items-center rounded-xl bg-white dark:bg-white/10 px-3 focus-within:ring-2 focus-within:ring-apple-blue';

  return (
    <div className="min-w-0">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[11px] font-semibold" style={{ color: `var(${tone})` }}>{label}</span>
        <div className="flex gap-1">
          {QUICK[kind].map((pct) => (
            <button key={pct} type="button" onClick={() => fromPct(String(pct))}
              className={`rounded-full font-semibold text-apple-muted hover:text-apple-text cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue ${touch ? 'px-2.5 min-h-[40px] min-w-[40px] sm:min-h-[26px] sm:min-w-0 text-[11px] tabular-nums' : 'px-1.5 py-0.5 text-[10px]'}`}
              style={{ background: tint('--apple-muted', 10) }} aria-label={`${label} ${pct}% ${kind === 'sl' ? 'loss' : 'gain'} from entry`}>{pct}%</button>
          ))}
        </div>
      </div>
      <div className="mt-1 flex gap-2">
        <div className={`${field} flex-1 min-w-0`}>
          <span className="text-apple-dim text-sm">$</span>
          <input type="text" inputMode="decimal" value={value === 'invalid' ? '' : value} onChange={(e) => fromPrice(e.target.value)} placeholder="Not set"
            className={`w-full min-w-0 bg-transparent pl-1 text-sm font-mono tabular-nums text-apple-text outline-none ${touch ? 'py-2.5' : 'py-2'}`} aria-label={`${label} price`}
            aria-invalid={Boolean(error)} aria-describedby={idPrefix ? `${idPrefix}-${kind}-msg` : undefined} />
          {value && !locked && (
            <button type="button" onClick={() => fromPrice('')} className={`text-apple-dim hover:text-apple-text px-1 cursor-pointer ${touch ? 'min-w-[32px] min-h-[40px]' : ''}`} aria-label={`Remove ${label.toLowerCase()}`}>×</button>
          )}
        </div>
        <div className={`${field} w-[104px] shrink-0`} title={`${pctLabel} from the entry price (${fmtPx(p.entry)}), before leverage`}>
          <span className="text-apple-dim text-[10px] font-semibold whitespace-nowrap">{pctLabel}</span>
          <input type="text" inputMode="decimal" value={pctText} onChange={(e) => fromPct(e.target.value)} placeholder="—"
            className={`w-full min-w-0 bg-transparent pl-1.5 text-sm font-mono tabular-nums text-apple-text outline-none text-right ${touch ? 'py-2.5' : 'py-2'}`} aria-label={`${label} ${pctLabel.toLowerCase()} % from entry`} />
          <span className="text-apple-dim text-sm pl-0.5">%</span>
        </div>
      </div>
      <p id={idPrefix ? `${idPrefix}-${kind}-msg` : undefined} className={`mt-1 text-[11px] min-h-[16px] tabular-nums ${error ? 'text-apple-red' : 'text-apple-dim'}`}>
        {error || (prev ? (
          <>
            At this level <span className={signClass(prev.pnl)}>{fmtUsd(prev.pnl, { sign: true })}</span>
            {lev > 1 && <> · ROE <span className={signClass(prev.pct)}>{fmtPctSigned(prev.pct * lev, 1)}</span></>}
          </>
        ) : 'No order')}
      </p>
    </div>
  );
}

function TpslEditor({ p, onSubmit, onCancel, busy }) {
  const [draft, setDraft] = useState({ sl: p.sl ? String(p.sl) : '', tp: p.tp ? String(p.tp) : '' });
  const errors = { sl: validateLevel('sl', parsePrice(draft.sl), p), tp: validateLevel('tp', parsePrice(draft.tp), p) };
  const algoNeedsStop = Boolean(p.algo) && !draft.sl.trim();
  const changes = tpslChanges(draft, p);
  const invalid = Boolean(errors.sl || errors.tp || algoNeedsStop);
  return (
    <div className="space-y-3">
      <div className="grid sm:grid-cols-2 gap-3">
        <LevelField kind="sl" p={p} value={draft.sl} onChange={(v) => setDraft((d) => ({ ...d, sl: v }))}
          error={errors.sl || (algoNeedsStop ? 'Algo positions always keep a stop-loss' : null)} locked={Boolean(p.algo)} />
        <LevelField kind="tp" p={p} value={draft.tp} onChange={(v) => setDraft((d) => ({ ...d, tp: v }))} error={errors.tp} />
      </div>
      <p className="text-[11px] text-apple-dim">
        Loss/Gain % are measured from your entry ({fmtPx(p.entry)}), before leverage. Orders cover the whole position and are cancelled automatically when it closes. Current price {fmtPx(p.mark)}.
        {p.algo && <> Managed by <b className="text-apple-text">{p.algo}</b>: the algo may still tighten the stop later, it never loosens it.</>}
      </p>
      <div className="flex gap-2">
        <button type="button" disabled={!changes || invalid || busy} onClick={() => onSubmit(changes)} className={`${btn} text-white`}
          style={{ background: 'var(--apple-blue)' }}>{busy ? 'Saving…' : 'Save TP/SL'}</button>
        <button type="button" onClick={onCancel} className={`${btn} text-apple-text`} style={{ background: tint('--apple-muted', 12) }}>Cancel</button>
      </div>
    </div>
  );
}

function ClosePanel({ p, onSubmit, onCancel, busy }) {
  const [fraction, setFraction] = useState(1);
  const prev = closePreview(p, fraction);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        <Segmented size="sm" label="Amount to close" value={fraction} onChange={setFraction} options={FRACTIONS} />
        <span className="text-[12px] text-apple-muted font-mono tabular-nums">
          {fmtSize(prev.qty)} {p.coin} ≈ {fmtUsd(prev.value, { digits: 0 })} · est. <span className={signClass(prev.pnl)}>{fmtUsd(prev.pnl, { sign: true })}</span>
        </span>
      </div>
      <p className={`text-[11px] ${prev.tooSmall ? 'text-apple-red' : 'text-apple-dim'}`}>
        {prev.tooSmall ? 'Below Hyperliquid\'s $10 minimum order. Choose a larger amount.'
          : prev.closesAll && fraction < 1 ? 'The rest would be under $10 and could not be closed later, so the whole position is closed.'
          : 'Market order (IOC) capped at your max slippage.'}
        {p.algo && !prev.tooSmall && (prev.closesAll ? ` ${p.algo} stops managing this trade.` : ` ${p.algo} keeps managing the rest; its stop is resized.`)}
      </p>
      <div className="flex gap-2">
        <button type="button" disabled={prev.tooSmall || busy} onClick={() => onSubmit(fraction)} className={`${btn} text-white`}
          style={{ background: 'var(--apple-red)' }}>{busy ? 'Closing…' : prev.closesAll ? 'Close position' : `Close ${fraction * 100}%`}</button>
        <button type="button" onClick={onCancel} className={`${btn} text-apple-text`} style={{ background: tint('--apple-muted', 12) }}>Cancel</button>
      </div>
    </div>
  );
}

function RowActions({ p, panel, setPanel, busy }) {
  const k = keyOf(p);
  const toggle = (mode) => setPanel(panel?.key === k && panel.mode === mode ? null : { key: k, mode });
  const active = (mode) => panel?.key === k && panel.mode === mode;
  return (
    <div className="flex gap-1.5 justify-end">
      <button type="button" disabled={busy} onClick={() => toggle('tpsl')} aria-expanded={active('tpsl')}
        className={`${btn} text-apple-blue`} style={{ background: tint('--apple-blue', active('tpsl') ? 18 : 10) }}>TP/SL</button>
      <button type="button" disabled={busy} onClick={() => toggle('close')} aria-expanded={active('close')}
        className={`${btn} text-apple-red`} style={{ background: tint('--apple-red', active('close') ? 18 : 10) }}>Close</button>
    </div>
  );
}

/**
 * Open positions. With `manage` (signed-in wallet with an active agent) every
 * position, manual or algo, gets TP/SL editing, (partial) close and a Close all.
 * manage: { setTpsl(coin, body), close(coin, fraction), closeAll() } -> Promise
 */
export default function PositionsCard({ positions, manage }) {
  const [panel, setPanel] = useState(null);
  const [busy, setBusy] = useState(null);
  const [message, setMessage] = useState(null);

  const act = async (k, fn, okText) => {
    setBusy(k); setMessage(null);
    try {
      const res = await fn();
      setPanel(null);
      setMessage({ ok: true, text: typeof okText === 'function' ? okText(res) : okText });
    } catch (e) {
      setMessage({ ok: false, text: e.message });
    } finally {
      setBusy(null);
    }
  };

  const closeAll = () => {
    const algos = positions.filter((p) => p.algo).length;
    const text = `Close all ${positions.length} position${positions.length === 1 ? '' : 's'} at market`
      + `${algos ? `, including ${algos} held by algos` : ''}? Automated trading stays as it is, so algos can open new positions on their next signal. `
      + 'Use Emergency stop in Automation to also switch automation off.';
    if (!window.confirm(text)) return;
    act('all', manage.closeAll, (res) => {
      const failed = (res?.results || []).filter((r) => !r.ok);
      return failed.length ? `Some positions could not be closed: ${failed.map((r) => `${r.coin} (${r.detail})`).join(', ')}` : 'All positions closed';
    });
  };

  const renderPanel = (p) => {
    if (!manage || panel?.key !== keyOf(p)) return null;
    return panel.mode === 'tpsl'
      ? <TpslEditor p={p} busy={busy === keyOf(p)} onCancel={() => setPanel(null)}
          onSubmit={(body) => act(keyOf(p), () => manage.setTpsl(p.coin, body), `${p.coin}: TP/SL updated`)} />
      : <ClosePanel p={p} busy={busy === keyOf(p)} onCancel={() => setPanel(null)}
          onSubmit={(fraction) => act(keyOf(p), () => manage.close(p.coin, fraction), (res) => (res?.result?.flat ? `${p.coin} position closed` : `${p.coin}: closed ${fmtSize(res?.result?.closed)}`))} />;
  };

  const closeAllButton = manage && positions.length > 0 && (
    <button type="button" onClick={closeAll} disabled={Boolean(busy)} className={`${btn} shrink-0`}
      style={{ color: 'var(--apple-red)', background: tint('--apple-red', 10) }}>{busy === 'all' ? 'Closing…' : 'Close all'}</button>
  );
  const headers = ['Market', 'Size', 'Entry → Mark', 'Unrealized', 'TP / SL', 'Liquidation', ...(manage ? [''] : [])];

  return (
    <Card title="Open positions" note={`${positions.length} on Hyperliquid perps · marks update live`} className="lg:col-span-2" action={closeAllButton}>
      {message && (
        <p role={message.ok ? 'status' : 'alert'} className={`text-[12px] mb-3 ${message.ok ? 'text-apple-green' : 'text-apple-red'}`}>{message.text}</p>
      )}
      {positions.length === 0 ? (
        <p className="text-sm text-apple-muted py-6 text-center">No open positions. Algos are watching for the next entry.</p>
      ) : (
        <>
          {/* desktop table */}
          <div className="hidden md:block overflow-x-auto -mx-1">
            <table className="w-full text-[13px]">
              <thead>
                <tr className="text-[11px] text-apple-dim text-left">
                  {headers.map((h, i) => <th key={h || i} scope="col" className="font-medium px-2 pb-2 whitespace-nowrap">{h}</th>)}
                </tr>
              </thead>
              <tbody>
                {positions.map((p) => {
                  const extra = renderPanel(p);
                  return (
                    <React.Fragment key={keyOf(p)}>
                      <tr className="border-t border-black/[0.06] dark:border-white/[0.08]">
                        <td className="px-2 py-3">
                          <div className="flex items-center gap-2 whitespace-nowrap">
                            <span className="font-semibold text-apple-text">{p.coin}-PERP</span>
                            <SideTag side={p.side} />
                            <span className="text-[10px] text-apple-dim">{p.leverage}× {p.leverage_type}</span>
                          </div>
                          <div className="flex items-center gap-2 mt-1 whitespace-nowrap text-[11px]">
                            {p.algo ? <Pill tone="blue">{p.algo}</Pill> : <span className="text-apple-dim">Manual</span>}
                          </div>
                        </td>
                        <td className="px-2 py-3"><PositionSize p={p} /></td>
                        <td className="px-2 py-3 font-mono tabular-nums text-[12px] leading-5 whitespace-nowrap">
                          <div className="text-apple-muted">{fmtPx(p.entry)}</div>
                          <div className="text-apple-text"><span className="text-apple-dim" aria-hidden="true">→ </span>{fmtPx(p.mark)}</div>
                        </td>
                        <td className="px-2 py-3 font-mono tabular-nums whitespace-nowrap">
                          <span className={`font-semibold ${signClass(p.unrealized_pnl)}`}>{fmtUsd(p.unrealized_pnl, { sign: true })}</span>
                          <span className={`ml-1.5 text-[11px] ${signClass(p.roe_pct)}`}>{fmtPctSigned(p.roe_pct, 1)}</span>
                          <div className={`text-[10px] ${signClass(p.funding_since_open)}`}>funding {fmtUsd(p.funding_since_open, { sign: true })}</div>
                        </td>
                        <td className="px-2 py-3"><Levels p={p} /></td>
                        <td className="px-2 py-3"><LiqMeter pct={p.liq_distance_pct} /></td>
                        {manage && <td className="px-2 py-3"><RowActions p={p} panel={panel} setPanel={setPanel} busy={Boolean(busy)} /></td>}
                      </tr>
                      {extra && (
                        <tr><td colSpan={headers.length} className="px-2 pb-3">
                          <div className="rounded-2xl p-3" style={{ background: tint(panel.mode === 'close' ? '--apple-red' : '--apple-blue', 6) }}>{extra}</div>
                        </td></tr>
                      )}
                    </React.Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>

          {/* mobile cards */}
          <ul className="md:hidden space-y-2.5">
            {positions.map((p) => {
              const extra = renderPanel(p);
              return (
                <li key={keyOf(p)} className="rounded-2xl p-3.5 bg-black/[0.03] dark:bg-white/[0.04]">
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="font-semibold text-apple-text">{p.coin}-PERP</span>
                      <SideTag side={p.side} />
                      <span className="text-[10px] text-apple-dim">{p.leverage}×</span>
                    </div>
                    <div className="text-right">
                      <div className={`font-mono tabular-nums font-semibold ${signClass(p.unrealized_pnl)}`}>{fmtUsd(p.unrealized_pnl, { sign: true })}</div>
                      <div className={`font-mono text-[11px] ${signClass(p.roe_pct)}`}>{fmtPctSigned(p.roe_pct, 1)}</div>
                    </div>
                  </div>
                  <dl className="grid grid-cols-2 gap-x-3 gap-y-2 mt-3 text-[11px]">
                    <div><dt className="text-apple-dim">Size</dt><dd><PositionSize p={p} /></dd></div>
                    <div><dt className="text-apple-dim">Entry → Mark</dt><dd className="font-mono text-apple-text">{fmtPx(p.entry)} → {fmtPx(p.mark)}</dd></div>
                    <div><dt className="text-apple-dim">TP / SL</dt><dd><Levels p={p} /></dd></div>
                    <div><dt className="text-apple-dim">Liquidation</dt><dd><LiqMeter pct={p.liq_distance_pct} /></dd></div>
                    <div><dt className="text-apple-dim">Algo</dt><dd className="mt-0.5">{p.algo ? <Pill tone="blue">{p.algo}</Pill> : 'Manual'}</dd></div>
                  </dl>
                  {manage && <div className="mt-3"><RowActions p={p} panel={panel} setPanel={setPanel} busy={Boolean(busy)} /></div>}
                  {extra && <div className="mt-3 rounded-2xl p-3 bg-white/60 dark:bg-white/[0.04]">{extra}</div>}
                </li>
              );
            })}
          </ul>
        </>
      )}
    </Card>
  );
}
