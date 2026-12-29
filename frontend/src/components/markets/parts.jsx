import React, { useEffect, useRef } from 'react';
import { Search, Star, X } from 'lucide-react';
import { sparkPoints } from '../../utils/markets';

const ring = 'focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue';

export function CoinLogo({ base, size = 30 }) {
  return (
    <span aria-hidden="true" className="grid place-items-center rounded-full shrink-0 bg-black/[0.05] dark:bg-white/[0.09] text-apple-muted font-semibold"
      style={{ width: size, height: size, fontSize: Math.round(size * 0.36) }}>{base[0]}</span>
  );
}

export function StarButton({ symbol, base, active, onToggle, className = '' }) {
  return (
    <button type="button" aria-pressed={active} aria-label={`${base} favorite`} title={active ? 'Remove from favorites' : 'Add to favorites'}
      onClick={(e) => { e.stopPropagation(); onToggle(symbol); }}
      className={`grid place-items-center w-10 h-10 sm:w-8 sm:h-8 rounded-lg cursor-pointer hover:bg-black/[0.05] dark:hover:bg-white/[0.08] ${ring} ${active ? 'text-apple-orange' : 'text-apple-dim hover:text-apple-text'} ${className}`}>
      <Star className="w-4 h-4" fill={active ? 'currentColor' : 'none'} aria-hidden="true" />
    </button>
  );
}

export function SearchBox({ value, onChange, count, inputRef, onKeyDown, className = '' }) {
  const label = count ? `Search ${count} USDT pairs` : 'Search USDT pairs';
  return (
    <div className={`flex items-center gap-2 h-10 px-3 rounded-xl bg-black/[0.05] dark:bg-white/[0.07] focus-within:ring-2 focus-within:ring-apple-blue ${className}`}>
      <Search className="w-4 h-4 text-apple-dim shrink-0" aria-hidden="true" />
      <input ref={inputRef} type="text" inputMode="search" autoComplete="off" autoCapitalize="characters" spellCheck={false} value={value}
        onChange={(e) => onChange(e.target.value)} onKeyDown={onKeyDown} placeholder={label} aria-label={label}
        className="flex-1 min-w-0 bg-transparent text-base sm:text-[13px] text-apple-text placeholder:text-apple-dim outline-none" />
      {value && (
        <button type="button" onClick={() => onChange('')} aria-label="Clear search" className={`grid place-items-center w-7 h-7 rounded-lg text-apple-dim hover:text-apple-text cursor-pointer ${ring}`}>
          <X className="w-3.5 h-3.5" aria-hidden="true" />
        </button>
      )}
    </div>
  );
}

/** Filter tabs: options [{ value, label }]. Scrolls sideways when it does not fit. */
export function FilterTabs({ value, onChange, options, label }) {
  return (
    <div role="group" aria-label={label} className="apple-segmented-container !flex sm:!inline-flex max-w-full overflow-x-auto no-scrollbar">
      {options.map((o) => (
        <button key={o.value} type="button" aria-pressed={value === o.value} onClick={() => onChange(o.value)}
          className={`apple-segmented-item flex-1 sm:flex-none shrink-0 !min-w-fit !px-3 min-h-[36px] sm:min-h-0 cursor-pointer ${ring} ${value === o.value ? 'active' : ''}`}>{o.label}</button>
      ))}
    </div>
  );
}

/** Coloured by its own direction: it covers 24 hours, the change column only today. */
export function Sparkline({ values, width = 96, height = 30 }) {
  const points = sparkPoints(values, width, height);
  if (!points) return <span className="text-apple-dim">—</span>;
  const change = values.at(-1) - values[0];
  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} aria-hidden="true"
      className={`block shrink-0 ${change > 0 ? 'text-apple-green' : change < 0 ? 'text-apple-red' : 'text-apple-muted'}`}>
      <polyline fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" strokeLinecap="round" points={points} />
    </svg>
  );
}

/** Freshness of the data: green while it updates, orange with the reason when it does not. */
export function LiveBadge({ ok, text }) {
  return (
    <span role="status" className="inline-flex items-center gap-1.5 text-[12px] text-apple-muted whitespace-nowrap">
      <span aria-hidden="true" className="w-[7px] h-[7px] rounded-full" style={{ background: `var(${ok ? '--apple-green' : '--apple-orange'})` }} />
      {text}
    </span>
  );
}

/** From the bottom on phones, centred on wider screens. A native dialog: focus stays inside and Esc closes it. */
export function Sheet({ title, onClose, children }) {
  const ref = useRef(null);
  useEffect(() => {
    const el = ref.current, root = document.documentElement, before = root.style.overflow;
    el.showModal();
    root.style.overflow = 'hidden';
    return () => { root.style.overflow = before; if (el.open) el.close(); };
  }, []);
  return (
    <dialog ref={ref} aria-label={title} onClose={onClose} onClick={(e) => { if (e.target === ref.current) onClose(); }}
      className="fixed inset-x-0 bottom-0 top-auto m-0 mx-auto w-full max-w-[520px] h-[82dvh] max-h-none p-0 rounded-t-3xl sm:inset-0 sm:m-auto sm:h-[620px] sm:max-h-[90dvh] sm:rounded-3xl border-0 bg-apple-surface text-apple-text overflow-hidden backdrop:bg-black/40">
      <div className="flex flex-col h-full">
        <div className="flex items-center justify-between pl-4 pr-2 pt-2">
          <h2 className="text-[15px] font-semibold" tabIndex={-1} autoFocus style={{ outline: 'none' }}>{title}</h2>
          <button type="button" onClick={onClose} aria-label="Close" className={`grid place-items-center w-11 h-11 rounded-xl text-apple-muted hover:text-apple-text cursor-pointer ${ring}`}>
            <X className="w-4 h-4" aria-hidden="true" />
          </button>
        </div>
        {children}
      </div>
    </dialog>
  );
}
