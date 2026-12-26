import React, { useCallback, useEffect, useState } from 'react';
import { fetchExecution, saveExecutionSettings, saveAlgo, closeAllPositions, fetchAvailableEquity } from '../../utils/walletApi';
import { AlertTriangle, Check, ChevronDown, Clock, Info, RefreshCw, X } from 'lucide-react';
import { algosForCoin, algoStatus, algoReadiness, automationAlert, coinConflict, logTone, missedRunningTrade, validateAlgoEdit, isPctAlgo, otherPctCommitted, budgetLabel } from '../../utils/execution';
import { formatTradeTimeWib } from '../../utils/chartTime';
import { fmtUsd } from '../../utils/portfolio';
import { Card, Pill, SideTag, Toggle, Segmented, tint, timeAgo } from './ui';
import { ExperimentalChip } from '../ExperimentalBadge';

const LEVERAGES = [1, 2, 3, 5, 10];
const SLIPPAGES = [{ value: 50, label: '0.5%' }, { value: 100, label: '1%' }, { value: 200, label: '2%' }];

/** Card-level warning: armed algos that cannot place orders, with the signals they missed. */
function AutomationAlert({ alert, onEnable, busy }) {
  const v = '--apple-orange';
  const shown = alert.missed.slice(0, 3);
  return (
    <div role="alert" className="rounded-2xl p-3 mb-3 border" style={{ background: tint(v, 10), borderColor: tint(v, 28) }}>
      <div className="flex gap-2.5">
        <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" style={{ color: `var(${v})` }} aria-hidden="true" />
        <div className="min-w-0 flex-1">
          <p className="text-[13px] font-semibold text-apple-text leading-snug">{alert.title}</p>
          <p className="text-[11px] text-apple-muted mt-0.5">{alert.body}</p>
          {shown.length > 0 && (
            <ul className="mt-2 space-y-1">
              {shown.map((m) => (
                <li key={m.id} className="flex gap-2 text-[11px] leading-snug">
                  <span className="w-1.5 h-1.5 rounded-full mt-1.5 shrink-0" style={{ background: `var(${v})` }} aria-hidden="true" />
                  <span className="flex-1 min-w-0 text-apple-text">{m.coin && <b className="font-semibold">{m.coin} · </b>}{m.detail.replace(/: automated trading is off.*$/, '')}</span>
                  <span className="text-apple-dim whitespace-nowrap">{timeAgo(Date.now() - m.created_at * 1000)}</span>
                </li>
              ))}
              {alert.missed.length > shown.length && (
                <li className="text-[11px] text-apple-dim pl-3.5">+{alert.missed.length - shown.length} more in the execution log</li>
              )}
            </ul>
          )}
          {alert.action === 'enable' && (
            <button type="button" onClick={onEnable} disabled={busy}
              className="mt-2.5 rounded-full px-3.5 min-h-[32px] text-[12px] font-semibold text-white cursor-pointer disabled:opacity-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue"
              style={{ background: 'var(--apple-blue)' }}>
              {busy ? 'Turning on…' : 'Turn on automated trading'}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

const CHECK_TONE = { ok: '--apple-green', fail: '--apple-red', wait: '--apple-orange' };

/** Why an enabled algo will or will not place its next order. */
function ReadinessChecklist({ readiness }) {
  return (
    <ul className="mt-2 rounded-2xl p-2.5 space-y-1.5" style={{ background: tint('--apple-muted', 7) }} aria-label="Readiness checklist">
      {readiness.checks.map((c) => {
        const kind = c.ok ? 'ok' : c.wait ? 'wait' : 'fail';
        const Icon = c.ok ? Check : c.wait ? Clock : X;
        return (
          <li key={c.id} className="flex gap-2 text-[11px] leading-snug">
            <span className="w-4 h-4 rounded-full grid place-items-center shrink-0" style={{ background: tint(CHECK_TONE[kind], 16) }}>
              <Icon className="w-2.5 h-2.5" strokeWidth={3} style={{ color: `var(${CHECK_TONE[kind]})` }} aria-hidden="true" />
            </span>
            <span className="min-w-0">
              <span className={c.ok ? 'text-apple-muted' : 'text-apple-text font-medium'}>{c.label}</span>
              <span className="sr-only">{c.ok ? ' (passed)' : c.wait ? ' (waiting)' : ' (failed)'}</span>
              {!c.ok && c.hint && <span className="block text-apple-dim">{c.hint}</span>}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

/** Status pill for a row, made from the readiness state. */
function rowStatus(a, tradingOn, readiness) {
  if (a.position || readiness.state === 'off' || readiness.state === 'ready') return algoStatus(a, tradingOn);
  if (readiness.blocker?.id === 'trading') return { label: 'Armed · trading off', tone: 'orange' };
  if (readiness.state === 'waiting') return { label: `Waiting · ${a.coin} slot busy`, tone: 'orange' };
  return { label: 'Not ready', tone: 'red' };
}

const PCT_PRESETS = [10, 25, 50, 100];

function AlgoEditor({ algo, algos, maxLeverage, minPosition, onSave, onCancel, busy }) {
  const [mode, setMode] = useState(isPctAlgo(algo) ? 'pct' : 'usd');
  const [alloc, setAlloc] = useState(algo.alloc_usd || minPosition);
  const [pct, setPct] = useState(isPctAlgo(algo) ? algo.alloc_pct : 25);
  const [lev, setLev] = useState(algo.leverage || 1);
  const [equity, setEquity] = useState({ state: 'idle', value: null });

  const loadEquity = useCallback(() => {
    setEquity((e) => ({ ...e, state: 'loading' }));
    fetchAvailableEquity()
      .then((d) => setEquity({ state: 'ok', value: Number(d.available_equity) }))
      .catch((e) => setEquity({ state: 'error', value: null, message: e.message }));
  }, []);
  useEffect(() => { if (mode === 'pct' && equity.state === 'idle') loadEquity(); }, [mode, equity.state, loadEquity]);

  const pctNum = Number(pct);
  const edit = mode === 'pct'
    ? { alloc_mode: 'pct', alloc_pct: pctNum, leverage: lev }
    : { alloc_usd: Number(alloc), leverage: lev };
  const err = validateAlgoEdit(edit, maxLeverage, minPosition, mode === 'pct' && equity.state === 'ok' ? equity.value : null);
  const margin = mode === 'pct'
    ? (equity.state === 'ok' ? (equity.value * (pctNum || 0)) / 100 : null)
    : Number(alloc || 0);
  const shared = mode === 'pct' ? otherPctCommitted(algos, algo) : 0;

  return (
    <div className="mt-2.5 rounded-2xl p-3 space-y-3" style={{ background: tint('--apple-blue', 6) }}>
      <div>
        <span className="text-[11px] text-apple-muted">Budget per trade</span>
        <div className="mt-1">
          <Segmented size="sm" label="Budget type" value={mode} onChange={setMode}
            options={[{ value: 'usd', label: 'Fixed USDC' }, { value: 'pct', label: '% of equity' }]} />
        </div>
      </div>

      {mode === 'usd' ? (
        <label className="block">
          <span className="text-[11px] text-apple-muted">Margin per trade (USDC)</span>
          <div className="mt-1 flex items-center rounded-xl bg-white dark:bg-white/10 px-3 focus-within:ring-2 focus-within:ring-apple-blue">
            <span className="text-apple-dim text-sm">$</span>
            <input type="number" inputMode="decimal" min={10} step={10} value={alloc} onChange={(e) => setAlloc(e.target.value)}
              className="w-full bg-transparent py-2 pl-1 text-sm font-mono text-apple-text outline-none" aria-label="Budget in USDC" />
          </div>
        </label>
      ) : (
        <div className="space-y-2">
          <label className="block">
            <span className="text-[11px] text-apple-muted">Share of available equity per trade</span>
            <div className="mt-1 flex items-center gap-2">
              <div className="flex w-28 items-center rounded-xl bg-white dark:bg-white/10 px-3 focus-within:ring-2 focus-within:ring-apple-blue">
                <input type="number" inputMode="decimal" min={1} max={100} step={1} value={pct} onChange={(e) => setPct(e.target.value)}
                  className="w-full bg-transparent py-2 text-sm font-mono text-apple-text outline-none" aria-label="Percent of available equity" />
                <span className="text-apple-dim text-sm">%</span>
              </div>
              <div className="flex flex-wrap gap-1" role="group" aria-label="Quick percent">
                {PCT_PRESETS.map((v) => (
                  <button key={v} type="button" onClick={() => setPct(v)} aria-pressed={pctNum === v}
                    className={`rounded-full px-2.5 min-h-[28px] text-[11px] font-semibold font-mono cursor-pointer transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue ${
                      pctNum === v ? 'bg-apple-blue text-white' : 'bg-white/70 dark:bg-white/10 text-apple-muted hover:text-apple-text'}`}>
                    {v}%
                  </button>
                ))}
              </div>
            </div>
          </label>
          <input type="range" min={1} max={100} step={1} value={Number.isFinite(pctNum) ? Math.min(100, Math.max(1, pctNum)) : 1}
            onChange={(e) => setPct(Number(e.target.value))} aria-label="Percent of available equity slider"
            className="w-full accent-[var(--apple-blue)] cursor-pointer" />
          <div className="flex items-center justify-between gap-2 rounded-xl bg-white/70 dark:bg-white/[0.06] px-3 py-2 text-[11px]">
            <span className="text-apple-muted">Available equity now</span>
            {equity.state === 'loading' || equity.state === 'idle' ? (
              <span className="h-3 w-16 rounded bg-black/[0.08] dark:bg-white/[0.12] animate-pulse" aria-label="Loading balance" />
            ) : equity.state === 'error' ? (
              <button type="button" onClick={loadEquity} className="font-semibold text-apple-blue cursor-pointer">Couldn&apos;t load · Retry</button>
            ) : (
              <span className="flex items-center gap-2">
                <b className="font-mono text-apple-text">{fmtUsd(equity.value)}</b>
                <button type="button" onClick={loadEquity} className="text-apple-blue cursor-pointer" aria-label="Refresh available equity">
                  <RefreshCw className="w-3 h-3" aria-hidden="true" />
                </button>
              </span>
            )}
          </div>
        </div>
      )}

      <div>
        <span className="text-[11px] text-apple-muted">Leverage</span>
        <div className="mt-1"><Segmented size="sm" label="Leverage" value={lev} onChange={setLev}
          options={LEVERAGES.filter((l) => l <= maxLeverage).map((l) => ({ value: l, label: `${l}×` }))} /></div>
      </div>

      {mode === 'pct' ? (
        <div className="grid grid-cols-2 gap-2">
          <div className="rounded-xl bg-white/70 dark:bg-white/[0.06] px-3 py-2">
            <div className="text-[10px] uppercase tracking-wider text-apple-dim">Margin</div>
            <div className="font-mono text-sm font-semibold text-apple-text">{margin === null ? '—' : fmtUsd(margin, { digits: 0 })}</div>
          </div>
          <div className="rounded-xl bg-white/70 dark:bg-white/[0.06] px-3 py-2">
            <div className="text-[10px] uppercase tracking-wider text-apple-dim">Position size</div>
            <div className="font-mono text-sm font-semibold text-apple-text">{margin === null ? '—' : fmtUsd(margin * lev, { digits: 0 })}</div>
          </div>
        </div>
      ) : null}

      <p className="text-[11px] text-apple-dim">
        {mode === 'pct' ? (
          <>
            Sized at every entry from the equity free at that moment, so it grows and shrinks with your account.
            {shared > 0 ? ` Your other %-sized algos use ${shared}%; each takes its share of what is still free when it enters.` : ''}
            {' '}Minimum {fmtUsd(minPosition, { digits: 0 })} position; below that the entry is skipped and logged.
          </>
        ) : (
          <>
            Position size ≈ <b className="font-mono text-apple-text">{fmtUsd(Number(alloc || 0) * lev, { digits: 0 })}</b> notional per entry.
            Minimum {fmtUsd(minPosition, { digits: 0 })}, so partial take-profits stay above Hyperliquid&apos;s $10 order minimum.
          </>
        )}
        {' '}The exchange stop-loss uses the algo&apos;s own stop percentage.
      </p>
      {err && <p className="text-[11px] text-apple-red">{err}</p>}
      <div className="flex gap-2">
        <button type="button" disabled={Boolean(err) || busy} onClick={() => onSave(edit)}
          className="rounded-full px-4 min-h-[34px] text-[12px] font-semibold text-white disabled:opacity-50 cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue"
          style={{ background: 'var(--apple-blue)' }}>{busy ? 'Saving…' : algo.enabled ? 'Save' : 'Enable algo'}</button>
        <button type="button" onClick={onCancel} className="rounded-full px-4 min-h-[34px] text-[12px] font-semibold text-apple-text cursor-pointer"
          style={{ background: tint('--apple-muted', 12) }}>Cancel</button>
      </div>
    </div>
  );
}

/**
 * Stage 2: which algos may place orders on the connected Hyperliquid account,
 * with budgets, the master switch, the kill switch and the decision log.
 * Reports enabled algos upwards (`onAlgos`) for the allocation card.
 */
export default function LiveAutomationCard({ network, onAlgos, refreshKey = 0 }) {
  const [snap, setSnap] = useState(null);
  const [coin, setCoin] = useState('BTC');
  const [editing, setEditing] = useState(null);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  const [checking, setChecking] = useState(null);

  const apply = useCallback((data) => { setSnap(data); onAlgos?.(data.algos); }, [onAlgos]);
  const load = useCallback(() => fetchExecution().then(apply).catch((e) => setError(e.message)), [apply]);

  useEffect(() => {
    load();
    const id = setInterval(() => { if (document.visibilityState === 'visible') load(); }, 30_000);
    return () => clearInterval(id);
  }, [load]);
  useEffect(() => { if (refreshKey) load(); }, [refreshKey, load]); // after a manual action elsewhere

  const run = async (name, fn) => {
    setBusy(name); setError(null);
    try { apply(await fn()); return true; } catch (e) { setError(e.message); return false; } finally { setBusy(null); }
  };

  if (!snap) {
    return <Card title="Automation"><div className="h-40 rounded-2xl animate-pulse" style={{ background: tint('--apple-muted', 8) }} /></Card>;
  }

  const tradingOn = snap.settings.trading_enabled;
  const rows = algosForCoin(snap.algos, coin);
  const enabledCount = snap.algos.filter((a) => a.enabled).length;
  const netLabel = network === 'mainnet' ? 'Hyperliquid' : 'Hyperliquid testnet';
  const alert = automationAlert(snap);

  const toggleTrading = (on) => {
    if (on && !window.confirm(`Turn on automated trading? Enabled algos will place real orders on ${netLabel} with the budgets you set.`)) return;
    run('trading', () => saveExecutionSettings({ trading_enabled: on }));
  };
  const toggleAlgo = (a, on) => {
    if (on) { setEditing(`${a.strategy_id}:${a.coin}`); return; }
    if (a.position && !window.confirm(`${a.name} has an open position. Disabling stops new orders; the open position keeps its exchange stop-loss and is not closed. Continue?`)) return;
    run(`algo:${a.strategy_id}`, () => saveAlgo({ strategy_id: a.strategy_id, coin: a.coin, enabled: false, alloc_usd: a.alloc_usd, leverage: a.leverage,
      alloc_mode: a.alloc_mode || 'usd', alloc_pct: a.alloc_pct || 0 }));
  };

  return (
    <Card title="Automation" note={`${enabledCount} algo${enabledCount === 1 ? '' : 's'} armed · 1 long + 1 short per coin`}>
      {alert && <AutomationAlert alert={alert} busy={busy === 'trading'} onEnable={() => toggleTrading(true)} />}

      {/* master switch */}
      <div className="flex items-center gap-3 rounded-2xl px-3 py-3 mb-3"
        style={{ background: tint(tradingOn ? '--apple-green' : '--apple-muted', tradingOn ? 10 : 8) }}>
        <div className="min-w-0 flex-1">
          <div className="text-[13px] font-semibold text-apple-text">Automated trading {tradingOn ? 'on' : 'off'}</div>
          <div className="text-[11px] text-apple-muted">
            {!snap.execution_available ? `Execution is not enabled on ${network} yet`
              : !snap.agent_active ? 'Approve the trading agent first'
              : tradingOn ? 'Signals are executed on candle close' : 'No orders are placed while off'}
          </div>
        </div>
        <Toggle checked={tradingOn} label="Automated trading" disabled={busy === 'trading' || (!tradingOn && (!snap.execution_available || !snap.agent_active))}
          onChange={toggleTrading} />
      </div>

      <div className="flex items-center justify-between gap-2 mb-2">
        <Segmented size="sm" label="Coin" value={coin} onChange={(c) => { setCoin(c); setEditing(null); }}
          options={[{ value: 'BTC', label: 'BTC' }, { value: 'ETH', label: 'ETH' }]} />
        <div className="flex items-center gap-1.5 text-[11px] text-apple-muted">
          <span>Max slippage</span>
          <Segmented size="sm" label="Max slippage" value={snap.settings.max_slippage_bps}
            onChange={(v) => run('slip', () => saveExecutionSettings({ max_slippage_bps: v }))} options={SLIPPAGES} />
        </div>
      </div>

      <p className="text-[11px] text-apple-dim mb-1">
        Run one long and one short algo per coin. Hyperliquid holds a single position per coin, so they take turns:
        an entry is skipped while the other algo is still in a trade.
      </p>

      <ul className="max-h-[460px] overflow-y-auto -mx-1 px-1 divide-y divide-black/[0.05] dark:divide-white/[0.06]">
        {rows.map((a) => {
          const id = `${a.strategy_id}:${a.coin}`;
          const readiness = algoReadiness(a, snap);
          const st = rowStatus(a, tradingOn, readiness);
          const open = checking === id;
          const joinsNext = missedRunningTrade(a);
          const clash = !a.enabled && coinConflict(snap.algos, a.coin, a.strategy_id, a.direction);
          return (
            <li key={id} className="py-2.5">
              <div className="flex items-center gap-3">
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-1.5 flex-wrap">
                    <span className="text-[13px] font-semibold text-apple-text">{a.name}</span>
                    <SideTag side={a.direction} />
                    <span className="text-[10px] text-apple-dim">{a.timeframe}</span>
                    {a.experimental && <ExperimentalChip size="xs" />}
                  </div>
                  <div className="flex items-center gap-1.5 mt-1 flex-wrap">
                    {a.enabled ? (
                      <button type="button" onClick={() => setChecking(open ? null : id)} aria-expanded={open}
                        title="Show what this algo needs to place orders"
                        className="inline-flex items-center rounded-full cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue">
                        <Pill tone={st.tone}>
                          <span className="inline-flex items-center gap-0.5">{st.label}
                            <ChevronDown className={`w-3 h-3 transition-transform ${open ? 'rotate-180' : ''}`} aria-hidden="true" />
                          </span>
                        </Pill>
                      </button>
                    ) : <Pill tone={st.tone}>{st.label}</Pill>}
                    {a.enabled && <span className="text-[11px] text-apple-dim font-mono">{budgetLabel(a)}</span>}
                    {a.position?.sl_px && <span className="text-[11px] text-apple-dim font-mono">SL {fmtUsd(a.position.sl_px)}</span>}
                    {clash && <span className="text-[11px] text-apple-dim">{clash.name} runs {a.coin} {a.direction === 'SHORT' ? 'short' : 'long'}</span>}
                  </div>
                </div>
                {a.enabled && (
                  <button type="button" onClick={() => setEditing(editing === id ? null : id)}
                    className="text-[11px] font-semibold text-apple-blue px-2 py-1 rounded-full hover:bg-black/[0.05] dark:hover:bg-white/[0.08] cursor-pointer">Edit</button>
                )}
                <Toggle checked={a.enabled} label={`Allow ${a.name} to trade ${a.coin}`} disabled={Boolean(clash) || busy === `algo:${a.strategy_id}`}
                  onChange={(on) => toggleAlgo(a, on)} />
              </div>
              {joinsNext && (
                <p className="flex gap-1.5 mt-1.5 text-[11px] text-apple-muted leading-snug">
                  <Info className="w-3.5 h-3.5 mt-px shrink-0 text-apple-blue" aria-hidden="true" />
                  <span>
                    {a.name} has been in a {a.direction === 'SHORT' ? 'short' : 'long'} since {formatTradeTimeWib(a.engine_entry_time, a.timeframe, { suffix: true })} that
                    Quentra did not open for you. It joins at the next entry, never mid-trade.
                  </span>
                </p>
              )}
              {open && <ReadinessChecklist readiness={readiness} />}
              {editing === id && (
                <AlgoEditor algo={a} algos={snap.algos} maxLeverage={snap.max_leverage} minPosition={snap.min_position_usd || 100} busy={busy === `algo:${a.strategy_id}`} onCancel={() => setEditing(null)}
                  onSave={async (edit) => {
                    const ok = await run(`algo:${a.strategy_id}`, () => saveAlgo({ strategy_id: a.strategy_id, coin: a.coin, enabled: true,
                      alloc_mode: edit.alloc_mode || 'usd', alloc_usd: edit.alloc_usd || 0, alloc_pct: edit.alloc_pct || 0, leverage: edit.leverage }));
                    if (ok) setEditing(null);
                  }} />
              )}
            </li>
          );
        })}
      </ul>

      {error && <p role="alert" className="text-[12px] text-apple-red mt-2">{error}</p>}

      {/* decision log */}
      <div className="mt-3 pt-3 border-t border-black/[0.06] dark:border-white/[0.08]">
        <div className="text-[11px] font-semibold text-apple-muted mb-2">Execution log</div>
        {snap.log.length === 0 ? (
          <p className="text-[11px] text-apple-dim">Nothing yet. Orders, skips and errors appear here.</p>
        ) : (
          <ol className="space-y-1.5 max-h-48 overflow-y-auto">
            {snap.log.slice(0, 12).map((row) => (
              <li key={row.id} className="flex gap-2 text-[11px] leading-snug">
                <span className="w-1.5 h-1.5 rounded-full mt-1.5 shrink-0" style={{ background: `var(${logTone(row)})` }} aria-hidden="true" />
                <span className={`flex-1 min-w-0 ${row.ok ? 'text-apple-text' : 'text-apple-red'}`}>
                  {row.coin && <b className="font-semibold">{row.coin} · </b>}{row.detail}
                </span>
                <span className="text-apple-dim whitespace-nowrap">{timeAgo(Date.now() - row.created_at * 1000)}</span>
              </li>
            ))}
          </ol>
        )}
      </div>

      <button type="button" disabled={busy === 'kill'}
        onClick={() => {
          if (!window.confirm('Emergency stop: turn automated trading off and close every position Quentra opened, at market. Continue?')) return;
          run('kill', closeAllPositions);
        }}
        className="mt-3 w-full rounded-full min-h-[36px] text-[12px] font-semibold cursor-pointer disabled:opacity-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-red"
        style={{ color: 'var(--apple-red)', background: tint('--apple-red', 10) }}>
        {busy === 'kill' ? 'Closing…' : 'Emergency stop · close all Quentra positions'}
      </button>
    </Card>
  );
}
