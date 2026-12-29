import React, { memo, useCallback, useDeferredValue, useEffect, useMemo, useRef, useState } from 'react';
import { AlertTriangle, ChevronDown, RefreshCw } from 'lucide-react';
import { tint } from '../portfolio/ui';
import {
  MARKET_TIMEFRAMES, changeClass, filterCoins, fmtChange, fmtMarketPrice, fmtVolume, guessDecimals, searchCoins, withLivePrice,
} from '../../utils/markets';
import { TODAY_HINT } from '../../utils/dayChange';
import { CoinLogo, FilterTabs, LiveBadge, SearchBox, Sheet, StarButton } from './parts';
import { MARKET_TOKENS } from './ScreenerTokens';
import { useFavorites, useMarketCoins } from './useMarkets';
import { MAX_BARS, useMarketCandles } from './useMarketCandles';
import { STEP } from '../../utils/drawings';
import { useDrawings } from './useDrawings';
import { useAlgo } from './useAlgo';
import { AlgoButton, AlgoPicker, AlgoStrip } from './AlgoTools';
import MarketChart, { MOVING_AVERAGES } from './MarketChart';

const ring = 'focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue';
const INTERVAL_KEY = 'quentra_market_interval';
const LIST_FILTERS = [
  { value: 'all', label: 'All' },
  { value: 'favorites', label: 'Favorites' },
  { value: 'gainers', label: 'Gainers' },
  { value: 'losers', label: 'Losers' },
];
const PAGE = 60;

const savedInterval = () => {
  try {
    const v = localStorage.getItem(INTERVAL_KEY);
    return MARKET_TIMEFRAMES.some((t) => t.id === v) ? v : '30m';
  } catch { return '30m'; }
};

const CoinRow = memo(function CoinRow({ symbol, base, price, change, volume, decimals, selected, onPick }) {
  return (
    <button type="button" data-symbol={symbol} aria-current={selected ? 'true' : undefined} onClick={() => onPick(symbol)}
      className={`w-full flex items-center gap-2.5 px-2.5 py-2 min-h-[52px] rounded-xl text-left cursor-pointer ${ring} ${selected ? '' : 'hover:bg-black/[0.035] dark:hover:bg-white/[0.05]'}`}
      style={selected ? { background: tint('--apple-blue', 10) } : undefined}>
      <CoinLogo base={base} />
      <span className="min-w-0">
        <span className="block text-[13px] font-semibold text-apple-text truncate">{base}</span>
        <span className="block text-[11px] font-mono tabular-nums text-apple-muted">{fmtVolume(volume)}</span>
      </span>
      <span className="ml-auto text-right font-mono tabular-nums">
        <span className="block text-[13px] font-medium text-apple-text">{fmtMarketPrice(price, decimals)}</span>
        <span className={`block text-[11px] font-medium ${changeClass(change)}`}>{fmtChange(change)}</span>
      </span>
    </button>
  );
});

