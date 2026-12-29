import { useCallback, useEffect, useRef, useState } from 'react';
import { API_BASE } from '../../config';
import { mergeCandles, parseKlineMessage } from '../../utils/markets';

const STREAM = 'wss://stream.binance.com:9443/ws';
const PAGE = 1000;
export const MAX_BARS = 10_000;
const RESYNC_LIVE_MS = 60_000; // fills anything the stream missed
const POLL_MS = 10_000; // when the stream is blocked or down
const EMPTY = { candles: [], loading: true, error: null, live: false, hasMore: false, loadingOlder: false };

async function fetchPage(symbol, interval, signal, { endTime, limit = PAGE } = {}) {
  const q = new URLSearchParams({ symbol, interval, limit });
  if (endTime) q.set('end_time', endTime);
  const res = await fetch(`${API_BASE}/api/markets/klines?${q}`, { signal, cache: 'no-store' });
  const body = await res.json().catch(() => null);
  if (!res.ok || !Array.isArray(body?.candles)) {
    const err = new Error(typeof body?.detail === 'string' ? body.detail : 'The chart data is not available right now.');
    err.status = res.status;
    throw err;
  }
  // Never draw another coin's candles under this name.
  if (body.symbol !== symbol || body.interval !== interval) throw new Error('The server answered with a different chart.');
  return body;
}

/**
 * Candles of one coin: REST for history, Binance's public stream for the running bar.
 * Without the stream (blocked by a network, for instance) the latest bars are polled.
 */
export function useMarketCandles(symbol, interval) {
  const key = `${symbol}|${interval}`;
  const [state, setState] = useState({ ...EMPTY, key });
  const [attempt, setAttempt] = useState(0);
  const ref = useRef(null);
  const retry = useCallback(() => setAttempt((n) => n + 1), []);

  useEffect(() => {
    const ctrl = new AbortController();
    const session = { ctrl, candles: [], hasMore: false, busy: false };
    ref.current = session;
    let socket = null, timer = null, reconnect = null, failures = 0, live = false, last = 0;
    const set = (patch) => { if (!ctrl.signal.aborted) setState((s) => ({ ...(s.key === key ? s : { ...EMPTY, key }), ...patch })); };
    const put = (bars, patch = {}) => {
      session.candles = mergeCandles(session.candles, bars);
      set({ candles: session.candles, ...patch });
    };
    setState({ ...EMPTY, key });

    const sync = async () => {
      clearTimeout(timer);
      if (!document.hidden) {
        try {
          const first = !session.candles.length;
          // After a long sleep the gap can exceed a short page, so ask for a full one.
          const long = first || Date.now() - last > 5 * 60_000;
          const body = await fetchPage(symbol, interval, ctrl.signal, { limit: long ? PAGE : 5 });
          last = Date.now();
          if (first) session.hasMore = body.has_more;
          else if (body.candles[0]?.time > session.candles.at(-1).time) {
            session.candles = []; // the gap is longer than a page: start over instead of drawing a hole
            session.hasMore = body.has_more;
          }
          put(body.candles, { loading: false, error: null, hasMore: session.hasMore });
        } catch (e) {
          if (ctrl.signal.aborted) return;
          set({ loading: false, error: e instanceof TypeError ? 'No connection to the server.' : e.message });
          if (e.status === 404) return; // not a tradable pair: retrying cannot help
        }
      }
      if (!ctrl.signal.aborted) { clearTimeout(timer); timer = setTimeout(sync, live ? RESYNC_LIVE_MS : POLL_MS); }
    };

    const connect = () => {
      if (ctrl.signal.aborted) return;
      try { socket = new WebSocket(`${STREAM}/${symbol.toLowerCase()}@kline_${interval}`); } catch { return; }
      const mine = socket;
      mine.onopen = () => { if (ctrl.signal.aborted) return; failures = 0; live = true; set({ live: true }); if (session.candles.length) sync(); };
      mine.onmessage = (event) => {
        const msg = parseKlineMessage(event.data);
        // Before the history is in there is nothing to attach a bar to.
        if (!msg || msg.symbol !== symbol || msg.interval !== interval || !session.candles.length) return;
        if (msg.candle.time < session.candles.at(-1).time) return;
        put([msg.candle], { error: null });
      };
      mine.onclose = () => {
        if (ctrl.signal.aborted) return;
        if (live) { live = false; set({ live: false }); sync(); }
        failures += 1;
        reconnect = setTimeout(connect, Math.min(60_000, 2_000 * 2 ** failures));
      };
    };
    const onVisible = () => { if (!document.hidden) sync(); };

    sync();
    connect();
    document.addEventListener('visibilitychange', onVisible);
    return () => {
      ctrl.abort();
      clearTimeout(timer);
      clearTimeout(reconnect);
      document.removeEventListener('visibilitychange', onVisible);
      if (socket) { socket.onopen = socket.onmessage = socket.onclose = null; socket.close(); }
    };
  }, [symbol, interval, key, attempt]);

  const loadOlder = useCallback(async () => {
    const s = ref.current;
    if (!s || s.busy || !s.hasMore || !s.candles.length || s.candles.length >= MAX_BARS) return;
    s.busy = true;
    setState((v) => ({ ...v, loadingOlder: true }));
    try {
      const body = await fetchPage(symbol, interval, s.ctrl.signal, { endTime: s.candles[0].time });
      s.hasMore = body.has_more && body.candles.length > 0;
      s.candles = mergeCandles(s.candles, body.candles);
      if (!s.ctrl.signal.aborted) setState((v) => ({ ...v, candles: s.candles, hasMore: s.hasMore }));
    } catch { /* scrolling again retries */ } finally {
      s.busy = false;
      if (!s.ctrl.signal.aborted) setState((v) => ({ ...v, loadingOlder: false }));
    }
  }, [symbol, interval]);

  // On the render right after a switch the state still belongs to the previous coin.
  return { ...(state.key === key ? state : { ...EMPTY, key }), loadOlder, retry };
}
