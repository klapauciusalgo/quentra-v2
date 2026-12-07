import React, { useEffect, useMemo, useState } from 'react';
import { Radar, Settings2, Star, Crosshair, ChevronDown, ChevronUp, Clock, AlertTriangle, Check } from 'lucide-react';
import { formatPrice, playRetroSound } from '../utils/formatters';
import {
  groupEntries, isNear, needsText, distanceText, proximityFill, countdown, earliestCheck,
  SENSITIVITY_OPTIONS, isWatched,
} from '../utils/radar';

const ASSETS = { BTCUSDT: 'BTC', ETHUSDT: 'ETH' };
const STALE_MS = 30000;

function ProximityBar({ value, tone }) {
  const color = tone === 'armed' ? 'bg-apple-green' : tone === 'exit' ? 'bg-apple-red' : 'bg-apple-orange';
  return (
    <div className="h-1.5 w-full rounded-full bg-black/[0.06] dark:bg-white/[0.08] overflow-hidden" role="meter"
      aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(value * 100)} aria-label="Proximity to level">
      <div className={`h-full rounded-full ${color} transition-all duration-500`} style={{ width: `${Math.max(4, value * 100)}%` }} />
    </div>
  );
}

function StateChip({ state }) {
  const map = {
    armed: ['ARMED', 'bg-apple-green/15 text-apple-green border-apple-green/30'],
    blocked: ['BLOCKED', 'bg-apple-orange/15 text-apple-orange border-apple-orange/30'],
    watching: ['WATCHING', 'bg-black/[0.05] dark:bg-white/[0.08] text-apple-muted border-transparent'],
  };
  const [label, cls] = map[state] || map.watching;
  return <span className={`px-1.5 py-0.5 rounded-md text-[9px] font-bold tracking-wide border ${cls}`}>{label}</span>;
}

function EntryCard({ group, now, settings, onToggleWatch, onFocus }) {
  const isLong = group.direction !== 'SHORT';
  const ids = group.algos.map((a) => a.id);
  const watched = (settings.watch || []).length > 0 && isWatched(ids, settings);
  const check = earliestCheck(group);
  const checklist = group.kind === 'ma_squeeze' ? group.algos.filter((a) => a.total) : [];
  return (
    <div className={`rounded-xl border p-3 space-y-2 ${group.state === 'armed'
      ? 'border-apple-green/30 bg-apple-green/[0.03]' : 'border-apple-orange/25 bg-apple-orange/[0.03]'}`}>
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-1.5 flex-wrap min-w-0">
          <span className={`text-sm leading-none ${isLong ? 'text-apple-green' : 'text-apple-red'}`} aria-label={isLong ? 'Long' : 'Short'}>
            {isLong ? '▲' : '▼'}
          </span>
          <StateChip state={group.state} />
          <span className="text-xs font-semibold text-apple-text">{group.algos.map((a) => a.name).join(' · ')}</span>
          <span className="text-[10px] text-apple-muted px-1.5 py-0.5 rounded bg-black/[0.04] dark:bg-white/[0.06]">
            {ASSETS[group.asset]} · {group.timeframes.join(' / ')}
          </span>
          {group.algos.length > 1 && <span className="text-[10px] text-apple-muted">shared level</span>}
        </div>
        <button
          type="button"
          onClick={() => onToggleWatch(ids)}
          className={`p-1 rounded-md hover:bg-black/[0.05] dark:hover:bg-white/[0.08] ${watched ? 'text-apple-orange' : 'text-apple-dim'}`}
          title={watched ? 'Watching: alerts on' : 'Watch only selected algos'}
          aria-pressed={watched}
          aria-label="Toggle watch"
        >
          <Star className="w-3.5 h-3.5" fill={watched ? 'currentColor' : 'none'} />
        </button>
      </div>

      <div className="text-[12px] font-semibold text-apple-text">{needsText(group)}</div>
      <ProximityBar value={proximityFill(group.distance_atr)} tone={group.state} />
      <div className="flex items-center justify-between gap-2 text-[10px] text-apple-muted">
        <span>{group.touched ? 'Touched intrabar — needs the candle to close beyond' : distanceText(group.distance_pct, group.distance_atr)}</span>
        {check && (
          <span className="flex items-center gap-1 whitespace-nowrap">
            <Clock className="w-3 h-3" /> {check.timeframe.toUpperCase()} close in {countdown(check.at, now)}
          </span>
        )}
      </div>

      {checklist.length > 0 && (
        <div className="text-[10px] text-apple-muted">
          Entry conditions met: {checklist.map((a) => `${a.name} ${a.met}/${a.total}`).join(' · ')}
        </div>
      )}
      {group.blockers.length > 0 && (
        <div className="flex flex-wrap gap-1">
          {group.blockers.map((b) => (
            <span key={b.code + b.label} className="text-[10px] px-1.5 py-0.5 rounded-md bg-apple-orange/10 text-apple-orange" title="This filter must pass before the algo can enter">
              ✗ {b.label}
            </span>
          ))}
        </div>
      )}
      {group.state === 'armed' && group.history && (
        <div className="text-[10px] text-apple-dim">
          Historically {Math.round(group.history.hit_rate * 100)}% of setups this close triggered within {group.history.horizon_candles} candles
          ({group.history.samples.toLocaleString()} cases since 2020).
        </div>
      )}
      <div className="flex justify-end">
        <button
          type="button"
          onClick={() => onFocus(group.algos[0].id, group.asset)}
          className="text-[11px] font-medium text-apple-blue hover:underline flex items-center gap-1"
        >
          <Crosshair className="w-3 h-3" /> Show on chart
        </button>
      </div>
    </div>
  );
}

