import React, { useEffect, useMemo, useRef, useState } from 'react';
import { useAuth } from '../context/AuthContext';
import {
  discoveredWallets, onWalletsChanged, preferredWallet, startWalletDiscovery, walletErrorMessage, walletOptions,
} from '../utils/wallet';
import { playRetroSound } from '../utils/formatters';
import { isStandalone } from '../utils/pwa';
import LinkCodeForm from './notifications/LinkCodeForm';
import EmailSignIn from './EmailSignIn';
import { AlertCircle, ArrowUpRight, ChevronRight, ShieldCheck, X } from 'lucide-react';

const isMobile = () => typeof navigator !== 'undefined' && /Android|iPhone|iPad|iPod/i.test(navigator.userAgent || '');

function WalletIcon({ wallet, size = 32 }) {
  const style = { width: size, height: size };
  if (wallet.icon) {
    return <img src={wallet.icon} alt="" style={style} className="rounded-[10px] shrink-0 object-contain ring-1 ring-inset ring-black/5 dark:ring-white/10" draggable="false" />;
  }
  return (
    <span aria-hidden="true" style={{ ...style, background: wallet.color }}
      className="rounded-[10px] shrink-0 grid place-items-center text-white font-bold text-[13px] ring-1 ring-inset ring-black/10 dark:ring-white/20">
      {wallet.name.charAt(0)}
    </span>
  );
}

const rowBase = 'group w-full flex items-center gap-3 px-3 min-h-[56px] rounded-2xl border text-left transition-all duration-150 '
  + 'border-black/[0.06] dark:border-white/[0.08] bg-black/[0.015] dark:bg-white/[0.025] '
  + 'focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue focus-visible:ring-offset-1 focus-visible:ring-offset-transparent';
const rowHover = 'hover:bg-black/[0.04] dark:hover:bg-white/[0.06] hover:border-black/[0.12] dark:hover:border-white/[0.16] active:scale-[0.99] cursor-pointer';

function SectionLabel({ children }) {
  return <div className="px-1 pb-1.5 text-[10px] font-semibold uppercase tracking-[0.08em] text-apple-dim">{children}</div>;
}

function Divider({ children }) {
  return (
    <div className="mt-5 flex items-center gap-3 text-[11px] text-apple-dim" role="separator">
      <span className="h-px flex-1 bg-black/[0.08] dark:bg-white/[0.1]" />{children}<span className="h-px flex-1 bg-black/[0.08] dark:bg-white/[0.1]" />
    </div>
  );
}

/** Heading per situation: signed out, signed in by email without / with a wallet, wallet adding an email. */
const TITLES = {
  signin: ['Sign in to Quentra', 'New here? The same steps create your account.'],
  connect: ['Connect your wallet', null],
  wallet: ['Sign in with your wallet', 'Your email session is view-only. The wallet unlocks trading.'],
  add: ['Add email sign-in', 'View your account on any device. Trading still needs your wallet.'],
};

/**
 * Sign-in for the trading terminal: an emailed code (view-only account) or a wallet
 * (EIP-4361 "Sign-In with Ethereum"). Also connects one to the other.
 * The user picks a wallet (installed wallets are discovered with EIP-6963), then
 * signs a plain-text message: no transaction, no gas, no token approval.
 */
