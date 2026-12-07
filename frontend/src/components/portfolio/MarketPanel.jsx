import React, { useEffect, useRef, useState } from 'react';
import { fmtBookPx, fmtBookSz, fmtTradeTime, sizeDecimals, tickDecimals, tickOptions } from '../../utils/orderbook';
import { Segmented, tint } from './ui';

const MIN_LEVELS = 11; // rows per side when the card has no extra height
const MAX_LEVELS = 20; // Hyperliquid sends 20 levels per side
const ROW_H = 22; // px; fixed so the card never jumps
const HEAD_H = 20; // column header
const MID_H = ROW_H + 10; // spread row incl. margins
const COL_TITLE_H = 32; // xl column title row (title + controls)
const bodyHeight = (levels) => HEAD_H + levels * 2 * ROW_H + MID_H;
// Rows per side that fit in `h` px (the card stretches to the order panel's height).
const levelsFor = (h) => Math.max(MIN_LEVELS, Math.min(MAX_LEVELS, Math.floor((h - HEAD_H - MID_H) / (2 * ROW_H))));

const STATUS = {
  live: { tone: '--apple-green', label: 'Live' },
  connecting: { tone: '--apple-orange', label: 'Connecting…' },
  error: { tone: '--apple-red', label: 'Reconnecting…' },
};

function StatusDot({ status }) {
  const s = STATUS[status] || STATUS.connecting;
  return (
    <span className="inline-flex items-center gap-1.5 text-[11px] text-apple-dim whitespace-nowrap" role="status" aria-live="polite">
      <span className={`w-1.5 h-1.5 rounded-full ${status === 'live' ? '' : 'animate-pulse'}`} style={{ background: `var(${s.tone})` }} aria-hidden="true" />
      {s.label}
    </span>
  );
}

const rowBtn = 'relative grid grid-cols-[1fr_1fr_1fr] items-center w-full px-2 text-[12px] font-mono tabular-nums cursor-pointer rounded-md hover:bg-black/[0.04] dark:hover:bg-white/[0.06] focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue';

function BookRow({ level, side, maxTotal, tick, szDec, onPick }) {
  const tone = side === 'ask' ? '--apple-red' : '--apple-green';
  if (!level) return <div style={{ height: ROW_H }} aria-hidden="true" />;
  const w = maxTotal > 0 ? Math.min(100, (level.total / maxTotal) * 100) : 0;
  const px = fmtBookPx(level.px, tick);
  return (
    <button type="button" className={rowBtn} style={{ height: ROW_H }} onClick={() => onPick?.(level.px)}
      aria-label={`${side === 'ask' ? 'Ask' : 'Bid'} ${px}, size ${fmtBookSz(level.sz, szDec)}. Use this price`}>
      <span className="absolute inset-y-[2px] right-0 rounded-sm pointer-events-none" style={{ width: `${w}%`, background: tint(tone, 14) }} aria-hidden="true" />
      <span className="relative text-left" style={{ color: `var(${tone})` }}>{px}</span>
      <span className="relative text-right text-apple-text">{fmtBookSz(level.sz, szDec)}</span>
      <span className="relative text-right text-apple-muted">{fmtBookSz(level.total, szDec)}</span>
    </button>
  );
}

function Header({ cols }) {
  return (
    <div className="grid grid-cols-[1fr_1fr_1fr] px-2 pb-1 text-[10px] font-semibold uppercase tracking-wide text-apple-dim">
      {cols.map((c, i) => <span key={c} className={i === 0 ? 'text-left' : 'text-right'}>{c}</span>)}
    </div>
  );
}

