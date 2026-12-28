import { useCallback, useEffect, useMemo, useState, useSyncExternalStore } from 'react';
import { API_BASE } from '../../config';
import { marketPrefs } from './marketPrefsStore';

const REFRESH_MS = 10_000;

/**
 * GET /api/markets/coins, refreshed every 10 s while the page is visible. `signals` adds EMA/RSI per timeframe.
 * A failed refresh keeps the last list and sets `error`; `data` is null only before the first answer.
 */
export function useMarketCoins({ signals = false } = {}) {
  const [state, setState] = useState({ data: null, error: null, loading: true });
  const [attempt, setAttempt] = useState(0);
  const reload = useCallback(() => { setState((s) => ({ ...s, loading: true })); setAttempt((n) => n + 1); }, []);

  useEffect(() => {
    const ctrl = new AbortController();
    let timer = null;
    const load = async () => {
      clearTimeout(timer);
      if (!document.hidden) {
        try {
          const res = await fetch(`${API_BASE}/api/markets/coins${signals ? '?signals=1' : ''}`, { signal: ctrl.signal, cache: 'no-store' });
          const body = await res.json().catch(() => null);
          if (!res.ok || !Array.isArray(body?.coins)) throw new Error(body?.detail || 'Market data is not available right now.');
          setState({ data: body, error: null, loading: false });
        } catch (e) {
          if (ctrl.signal.aborted) return;
          setState((s) => ({ ...s, error: e instanceof TypeError ? 'No connection to the server.' : e.message, loading: false }));
        }
      }
      if (!ctrl.signal.aborted) timer = setTimeout(load, REFRESH_MS);
    };
    const onVisible = () => { if (!document.hidden) load(); };
    load();
    document.addEventListener('visibilitychange', onVisible);
    return () => { ctrl.abort(); clearTimeout(timer); document.removeEventListener('visibilitychange', onVisible); };
  }, [attempt, signals]);

  return { ...state, reload };
}

/** [Set of favorite symbols, toggle(symbol)], shared by both tabs and kept with the account. */
export function useFavorites() {
  const { favorites } = useSyncExternalStore(marketPrefs.subscribe, marketPrefs.snapshot);
  const value = useMemo(() => new Set(favorites), [favorites]);
  const toggle = useCallback((symbol) => marketPrefs.toggleFavorite(symbol), []);
  return [value, toggle];
}
