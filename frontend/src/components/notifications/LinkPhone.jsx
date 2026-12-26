import React, { useEffect, useMemo, useRef, useState } from 'react';
import { encode } from 'uqr';
import { CheckCircle2, LayoutGrid, Loader2, Smartphone } from 'lucide-react';
import { linkStatus, startLink } from '../../utils/walletApi';
import { formatCode } from '../../utils/pwa';

export function QrCode({ text, label }) {
  const { path, size } = useMemo(() => {
    const { data, size: n } = encode(text, { ecc: 'M', border: 2 });
    return { size: n, path: data.flatMap((row, y) => row.map((on, x) => (on ? `M${x} ${y}h1v1h-1z` : ''))).join('') };
  }, [text]);
  // Always dark on white: many phone cameras cannot read inverted codes.
  return (
    <svg viewBox={`0 0 ${size} ${size}`} role="img" aria-label={label} shapeRendering="crispEdges" className="w-40 h-40 rounded-xl bg-white shrink-0 ring-1 ring-black/10">
      <path d={path} fill="#000" />
    </svg>
  );
}

const primary = 'inline-flex items-center justify-center gap-2 min-h-[40px] px-4 rounded-xl text-[13px] font-semibold text-white bg-apple-blue hover:bg-blue-600 transition-colors cursor-pointer disabled:opacity-60 focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue focus-visible:ring-offset-2 focus-visible:ring-offset-transparent';

const strong = 'text-apple-text';
const TARGETS = {
  phone: {
    icon: Smartphone,
    action: 'Link a phone',
    intro: 'Phone browsers have no wallet extension, so sign in with a one-time code instead. A linked phone can view everything and get notifications. It cannot trade or change automation.',
    qr: (code) => `/app#link=${code}`,
    qrLabel: 'QR code to link your phone',
    steps: [
      <>Scan the code with your phone camera.</>,
      <><b className={strong}>iPhone:</b> tap Share, then <b className={strong}>Add to Home Screen</b>, open Quentra from there and type the code.</>,
      <><b className={strong}>Android:</b> tap <b className={strong}>Link this phone</b> on the page.</>,
    ],
    done: <><b>Phone linked.</b> Turn on notifications in Quentra on your phone.</>,
  },
  widget: {
    icon: LayoutGrid,
    action: 'Set up the widget',
    intro: 'Equity and four algos (B48 Runner, Aurelis V2, Aurelis) on your Home Screen or Lock Screen. It runs in Scriptable, a free app, and can only read this summary.',
    qr: () => '/widget',
    qrLabel: 'QR code to open the widget setup page',
    steps: [
      <>Scan the code with your iPhone camera and follow the steps there.</>,
      <>When Scriptable asks for a code, type the one below.</>,
    ],
    done: <><b>Widget linked.</b> Add it to your Home Screen: Scriptable, medium or large.</>,
  },
};

/** Shows a single-use code that links one phone or one iPhone widget to this wallet, view-only. */
export default function LinkPhone({ target = 'phone', onLinked }) {
  const { icon: Icon, action, intro, qr, qrLabel, steps, done } = TARGETS[target];
  const linkedRef = useRef(onLinked);
  linkedRef.current = onLinked;
  const [link, setLink] = useState(null); // { code, until }
  const [linked, setLinked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [now, setNow] = useState(Date.now());
  const alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);

  const create = async () => {
    setBusy(true); setError(''); setLinked(false);
    try {
      const res = await startLink();
      if (alive.current) { setNow(Date.now()); setLink({ code: res.code, until: Date.now() + res.expires_in * 1000 }); }
    } catch (err) {
      if (alive.current) setError(err.message);
    } finally {
      if (alive.current) setBusy(false);
    }
  };

  useEffect(() => {
    if (!link) return undefined;
    const clock = setInterval(() => setNow(Date.now()), 1000);
    const poll = setInterval(async () => {
      if (document.visibilityState !== 'visible' || Date.now() >= link.until) return;
      const res = await linkStatus().catch(() => null);
      if (alive.current && res && !res.pending) { setLinked(true); setLink(null); linkedRef.current?.(); }
    }, 3000);
    return () => { clearInterval(clock); clearInterval(poll); };
  }, [link]);

  const left = link ? Math.max(0, Math.ceil((link.until - now) / 1000)) : 0;

  if (linked) {
    return (
      <div role="status" className="flex items-center gap-2.5 text-[13px] text-apple-text">
        <CheckCircle2 className="w-5 h-5 text-apple-green shrink-0" aria-hidden="true" />
        <span className="flex-1">{done}</span>
        <button type="button" onClick={create} className="text-[12px] font-semibold text-apple-blue cursor-pointer">Link another</button>
      </div>
    );
  }
  if (!link || left === 0) {
    return (
      <div>
        <p className="text-[12px] text-apple-muted leading-relaxed">
          {intro}
        </p>
        <button type="button" onClick={create} disabled={busy} className={`${primary} mt-3`}>
          {busy ? <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" /> : <Icon className="w-4 h-4" aria-hidden="true" />}
          {link ? 'Code expired. Create a new one' : action}
        </button>
        {error && <p role="alert" className="mt-2 text-[12px] text-apple-red">{error}</p>}
      </div>
    );
  }
  return (
    <div className="flex flex-col sm:flex-row gap-4 items-center sm:items-start">
      <QrCode text={`${window.location.origin}${qr(link.code)}`} label={qrLabel} />
      <div className="min-w-0 w-full">
        <ol className="space-y-1.5 text-[12px] text-apple-muted leading-snug list-decimal pl-4">
          {steps.map((step, i) => <li key={i}>{step}</li>)}
        </ol>
        <div className="mt-3 flex items-baseline gap-3 flex-wrap">
          <span className="font-mono text-[22px] font-bold tracking-[0.12em] text-apple-text select-all">{formatCode(link.code)}</span>
          <span className="text-[11px] text-apple-dim tabular-nums">expires in {Math.floor(left / 60)}:{String(left % 60).padStart(2, '0')}</span>
        </div>
        <p className="mt-1.5 text-[11px] text-apple-dim">Works once. Never share it: it shows your account.</p>
      </div>
    </div>
  );
}
