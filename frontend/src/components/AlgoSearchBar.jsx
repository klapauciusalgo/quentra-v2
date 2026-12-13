import React, { useEffect, useId, useMemo, useRef, useState } from 'react';
import { Search, SearchX, X, CornerDownLeft } from 'lucide-react';
import { searchAlgos, highlightParts } from '../utils/algoSearch';
import { ExperimentalChip } from './ExperimentalBadge';
import { tint } from './portfolio/ui';

const WIDE_QUERY = '(min-width: 640px)'; // anchored popover above this, full-width sheet below
const isTyping = (el) => el && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName));

function useWide() {
  const [wide, setWide] = useState(() => typeof window !== 'undefined' && window.matchMedia?.(WIDE_QUERY).matches);
  useEffect(() => {
    const mq = window.matchMedia?.(WIDE_QUERY);
    if (!mq) return undefined;
    const on = () => setWide(mq.matches);
    mq.addEventListener('change', on);
    return () => mq.removeEventListener('change', on);
  }, []);
  return Boolean(wide);
}

function Highlighted({ text, query }) {
  return highlightParts(text, query).map((p, i) => (p.hit
    ? <mark key={i} className="rounded-[3px] text-inherit" style={{ background: tint('--apple-blue', 22), boxShadow: `0 0 0 1px ${tint('--apple-blue', 22)}` }}>{p.text}</mark>
    : <React.Fragment key={i}>{p.text}</React.Fragment>));
}

function SideChip({ side }) {
  const short = side === 'SHORT';
  const v = short ? '--apple-red' : '--apple-green';
  return (
    <span className="px-1.5 py-px rounded-md text-[9px] font-bold tracking-wide" style={{ color: `var(${v})`, background: tint(v, 12) }}>
      {short ? 'SHORT' : 'LONG'}
    </span>
  );
}

const fmtReturn = (v) => {
  const n = Number(v);
  if (!Number.isFinite(n)) return '—';
  return `${n >= 0 ? '+' : ''}${n.toLocaleString('en-US', { maximumFractionDigits: n >= 1000 ? 0 : 1 })}%`;
};

const Kbd = ({ children }) => (
  <kbd className="inline-grid place-items-center min-w-[18px] h-[18px] px-1 rounded-[5px] text-[10px] font-mono text-apple-dim border border-black/[0.1] dark:border-white/[0.14] bg-white/60 dark:bg-white/[0.04]">
    {children}
  </kbd>
);

/**
 * Header search for algos on the selected asset. Opens a keyboard-navigable
 * list (combobox pattern); choosing an algo opens its detail view.
 * "/" or ⌘/Ctrl+K focuses it from anywhere.
 */