function ExitCard({ row, asset, now, onFocus }) {
  const n = row.nearest_exit;
  const t = row.target;
  const pnl = Number(row.floating_pnl_pct);
  return (
    <div className="rounded-xl border border-black/[0.08] dark:border-white/[0.1] p-3 space-y-2">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 flex-wrap">
          <span className={`text-[10px] font-bold px-1.5 py-0.5 rounded-md ${row.side === 'BUY' ? 'bg-apple-green/15 text-apple-green' : 'bg-apple-red/15 text-apple-red'}`}>
            {row.side === 'BUY' ? '▲ LONG' : '▼ SHORT'}
          </span>
          <span className="text-xs font-semibold text-apple-text">{row.strategy_name}</span>
          <span className="text-[10px] text-apple-muted px-1.5 py-0.5 rounded bg-black/[0.04] dark:bg-white/[0.06]">{ASSETS[asset]} · {row.timeframe}</span>
          {row.position_size < 1 && <span className="text-[10px] text-apple-blue px-1.5 py-0.5 rounded bg-apple-blue/10">Size {row.position_size.toFixed(2)}×</span>}
        </div>
        {Number.isFinite(pnl) && (
          <span className={`font-mono text-xs font-bold ${pnl >= 0 ? 'text-apple-green' : 'text-apple-red'}`}>{pnl >= 0 ? '+' : ''}{pnl.toFixed(2)}%</span>
        )}
      </div>
      {n ? (
        <>
          <div className="text-[12px] font-semibold text-apple-text flex items-center gap-1">
            {row.tier && <AlertTriangle className="w-3.5 h-3.5 text-apple-red" />}
            Nearest exit: {n.label} · {n.needs.toLowerCase()} {formatPrice(n.level)}
          </div>
          <ProximityBar value={proximityFill(n.distance_atr)} tone="exit" />
          <div className="flex items-center justify-between text-[10px] text-apple-muted gap-2">
            <span>{n.passed ? 'At/through the level — exits if confirmed' : distanceText(n.distance_pct, n.distance_atr)}</span>
            {n.by_close && row.next_check && (
              <span className="flex items-center gap-1 whitespace-nowrap"><Clock className="w-3 h-3" /> checked at {row.timeframe.toUpperCase()} close in {countdown(row.next_check, now)}</span>
            )}
          </div>
        </>
      ) : (
        <div className="text-[11px] text-apple-muted">No adverse exit level right now.</div>
      )}
      {t && (
        <div className="text-[10px] text-apple-muted">Target {formatPrice(t.level)} · {Math.abs(t.distance_pct).toFixed(2)}% away</div>
      )}
      <div className="flex justify-end">
        <button type="button" onClick={() => onFocus(row.strategy_id, asset)} className="text-[11px] font-medium text-apple-blue hover:underline flex items-center gap-1">
          <Crosshair className="w-3 h-3" /> Show on chart
        </button>
      </div>
    </div>
  );
}

