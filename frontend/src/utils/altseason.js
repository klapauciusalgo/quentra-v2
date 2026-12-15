// Altseason early-warning dashboard: pure helpers (unit-tested in Node).
// Data comes from GET /api/altseason (see AltseasonDashboard).

export const STATES = ['OFF', 'WATCH', 'CONFIRM', 'HOLD'];

export const STATE_META = {
  OFF: {
    label: 'OFF', tone: 'muted', cssVar: '--apple-muted',
    title: 'No altseason setup',
    blurb: 'The early-warning conditions are not met. Hold BTC, keep watching.',
  },
  WATCH: {
    label: 'WATCH', tone: 'orange', cssVar: '--apple-orange',
    title: 'Early warning is ON',
    blurb: 'Historically about 3 days before the alt/BTC trough. Aggressive: rotate into ETH at the next daily close; conservative: half now, half on CONFIRM.',
  },
  CONFIRM: {
    label: 'CONFIRM', tone: 'green', cssVar: '--apple-green',
    title: 'Rotation confirmed',
    blurb: 'WATCH fired in the last 90 days and short-term breadth vs BTC is turning up. Conservative entries complete here.',
  },
  HOLD: {
    label: 'HOLD', tone: 'blue', cssVar: '--apple-blue',
    title: 'Inside the hold window',
    blurb: 'No trigger today, but the 60-day hold window from the last trigger is still running.',
  },
};

export const normalizeState = (s) => (STATES.includes(String(s || '').toUpperCase()) ? String(s).toUpperCase() : 'OFF');
export const stateMeta = (s) => STATE_META[normalizeState(s)];

/** Plot / gauge domain per indicator (value range a gauge spans). */
export const INDICATOR_SCALES = {
  DOM_dlo365: [0, 16],
  ASI30: [0, 100],
  BR200_chg30: [-30, 30],
  ASI14_chg7: [-40, 40],
};

/** Fallback thresholds (the published rule) when the API omits a condition. */
export const DEFAULT_THRESHOLDS = {
  DOM_dlo365: { op: '>', threshold: 8.4786 },
  ASI30: { op: '<', threshold: 30 },
  BR200_chg30: { op: '>', threshold: 4 },
  ASI14_chg7: { op: '>', threshold: 4 },
};

const clamp = (v, lo = 0, hi = 1) => Math.min(hi, Math.max(lo, v));
export const isNum = (v) => typeof v === 'number' && Number.isFinite(v);

export function isMet(op, value, threshold) {
  if (!isNum(value) || !isNum(threshold)) return false;
  return op === '<' ? value < threshold : value > threshold;
}

/**
 * How far one condition is from triggering.
 * gap      : signed move still needed (> 0 not met yet, <= 0 met), in the condition's unit
 * progress : 0..1 along the scale from the "far" end to the threshold (1 = at or past trigger)
 * valuePos / thresholdPos : 0..1 positions on the gauge domain
 */
export function conditionProgress(cond) {
  const key = cond?.key;
  const op = cond?.op === '<' ? '<' : '>';
  const threshold = isNum(cond?.threshold) ? cond.threshold : DEFAULT_THRESHOLDS[key]?.threshold ?? null;
  const value = isNum(cond?.value) ? cond.value : null;
  let [lo, hi] = INDICATOR_SCALES[key] || [null, null];
  if (!isNum(lo) || !isNum(hi)) {
    const ref = Math.abs(threshold ?? 1) || 1;
    lo = (threshold ?? 0) - ref * 2;
    hi = (threshold ?? 0) + ref * 2;
  }
  // Widen the domain if today's value falls outside it, so the marker stays on scale.
  if (value !== null) { lo = Math.min(lo, value); hi = Math.max(hi, value); }
  const span = hi - lo || 1;
  const pos = (v) => (isNum(v) ? clamp((v - lo) / span) : null);
  const met = typeof cond?.met === 'boolean' ? cond.met : isMet(op, value, threshold);
  if (value === null || threshold === null) {
    return { key, op, value, threshold, met: false, gap: null, progress: null, valuePos: pos(value), thresholdPos: pos(threshold), domain: [lo, hi], known: false };
  }
  const gap = op === '>' ? threshold - value : value - threshold;
  const progress = op === '>'
    ? clamp((value - lo) / ((threshold - lo) || 1))
    : clamp((hi - value) / ((hi - threshold) || 1));
  return { key, op, value, threshold, met, gap, progress: met ? 1 : Math.min(progress, 0.99), valuePos: pos(value), thresholdPos: pos(threshold), domain: [lo, hi], known: true };
}

