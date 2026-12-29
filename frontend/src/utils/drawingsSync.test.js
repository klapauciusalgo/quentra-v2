import test from 'node:test';
import assert from 'node:assert/strict';
import { applyOp } from './drawings.js';
import { ACCOUNT_KEY, DEVICE_KEY, createDrawings } from './drawingsSync.js';

const line = (n, more = {}) => ({ id: `line${String(n).padStart(6, '0')}`, tool: 'hline', points: [{ t: 1000, p: n }], color: 'blue', width: 2, dash: false, locked: false, ...more });
const settle = () => new Promise((r) => { setImmediate(r); });

/** A browser and a server; `down` makes requests fail with that status (0 = no connection). */
function setup(disk = {}, server = {}) {
  const t = { disk, server, calls: [], down: null, timers: [], now: 1e6 };
  const answer = async (name, symbol, fn) => {
    t.calls.push([name, symbol]);
    await settle();
    if (t.down != null) throw Object.assign(new Error('Nope.'), t.down ? { status: t.down } : {});
    fn?.();
    return structuredClone({ symbol, drawings: t.server[symbol] || [] });
  };
  t.api = {
    load: (symbol) => answer('load', symbol),
    change: (b) => answer('change', b.symbol, () => {
      assert.ok(b.put.length <= 100 && b.del.length <= 200);
      const next = applyOp(t.server[b.symbol] || [], b);
      if (next.length > 100) throw Object.assign(new Error('Full.'), { status: 409 });
      t.server[b.symbol] = next;
    }),
  };
  t.open = () => createDrawings({
    storage: () => ({ getItem: (k) => disk[k] ?? null, setItem: (k, v) => { disk[k] = v; }, removeItem: (k) => { delete disk[k]; } }),
    now: () => t.now, later: (fn) => t.timers.push(fn), api: t.api,
  });
  t.store = t.open();
  t.idle = async () => { for (let i = 0; i < 20; i += 1) await settle(); };
  t.shown = (s = 'BTCUSDT') => t.store.snapshot(s).drawings;
  return t;
}
const B = 'BTCUSDT';

test('a drawing shows at once, reaches the account, and stays with its coin', async () => {
  const t = setup();
  t.store.setOwner('0xa');
  t.store.change(B, { put: [line(1)] });
  t.store.change(B, { put: [line(2)] });
  assert.deepEqual(t.shown(), [line(1), line(2)]);
  assert.equal(t.store.snapshot(B), t.store.snapshot(B)); // stable for React
  await t.idle();
  assert.deepEqual(t.server[B], [line(1), line(2)]);
  assert.deepEqual(t.shown('ETHUSDT'), []);
});

test('undo and redo, also on the account', async () => {
  const t = setup({}, { [B]: [line(1)] });
  t.store.setOwner('0xa');
  await t.store.refresh(B);
  t.store.change(B, { del: [line(1).id] });
  t.store.change(B, { put: [line(2)] });
  t.store.undo(B); t.store.undo(B);
  assert.deepEqual(t.shown(), [line(1)]);
  assert.deepEqual([t.store.snapshot(B).canUndo, t.store.snapshot(B).canRedo], [false, true]);
  t.store.redo(B);
  await t.idle();
  assert.deepEqual(t.server[B] || [], []);
  t.store.change(B, { put: [line(3)] });
  assert.equal(t.store.snapshot(B).canRedo, false);
  t.store.undo('XRPUSDT'); // nothing to undo
});

test('drawn without an account: kept in the browser, then joins the account and leaves the browser', async () => {
  const t = setup({}, { [B]: [line(9)] });
  t.store.setOwner(null);
  t.store.change(B, { put: [line(1)] });
  assert.deepEqual(JSON.parse(t.disk[DEVICE_KEY]), { [B]: [line(1)] });
  assert.equal(t.calls.length, 0);
  t.store.setOwner('0xa');
  assert.deepEqual(t.shown(), [line(1)]);
  await t.idle();
  assert.deepEqual(t.shown(), [line(9), line(1)]);
  assert.equal(t.disk[DEVICE_KEY], undefined);
});