export default function AuthModal({ onSuccess }) {
  const { isAuthModalOpen, closeAuthModal, authRedirectTarget, signIn, linkCode, user, isEmail, emailSignIn } = useAuth();
  const [pending, setPending] = useState(null); // wallet row being signed with
  const [error, setError] = useState('');
  const [codeSentTo, setCodeSentTo] = useState(null); // the email step is waiting for a code
  const [, setTick] = useState(0);
  const listRef = useRef(null);
  const dialogRef = useRef(null);
  const attempt = useRef(0);
  const host = typeof window !== 'undefined' ? window.location.host : '';
  const mobile = useMemo(isMobile, []);

  // Discover installed wallets while the dialog is open (they may announce late).
  useEffect(() => {
    if (!isAuthModalOpen) return undefined;
    setPending(null);
    setError('');
    startWalletDiscovery();
    const off = onWalletsChanged(() => setTick((t) => t + 1));
    const focus = setTimeout(() => dialogRef.current?.focus(), 30);
    return () => { off(); clearTimeout(focus); };
  }, [isAuthModalOpen]);

  useEffect(() => {
    if (!isAuthModalOpen) return undefined;
    const onKey = (event) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        if (pending) { setPending(null); return; }
        playRetroSound('blip');
        closeAuthModal();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [isAuthModalOpen, closeAuthModal, pending]);

  if (!isAuthModalOpen) return null;

  const { detected, more } = walletOptions({
    announced: discoveredWallets(),
    legacy: typeof window !== 'undefined' ? window.ethereum || null : null,
    preferred: preferredWallet(),
    mobile,
    url: typeof window !== 'undefined' ? window.location.href : '',
  });

  // Phones rarely have a wallet in the browser: offer the code from the computer first.
  const mode = isEmail ? (user.address ? 'wallet' : 'connect') : user?.provider === 'wallet' && user.scope === 'full' ? 'add' : 'signin';
  const codeSignIn = mode === 'signin' && !codeSentTo && (Boolean(linkCode) || ((mobile || isStandalone()) && !detected.length));
  const showEmail = !pending && !linkCode && emailSignIn && (mode === 'signin' || mode === 'add');
  const showWallets = mode !== 'add' && !codeSentTo;
  const [title, subtitle] = codeSentTo ? ['Check your email', 'We sent you a 6-digit code.'] : TITLES[mode];

  const close = () => {
    playRetroSound('blip');
    closeAuthModal();
  };

  const choose = async (wallet) => {
    playRetroSound('select');
    const id = ++attempt.current;
    setError('');
    setPending(wallet);
    try {
      await signIn(wallet.id, mode === 'connect' ? user.email : null);
      if (id !== attempt.current) return;
      if (mode === 'signin') onSuccess?.(authRedirectTarget); // else: already inside, stay on this page
    } catch (err) {
      if (id !== attempt.current) return; // the user already moved on
      setPending(null);
      const msg = err?.status ? err.message : walletErrorMessage(err);
      setError(msg || `Sign-in was cancelled in ${wallet.name}.`);
    }
  };

  // Up/down arrows move between wallet rows.
  const onListKey = (event) => {
    if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
    const rows = [...(listRef.current?.querySelectorAll('[data-wallet-row]') || [])];
    const i = rows.indexOf(document.activeElement);
    if (i < 0) { event.preventDefault(); rows[0]?.focus(); return; }
    event.preventDefault();
    rows[(i + (event.key === 'ArrowDown' ? 1 : rows.length - 1)) % rows.length]?.focus();
  };

  return (
    <div
      className="fixed inset-0 z-50 bg-black/40 dark:bg-black/75 backdrop-blur-[2px] flex items-end sm:items-center justify-center sm:p-6 overflow-y-auto"
      onClick={(event) => { if (event.target === event.currentTarget) close(); }}
    >
      <div
        ref={dialogRef}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-labelledby="auth-title"
        aria-describedby="auth-desc"
        className="relative w-full sm:max-w-[420px] bg-white dark:bg-[#0C0D12] border border-black/10 dark:border-white/[0.12] rounded-t-3xl sm:rounded-3xl shadow-2xl p-5 sm:p-6 text-apple-text animate-in slide-in-from-bottom-4 sm:zoom-in-95 duration-200 max-h-[92vh] overflow-y-auto focus:outline-none"
        onClick={(event) => event.stopPropagation()}
        onKeyDown={pending ? undefined : onListKey}
      >
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <span className="w-8 h-8 shrink-0 rounded-xl bg-gradient-to-b from-black/[0.06] to-black/[0.01] dark:from-white/[0.12] dark:to-white/[0.02] border border-black/10 dark:border-white/15 grid place-items-center shadow-sm" aria-hidden="true">
              <span className="w-3.5 h-3.5 rounded-sm bg-apple-blue grid place-items-center text-[9px] font-bold text-white">Q</span>
            </span>
            <div>
              <h2 id="auth-title" className="text-[17px] font-semibold tracking-tight text-apple-text leading-tight">
                {pending ? `Confirm in ${pending.name}` : title}
              </h2>
              <p id="auth-desc" className="text-[12px] text-apple-muted mt-0.5">
                {pending ? 'Waiting for your signature…' : mode === 'connect' ? <>It will be connected to <b className="text-apple-text break-all">{user.email}</b>.</> : subtitle}
              </p>
            </div>
          </div>
          <button type="button" onClick={close} aria-label="Close sign-in dialog"
            className="w-8 h-8 -mr-1 rounded-full shrink-0 grid place-items-center text-apple-muted hover:text-apple-text bg-black/[0.04] dark:bg-white/[0.06] hover:bg-black/[0.08] dark:hover:bg-white/[0.1] transition-colors cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue">
            <X className="w-4 h-4" />
          </button>
        </div>

        {showEmail && (
          <div className="mt-5"><EmailSignIn mode={mode} onSent={setCodeSentTo} onDone={() => { if (mode === 'signin') onSuccess?.(authRedirectTarget); }} /></div>
        )}
        {showEmail && showWallets && <Divider>{codeSignIn ? 'or use your computer or wallet' : 'or use your wallet'}</Divider>}

        {!pending && codeSignIn && (
          <div className="mt-5"><LinkCodeForm initialCode={linkCode || ''} onLinked={() => onSuccess?.(authRedirectTarget)} /></div>
        )}

        {pending ? (
          <div className="mt-6 flex flex-col items-center text-center" role="status" aria-live="polite">
            <div className="relative w-[76px] h-[76px] grid place-items-center">
              <span className="absolute inset-0 rounded-full border-[3px] border-apple-blue/20 border-t-apple-blue animate-spin" aria-hidden="true" />
              <WalletIcon wallet={pending} size={44} />
            </div>
            <p className="mt-4 text-[13px] text-apple-text font-medium">Open {pending.name} and sign the message</p>
            <p className="mt-1 text-[12px] text-apple-muted max-w-[300px] leading-snug">
              It only proves you own this wallet. Free, no transaction, no token approval.
            </p>
            <div className="mt-3 inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-[11px] bg-apple-green/10 text-apple-green">
              <ShieldCheck className="w-3.5 h-3.5" aria-hidden="true" />
              Request from <span className="font-mono font-semibold">{host}</span>
            </div>
            <button type="button" onClick={() => { attempt.current += 1; setPending(null); }}
              className="mt-5 min-h-[40px] px-4 rounded-xl text-[12px] font-semibold text-apple-muted hover:text-apple-text bg-black/[0.04] dark:bg-white/[0.06] hover:bg-black/[0.08] dark:hover:bg-white/[0.1] transition-colors cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue">
              Use another wallet
            </button>
          </div>
        ) : showWallets && (
          <div ref={listRef} className="mt-5 space-y-4">
            {detected.length > 0 ? (
              <div>
                <SectionLabel>Installed</SectionLabel>
                <ul className="space-y-2" aria-label="Installed wallets">
                  {detected.map((w) => (
                    <li key={w.id}>
                      <button type="button" data-wallet-row onClick={() => choose(w)} className={`${rowBase} ${rowHover}`}>
                        <WalletIcon wallet={w} />
                        <span className="flex-1 min-w-0">
                          <span className="block text-[14px] font-semibold text-apple-text truncate">{w.name}</span>
                          <span className="flex items-center gap-1.5 text-[11px] text-apple-dim">
                            <span className="w-1.5 h-1.5 rounded-full bg-apple-green" aria-hidden="true" />
                            {w.lastUsed ? 'Last used' : 'Detected'}
                          </span>
                        </span>
                        {w.lastUsed && (
                          <span className="hidden sm:inline px-2 py-0.5 rounded-full text-[10px] font-semibold bg-apple-blue/10 text-apple-blue">Recent</span>
                        )}
                        <ChevronRight className="w-4 h-4 text-apple-dim group-hover:text-apple-text group-hover:translate-x-0.5 transition-all" aria-hidden="true" />
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            ) : (
              <div className="rounded-2xl px-3.5 py-3 bg-amber-500/[0.08] border border-amber-500/25">
                <p className="text-[12px] font-semibold text-apple-text">No wallet found in this browser</p>
                <p className="text-[11px] text-apple-muted mt-0.5 leading-snug">
                  {mobile
                    ? `To trade from this phone, open Quentra inside your wallet app.${emailSignIn ? ' To view and get notifications, use your email or a code.' : ' Notifications need the code above.'}`
                    : 'Install a wallet extension below, then reload this page.'}
                </p>
              </div>
            )}

            {more.length > 0 && (
              <div>
                <SectionLabel>{detected.length ? 'Other wallets' : mobile ? 'Wallet apps' : 'Get a wallet'}</SectionLabel>
                <ul className="space-y-2" aria-label="Other wallets">
                  {more.map((w) => (
                    <li key={w.id}>
                      <a href={w.href} target="_blank" rel="noopener noreferrer" data-wallet-row
                        className={`${rowBase} ${rowHover} opacity-90 hover:opacity-100`}
                        aria-label={`${w.action === 'open' ? 'Open Quentra in' : 'Install'} ${w.name} (opens in a new tab)`}>
                        <WalletIcon wallet={w} />
                        <span className="flex-1 min-w-0 text-[14px] font-medium text-apple-text truncate">{w.name}</span>
                        <span className="inline-flex items-center gap-0.5 px-2.5 py-1 rounded-full text-[11px] font-semibold text-apple-blue bg-apple-blue/10 group-hover:bg-apple-blue/15 transition-colors">
                          {w.action === 'open' ? 'Open' : 'Install'} <ArrowUpRight className="w-3 h-3" aria-hidden="true" />
                        </span>
                      </a>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

        {error && !pending && (
          <div role="alert" className="mt-4 p-3 rounded-2xl flex items-start gap-2.5 text-[12px] text-apple-red bg-apple-red/10 border border-apple-red/25">
            <AlertCircle className="w-4 h-4 shrink-0 mt-px" aria-hidden="true" />
            <p className="leading-snug">{error}</p>
          </div>
        )}

        <div className="mt-5 pt-4 border-t border-black/[0.06] dark:border-white/[0.08] flex gap-2.5 text-[11px] text-apple-muted leading-snug">
          <ShieldCheck className="w-4 h-4 shrink-0 text-apple-green mt-px" aria-hidden="true" />
          <p>
            {codeSentTo || mode === 'add'
              ? <>Enter the code only on <span className="font-mono text-apple-text">{host}</span>. Never share it: Quentra will not ask for it by chat or phone.</>
              : <>Signing in is free and never moves funds. Quentra will never ask for your seed phrase or private key.
                Only sign requests from <span className="font-mono text-apple-text">{host}</span>.</>}
          </p>
        </div>
      </div>
    </div>
  );
}
