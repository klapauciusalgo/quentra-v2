import React, { useEffect, useState } from 'react';
import { Bot, Check, ChevronRight, RefreshCw, X } from 'lucide-react';
import { tint } from '../portfolio/ui';
import { openResult, sideText, tfText } from '../../utils/algoOverlay';
import { formatUtcPlus7Time } from '../../utils/chartTime';
import { changeClass, fmtChange, fmtMarketPrice } from '../../utils/markets';
import { Sheet } from './parts';
import { fetchAlgos } from './useAlgo';

const ring = 'focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue';
const day = (t) => formatUtcPlus7Time(t).split(',')[0];

function Tag({ tone, children, title }) {
  return <span title={title} className="rounded-md px-1.5 py-0.5 text-[11px] font-semibold whitespace-nowrap" style={{ color: `var(${tone})`, background: tint(tone, 12) }}>{children}</span>;
}

/** Opens the list of algos; shows which one is on the chart. */
export function AlgoButton({ algo, onOpen }) {
  const on = Boolean(algo.id);
  return (
    <button type="button" onClick={onOpen} aria-haspopup="dialog" aria-label={algo.data ? `Algo on the chart: ${algo.data.algo.name}. Change` : 'Show an algo on the chart'}
      className={`inline-flex items-center justify-center gap-1.5 rounded-lg px-0 sm:px-2.5 min-h-[36px] sm:min-h-[30px] text-[12px] font-semibold cursor-pointer border ${ring} ${on ? 'text-apple-blue border-transparent' : 'text-apple-text border-black/[0.08] dark:border-white/[0.1]'}`}
      style={on ? { background: tint('--apple-blue', 12) } : undefined}>
      <Bot className="hidden sm:block w-3.5 h-3.5" aria-hidden="true" />Algo
    </button>
  );
}

/** One algo at a time: two sets of trades on one chart cannot be told apart. */
export function AlgoPicker({ algo, base, onClose }) {
  const [list, setList] = useState(null);
  const [error, setError] = useState(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const ctrl = new AbortController();
    setError(null);
    fetchAlgos(ctrl.signal).then(setList).catch((e) => { if (!ctrl.signal.aborted) setError(e instanceof TypeError ? 'No connection to the server.' : e.message); });
    return () => ctrl.abort();
  }, [attempt]);
  const choose = (id) => { algo.choose(id); onClose(); };
  const row = `w-full flex items-center gap-3 px-3 py-2.5 min-h-[56px] rounded-xl text-left cursor-pointer hover:bg-black/[0.035] dark:hover:bg-white/[0.05] ${ring}`;
  return (
    <Sheet title="Show an algo on the chart" onClose={onClose}>
      <p className="px-4 pb-2.5 text-[12px] leading-[17px] text-apple-muted">See where an algo would have traded {base}. This is for viewing only: it sends no notifications and places no orders.</p>
      <div className="flex-1 min-h-0 overflow-y-auto overscroll-contain px-2 pb-3">
        {!list && !error && Array.from({ length: 7 }, (_, i) => <div key={i} className="h-12 my-2 mx-1 rounded-xl animate-pulse motion-reduce:animate-none" style={{ background: tint('--apple-muted', 8) }} />)}
        {error && (
          <div role="alert" className="px-4 py-8 text-center text-[13px] text-apple-muted">
            <p>{error}</p>
            <button type="button" onClick={() => setAttempt((n) => n + 1)} className={`mt-3 rounded-lg px-3 py-1.5 font-semibold text-apple-blue cursor-pointer ${ring}`}>Try again</button>
          </div>
        )}
        {list && algo.id && (
          <button type="button" className={row} onClick={() => choose(null)}>
            <span className="grid place-items-center w-5 text-apple-muted"><X className="w-4 h-4" aria-hidden="true" /></span>
            <span className="text-[13px] font-semibold text-apple-text">Remove from chart</span>
          </button>
        )}
        {list?.map((a) => (
          <button key={a.id} type="button" className={row} aria-pressed={a.id === algo.id} onClick={() => choose(a.id)} style={a.id === algo.id ? { background: tint('--apple-blue', 10) } : undefined}>
            <span className="grid place-items-center w-5 shrink-0 text-apple-blue">{a.id === algo.id && <Check className="w-4 h-4" aria-hidden="true" />}</span>
            <span className="min-w-0 flex-1">
              <span className="block text-[13px] font-semibold text-apple-text">{a.name}</span>
              <span className="block text-[12px] text-apple-muted truncate">{a.about}</span>
            </span>
            {a.experimental && <Tag tone="--apple-muted">Experimental</Tag>}
            <Tag tone={a.direction === 'SHORT' ? '--apple-orange' : '--apple-blue'}>{sideText(a.direction)}</Tag>
            <span className="w-8 text-right text-[12px] font-mono text-apple-muted">{tfText(a.timeframe)}</span>
          </button>
        ))}
      </div>
    </Sheet>
  );
}

