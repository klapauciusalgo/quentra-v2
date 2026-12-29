import { useCallback, useEffect, useState, useSyncExternalStore } from 'react';
import { API_BASE } from '../../config';
import { marketPrefs } from './marketPrefsStore';

const RETRY_MS = 20_000;

async function get(path, signal) {
  const res = await fetch(`${API_BASE}/api/markets/${path}`, { signal, cache: 'no-store', credentials: 'include' });
  const body = await res.json().catch(() => null);
  if (!res.ok) throw Object.assign(new Error(typeof body?.detail === 'string' ? body.detail : 'The algo could not be calculated right now.'), { status: res.status });
  return body;
}

export const fetchAlgos = (signal) => get('algos', signal).then((b) => b.algos);

/** The algo laid over `symbol`: { id, choose, data, loading, error, retry }. Follows every candle the
 * algo closes. The choice belongs to the account and holds for every coin; the results are never kept. */
export function useAlgo(symbol) {
  const { algo: id } = useSyncExternalStore(marketPrefs.subscribe, marketPrefs.snapshot);
  const [state, setState] = useState({ key: null, data: null, error: null });
  const [attempt, setAttempt] = useState(0);
  const key = id ? `${symbol}|${id}` : null;

  useEffect(() => {
    if (!key) return undefined;
    const ctrl = new AbortController();
    let timer = null, due = 0;
    const load = async () => {
      clearTimeout(timer);
      let wait = RETRY_MS;
      try {
        const data = await get(`algo?symbol=${encodeURIComponent(symbol)}&algo=${encodeURIComponent(id)}`, ctrl.signal);
        setState({ key, data, error: null });
        wait = data.refresh_in * 1000; // right after the next candle, by the server's clock
      } catch (e) {
        if (ctrl.signal.aborted) return;
        if (e.status === 404) wait = Infinity; // asking again cannot help
        // What is on the chart stays while the connection is away.
        setState((s) => ({ key, data: s.key === key ? s.data : null, error: e instanceof TypeError ? 'No connection to the server.' : e.message }));
      }
      due = Date.now() + wait;
      if (wait !== Infinity) timer = setTimeout(load, Math.min(wait, 2 ** 31 - 1));
    };
    // Timers sleep with the tab: catch up on return.
    const onVisible = () => { if (!document.hidden && due && Date.now() > due) load(); };
    load();
    document.addEventListener('visibilitychange', onVisible);
    return () => { ctrl.abort(); clearTimeout(timer); document.removeEventListener('visibilitychange', onVisible); };
  }, [key, symbol, id, attempt]);

  const choose = useCallback((next) => marketPrefs.setAlgo(next), []);
  const mine = state.key === key && key !== null;
  return { id, choose, data: mine ? state.data : null, error: mine ? state.error : null, loading: Boolean(key) && !mine, retry: () => setAttempt((n) => n + 1) };
}
