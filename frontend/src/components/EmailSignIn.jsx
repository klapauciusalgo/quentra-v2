import React, { useEffect, useRef, useState } from 'react';
import { AlertCircle, ArrowLeft, Loader2, Mail } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { startEmail } from '../utils/walletApi';
import { clockText, digitsOf, loadSent, looksLikeEmail, saveSent } from '../utils/emailCode';

const field = 'w-full h-12 rounded-2xl text-apple-text placeholder:text-apple-dim bg-black/[0.015] dark:bg-white/[0.04] border border-black/10 dark:border-white/[0.14] focus:outline-none focus:ring-2 focus:ring-apple-blue';
const link = 'min-h-[36px] px-2 -mx-2 rounded-lg text-[12px] font-semibold text-apple-blue disabled:text-apple-dim disabled:cursor-default cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue';

/**
 * Email, then the 6-digit code. `mode`: 'signin', or 'add' to add an email to the signed-in wallet.
 * `onSent(email | null)` tells the dialog which step is showing.
 */
export default function EmailSignIn({ mode = 'signin', onSent, onDone }) {
  const { verifyEmail } = useAuth();
  const [sent, setSent] = useState(() => loadSent(mode));
  const [email, setEmail] = useState(sent?.email || '');
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(null); // null | 'send' | 'verify'
  const [error, setError] = useState('');
  const [spent, setSpent] = useState(false); // this code can no longer work
  const [now, setNow] = useState(Date.now());
  const codeRef = useRef(null);
  const emailRef = useRef(null);
  const alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);

  const sentEmail = sent?.email || null;
  useEffect(() => { onSent?.(sentEmail); return () => onSent?.(null); }, [sentEmail]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!sent) return undefined;
    codeRef.current?.focus();
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [sent]);

  const wait = sent ? Math.max(0, Math.ceil((sent.resendAt - now) / 1000)) : 0;

  const send = async (event) => {
    event?.preventDefault();
    if (busy) return;
    if (!looksLikeEmail(email)) { setError('Enter a valid email address.'); emailRef.current?.focus(); return; }
    setBusy('send'); setError('');
    try {
      const res = await startEmail(email.trim());
      if (!alive.current) return;
      const at = Date.now();
      const next = { challenge: res.challenge, email: res.email, mode, expiresAt: at + res.expires_in * 1000, resendAt: at + res.resend_in * 1000 };
      saveSent(next);
      setNow(at); setSent(next); setCode(''); setSpent(false);
    } catch (err) {
      if (alive.current) setError(err.message);
    } finally {
      if (alive.current) setBusy(null);
    }
  };

  const check = async (digits) => {
    if (busy || digits.length !== 6) return;
    setBusy('verify'); setError('');
    try {
      await verifyEmail(sent.challenge, digits, mode === 'add');
      saveSent(null);
      onDone?.();
    } catch (err) {
      if (!alive.current) return;
      setError(err.message);
      setCode('');
      if (err.status === 410) { setSpent(true); saveSent(null); }
      setBusy(null);
      setTimeout(() => codeRef.current?.focus(), 0);
    }
  };

  const onCode = (event) => {
    const digits = digitsOf(event.target.value);
    setCode(digits);
    if (digits) setError('');
    if (digits.length === 6) check(digits);
  };

  const changeEmail = () => {
    saveSent(null);
    setSent(null); setCode(''); setError(''); setSpent(false);
    setTimeout(() => emailRef.current?.focus(), 0);
  };

  const problem = error && (
    <p id="email-error" role="alert" className="mt-2.5 flex items-start gap-1.5 text-[12px] text-apple-red leading-snug">
      <AlertCircle className="w-3.5 h-3.5 mt-px shrink-0" aria-hidden="true" />{error}
    </p>
  );

  if (!sent) {
    return (
      <form onSubmit={send} noValidate>
        <label htmlFor="email-address" className="block px-1 pb-1.5 text-[12px] font-medium text-apple-text">Email</label>
        <div className="relative">
          <Mail className="absolute left-3.5 top-1/2 -translate-y-1/2 w-4 h-4 text-apple-dim pointer-events-none" aria-hidden="true" />
          <input id="email-address" ref={emailRef} type="email" name="email" inputMode="email" autoComplete="email" autoCapitalize="none" autoCorrect="off" spellCheck="false"
            maxLength={254} value={email} onChange={(e) => { setEmail(e.target.value); setError(''); }} placeholder="you@example.com"
            aria-invalid={Boolean(error)} aria-describedby={error ? 'email-error' : undefined} className={`${field} pl-10 pr-3 text-[16px]`} />
        </div>
        {problem}
        <button type="submit" disabled={busy === 'send' || !email.trim()}
          className="mt-3 w-full h-12 rounded-2xl text-[14px] font-semibold text-white bg-apple-blue hover:bg-blue-600 disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer inline-flex items-center justify-center gap-2 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue focus-visible:ring-offset-2 focus-visible:ring-offset-transparent">
          {busy === 'send' && <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />}
          {busy === 'send' ? 'Sending the code…' : 'Continue with email'}
        </button>
      </form>
    );
  }

  return (
    <form onSubmit={(e) => { e.preventDefault(); check(code); }} noValidate>
      <label htmlFor="email-code" className="block text-center text-[12px] text-apple-muted">
        Enter the code sent to<br /><b className="text-[13px] font-semibold text-apple-text break-all">{sent.email}</b>
      </label>
      <div className="relative mt-4">
        <input id="email-code" ref={codeRef} value={code} onChange={onCode} readOnly={busy === 'verify'} disabled={spent} type="text" inputMode="numeric" autoComplete="one-time-code"
          placeholder="••••••" aria-invalid={Boolean(error)} aria-describedby={error ? 'email-error' : 'email-help'}
          className={`${field} !h-16 text-center font-mono text-[28px] font-semibold tracking-[0.35em] pl-[0.35em] ${busy === 'verify' || spent ? 'opacity-50' : ''}`} />
        {busy === 'verify' && <Loader2 className="absolute right-4 top-1/2 -mt-2.5 w-5 h-5 animate-spin text-apple-blue" role="status" aria-label="Checking the code" />}
      </div>
      {problem}
      <p id="email-help" className="mt-3 text-center text-[11px] text-apple-muted leading-snug">It arrives within a minute and works for 10 minutes. Check your spam folder too.</p>
      <div className="mt-3 flex items-center justify-between gap-3">
        <button type="button" onClick={changeEmail} disabled={Boolean(busy)} className={`${link} inline-flex items-center gap-1`}>
          <ArrowLeft className="w-3.5 h-3.5" aria-hidden="true" /> Change email
        </button>
        <button type="button" onClick={() => send()} disabled={Boolean(busy) || wait > 0} className={`${link} tabular-nums`}>
          {busy === 'send' ? 'Sending…' : wait > 0 ? `New code in ${clockText(wait)}` : 'Send a new code'}
        </button>
      </div>
    </form>
  );
}
