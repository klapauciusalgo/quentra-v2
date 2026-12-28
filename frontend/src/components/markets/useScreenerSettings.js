import { useCallback, useEffect, useMemo, useState, useSyncExternalStore } from 'react';
import { STORAGE_KEY, parseSettings } from './ScreenerConditions';
import { marketPrefs } from './marketPrefsStore';

const read = () => {
  let raw = null;
  try { raw = localStorage.getItem(STORAGE_KEY); } catch { /* storage blocked */ }
  return parseSettings(raw);
};

/** Conditions and EMA (kept on this device) plus the account's saved filters. [settings, update(patch)] */
export function useScreenerSettings() {
  const { saved } = useSyncExternalStore(marketPrefs.subscribe, marketPrefs.snapshot);
  const [draft, setDraft] = useState(read);
  useEffect(() => {
    // The stored `saved` belongs to marketPrefs: keep what is there.
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify({ ...draft, saved: read().saved })); } catch { /* storage blocked */ }
  }, [draft]);
  const settings = useMemo(() => ({ ...draft, saved }), [draft, saved]);
  const update = useCallback((patch) => {
    const { saved: nextSaved, ...rest } = patch;
    if (nextSaved) marketPrefs.setSaved(nextSaved);
    if (Object.keys(rest).length) setDraft((s) => ({ ...s, ...rest }));
  }, []);
  return [settings, update];
}
