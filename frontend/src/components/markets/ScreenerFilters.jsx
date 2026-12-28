import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Bookmark, ChevronDown, Plus, X } from 'lucide-react';
import { FilterTabs } from './parts';
import {
  DAYS, EMA_PERIODS, KINDS, MAX_CONDITIONS, PRESETS, TIMEFRAMES, WITHIN, cleanName, conditionText, countFor, isComplete,
  sameFilter, saveFilter, tfLabel,
} from './ScreenerConditions';

const ring = 'focus:outline-none focus-visible:ring-2 focus-visible:ring-apple-blue';
const field = `h-11 sm:h-9 rounded-[10px] bg-black/[0.05] dark:bg-white/[0.09] text-base sm:text-[13px] font-medium text-apple-text ${ring}`;
const textButton = `inline-flex items-center gap-1.5 min-h-[44px] sm:min-h-[36px] rounded-[10px] px-3 text-[13px] font-semibold text-apple-text cursor-pointer hover:bg-black/[0.05] dark:hover:bg-white/[0.08] disabled:opacity-40 disabled:cursor-default ${ring}`;
const chip = `inline-flex items-center min-h-[40px] sm:min-h-[32px] rounded-full border text-[12.5px] font-medium`;

const MATCH = [{ value: 'all', label: 'All' }, { value: 'any', label: 'Any' }];
const SIDES = [['above', 'above'], ['below', 'below']];
const OPS = {
  ema: [['above', 'is above'], ['below', 'is below'], ['crossUp', 'crossed above'], ['crossDown', 'crossed below']],
  rsi: [['above', 'is above'], ['below', 'is below']],
  stack: [['up', '25 > 50 > 111 (up)'], ['down', '25 < 50 < 111 (down)']],
  btc: SIDES,
};
const TF_OPTIONS = TIMEFRAMES.map((t) => [t, tfLabel(t)]);

function Select({ label, value, options, onChange }) {
  return (
    <label className="relative inline-flex max-sm:flex-auto">
      <span className="sr-only">{label}</span>
      <select value={value} onChange={(e) => onChange(options.find(([v]) => String(v) === e.target.value)[0])} className={`${field} appearance-none max-sm:w-full pl-3 pr-8 cursor-pointer`}>
        {options.map(([v, text]) => <option key={v} value={v} className="bg-apple-card">{text}</option>)}
      </select>
      <ChevronDown className="absolute right-2.5 top-1/2 -translate-y-1/2 w-3.5 h-3.5 text-apple-dim pointer-events-none" aria-hidden="true" />
    </label>
  );
}

/** Free number input. While the text is not a number yet the condition is simply not used. */
function NumberField({ label, value, low, high, suffix, onChange }) {
  const [text, setText] = useState(String(value));
  const number = (t) => (/\d/.test(t) ? Math.min(high, Math.max(low, Number(t))) : '');
  useEffect(() => { setText((t) => (number(t) === value ? t : String(value))); }, [value]); // eslint-disable-line react-hooks/exhaustive-deps
  const type = (raw) => {
    const t = raw.replace(',', '.').trim();
    if (!(low < 0 ? /^-?\d{0,5}(\.\d{0,2})?$/ : /^\d{0,5}(\.\d{0,2})?$/).test(t)) return;
    setText(t);
    onChange(number(t));
  };
  return (
    <span className="relative inline-flex">
      <input type="text" inputMode={low < 0 ? 'text' : 'decimal'} autoComplete="off" value={text} aria-label={label} placeholder="0" aria-invalid={value === ''}
        onChange={(e) => type(e.target.value)} onBlur={() => setText(String(value))} onFocus={(e) => e.target.select()}
        className={`${field} w-[76px] px-3 tabular-nums placeholder:text-apple-dim ${suffix ? 'pr-7' : ''} ${value === '' ? 'ring-1 ring-apple-orange' : ''}`} />
      {suffix && <span aria-hidden="true" className="absolute right-2.5 top-1/2 -translate-y-1/2 text-[13px] text-apple-dim pointer-events-none">{suffix}</span>}
    </span>
  );
}

