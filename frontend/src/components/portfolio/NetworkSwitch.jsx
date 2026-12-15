import React, { useEffect, useRef, useState } from 'react';
import { AlertTriangle, Check, X } from 'lucide-react';
import { NETWORKS, NETWORK_META, agentState, networkSwitchPlan, normalizeNetwork } from '../../utils/network';
import { setWalletNetwork } from '../../utils/walletApi';
import { tint } from './ui';

/**
 * Testnet / Mainnet switch for the signed-in wallet. Mainnet asks for confirmation
 * (real funds). `onSwitched(me)` receives the fresh /api/wallet/me payload.
 */
export default function NetworkSwitch({ network, networks, onSwitched }) {
  const current = normalizeNetwork(network);
  const [confirm, setConfirm] = useState(null); // plan awaiting confirmation
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);

  const go = async (plan) => {
    setBusy(plan.to); setError(null);
    try {
      const me = await setWalletNetwork(plan.to);
      setConfirm(null);
      onSwitched?.(me);
    } catch (err) {
      setError(err.message || 'Could not switch network');
    } finally {
      setBusy(null);
    }
  };

  const pick = (net) => {
    const plan = networkSwitchPlan(current, net, networks);
    if (!plan.changes || busy) return;
    if (plan.needsConfirm) { setError(null); setConfirm(plan); } else go(plan);
  };

  const onKeyDown = (e) => {
    if (!['ArrowLeft', 'ArrowRight'].includes(e.key)) return;
    e.preventDefault();
    pick(NETWORKS[(NETWORKS.indexOf(current) + (e.key === 'ArrowRight' ? 1 : NETWORKS.length - 1)) % NETWORKS.length]);
  };

  return (
    <div className="flex flex-col items-start gap-1">
      <div role="radiogroup" aria-label="Hyperliquid network" onKeyDown={onKeyDown}
        className="inline-flex items-center rounded-full p-0.5 bg-black/[0.05] dark:bg-white/[0.07]">
        {NETWORKS.map((net) => {
          const meta = NETWORK_META[net];
          const on = net === current;
          const agent = agentState(networks, net);
          return (
            <button key={net} type="button" role="radio" aria-checked={on} tabIndex={on ? 0 : -1}
              onClick={() => pick(net)} disabled={Boolean(busy)}
              title={`${meta.label}: ${meta.funds}${agent === 'active' ? ' · trading agent approved' : ''}`}
              className={`relative inline-flex items-center gap-1.5 rounded-full pl-2.5 pr-3 h-7 text-[12px] font-semibold transition-all cursor-pointer disabled:cursor-wait focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue ${
                on ? 'text-apple-text shadow-sm' : 'text-apple-muted hover:text-apple-text'}`}
              style={on ? { background: 'var(--apple-card)' } : undefined}>
              <span className="w-1.5 h-1.5 rounded-full" aria-hidden="true"
                style={{ background: on ? `var(${meta.cssVar})` : tint('--apple-muted', 45) }} />
              {busy === net ? 'Switching…' : meta.label}
              {agent === 'active' && <Check size={11} strokeWidth={3} className="text-apple-green" aria-label="agent approved" />}
            </button>
          );
        })}
      </div>
      {error && !confirm && <span role="alert" className="text-[11px] text-apple-red">{error}</span>}
      {confirm && <ConfirmMainnet plan={confirm} busy={busy === confirm.to} error={error} onCancel={() => setConfirm(null)} onConfirm={() => go(confirm)} />}
    </div>
  );
}

function ConfirmMainnet({ plan, busy, error, onCancel, onConfirm }) {
  const dialogRef = useRef(null);
  const cancelRef = useRef(null);
  useEffect(() => {
    const t = setTimeout(() => cancelRef.current?.focus(), 30);
    const onKey = (e) => { if (e.key === 'Escape' && !busy) onCancel(); };
    window.addEventListener('keydown', onKey);
    return () => { clearTimeout(t); window.removeEventListener('keydown', onKey); };
  }, [busy, onCancel]);

  return (
    <div className="fixed inset-0 z-[60] bg-black/40 dark:bg-black/75 backdrop-blur-[2px] flex items-end sm:items-center justify-center sm:p-6"
      onClick={(e) => { if (e.target === e.currentTarget && !busy) onCancel(); }}>
      <div ref={dialogRef} role="dialog" aria-modal="true" aria-labelledby="mainnet-title" aria-describedby="mainnet-notes"
        className="relative w-full sm:max-w-[440px] bg-white dark:bg-[#0C0D12] border border-black/10 dark:border-white/[0.12] rounded-t-3xl sm:rounded-3xl shadow-2xl text-apple-text animate-in slide-in-from-bottom-4 sm:zoom-in-95 duration-200">
        <div className="px-5 sm:px-6 pt-5 sm:pt-6 pb-2 flex items-start justify-between gap-3">
          <div className="flex items-center gap-3">
            <span className="w-10 h-10 rounded-xl grid place-items-center shrink-0" style={{ background: tint('--apple-orange', 16), color: 'var(--apple-orange)' }} aria-hidden="true">
              <AlertTriangle className="w-5 h-5" />
            </span>
            <div>
              <h2 id="mainnet-title" className="text-[17px] font-semibold tracking-tight">Switch to Hyperliquid mainnet?</h2>
              <p className="text-[12px] text-apple-muted mt-0.5">Production trading with real funds.</p>
            </div>
          </div>
          <button type="button" onClick={onCancel} disabled={busy} aria-label="Close"
            className="w-8 h-8 -mr-1 rounded-full grid place-items-center text-apple-muted hover:text-apple-text bg-black/[0.04] dark:bg-white/[0.06] cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue">
            <X className="w-4 h-4" />
          </button>
        </div>
        <ul id="mainnet-notes" className="px-5 sm:px-6 py-3 space-y-2.5">
          {plan.notes.map((n) => (
            <li key={n} className="flex gap-2.5 text-[13px] leading-snug text-apple-text">
              <span className="mt-[7px] w-1.5 h-1.5 rounded-full shrink-0" style={{ background: 'var(--apple-orange)' }} aria-hidden="true" />
              <span>{n}</span>
            </li>
          ))}
        </ul>
        <p className="mx-5 sm:mx-6 rounded-xl px-3 py-2 text-[11px] text-apple-muted" style={{ background: tint('--apple-muted', 8) }}>
          You can switch back to testnet at any time. Positions on either network stay where they are.
        </p>
        {error && <p role="alert" className="px-5 sm:px-6 pt-3 text-[12px] text-apple-red">{error}</p>}
        <div className="px-5 sm:px-6 pt-4 pb-5 sm:pb-6 flex flex-col-reverse sm:flex-row sm:justify-end gap-2">
          <button ref={cancelRef} type="button" onClick={onCancel} disabled={busy}
            className="rounded-full px-4 min-h-[40px] text-[13px] font-semibold text-apple-text hover:bg-black/[0.06] dark:hover:bg-white/[0.08] cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue"
            style={{ background: tint('--apple-muted', 12) }}>Stay on testnet</button>
          <button type="button" onClick={onConfirm} disabled={busy}
            className="inline-flex items-center justify-center gap-2 rounded-full px-4 min-h-[40px] text-[13px] font-semibold text-white hover:brightness-110 disabled:opacity-70 cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue"
            style={{ background: 'var(--apple-green)' }}>
            {busy && <span className="w-3.5 h-3.5 rounded-full border-2 border-current border-t-transparent animate-spin" aria-hidden="true" />}
            Switch to mainnet
          </button>
        </div>
      </div>
    </div>
  );
}
