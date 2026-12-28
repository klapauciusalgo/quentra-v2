import React, { useEffect, useRef, useState } from 'react';
import { ArrowUpRight, Check, Copy, FileText, Gauge, LockKeyhole, RefreshCw, ShieldCheck, SlidersHorizontal, Sparkles, X } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { shortAddress } from '../utils/wallet';

export const PRO_CONTACT = { handle: 'i_setyawans', url: 'https://x.com/i_setyawans' };

const FEATURES = [
  { icon: FileText, tone: 'var(--apple-blue)', title: 'Strategy thesis', text: 'Why each algo enters, the market it waits for and who it suits' },
  { icon: SlidersHorizontal, tone: 'var(--apple-orange)', title: 'Execution parameters', text: 'Entry trigger, regime and momentum filters, exact values' },
  { icon: ShieldCheck, tone: 'var(--apple-red)', title: 'Risk & exit rules', text: 'Stop-loss, breakeven lock, take-profit and exit floor' },
  { icon: Gauge, tone: 'var(--apple-green)', title: 'Leverage calculator', text: 'Liquidation buffer and compounding per algo' },
];

function Step({ n, title, children, done }) {
  return (
    <li className="flex gap-3">
      <span className={`w-6 h-6 shrink-0 rounded-full grid place-items-center text-[11px] font-bold ${done ? 'bg-apple-green text-white' : 'bg-black/[0.06] dark:bg-white/[0.08] text-apple-text'}`}
        aria-hidden="true">
        {done ? <Check className="w-3.5 h-3.5" strokeWidth={3} /> : n}
      </span>
      <div className="min-w-0 flex-1 pb-1">
        <div className="text-[13px] font-semibold text-apple-text">{title}</div>
        <div className="mt-1.5">{children}</div>
      </div>
    </li>
  );
}

/**
 * "Upgrade to Pro" explainer. There is no in-app payment yet: the user sends
 * their wallet address (or account email) to the operator on X, who sets the wallet's plan
 * (backend/manage_plans.py). Pro then applies on the next request.
 */
