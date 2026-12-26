import { useCallback, useEffect, useRef, useState } from 'react';
import { fetchOrderActivity } from '../../utils/walletApi';

const POLL_MS = 30_000;

/** Automation results of the signed-in wallet (testnet and live). `onNew` gets results that arrive while the app is open. */
export default function useOrderActivity(owner, onNew) {
  const [items, setItems] = useState([]);
  const lastId = useRef(null); // null until the first load, so history never pops up
  const run = useRef(0);
  const announce = useRef(onNew);
  announce.current = onNew;

  const refresh = useCallback(async () => {
    if (!owner) return;
    const id = ++run.current;
    const res = await fetchOrderActivity().catch(() => null);
    if (id !== run.current || !Array.isArray(res?.items)) return;
    const newest = res.items.reduce((max, i) => Math.max(max, i.id), 0);
    if (lastId.current !== null) {
      const fresh = res.items.filter((i) => i.id > lastId.current);
      if (fresh.length) announce.current?.(fresh);
    }
    lastId.current = Math.max(lastId.current || 0, newest);
    setItems(res.items);
  }, [owner]);

  useEffect(() => {
    run.current += 1;
    lastId.current = null;
    setItems([]);
    if (!owner) return undefined;
    refresh();
    const poll = setInterval(() => { if (document.visibilityState === 'visible') refresh(); }, POLL_MS);
    const onVisible = () => { if (document.visibilityState === 'visible') refresh(); };
    document.addEventListener('visibilitychange', onVisible);
    return () => { clearInterval(poll); document.removeEventListener('visibilitychange', onVisible); };
  }, [owner, refresh]);

  return { items, refresh };
}