/** What the algo did on this coin, in one line above the chart. `onShow(trade)` moves the chart there; it reaches back to `oldest`. */
export function AlgoStrip({ algo, base, price, decimals, oldest, onShow }) {
  const [listing, setListing] = useState(false);
  const d = algo.data;
  useEffect(() => { setListing(false); }, [algo.id, base]);
  if (!algo.id) return null;
  const remove = (
    <button type="button" onClick={() => algo.choose(null)} aria-label="Remove algo from chart" title="Remove from chart"
      className={`ml-auto grid place-items-center shrink-0 w-10 h-10 sm:w-7 sm:h-7 -my-1 rounded-lg text-apple-muted hover:text-apple-text cursor-pointer ${ring}`}><X className="w-3.5 h-3.5" aria-hidden="true" /></button>
  );
  const box = 'flex items-center gap-x-3 gap-y-1 rounded-xl pl-3 pr-1 py-1.5 text-[12px] bg-black/[0.03] dark:bg-white/[0.05]';
  if (!d) {
    return (
      <div className={box} role={algo.error ? 'alert' : 'status'}>
        {algo.error ? <><span className="text-apple-orange">{algo.error}</span><button type="button" onClick={algo.retry} className={`rounded-lg px-1.5 font-semibold text-apple-blue cursor-pointer ${ring}`}>Try again</button></>
          : <span className="flex items-center gap-2 text-apple-muted"><RefreshCw className="w-3.5 h-3.5 animate-spin motion-reduce:animate-none" aria-hidden="true" />Calculating on {base}…</span>}
        {remove}
      </div>
    );
  }
  const s = d.summary, running = openResult(d.open, price), own = d.source === 'published';
  return (
    <div className={box}>
      <div className="flex items-center gap-x-3 gap-y-1 flex-wrap min-w-0">
        <span className="font-semibold text-apple-text whitespace-nowrap">{d.algo.name} <span className="font-normal text-apple-muted">{tfText(d.algo.timeframe)} · {sideText(d.algo.direction)}</span></span>
        {own ? <Tag tone="--apple-green" title="The published trades of the live algo">Live algo</Tag>
          : <Tag tone="--apple-orange" title={`The rules were made for BTC and ETH and have not been tested on ${base}. Calculated for this chart, not saved.`}>Preview, not tested on {base}</Tag>}
        {d.missing ? <span className="text-apple-orange">{d.missing}</span> : (
          <>
            <button type="button" onClick={() => setListing(true)} disabled={!s.trades} aria-haspopup="dialog"
              className={`inline-flex items-center gap-1.5 rounded-md min-h-[32px] sm:min-h-0 text-left text-apple-muted enabled:hover:text-apple-text enabled:cursor-pointer ${ring}`}>
              <span>{s.trades ? <>{s.trades} {s.trades === 1 ? 'trade' : 'trades'} · {Math.round(s.win_rate)}% won · <span className={`font-mono font-semibold ${changeClass(s.total)}`}>{fmtChange(s.total)}</span></> : 'No closed trades'}{d.since ? ` since ${day(d.since)}` : ''}</span>
              {s.trades > 0 && <ChevronRight className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />}
            </button>
            <span className={`text-apple-muted ${d.open ? '' : 'hidden sm:inline'}`}>{d.open ? <>{sideText(d.open.side)} now <span className={`font-mono font-semibold ${changeClass(running)}`}>{fmtChange(running)}</span></> : 'No open position'}</span>
          </>
        )}
        {algo.error && <span role="status" className="text-apple-orange">Not updated: {algo.error}</span>}
      </div>
      {remove}
      {listing && <TradeList data={d} base={base} decimals={decimals} oldest={oldest} onShow={(t) => { setListing(false); onShow(t); }} onClose={() => setListing(false)} />}
    </div>
  );
}

