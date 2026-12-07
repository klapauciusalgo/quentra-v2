import { useEffect, useRef, useState } from 'react';
import { buildBook, mergeTrades, serverSigFigs, spreadInfo, tickOptions } from '../../utils/orderbook';

const WS_URL = {
  testnet: 'wss://api.hyperliquid-testnet.xyz/ws',
  mainnet: 'wss://api.hyperliquid.xyz/ws',
};
const PING_MS = 30_000;
const FLUSH_MS = 100;
const DEPTH = 20; // Hyperliquid sends 20 levels per side; the panel shows as many as fit
const BACKOFF = [1000, 2000, 4000, 8000, 15000];

const EMPTY = { bids: [], asks: [], mid: null, spread: null, spreadPct: null };

/**
 * Live Hyperliquid order book + recent trades for one coin over the public
 * WebSocket (no auth). One socket per hook instance; the subscription is
 * swapped in place when the coin or grouping changes, the socket is recreated
 * only when the network changes.
 *
 * Returns { bids, asks, mid, spread, spreadPct, trades, status } plus the
 * price-grouping controls { tick, ticks, setTick }.
 */
export function useHlMarket(coin = 'BTC', network = 'testnet') {
  const ticks = tickOptions(coin);
  const [tickState, setTickState] = useState({ coin, tick: ticks[0] });
  // A coin switch resets grouping to that coin's finest tick.
  const tick = tickState.coin === coin && ticks.includes(tickState.tick) ? tickState.tick : ticks[0];
  const setTick = (t) => setTickState({ coin, tick: t });

  const [book, setBook] = useState(EMPTY);
  const [trades, setTrades] = useState([]);
  const [status, setStatus] = useState('connecting');

  const wsRef = useRef(null);
  const subRef = useRef(null); // the l2Book subscription currently active on the socket
  const want = useRef({ coin, tick, sig: null }); // what the UI wants right now
  const raw = useRef({ levels: null, bbo: null, trades: [], dirty: false });
  const refPx = useRef(null);
  const syncRef = useRef(null); // (re)subscribe to `want` on the open socket

  const net = WS_URL[network] ? network : 'testnet';

  // Socket lifecycle: connect, ping, reconnect with backoff, flush throttled state.
  useEffect(() => {
    let closed = false;
    let attempt = 0;
    let reconnectTimer = null;
    let pingTimer = null;

    const send = (msg) => {
      const ws = wsRef.current;
      if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(msg));
    };

    const bookSub = (w) => {
      const s = { type: 'l2Book', coin: w.coin };
      if (w.sig != null) s.nSigFigs = w.sig;
      return s;
    };

    // Exposed through the ref so the coin/tick effect can (re)subscribe.
    const sync = () => {
      const ws = wsRef.current;
      if (!ws || ws.readyState !== WebSocket.OPEN) return;
      const w = want.current;
      const next = bookSub(w);
      const prev = subRef.current;
      if (prev && JSON.stringify(prev.book) === JSON.stringify(next) && prev.coin === w.coin) return;
      if (prev) {
        send({ method: 'unsubscribe', subscription: prev.book });
        if (prev.coin !== w.coin) {
          send({ method: 'unsubscribe', subscription: { type: 'trades', coin: prev.coin } });
          send({ method: 'unsubscribe', subscription: { type: 'bbo', coin: prev.coin } });
        }
      }
      send({ method: 'subscribe', subscription: next });
      if (!prev || prev.coin !== w.coin) {
        send({ method: 'subscribe', subscription: { type: 'trades', coin: w.coin } });
        // Exact best bid/ask: the l2Book feed may be server-grouped at coarse
        // ticks, which would round the mid and widen the spread.
        send({ method: 'subscribe', subscription: { type: 'bbo', coin: w.coin } });
      }
      subRef.current = { book: next, coin: w.coin };
    };
    syncRef.current = sync;

    const connect = () => {
      if (closed) return;
      setStatus('connecting');
      let ws;
      try {
        ws = new WebSocket(WS_URL[net]);
      } catch {
        scheduleReconnect();
        return;
      }
      wsRef.current = ws;
      subRef.current = null;
      ws.onopen = () => {
        attempt = 0;
        sync();
        clearInterval(pingTimer);
        pingTimer = setInterval(() => send({ method: 'ping' }), PING_MS);
      };
      ws.onmessage = (ev) => {
        let msg;
        try { msg = JSON.parse(ev.data); } catch { return; }
        const w = want.current;
        if (msg.channel === 'l2Book') {
          const d = msg.data;
          if (!d || d.coin !== w.coin) return; // late message from the previous coin
          raw.current.levels = d.levels;
          raw.current.dirty = true;
        } else if (msg.channel === 'bbo') {
          const d = msg.data;
          if (!d || d.coin !== w.coin || !Array.isArray(d.bbo)) return;
          raw.current.bbo = [d.bbo[0]?.px, d.bbo[1]?.px];
          raw.current.dirty = true;
        } else if (msg.channel === 'trades') {
          const list = (Array.isArray(msg.data) ? msg.data : []).filter((t) => t.coin === w.coin);
          if (!list.length) return;
          raw.current.trades = mergeTrades(raw.current.trades, list, 50);
          raw.current.dirty = true;
        }
      };
      ws.onerror = () => { /* onclose follows and handles the retry */ };
      ws.onclose = () => {
        clearInterval(pingTimer);
        if (wsRef.current === ws) wsRef.current = null;
        subRef.current = null;
        if (!closed) scheduleReconnect();
      };
    };

    function scheduleReconnect() {
      setStatus('error');
      const delay = BACKOFF[Math.min(attempt, BACKOFF.length - 1)];
      attempt += 1;
      clearTimeout(reconnectTimer);
      reconnectTimer = setTimeout(connect, delay);
    }

    // Throttled flush: at most one React update per FLUSH_MS.
    const flushTimer = setInterval(() => {
      const r = raw.current;
      if (!r.dirty) return;
      r.dirty = false;
      if (r.levels) {
        let next = buildBook(r.levels, { tick: want.current.tick, depth: DEPTH });
        if (r.bbo) {
          const exact = spreadInfo(r.bbo[0], r.bbo[1]);
          if (exact.mid) next = { ...next, ...exact };
        }
        setBook(next);
        if (next.mid) {
          refPx.current = next.mid;
          // Pick server-side grouping once the price magnitude is known.
          const sig = serverSigFigs(want.current.tick, next.mid);
          if (sig !== want.current.sig) {
            want.current = { ...want.current, sig };
            sync();
          }
        }
      }
      setTrades(r.trades);
      setStatus('live');
    }, FLUSH_MS);

    connect();

    return () => {
      closed = true;
      clearTimeout(reconnectTimer);
      clearInterval(pingTimer);
      clearInterval(flushTimer);
      const ws = wsRef.current;
      wsRef.current = null;
      subRef.current = null;
      syncRef.current = null;
      if (ws) {
        ws.onclose = null;
        ws.onmessage = null;
        try { ws.close(); } catch { /* ignore */ }
      }
    };
  }, [net]);

  // Coin / grouping change: swap the subscription on the open socket.
  useEffect(() => {
    const coinChanged = want.current.coin !== coin;
    if (coinChanged) refPx.current = null;
    want.current = { coin, tick, sig: serverSigFigs(tick, refPx.current) };
    if (coinChanged) {
      raw.current = { levels: null, bbo: null, trades: [], dirty: false };
      setBook(EMPTY);
      setTrades([]);
    } else if (raw.current.levels) {
      raw.current.dirty = true; // regroup the current snapshot immediately
    }
    syncRef.current?.();
  }, [coin, tick]);

  // A network switch starts from an empty book as well.
  useEffect(() => {
    raw.current = { levels: null, bbo: null, trades: [], dirty: false };
    refPx.current = null;
    setBook(EMPTY);
    setTrades([]);
  }, [net]);

  return { ...book, trades, status, tick, ticks, setTick };
}

export default useHlMarket;