function Condition({ condition: c, index, count, onChange, onRemove }) {
  const set = (patch) => onChange({ ...c, ...patch });
  const op = <Select label="Comparison" value={c.op} options={OPS[c.kind]} onChange={(v) => set({ op: v })} />;
  const tf = <span className="inline-flex items-center gap-2 max-sm:flex-auto"><Word>on</Word><Select label="Timeframe" value={c.tf} options={TF_OPTIONS} onChange={(v) => set({ tf: v })} /></span>;
  const title = { ema: 'Price', rsi: 'RSI 14', stack: 'EMA order', btc: 'Return vs BTC' }[c.kind];
  const found = isComplete(c) ? `${count.pass} ${count.pass === 1 ? 'coin' : 'coins'}` : 'Enter a value';
  return (
    <li role="group" aria-label={`Condition ${index + 1}: ${conditionText(c)}`} className="relative flex items-center gap-2 pt-1 pb-3 sm:py-2 border-b border-apple-border last:border-0">
      <div className="flex-1 min-w-0 flex flex-wrap items-center gap-2">
        {/* Phones: a title line with the count and the remove button, the fields below it. */}
        <span className="max-sm:w-full max-sm:h-11 inline-flex items-center gap-2"><Word strong>{title}</Word></span>
        {c.kind === 'ema' && <>
          {op}
          <Select label="EMA" value={c.ema} options={EMA_PERIODS.map((n) => [n, `EMA ${n}`])} onChange={(v) => set({ ema: v })} />
          {tf}
          {c.op.startsWith('cross') && <span className="inline-flex items-center gap-2 max-sm:w-full"><Word>within</Word>
            <Select label="Within" value={c.within} options={WITHIN.map((n) => [n, n === 1 ? 'this candle' : `${n} candles`])} onChange={(v) => set({ within: v })} /></span>}
        </>}
        {c.kind === 'rsi' && <>{op}<NumberField label="RSI value, 0 to 100" value={c.value} low={0} high={100} onChange={(v) => set({ value: v })} />{tf}</>}
        {c.kind === 'stack' && <>{op}{tf}</>}
        {c.kind === 'btc' && <>
          <Select label="Period" value={c.days} options={DAYS.map((d) => [d, `${d} days`])} onChange={(v) => set({ days: v })} />
          {op}<NumberField label="Difference to BTC in percent" value={c.value} low={-100} high={10000} suffix="%" onChange={(v) => set({ value: v })} />
        </>}
        <span className="text-[12px] tabular-nums text-apple-muted sm:ml-auto max-sm:absolute max-sm:right-12 max-sm:top-1 max-sm:h-11 inline-flex items-center" title={count.unknown ? `${count.unknown} coins have no data for this yet` : undefined}>
          {found}
        </span>
      </div>
      <button type="button" data-remove onClick={onRemove} aria-label={`Remove condition: ${conditionText(c)}`} title="Remove"
        className={`grid place-items-center w-11 h-11 sm:w-9 sm:h-9 max-sm:absolute max-sm:right-0 max-sm:top-1 shrink-0 rounded-[10px] text-apple-dim hover:text-apple-text hover:bg-black/[0.05] dark:hover:bg-white/[0.08] cursor-pointer ${ring}`}>
        <X className="w-4 h-4" aria-hidden="true" />
      </button>
    </li>
  );
}

const Word = ({ children, strong }) => <span className={`text-[13px] ${strong ? 'font-semibold text-apple-text' : 'text-apple-muted'}`}>{children}</span>;