function CoinList({ coins, count, delayed, error, onRetry, favorites, selected, onPick }) {
  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState('all');
  const [shown, setShown] = useState(PAGE);
  const scroller = useRef(null);
  const q = useDeferredValue(query);
  // A search looks through every coin, whatever the filter.
  const rows = useMemo(() => (q.trim() ? searchCoins(filterCoins(coins || [], 'all'), q) : filterCoins(coins || [], filter, favorites)), [coins, q, filter, favorites]);
  useEffect(() => { setShown(PAGE); scroller.current?.scrollTo(0, 0); }, [q, filter]);

  const empty = q.trim() ? `No USDT pair matches “${q.trim()}”.`
    : filter === 'favorites' ? 'No favorites yet. Open a coin and tap the star to add it.'
    : `No ${filter === 'losers' ? 'coins are down' : 'coins are up'} today.`;
  const onKeyDown = (e) => {
    if (e.key === 'Enter' && query.trim()) {
      const first = searchCoins(filterCoins(coins || [], 'all'), query)[0];
      if (first) onPick(first.symbol);
    } else if (e.key === 'ArrowDown') {
      e.preventDefault();
      scroller.current?.querySelector('button')?.focus();
    }
  };
  const onListKey = (e) => {
    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
    const next = e.target.closest('button')?.[e.key === 'ArrowDown' ? 'nextElementSibling' : 'previousElementSibling'];
    if (next) { e.preventDefault(); next.focus(); }
  };

  return (
    <div className="flex flex-col min-h-0 flex-1">
      <div className="p-3.5 pb-2.5 space-y-2.5">
        <SearchBox value={query} onChange={setQuery} count={count} onKeyDown={onKeyDown} />
        <FilterTabs label="Filter coins" value={q.trim() ? null : filter} onChange={(v) => { setQuery(''); setFilter(v); }} options={LIST_FILTERS} />
      </div>
      <div className="flex justify-between px-[18px] pb-1.5 text-[11px] text-apple-muted"><span>Coin / 24h volume</span><span title={TODAY_HINT}>Price / Today</span></div>
      {coins && delayed && <p role="status" className="px-[18px] pb-1.5 text-[11px] text-apple-orange">Prices are delayed. Retrying…</p>}
      <div ref={scroller} onKeyDown={onListKey} className="flex-1 min-h-0 overflow-y-auto overscroll-contain px-2 pb-2.5"
        onScroll={(e) => { const el = e.currentTarget; if (shown < rows.length && el.scrollHeight - el.scrollTop - el.clientHeight < 400) setShown((n) => n + PAGE); }}>
        {!coins && !error && Array.from({ length: 9 }, (_, i) => (
          <div key={i} className="h-11 my-2 mx-1 rounded-xl animate-pulse motion-reduce:animate-none" style={{ background: tint('--apple-muted', 8) }} />
        ))}
        {!coins && error && (
          <div role="alert" className="px-4 py-8 text-center text-[13px] text-apple-muted">
            <p>{error}</p>
            <button type="button" onClick={onRetry} className={`mt-3 rounded-lg px-3 py-1.5 font-semibold text-apple-blue cursor-pointer ${ring}`}>Try again</button>
          </div>
        )}
        {coins && rows.slice(0, shown).map((c) => (
          <CoinRow key={c.symbol} symbol={c.symbol} base={c.base} price={c.price} change={c.change} volume={c.volume} decimals={c.decimals}
            selected={c.symbol === selected} onPick={onPick} />
        ))}
        {coins && !rows.length && <p role="status" className="px-4 py-8 text-center text-[13px] text-apple-muted">{empty}</p>}
      </div>
    </div>
  );
}

const Stat = ({ label, value }) => (
  <div>
    <dt className="text-[11px] text-apple-muted">{label}</dt>
    <dd className="text-[12px] sm:text-[13px] font-medium font-mono tabular-nums text-apple-text whitespace-nowrap">{value}</dd>
  </div>
);

