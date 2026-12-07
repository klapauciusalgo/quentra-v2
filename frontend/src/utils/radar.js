// Signal Radar helpers: grouping, ordering, wording and alert preferences.

export const TIER_RANK = { early: 1, normal: 2, tight: 3 };
export const SENSITIVITY_OPTIONS = [
  { id: 'early', label: 'Early', hint: 'within 2× ATR' },
  { id: 'normal', label: 'Normal', hint: 'within 1× ATR' },
  { id: 'tight', label: 'Tight', hint: 'within 0.5× ATR' },
];
export const DEFAULT_RADAR_SETTINGS = { sensitivity: 'normal', watch: [], onlyArmed: true };
const SETTINGS_KEY = 'quentra.radar.settings.v1';
const STATE_ORDER = { armed: 0, blocked: 1, watching: 2, unavailable: 3 };

export function loadRadarSettings(storage = globalThis.localStorage) {
  try {
    const raw = storage?.getItem(SETTINGS_KEY);
    return raw ? { ...DEFAULT_RADAR_SETTINGS, ...JSON.parse(raw) } : { ...DEFAULT_RADAR_SETTINGS };
  } catch {
    return { ...DEFAULT_RADAR_SETTINGS };
  }
}

export function saveRadarSettings(settings, storage = globalThis.localStorage) {
  try {
    storage?.setItem(SETTINGS_KEY, JSON.stringify(settings));
  } catch {
    // storage unavailable: settings live for this session only
  }
}

export function passesSensitivity(tier, sensitivity = 'normal') {
  return Boolean(tier) && (TIER_RANK[tier] || 0) >= (TIER_RANK[sensitivity] || 2);
}

/** Algos waiting on the same level share one row ("4 algos share $61,500"). */
export function groupEntries(entries = [], asset) {
  const groups = new Map();
  for (const row of entries) {
    if (!row || row.state === 'unavailable') continue;
    const key = row.level
      ? `${asset}:${row.direction}:${row.kind}:${Number(row.level).toFixed(2)}`
      : `${asset}:${row.strategy_id}`;
    const g = groups.get(key) || {
      key,
      asset,
      direction: row.direction,
      side: row.side,
      kind: row.kind,
      level: row.level,
      band: row.band,
      distance_pct: row.distance_pct,
      distance_atr: row.distance_atr,
      touched: false,
      state: row.state,
      algos: [],
      timeframes: [],
      next_checks: [],
      history: null,
      blockers: [],
      note: row.note,
    };
    g.algos.push({ id: row.strategy_id, name: row.strategy_name, timeframe: row.timeframe, state: row.state, met: row.met, total: row.total });
    if (!g.timeframes.includes(row.timeframe)) g.timeframes.push(row.timeframe);
    if (row.next_check) g.next_checks.push({ timeframe: row.timeframe, at: row.next_check });
    if (row.distance_atr !== null && row.distance_atr !== undefined && (g.distance_atr === null || g.distance_atr === undefined || row.distance_atr < g.distance_atr)) {
      g.distance_atr = row.distance_atr;
    }
    g.touched = g.touched || Boolean(row.touched);
    if ((STATE_ORDER[row.state] ?? 9) < (STATE_ORDER[g.state] ?? 9)) g.state = row.state;
    if (row.history && (!g.history || row.history.hit_rate > g.history.hit_rate)) g.history = row.history;
    for (const c of row.conditions || []) {
      if (!c.ok && c.code !== 'band' && !g.blockers.some((b) => b.code === c.code && b.label === c.label)) g.blockers.push(c);
    }
    groups.set(key, g);
  }
  return [...groups.values()].sort(compareGroups);
}

export function compareGroups(a, b) {
  const s = (STATE_ORDER[a.state] ?? 9) - (STATE_ORDER[b.state] ?? 9);
  if (s) return s;
  const da = a.distance_atr ?? Infinity;
  const db = b.distance_atr ?? Infinity;
  return da - db;
}