/** The condition builder. `coins` is the list the conditions are counted on. */
export function FilterBuilder({ id, settings, update, coins, btc, total, onDone }) {
  const { match, conditions, saved } = settings;
  const [naming, setNaming] = useState(null); // text while a name is being typed
  const list = useRef(null), addRef = useRef(null);
  const counts = useMemo(() => conditions.map((c) => countFor(c, coins, btc)), [conditions, coins, btc]);
  const setConditions = (next) => update({ conditions: next });

  const add = (kind) => {
    setConditions([...conditions, KINDS[kind].make()]);
    requestAnimationFrame(() => list.current?.lastElementChild?.querySelector('select')?.focus());
  };
  const remove = (i) => {
    setConditions(conditions.filter((_, k) => k !== i));
    requestAnimationFrame(() => {
      const buttons = list.current?.querySelectorAll('[data-remove]');
      (buttons?.[Math.min(i, buttons.length - 1)] || addRef.current)?.focus();
    });
  };
  const apply = (f) => update({ match: f.match, conditions: f.conditions });
  const save = (e) => {
    e.preventDefault();
    if (!cleanName(naming)) return;
    update({ saved: saveFilter(saved, naming, settings) });
    setNaming(null);
  };
  const usable = conditions.filter(isComplete).length;

  return (
    <div id={id} role="region" aria-label="Filter conditions" className="mx-3 sm:mx-4 mb-3 rounded-2xl border border-apple-border p-3 sm:p-4">
      <div className="flex flex-wrap items-center gap-2">
        <Word>Quick filters</Word>
        {PRESETS.map((p) => {
          const on = sameFilter(p, settings);
          return <button key={p.name} type="button" aria-pressed={on} title={p.conditions.map(conditionText).join(p.match === 'any' ? ' or ' : ' and ')} onClick={() => apply(on ? { match, conditions: [] } : p)}
            className={`${chip} px-3 cursor-pointer ${ring} ${on ? 'border-transparent bg-[#0071E3] text-white' : 'border-apple-border text-apple-text hover:bg-black/[0.05] dark:hover:bg-white/[0.08]'}`}>{p.name}</button>;
        })}
      </div>
      {saved.length > 0 && (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <Word>Saved</Word>
          {saved.map((s) => {
            const on = sameFilter(s, settings);
            return (
              <span key={s.name} className={`${chip} max-w-full ${on ? 'border-transparent bg-[#0071E3] text-white' : 'border-apple-border text-apple-text'}`}>
                <button type="button" aria-pressed={on} onClick={() => apply(s)} title={s.conditions.map(conditionText).join(s.match === 'any' ? ' or ' : ' and ')} className={`truncate min-h-[inherit] pl-3 pr-1 rounded-l-full cursor-pointer ${ring}`}>{s.name}</button>
                <button type="button" aria-label={`Delete saved filter ${s.name}`} title="Delete" onClick={() => update({ saved: saved.filter((x) => x !== s) })}
                  className={`grid place-items-center w-9 sm:w-7 self-stretch rounded-r-full opacity-70 hover:opacity-100 cursor-pointer ${ring}`}><X className="w-3.5 h-3.5" aria-hidden="true" /></button>
              </span>
            );
          })}
        </div>
      )}

      {conditions.length > 0 && (
        <div className="mt-3.5 pt-3.5 border-t border-apple-border">
          <div className="flex flex-wrap items-center gap-2">
            <Word>Show coins that match</Word>
            <div className="w-[132px] sm:w-auto max-sm:[&_button]:min-h-[40px]"><FilterTabs value={match} onChange={(v) => update({ match: v })} options={MATCH} label="Match all or any condition" /></div>
            <span className="hidden sm:inline"><Word>{match === 'any' ? 'of these: one is enough' : 'of these conditions'}</Word></span>
          </div>
          <ul ref={list} className="mt-1.5">
            {conditions.map((c, i) => <Condition key={i} index={i} condition={c} count={counts[i]} onRemove={() => remove(i)}
              onChange={(next) => setConditions(conditions.map((x, k) => (k === i ? next : x)))} />)}
          </ul>
        </div>
      )}

      <div className={`flex flex-wrap items-center gap-2 ${conditions.length ? 'mt-1.5' : 'mt-3.5 pt-3.5 border-t border-apple-border'}`}>
        <Word>Add condition</Word>
        {Object.entries(KINDS).map(([kind, k], i) => (
          <button key={kind} ref={i ? undefined : addRef} type="button" onClick={() => add(kind)} disabled={conditions.length >= MAX_CONDITIONS} title={k.hint}
            className={`${chip} gap-1 pl-2.5 pr-3 border-apple-border text-apple-text cursor-pointer hover:bg-black/[0.05] dark:hover:bg-white/[0.08] disabled:opacity-40 disabled:cursor-default ${ring}`}>
            <Plus className="w-3.5 h-3.5" aria-hidden="true" />{k.label}
          </button>
        ))}
      </div>

      <div className="mt-3.5 pt-2.5 border-t border-apple-border flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
        <label className="inline-flex items-center gap-2 min-h-[44px] sm:min-h-[36px] text-[13px] text-apple-text cursor-pointer">
          <input type="checkbox" checked={settings.hideStocks} onChange={(e) => update({ hideStocks: e.target.checked })} className={`w-4 h-4 accent-[#0071E3] dark:[color-scheme:dark] cursor-pointer ${ring}`} />
          Hide tokenized stocks
        </label>
        {naming == null ? (
          <div className="flex flex-wrap items-center gap-1 max-sm:w-full max-sm:justify-between">
            {conditions.length > 0 && <button type="button" onClick={() => { setConditions([]); addRef.current?.focus(); }} className={textButton}>Clear all</button>}
            <button type="button" onClick={() => setNaming('')} disabled={!usable} className={textButton}><Bookmark className="w-3.5 h-3.5" aria-hidden="true" />Save filter</button>
            <button type="button" onClick={onDone} className={`inline-flex items-center justify-center max-sm:w-full min-h-[44px] sm:min-h-[36px] rounded-[10px] px-4 text-[13px] font-semibold tabular-nums text-white bg-[#0071E3] hover:opacity-90 cursor-pointer focus-visible:ring-offset-2 dark:focus-visible:ring-offset-black ${ring}`}>
              Show {total} {total === 1 ? 'coin' : 'coins'}
            </button>
          </div>
        ) : (
          <form onSubmit={save} onKeyDown={(e) => { if (e.key === 'Escape') setNaming(null); }} className="flex items-center gap-1.5 max-sm:w-full">
            <input autoFocus type="text" maxLength={40} value={naming} onChange={(e) => setNaming(e.target.value)} aria-label="Filter name" placeholder="Name this filter" className={`${field} px-3 min-w-0 flex-1 sm:w-[200px] placeholder:text-apple-dim`} />
            <button type="submit" disabled={!cleanName(naming)} className={textButton}>Save</button>
            <button type="button" onClick={() => setNaming(null)} className={textButton}>Cancel</button>
          </form>
        )}
      </div>
    </div>
  );
}

/** What is filtered while the builder is closed. */
export function ActiveConditions({ settings, update }) {
  const active = settings.conditions.map((c, i) => [c, i]).filter(([c]) => isComplete(c));
  if (!active.length) return null;
  return (
    <div role="group" aria-label="Active conditions" className="flex flex-wrap items-center gap-1.5 px-3 sm:px-4 pb-3">
      {active.length > 1 && <Word>{settings.match === 'any' ? 'Any of' : 'All of'}</Word>}
      {active.map(([c, i]) => (
        <span key={i} className={`${chip} max-w-full border-apple-border text-apple-text pl-3`}>
          <span className="truncate">{conditionText(c)}</span>
          <button type="button" aria-label={`Remove condition: ${conditionText(c)}`} onClick={() => update({ conditions: settings.conditions.filter((_, k) => k !== i) })}
            className={`grid place-items-center w-9 sm:w-7 min-h-[inherit] shrink-0 rounded-full text-apple-dim hover:text-apple-text cursor-pointer ${ring}`}><X className="w-3.5 h-3.5" aria-hidden="true" /></button>
        </span>
      ))}
      <button type="button" onClick={() => update({ conditions: [] })} className={`${textButton} !px-2`}>Clear all</button>
    </div>
  );
}