function SettingsPopover({ settings, onChange, algos, onClose }) {
  const watch = settings.watch || [];
  return (
    <div className="absolute right-0 top-9 z-30 w-72 rounded-2xl border border-black/10 dark:border-white/15 bg-white/95 dark:bg-[#0E1017]/95 backdrop-blur-xl shadow-2xl p-4 space-y-4 text-xs">
      <div>
        <div className="font-semibold text-apple-text mb-1">Alert sensitivity</div>
        <div className="text-[10px] text-apple-muted mb-2">How close a setup must get before it notifies you. Earlier means more alerts.</div>
        <div className="grid grid-cols-3 gap-1 p-1 rounded-xl bg-black/[0.04] dark:bg-white/[0.06]">
          {SENSITIVITY_OPTIONS.map((o) => (
            <button key={o.id} type="button" onClick={() => onChange({ ...settings, sensitivity: o.id })}
              className={`py-1.5 rounded-lg text-[11px] font-medium ${settings.sensitivity === o.id ? 'bg-white dark:bg-white/15 shadow text-apple-text' : 'text-apple-muted'}`}
              aria-pressed={settings.sensitivity === o.id} title={o.hint}>
              {o.label}
            </button>
          ))}
        </div>
      </div>
      <div>
        <div className="font-semibold text-apple-text mb-1">Algos to alert on</div>
        <div className="text-[10px] text-apple-muted mb-2">{watch.length ? `${watch.length} selected` : 'All algos (none selected)'}</div>
        <div className="max-h-40 overflow-y-auto space-y-1">
          {algos.map((a) => {
            const on = watch.includes(a.id);
            return (
              <button key={a.id} type="button"
                onClick={() => onChange({ ...settings, watch: on ? watch.filter((x) => x !== a.id) : [...watch, a.id] })}
                className="w-full flex items-center justify-between px-2 py-1 rounded-lg hover:bg-black/[0.04] dark:hover:bg-white/[0.06]">
                <span className="text-apple-text">{a.name}</span>
                <span className={`w-4 h-4 rounded border flex items-center justify-center ${on ? 'bg-apple-blue border-apple-blue text-white' : 'border-black/20 dark:border-white/25'}`}>
                  {on && <Check className="w-3 h-3" />}
                </span>
              </button>
            );
          })}
        </div>
        {watch.length > 0 && (
          <button type="button" onClick={() => onChange({ ...settings, watch: [] })} className="mt-2 text-[11px] text-apple-blue">Alert on all algos</button>
        )}
      </div>
      <div className="text-[10px] text-apple-dim">Alerts fire once per setup when it gets closer, inside the app only. Blocked setups never alert.</div>
      <div className="flex justify-end"><button type="button" onClick={onClose} className="text-[11px] font-semibold text-apple-blue">Done</button></div>
    </div>
  );
}

