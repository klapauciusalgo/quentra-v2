const UTC_PLUS_7 = 'Asia/Jakarta';
const UTC_PLUS_7_FORMATTER = new Intl.DateTimeFormat('en-US', {
  timeZone: UTC_PLUS_7,
  day: '2-digit',
  month: 'short',
  year: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
  hourCycle: 'h23',
});

export function toUtcDate(time) {
  if (time instanceof Date) return Number.isNaN(time.getTime()) ? null : time;

  if (typeof time === 'number' && Number.isFinite(time)) {
    return new Date((time > 1e12 ? time : time * 1000));
  }

  if (time && typeof time === 'object' && 'year' in time && 'month' in time && 'day' in time) {
    return new Date(Date.UTC(time.year, time.month - 1, time.day));
  }

  if (typeof time !== 'string' || !time.trim()) return null;
  const text = time.trim();
  const normalized = text.endsWith(' UTC')
    ? `${text.slice(0, -4).trim()}Z`
    : /(?:Z|[+-]\d{2}:?\d{2})$/.test(text)
      ? text
      : `${text.replace(' ', 'T')}Z`;
  const parsed = new Date(normalized);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

function getParts(time) {
  const date = toUtcDate(time);
  if (!date) return null;

  return Object.fromEntries(
    UTC_PLUS_7_FORMATTER
      .formatToParts(date)
      .filter(({ type }) => type !== 'literal')
      .map(({ type, value }) => [type, value]),
  );
}

export function formatUtcPlus7Time(time) {
  const parts = getParts(time);
  if (!parts) return '';
  return `${parts.day} ${parts.month} ${parts.year}, ${parts.hour}:${parts.minute}`;
}

export function formatUtcPlus7EventTime(time) {
  const parts = getParts(time);
  if (!parts) return '';
  return `${parts.day} ${parts.month} ${parts.year}, ${parts.hour}:${parts.minute}:${parts.second}`;
}

export function formatUtcPlus7Tick(time, tickMarkType) {
  const parts = getParts(time);
  if (!parts) return '';

  // Lightweight Charts TickMarkType: Year=0, Month=1, DayOfMonth=2,
  // Time=3, TimeWithSeconds=4.
  if (tickMarkType === 0) return parts.year;
  if (tickMarkType === 1) return `${parts.month} ${parts.year.slice(-2)}`;
  if (tickMarkType === 2) return `${parts.day} ${parts.month}`;
  if (tickMarkType === 4) return `${parts.hour}:${parts.minute}:${parts.second}`;
  return `${parts.hour}:${parts.minute}`;
}

// ---------------------------------------------------------------------------
// App-wide display time: every timestamp in the terminal is shown in WIB
// (UTC+7, Asia/Jakarta), whatever the browser's own time zone is.

export const DISPLAY_TZ = UTC_PLUS_7;
export const DISPLAY_TZ_LABEL = 'WIB';

const CANDLE_SECONDS = { '1m': 60, '5m': 300, '15m': 900, '30m': 1800, '1h': 3600, '2h': 7200, '4h': 14400, '1d': 86400, '1w': 604800 };

const pad2 = (n) => String(n).padStart(2, '0');

function wibFields(time) {
  const date = toUtcDate(time);
  if (!date) return null;
  // WIB has no DST, so a fixed +7h shift is exact.
  const d = new Date(date.getTime() + 7 * 3600 * 1000);
  return {
    y: d.getUTCFullYear(), mo: pad2(d.getUTCMonth() + 1), d: pad2(d.getUTCDate()),
    h: pad2(d.getUTCHours()), mi: pad2(d.getUTCMinutes()), s: pad2(d.getUTCSeconds()),
  };
}

/** "2026-12-09 12:00" (WIB). Options: seconds, date (false = time only), suffix (append " WIB"). */
export function formatWib(time, { seconds = false, date = true, suffix = false } = {}) {
  const f = wibFields(time);
  if (!f) return '';
  const clock = `${f.h}:${f.mi}${seconds ? `:${f.s}` : ''}`;
  const text = date ? `${f.y}-${f.mo}-${f.d} ${clock}` : clock;
  return suffix ? `${text} ${DISPLAY_TZ_LABEL}` : text;
}

/** "2026-12-09" (WIB calendar date). */
export function formatWibDate(time) {
  const f = wibFields(time);
  return f ? `${f.y}-${f.mo}-${f.d}` : '';
}

/**
 * Trade/candle labels from the backend are candle-OPEN times in UTC. The algo
 * acts when that candle closes, so the execution time is open + timeframe.
 */
export function candleCloseTime(label, timeframe) {
  const date = toUtcDate(label);
  if (!date) return null;
  const secs = CANDLE_SECONDS[String(timeframe || '').toLowerCase()] || 0;
  return new Date(date.getTime() + secs * 1000);
}

/** Execution time of a trade event (candle close) in WIB: "2026-12-09 12:00". */
export function formatTradeTimeWib(label, timeframe, opts) {
  const close = candleCloseTime(label, timeframe);
  return close ? formatWib(close, opts) : '';
}
