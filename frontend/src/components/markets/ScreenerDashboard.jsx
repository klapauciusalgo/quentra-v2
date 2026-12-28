import React, { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react';
import { AlertTriangle, ArrowDown, ArrowUp, ChevronDown, RefreshCw, SlidersHorizontal } from 'lucide-react';
import { FILTERS } from '../../utils/markets';
import { tint } from '../portfolio/ui';
import { FilterTabs, LiveBadge, SearchBox } from './parts';
import { useFavorites, useMarketCoins } from './useMarkets';
import { useScreenerSettings } from './useScreenerSettings';
import ScreenerBreadth from './ScreenerBreadth';
import ScreenerCards from './ScreenerCards';
import { findBtc, isComplete, rsiColumnTf, withColumns } from './ScreenerConditions';
import { ActiveConditions, FilterBuilder } from './ScreenerFilters';
import { ScreenerList, ScreenerTable } from './ScreenerRows';
import {
  MIN_CARD_VOLUME, PAGE_SIZE, SORT_OPTIONS, activeSort, agoLabel, defaultDir, emptyState, isRsiPending, keepOrder,
  nextSort, pickHighlights, selectCoins,
} from './ScreenerLogic';
import { MARKET_TOKENS } from './ScreenerTokens';

const ring = 'focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue';
const softButton = `inline-flex items-center justify-center gap-1.5 min-h-[40px] rounded-xl px-4 text-[13px] font-semibold text-apple-text bg-black/[0.05] dark:bg-white/[0.08] hover:bg-black/[0.08] dark:hover:bg-white/[0.12] cursor-pointer ${ring}`;
const FILTER_OPTIONS = FILTERS.map((value) => ({ value, label: value[0].toUpperCase() + value.slice(1) }));

const phone = typeof window === 'undefined' ? null : window.matchMedia('(max-width: 767px)');
const watchPhone = (fn) => { phone.addEventListener('change', fn); return () => phone.removeEventListener('change', fn); };
const useIsPhone = () => useSyncExternalStore(watchPhone, () => phone.matches);

/** While the mouse or keyboard focus is on the rows, values update but the order stays. */
function useSteadyRows(rows, coins, viewKey) {
  const [pointer, setPointer] = useState(false);
  const [focus, setFocus] = useState(false);
  const shown = useRef({ viewKey: null, symbols: [] });
  const steady = (pointer || focus) && shown.current.viewKey === viewKey;
  const result = useMemo(() => (steady ? keepOrder(shown.current.symbols, coins) : rows), [steady, rows, coins]);
  useEffect(() => { shown.current = { viewKey, symbols: result.map((c) => c.symbol) }; }, [viewKey, result]);
  const hold = useMemo(() => ({
    onPointerEnter: (e) => { if (e.pointerType === 'mouse') setPointer(true); },
    onPointerLeave: () => setPointer(false),
    onFocus: (e) => setFocus(e.target.matches(':focus-visible')),
    onBlur: (e) => { if (!e.currentTarget.contains(e.relatedTarget)) setFocus(false); },
  }), []);
  // The rows can disappear (empty search, phone layout) without a leave or blur event.
  const empty = result.length === 0;
  useEffect(() => { if (empty) { setPointer(false); setFocus(false); } }, [empty]);
  return [result, hold];
}

function Skeleton() {
  const pulse = 'animate-pulse motion-reduce:animate-none';
  const bar = (cls) => <div className={`rounded-lg ${cls}`} style={{ background: tint('--apple-muted', 12) }} />;
  return (
    <div role="status" aria-label="Loading the screener" className="space-y-3.5">
      <div className={`flex gap-3 overflow-hidden sm:grid sm:grid-cols-2 lg:grid-cols-4 sm:gap-3.5 ${pulse}`}>
        {[0, 1, 2, 3].map((i) => (
          <div key={i} className="apple-glass rounded-[20px] p-4 h-[146px] w-[204px] shrink-0 sm:w-auto space-y-3">{bar('h-3 w-24')}{bar('h-7 w-28')}{bar('h-5 w-32')}</div>
        ))}
      </div>
      <div className={`apple-glass rounded-3xl p-4 ${pulse}`}>
        {bar('h-10 w-full mb-4')}
        {Array.from({ length: 10 }, (_, i) => (
          <div key={i} className="flex items-center gap-3 h-[54px]">
            <div className="w-[30px] h-[30px] rounded-full shrink-0" style={{ background: tint('--apple-muted', 12) }} />
            {bar('h-3.5 w-24')}<div className="flex-1" />{bar('h-3.5 w-20')}<div className="hidden md:block">{bar('h-3.5 w-40')}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

function ErrorState({ message, onRetry, loading }) {
  return (
    <div role="alert" className="apple-glass rounded-3xl p-6 sm:p-10 text-center max-w-xl mx-auto">
      <span className="mx-auto grid place-items-center w-11 h-11 rounded-full" style={{ background: tint('--apple-orange', 14) }}>
        <AlertTriangle className="w-5 h-5 text-apple-orange" aria-hidden="true" />
      </span>
      <h2 className="mt-3 text-[17px] font-semibold text-apple-text">Market data is unavailable</h2>
      <p className="mt-1 text-[13px] text-apple-muted">{message}</p>
      <button type="button" onClick={onRetry} disabled={loading} className="mt-5 inline-flex items-center gap-2 min-h-[40px] rounded-xl px-4 text-[13px] font-semibold text-white bg-[#0071E3] hover:opacity-90 disabled:opacity-60 cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue focus-visible:ring-offset-2 dark:focus-visible:ring-offset-black">
        <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin motion-reduce:animate-none' : ''}`} aria-hidden="true" />
        {loading ? 'Retrying…' : 'Try again'}
      </button>
    </div>
  );
}

function DelayBanner({ error, loading, onRetry }) {
  return (
    <div role="status" className="flex items-center gap-2.5 rounded-2xl pl-3.5 pr-1.5 py-1 min-h-[44px] text-[12.5px] text-apple-text" style={{ background: tint('--apple-orange', 14) }}>
      <AlertTriangle className="w-4 h-4 shrink-0 text-apple-orange" aria-hidden="true" />
      <span className="flex-1 min-w-0 py-1">{error ? `Refresh failed: ${error}` : 'Binance is slow to answer.'} Showing the last prices.</span>
      {error && (
        <button type="button" onClick={onRetry} disabled={loading} className={`shrink-0 min-h-[36px] px-3 rounded-xl font-semibold cursor-pointer hover:bg-black/[0.05] dark:hover:bg-white/[0.08] disabled:opacity-60 ${ring}`}>
          {loading ? 'Retrying…' : 'Try again'}
        </button>
      )}
    </div>
  );
}

/** Sorting on phones, where there are no column headers. */
function PhoneSort({ active, onSort }) {
  const asc = active?.dir === 'asc';
  const Arrow = asc ? ArrowUp : ArrowDown;
  return (
    <div className="flex items-center gap-2">
      <label className="relative flex-1 min-w-0">
        <span className="sr-only">Sort by</span>
        <select value={active?.key || ''} onChange={(e) => onSort({ key: e.target.value, dir: defaultDir(e.target.value) })}
          className={`appearance-none w-full h-11 pl-3 pr-9 rounded-xl bg-black/[0.05] dark:bg-white/[0.07] text-base text-apple-text cursor-pointer ${ring}`}>
          {!active && <option value="" disabled>Sort: best match</option>}
          {SORT_OPTIONS.map((o) => <option key={o.key} value={o.key} className="bg-apple-card">Sort: {o.label}</option>)}
        </select>
        <ChevronDown className="absolute right-3 top-1/2 -translate-y-1/2 w-4 h-4 text-apple-dim pointer-events-none" aria-hidden="true" />
      </label>
      <button type="button" disabled={!active} onClick={() => onSort(nextSort(active, active.key))}
        aria-label={`Sorted ${asc ? 'ascending' : 'descending'}. Reverse the order`}
        className={`grid place-items-center w-11 h-11 shrink-0 rounded-xl bg-black/[0.05] dark:bg-white/[0.07] text-apple-text cursor-pointer disabled:opacity-40 disabled:cursor-default ${ring}`}>
        <Arrow className="w-4 h-4" aria-hidden="true" />
      </button>
    </div>
  );
}

function Results({ data, onOpen }) {
  const [settings, update] = useScreenerSettings();
  const [building, setBuilding] = useState(false);
  const { ema, match, conditions, hideStocks } = settings;
  const isPhone = useIsPhone();
  const [favorites, toggleFavorite] = useFavorites();
  const [filter, setFilter] = useState('all');
  const [query, setQuery] = useState('');
  const [sort, setSort] = useState(null); // null = the filter's own order
  const [limit, setLimit] = useState(PAGE_SIZE);
  const countRef = useRef(null);
  const searchRef = useRef(null);
  const filterRef = useRef(null);

  const change = (setter) => (value) => { setter(value); setLimit(PAGE_SIZE); };
  const chooseFilter = change((value) => { setFilter(value); setSort(null); });
  const chooseSort = change(setSort);
  const search = change(setQuery);
  const configure = useCallback((patch) => { update(patch); setLimit(PAGE_SIZE); }, [update]);

  // The oversold and overbought tabs use the 4H RSI, so the column shows that one there.
  const rsiTf = filter === 'oversold' || filter === 'overbought' ? '4h' : rsiColumnTf(conditions);
  const btc = useMemo(() => findBtc(data.coins), [data.coins]);
  const coins = useMemo(() => withColumns(data.coins, { ema, rsiTf }).filter((c) => !hideStocks || !c.stock), [data.coins, ema, rsiTf, hideStocks]);
  const screen = useMemo(() => ({ match, conditions: conditions.filter(isComplete) }), [match, conditions]);
  const signalsPending = data.signals_as_of == null;

  const rsiPending = isRsiPending(data);
  const highlights = useMemo(() => pickHighlights(coins), [coins]);
  const selected = useMemo(() => selectCoins(coins, { filter, favorites, query, sort, screen, btc }), [coins, filter, favorites, query, sort, screen, btc]);
  const [rows, hold] = useSteadyRows(selected, coins, `${filter}|${query}|${sort?.key}|${sort?.dir}|${isPhone}|${ema}|${rsiTf}|${hideStocks}|${JSON.stringify(screen)}`);
  const active = activeSort(sort, filter, query);
  const visible = useMemo(() => rows.slice(0, limit), [rows, limit]);
  const empty = rows.length === 0 ? emptyState({ filter, query, rsiPending, screen, loading: signalsPending }) : null;

  const showMore = () => {
    setLimit(limit + PAGE_SIZE);
    if (limit + PAGE_SIZE >= rows.length) countRef.current?.focus(); // the button is about to go away
  };
  const runEmptyAction = () => {
    if (empty.action === 'clear') search('');
    else if (empty.action === 'conditions') configure({ conditions: [] });
    else chooseFilter('all');
    searchRef.current?.focus({ preventScroll: true });
  };
  const listProps = { rows: visible, favorites, onToggle: toggleFavorite, onOpen, hold };

  return (
    <>
      <ScreenerCards highlights={highlights} rsiPending={rsiPending} onOpen={onOpen} />

      <ScreenerBreadth coins={data.coins} ema={ema} onEma={(value) => configure({ ema: value })} loading={signalsPending} />

      <section aria-label="All coins" className="apple-glass rounded-3xl min-w-0 overflow-hidden">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-2.5 p-3 sm:p-4 sm:pb-2.5">
          <div className="flex flex-col sm:flex-row sm:items-center gap-2.5 min-w-0">
            <div className="max-sm:[&_button]:min-h-[40px] min-w-0">
              <FilterTabs value={filter} onChange={chooseFilter} options={FILTER_OPTIONS} label="Filter coins" />
            </div>
            <button ref={filterRef} type="button" aria-expanded={building} aria-controls="screener-builder" onClick={() => setBuilding(!building)}
              className={`${softButton} shrink-0 max-sm:min-h-[44px] sm:!min-h-[36px]`}>
              <SlidersHorizontal className="w-4 h-4" aria-hidden="true" />Conditions
              {screen.conditions.length > 0 && <span className="grid place-items-center min-w-[20px] h-5 px-1 rounded-full text-[11px] tabular-nums text-white bg-[#0071E3]">{screen.conditions.length}</span>}
              <ChevronDown className={`w-3.5 h-3.5 transition-transform motion-reduce:transition-none ${building ? 'rotate-180' : ''}`} aria-hidden="true" />
            </button>
          </div>
          <SearchBox value={query} onChange={search} count={coins.length} inputRef={searchRef}
            onKeyDown={(e) => { if (e.key === 'Escape') search(''); }} className="w-full lg:w-[280px] max-sm:h-11" />
        </div>

        {building
          ? <FilterBuilder id="screener-builder" settings={settings} update={configure} coins={coins} btc={btc} total={rows.length} onDone={() => { setBuilding(false); filterRef.current?.focus(); }} />
          : <ActiveConditions settings={settings} update={configure} />}
        {isPhone && <div className="px-3 pb-3"><PhoneSort active={active} onSort={chooseSort} /></div>}
        {signalsPending && (
          <p role="status" className="mx-3 sm:mx-4 mb-3 text-[12.5px] text-apple-muted">
            EMA data is loading ({data.signals_loaded ?? 0}%). This takes a few minutes after a server start.
          </p>
        )}

        {empty ? (
          <div className="px-4 py-14 text-center">
            <p className="text-[15px] font-semibold text-apple-text break-words">{empty.title}</p>
            <p className="mt-1 text-[13px] text-apple-muted">{empty.text}</p>
            {empty.action && <button type="button" onClick={runEmptyAction} className={`mt-4 ${softButton}`}>{{ clear: 'Clear search', conditions: 'Clear conditions', all: 'Show all coins' }[empty.action]}</button>}
          </div>
        ) : isPhone ? <ScreenerList {...listProps} /> : <ScreenerTable {...listProps} active={active} onSort={chooseSort} ema={ema} rsiTf={rsiTf} />}

        <div className={`flex flex-col items-center gap-2 px-4 ${empty ? '' : 'py-4 border-t border-apple-border'}`}>
          <p ref={countRef} tabIndex={-1} role="status" className={empty ? 'sr-only' : 'text-[12px] tabular-nums text-apple-muted outline-none'}>
            {empty ? empty.title : `Showing ${visible.length} of ${rows.length} ${rows.length === 1 ? 'coin' : 'coins'}`}
          </p>
          {visible.length < rows.length && <button type="button" onClick={showMore} className={`${softButton} max-sm:w-full max-sm:min-h-[44px]`}>Show more</button>}
        </div>
      </section>
    </>
  );
}

/** Screener: every Binance USDT pair in one sortable list (GET /api/markets/coins). */
export default function ScreenerDashboard({ onOpenCoin }) {
  const { data, error, loading, reload } = useMarketCoins({ signals: true });
  const openRef = useRef(onOpenCoin);
  useEffect(() => { openRef.current = onOpenCoin; });
  const open = useCallback((symbol) => openRef.current?.(symbol), []); // stable, so memoised rows stay put

  const delayed = Boolean(error || data?.stale);
  const rsiAge = data && agoLabel(data.rsi_as_of);

  return (
    <div className={`space-y-3.5 ${MARKET_TOKENS}`}>
      <header>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <h1 className="text-2xl sm:text-[28px] font-bold tracking-tight text-apple-text">Screener</h1>
          {data && <LiveBadge ok={!delayed} text={delayed ? 'Delayed' : 'Live from Binance'} />}
        </div>
        {!data && !error && <p className="mt-1 text-[12px] text-apple-muted">Loading prices from Binance…</p>}
        {data && (
          <p className="mt-1 text-[12px] text-apple-muted">
            {rsiAge ? `Prices are live. Candles updated ${rsiAge}.` : 'RSI is being calculated.'} Cards skip coins under ${MIN_CARD_VOLUME / 1e6}M volume.
          </p>
        )}
      </header>

      {!data && !error && <Skeleton />}
      {!data && error && <ErrorState message={error} onRetry={reload} loading={loading} />}
      {data && delayed && <DelayBanner error={error} loading={loading} onRetry={reload} />}
      {data && <Results data={data} onOpen={open} />}
    </div>
  );
}
