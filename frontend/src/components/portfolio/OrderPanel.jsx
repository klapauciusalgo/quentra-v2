import React, { useCallback, useEffect, useRef, useState } from 'react';
import { TriangleAlert, Info, Loader2, Wallet } from 'lucide-react';
import { fmtUsd } from '../../utils/portfolio';
import { parsePrice, fmtSize } from '../../utils/positions';
import {
  TRADE_COINS, SIZE_PCTS, roundPx, availableUsd, buyingPower, sizeFromPct, refPrice, parseSize, sizeText,
  validateOrder, orderPreview, orderBody, marginModeLabel, marginHint, submitLabel, tradeErrorText, errorField,
} from '../../utils/orders';
import { LevelField } from './PositionsCard';
import { Card, Segmented, signClass, tint } from './ui';

const fmtPx = (v) => fmtUsd(v, { digits: v >= 1 ? 2 : 4 });
const INFO_REFRESH_MS = 15_000;
const focusRing = 'focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue';
const btn = `rounded-full px-3 min-h-[40px] sm:min-h-[32px] text-[12px] font-semibold cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed ${focusRing}`;
const field = 'flex items-center gap-1 rounded-xl bg-black/[0.04] dark:bg-white/[0.07] px-3 border border-transparent focus-within:border-apple-blue focus-within:bg-white dark:focus-within:bg-white/10 transition-colors';
const errBorder = (on) => (on ? { borderColor: 'var(--apple-red)' } : undefined);
const input = 'w-full min-w-0 bg-transparent py-2.5 text-[14px] font-mono tabular-nums text-apple-text outline-none placeholder:text-apple-dim';

function Row({ label, children, title }) {
  return (
    <div className="flex items-center justify-between gap-3 text-[12px] leading-5" title={title}>
      <span className="text-apple-dim">{label}</span>
      <span className="font-mono tabular-nums text-apple-text text-right">{children}</span>
    </div>
  );
}

function FieldError({ id, text }) {
  if (!text) return null;
  return <p id={id} role="alert" className="mt-1 text-[11px] text-apple-red leading-snug">{text}</p>;
}

function LeverageEditor({ info, onApply, onClose, busy, error }) {
  const max = Number(info.max_leverage) || 1;
  const [lev, setLev] = useState(Math.min(max, Number(info.leverage) || 1));
  const box = useRef(null);
  const slider = useRef(null);
  useEffect(() => {
    slider.current?.focus();
    const onKey = (e) => { if (e.key === 'Escape') onClose(); };
    const onDown = (e) => { if (box.current && !box.current.contains(e.target) && !e.target.closest?.('[data-lev-toggle]')) onClose(); };
    document.addEventListener('keydown', onKey);
    document.addEventListener('mousedown', onDown);
    return () => { document.removeEventListener('keydown', onKey); document.removeEventListener('mousedown', onDown); };
  }, [onClose]);
  const same = lev === Number(info.leverage) && marginModeLabel(info) === 'Cross';
  const apply = () => { if (!busy && !same) onApply(lev); };
  const marks = [1, Math.round(max / 4), Math.round(max / 2), Math.round((3 * max) / 4), max].filter((v, i, a) => v >= 1 && a.indexOf(v) === i);
  return (
    <div ref={box} role="dialog" aria-label={`${info.coin} leverage`}
      onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); apply(); } }}
      className="absolute right-0 top-full mt-2 z-30 w-[min(18rem,calc(100vw-3rem))] rounded-2xl p-4 shadow-xl bg-white dark:bg-[#1c1d24] border border-black/[0.08] dark:border-white/[0.1]">
      <div className="flex items-baseline justify-between">
        <span className="text-[13px] font-semibold text-apple-text">Leverage · Cross</span>
        <span className="font-mono tabular-nums text-[20px] font-semibold text-apple-text">{lev}×</span>
      </div>
      <input ref={slider} type="range" min={1} max={max} step={1} value={lev} onChange={(e) => setLev(Number(e.target.value))}
        className="w-full mt-3 h-10 sm:h-6 accent-[var(--apple-blue)] cursor-pointer" aria-label="Leverage" aria-valuetext={`${lev}×`} />
      <div className="flex justify-between gap-1">
        {marks.map((m) => (
          <button key={m} type="button" onClick={() => setLev(m)}
            className={`rounded-full px-2 min-h-[40px] sm:min-h-[26px] text-[11px] font-mono tabular-nums cursor-pointer ${focusRing} ${lev === m ? 'text-apple-blue font-semibold' : 'text-apple-dim hover:text-apple-text'}`}>{m}×</button>
        ))}
      </div>
      <p className="text-[11px] text-apple-dim mt-2 leading-snug">
        Cross margin for every {info.coin} order{info.position ? ' and your open position' : ''}. Max {max}× on Hyperliquid.
      </p>
      <FieldError text={error} />
      <div className="flex gap-2 mt-3">
        <button type="button" disabled={busy || same} onClick={apply} className={`${btn} text-white flex-1`} style={{ background: 'var(--apple-blue)' }}>
          {busy ? 'Saving…' : `Set ${lev}× cross`}
        </button>
        <button type="button" onClick={onClose} className={`${btn} text-apple-text`} style={{ background: tint('--apple-muted', 12) }}>Cancel</button>
      </div>
    </div>
  );
}