const unitSuffix = (unit) => (unit === '%' ? '' : unit ? ` ${unit}` : '');

/** Plain-language distance to trigger, e.g. "needs +6.3 pp" / "needs −46 to go below 30". */
export function gapLabel(cond) {
  const p = conditionProgress(cond);
  if (!p.known) return 'No data';
  if (p.met) return 'Condition met';
  const amount = fmtNum(Math.abs(p.gap), Math.abs(p.gap) < 10 ? 1 : 0);
  return p.op === '>'
    ? `Needs +${amount}${unitSuffix(cond.unit)} to trigger`
    : `Needs −${amount}${unitSuffix(cond.unit)} to trigger`;
}

/** Count of met conditions and the 0..1 readiness share. */
export function readiness(conditions = [], apiReadiness) {
  const list = Array.isArray(conditions) ? conditions : [];
  const met = list.filter((c) => conditionProgress(c).met).length;
  const total = list.length || 3;
  const share = isNum(apiReadiness) ? clamp(apiReadiness) : met / total;
  return { met: isNum(apiReadiness) && list.length === 0 ? Math.round(share * total) : met, total, share };
}

// --- dates ---------------------------------------------------------------

const DAY_MS = 86_400_000;
export const parseDay = (d) => (typeof d === 'string' && /^\d{4}-\d{2}-\d{2}/.test(d) ? Date.parse(`${d.slice(0, 10)}T00:00:00Z`) : NaN);
export function daysBetween(a, b) {
  const x = parseDay(a); const y = parseDay(b);
  return Number.isFinite(x) && Number.isFinite(y) ? Math.round((y - x) / DAY_MS) : null;
}
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
export function fmtDate(d, { short = false } = {}) {
  const t = parseDay(d);
  if (!Number.isFinite(t)) return '—';
  const x = new Date(t);
  const m = MONTHS[x.getUTCMonth()];
  return short ? `${m} ${String(x.getUTCFullYear()).slice(2)}` : `${x.getUTCDate()} ${m} ${x.getUTCFullYear()}`;
}
export function fmtDaysAgo(n) {
  if (!isNum(n)) return '—';
  if (n <= 0) return 'today';
  if (n === 1) return '1 day ago';
  if (n < 60) return `${n} days ago`;
  if (n < 730) return `${Math.round(n / 30.4)} months ago`;
  return `${(n / 365).toFixed(1)} years ago`;
}

// --- numbers -------------------------------------------------------------

export function fmtNum(v, digits = 1) {
  if (!isNum(v)) return '—';
  return v.toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits });
}
export function fmtSigned(v, digits = 1) {
  if (!isNum(v)) return '—';
  const s = fmtNum(Math.abs(v), digits);
  return v > 0 ? `+${s}` : v < 0 ? `−${s}` : s;
}
export function fmtValue(v, unit, digits) {
  if (!isNum(v)) return '—';
  const d = digits ?? (Math.abs(v) < 10 && !Number.isInteger(v) ? 2 : 0);
  if (unit === '%') return `${fmtNum(v, d)}%`;
  if (unit === 'pp' || unit === 'pts') return `${fmtSigned(v, d)} ${unit}`;
  return fmtNum(v, d);
}
export function fmtMultiple(v) {
  if (!isNum(v)) return '—';
  return `${v >= 10 ? fmtNum(v, 1) : fmtNum(v, 2)}x`;
}
export const fmtPctInt = (v) => (isNum(v) ? `${Math.round(v * 100)}%` : '—');

/** Lead of an alert vs a trough: positive lead = days before the trough. */
export function leadLabel(lead) {
  if (!isNum(lead)) return '—';
  const n = Math.round(Math.abs(lead));
  if (n === 0) return 'on the trough';
  return lead > 0 ? `${n}d before` : `${n}d after`;
}

// --- reading ------------------------------------------------------------

const condValue = (conds, key) => conds.find((c) => c.key === key)?.value;

