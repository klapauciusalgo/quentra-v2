import React, { useEffect, useRef, useState } from 'react';
import { Eye, EyeOff, Lock, LockOpen, Magnet, MousePointer2, Redo2, Trash2, Undo2, X } from 'lucide-react';
import { tint } from '../portfolio/ui';
import { COLORS, TOOLS } from '../../utils/drawings';

const ring = 'focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue';
const panel = 'bg-apple-surface border border-black/[0.1] dark:border-white/[0.14] shadow-[0_4px_16px_rgba(0,0,0,0.14)] dark:shadow-[0_4px_16px_rgba(0,0,0,0.5)]';
// Fingers get 40px or more, a mouse gets a compact bar.
const SIZE = 'w-full h-11 sm:w-8 sm:h-[30px] sm:[@media(pointer:coarse)]:w-10 sm:[@media(pointer:coarse)]:h-10';
const BAR_SIZE = 'w-10 h-10 sm:w-8 sm:h-8 sm:[@media(pointer:coarse)]:w-10 sm:[@media(pointer:coarse)]:h-10';

const dot = (x, y) => <circle cx={x} cy={y} r="1.9" fill="var(--apple-surface)" />;
const ICONS = {
  trend: <><path d="M4.5 15.5l11-11" />{dot(4.5, 15.5)}{dot(15.5, 4.5)}</>,
  ray: <><path d="M3.8 15.2L18 4.5" />{dot(3.8, 15.2)}{dot(10.6, 10.1)}</>,
  hline: <><path d="M2 10h16" />{dot(10, 10)}</>,
  vline: <><path d="M10 2v16" />{dot(10, 10)}</>,
  rect: <><path d="M4 5.5h12v9H4z" />{dot(4, 14.5)}{dot(16, 5.5)}</>,
  fib: <path d="M3 4h14M3 8.5h14M3 12h14M3 16h14" />,
  measure: <path d="M2.8 13.2L13.2 2.8l4 4L6.8 17.2zM6 10l1.8 1.8M8.8 7.2l1.8 1.8M11.6 4.4l1.8 1.8" />,
};
const ToolIcon = ({ id }) => (
  <svg width="19" height="19" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{ICONS[id]}</svg>
);

function IconButton({ label, hint, active, danger, className = SIZE, children, ...rest }) {
  return (
    <button type="button" aria-label={label} title={hint || label} aria-pressed={active}
      className={`grid place-items-center shrink-0 rounded-lg cursor-pointer disabled:opacity-35 disabled:cursor-default ${ring} ${className} ${active ? 'text-apple-blue' : `text-apple-muted ${danger ? 'enabled:hover:text-apple-red' : 'enabled:hover:text-apple-text'} enabled:hover:bg-black/[0.05] dark:enabled:hover:bg-white/[0.08]`}`}
      style={active ? { background: tint('--apple-blue', 14) } : undefined} {...rest}>
      {children}
    </button>
  );
}
const Divider = () => <span aria-hidden="true" className="shrink-0 bg-black/[0.08] dark:bg-white/[0.12] hidden sm:block w-5 h-px mx-auto my-1" />;
const icon = 'w-[17px] h-[17px]';

/** Beside the chart; on phones two rows above it, shown by the Draw button. */
export function DrawingToolbar({ drawing: d }) {
  const none = !d.drawings.length;
  return (
    <div id="drawing-tools" role="toolbar" aria-label="Drawing tools"
      className={`${d.open ? 'grid' : 'hidden'} grid-cols-7 sm:flex sm:flex-col sm:items-center sm:self-start sm:max-h-full shrink-0 sm:overflow-x-hidden sm:overflow-y-auto no-scrollbar rounded-xl p-1 bg-black/[0.03] dark:bg-white/[0.05]`}>
      <IconButton label="Select and move" active={!d.tool} onClick={() => d.chooseTool(null)}><MousePointer2 className={icon} aria-hidden="true" /></IconButton>
      <Divider />
      {TOOLS.map((t) => (
        <IconButton key={t.id} label={t.label} active={d.tool === t.id} onClick={() => d.chooseTool(t.id)}><ToolIcon id={t.id} /></IconButton>
      ))}
      <Divider />
      <IconButton label="Magnet" hint={d.magnet ? 'Magnet on: points snap to open, high, low and close' : 'Magnet off'} active={d.magnet} onClick={d.toggleMagnet}><Magnet className={icon} aria-hidden="true" /></IconButton>
      <IconButton label="Undo" hint="Undo (Ctrl+Z)" disabled={!d.canUndo} onClick={d.undo}><Undo2 className={icon} aria-hidden="true" /></IconButton>
      <IconButton label="Redo" hint="Redo (Ctrl+Shift+Z)" disabled={!d.canRedo} onClick={d.redo}><Redo2 className={icon} aria-hidden="true" /></IconButton>
      <Divider />
      <IconButton label="Hide drawings" hint={d.hidden ? 'Show drawings' : 'Hide drawings'} active={d.hidden} disabled={none} onClick={d.toggleHidden}>
        {d.hidden ? <EyeOff className={icon} aria-hidden="true" /> : <Eye className={icon} aria-hidden="true" />}
      </IconButton>
      <IconButton label="Delete all drawings" danger disabled={none} onClick={d.removeAll}><Trash2 className={icon} aria-hidden="true" /></IconButton>
    </div>
  );
}

const Stroke = ({ width, dash, length = 22 }) => (
  <svg width={length} height="12" viewBox={`0 0 ${length} 12`} aria-hidden="true">
    <path d={`M1 6h${length - 2}`} stroke="currentColor" strokeWidth={width} strokeDasharray={dash ? '4 3' : undefined} />
  </svg>
);