/**
 * Manual order ticket (Hyperliquid-style): market / limit, long / short, size in
 * USD or coin with % of buying power, leverage, reduce-only and TP/SL.
 *
 * trade: { canWrite, getInfo(coin), setLeverage(coin, lev), place(body) } -> Promise.
 *   undefined (demo / no wallet): the form is disabled with `disabledReason`.
 *   canWrite false (agent not approved): trade-info still loads so the form can be
 *   explored, but nothing is sent; `disabledReason` explains why.
 * pick: { px, at } from a click in the order book: switches to Limit at that price.
 */
export default function OrderPanel({ coin, onCoin, market, trade, disabledReason, pick, refreshKey = 0, className = '' }) {
  const [info, setInfo] = useState(null);
  const [infoError, setInfoError] = useState(null);
  const [side, setSide] = useState('long');
  const [type, setType] = useState('market');
  const [tif, setTif] = useState('Gtc');
  const [unit, setUnit] = useState('usd');
  const [sizeRaw, setSizeRaw] = useState('');
  const [priceRaw, setPriceRaw] = useState('');
  const [reduceOnly, setReduceOnly] = useState(false);
  const [tpslOn, setTpslOn] = useState(false);
  const [levels, setLevels] = useState({ sl: '', tp: '' });
  const [levOpen, setLevOpen] = useState(false);
  const [levError, setLevError] = useState(null);
  const [busy, setBusy] = useState(null);
  const [message, setMessage] = useState(null); // success: { text, warning }
  const [serverError, setServerError] = useState(null); // { field, text }
  const [touched, setTouched] = useState(false);
  const priceInput = useRef(null);

  // The coin on screen right now: a slow reply for the previous coin must not land.
  const coinRef = useRef(coin);
  coinRef.current = coin;
  const loadInfo = useCallback(async () => {
    if (!trade) return;
    try {
      const data = await trade.getInfo(coin);
      if (coinRef.current !== coin || (data.coin && data.coin !== coin)) return;
      setInfo(data);
      setInfoError(null);
    } catch (e) {
      if (coinRef.current === coin) setInfoError(tradeErrorText(e));
    }
  }, [trade, coin]);

  // New coin: fresh ticket and trade-info, refreshed while visible.
  useEffect(() => {
    setInfo(null); setInfoError(null); setSizeRaw(''); setPriceRaw(''); setLevels({ sl: '', tp: '' });
    setReduceOnly(false); setLevOpen(false); setTouched(false); setServerError(null); setMessage(null);
    if (!trade) return undefined;
    loadInfo();
    const id = setInterval(() => { if (document.visibilityState === 'visible') loadInfo(); }, INFO_REFRESH_MS);
    return () => clearInterval(id);
  }, [coin, trade, loadInfo]);
  useEffect(() => { if (refreshKey) loadInfo(); }, [refreshKey, loadInfo]); // after an action elsewhere

  // Order book click: limit order at that price.
  const lastPick = useRef(pick?.at);
  useEffect(() => {
    if (!pick || pick.at === lastPick.current) return;
    lastPick.current = pick.at;
    setType('limit');
    setPriceRaw(String(roundPx(Number(pick.px), info?.sz_decimals ?? 4) ?? ''));
    setServerError(null);
  }, [pick, info?.sz_decimals]);

  const szDecimals = info?.sz_decimals ?? 4;
  const liveMid = market?.status === 'live' && Number(market?.mid) > 0 ? Number(market.mid) : null;
  const infoMark = Number(info?.mark) || null;
  // Prefer the live book mid, unless it is clearly another coin's (one render after a switch).
  const mark = liveMid && (!infoMark || Math.abs(liveMid / infoMark - 1) < 0.2) ? liveMid : infoMark;
  const limitPx = type === 'limit' ? parsePrice(priceRaw) : null;
  const px = refPrice(type, limitPx, mark);
  const parsed = parseSize(sizeRaw, unit, px, szDecimals);
  const tpOn = tpslOn && !reduceOnly; // the server rejects TP/SL on reduce-only orders
  const draft = {
    side, type, tif, reduceOnly, limitPx,
    size: parsed ? parsed.size : null,
    sl: tpOn ? parsePrice(levels.sl) : null,
    tp: tpOn ? parsePrice(levels.tp) : null,
  };
  const errors = info ? validateOrder(draft, info, mark) : {};
  const preview = info ? orderPreview(draft, info, mark) : null;
  const invalid = Object.keys(errors).length > 0;
  const long = side === 'long';
  const tone = long ? '--apple-green' : '--apple-red';
  const bp = buyingPower(info, side);
  const enabled = Boolean(trade);
  const canWrite = Boolean(trade?.canWrite);
  const mode = info ? marginModeLabel(info) : 'Cross';
  const hint = marginHint(info);
  const pos = info?.position && Number(info.position.size) ? info.position : null;

  // Clear a server error once the user edits the form.
  const edit = (fn) => (...args) => { setServerError(null); setMessage(null); fn(...args); };

  const switchUnit = edit((next) => {
    if (next === unit) return;
    setSizeRaw(parsed && Number.isFinite(parsed.size) ? sizeText(parsed.size, next, px, szDecimals) : '');
    setUnit(next);
  });
  const pickPct = edit((pct) => {
    if (!info || !px) return;
    const size = reduceOnly && pos ? Math.abs(Number(pos.size)) * (pct / 100) : sizeFromPct(info, px, pct, side);
    setSizeRaw(sizeText(size, unit, px, szDecimals));
    setTouched(true);
  });
  const sizePct = (() => {
    if (!parsed || !Number.isFinite(parsed.size) || !px) return 0;
    const base = reduceOnly && pos ? Math.abs(Number(pos.size)) * px : bp;
    return base ? Math.min(100, (parsed.size * px * 100) / base) : 0;
  })();

  const closeLev = useCallback(() => { setLevOpen(false); setLevError(null); }, []);
  const applyLeverage = async (lev) => {
    setBusy('lev'); setLevError(null); setMessage(null);
    try {
      const data = await trade.setLeverage(coin, lev);
      if (coinRef.current === coin) setInfo(data);
      setLevOpen(false);
      setMessage({ text: `${coin} leverage set to ${lev}× cross` });
    } catch (e) {
      setLevError(tradeErrorText(e));
    } finally {
      setBusy(null);
    }
  };

  const submit = async (e) => {
    e.preventDefault();
    setTouched(true);
    if (!canWrite || !info || invalid || busy) return;
    if (info.algo && !window.confirm(`${info.algo.name} (${info.algo.side}) is trading ${coin}. A manual order changes the same net position. Place it anyway?`)) return;
    setBusy('order'); setMessage(null); setServerError(null);
    try {
      const res = await trade.place(orderBody(coin, draft, szDecimals));
      const r = res?.result || {};
      const text = r.status === 'filled'
        ? `${long ? 'Bought' : 'Sold'} ${fmtSize(Number(r.filled_size))} ${coin} at ${fmtPx(Number(r.avg_px))}`
        : `Limit ${long ? 'buy' : 'sell'} placed: ${fmtSize(draft.size)} ${coin} at ${fmtPx(draft.limitPx)}`;
      setMessage({ text, warning: res?.warning || null });
      setSizeRaw(''); setLevels({ sl: '', tp: '' }); setTouched(false);
      loadInfo();
    } catch (err) {
      const text = tradeErrorText(err);
      setServerError({ field: err?.status === 422 ? errorField(text) : 'submit', text });
    } finally {
      setBusy(null);
    }
  };

  const fieldError = (k) => (serverError?.field === k ? serverError.text : (touched || k !== 'size') ? errors[k] : null);
  const levelRef = { side: long ? 'LONG' : 'SHORT', entry: px, mark: px, size: draft.size || 0, leverage: info?.leverage || 1 };
  const submitText = !enabled ? (long ? `Buy / Long ${coin}` : `Sell / Short ${coin}`)
    : busy === 'order' ? 'Placing order…'
    : !canWrite ? 'Approve the agent to trade'
    : submitLabel(side, parsed && Number.isFinite(parsed.size) ? parsed.size : null, coin, fmtSize);

  const header = (
    <div className="relative flex items-center gap-1.5 shrink-0">
      <span className="inline-flex items-center rounded-full px-2.5 min-h-[28px] text-[11px] font-semibold text-apple-muted"
        style={{ background: tint('--apple-muted', 10) }} title={hint || `${mode} margin`}>{mode}</span>
      {info && <button type="button" data-lev-toggle disabled={!canWrite} onClick={() => (levOpen ? closeLev() : setLevOpen(true))}
        aria-expanded={levOpen} aria-haspopup="dialog"
        className={`${btn} text-apple-blue font-mono tabular-nums min-w-[52px]`} style={{ background: tint('--apple-blue', levOpen ? 18 : 10) }}
        aria-label={`Leverage ${info.leverage}×, adjust`}>
        {info.leverage}×
      </button>}
      {levOpen && info && <LeverageEditor key={`${coin}-${info.leverage}`} info={info} busy={busy === 'lev'} error={levError} onApply={applyLeverage} onClose={closeLev} />}
    </div>
  );

  return (
    <Card title="Place order" note={`${coin}-PERP · ${mode.toLowerCase()} margin`} action={header} className={`flex flex-col ${className}`} aria-label={`Place a ${coin} order`}>
      <div className="flex items-center justify-between gap-2 mb-3">
        <Segmented size="touch" label="Coin" value={coin} onChange={onCoin} options={TRADE_COINS.map((c) => ({ value: c, label: c }))} />
        <div className="text-right leading-tight">
          <div className="text-[15px] font-semibold font-mono tabular-nums text-apple-text">{mark ? fmtPx(mark) : '—'}</div>
          <div className="text-[10px] text-apple-dim">{mark && mark === liveMid ? 'Mid · live book' : 'Mark price'}</div>
        </div>
      </div>

      {(!enabled || !canWrite) && (
        <div role="note" className="flex gap-2.5 rounded-2xl px-3 py-2.5 mb-3 text-[12px] leading-snug" style={{ background: tint('--apple-blue', 8) }}>
          <Wallet size={16} className="shrink-0 mt-0.5 text-apple-blue" aria-hidden="true" />
          <span className="text-apple-text">{disabledReason || 'Trading is not available.'}</span>
        </div>
      )}

      {enabled && info?.algo && (
        <div role="note" className="flex gap-2.5 rounded-2xl px-3 py-2.5 mb-3 text-[12px] leading-snug" style={{ background: tint('--apple-orange', 12) }}>
          <TriangleAlert size={16} className="shrink-0 mt-0.5" style={{ color: 'var(--apple-orange)' }} aria-hidden="true" />
          <span className="text-apple-text"><b>{info.algo.name} ({info.algo.side})</b> is trading {coin}. A manual order changes the same net position.</span>
        </div>
      )}

      <form onSubmit={submit} noValidate className="flex-1 flex flex-col min-w-0" aria-busy={busy === 'order'}>
        <fieldset disabled={!enabled} className={`flex-1 flex flex-col gap-3 min-w-0 transition-opacity ${enabled ? '' : 'opacity-55 select-none'}`}>
          <legend className="sr-only">{coin} order</legend>
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <Segmented size="touch" label="Order type" value={type} onChange={edit(setType)}
              options={[{ value: 'market', label: 'Market' }, { value: 'limit', label: 'Limit' }]} />
            {type === 'limit' && (
              <Segmented size="touch" label="Time in force" value={tif} onChange={edit(setTif)}
                options={[{ value: 'Gtc', label: 'GTC' }, { value: 'Alo', label: 'Post-only' }]} />
            )}
          </div>

          <div role="radiogroup" aria-label="Direction" className="grid grid-cols-2 gap-1 p-[3px] rounded-xl bg-black/[0.05] dark:bg-white/[0.07]">
            {[['long', 'Buy / Long', '--apple-green'], ['short', 'Sell / Short', '--apple-red']].map(([v, label, c]) => (
              <button key={v} type="button" role="radio" aria-checked={side === v} onClick={edit(() => setSide(v))}
                className={`rounded-[9px] min-h-[40px] text-[13px] font-semibold transition-colors cursor-pointer ${focusRing}`}
                style={side === v ? { background: `var(${c})`, color: 'white' } : { color: `var(${c})` }}>{label}</button>
            ))}
          </div>

          <div className="space-y-0.5">
            <Row label="Available to trade" title="Free collateral for this side">
              {info ? fmtUsd(availableUsd(info, side)) : enabled && !infoError ? <span className="text-apple-dim">Loading…</span> : '—'}
            </Row>
            <Row label={info ? `Buying power · ${info.leverage}×` : 'Buying power'}>{info ? fmtUsd(bp, { digits: 0 }) : '—'}</Row>
            <Row label="Position">
              {pos ? (
                <span className={String(pos.side).toLowerCase() === 'short' ? 'text-apple-red' : 'text-apple-green'}>
                  {String(pos.side).toUpperCase()} {fmtSize(Math.abs(Number(pos.size)))} @ {fmtPx(Number(pos.entry))}
                </span>
              ) : <span className="text-apple-dim">None</span>}
            </Row>
            {hint && (
              <p className="flex items-center gap-1.5 text-[11px] text-apple-dim pt-0.5">
                <Info size={12} aria-hidden="true" /> {mode} {info.leverage}× now · {hint}
              </p>
            )}
          </div>

          {type === 'limit' && (
            <div>
              <label htmlFor="order-limit-px" className="text-[11px] font-medium text-apple-muted">Limit price</label>
              <div className={`${field} mt-1`} style={errBorder(fieldError('price'))}>
                <span className="text-apple-dim text-sm" aria-hidden="true">$</span>
                <input id="order-limit-px" ref={priceInput} type="text" inputMode="decimal" autoComplete="off" value={priceRaw}
                  onChange={(e) => edit(setPriceRaw)(e.target.value)} placeholder={mark ? String(roundPx(mark, szDecimals)) : '0.00'}
                  className={input} aria-invalid={Boolean(fieldError('price'))} aria-describedby="order-limit-px-err" />
                <button type="button" disabled={!mark} onClick={() => { edit(setPriceRaw)(String(roundPx(mark, szDecimals))); priceInput.current?.focus(); }}
                  className={`shrink-0 rounded-full px-3 min-h-[32px] text-[11px] font-semibold text-apple-blue cursor-pointer disabled:opacity-40 hover:brightness-110 ${focusRing}`}
                  style={{ background: tint('--apple-blue', 12) }} aria-label="Use the mid price">Mid</button>
              </div>
              <FieldError id="order-limit-px-err" text={fieldError('price')} />
            </div>
          )}

          <div>
            <div className="flex items-center justify-between">
              <label htmlFor="order-size" className="text-[11px] font-medium text-apple-muted">Size</label>
              <span className="text-[11px] text-apple-dim font-mono tabular-nums" aria-live="polite">
                {parsed && Number.isFinite(parsed.size) && parsed.size > 0
                  ? (unit === 'usd' ? `≈ ${fmtSize(parsed.size)} ${coin}` : `≈ ${fmtUsd(parsed.usd)}`)
                  : ' '}
              </span>
            </div>
            <div className={`${field} mt-1 pr-1`} style={errBorder(fieldError('size'))}>
              {unit === 'usd' && <span className="text-apple-dim text-sm" aria-hidden="true">$</span>}
              <input id="order-size" type="text" inputMode="decimal" autoComplete="off" value={sizeRaw}
                onChange={(e) => edit(setSizeRaw)(e.target.value)} onBlur={() => sizeRaw && setTouched(true)} placeholder="0"
                className={input} aria-label={`Size in ${unit === 'usd' ? 'USD' : coin}`} aria-invalid={Boolean(fieldError('size'))} aria-describedby="order-size-err" />
              <Segmented size="sm" label="Size unit" value={unit} onChange={switchUnit} options={[{ value: 'usd', label: 'USD' }, { value: 'coin', label: coin }]} />
            </div>
            <div className="mt-2">
              <div className="h-1 rounded-full overflow-hidden" style={{ background: tint('--apple-muted', 14) }} aria-hidden="true">
                <div className="h-full rounded-full transition-[width] duration-150" style={{ width: `${sizePct}%`, background: `var(${tone})` }} />
              </div>
              <div className="grid grid-cols-4 gap-1.5 mt-2">
                {SIZE_PCTS.map((pct) => (
                  <button key={pct} type="button" onClick={() => pickPct(pct)} disabled={!info || !px}
                    className={`rounded-full min-h-[40px] sm:min-h-[28px] text-[11px] font-semibold font-mono tabular-nums text-apple-muted hover:text-apple-text cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed ${focusRing}`}
                    style={{ background: tint('--apple-muted', Math.abs(sizePct - pct) < 0.5 ? 22 : 10) }}
                    aria-label={`${pct}% of ${reduceOnly ? 'your position' : 'buying power'}`}>{pct}%</button>
                ))}
              </div>
            </div>
            <FieldError id="order-size-err" text={fieldError('size')} />
          </div>

          <div className="flex items-center gap-x-4 gap-y-0 flex-wrap text-[12px] text-apple-text">
            <label className="inline-flex items-center gap-2 min-h-[40px] sm:min-h-[28px] cursor-pointer">
              <input type="checkbox" checked={reduceOnly} onChange={(e) => edit(setReduceOnly)(e.target.checked)} className={`w-4 h-4 accent-[var(--apple-blue)] ${focusRing}`} />
              Reduce only
            </label>
            <label className={`inline-flex items-center gap-2 min-h-[40px] sm:min-h-[28px] ${reduceOnly ? 'opacity-50 cursor-not-allowed' : 'cursor-pointer'}`}
              title={reduceOnly ? 'TP/SL cannot be attached to a reduce-only order' : undefined}>
              <input type="checkbox" checked={tpOn} disabled={reduceOnly} onChange={(e) => edit(setTpslOn)(e.target.checked)} className={`w-4 h-4 accent-[var(--apple-blue)] ${focusRing}`} />
              Take profit / Stop loss
            </label>
          </div>

          {tpOn && (
            <div className="rounded-2xl p-3 space-y-2" style={{ background: tint('--apple-blue', 6) }}>
              <LevelField key={`sl-${side}`} kind="sl" p={levelRef} touch idPrefix="order" value={levels.sl}
                onChange={(v) => edit(setLevels)((d) => ({ ...d, sl: v }))} error={px ? fieldError('sl') : null} />
              <LevelField key={`tp-${side}`} kind="tp" p={levelRef} touch idPrefix="order" value={levels.tp}
                onChange={(v) => edit(setLevels)((d) => ({ ...d, tp: v }))} error={px ? fieldError('tp') : null} />
              <p className="text-[11px] text-apple-dim leading-snug">
                Loss/Gain % from the {type === 'limit' ? 'limit' : 'current'} price, before leverage. TP/SL cover the whole position once the order fills.
              </p>
            </div>
          )}

          <div className="mt-auto pt-3 border-t border-black/[0.06] dark:border-white/[0.08] space-y-0.5">
            <Row label="Order value">{preview ? fmtUsd(preview.notional) : '—'}</Row>
            <Row label="Margin required">{preview ? fmtUsd(preview.margin) : '—'}</Row>
            <Row label="Liq. price (est.)" title="Rough cross-margin estimate from your free collateral; other positions move it">
              {preview?.liq ? fmtPx(preview.liq) : preview ? <span className="text-apple-dim">None</span> : '—'}
            </Row>
            {tpOn && (
              <>
                <Row label="PnL at take-profit">{preview?.tpPnl != null ? <span className={signClass(preview.tpPnl)}>{fmtUsd(preview.tpPnl, { sign: true })}</span> : '—'}</Row>
                <Row label="PnL at stop-loss">{preview?.slPnl != null ? <span className={signClass(preview.slPnl)}>{fmtUsd(preview.slPnl, { sign: true })}</span> : '—'}</Row>
              </>
            )}
            <p className="text-[10px] text-apple-dim pt-1">
              {type === 'market' ? 'Market orders fill immediately (IOC) within your max slippage.' : tif === 'Alo' ? 'Post-only: rejected if it would fill immediately.' : 'Rests on the book until filled or cancelled.'}
            </p>
          </div>

          <div>
            <button type="submit" disabled={!info || !canWrite || busy === 'order' || (touched && invalid)}
              className={`w-full inline-flex items-center justify-center gap-2 rounded-full min-h-[46px] text-[14px] font-semibold text-white tabular-nums cursor-pointer transition-[filter,opacity] hover:brightness-110 active:brightness-95 disabled:opacity-45 disabled:cursor-not-allowed disabled:hover:brightness-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-apple-blue`}
              style={{ background: `var(${tone})` }}>
              {busy === 'order' && <Loader2 size={16} className="animate-spin" aria-hidden="true" />}
              {submitText}
            </button>
            <FieldError text={serverError?.field === 'submit' ? serverError.text : null} />
            {infoError && enabled && !serverError && <p role="alert" className="mt-1 text-[11px] text-apple-red">{infoError}</p>}
            {message && (
              <div className="mt-1.5 space-y-1" aria-live="polite">
                <p role="status" className="text-[12px] text-apple-green">{message.text}</p>
                {message.warning && <p role="note" className="text-[11px] leading-snug" style={{ color: 'var(--apple-orange)' }}>{message.warning}</p>}
              </div>
            )}
          </div>
        </fieldset>
      </form>
    </Card>
  );
}