export default function AlgoSearchBar({ strategies = [], selectedAsset = 'BTCUSDT', selectedStrategyId, onOpenAlgo, onSelectAsset }) {
  const wide = useWide();
  const [query, setQuery] = useState('');
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const rootRef = useRef(null);
  const inputRef = useRef(null);
  const triggerRef = useRef(null);
  const listRef = useRef(null);
  const uid = useId().replace(/:/g, '');
  const listId = `algo-search-${uid}`;
  const coin = selectedAsset === 'ETHUSDT' ? 'ETH' : 'BTC';
  const otherCoin = coin === 'BTC' ? 'ETH' : 'BTC';

  const results = useMemo(() => searchAlgos(strategies, query), [strategies, query]);
  const searching = query.trim().length > 0;

  useEffect(() => { setActive(0); }, [query, selectedAsset]);
  useEffect(() => { if (listRef.current) listRef.current.scrollTop = 0; }, [query, selectedAsset]);

  // keep the active row in view while arrowing
  useEffect(() => {
    if (!open) return;
    listRef.current?.querySelector(`[data-index="${active}"]`)?.scrollIntoView({ block: 'nearest' });
  }, [active, open]);

  // global shortcuts: "/" and ⌘/Ctrl+K
  useEffect(() => {
    const onKey = (e) => {
      const cmdK = (e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k';
      const slash = e.key === '/' && !e.metaKey && !e.ctrlKey && !e.altKey && !isTyping(document.activeElement);
      if (!cmdK && !slash) return;
      e.preventDefault();
      setOpen(true);
      requestAnimationFrame(() => inputRef.current?.focus());
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  // close on outside click
  useEffect(() => {
    if (!open) return undefined;
    const onDown = (e) => { if (rootRef.current && !rootRef.current.contains(e.target)) setOpen(false); };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, [open]);

  const close = () => { setOpen(false); triggerRef.current?.focus(); };
  const choose = (s) => {
    if (!s) return;
    setQuery(''); close();
    onOpenAlgo?.(s.id);
  };

  const onKeyDown = (e) => {
    if (e.key === 'ArrowDown') { e.preventDefault(); setOpen(true); setActive((i) => Math.min(i + 1, Math.max(results.length - 1, 0))); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setActive((i) => Math.max(i - 1, 0)); }
    else if (e.key === 'Home' && open) { e.preventDefault(); setActive(0); }
    else if (e.key === 'End' && open) { e.preventDefault(); setActive(Math.max(results.length - 1, 0)); }
    else if (e.key === 'Enter') { e.preventDefault(); if (open) choose(results[active]); else setOpen(true); }
    else if (e.key === 'Escape') {
      e.preventDefault();
      if (query) setQuery(''); else close();
    }
  };

  const input = (
    <div className="relative">
      <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-apple-dim pointer-events-none" aria-hidden="true" />
      <input
        ref={inputRef}
        type="text"
        role="combobox"
        aria-label={`Search ${coin} algos`}
        aria-expanded={open}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={open && results[active] ? `${listId}-${active}` : undefined}
        autoComplete="off"
        spellCheck={false}
        enterKeyHint="go"
        value={query}
        placeholder={`Search ${coin} algos`}
        onChange={(e) => { setQuery(e.target.value); setOpen(true); }}
        onFocus={() => setOpen(true)}
        onKeyDown={onKeyDown}
        className="w-full h-10 rounded-xl pl-9 pr-12 text-[14px] text-apple-text placeholder:text-apple-dim outline-none bg-black/[0.035] dark:bg-white/[0.06] border border-transparent focus:border-apple-blue"
      />
      <div className="absolute right-2 top-1/2 -translate-y-1/2 flex items-center gap-1">
        {query ? (
          <button type="button" aria-label="Clear search" onMouseDown={(e) => e.preventDefault()} onClick={() => { setQuery(''); inputRef.current?.focus(); }}
            className="w-6 h-6 grid place-items-center rounded-full text-apple-muted hover:text-apple-text hover:bg-black/[0.06] dark:hover:bg-white/[0.1] cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue">
            <X className="w-3.5 h-3.5" aria-hidden="true" />
          </button>
        ) : wide && <span aria-hidden="true"><Kbd>esc</Kbd></span>}
      </div>
    </div>
  );

  const panel = open && (
    <div
      className={`z-50 rounded-2xl border border-black/[0.08] dark:border-white/[0.1] shadow-[0_24px_60px_-12px_rgba(0,0,0,0.28),0_2px_8px_rgba(0,0,0,0.06)] overflow-hidden ${
        wide ? 'absolute left-0 top-full mt-2 w-[460px] max-w-[calc(100vw-2rem)]' : 'fixed left-3 right-3 top-[64px]'
      }`}
      style={{ background: 'var(--apple-card)' }}
      role="dialog"
      aria-label={`Search ${coin} algos`}
    >
      <div className="p-2 border-b border-black/[0.06] dark:border-white/[0.08]">{input}</div>

      <div className="flex items-center justify-between px-3.5 pt-2.5 pb-1.5 text-[11px] text-apple-dim" aria-live="polite">
        <span className="font-semibold uppercase tracking-wider text-[10px]">{searching ? 'Results' : `All ${coin} algos`}</span>
        <span className="tabular-nums">{searching ? `${results.length} of ${strategies.length}` : `${strategies.length} · by total return`}</span>
      </div>

      {results.length === 0 ? (
        <div className="flex flex-col items-center text-center px-6 pt-4 pb-6">
          <div className="w-10 h-10 grid place-items-center rounded-full mb-2.5" style={{ background: tint('--apple-muted', 10) }}>
            <SearchX className="w-5 h-5 text-apple-muted" aria-hidden="true" />
          </div>
          <p className="text-[13px] font-semibold text-apple-text">
            {strategies.length ? <>No {coin} algos match “{query.trim()}”</> : 'Algos are still loading…'}
          </p>
          {strategies.length > 0 && (
            <>
              <p className="text-[11px] text-apple-dim mt-1 max-w-[280px] text-balance">
                Try a name, long or short, a timeframe like 1h, or <span className="whitespace-nowrap">live</span> for algos in a trade.
              </p>
              <div className="flex flex-wrap justify-center gap-2 mt-3">
                {onSelectAsset && (
                  <button type="button" onMouseDown={(e) => e.preventDefault()} onClick={() => onSelectAsset(otherCoin === 'ETH' ? 'ETHUSDT' : 'BTCUSDT')}
                    className="rounded-full px-3.5 min-h-[30px] text-[12px] font-semibold text-white cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue"
                    style={{ background: 'var(--apple-blue)' }}>
                    Search {otherCoin} instead
                  </button>
                )}
                <button type="button" onMouseDown={(e) => e.preventDefault()} onClick={() => { setQuery(''); inputRef.current?.focus(); }}
                  className="rounded-full px-3.5 min-h-[30px] text-[12px] font-semibold text-apple-text cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue"
                  style={{ background: tint('--apple-muted', 12) }}>
                  Clear search
                </button>
              </div>
            </>
          )}
        </div>
      ) : (
        <ul id={listId} ref={listRef} role="listbox" aria-label={`${coin} algos`} className="max-h-[min(60vh,420px)] overflow-y-auto px-1.5 pb-1.5">
          {results.map((s, i) => {
            const side = String(s.type || s.direction || '').toUpperCase();
            const ret = Number(s.total_return_pct);
            const live = Boolean(s.has_active_signal || s.active_ticket);
            const current = s.id === selectedStrategyId;
            return (
              <li
                key={s.id}
                id={`${listId}-${i}`}
                data-index={i}
                role="option"
                aria-selected={i === active}
                onMouseMove={() => i !== active && setActive(i)}
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => choose(s)}
                className="flex items-center gap-3 px-2.5 py-2 rounded-xl cursor-pointer select-none"
                style={i === active ? { background: tint('--apple-blue', 10) } : undefined}
              >
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-1.5 min-w-0">
                    <span className="text-[13px] font-semibold text-apple-text truncate"><Highlighted text={s.name} query={query} /></span>
                    <SideChip side={side} />
                    <span className="text-[10px] text-apple-dim font-medium">{s.timeframe}</span>
                    {s.experimental && <ExperimentalChip size="xs" />}
                    {live && (
                      <span className="inline-flex items-center gap-1 text-[10px] font-semibold text-apple-green">
                        <span className="w-1.5 h-1.5 rounded-full bg-apple-green animate-pulse" aria-hidden="true" />Live
                      </span>
                    )}
                    {current && <span className="text-[10px] font-medium text-apple-blue">· Viewing</span>}
                  </div>
                  {(s.subtitle || s.category) && (
                    <div className="text-[11px] text-apple-dim truncate mt-0.5"><Highlighted text={s.subtitle || s.category} query={query} /></div>
                  )}
                </div>
                <div className="text-right shrink-0">
                  <div className={`text-[12px] font-mono font-semibold tabular-nums ${ret >= 0 ? 'text-apple-green' : 'text-apple-red'}`}>{fmtReturn(ret)}</div>
                  {Number.isFinite(Number(s.win_rate_pct)) && (
                    <div className="text-[10px] text-apple-dim tabular-nums">WR {Number(s.win_rate_pct).toFixed(0)}%</div>
                  )}
                </div>
                <CornerDownLeft className={`w-3.5 h-3.5 shrink-0 text-apple-dim ${i === active && wide ? 'opacity-100' : 'opacity-0'}`} aria-hidden="true" />
              </li>
            );
          })}
        </ul>
      )}

      {wide && results.length > 0 && (
        <div className="flex items-center gap-3 px-3.5 py-2 border-t border-black/[0.06] dark:border-white/[0.08] text-[10px] text-apple-dim">
          <span className="flex items-center gap-1"><Kbd>↑</Kbd><Kbd>↓</Kbd> navigate</span>
          <span className="flex items-center gap-1"><Kbd>↵</Kbd> open</span>
          <span className="flex items-center gap-1"><Kbd>esc</Kbd> close</span>
          <span className="ml-auto flex items-center gap-1"><Kbd>/</Kbd> or <Kbd>Ctrl K</Kbd> anywhere</span>
        </div>
      )}
    </div>
  );

  const toggle = () => {
    setOpen((o) => !o);
    requestAnimationFrame(() => inputRef.current?.focus());
  };

  return (
    <div ref={rootRef} className="relative shrink-0">
      <button ref={triggerRef} type="button" onClick={toggle} aria-label={`Search ${coin} algos`} aria-haspopup="dialog" aria-expanded={open}
        title={`Search ${coin} algos ( / )`}
        className={`h-9 flex items-center gap-2 rounded-2xl text-apple-muted hover:text-apple-text bg-black/[0.03] dark:bg-white/[0.04] hover:bg-black/[0.05] dark:hover:bg-white/[0.07] border border-black/[0.08] dark:border-white/[0.08] transition-colors cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue w-9 justify-center 2xl:w-auto 2xl:justify-start 2xl:pl-3 2xl:pr-1.5 ${open ? 'text-apple-text ring-2 ring-apple-blue' : ''}`}>
        <Search className="w-4 h-4 shrink-0" aria-hidden="true" />
        <span className="hidden 2xl:inline text-[12px] font-medium whitespace-nowrap">Search algos</span>
        <span className="hidden 2xl:inline-flex ml-3" aria-hidden="true"><Kbd>/</Kbd></span>
      </button>
      {panel}
    </div>
  );
}
