// Favorite coins, saved Screener filters and the algo on the Markets chart. They belong to the signed-in account (server); what a
// browser collected without one is merged into the account at the next sign-in. Shared by the
// Markets and Screener tabs. Conditions being edited stay on the device (useScreenerSettings).
import { DEFAULT_FAVORITES, FAVORITES_KEY, parseFavorites } from './markets.js';
import { STORAGE_KEY, parseSettings } from '../components/markets/ScreenerConditions.js';

export const ALGO_KEY = 'quentra_market_algo'; // chosen without an account
export const CACHE_KEY = 'quentra_market_account'; // last known state of the account, for an instant start
const RETRY_MS = 10_000;
const REFRESH_AFTER_MS = 15_000;

const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const byName = (name) => (f) => f.name.toLowerCase() === name.toLowerCase();

/** A change in the form the server takes: { add, remove, save, unsave, algo }. algo '': none. */
export function applyChange(state, { add = [], remove = [], save = [], unsave = [], algo }) {
  return {
    favorites: [...new Set([...state.favorites, ...add])].filter((s) => !remove.includes(s)),
    saved: [...state.saved.filter((f) => ![...unsave, ...save.map((s) => s.name)].some((n) => byName(n)(f))), ...save],
    algo: algo === undefined ? state.algo ?? null : algo || null,
  };
}

/** What turns one list of saved filters into another, or null. */
export function savedChange(before, after) {
  const save = after.filter((f) => !before.some((b) => same(b, f)));
  const unsave = before.filter((b) => !after.some(byName(b.name))).map((b) => b.name);
  return save.length || unsave.length ? { save, unsave } : null;
}

const cleanAlgo = (v) => (typeof v === 'string' && /^[a-z0-9-]{1,40}$/.test(v) ? v : null);
const clean = (v) => ({
  favorites: [...parseFavorites(JSON.stringify(Array.isArray(v?.favorites) ? v.favorites : DEFAULT_FAVORITES))],
  saved: parseSettings(JSON.stringify({ saved: v?.saved })).saved,
  algo: cleanAlgo(v?.algo),
});

/** `api`: { load(), change(body), merge(body) }, each answering { favorites, saved, algo }. */
export function createMarketPrefs({ storage, api, now = Date.now, later = setTimeout }) {
  const read = (key) => { try { return storage()?.getItem(key) ?? null; } catch { return null; } };
  const write = (key, value) => {
    try { if (value == null) storage()?.removeItem(key); else storage()?.setItem(key, JSON.stringify(value)); } catch { /* storage blocked */ }
  };
  const cached = () => { try { return JSON.parse(read(CACHE_KEY)); } catch { return null; } };
  const deviceAlgo = () => { try { const raw = read(ALGO_KEY); return cleanAlgo(raw?.startsWith('"') ? JSON.parse(raw) : raw); } catch { return null; } };
  const device = () => ({ favorites: [...parseFavorites(read(FAVORITES_KEY))], saved: parseSettings(read(STORAGE_KEY)).saved, algo: deviceAlgo() });
  const writeSaved = (saved) => write(STORAGE_KEY, { ...parseSettings(read(STORAGE_KEY)), saved });

  // owner: undefined until the session is known, null without an account.
  let owner, base = null, pending = [], view = null, run = 0, busy = false, readAt = 0, waiting = false;
  const listeners = new Set();
  const emit = () => { view = null; listeners.forEach((fn) => fn()); };
  const start = () => { if (!base) { const c = cached(); base = c?.owner ? clean(c) : device(); } return base; };

  const snapshot = () => {
    if (!view) view = pending.reduce(applyChange, start());
    return view;
  };
  const keep = (answer) => {
    base = clean(answer); readAt = now();
    write(CACHE_KEY, { owner, ...base });
    emit();
  };

  /** Bring the server up to date: the browser's own lists first, then each change in order. */
  async function sync() {
    if (!owner || busy) return;
    busy = true;
    const mine = run;
    try {
      const raw = read(FAVORITES_KEY), own = device();
      if (raw != null || own.saved.length || own.algo) {
        const answer = await api.merge({ favorites: raw == null ? null : own.favorites, saved: own.saved, ...(own.algo && { algo: own.algo }) });
        if (mine !== run) return;
        write(FAVORITES_KEY, null); // moved to the account: the next person on this browser starts clean
        if (own.saved.length) writeSaved([]);
        write(ALGO_KEY, null);
        keep(answer);
      } else if (!pending.length) {
        const answer = await api.load();
        if (mine !== run) return;
        if (!pending.length) keep(answer);
      }
      while (pending.length) {
        const answer = await api.change(pending[0]);
        if (mine !== run) return;
        pending = pending.slice(1);
        keep(answer);
      }
    } catch (err) {
      if (mine !== run) return;
      if (err?.status >= 400 && err.status < 500 && err.status !== 429) {
        // Refused, not a connection problem: sending it again would not help.
        if (pending.length) { pending = []; emit(); }
      } else if (!waiting) {
        waiting = true;
        later(() => { waiting = false; sync(); }, RETRY_MS);
      }
    } finally {
      if (mine === run) busy = false;
    }
  }

  return {
    subscribe(fn) { listeners.add(fn); return () => listeners.delete(fn); },
    snapshot,
    /** The signed-in account's id, or null. */
    setOwner(next) {
      if (next === owner) return;
      const before = pending, early = owner === undefined; // clicks made while the session was loading
      run += 1; busy = false;
      owner = next;
      pending = early ? before : [];
      if (next) {
        const c = cached();
        base = c?.owner === next ? clean(c) : device();
      } else {
        write(CACHE_KEY, null);
        base = device();
        const rest = pending;
        pending = [];
        rest.forEach((change) => this.change(change));
      }
      emit();
      sync();
    },
    change(body) {
      if (owner === null) {
        base = applyChange(start(), body);
        if (body.add || body.remove) write(FAVORITES_KEY, base.favorites);
        if (body.save || body.unsave) writeSaved(base.saved);
        if (body.algo !== undefined) write(ALGO_KEY, base.algo);
        emit();
        return;
      }
      start();
      pending = [...pending, body];
      emit();
      sync();
    },
    toggleFavorite(symbol) { this.change(snapshot().favorites.includes(symbol) ? { remove: [symbol] } : { add: [symbol] }); },
    /** Algo on the Markets chart, or null for none. */
    setAlgo(id) { if ((id || null) !== snapshot().algo) this.change({ algo: id || '' }); },
    setSaved(next) { const body = savedChange(snapshot().saved, next); if (body) this.change(body); },
    /** Back on the page: another device may have changed the lists. */
    refresh() { if (owner && now() - readAt > REFRESH_AFTER_MS) sync(); },
    /** Another tab of this browser wrote `key`. */
    storageChanged(key) {
      if (owner === null ? [FAVORITES_KEY, STORAGE_KEY, ALGO_KEY].includes(key) : (key === CACHE_KEY && !pending.length && !busy)) {
        const c = cached();
        if (owner && c?.owner !== owner) return;
        base = owner ? clean(c) : device();
        emit();
      }
    },
  };
}