export function isNear(group) {
  return group.distance_atr !== null && group.distance_atr !== undefined && group.distance_atr <= 2;
}

export function needsText(group) {
  const tfs = group.timeframes.map((tf) => tf.toUpperCase()).join(' / ');
  const price = `$${Number(group.level).toLocaleString('en-US', { maximumFractionDigits: 2 })}`;
  if (group.kind === 'ma_squeeze' && group.band) {
    const [lo, hi] = group.band.map((v) => `$${Number(v).toLocaleString('en-US', { maximumFractionDigits: 2 })}`);
    return `Needs ${tfs} close between ${lo} and ${hi}`;
  }
  if (group.kind === 'regime_flip') return `Needs weekly close ${group.direction === 'SHORT' ? '≤' : '≥'} ${price}`;
  return `Needs ${tfs} close ${group.direction === 'SHORT' ? '≤' : '≥'} ${price}`;
}

export function distanceText(distancePct, distanceAtr) {
  if (distancePct === null || distancePct === undefined) return '—';
  const pct = `${Math.abs(distancePct) < 0.005 ? '0.00' : Math.abs(distancePct).toFixed(2)}% away`;
  return distanceAtr === null || distanceAtr === undefined ? pct : `${pct} · ${distanceAtr.toFixed(1)}× ATR`;
}

/** 0 (far) .. 1 (at the level); 3 ATR or more reads as empty. */
export function proximityFill(distanceAtr) {
  if (distanceAtr === null || distanceAtr === undefined) return 0;
  return Math.max(0, Math.min(1, 1 - distanceAtr / 3));
}

export function countdown(iso, now = Date.now()) {
  const t = Date.parse(iso);
  if (!Number.isFinite(t)) return '';
  const s = Math.max(0, Math.round((t - now) / 1000));
  const d = Math.floor(s / 86400);
  const h = Math.floor((s % 86400) / 3600);
  const m = Math.floor((s % 3600) / 60);
  if (d) return `${d}d ${h}h`;
  if (h) return `${h}h ${m}m`;
  return `${m}m`;
}

export function earliestCheck(group) {
  return [...(group.next_checks || [])].sort((a, b) => Date.parse(a.at) - Date.parse(b.at))[0] || null;
}

export function isWatched(algoIds, settings) {
  const watch = settings?.watch || [];
  return watch.length === 0 || algoIds.some((id) => watch.includes(id));
}

/** Whether a radar alert from the backend should surface as an in-app notification. */
export function shouldNotify(event, settings = DEFAULT_RADAR_SETTINGS) {
  if (!event || event.type !== 'RADAR_EVENT') return false;
  const ids = (event.algos || []).map((a) => a.id);
  if (!isWatched(ids, settings)) return false;
  if (event.event === 'ARMED' || event.event === 'EXIT_NEAR') return passesSensitivity(event.tier, settings.sensitivity);
  return event.event === 'ARMED_CANCELLED';
}

export function radarNotification(event) {
  const names = (event.algos || []).map((a) => a.name || a.id).join(' · ');
  const asset = event.asset === 'ETHUSDT' ? 'ETH' : 'BTC';
  const price = event.level ? `$${Number(event.level).toLocaleString('en-US', { maximumFractionDigits: 2 })}` : '';
  if (event.event === 'ARMED') {
    return { title: `NEAR ENTRY · ${names}`, detail: `${asset} · ${event.needs || 'needs close'} ${price} · ${Math.abs(event.distance_pct ?? 0).toFixed(2)}% away` };
  }
  if (event.event === 'EXIT_NEAR') {
    return { title: `NEAR EXIT · ${names}`, detail: `${asset} · ${event.label || 'exit'} ${price} · ${Math.abs(event.distance_pct ?? 0).toFixed(2)}% away` };
  }
  return { title: 'NEAR-ENTRY SETUP CANCELLED', detail: `${asset} · ${price} · moved away or filter changed` };
}
