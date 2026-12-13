import React, { useCallback, useEffect, useState } from 'react';
import { Inbox, Wallet } from 'lucide-react';
import { fmtUsd } from '../../utils/portfolio';
import { fmtSize } from '../../utils/positions';
import { orderKindLabel, tradeErrorText } from '../../utils/orders';
import { getOpenOrders, cancelOrder, cancelAllOrders } from '../../utils/walletApi';
import { Card, Pill, SideTag, tint } from './ui';
import { DISPLAY_TZ } from '../../utils/chartTime';

const REFRESH_MS = 10_000;
const fmtPx = (v) => (v ? fmtUsd(v, { digits: v >= 1 ? 2 : 4 }) : '—');
const btn = 'rounded-full px-3 min-h-[40px] md:min-h-[30px] text-[12px] font-semibold cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue';
const KIND_TONE = { limit: 'blue', sl: 'red', tp: 'green' };

const orderPrice = (o) => (o.kind === 'limit' ? o.limit_px : o.trigger_px);
const filled = (o) => Math.max(0, (Number(o.orig_size) || 0) - (Number(o.size) || 0));
const fmtTime = (ts) => (ts ? new Date(ts < 1e12 ? ts * 1000 : ts).toLocaleString('en-US', { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23', timeZone: DISPLAY_TZ }) + ' WIB' : '—');
const typeLabel = (o) => `${orderKindLabel(o.kind)}${o.kind === 'limit' && o.tif === 'Alo' ? ' · Post-only' : ''}`;

function SizeCell({ o }) {
  const done = filled(o);
  return (
    <span className="font-mono tabular-nums">
      {o.position_level ? <span className="text-apple-muted font-sans">Whole position</span> : <>{fmtSize(Number(o.size))} {o.coin}</>}
      {done > 0 && <span className="text-apple-dim text-[11px]"> · {fmtSize(done)} filled</span>}
    </span>
  );
}

function Empty({ icon: Icon, title, text }) {
  return (
    <div className="flex flex-col items-center text-center py-7 px-4">
      <span className="inline-flex items-center justify-center w-10 h-10 rounded-full mb-2.5" style={{ background: tint('--apple-muted', 10) }}>
        <Icon size={18} className="text-apple-muted" aria-hidden="true" />
      </span>
      <p className="text-[13px] font-semibold text-apple-text">{title}</p>
      <p className="text-[12px] text-apple-dim mt-0.5 max-w-xs">{text}</p>
    </div>
  );
}

/**
 * Open orders on the account: resting limits plus TP/SL triggers. Refreshes
 * every 10 s while visible and whenever `refreshKey` changes. Reads need only a
 * wallet session (`available`); with `canCancel` (agent approved) each order can
 * be cancelled and "Cancel all" removes limit orders only.
 */
export default function OpenOrdersCard({ available = true, refreshKey = 0, canCancel = false, onChanged, className = 'lg:col-span-2' }) {
  const [orders, setOrders] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(null);
  const [message, setMessage] = useState(null);

  const load = useCallback(async () => {
    try {
      const res = await getOpenOrders();
      setOrders(res.orders || []);
      setError(null);
    } catch (e) {
      setError(tradeErrorText(e));
    }
  }, []);

  useEffect(() => {
    if (!available) { setOrders(null); return undefined; }
    load();
    const id = setInterval(() => { if (document.visibilityState === 'visible') load(); }, REFRESH_MS);
    return () => clearInterval(id);
  }, [available, load]);
  useEffect(() => { if (refreshKey && available) load(); }, [refreshKey, available, load]);

  const act = async (key, fn, okText) => {
    setBusy(key); setMessage(null);
    try {
      const res = await fn();
      // orders is null when the read-back failed: refetch instead of clearing the list.
      if (Array.isArray(res?.orders)) setOrders(res.orders); else load();
      setMessage({ ok: true, text: typeof okText === 'function' ? okText(res) : okText });
      onChanged?.();
    } catch (e) {
      setMessage({ ok: false, text: tradeErrorText(e) });
    } finally {
      setBusy(null);
    }
  };

  const cancel = (o) => {
    if (o.kind !== 'limit' && !window.confirm(`Remove the ${orderKindLabel(o.kind).toLowerCase()} on your ${o.coin} position? The position stays open without it.`)) return;
    act(`o:${o.oid}`, () => cancelOrder(o.coin, o.oid), `${o.coin}: ${orderKindLabel(o.kind).toLowerCase()} order cancelled`);
  };
  const list = orders || [];
  const limits = list.filter((o) => o.kind === 'limit');
  const cancelAll = () => {
    if (!window.confirm(`Cancel all ${limits.length} limit order${limits.length === 1 ? '' : 's'}? Take-profit and stop-loss orders stay in place.`)) return;
    act('all', () => cancelAllOrders(null), (res) => {
      const n = res?.cancelled ?? limits.length;
      return `${n} limit order${n === 1 ? '' : 's'} cancelled`;
    });
  };

  const action = canCancel && limits.length > 0 && (
    <button type="button" onClick={cancelAll} disabled={Boolean(busy)} className={`${btn} shrink-0`}
      style={{ color: 'var(--apple-red)', background: tint('--apple-red', 10) }}>{busy === 'all' ? 'Cancelling…' : `Cancel all limits (${limits.length})`}</button>
  );
  const cancelButton = (o) => canCancel && (
    <button type="button" onClick={() => cancel(o)} disabled={Boolean(busy)} className={`${btn} text-apple-red min-w-[76px]`}
      style={{ background: tint('--apple-red', 10) }} aria-label={`Cancel ${o.coin} ${orderKindLabel(o.kind)} order at ${fmtPx(orderPrice(o))}`}>
      {busy === `o:${o.oid}` ? 'Cancelling…' : 'Cancel'}
    </button>
  );
  const headers = ['Market', 'Type', 'Price', 'Size / filled', 'Reduce only', 'Placed', ...(canCancel ? [''] : [])];
  const note = !available ? 'Limit, take-profit and stop-loss orders'
    : orders ? `${list.length} open · limits, TP/SL · refreshes every 10 s` : 'Loading…';

  let body;
  if (!available) {
    body = <Empty icon={Wallet} title="No wallet connected" text="Connect a Hyperliquid wallet to see and manage your open orders here." />;
  } else if (!orders) {
    body = error ? null : (
      <div className="space-y-2" aria-busy="true">
        {[0, 1].map((i) => <div key={i} className="h-11 rounded-xl animate-pulse" style={{ background: tint('--apple-muted', 8) }} />)}
      </div>
    );
  } else if (list.length === 0) {
    body = <Empty icon={Inbox} title="No open orders" text="Limit orders and TP/SL you place appear here until they fill or are cancelled." />;
  } else {
    body = (
      <>
        {/* desktop table */}
        <div className="hidden md:block overflow-x-auto -mx-1">
          <table className="w-full text-[13px]">
            <thead>
              <tr className="text-[11px] text-apple-dim text-left">
                {headers.map((h, i) => <th key={h || i} scope="col" className={`font-medium px-2 pb-2 whitespace-nowrap ${i === 2 || i === 3 ? 'text-right' : ''}`}>{h}</th>)}
              </tr>
            </thead>
            <tbody>
              {list.map((o) => (
                <tr key={`${o.coin}-${o.oid}`} className="border-t border-black/[0.06] dark:border-white/[0.08] hover:bg-black/[0.02] dark:hover:bg-white/[0.03] transition-colors">
                  <td className="px-2 py-2.5 whitespace-nowrap">
                    <span className="font-semibold text-apple-text mr-2">{o.coin}-PERP</span>
                    <SideTag side={String(o.side).toUpperCase()} />
                  </td>
                  <td className="px-2 py-2.5"><Pill tone={KIND_TONE[o.kind] || 'muted'}>{typeLabel(o)}</Pill></td>
                  <td className="px-2 py-2.5 font-mono tabular-nums text-apple-text whitespace-nowrap text-right">
                    {o.kind !== 'limit' && <span className="text-apple-dim font-sans text-[11px]">trigger </span>}{fmtPx(orderPrice(o))}
                  </td>
                  <td className="px-2 py-2.5 whitespace-nowrap text-apple-text text-right"><SizeCell o={o} /></td>
                  <td className="px-2 py-2.5 text-apple-muted">{o.reduce_only ? 'Yes' : 'No'}</td>
                  <td className="px-2 py-2.5 text-apple-muted whitespace-nowrap text-[12px] tabular-nums">{fmtTime(o.timestamp)}</td>
                  {canCancel && <td className="px-2 py-2 text-right">{cancelButton(o)}</td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {/* mobile cards */}
        <ul className="md:hidden space-y-2.5">
          {list.map((o) => (
            <li key={`${o.coin}-${o.oid}`} className="rounded-2xl p-3.5 bg-black/[0.03] dark:bg-white/[0.04]">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2 min-w-0 flex-wrap">
                  <span className="font-semibold text-apple-text">{o.coin}-PERP</span>
                  <SideTag side={String(o.side).toUpperCase()} />
                  <Pill tone={KIND_TONE[o.kind] || 'muted'}>{typeLabel(o)}</Pill>
                </div>
                {cancelButton(o)}
              </div>
              <dl className="grid grid-cols-2 gap-x-3 gap-y-2 mt-3 text-[11px]">
                <div><dt className="text-apple-dim">{o.kind === 'limit' ? 'Price' : 'Trigger'}</dt><dd className="font-mono tabular-nums text-apple-text">{fmtPx(orderPrice(o))}</dd></div>
                <div><dt className="text-apple-dim">Size / filled</dt><dd className="text-apple-text"><SizeCell o={o} /></dd></div>
                <div><dt className="text-apple-dim">Reduce only</dt><dd className="text-apple-text">{o.reduce_only ? 'Yes' : 'No'}</dd></div>
                <div><dt className="text-apple-dim">Placed</dt><dd className="text-apple-text tabular-nums">{fmtTime(o.timestamp)}</dd></div>
              </dl>
            </li>
          ))}
        </ul>
      </>
    );
  }

  return (
    <Card title="Open orders" note={note} className={className} action={action}>
      {message && <p role={message.ok ? 'status' : 'alert'} className={`text-[12px] mb-3 ${message.ok ? 'text-apple-green' : 'text-apple-red'}`}>{message.text}</p>}
      {error && <p role="alert" className="text-[12px] mb-3 text-apple-red">{error}</p>}
      {available && orders && !canCancel && list.length > 0 && (
        <p className="text-[11px] text-apple-dim mb-3">Approve the trading agent to cancel orders from Quentra.</p>
      )}
      {body}
    </Card>
  );
}