function OrderBook({ coin, market, tick, fine, levels: LEVELS, onPickPrice }) {
  const asks = (market.asks || []).slice(0, LEVELS);
  const bids = (market.bids || []).slice(0, LEVELS);
  const maxTotal = Math.max(asks[asks.length - 1]?.total || 0, bids[bids.length - 1]?.total || 0);
  // Asks render top-down from the worst shown level to the best (next to the spread).
  const askRows = Array.from({ length: LEVELS }, (_, i) => asks[LEVELS - 1 - i] || null);
  const bidRows = Array.from({ length: LEVELS }, (_, i) => bids[i] || null);
  const midDec = tickDecimals(fine) + 1; // mid of two prices needs one more decimal
  const empty = !asks.length && !bids.length;
  const szDec = sizeDecimals(coin);

  return (
    <div>
      <Header cols={['Price', `Size (${coin})`, `Total (${coin})`]} />
      <div className="relative">
        {askRows.map((l, i) => <BookRow key={`a${i}`} level={l} side="ask" maxTotal={maxTotal} tick={tick} szDec={szDec} onPick={onPickPrice} />)}
        <div className="flex items-center justify-between gap-2 px-2 my-[5px] rounded-lg text-[12px] font-mono tabular-nums"
          style={{ height: ROW_H, background: tint('--apple-muted', 8) }}>
          {market.mid != null ? (
            <button type="button" className="font-semibold text-apple-text cursor-pointer hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue rounded"
              onClick={() => onPickPrice?.(Number(market.mid.toFixed(midDec)))} aria-label="Use the mid price">
              {fmtBookPx(Number(market.mid.toFixed(midDec)), 10 ** -midDec)}
            </button>
          ) : <span className="text-apple-dim">—</span>}
          <span className="text-apple-dim text-[11px] whitespace-nowrap">
            Spread {market.spread != null ? fmtBookPx(market.spread, fine) : '—'}
            {market.spreadPct != null && ` · ${market.spreadPct.toFixed(3)}%`}
          </span>
        </div>
        {bidRows.map((l, i) => <BookRow key={`b${i}`} level={l} side="bid" maxTotal={maxTotal} tick={tick} szDec={szDec} onPick={onPickPrice} />)}
        {empty && (
          <div className="absolute inset-0 flex items-center justify-center pointer-events-none">
            <span className="text-[12px] text-apple-dim">{market.status === 'error' ? 'Order book unavailable, reconnecting…' : 'Loading order book…'}</span>
          </div>
        )}
      </div>
    </div>
  );
}

function Trades({ coin, market, fine, levels, onPickPrice }) {
  const trades = (market.trades || []).slice(0, levels * 2 + 1);
  const szDec = sizeDecimals(coin);
  return (
    <div>
      <Header cols={['Price', `Size (${coin})`, 'Time']} />
      <div className="overflow-y-auto" style={{ height: bodyHeight(levels) - HEAD_H }}>
        {trades.length === 0 && (
          <div className="h-full flex items-center justify-center text-[12px] text-apple-dim">
            {market.status === 'error' ? 'Trades unavailable, reconnecting…' : 'Waiting for trades…'}
          </div>
        )}
        {trades.map((t) => {
          const tone = t.side === 'buy' ? '--apple-green' : '--apple-red';
          const px = fmtBookPx(t.px, fine);
          return (
            <button key={t.id || `${t.time}-${t.px}-${t.sz}`} type="button" className={rowBtn} style={{ height: ROW_H }} onClick={() => onPickPrice?.(t.px)}
              aria-label={`${t.side === 'buy' ? 'Buy' : 'Sell'} ${px}, size ${fmtBookSz(t.sz, szDec)}. Use this price`}>
              <span className="text-left" style={{ color: `var(${tone})` }}>{px}</span>
              <span className="text-right text-apple-text">{fmtBookSz(t.sz, szDec)}</span>
              <span className="text-right text-apple-muted">{fmtTradeTime(t.time)}</span>
            </button>
          );
        })}
      </div>
    </div>
  );
}

/**
 * Order book + recent trades for the manual trading panel. Pure view: the
 * dashboard owns the `useHlMarket` subscription and passes its value in.
 * Clicking any price calls `onPickPrice(px)`.
 */
