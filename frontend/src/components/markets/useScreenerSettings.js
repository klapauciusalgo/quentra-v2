import { useCallback, useEffect, useState } from 'react';
import { STORAGE_KEY, parseSettings } from './ScreenerConditions';

const load = () => {
  let raw = null;
  try { raw = localStorage.getItem(STORAGE_KEY); } catch { /* storage blocked */ }
  return parseSettings(raw);
};

/** The user's conditions, chosen EMA and saved filters, kept on this device. [settings, update(patch)] */
export function useScreenerSettings() {
  const [settings, setSettings] = useState(load);
  useEffect(() => {
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(settings)); } catch { /* storage blocked */ }
  }, [settings]);
  const update = useCallback((patch) => setSettings((s) => ({ ...s, ...(typeof patch === 'function' ? patch(s) : patch) })), []);
  return [settings, update];
}