/** One plain-language sentence about today's market for the hero card. */
export function plainReading(data) {
  if (!data) return '';
  const state = normalizeState(data.state);
  const conds = data.watch?.conditions || [];
  const ctx = data.context || {};
  const { met, total } = readiness(conds, data.readiness);
  if (state === 'CONFIRM') return 'Rotation into alts is confirmed: historically this is when the altseason has most of its run ahead.';
  if (state === 'WATCH') return 'Early warning: BTC season has matured, alts capitulated against BTC and are starting to recover in USD.';
  if (state === 'HOLD') {
    const left = data.hold?.days_left;
    return `No new trigger today, but the hold window from the last signal is still open${isNum(left) ? ` (${left} days left)` : ''}.`;
  }
  const asi = isNum(ctx.asi30) ? ctx.asi30 : condValue(conds, 'ASI30');
  const bear = (isNum(ctx.btc_vs_sma200_pct) && ctx.btc_vs_sma200_pct < 0) || (isNum(ctx.br200) && ctx.br200 < 30);
  if (isNum(asi) && asi >= 50 && bear) return 'Alts are winning vs BTC inside a bear market — not a real altseason setup.';
  if (met === 0) return `None of the ${total} early-warning conditions are met — no altseason setup is forming.`;
  if (met === total - 1) return `${met} of ${total} conditions are met — close, but the rule needs all of them on the same day.`;
  return `${met} of ${total} conditions are met — a setup is not in place yet.`;
}

// --- series & chart -----------------------------------------------------

export const RANGES = [
  { value: '1Y', label: '1Y', days: 365 },
  { value: '3Y', label: '3Y', days: 365 * 3 },
  { value: 'ALL', label: 'All', days: null },
];

/** Keep the rows inside the selected range, ending at the last row. */
export function filterRange(series, range) {
  const rows = Array.isArray(series) ? series : [];
  const r = RANGES.find((x) => x.value === range);
  if (!r?.days || !rows.length) return rows;
  const end = parseDay(rows[rows.length - 1].d);
  const start = end - r.days * DAY_MS;
  let i = 0;
  while (i < rows.length && parseDay(rows[i].d) < start) i += 1;
  return rows.slice(i);
}

/** Index of the row nearest to time t (rows sorted by date). */
export function nearestIndex(rows, t) {
  if (!rows?.length) return -1;
  let lo = 0; let hi = rows.length - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (parseDay(rows[mid].d) <= t) lo = mid; else hi = mid;
  }
  return Math.abs(parseDay(rows[hi].d) - t) < Math.abs(parseDay(rows[lo].d) - t) ? hi : lo;
}

/** Contiguous runs where predicate(row) is true -> [{ start, end }] (dates). */
export function runs(rows, predicate) {
  const out = [];
  let cur = null;
  for (const r of rows || []) {
    if (predicate(r)) {
      if (!cur) cur = { start: r.d, end: r.d };
      else cur.end = r.d;
    } else if (cur) { out.push(cur); cur = null; }
  }
  if (cur) out.push(cur);
  return out;
}

/** Signal-on windows: days with watch conditions met or inside the hold window. */
export const holdWindows = (rows) => runs(rows, (r) => Boolean(r.watch || r.confirm || r.hold));

/** Min / max of a numeric field, ignoring nulls (and non-positive values for log scales). */
export function extent(rows, key, { positive = false } = {}) {
  let lo = Infinity; let hi = -Infinity;
  for (const r of rows || []) {
    const v = r[key];
    if (!isNum(v) || (positive && v <= 0)) continue;
    if (v < lo) lo = v;
    if (v > hi) hi = v;
  }
  return lo === Infinity ? null : [lo, hi];
}

/** Log-scale tick values (1-2-5 per decade) covering [lo, hi]. */
export function logTicks(lo, hi, max = 6) {
  if (!(lo > 0) || !(hi > 0)) return [];
  const out = [];
  for (let e = Math.floor(Math.log10(lo)); e <= Math.ceil(Math.log10(hi)); e += 1) {
    for (const m of [1, 2, 5]) {
      const v = m * 10 ** e;
      if (v >= lo && v <= hi) out.push(Number(v.toPrecision(3)));
    }
  }
  if (out.length <= max) return out;
  const step = Math.ceil(out.length / max);
  return out.filter((_, i) => i % step === 0);
}