/** Chart of any Binance spot USDT pair, with the coin list beside it. */
export default function MarketsDashboard({ symbol, onSelectSymbol, isDark }) {
  const { data, error: listError, reload } = useMarketCoins();
  const [favorites, toggleFavorite] = useFavorites();
  const [interval, setInterval] = useState(savedInterval);
  const [averages, setAverages] = useState(() => new Set());
  const [fitSignal, setFitSignal] = useState(0);
  const [picking, setPicking] = useState(false);
  const { candles, loading, error, live, loadingOlder, loadOlder, retry } = useMarketCandles(symbol, interval);
  const drawing = useDrawings(symbol);
  const algo = useAlgo(symbol);
  const [choosingAlgo, setChoosingAlgo] = useState(false);
  const [shownTrade, setShownTrade] = useState(null);

  const listed = data?.coins.find((c) => c.symbol === symbol);
  const base = listed?.base || symbol.replace(/USDT$/, '');
  const coin = withLivePrice(listed, candles.at(-1)?.close);
  const price = coin?.price ?? candles.at(-1)?.close;
  // Until the list is in, read the decimals off the price itself.
  const decimals = listed?.decimals ?? guessDecimals(price);
  const label = MARKET_TIMEFRAMES.find((t) => t.id === interval).label;

  // The remembered coin can have left the list (delisted, or no longer offered): show BTC instead.
  const gone = Boolean(data?.coins.length) && !data.stale && !listed && symbol !== 'BTCUSDT';
  useEffect(() => { if (gone) onSelectSymbol('BTCUSDT'); }, [gone, onSelectSymbol]);

  const pick = useCallback((s) => { setPicking(false); onSelectSymbol(s); }, [onSelectSymbol]);
  const chooseInterval = (id) => { setInterval(id); try { localStorage.setItem(INTERVAL_KEY, id); } catch { /* storage blocked */ } };
  const toggleAverage = (n) => setAverages((prev) => { const next = new Set(prev); if (!next.delete(n)) next.add(n); return next; });
  const status = !candles.length ? null : error ? [false, 'Connection lost, retrying'] : live ? [true, 'Live from Binance'] : [true, 'Updates every 10 s'];
  const list = (
    <CoinList coins={data?.coins} count={data?.count} delayed={Boolean(listError || data?.stale)} error={listError} onRetry={reload} favorites={favorites} selected={symbol} onPick={pick} />
  );

  return (
    <div className={`${MARKET_TOKENS} lg:grid lg:grid-cols-[304px_minmax(0,1fr)] gap-4 lg:h-[clamp(640px,calc(100vh-170px),980px)]`}>
      <h1 className="sr-only">Markets</h1>
      <aside aria-label="Coins" className="hidden lg:flex apple-glass rounded-3xl overflow-hidden min-h-0">{list}</aside>

      <section aria-label={`${base} chart`} className="apple-glass rounded-3xl p-3 sm:p-5 flex flex-col gap-3 min-w-0 min-h-0">
        <div className="flex items-center gap-x-3 gap-y-2.5 flex-wrap">
          <button type="button" onClick={() => setPicking(true)} aria-haspopup="dialog" aria-label={`${base}/USDT. Choose another coin`}
            className={`lg:hidden flex items-center gap-2.5 rounded-xl pr-1.5 min-h-[44px] min-w-0 cursor-pointer ${ring}`}>
            <CoinLogo base={base} size={36} />
            <span className="text-[16px] font-semibold tracking-tight text-apple-text whitespace-nowrap">{base}<span className="max-[374px]:hidden font-medium text-apple-muted">/USDT</span></span>
            <ChevronDown className="w-4 h-4 text-apple-muted shrink-0" aria-hidden="true" />
          </button>
          <div className="hidden lg:flex items-center gap-2.5">
            <CoinLogo base={base} size={36} />
            <h2 className="text-[17px] font-semibold tracking-tight text-apple-text whitespace-nowrap">{base}<span className="font-medium text-apple-muted">/USDT</span></h2>
          </div>
          <StarButton symbol={symbol} base={base} active={favorites.has(symbol)} onToggle={toggleFavorite} />
          <div className="ml-auto sm:ml-0 flex flex-col items-end sm:flex-row sm:items-baseline sm:gap-2.5 font-mono tabular-nums">
            <span className="text-[18px] sm:text-[21px] leading-tight font-semibold text-apple-text">{fmtMarketPrice(price, decimals)}</span>
            {coin && <span className={`text-[12.5px] sm:text-[13px] font-medium ${changeClass(coin.change)}`}>{fmtChange(coin.change)}<span title={TODAY_HINT} className="ml-1 font-sans text-[11px] font-normal text-apple-muted">today</span></span>}
          </div>
          <dl className="w-full md:w-auto md:ml-auto flex justify-between md:gap-6">
            <Stat label="24h high" value={fmtMarketPrice(coin?.high, decimals)} />
            <Stat label="24h low" value={fmtMarketPrice(coin?.low, decimals)} />
            <Stat label="24h volume" value={fmtVolume(coin?.volume)} />
          </dl>
        </div>

        <div className="flex items-center justify-between gap-2.5 flex-wrap">
          <div role="group" aria-label="Timeframe" className="apple-segmented-container !flex w-full sm:w-auto">
            {MARKET_TIMEFRAMES.map((t) => (
              <button key={t.id} type="button" aria-pressed={interval === t.id} onClick={() => chooseInterval(t.id)}
                className={`apple-segmented-item flex-1 sm:flex-none min-h-[36px] sm:min-h-0 sm:!px-3 sm:!py-[5px] cursor-pointer ${ring} ${interval === t.id ? 'active' : ''}`}>{t.label}</button>
            ))}
          </div>
          <div className="grid grid-cols-7 w-full gap-1 sm:w-auto sm:flex sm:items-center sm:gap-1.5 sm:flex-wrap">
            <button type="button" aria-expanded={drawing.open} aria-controls="drawing-tools" onClick={drawing.toggleOpen}
              className={`sm:hidden rounded-lg min-h-[36px] text-[12px] font-semibold cursor-pointer border ${ring} ${drawing.open ? 'text-white bg-apple-blue border-transparent' : 'text-apple-text border-black/[0.08] dark:border-white/[0.1]'}`}>Draw</button>
            <AlgoButton algo={algo} onOpen={() => setChoosingAlgo(true)} />
            {MOVING_AVERAGES.map((n) => (
              <button key={n} type="button" aria-pressed={averages.has(n)} aria-label={`Moving average ${n}`} onClick={() => toggleAverage(n)}
                className={`rounded-lg sm:px-2.5 min-h-[36px] sm:min-h-[30px] text-[12px] font-medium cursor-pointer border ${ring} ${averages.has(n) ? 'text-apple-blue border-transparent' : 'text-apple-muted hover:text-apple-text border-black/[0.08] dark:border-white/[0.1]'}`}
                style={averages.has(n) ? { background: tint('--apple-blue', 12) } : undefined}>MA{n}</button>
            ))}
            <button type="button" aria-label="Fit view" onClick={() => setFitSignal((n) => n + 1)}
              className={`rounded-lg sm:px-2.5 min-h-[36px] sm:min-h-[30px] text-[12px] font-medium text-apple-muted hover:text-apple-text cursor-pointer border border-black/[0.08] dark:border-white/[0.1] ${ring}`}><span className="sm:hidden">Fit</span><span className="hidden sm:inline">Fit view</span></button>
            {status && <span className="hidden sm:inline-flex ml-1"><LiveBadge ok={status[0]} text={status[1]} /></span>}
          </div>
        </div>

        <AlgoStrip algo={algo} base={base} price={candles.at(-1)?.close} decimals={decimals} onShow={setShownTrade}
          oldest={candles.length ? candles.at(-1).time - MAX_BARS * STEP[interval] : 0} />

        <div className={`relative flex flex-col min-h-0 ${drawing.open ? 'h-[max(520px,calc(100dvh-300px))]' : 'h-[max(420px,calc(100dvh-400px))]'} sm:h-[max(420px,calc(100dvh-400px))] lg:h-auto lg:flex-1`}>
          <MarketChart viewKey={`${symbol}|${interval}`} candles={candles} base={base} decimals={decimals} isDark={isDark} averages={averages}
            fitSignal={fitSignal} onNeedOlder={loadOlder} label={`${base}/USDT ${label} candles with volume and RSI`} step={STEP[interval]} drawing={drawing} algo={algo.data} shownTrade={shownTrade} onTradeShown={() => setShownTrade(null)} />
          {loadingOlder && (
            <span role="status" className="absolute left-2 top-8 z-[4] rounded-full px-2.5 py-1 text-[11px] font-medium text-apple-muted bg-apple-surface border border-black/[0.08] dark:border-white/[0.1]">Loading older candles…</span>
          )}
          {!candles.length && (
            <div className="absolute inset-0 z-[4] grid place-items-center text-center" aria-busy={loading}>
              {loading ? (
                <p role="status" className="flex items-center gap-2 text-[13px] text-apple-muted"><RefreshCw className="w-4 h-4 animate-spin motion-reduce:animate-none" aria-hidden="true" />Loading {base} candles…</p>
              ) : (
                <div role="alert" className="max-w-xs px-4">
                  <AlertTriangle className="w-5 h-5 mx-auto text-apple-orange" aria-hidden="true" />
                  <p className="mt-2 text-[14px] font-semibold text-apple-text">The {base} chart could not be loaded</p>
                  <p className="mt-1 text-[13px] text-apple-muted">{error || 'Binance has no candles for this timeframe yet.'}</p>
                  <button type="button" onClick={retry} className={`mt-3 rounded-xl px-4 py-2 text-[13px] font-semibold text-white bg-apple-blue cursor-pointer ${ring}`}>Try again</button>
                </div>
              )}
            </div>
          )}
        </div>
        {status && <div className="sm:hidden"><LiveBadge ok={status[0]} text={status[1]} /></div>}
      </section>

      {choosingAlgo && <AlgoPicker algo={algo} base={base} onClose={() => setChoosingAlgo(false)} />}
      {picking && <Sheet title="Choose a coin" onClose={() => setPicking(false)}>{list}</Sheet>}
    </div>
  );
}
