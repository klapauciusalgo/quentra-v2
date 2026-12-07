import test from 'node:test';
import assert from 'node:assert/strict';
import {
  canonicalLabel,
  signalEventKey,
  candleCloseIso,
  eventFromWsMessage,
  mergeSignalEvents,
  pruneLiveEvents,
  countUnreadEvents,
  formatEventTime,
} from './notificationUtils.js';

test('event keys match the backend feed identity', () => {
  assert.equal(canonicalLabel('2026-10-26 00:00:00'), '2026-10-26 00:00:00');
  assert.equal(canonicalLabel('2026-10-26T00:00:00Z'), '2026-10-26 00:00:00');
  assert.equal(
    signalEventKey('ENTRY', 'BTCUSDT', 'pure-macro-weekly-ma55', '2026-10-26 00:00:00'),
    'ENTRY:BTCUSDT:pure-macro-weekly-ma55:2026-10-26 00:00:00',
  );
});

test('algo acts at candle close, not at the candle-open label', () => {
  assert.equal(candleCloseIso('2026-10-26 00:00:00', '1w'), '2026-11-02T00:00:00Z');
  assert.equal(candleCloseIso('2026-10-06 15:30:00', '30m'), '2026-10-06T16:00:00Z');
});

test('live entry and exit messages become activation events', () => {
  const entry = eventFromWsMessage({
    type: 'NEW_SIGNAL',
    asset: 'ETHUSDT',
    event_time: '2026-12-02T05:00:00Z',
    ticket: { strategy_id: 'pippo-30m-alpha', strategy_name: 'Aurelis', direction: 'LONG', timeframe: '30m', entry_time: '2026-12-02 04:30:00', entry_price: 2000 },
  });
  assert.equal(entry.type, 'ALGO_ACTIVATED');
  assert.equal(entry.action, 'BUY');
  assert.equal(entry.event_key, 'ENTRY:ETHUSDT:pippo-30m-alpha:2026-12-02 04:30:00');

  const exit = eventFromWsMessage({
    type: 'SIGNAL_EXIT',
    asset: 'ETHUSDT',
    strategy_id: 'pippo-30m-alpha',
    strategy_name: 'Aurelis',
    event_time: '2026-12-02T09:00:00Z',
    trade: { side: 'LONG', entry_time: '2026-12-02 04:30:00', exit_time: '2026-12-02 08:30:00', exit_price: 2050, net_return_pct: 2.32, reason: 'Structure_Exit' },
  });
  assert.equal(exit.type, 'ALGO_DEACTIVATED');
  assert.equal(exit.pnl_pct, 2.32);
  assert.equal(exit.event_key, 'EXIT:ETHUSDT:pippo-30m-alpha:2026-12-02 04:30:00');
});

test('simulated demo tickets and market data are not notifications', () => {
  assert.equal(eventFromWsMessage({ type: 'NEW_SIGNAL', simulated: true, ticket: { strategy_id: 'x' } }), null);
  assert.equal(eventFromWsMessage({ type: 'TICKER', data: {} }), null);
  assert.equal(eventFromWsMessage({ type: 'KLINE', candle: {} }), null);
});

test('feed events replace live copies and are sorted newest first', () => {
  const live = [
    { event_key: 'ENTRY:BTCUSDT:a:2026-12-02 04:30:00', event_time: '2026-12-02T05:00:00Z', live: true },
    { event_key: 'BREAKEVEN_LOCKED:BTCUSDT:a:x', event_time: '2026-12-02T06:00:00Z', live: true },
  ];
  const feed = [
    { event_key: 'ENTRY:BTCUSDT:a:2026-12-02 04:30:00', event_time: '2026-12-02T05:00:00Z' },
    { event_key: 'EXIT:BTCUSDT:b:2026-11-01 00:00:00', event_time: '2026-11-02T00:00:00Z' },
  ];
  const merged = mergeSignalEvents(feed, live);
  assert.deepEqual(merged.map((event) => event.event_key), [
    'BREAKEVEN_LOCKED:BTCUSDT:a:x',
    'ENTRY:BTCUSDT:a:2026-12-02 04:30:00',
    'EXIT:BTCUSDT:b:2026-11-01 00:00:00',
  ]);
  assert.equal(merged[1].live, undefined);
  assert.deepEqual(pruneLiveEvents(live, feed).map((event) => event.event_key), ['BREAKEVEN_LOCKED:BTCUSDT:a:x']);
});

test('unread count and WIB time formatting', () => {
  const events = [{ event_time: '2026-12-02T05:00:00Z' }, { event_time: '2026-11-02T00:00:00Z' }];
  assert.equal(countUnreadEvents(events, '2026-12-01T00:00:00Z'), 1);
  assert.equal(countUnreadEvents(events, null), 2);
  assert.equal(formatEventTime('2026-11-02T00:00:00Z'), '02 Nov 2026, 07:00 WIB');
});