/** Linear "nice" ticks. */
export function linearTicks(lo, hi, count = 4) {
  if (!isNum(lo) || !isNum(hi) || hi <= lo) return isNum(lo) ? [lo] : [];
  const raw = (hi - lo) / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) || raw;
  const out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(Number(v.toFixed(6)));
  return out;
}

/** Year boundaries inside [t0, t1] (ms) for the time axis. */
export function yearTicks(t0, t1) {
  const out = [];
  if (!isNum(t0) || !isNum(t1)) return out;
  const spanYears = (t1 - t0) / (365 * DAY_MS);
  const step = spanYears > 6 ? 2 : 1;
  for (let y = new Date(t0).getUTCFullYear() + 1; y <= new Date(t1).getUTCFullYear(); y += 1) {
    if (y % step === 0 || step === 1) out.push({ t: Date.UTC(y, 0, 1), label: String(y) });
  }
  if (spanYears <= 1.5) {
    // Quarter ticks for short ranges.
    const q = [];
    const s = new Date(t0);
    for (let y = s.getUTCFullYear(), m = Math.ceil((s.getUTCMonth() + 1) / 3) * 3; ; m += 3) {
      if (m >= 12) { y += 1; m -= 12; }
      const t = Date.UTC(y, m, 1);
      if (t > t1) break;
      if (t >= t0) q.push({ t, label: m === 0 ? String(y) : MONTHS[m] });
    }
    return q;
  }
  return out;
}

// --- tables -------------------------------------------------------------

/** Episodes plus false WATCH alarms, newest first. */
export function episodeRows(episodes = [], alerts = []) {
  const eps = (Array.isArray(episodes) ? episodes : []).map((e) => ({ ...e, kind: 'episode' }));
  const falses = (Array.isArray(alerts) ? alerts : [])
    .filter((a) => a.false_positive && a.stage === 'watch')
    .map((a) => ({ kind: 'false', watch_date: a.date, trough: a.date, cls: 'false' }));
  return [...eps, ...falses].sort((a, b) => (parseDay(b.trough) || 0) - (parseDay(a.trough) || 0));
}

export const VERDICT_META = {
  works: { label: 'Works', tone: 'green' },
  weak: { label: 'Weak', tone: 'orange' },
  random: { label: 'Like random', tone: 'red' },
};
export const verdictMeta = (v) => VERDICT_META[v] || { label: v || '—', tone: 'muted' };

/** Last alert of each stage + days since, relative to the data's last date. */
export function lastAlertInfo(data) {
  const last = data?.last_date;
  const watch = data?.watch?.last_alert || null;
  const confirm = data?.confirm?.last_alert || null;
  const latest = [watch, confirm].filter(Boolean).sort().pop() || null;
  return { latest, watch, confirm, daysSince: latest ? daysBetween(latest, last) : null };
}

/** Defensive normalisation of the API payload (arrays always arrays, series sorted). */
export function normalizeAltseason(raw) {
  if (!raw || typeof raw !== 'object') return null;
  const arr = (v) => (Array.isArray(v) ? v : []);
  const series = arr(raw.series).filter((r) => r && Number.isFinite(parseDay(r.d)));
  series.sort((a, b) => parseDay(a.d) - parseDay(b.d));
  return {
    ...raw,
    state: normalizeState(raw.state),
    watch: { ...(raw.watch || {}), conditions: arr(raw.watch?.conditions) },
    confirm: { ...(raw.confirm || {}), conditions: arr(raw.confirm?.conditions) },
    hold: raw.hold || {},
    context: raw.context || {},
    series,
    alerts: arr(raw.alerts),
    episodes: arr(raw.episodes),
    neutral_episodes: arr(raw.neutral_episodes),
    summary: raw.summary || {},
    validation: arr(raw.validation),
    benchmarks: arr(raw.benchmarks),
    trading: arr(raw.trading),
    trading_cycles: arr(raw.trading_cycles),
    limitations: arr(raw.limitations),
  };
}

/** Threshold (op + value) for an indicator key, from the API when present. */
export function thresholdFor(data, key) {
  const c = [...(data?.watch?.conditions || []), ...(data?.confirm?.conditions || [])].find((x) => x.key === key);
  if (c && isNum(c.threshold)) return { op: c.op === '<' ? '<' : '>', threshold: c.threshold };
  return DEFAULT_THRESHOLDS[key] || null;
}
