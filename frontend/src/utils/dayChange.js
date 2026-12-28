// Change of BTC and ETH "today": since 00:00 UTC (07:00 in Jakarta), like the daily candle.
// The server sends the day's reference price with each tick; the direct exchange feeds the app
// falls back to do not have it, so the last one is remembered per coin for the rest of that day.
const DAY_MS = 86_400_000;
const opens = new Map();

/** Change in %, or null while today's reference price is not known (never yesterday's or a 24h figure). */
export function dayChange(ticker, now = Date.now()) {
  if (!ticker?.symbol) return null;
  if (ticker.day_open > 0) {
    const known = opens.get(ticker.symbol);
    if (!known || ticker.day >= known.day) opens.set(ticker.symbol, { day: ticker.day, open: ticker.day_open });
  }
  const start = opens.get(ticker.symbol);
  if (!start || start.day !== Math.floor(now / DAY_MS) || !(ticker.price > 0)) return null;
  return (ticker.price / start.open - 1) * 100;
}

export const TODAY_HINT = 'Since 00:00 UTC (07:00 GMT+7), when the daily candle opens';
