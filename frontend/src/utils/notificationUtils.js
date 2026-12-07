import { formatUtcPlus7EventTime, toUtcDate } from './chartTime.js';

// Algo activity notifications.
//
// The backend /api/signals/feed is the source of truth: it lists which algos
// are active right now and every activation/deactivation from the trade
// ledger. Live WebSocket events are shown immediately and share the same
// event_key, so the next feed refresh replaces them instead of duplicating.

const TIMEFRAME_SECONDS = { '30m': 1800, '1h': 3600, '4h': 14400, '1d': 86400, '1w': 604800 };
export const MAX_SIGNAL_EVENTS = 30;

function pad(value) {
  return String(value).padStart(2, '0');
}

/** Candle-open label ("2026-10-26 00:00:00") in canonical UTC form. */
export function canonicalLabel(label) {
  const date = toUtcDate(label);
  if (!date) return String(label ?? '');
  return `${date.getUTCFullYear()}-${pad(date.getUTCMonth() + 1)}-${pad(date.getUTCDate())} `
    + `${pad(date.getUTCHours())}:${pad(date.getUTCMinutes())}:${pad(date.getUTCSeconds())}`;
}

/** Same identity as backend signal_feed.event_key. */
export function signalEventKey(kind, asset, strategyId, entryLabel) {
  return `${kind}:${asset || 'BTCUSDT'}:${strategyId || ''}:${canonicalLabel(entryLabel)}`;
}

/** Candle-open label + timeframe -> ISO time at which the algo acted. */
export function candleCloseIso(label, timeframe) {
  const date = toUtcDate(label);
  if (!date) return null;
  const seconds = TIMEFRAME_SECONDS[String(timeframe || '').toLowerCase()] || 0;
  return new Date(date.getTime() + seconds * 1000).toISOString().replace('.000Z', 'Z');
}

/**
 * Convert a backend WebSocket message into a notification event, or null when
 * it is not an algo lifecycle event (tickers, klines, simulated demo tickets).
 */
export function eventFromWsMessage(msg) {
  if (!msg || typeof msg !== 'object' || msg.simulated) return null;
  const asset = msg.asset || msg.ticket?.asset || msg.trade?.asset || 'BTCUSDT';

  if (msg.type === 'NEW_SIGNAL' && msg.ticket?.strategy_id) {
    const ticket = msg.ticket;
    const direction = String(ticket.direction || 'LONG').toUpperCase();
    const timeframe = ticket.timeframe || msg.timeframe;
    return {
      type: 'ALGO_ACTIVATED',
      event_key: signalEventKey('ENTRY', asset, ticket.strategy_id, ticket.entry_time || msg.candle_time),
      event_time: msg.event_time || candleCloseIso(ticket.entry_time || msg.candle_time, timeframe),
      asset,
      strategy_id: ticket.strategy_id,
      strategy_name: ticket.strategy_name || ticket.strategy_id,
      timeframe,
      direction,
      action: direction === 'SHORT' ? 'SELL' : 'BUY',
      price: ticket.entry_price,
      live: true,
    };
  }

  if ((msg.type === 'SIGNAL_EXIT' || msg.type === 'POSITION_CLOSED') && msg.trade) {
    const trade = msg.trade;
    const strategyId = msg.strategy_id || trade.strategy_id;
    if (!strategyId) return null;
    const direction = String(trade.side || trade.type || 'LONG').toUpperCase();
    return {
      type: 'ALGO_DEACTIVATED',
      event_key: signalEventKey('EXIT', asset, strategyId, trade.entry_time),
      event_time: msg.event_time || candleCloseIso(trade.exit_time, msg.timeframe),
      asset,
      strategy_id: strategyId,
      strategy_name: msg.strategy_name || trade.strategy_name || strategyId,
      timeframe: msg.timeframe,
      direction,
      action: direction === 'SHORT' ? 'SELL' : 'BUY',
      price: trade.exit_price,
      pnl_pct: trade.net_return_pct,
      reason: trade.reason || trade.exit_reason,
      live: true,
    };
  }

  if ((msg.type === 'BREAKEVEN_LOCKED' || msg.type === 'PARTIAL_TAKE_PROFIT') && msg.strategy_id) {
    const eventTime = msg.event_time || msg.timestamp;
    return {
      type: msg.type,
      event_key: `${msg.type}:${asset}:${msg.strategy_id}:${eventTime}`,
      event_time: eventTime,
      asset,
      strategy_id: msg.strategy_id,
      strategy_name: msg.strategy_name || msg.strategy_id,
      timeframe: msg.timeframe,
      price: msg.price,
      new_stop_loss: msg.new_stop_loss,
      partial_pct: msg.partial_pct,
      live: true,
    };
  }
  return null;
}

function eventTimestamp(event) {
  return toUtcDate(event?.event_time)?.getTime() || 0;
}

/** Feed events win over live copies with the same key; newest first. */
export function mergeSignalEvents(feedEvents = [], liveEvents = [], limit = MAX_SIGNAL_EVENTS) {
  const byKey = new Map();
  for (const event of liveEvents || []) {
    if (event?.event_key) byKey.set(event.event_key, event);
  }
  for (const event of feedEvents || []) {
    if (event?.event_key) byKey.set(event.event_key, event);
  }
  return [...byKey.values()]
    .sort((left, right) => eventTimestamp(right) - eventTimestamp(left))
    .slice(0, limit);
}

/** Drop live-only events once the feed has caught up past them. */
export function pruneLiveEvents(liveEvents = [], feedEvents = []) {
  const feedKeys = new Set((feedEvents || []).map((event) => event.event_key));
  return (liveEvents || []).filter((event) => !feedKeys.has(event.event_key));
}

export function countUnreadEvents(events = [], lastSeenIso = null) {
  const lastSeen = toUtcDate(lastSeenIso)?.getTime() || 0;
  return (events || []).filter((event) => eventTimestamp(event) > lastSeen).length;
}

/** "02 Nov 2026, 07:00 WIB" */
export function formatEventTime(eventTime) {
  const formatted = formatUtcPlus7EventTime(eventTime);
  return formatted ? `${formatted.slice(0, -3)} WIB` : '';
}