const PAGE = 100;
function TradeList({ data: d, base, decimals, oldest, onShow, onClose }) {
  const [shown, setShown] = useState(PAGE);
  return (
    <Sheet title={`${d.algo.name} on ${base}`} onClose={onClose}>
      <p className="px-4 pb-2.5 text-[12px] leading-[17px] text-apple-muted">
        Newest first. Choose a trade to see it on the chart. Fees of 0.18% per trade are included and the total compounds every trade. {d.source === 'preview' ? 'Calculated for this chart and not saved.' : 'Published trades of the live algo.'}
      </p>
      <ul className="flex-1 min-h-0 overflow-y-auto overscroll-contain px-2 pb-4">
        {d.trades.slice(-shown).reverse().map((t) => (
          <li key={`${t.entry_t}${t.side}`} className="border-t border-black/[0.06] dark:border-white/[0.08]">
            <button type="button" onClick={() => onShow(t)} disabled={t.entry_t < oldest} title={t.entry_t < oldest ? 'Too far back for this timeframe. Choose a larger one.' : undefined}
              className={`w-full flex items-center justify-between gap-3 px-2 py-2.5 rounded-xl text-left enabled:cursor-pointer enabled:hover:bg-black/[0.035] dark:enabled:hover:bg-white/[0.05] ${ring}`}>
            <span className="min-w-0">
              <span className="block text-[13px] font-medium text-apple-text">{sideText(t.side)} <span className="font-mono tabular-nums">{fmtMarketPrice(t.entry, decimals)} → {fmtMarketPrice(t.exit, decimals)}</span></span>
              <span className="block text-[12px] text-apple-muted">{formatUtcPlus7Time(t.entry_t)} to {formatUtcPlus7Time(t.exit_t)} WIB</span>
            </span>
            <span className="text-right shrink-0">
              <span className={`block font-mono tabular-nums text-[13px] font-semibold ${changeClass(t.net)}`}>{fmtChange(t.net)}</span>
              <span className="block text-[12px] text-apple-muted">{t.reason}</span>
            </span>
            </button>
          </li>
        ))}
        {shown < d.trades.length && <li className="pt-2 text-center"><button type="button" onClick={() => setShown((n) => n + PAGE)} className={`rounded-lg px-3 min-h-[40px] text-[13px] font-semibold text-apple-blue cursor-pointer ${ring}`}>Show more</button></li>}
      </ul>
    </Sheet>
  );
}

/** Tooltip lines for a candle where the algo entered or left. */
export function AlgoEvent({ event, decimals }) {
  return (
    <>
      {event.exit && (
        <span className="block text-[12px] leading-[17px] text-apple-text">
          <span className="font-semibold">Exit</span> {event.exit.reason} <span className={`font-mono font-semibold ${changeClass(event.exit.net)}`}>{fmtChange(event.exit.net)}</span>
        </span>
      )}
      {event.entry && (
        <span className="block text-[12px] leading-[17px] text-apple-text"><span className="font-semibold">{sideText(event.entry.side)} entry</span> <span className="font-mono">{fmtMarketPrice(event.entry.entry, decimals)}</span></span>
      )}
    </>
  );
}
