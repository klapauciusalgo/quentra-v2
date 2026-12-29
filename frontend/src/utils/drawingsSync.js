// Chart drawings of the signed-in account, kept in step with the server, coin by coin. Without an
// account they stay in this browser and join the account at the next sign-in. Changes that have not
// reached the server yet survive a reload.
import { MAX_DRAWINGS, applyOp, cleanList, invertOp, joinOps } from './drawings.js';

export const DEVICE_KEY = 'quentra_drawings';          // { symbol: [drawing] }, drawn without an account
export const ACCOUNT_KEY = 'quentra_drawings_account'; // { owner, coins, pending }: last known state
const RETRY_MS = 10_000;
const REFRESH_AFTER_MS = 5_000;
const MAX_UNDO = 100;

const isEmpty = (op) => !op || (!op.put?.length && !op.del?.length);
const entries = (v) => (v && typeof v === 'object' && !Array.isArray(v) ? Object.entries(v).filter(([k]) => /^[A-Z0-9]{1,30}$/.test(k)) : []);
const cleanCoins = (v) => Object.fromEntries(entries(v).map(([k, list]) => [k, cleanList(list)]).filter(([, list]) => list.length));
const cleanPending = (v) => Object.fromEntries(entries(v)
  .map(([k, op]) => [k, { put: cleanList(op?.put), del: (Array.isArray(op?.del) ? op.del : []).filter((id) => /^[A-Za-z0-9]{8,24}$/.test(id)) }])
  .filter(([, op]) => !isEmpty(op)));

