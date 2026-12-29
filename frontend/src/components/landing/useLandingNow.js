import { useEffect, useState } from 'react';

const EVERY_MS = 15_000;

/** GET /api/landing/now, refreshed while the page is visible. Keeps the last answer when a refresh fails. */
export function useLandingNow() {
  const [state, setState] = useState({ now: null, at: null, failed: false });

  useEffect(() => {
    let timer = null;
    let ctrl = null;
    const load = async () => {
      clearTimeout(timer);
      ctrl?.abort();
      const mine = new AbortController();
      ctrl = mine;
      const giveUp = setTimeout(() => mine.abort(), 10_000);
      try {
        const res = await fetch('/api/landing/now', { signal: mine.signal, cache: 'no-store' });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const now = await res.json();
        if (ctrl === mine) setState({ now, at: new Date(), failed: false });
      } catch {
        if (ctrl === mine) setState((s) => ({ ...s, failed: true }));
      } finally {
        clearTimeout(giveUp);
        if (ctrl === mine && !document.hidden) timer = setTimeout(load, EVERY_MS);
      }
    };
    const onVisible = () => { if (document.hidden) clearTimeout(timer); else load(); };
    load();
    document.addEventListener('visibilitychange', onVisible);
    return () => {
      const last = ctrl;
      ctrl = null;
      last?.abort();
      clearTimeout(timer);
      document.removeEventListener('visibilitychange', onVisible);
    };
  }, []);

  return state;
}
