import React from 'react';

// Tints via color-mix: this Tailwind setup does not generate opacity variants
// of the CSS-variable colours (bg-apple-green/10 renders nothing).
export const tint = (cssVar, pct = 12) => `color-mix(in srgb, var(${cssVar}) ${pct}%, transparent)`;

export const toneVar = {
  green: '--apple-green', red: '--apple-red', orange: '--apple-orange', blue: '--apple-blue',
  purple: '--apple-purple', cyan: '--apple-cyan', muted: '--apple-muted', dim: '--apple-dim',
};

export function Card({ title, note, action, children, className = '', as: Tag = 'section', ...rest }) {
  return (
    <Tag className={`apple-glass rounded-3xl p-4 sm:p-5 min-w-0 ${className}`} {...rest}>
      {(title || note || action) && (
        <header className="flex items-center justify-between gap-3 mb-4 min-w-0">
          <div className="min-w-0">
            {title && <h2 className="text-[15px] font-semibold tracking-tight text-apple-text truncate">{title}</h2>}
            {note && <p className="text-[11px] text-apple-dim mt-0.5 truncate">{note}</p>}
          </div>
          {action}
        </header>
      )}
      {children}
    </Tag>
  );
}

export function Pill({ tone = 'muted', children, className = '' }) {
  const v = toneVar[tone] || tone;
  return (
    <span className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-semibold whitespace-nowrap ${className}`}
      style={{ color: `var(${v})`, background: tint(v, 12) }}>
      {children}
    </span>
  );
}

export function SideTag({ side }) {
  const v = side === 'LONG' ? '--apple-green' : '--apple-red';
  return (
    <span className="rounded-md px-1.5 py-0.5 text-[10px] font-bold tracking-wide" style={{ color: `var(${v})`, background: tint(v, 12) }}>
      {side}
    </span>
  );
}

export function Toggle({ checked, onChange, label, disabled = false }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange?.(!checked)}
      className="relative w-11 h-[26px] rounded-full transition-colors shrink-0 cursor-pointer disabled:cursor-not-allowed disabled:opacity-60 focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue"
      style={{ background: checked ? 'var(--apple-green)' : tint('--apple-muted', 30) }}
    >
      <span className={`absolute top-[3px] left-[3px] w-5 h-5 rounded-full bg-white shadow transition-transform ${checked ? 'translate-x-[18px]' : ''}`} />
    </button>
  );
}

export function Segmented({ options, value, onChange, label, size = 'md' }) {
  // 'touch': 40px targets on phones, compact from sm up (trading forms).
  const pad = size === 'sm' ? 'px-2.5 py-1 text-[11px] min-h-[28px]'
    : size === 'touch' ? 'px-3 py-1 text-[12px] min-h-[40px] sm:min-h-[30px]'
    : 'px-3 py-1.5 text-xs min-h-[34px]';
  return (
    <div role="tablist" aria-label={label} className="inline-flex gap-0.5 p-[3px] rounded-xl bg-black/[0.05] dark:bg-white/[0.07]">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="tab"
          aria-selected={value === o.value}
          onClick={() => onChange(o.value)}
          className={`${pad} rounded-[9px] font-medium transition-all cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue ${
            value === o.value ? 'bg-white dark:bg-white/15 text-apple-text shadow-sm font-semibold' : 'text-apple-muted hover:text-apple-text'
          }`}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

export const signClass = (v) => (v > 0 ? 'text-apple-green' : v < 0 ? 'text-apple-red' : 'text-apple-muted');

export function timeAgo(ms) {
  const m = Math.round(ms / 60000);
  if (m < 60) return `${Math.max(1, m)}m ago`;
  const h = Math.round(m / 60);
  if (h < 48) return `${h}h ago`;
  const d = Math.round(h / 24);
  if (d < 60) return `${d}d ago`;
  if (d < 730) return `${Math.round(d / 30.4)}mo ago`;
  return `${Math.round(d / 365)}y ago`;
}