export default function MarketPanel({ coin = 'BTC', network = 'testnet', market, onPickPrice }) {
  const [tab, setTab] = useState('book');
  const m = market || { bids: [], asks: [], trades: [], status: 'connecting' };
  const ticks = m.ticks || tickOptions(coin);
  const tick = m.tick ?? ticks[0];

  // Fill whatever height the card gets (it stretches next to a tall order
  // panel) with more book levels instead of leaving empty space.
  const bodyRef = useRef(null);
  const [levels, setLevels] = useState(MIN_LEVELS);
  useEffect(() => {
    const el = bodyRef.current;
    if (!el || typeof ResizeObserver === 'undefined') return undefined;
    const xl = window.matchMedia('(min-width: 1280px)');
    // On wide screens each column has its own title row above the table.
    const fit = () => setLevels(levelsFor(el.clientHeight - (xl.matches ? COL_TITLE_H : 0)));
    const ro = new ResizeObserver(fit);
    xl.addEventListener?.('change', fit);
    ro.observe(el);
    return () => { ro.disconnect(); xl.removeEventListener?.('change', fit); };
  }, []);

  const grouping = typeof m.setTick === 'function' && (
    <label className={`items-center gap-1 text-[11px] text-apple-dim ${tab === 'book' ? 'inline-flex' : 'hidden xl:inline-flex'}`}>
      <span className="sr-only">Price grouping</span>
      <select value={tick} onChange={(e) => m.setTick(Number(e.target.value))}
        className="rounded-lg bg-black/[0.05] dark:bg-white/[0.07] text-apple-text text-[11px] font-mono px-1.5 py-1 cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue"
        aria-label="Price grouping">
        {ticks.map((t) => <option key={t} value={t}>{t}</option>)}
      </select>
    </label>
  );
  const colTitle = 'hidden xl:flex items-center justify-between gap-2 text-[12px] font-semibold text-apple-text';

  return (
    <div className="min-w-0 flex flex-col flex-1">
      <div className="flex items-center justify-between gap-2 mb-3 flex-wrap xl:hidden">
        <Segmented size="sm" label="Market data" value={tab} onChange={setTab}
          options={[{ value: 'book', label: 'Order book' }, { value: 'trades', label: 'Trades' }]} />
        <div className="flex items-center gap-2">
          {grouping}
          <StatusDot status={m.status} />
        </div>
      </div>
      {/* Wide screens: book and trades side by side; narrower: tabs. */}
      <div ref={bodyRef} className="relative flex-1 min-h-[var(--book-min)] xl:min-h-[var(--book-min-xl)]"
        style={{ '--book-min': `${bodyHeight(MIN_LEVELS)}px`, '--book-min-xl': `${bodyHeight(MIN_LEVELS) + COL_TITLE_H}px` }}>
        <div className="absolute inset-0 overflow-hidden grid grid-cols-1 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)] xl:gap-6">
          <div className={tab === 'book' ? 'min-w-0' : 'hidden xl:block min-w-0'}>
            <div className={colTitle} style={{ height: COL_TITLE_H - 6, marginBottom: 6 }}>
              <span>Order book</span>
              <span className="flex items-center gap-2 font-normal">{grouping}<StatusDot status={m.status} /></span>
            </div>
            <OrderBook coin={coin} market={m} tick={tick} fine={ticks[0]} levels={levels} onPickPrice={onPickPrice} />
          </div>
          <div className={tab === 'trades' ? 'min-w-0' : 'hidden xl:block min-w-0 xl:border-l xl:border-black/[0.06] xl:dark:border-white/[0.08] xl:pl-6'}>
            <div className={colTitle} style={{ height: COL_TITLE_H - 6, marginBottom: 6 }}>
              <span>Recent trades</span>
            </div>
            <Trades coin={coin} market={m} fine={ticks[0]} levels={levels} onPickPrice={onPickPrice} />
          </div>
        </div>
      </div>
      <p className="mt-2 text-[10px] text-apple-dim">
        Hyperliquid {network === 'mainnet' ? 'mainnet' : 'testnet'} · click a price to use it
      </p>
    </div>
  );
}