/** `api`: { load(symbol), change({ symbol, put, del }) }, each answering { drawings }. */
export function createDrawings({ storage, api, now = Date.now, later = setTimeout }) {
  const read = (key) => { try { return JSON.parse(storage()?.getItem(key) ?? 'null'); } catch { return null; } };
  const write = (key, value) => {
    try { if (value == null) storage()?.removeItem(key); else storage()?.setItem(key, JSON.stringify(value)); return true; } catch { return false; }
  };

  // owner: undefined until the session is known, null without an account.
  let owner, coins = {}, pending = {}, early = [], started = false, run = 0, error = null, retrying = false;
  const sending = new Map(); // symbol -> the change on its way
  const answered = new Map(); // symbol -> how many changes the server has confirmed
  const readAt = new Map(), loading = new Set(), history = new Map(), views = new Map(), listeners = new Set(), ownerListeners = new Set();

  const emit = () => { views.clear(); listeners.forEach((fn) => fn()); };
  const start = () => {
    if (started) return;
    started = true;
    const cached = read(ACCOUNT_KEY);
    if (cached?.owner) { coins = cleanCoins(cached.coins); pending = cleanPending(cached.pending); } else coins = cleanCoins(read(DEVICE_KEY));
  };
  const persist = () => {
    if (!owner) return;
    const unsent = { ...pending };
    sending.forEach((op, symbol) => { unsent[symbol] = unsent[symbol] ? joinOps(op, unsent[symbol]) : op; });
    write(ACCOUNT_KEY, { owner, coins, pending: unsent });
  };

  function snapshot(symbol) {
    start();
    if (!views.has(symbol)) {
      const list = [sending.get(symbol), pending[symbol]].filter(Boolean).reduce(applyOp, coins[symbol] || []);
      const h = history.get(symbol);
      views.set(symbol, { drawings: list, canUndo: Boolean(h?.undo.length), canRedo: Boolean(h?.redo.length), error });
    }
    return views.get(symbol);
  }

  const retry = () => {
    if (retrying) return;
    retrying = true;
    later(() => { retrying = false; Object.keys(pending).forEach(push); }, RETRY_MS);
  };

  /** The coin is full on the server (drawings from two places came together): the part of `op` it can still take. */
  async function whatFits(symbol, op) {
    try {
      const list = cleanList((await api.load(symbol))?.drawings);
      const known = new Set(list.map((d) => d.id));
      let room = MAX_DRAWINGS - list.filter((d) => !op.del.includes(d.id)).length;
      const put = op.put.filter((d) => known.has(d.id) || room-- > 0);
      return put.length < op.put.length && (put.length || op.del.length) ? { put, del: op.del } : null;
    } catch { return null; }
  }

  /** Send what is waiting for one coin, one request at a time. */
  async function push(symbol) {
    if (!owner || sending.has(symbol) || isEmpty(pending[symbol])) return;
    const mine = run, all = { put: pending[symbol].put || [], del: pending[symbol].del || [] };
    // The server takes a limited number per request; only an offline spell or a sign-in collects more.
    const op = { put: all.put.slice(0, MAX_DRAWINGS), del: all.del.slice(0, MAX_DRAWINGS) };
    const rest = { put: all.put.slice(MAX_DRAWINGS), del: all.del.slice(MAX_DRAWINGS) };
    sending.set(symbol, op);
    if (isEmpty(rest)) delete pending[symbol]; else pending[symbol] = rest;
    try {
      const answer = await api.change({ symbol, ...op });
      if (mine !== run) return;
      coins[symbol] = cleanList(answer?.drawings);
      readAt.set(symbol, now());
      answered.set(symbol, (answered.get(symbol) || 0) + 1);
      sending.delete(symbol);
    } catch (err) {
      if (mine !== run) return;
      sending.delete(symbol);
      if (err?.status >= 400 && err.status < 500 && err.status !== 429) {
        // Refused, not a connection problem: sending it again would not help.
        const fits = err.status === 409 ? await whatFits(symbol, op) : null;
        if (mine !== run) return;
        if (fits) pending[symbol] = pending[symbol] ? joinOps(fits, pending[symbol]) : fits;
        error = `${fits ? 'Some drawings were not saved.' : 'Not saved.'} ${err.message}`;
        history.delete(symbol);
      } else {
        pending[symbol] = pending[symbol] ? joinOps(op, pending[symbol]) : op;
        retry();
        return; // nothing changed on the screen
      }
    }
    persist();
    emit();
    push(symbol);
  }

  function record(symbol, op) {
    if (owner === null) {
      // Another tab may have drawn meanwhile: change what is stored, not this tab's copy of it.
      const stored = read(DEVICE_KEY);
      if (stored) coins = cleanCoins(stored);
      coins[symbol] = applyOp(coins[symbol] || [], op);
      if (!coins[symbol].length) delete coins[symbol];
      if (!write(DEVICE_KEY, coins)) error = 'Not saved. This browser does not allow storage.';
    } else {
      pending[symbol] = pending[symbol] ? joinOps(pending[symbol], op) : op;
      if (owner === undefined) early.push([symbol, op]);
      persist();
    }
    emit();
    push(symbol);
  }

  const step = (symbol, from, to) => {
    const h = history.get(symbol), op = h?.[from].pop();
    if (!op) return;
    h[to].push(invertOp(snapshot(symbol).drawings, op));
    record(symbol, op);
  };

  const store = {
    subscribe(fn) { listeners.add(fn); return () => listeners.delete(fn); },
    /** `fn` runs when somebody else is signed in. */
    onOwner(fn) { ownerListeners.add(fn); return () => ownerListeners.delete(fn); },
    snapshot,
    /** The signed-in account's id, or null. */
    setOwner(next) {
      if (next === owner) return;
      const drawnEarly = owner === undefined ? early : [];
      persist();
      run += 1;
      sending.clear(); loading.clear(); readAt.clear(); history.clear();
      owner = next; started = true; early = []; error = null;
      const cached = read(ACCOUNT_KEY);
      if (next) {
        const mine = cached?.owner === next;
        coins = mine ? cleanCoins(cached.coins) : {};
        pending = mine ? cleanPending(cached.pending) : {};
        // Drawn in this browser before signing in: now part of the account.
        entries(cleanCoins(read(DEVICE_KEY))).forEach(([symbol, put]) => {
          pending[symbol] = pending[symbol] ? joinOps(pending[symbol], { put }) : { put, del: [] };
        });
        drawnEarly.forEach(([symbol, op]) => { pending[symbol] = pending[symbol] ? joinOps(pending[symbol], op) : op; });
        persist();
        if (read(ACCOUNT_KEY)?.owner === next) write(DEVICE_KEY, null); // the next person on this browser starts clean
      } else {
        // Signed out: forget the account's drawings, except changes that still have to reach it.
        const unsent = cached?.owner ? cleanPending(cached.pending) : {};
        write(ACCOUNT_KEY, Object.keys(unsent).length ? { owner: cached.owner, coins: {}, pending: unsent } : null);
        pending = {};
        coins = cleanCoins(read(DEVICE_KEY));
        drawnEarly.forEach(([symbol, op]) => record(symbol, op));
      }
      emit();
      Object.keys(pending).forEach(push);
      ownerListeners.forEach((fn) => fn());
    },
    /** Make a change; undo takes it back. */
    change(symbol, op) {
      if (isEmpty(op)) return;
      if (!history.has(symbol)) history.set(symbol, { undo: [], redo: [] });
      const h = history.get(symbol);
      h.undo = [...h.undo, invertOp(snapshot(symbol).drawings, op)].slice(-MAX_UNDO);
      h.redo = [];
      error = null;
      record(symbol, op);
    },
    undo(symbol) { step(symbol, 'undo', 'redo'); },
    redo(symbol) { step(symbol, 'redo', 'undo'); },
    clearError() { if (error) { error = null; emit(); } },
    /** Shown on the screen, or back on the page: another device may have drawn. */
    async refresh(symbol) {
      if (!owner || loading.has(symbol) || now() - (readAt.get(symbol) ?? -Infinity) < REFRESH_AFTER_MS) return;
      const mine = run, before = answered.get(symbol);
      loading.add(symbol);
      try {
        const answer = await api.load(symbol);
        // A change sent meanwhile brings its own, newer answer.
        if (mine === run && !sending.has(symbol) && answered.get(symbol) === before) {
          coins[symbol] = cleanList(answer?.drawings);
          readAt.set(symbol, now());
          persist();
          emit();
        }
      } catch { /* the last known drawings stay; coming back to the page tries again */ } finally {
        if (mine === run) loading.delete(symbol);
      }
    },
    /** Another tab of this browser drew without an account. */
    storageChanged(key) {
      if (owner === null && key === DEVICE_KEY) { coins = cleanCoins(read(DEVICE_KEY)); emit(); }
    },
  };
  return store;
}