/** Look of the selected drawing. */
export function DrawingStyleBar({ drawing: d, isDark }) {
  const [menu, setMenu] = useState(null); // 'color' | 'line'
  const root = useRef(null);
  const s = d.selected;
  useEffect(() => { setMenu(null); }, [s?.id]);
  useEffect(() => {
    if (!menu) return undefined;
    const away = (e) => { if (!root.current?.contains(e.target)) setMenu(null); };
    document.addEventListener('pointerdown', away, true);
    return () => document.removeEventListener('pointerdown', away, true);
  }, [menu]);
  if (!s) return null;
  const name = TOOLS.find((t) => t.id === s.tool).label;
  const toggle = (m) => setMenu((now) => (now === m ? null : m));
  const paint = (c) => COLORS[c][isDark ? 'dark' : 'light'];
  return (
    <div ref={root} role="group" aria-label={`${name} settings`} onKeyDown={(e) => { if (e.key === 'Escape' && menu) { e.stopPropagation(); setMenu(null); } }}
      className={`absolute left-1/2 -translate-x-1/2 top-2 z-[5] flex items-center gap-0.5 rounded-xl p-1 ${panel}`}>
      <IconButton label={`Color: ${COLORS[s.color].label}`} aria-expanded={menu === 'color'} className={BAR_SIZE} onClick={() => toggle('color')}>
        <span className="w-[18px] h-[18px] rounded-full" style={{ background: paint(s.color) }} />
      </IconButton>
      <IconButton label={`Line: ${s.width} px, ${s.dash ? 'dashed' : 'solid'}`} aria-expanded={menu === 'line'} className={BAR_SIZE} onClick={() => toggle('line')}>
        <Stroke width={s.width} dash={s.dash} length={20} />
      </IconButton>
      <IconButton label="Lock" hint={s.locked ? 'Unlock' : 'Lock in place'} active={s.locked} className={BAR_SIZE} onClick={d.toggleLock}>
        {s.locked ? <Lock className={icon} aria-hidden="true" /> : <LockOpen className={icon} aria-hidden="true" />}
      </IconButton>
      <IconButton label={`Delete ${name.toLowerCase()}`} hint="Delete (Del)" danger className={BAR_SIZE} onClick={d.remove}><Trash2 className={icon} aria-hidden="true" /></IconButton>
      <IconButton label="Done" hint="Done (Esc)" className={BAR_SIZE} onClick={() => d.select(null)}><X className={icon} aria-hidden="true" /></IconButton>
      {menu === 'color' && (
        <div role="group" aria-label="Color" className={`absolute left-0 top-full mt-1.5 grid grid-cols-4 gap-0.5 rounded-xl p-1.5 ${panel}`}>
          {Object.entries(COLORS).map(([id, c]) => (
            <IconButton key={id} label={c.label} active={s.color === id} className={BAR_SIZE} onClick={() => { d.restyle({ color: id }); setMenu(null); }}>
              <span className="w-[18px] h-[18px] rounded-full" style={{ background: paint(id) }} />
            </IconButton>
          ))}
        </div>
      )}
      {menu === 'line' && (
        <div className={`absolute left-0 top-full mt-1.5 rounded-xl p-1.5 space-y-1 ${panel}`}>
          <div role="group" aria-label="Thickness" className="flex gap-0.5">
            {[1, 2, 3, 4].map((w) => (
              <IconButton key={w} label={`${w} px`} active={s.width === w} className={BAR_SIZE} onClick={() => d.restyle({ width: w })}><Stroke width={w} length={18} /></IconButton>
            ))}
          </div>
          <div role="group" aria-label="Line type" className="flex gap-0.5">
            {[[false, 'Solid'], [true, 'Dashed']].map(([dash, label]) => (
              <button key={label} type="button" aria-pressed={s.dash === dash} onClick={() => d.restyle({ dash })}
                className={`flex-1 flex items-center justify-center gap-1.5 rounded-lg px-2 min-h-[40px] sm:min-h-[32px] text-[12px] font-medium cursor-pointer ${ring} ${s.dash === dash ? 'text-apple-blue' : 'text-apple-muted hover:text-apple-text'}`}
                style={s.dash === dash ? { background: tint('--apple-blue', 14) } : undefined}>
                <Stroke width={2} dash={dash} length={18} />{label}
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

/** What to do next with the chosen tool, or what just happened. */
export function DrawingNotice({ drawing: d }) {
  const tool = TOOLS.find((t) => t.id === d.tool);
  const hint = tool && (tool.points === 1 ? `${tool.label}: choose its place` : d.phase ? `${tool.label}: choose the end point` : `${tool.label}: choose the start point`);
  const n = d.notice;
  if (!hint && !n) return <div role="status" className="sr-only" />;
  return (
    <div role={n?.error ? 'alert' : 'status'}
      className={`absolute left-1/2 -translate-x-1/2 z-[5] w-max max-w-[calc(100%-16px)] flex items-center gap-2 rounded-xl pl-3 text-[12px] font-medium text-apple-text ${d.selected ? 'top-16' : 'top-2'} ${n ? 'pr-1 py-0.5' : 'pr-3 py-2 pointer-events-none'} ${panel}`}>
      <span className={n?.error ? 'text-apple-red' : ''}>{n ? n.text : hint}</span>
      {n?.undo && <button type="button" onClick={d.undo} className={`rounded-lg px-2 min-h-[36px] font-semibold text-apple-blue cursor-pointer ${ring}`}>Undo</button>}
      {n && <IconButton label="Close message" className="w-9 h-9" onClick={d.closeNotice}><X className="w-3.5 h-3.5" aria-hidden="true" /></IconButton>}
    </div>
  );
}
