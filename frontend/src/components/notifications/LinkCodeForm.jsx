import React, { useState } from 'react';
import { Loader2, Smartphone } from 'lucide-react';
import { useAuth } from '../../context/AuthContext';
import { cleanCode, formatCode, isStandalone, platform } from '../../utils/pwa';

/** Phone side of the link: type the code shown on the computer. */
export default function LinkCodeForm({ initialCode = '', onLinked }) {
  const { redeemLink } = useAuth();
  const [code, setCode] = useState(formatCode(initialCode));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  // Safari and the installed app do not share a sign-in, and only the app gets notifications.
  const installFirst = platform() === 'ios' && !isStandalone();

  const submit = async (event) => {
    event.preventDefault();
    if (cleanCode(code).length !== 8 || busy) return;
    setBusy(true); setError('');
    try {
      await redeemLink(cleanCode(code));
      onLinked?.();
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit} className="rounded-2xl p-3.5 border border-black/[0.06] dark:border-white/[0.08] bg-black/[0.015] dark:bg-white/[0.025]">
      <label htmlFor="link-code" className="flex items-center gap-2 text-[13px] font-semibold text-apple-text">
        <Smartphone className="w-4 h-4 text-apple-blue" aria-hidden="true" /> Link this phone with a code
      </label>
      <p className="mt-1 text-[11px] text-apple-muted leading-snug">
        On your computer, open Quentra, tap the bell, then <b>Notification settings</b> and <b>Link a phone</b>. This phone will be view-only.
      </p>
      {installFirst && (
        <p className="mt-2 rounded-xl px-3 py-2 text-[11px] leading-snug text-apple-text bg-black/[0.04] dark:bg-white/[0.06]">
          <b>For notifications on iPhone:</b> first tap Share, then <b>Add to Home Screen</b>. Open Quentra from your Home Screen and enter the code there, because it works only once.
        </p>
      )}
      <div className="mt-3 flex gap-2">
        <input id="link-code" value={code} onChange={(e) => { setCode(formatCode(e.target.value)); setError(''); }}
          placeholder="ABCD-2345" autoComplete="one-time-code" autoCapitalize="characters" autoCorrect="off" spellCheck="false" maxLength={9}
          aria-invalid={Boolean(error)} aria-describedby={error ? 'link-code-error' : undefined}
          className="min-w-0 flex-1 h-11 px-3 rounded-xl font-mono text-[16px] tracking-[0.1em] text-apple-text placeholder:text-apple-dim bg-white dark:bg-black/30 border border-black/10 dark:border-white/[0.14] focus:outline-none focus:ring-2 focus:ring-apple-blue" />
        <button type="submit" disabled={busy || cleanCode(code).length !== 8}
          className="h-11 px-4 rounded-xl text-[13px] font-semibold text-white bg-apple-blue hover:bg-blue-600 disabled:opacity-50 cursor-pointer disabled:cursor-not-allowed inline-flex items-center gap-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue">
          {busy && <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />}{installFirst ? 'Link here' : 'Link this phone'}
        </button>
      </div>
      {error && <p id="link-code-error" role="alert" className="mt-2 text-[12px] text-apple-red leading-snug">{error}</p>}
    </form>
  );
}