export default function UpgradeModal() {
  const { isUpgradeOpen, closeUpgrade, user, isPro, refreshSession } = useAuth();
  const [copied, setCopied] = useState(false);
  const [checking, setChecking] = useState(false);
  const [status, setStatus] = useState(null); // null | 'still-regular' | 'error'
  const dialogRef = useRef(null);
  const address = user?.address || '';
  // What the operator needs to find the account (backend/manage_plans.py takes either).
  const account = address || user?.email || '';
  const noun = address || !user ? 'wallet' : 'account';
  const short = address ? shortAddress(address) : account;

  useEffect(() => {
    if (!isUpgradeOpen) return undefined;
    setCopied(false); setStatus(null); setChecking(false);
    const t = setTimeout(() => dialogRef.current?.focus(), 30);
    const onKey = (e) => { if (e.key === 'Escape') closeUpgrade(); };
    window.addEventListener('keydown', onKey);
    return () => { clearTimeout(t); window.removeEventListener('keydown', onKey); };
  }, [isUpgradeOpen, closeUpgrade]);

  if (!isUpgradeOpen) return null;

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(account);
    } catch {
      const el = document.createElement('textarea');
      el.value = account; document.body.appendChild(el); el.select();
      try { document.execCommand('copy'); } finally { el.remove(); }
    }
    setCopied(true);
    setTimeout(() => setCopied(false), 2200);
  };

  const check = async () => {
    setChecking(true); setStatus(null);
    try {
      const me = await refreshSession();
      setStatus(me?.plan === 'pro' ? null : 'still-regular');
    } catch {
      setStatus('error');
    } finally {
      setChecking(false);
    }
  };

  return (
    <div className="fixed inset-0 z-[60] bg-black/40 dark:bg-black/75 backdrop-blur-[2px] flex items-end sm:items-center justify-center sm:p-6"
      onClick={(e) => { if (e.target === e.currentTarget) closeUpgrade(); }}>
      <div ref={dialogRef} tabIndex={-1} role="dialog" aria-modal="true" aria-labelledby="upgrade-title"
        className="relative w-full sm:max-w-[460px] max-h-[92vh] overflow-y-auto bg-white dark:bg-[#0C0D12] border border-black/10 dark:border-white/[0.12] rounded-t-3xl sm:rounded-3xl shadow-2xl text-apple-text animate-in slide-in-from-bottom-4 sm:zoom-in-95 duration-200 focus:outline-none"
        onClick={(e) => e.stopPropagation()}>
        {/* header */}
        <div className="relative overflow-hidden px-5 sm:px-6 pt-5 sm:pt-6 pb-4">
          <div className="pointer-events-none absolute -top-24 -right-16 w-72 h-72 rounded-full"
            style={{ background: 'radial-gradient(closest-side, rgba(245,196,81,0.28), transparent)' }} aria-hidden="true" />
          <div className="relative flex items-start justify-between gap-3">
            <div className="flex items-center gap-3">
              <span className="w-10 h-10 rounded-xl grid place-items-center border border-[#E08A1E]/35 text-[#C77100] dark:text-[#FFC966]"
                style={{ background: 'linear-gradient(135deg, rgba(255,233,168,0.9), rgba(245,196,81,0.55))' }} aria-hidden="true">
                <Sparkles className="w-5 h-5" />
              </span>
              <div>
                <h2 id="upgrade-title" className="text-[18px] font-semibold tracking-tight">Quentra Pro</h2>
                <p className="text-[12px] text-apple-muted mt-0.5">See exactly how every algo trades.</p>
              </div>
            </div>
            <button type="button" onClick={closeUpgrade} aria-label="Close"
              className="w-8 h-8 -mr-1 rounded-full grid place-items-center text-apple-muted hover:text-apple-text bg-black/[0.04] dark:bg-white/[0.06] hover:bg-black/[0.08] dark:hover:bg-white/[0.1] transition-colors cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue">
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        <div className="px-5 sm:px-6 pb-5 sm:pb-6 space-y-5">
          {isPro ? (
            <div role="status" className="rounded-2xl p-4 bg-apple-green/10 border border-apple-green/25 flex gap-3 items-start">
              <span className="w-7 h-7 rounded-full bg-apple-green text-white grid place-items-center shrink-0"><Check className="w-4 h-4" strokeWidth={3} /></span>
              <div>
                <div className="text-[13px] font-semibold">Pro is active on this {noun}</div>
                <p className="text-[12px] text-apple-muted mt-0.5">Strategy logic, execution parameters and the leverage calculator are unlocked.</p>
                <button type="button" onClick={closeUpgrade}
                  className="mt-3 min-h-[36px] px-4 rounded-xl text-[12px] font-semibold text-white bg-apple-green hover:brightness-105 cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-green">
                  Start exploring
                </button>
              </div>
            </div>
          ) : (
            <>
              {/* what Pro unlocks */}
              <div>
                <div className="text-[10px] font-semibold uppercase tracking-[0.08em] text-apple-dim mb-2">Pro unlocks</div>
                <ul className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                  {FEATURES.map(({ icon: Icon, tone, title, text }) => (
                    <li key={title} className="flex gap-2.5 rounded-2xl p-3 bg-black/[0.025] dark:bg-white/[0.035] border border-black/[0.05] dark:border-white/[0.07]">
                      <Icon className="w-4 h-4 shrink-0 mt-0.5" style={{ color: tone }} aria-hidden="true" />
                      <div className="min-w-0">
                        <div className="text-[12.5px] font-semibold">{title}</div>
                        <div className="text-[11px] text-apple-muted leading-snug mt-0.5">{text}</div>
                      </div>
                    </li>
                  ))}
                </ul>
              </div>

              {/* how to get it */}
              <div>
                <div className="text-[10px] font-semibold uppercase tracking-[0.08em] text-apple-dim mb-3">How to get Pro</div>
                <ol className="space-y-4">
                  <Step n={1} title={address || !user ? 'Copy your wallet address' : 'Copy your account email'} done={copied}>
                    <div className="flex items-center gap-2 rounded-xl pl-3 pr-1.5 py-1.5 bg-black/[0.035] dark:bg-white/[0.05] border border-black/[0.06] dark:border-white/[0.08]">
                      <span className="flex-1 min-w-0 font-mono text-[12px] text-apple-text truncate" title={account}>
                        <span className="sm:hidden">{short}</span>
                        <span className="hidden sm:inline">{account}</span>
                      </span>
                      <button type="button" onClick={copy} disabled={!account}
                        className="shrink-0 inline-flex items-center gap-1.5 min-h-[32px] px-3 rounded-lg text-[12px] font-semibold text-apple-text bg-white dark:bg-white/[0.08] border border-black/[0.08] dark:border-white/[0.1] hover:bg-black/[0.03] dark:hover:bg-white/[0.12] transition-colors cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue disabled:opacity-50">
                        {copied ? <Check className="w-3.5 h-3.5 text-apple-green" /> : <Copy className="w-3.5 h-3.5" />}
                        {copied ? 'Copied' : 'Copy'}
                      </button>
                    </div>
                  </Step>
                  <Step n={2} title={<>Send it to <span className="text-apple-blue">@{PRO_CONTACT.handle}</span> on X</>}>
                    <a href={PRO_CONTACT.url} target="_blank" rel="noopener noreferrer"
                      className="inline-flex items-center gap-2 min-h-[40px] px-4 rounded-xl text-[13px] font-semibold text-white bg-black dark:bg-white dark:text-black hover:opacity-90 transition-opacity focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue focus-visible:ring-offset-2">
                      <svg viewBox="0 0 24 24" className="w-3.5 h-3.5" fill="currentColor" aria-hidden="true">
                        <path d="M18.244 2.25h3.308l-7.227 8.26 8.502 11.24H16.17l-5.214-6.817L4.99 21.75H1.68l7.73-8.835L1.254 2.25H8.08l4.713 6.231zm-1.161 17.52h1.833L7.084 4.126H5.117z" />
                      </svg>
                      Message @{PRO_CONTACT.handle}
                      <ArrowUpRight className="w-3.5 h-3.5 opacity-70" aria-hidden="true" />
                    </a>
                    <p className="text-[11px] text-apple-muted mt-1.5">Include it so Pro can be switched on for the right {noun}.</p>
                  </Step>
                  <Step n={3} title={`Pro switches on for this ${noun}`}>
                    <p className="text-[11px] text-apple-muted leading-snug">No new sign-in needed. Once you get a reply, check your status:</p>
                    <button type="button" onClick={check} disabled={checking}
                      className="mt-2 inline-flex items-center gap-1.5 min-h-[36px] px-3.5 rounded-xl text-[12px] font-semibold text-apple-blue bg-apple-blue/10 hover:bg-apple-blue/15 transition-colors cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue disabled:opacity-60">
                      <RefreshCw className={`w-3.5 h-3.5 ${checking ? 'animate-spin' : ''}`} aria-hidden="true" />
                      {checking ? 'Checking…' : 'Check my status'}
                    </button>
                    {status === 'still-regular' && (
                      <p role="status" className="text-[11px] text-apple-muted mt-1.5">Still on Regular. Pro has not been switched on for this {noun} yet.</p>
                    )}
                    {status === 'error' && (
                      <p role="alert" className="text-[11px] text-apple-red mt-1.5">Could not check right now. Try again in a moment.</p>
                    )}
                  </Step>
                </ol>
              </div>

              <div className="flex items-center gap-2 pt-4 border-t border-black/[0.06] dark:border-white/[0.08] text-[11px] text-apple-dim">
                <LockKeyhole className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
                <span>Your plan: <b className="text-apple-text font-semibold">Regular</b>{account ? <> · {short}</> : null} · In-app payment is coming soon.</span>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