test('no connection: kept over a reload, sent later', async () => {
  const t = setup();
  t.down = 0;
  t.store.setOwner('0xa');
  t.store.change(B, { put: [line(1)] });
  await t.idle();
  t.store.change(B, { put: [line(2)] });
  await t.idle();
  t.store = t.open(); // the page is loaded again
  assert.deepEqual(t.shown(), [line(1), line(2)]);
  t.down = null;
  t.store.setOwner('0xa');
  await t.idle();
  assert.deepEqual(t.server[B], [line(1), line(2)]);
  assert.deepEqual(JSON.parse(t.disk[ACCOUNT_KEY]).pending, {});
});

test('a timer tries again after a failure, once', async () => {
  const t = setup();
  t.store.setOwner('0xa');
  t.down = 503;
  t.store.change(B, { put: [line(1)] }); t.store.change('ETHUSDT', { put: [line(2)] });
  await t.idle();
  assert.equal(t.timers.length, 1);
  t.down = null;
  t.timers.pop()();
  await t.idle();
  assert.deepEqual([t.server[B], t.server.ETHUSDT], [[line(1)], [line(2)]]);
});

test('signing out hides the account\'s drawings; the next account does not get them', async () => {
  const t = setup();
  t.store.setOwner('0xa');
  t.store.change(B, { put: [line(1)] });
  await t.idle();
  t.store.setOwner(null);
  assert.deepEqual(t.shown(), []);
  assert.equal(t.disk[ACCOUNT_KEY], undefined);
  t.server = {};
  t.store.setOwner('0xb');
  await t.idle();
  assert.deepEqual(t.server, {});
});

test('signed out with unsent drawings: they wait for the same account, nobody else', async () => {
  const t = setup();
  t.store.setOwner('0xa');
  t.down = 0;
  t.store.change(B, { put: [line(1)] });
  await t.idle();
  t.store.setOwner(null);
  assert.deepEqual(t.shown(), []);
  t.down = null;
  t.store.setOwner('0xa');
  await t.idle();
  assert.deepEqual(t.server[B], [line(1)]);
});

test('drawn before the session is known', async () => {
  const t = setup();
  t.store.change(B, { put: [line(1)] });
  t.store.setOwner('0xa');
  await t.idle();
  assert.deepEqual(t.server[B], [line(1)]);
  const g = setup();
  g.store.change(B, { put: [line(1)] });
  g.store.setOwner(null);
  assert.deepEqual(g.shown(), [line(1)]);
  assert.ok(g.disk[DEVICE_KEY]);
});

test('a refused change is taken back and explained', async () => {
  const t = setup();
  t.store.setOwner('0xa');
  t.down = 401;
  t.store.change(B, { put: [line(1)] });
  await t.idle();
  assert.deepEqual(t.shown(), []);
  assert.match(t.store.snapshot(B).error, /Not saved\. Nope\./);
  assert.equal(t.timers.length, 0);
  t.store.clearError();
  assert.equal(t.store.snapshot(B).error, null);
});

test('two full lists coming together: what fits is saved, the rest is reported', async () => {
  const many = (from, n) => Array.from({ length: n }, (_, i) => line(from + i));
  const t = setup({ [DEVICE_KEY]: JSON.stringify({ [B]: many(1000, 60) }) }, { [B]: many(1, 70) });
  t.store.setOwner('0xa');
  await t.idle();
  assert.equal(t.server[B].length, 100);
  assert.equal(t.shown().length, 100);
  assert.match(t.store.snapshot(B).error, /Some drawings were not saved/);
});

test('an older answer does not undo a newer drawing', async () => {
  const t = setup();
  t.store.setOwner('0xa');
  let release;
  t.api.load = () => new Promise((r) => { release = () => r({ drawings: [] }); });
  const loading = t.store.refresh(B);
  t.store.change(B, { put: [line(1)] });
  await t.idle();
  release();
  await loading;
  assert.deepEqual(t.shown(), [line(1)]);
});

test('coming back loads what another device drew; broken storage is ignored', async () => {
  const t = setup({ [ACCOUNT_KEY]: '{oops', [DEVICE_KEY]: '[1]' });
  t.store.setOwner('0xa');
  await t.store.refresh(B);
  t.server[B] = [line(5)];
  await t.store.refresh(B); // too soon
  assert.deepEqual(t.shown(), []);
  t.now += 6000;
  await t.store.refresh(B);
  assert.deepEqual(t.shown(), [line(5)]);
});
