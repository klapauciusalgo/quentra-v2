import React, { useEffect, useRef, useState } from 'react';
import { X } from 'lucide-react';
import { NetworkBadge, ToneIcon, toneOf } from './parts';
import { splitNetwork } from '../../utils/pwa';

const SHOW_MS = 8000;

function Toast({ toast, onClose, onOpen }) {
  const [held, setHeld] = useState(false);
  const { network, title } = splitNetwork(toast.title);
  const sticky = toast.tone === 'alert';
  const close = useRef(onClose);
  close.current = onClose;

  useEffect(() => {
    if (sticky || held) return undefined;
    const t = setTimeout(() => close.current(toast.id), SHOW_MS);
    return () => clearTimeout(t);
  }, [toast.id, sticky, held]);

  return (
    <li role={sticky ? 'alert' : 'status'}
      onMouseEnter={() => setHeld(true)} onMouseLeave={() => setHeld(false)} onFocus={() => setHeld(true)} onBlur={() => setHeld(false)}
      className="pointer-events-auto relative flex items-start gap-3 rounded-2xl p-3 pr-10 bg-white/95 dark:bg-[#16181F]/95 backdrop-blur-xl border border-black/10 dark:border-white/[0.14] shadow-2xl animate-in slide-in-from-top-2 fade-in duration-200 motion-reduce:animate-none"
      style={sticky ? { borderColor: `var(${toneOf(toast.tone).cssVar})` } : undefined}>
      <ToneIcon tone={toast.tone} size="w-9 h-9" />
      <button type="button" disabled={!toast.path && !toast.open}
        onClick={() => { onOpen(toast); onClose(toast.id); }}
        className="min-w-0 flex-1 text-left enabled:cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue rounded-lg">
        <span className="flex items-center gap-1.5 flex-wrap">
          <NetworkBadge network={network} />
          <span className="text-[13px] font-semibold text-apple-text leading-snug">{title}</span>
        </span>
        <span className="block mt-0.5 text-[12px] text-apple-muted leading-snug break-words">{toast.body}</span>
      </button>
      <button type="button" onClick={() => onClose(toast.id)} aria-label="Dismiss notification"
        className="absolute top-1.5 right-1.5 w-8 h-8 grid place-items-center rounded-full text-apple-dim hover:text-apple-text hover:bg-black/[0.05] dark:hover:bg-white/[0.08] cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue">
        <X className="w-3.5 h-3.5" />
      </button>
    </li>
  );
}

/** In-app notifications: below the header, newest first. Problems stay until dismissed. */
export default function ToastStack({ toasts, onClose, onOpen }) {
  return (
    <ul aria-label="Notifications" className="fixed z-[60] top-[4.25rem] sm:top-20 inset-x-2 sm:left-auto sm:right-5 sm:w-[380px] space-y-2 pointer-events-none">
      {toasts.map((toast) => <Toast key={toast.id} toast={toast} onClose={onClose} onOpen={onOpen} />)}
    </ul>
  );
}
