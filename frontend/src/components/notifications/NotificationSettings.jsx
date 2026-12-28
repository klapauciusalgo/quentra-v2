import React, { useCallback, useEffect, useRef, useState } from 'react';
import { BellRing, ChevronDown, Download, Loader2, Share, Smartphone, SquarePlus, Trash2, X } from 'lucide-react';
import { useAuth } from '../../context/AuthContext';
import { fetchPush, removePushDevice, removePushEndpoint, savePushDevice, savePushPrefs, sendPushTest } from '../../utils/walletApi';
import { canInstall, deviceStatus, disablePush, enablePush, install, isStandalone, onInstallChange, platform } from '../../utils/pwa';
import { Pill, Toggle, tint } from '../portfolio/ui';
import LinkPhone from './LinkPhone';
import WidgetSetup from './WidgetSetup';

const KINDS = [
  { key: 'entry', title: 'Algo entries', text: 'An algo opens a BUY or SELL signal' },
  { key: 'exit', title: 'Algo exits', text: 'Result, exit price and reason' },
  { key: 'protect', title: 'Breakeven and partial profit', text: 'The stop is locked at breakeven or part of the trade is closed' },
  { key: 'automation', title: 'My automated orders', text: 'Opened, closed, skipped or failed. Marked TESTNET or LIVE' },
  { key: 'altseason', title: 'Altseason changes', text: 'WATCH, CONFIRM, HOLD or OFF' },
];

const STATUS = {
  loading: ['Checking this device…', ''],
  on: ['On for this device', 'You get notifications even when Quentra is closed.'],
  off: ['Off for this device', 'Get notified even when Quentra is closed.'],
  denied: ['Blocked by your browser', 'Allow notifications for this site in your browser or phone settings, then come back here.'],
  unsupported: ['Not supported in this browser', 'Wallet app browsers cannot show notifications. Open Quentra in Chrome, Edge, Firefox or Safari.'],
  insecure: ['Needs a secure address', 'Open Quentra through its https address to use notifications.'],
  'ios-install': ['Install Quentra first', 'iPhone and iPad only allow notifications for apps on the Home Screen (iOS 16.4 or later).'],
};

function Section({ title, note, children }) {
  return (
    <section className="pt-5 mt-5 border-t border-black/[0.06] dark:border-white/[0.08]">
      <h3 className="text-[13px] font-semibold text-apple-text">{title}</h3>
      {note && <p className="text-[11px] text-apple-dim mt-0.5">{note}</p>}
      <div className="mt-3">{children}</div>
    </section>
  );
}

const secondary = 'inline-flex items-center gap-1.5 min-h-[36px] px-3 rounded-xl text-[12px] font-semibold text-apple-text bg-black/[0.05] dark:bg-white/[0.08] hover:bg-black/[0.08] dark:hover:bg-white/[0.12] transition-colors cursor-pointer disabled:opacity-60 focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue';