export default function SignalRadar({ radar, radarState = 'loading', selectedAsset = 'BTCUSDT', settings, onSettingsChange, onFocusAlgo }) {
  const [view, setView] = useState('selected');
  const [tab, setTab] = useState('entry');
  const [showFar, setShowFar] = useState(false);
  const [showSettings, setShowSettings] = useState(false);
  const [now, setNow] = useState(Date.now());

  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 15000);
    return () => clearInterval(id);
  }, []);

  const assets = view === 'both' ? ['BTCUSDT', 'ETHUSDT'] : [view === 'selected' ? selectedAsset : view];
  const groups = useMemo(
    () => assets.flatMap((a) => groupEntries(radar?.assets?.[a]?.entries || [], a)),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [radar, assets.join(',')],
  );
  const near = groups.filter((g) => (g.state === 'armed' || g.state === 'blocked') && isNear(g))
    .sort((a, b) => (a.state === b.state ? (a.distance_atr ?? 9) - (b.distance_atr ?? 9) : a.state === 'armed' ? -1 : 1));
  const far = groups.filter((g) => !near.includes(g));
  const exits = assets.flatMap((a) => (radar?.assets?.[a]?.exits || []).map((row) => ({ row, asset: a })))
    .sort((x, y) => (x.row.nearest_exit?.distance_atr ?? 99) - (y.row.nearest_exit?.distance_atr ?? 99));
  const armedCount = near.filter((g) => g.state === 'armed').length;
  const stale = radar?.generated_at && now - Date.parse(radar.generated_at) > STALE_MS;
  const allAlgos = useMemo(() => {
    const seen = new Map();
    Object.values(radar?.assets || {}).forEach((a) => [...a.entries, ...a.exits].forEach((r) => seen.set(r.strategy_id, { id: r.strategy_id, name: r.strategy_name })));
    return [...seen.values()];
  }, [radar]);

  const toggleWatch = (ids) => {
    const watch = settings.watch || [];
    const allOn = ids.every((id) => watch.includes(id));
    onSettingsChange({ ...settings, watch: allOn ? watch.filter((id) => !ids.includes(id)) : [...new Set([...watch, ...ids])] });
    playRetroSound('blip');
  };
  const focus = (id, asset) => {
    playRetroSound('select');
    onFocusAlgo?.(id, asset);
  };

  return (
    <div className={`apple-glass rounded-3xl p-4 sm:p-5 space-y-3 relative ${showSettings ? 'z-40' : 'z-10'}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <div className="w-8 h-8 rounded-xl bg-apple-blue/10 text-apple-blue flex items-center justify-center"><Radar className="w-4 h-4" /></div>
          <div>
            <div className="text-sm font-bold text-apple-text flex items-center gap-2">
              Signal Radar
              {stale ? <span className="text-[10px] font-medium text-apple-orange">stale</span> : radarState === 'ok' ? <span className="w-1.5 h-1.5 rounded-full bg-apple-green animate-pulse" /> : null}
            </div>
            <div className="text-[11px] text-apple-muted">Which algos are close to entering, and which positions are close to exiting</div>
          </div>
        </div>
        <div className="flex items-center gap-2 relative">
          <div className="flex p-0.5 rounded-lg bg-black/[0.04] dark:bg-white/[0.06] text-[11px]">
            {[['selected', ASSETS[selectedAsset]], [selectedAsset === 'BTCUSDT' ? 'ETHUSDT' : 'BTCUSDT', selectedAsset === 'BTCUSDT' ? 'ETH' : 'BTC'], ['both', 'Both']].map(([id, label]) => (
              <button key={id} type="button" onClick={() => setView(id)} aria-pressed={view === id}
                className={`px-2.5 py-1 rounded-md font-medium ${view === id ? 'bg-white dark:bg-white/15 shadow text-apple-text' : 'text-apple-muted'}`}>{label}</button>
            ))}
          </div>
          <button type="button" onClick={() => setShowSettings((v) => !v)} aria-label="Radar alert settings"
            className="p-1.5 rounded-lg text-apple-muted hover:text-apple-text hover:bg-black/[0.05] dark:hover:bg-white/[0.08]">
            <Settings2 className="w-4 h-4" />
          </button>
          {showSettings && (
            <SettingsPopover settings={settings} onChange={onSettingsChange} algos={allAlgos} onClose={() => setShowSettings(false)} />
          )}
        </div>
      </div>

      <div className="flex gap-1 border-b border-black/[0.06] dark:border-white/[0.08]">
        {[['entry', `Near entry (${near.length})`], ['exit', `Open positions (${exits.length})`]].map(([id, label]) => (
          <button key={id} type="button" onClick={() => setTab(id)} aria-pressed={tab === id}
            className={`px-3 py-2 text-xs font-medium border-b-2 -mb-px ${tab === id ? 'border-apple-blue text-apple-blue' : 'border-transparent text-apple-muted hover:text-apple-text'}`}>
            {label}
          </button>
        ))}
        {armedCount > 0 && tab === 'exit' && <span className="ml-auto self-center text-[10px] text-apple-green">{armedCount} armed</span>}
      </div>

      {!radar ? (
        radarState === 'error' ? (
          <div className="text-xs text-apple-muted py-4 text-center">Radar unavailable — retrying…</div>
        ) : (
          <div className="grid gap-2 md:grid-cols-2" aria-busy="true" aria-label="Loading radar">
            {[0, 1].map((i) => (
              <div key={i} className="rounded-xl border border-black/[0.06] dark:border-white/[0.08] p-3 space-y-2 animate-pulse">
                <div className="h-3 w-1/2 rounded bg-black/[0.06] dark:bg-white/[0.08]" />
                <div className="h-3 w-3/4 rounded bg-black/[0.06] dark:bg-white/[0.08]" />
                <div className="h-1.5 w-full rounded bg-black/[0.06] dark:bg-white/[0.08]" />
              </div>
            ))}
          </div>
        )
      ) : tab === 'entry' ? (
        <div className="space-y-2">
          {near.length === 0 ? (
            <div className="rounded-xl border border-black/[0.06] dark:border-white/[0.08] p-3 text-xs text-apple-muted">
              No algo is close to entry right now.
              {far[0] && far[0].distance_pct !== null && far[0].distance_pct !== undefined && (
                <> Nearest: <span className="text-apple-text font-medium">{far[0].algos.map((a) => a.name).join(' · ')}</span> — {needsText(far[0]).replace('Needs ', 'needs ')} ({distanceText(far[0].distance_pct, far[0].distance_atr)}).</>
              )}
            </div>
          ) : (
            <div className="grid gap-2 md:grid-cols-2">
              {near.map((g) => <EntryCard key={g.key} group={g} now={now} settings={settings} onToggleWatch={toggleWatch} onFocus={focus} />)}
            </div>
          )}
          {far.length > 0 && (
            <div>
              <button type="button" onClick={() => setShowFar((v) => !v)} className="text-[11px] text-apple-muted hover:text-apple-text flex items-center gap-1">
                {showFar ? <ChevronUp className="w-3 h-3" /> : <ChevronDown className="w-3 h-3" />}
                {(() => {
                  const n = far.reduce((sum, g) => sum + g.algos.length, 0);
                  return `${n} ${n === 1 ? 'algo' : 'algos'} further away`;
                })()}
              </button>
              {showFar && (
                <div className="mt-2 divide-y divide-black/[0.05] dark:divide-white/[0.06] rounded-xl border border-black/[0.06] dark:border-white/[0.08]">
                  {far.map((g) => (
                    <div key={g.key} className="flex items-center justify-between gap-2 px-3 py-2 text-[11px]">
                      <span className="flex items-center gap-1.5 min-w-0">
                        <StateChip state={g.state} />
                        <span className="text-apple-text truncate">{g.algos.map((a) => a.name).join(' · ')}</span>
                        <span className="text-apple-dim">{ASSETS[g.asset]}</span>
                      </span>
                      <span className="text-apple-muted text-right">{g.note || (g.level ? `${needsText(g).replace('Needs ', '')} · ${distanceText(g.distance_pct, g.distance_atr)}` : 'n/a')}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      ) : exits.length === 0 ? (
        <div className="rounded-xl border border-black/[0.06] dark:border-white/[0.08] p-3 text-xs text-apple-muted">No open positions on {assets.map((a) => ASSETS[a]).join(' & ')}.</div>
      ) : (
        <div className="grid gap-2 md:grid-cols-2">
          {exits.map(({ row, asset }) => <ExitCard key={`${asset}-${row.strategy_id}`} row={row} asset={asset} now={now} onFocus={focus} />)}
        </div>
      )}

      <div className="text-[10px] text-apple-dim">
        Distances use the live price; signals are only decided when the candle closes. ATR = the algo timeframe&apos;s average true range (14).
      </div>
    </div>
  );
}
