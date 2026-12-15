import { useCallback, useEffect, useRef, useState } from 'react';
import { API_BASE } from '../../config';
import { normalizeAltseason } from '../../utils/altseason';

const REFRESH_MS = 15 * 60_000; // daily data: a quarter-hourly refresh is plenty

/** GET /api/altseason (public). Refetches every 15 min while the tab is visible. */
export function useAltseason() {
  const [state, setState] = useState({ data: null, error: null, loading: true, updatedAt: null });
  const ctrl = useRef(null);

  const load = useCallback(async () => {
    ctrl.current?.abort();
    const c = new AbortController();
    ctrl.current = c;
    setState((s) => ({ ...s, loading: true, error: null }));
    try {
      const res = await fetch(`${API_BASE}/api/altseason`, { signal: c.signal, headers: { Accept: 'application/json' } });
      if (!res.ok) throw new Error(res.status === 404 ? 'The altseason feed is not available on this server yet.' : `Server answered ${res.status}.`);
      const data = normalizeAltseason(await res.json());
      if (!data) throw new Error('The altseason feed returned an empty response.');
      setState({ data, error: null, loading: false, updatedAt: Date.now() });
    } catch (err) {
      if (err.name === 'AbortError') return;
      setState((s) => ({ ...s, loading: false, error: err.message || 'Could not load the altseason feed.' }));
    }
  }, []);

  useEffect(() => {
    load();
    const id = setInterval(() => { if (document.visibilityState === 'visible') load(); }, REFRESH_MS);
    return () => { clearInterval(id); ctrl.current?.abort(); };
  }, [load]);

  return { ...state, reload: load };
}