function AlgoPicker({ algos, muted, onChange }) {
  const [open, setOpen] = useState(false);
  const off = new Set(muted);
  const on = algos.filter((a) => !off.has(a.key)).length;
  const toggle = (key) => { const next = new Set(off); if (!next.delete(key)) next.add(key); onChange([...next]); };
  return (
    <div className="rounded-2xl border border-black/[0.06] dark:border-white/[0.08]">
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}
        className="w-full flex items-center justify-between gap-3 px-3.5 min-h-[48px] text-left cursor-pointer rounded-2xl focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue">
        <span className="text-[13px] font-medium text-apple-text">{on === algos.length ? `All ${on} algos` : `${on} of ${algos.length} algos`}</span>
        <ChevronDown className={`w-4 h-4 text-apple-dim transition-transform ${open ? 'rotate-180' : ''}`} aria-hidden="true" />
      </button>
      {open && (
        <div className="px-3.5 pb-3.5 space-y-3">
          <div className="flex gap-2">
            <button type="button" className={secondary} onClick={() => onChange([])}>Turn all on</button>
            <button type="button" className={secondary} onClick={() => onChange(algos.map((a) => a.key))}>Turn all off</button>
          </div>
          {['BTC', 'ETH'].map((coin) => (
            <div key={coin} role="group" aria-label={`${coin} algos`}>
              <div className="text-[10px] font-semibold uppercase tracking-wider text-apple-dim mb-1.5">{coin}</div>
              <div className="flex flex-wrap gap-1.5">
                {algos.filter((a) => a.coin === coin).map((a) => {
                  const active = !off.has(a.key);
                  return (
                    <button key={a.key} type="button" aria-pressed={active} onClick={() => toggle(a.key)}
                      className={`min-h-[32px] px-3 rounded-full text-[12px] font-medium border transition-colors cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue ${active ? 'text-apple-blue border-transparent' : 'text-apple-dim line-through border-black/10 dark:border-white/[0.12]'}`}
                      style={active ? { background: tint('--apple-blue', 12) } : undefined}>
                      {a.name} <span className="opacity-60 text-[10px]">{a.timeframe}</span>
                    </button>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

/** Install the app, turn notifications on for this device, link a phone, choose what to hear about. */
export default function NotificationSettings({ onClose }) {
  const { isViewOnly, user } = useAuth();
  const [data, setData] = useState(null); // { public_key, devices, prefs, algos }
  const [device, setDevice] = useState({ status: 'loading', subscription: null });
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState(null); // { ok, text }
  const [installable, setInstallable] = useState(canInstall());
  const dialogRef = useRef(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;

  const refreshDevice = useCallback(async () => setDevice(await deviceStatus()), []);
  const merge = (view) => { if (view) setData((d) => ({ ...d, ...view })); };

  useEffect(() => {
    let alive = true;
    fetchPush().then((d) => { if (alive) setData(d); }).catch((err) => { if (alive) setNote({ ok: false, text: err.message }); });
    refreshDevice();
    const opener = document.activeElement;
    const focus = setTimeout(() => dialogRef.current?.focus(), 30);
    const onKey = (e) => {
      if (e.key === 'Escape') { closeRef.current(); return; }
      if (e.key !== 'Tab') return;
      // Keep keyboard focus inside the dialog.
      const items = [...(dialogRef.current?.querySelectorAll('button:not(:disabled), a[href], input') || [])];
      if (!items.length) return;
      const [first, last] = [items[0], items[items.length - 1]];
      if (e.shiftKey && (document.activeElement === first || document.activeElement === dialogRef.current)) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    };
    window.addEventListener('keydown', onKey);
    window.addEventListener('focus', refreshDevice); // back from the system settings
    const off = onInstallChange(() => setInstallable(canInstall()));
    const { overflow } = document.body.style;
    document.body.style.overflow = 'hidden';
    return () => {
      alive = false; clearTimeout(focus); off();
      window.removeEventListener('keydown', onKey); window.removeEventListener('focus', refreshDevice);
      document.body.style.overflow = overflow;
      opener?.focus?.();
    };
  }, [refreshDevice]);

  const run = async (fn) => {
    setBusy(true); setNote(null);
    try { await fn(); } catch (err) { setNote({ ok: false, text: err.message || 'Something went wrong. Try again.' }); }
    await refreshDevice();
    setBusy(false);
  };

  /** Send a test. A subscription the push service has dropped is removed here too, so the switch tells the truth. */
  const sendTest = async (endpoint) => {
    try {
      await sendPushTest(endpoint);
    } catch (err) {
      if (err.status === 404 || err.status === 410) { await disablePush(); merge(await fetchPush()); }
      throw err;
    }
  };

  const toggleDevice = (on) => run(async () => {
    if (!on) { merge(await disablePush(removePushEndpoint)); return; }
    const res = await enablePush(data.public_key, savePushDevice);
    merge(res.view);
    if (res.subscription) await sendTest(res.subscription.endpoint);
    else if (res.permission === 'default') setNote({ ok: false, text: 'Your browser needs your permission. Turn the switch on again and choose Allow.' });
  });

  const test = () => run(async () => {
    await sendTest(device.subscription.endpoint);
    setNote({ ok: true, text: 'Test sent. It should appear within a few seconds.' });
  });

  const savePrefs = async (change) => {
    const before = data.prefs;
    setNote(null);
    setData((d) => ({ ...d, prefs: { ...d.prefs, ...change } }));
    try {
      await savePushPrefs(change);
    } catch (err) {
      setData((d) => ({ ...d, prefs: before }));
      setNote({ ok: false, text: `Not saved: ${err.message}` });
    }
  };

  const [heading, hint] = STATUS[device.status];
  const canToggle = data && (device.status === 'on' || device.status === 'off');

  return (
    <div className="fixed inset-0 z-[70] bg-black/40 dark:bg-black/75 backdrop-blur-[2px] flex items-end sm:items-center justify-center sm:p-6"
      onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div ref={dialogRef} tabIndex={-1} role="dialog" aria-modal="true" aria-labelledby="notif-title"
        className="w-full sm:max-w-[520px] max-h-[92vh] overflow-y-auto overscroll-contain bg-white dark:bg-[#0C0D12] border border-black/10 dark:border-white/[0.12] rounded-t-3xl sm:rounded-3xl shadow-2xl p-5 sm:p-6 pb-[max(1.5rem,env(safe-area-inset-bottom))] text-apple-text focus:outline-none animate-in slide-in-from-bottom-4 sm:zoom-in-95 duration-200 motion-reduce:animate-none">
        <div className="flex items-center justify-between gap-3">
          <h2 id="notif-title" className="text-[18px] font-semibold tracking-tight">Notifications</h2>
          <button type="button" onClick={onClose} aria-label="Close notification settings"
            className="w-9 h-9 -mr-1 rounded-full grid place-items-center text-apple-muted hover:text-apple-text bg-black/[0.04] dark:bg-white/[0.06] hover:bg-black/[0.08] dark:hover:bg-white/[0.1] cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue">
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="mt-4 rounded-2xl p-4" style={{ background: tint(device.status === 'on' ? '--apple-green' : '--apple-blue', 8) }}>
          <div className="flex items-start gap-3">
            <span className="w-9 h-9 shrink-0 rounded-full grid place-items-center" aria-hidden="true"
              style={{ background: tint(device.status === 'on' ? '--apple-green' : '--apple-blue', 16), color: `var(${device.status === 'on' ? '--apple-green' : '--apple-blue'})` }}>
              <BellRing className="w-[18px] h-[18px]" />
            </span>
            <div className="min-w-0 flex-1">
              <div className="text-[14px] font-semibold">{heading}</div>
              {hint && <p className="text-[12px] text-apple-muted leading-snug mt-0.5">{hint}</p>}
            </div>
            {canToggle && (busy
              ? <Loader2 className="w-5 h-5 mt-1 mr-2 animate-spin text-apple-muted" aria-label="Working" />
              : <Toggle checked={device.status === 'on'} onChange={toggleDevice} label="Notifications on this device" />)}
          </div>

          {device.status === 'ios-install' && (
            <ol className="mt-3 space-y-2 text-[12px] text-apple-text">
              <li className="flex items-center gap-2"><Share className="w-4 h-4 text-apple-blue shrink-0" aria-hidden="true" /> Tap <b>Share</b> in Safari</li>
              <li className="flex items-center gap-2"><SquarePlus className="w-4 h-4 text-apple-blue shrink-0" aria-hidden="true" /> Choose <b>Add to Home Screen</b></li>
              <li className="flex items-center gap-2"><Smartphone className="w-4 h-4 text-apple-blue shrink-0" aria-hidden="true" /> Open Quentra from there and sign in with a new code</li>
            </ol>
          )}

          {(device.status === 'on' || installable) && (
            <div className="mt-3 flex gap-2 flex-wrap">
              {device.status === 'on' && <button type="button" onClick={test} disabled={busy} className={secondary}>Send a test</button>}
              {installable && (
                <button type="button" onClick={() => run(install)} disabled={busy} className={secondary}>
                  <Download className="w-3.5 h-3.5" aria-hidden="true" /> Install Quentra app
                </button>
              )}
            </div>
          )}
        </div>
        {note && <p role={note.ok ? 'status' : 'alert'} className={`mt-2.5 text-[12px] ${note.ok ? 'text-apple-green' : 'text-apple-red'}`}>{note.text}</p>}

        {!isViewOnly && !isStandalone() && platform() === 'desktop' && (
          <Section title="On your phone"><LinkPhone /></Section>
        )}
        {platform() !== 'android' && user?.address && (
          <Section title="iPhone widget"><WidgetSetup canLink={!isViewOnly && platform() === 'desktop'} canRemove={!isViewOnly} /></Section>
        )}

        {data && (
          <>
            <Section title="Notify me about" note="Applies to all your devices">
              <ul className="space-y-1">
                {KINDS.map(({ key, title, text }) => (
                  <li key={key} className="flex items-center justify-between gap-4 min-h-[48px]">
                    <div className="min-w-0">
                      <div className="text-[13px] font-medium">{title}</div>
                      <div className="text-[11px] text-apple-muted leading-snug">{text}</div>
                    </div>
                    <Toggle checked={data.prefs[key]} onChange={(v) => savePrefs({ [key]: v })} label={title} />
                  </li>
                ))}
              </ul>
            </Section>
            <Section title="Algos" note="For entries, exits and breakeven. Your own orders are not affected">
              <AlgoPicker algos={data.algos} muted={data.prefs.muted} onChange={(muted) => savePrefs({ muted })} />
            </Section>
            {data.devices.length > 0 && (
              <Section title="Devices">
                <ul className="space-y-1.5">
                  {data.devices.map((d) => (
                    <li key={d.id} className="flex items-center justify-between gap-3 min-h-[40px]">
                      <span className="text-[13px] flex items-center gap-2 min-w-0"><span className="truncate">{d.label}</span>
                        {d.last_sent_at && <Pill tone="muted">Last sent {new Date(d.last_sent_at * 1000).toLocaleDateString('en-GB', { day: '2-digit', month: 'short', timeZone: 'Asia/Jakarta' })}</Pill>}
                      </span>
                      <button type="button" aria-label={`Remove ${d.label}`} title="Stop notifications on this device" disabled={busy}
                        onClick={() => run(async () => merge(await removePushDevice(d.id)))}
                        className="w-9 h-9 grid place-items-center rounded-full text-apple-dim hover:text-apple-red hover:bg-black/[0.05] dark:hover:bg-white/[0.08] cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue">
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </li>
                  ))}
                </ul>
              </Section>
            )}
          </>
        )}
        <p className="mt-5 text-[11px] text-apple-dim leading-relaxed">Automation runs on the server. It does not depend on your phone, notifications or this page being open.</p>
      </div>
    </div>
  );
}
