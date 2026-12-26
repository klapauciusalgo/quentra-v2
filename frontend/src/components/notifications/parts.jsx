import React from 'react';
import { AlertTriangle, ArrowDownRight, ArrowUpRight, CheckCircle2, Info, ShieldAlert, XCircle } from 'lucide-react';
import { Pill, tint } from '../portfolio/ui';
import { formatEventTime } from '../../utils/notificationUtils';
import { splitNetwork } from '../../utils/pwa';

export const TONES = {
  buy: { cssVar: '--apple-green', icon: ArrowUpRight },
  sell: { cssVar: '--apple-red', icon: ArrowDownRight },
  win: { cssVar: '--apple-green', icon: CheckCircle2 },
  loss: { cssVar: '--apple-red', icon: XCircle },
  warn: { cssVar: '--apple-orange', icon: AlertTriangle },
  alert: { cssVar: '--apple-red', icon: ShieldAlert },
  info: { cssVar: '--apple-blue', icon: Info },
};
export const toneOf = (tone) => TONES[tone] || TONES.info;

/** Simulated and real money must be told apart at a glance: word and colour, everywhere. */
export function NetworkBadge({ network }) {
  if (!network) return null;
  return network === 'LIVE' || network === 'mainnet'
    ? <Pill tone="green">LIVE</Pill>
    : <Pill tone="orange">TESTNET</Pill>;
}

export function ToneIcon({ tone, size = 'w-8 h-8' }) {
  const { cssVar, icon: Icon } = toneOf(tone);
  return (
    <span className={`${size} shrink-0 rounded-full grid place-items-center`} style={{ background: tint(cssVar, 14), color: `var(${cssVar})` }} aria-hidden="true">
      <Icon className="w-4 h-4" strokeWidth={2.25} />
    </span>
  );
}

/** One automation result in the bell. */
export function OrderRow({ item, onOpen }) {
  const { title } = splitNetwork(item.title);
  return (
    <button type="button" onClick={() => onOpen?.(item)}
      className="w-full text-left flex gap-2.5 p-2.5 rounded-xl border border-black/[0.05] dark:border-white/[0.07] bg-black/[0.015] dark:bg-white/[0.025] hover:bg-black/[0.04] dark:hover:bg-white/[0.06] transition-colors cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue">
      <ToneIcon tone={item.tone} />
      <span className="min-w-0 flex-1">
        <span className="flex items-start justify-between gap-2">
          <span className="text-[12px] font-semibold text-apple-text leading-snug">
            {title}{item.count > 1 && <span className="text-apple-muted font-medium"> × {item.count}</span>}
          </span>
          <NetworkBadge network={item.network} />
        </span>
        <span className="block text-[11px] text-apple-muted leading-snug mt-0.5 break-words">{item.body}</span>
        <span className="block text-[10px] text-apple-dim tabular-nums mt-1">{formatEventTime(new Date(item.ts).toISOString())}</span>
      </span>
    </button>
  );
}
