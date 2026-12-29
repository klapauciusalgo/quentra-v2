import test from 'node:test';
import assert from 'node:assert/strict';
import { ALGO_KEY, CACHE_KEY, applyChange, createMarketPrefs, savedChange } from './marketPrefs.js';
import { FAVORITES_KEY, DEFAULT_FAVORITES } from './markets.js';
import { KINDS, STORAGE_KEY } from '../components/markets/ScreenerConditions.js';

const filter = (name, value = 30) => ({ name, match: 'all', conditions: [KINDS.rsi.clean({ op: 'below', value })] });
const settle = () => new Promise((r) => { setImmediate(r); });

/** A browser and an account on a server; `down` makes requests fail with that status (0 = no connection). */
function setup(disk = {}, account = { favorites: [...DEFAULT_FAVORITES], saved: [] }) {
  const t = { disk, account, calls: [], down: null, timers: [], now: 1e6 };
  const answer = (name, fn) => async (body) => {
    t.calls.push([name, body]);
    await settle();
    if (t.down != null) throw Object.assign(new Error('x'), t.down ? { status: t.down } : {});
    fn?.(body);
    return structuredClone(t.account);
  };
  t.prefs = createMarketPrefs({
    storage: () => ({ getItem: (k) => disk[k] ?? null, setItem: (k, v) => { disk[k] = v; }, removeItem: (k) => { delete disk[k]; } }),
    now: () => t.now, later: (fn) => t.timers.push(fn),
    api: {
      load: answer('load'),
      change: answer('change', (b) => { t.account = applyChange(t.account, b); }),
      merge: answer('merge', (b) => { t.account = applyChange(t.account, { add: b.favorites || [], save: b.saved, algo: b.algo }); }),
    },
  });
  t.idle = async () => { for (let i = 0; i < 12; i += 1) await settle(); };
  return t;
}
const favs = (t) => t.prefs.snapshot().favorites;

test('changes show at once and reach the account in order', async () => {
  const t = setup();
  t.prefs.setOwner('0xa');
  await t.idle();
  t.prefs.toggleFavorite('XRPUSDT'); t.prefs.toggleFavorite('BTCUSDT'); t.prefs.toggleFavorite('XRPUSDT');
  assert.deepEqual(favs(t), ['ETHUSDT', 'SOLUSDT']);
  await t.idle();
  assert.deepEqual(t.account.favorites, ['ETHUSDT', 'SOLUSDT']);
  assert.deepEqual(t.calls.map((c) => c[0]), ['load', 'change', 'change', 'change']);
  t.prefs.setSaved([filter('Dip')]);
  await t.idle();
  assert.deepEqual(t.account.saved, [filter('Dip')]);
  t.prefs.setSaved([]);
  await t.idle();
  assert.deepEqual(t.account.saved, []);
});

test('lists made in this browser join the account once, then leave the browser', async () => {
  const t = setup({ [FAVORITES_KEY]: '["DOGEUSDT"]', [STORAGE_KEY]: JSON.stringify({ ema: 111, saved: [filter('Mine')] }) });
  t.prefs.setOwner('0xa');
  assert.deepEqual(favs(t), ['DOGEUSDT']); // nothing vanishes meanwhile
  await t.idle();
  assert.ok(favs(t).includes('DOGEUSDT') && favs(t).includes('BTCUSDT'));
  assert.equal(t.disk[FAVORITES_KEY], undefined);
  assert.equal(JSON.parse(t.disk[STORAGE_KEY]).saved.length, 0);
  assert.equal(JSON.parse(t.disk[STORAGE_KEY]).ema, 111);
  t.now += 60_000; t.prefs.refresh();
  await t.idle();
  assert.deepEqual(t.calls.map((c) => c[0]), ['merge', 'load']);
});

test('signing out hides the account\'s lists, and the next account does not get them', async () => {
  const t = setup();
  t.prefs.setOwner('0xa');
  t.prefs.toggleFavorite('XRPUSDT');
  await t.idle();
  t.prefs.setOwner(null);
  assert.deepEqual(favs(t), DEFAULT_FAVORITES);
  assert.equal(t.disk[CACHE_KEY], undefined);
  t.account = { favorites: ['BNBUSDT'], saved: [] };
  t.prefs.setOwner('0xb');
  await t.idle();
  assert.deepEqual(favs(t), ['BNBUSDT']);
  assert.ok(t.calls.every((c) => c[0] !== 'merge'));
});

test('an answer that arrives after signing out is ignored', async () => {
  const t = setup({}, { favorites: ['XRPUSDT'], saved: [] });
  t.prefs.setOwner('0xa');
  t.prefs.setOwner(null);
  await t.idle();
  assert.deepEqual(favs(t), DEFAULT_FAVORITES);
  assert.equal(t.disk[CACHE_KEY], undefined);
});

test('a lost connection is retried without losing clicks; a refusal is undone', async () => {
  const t = setup();
  t.prefs.setOwner('0xa');
  await t.idle();
  t.down = 0;
  t.prefs.toggleFavorite('XRPUSDT');
  await t.idle();
  assert.ok(favs(t).includes('XRPUSDT') && t.timers.length === 1);
  t.down = null;
  t.timers.shift()();
  await t.idle();
  assert.ok(t.account.favorites.includes('XRPUSDT'));
  t.down = 422;
  t.prefs.toggleFavorite('BNBUSDT');
  await t.idle();
  assert.ok(!favs(t).includes('BNBUSDT') && t.timers.length === 0);
});

test('a failed import keeps the browser\'s lists', async () => {
  const t = setup({ [FAVORITES_KEY]: '["DOGEUSDT"]' });
  t.down = 503;
  t.prefs.setOwner('0xa');
  await t.idle();
  assert.equal(t.disk[FAVORITES_KEY], '["DOGEUSDT"]');
  assert.deepEqual(favs(t), ['DOGEUSDT']);
});

test('the last known list shows before the session is known, and early clicks count', async () => {
  const t = setup({ [CACHE_KEY]: JSON.stringify({ owner: '0xa', favorites: ['BNBUSDT'], saved: [] }) }, { favorites: ['BNBUSDT'], saved: [] });
  assert.deepEqual(favs(t), ['BNBUSDT']);
  t.prefs.toggleFavorite('XRPUSDT');
  t.prefs.setOwner('0xa');
  await t.idle();
  assert.deepEqual(t.account.favorites, ['BNBUSDT', 'XRPUSDT']);
});

test('without an account everything stays in the browser', async () => {
  const t = setup();
  t.prefs.setOwner(null);
  t.prefs.toggleFavorite('XRPUSDT');
  t.prefs.setSaved([filter('Dip')]);
  await t.idle();
  assert.equal(t.calls.length, 0);
  assert.ok(JSON.parse(t.disk[FAVORITES_KEY]).includes('XRPUSDT'));
  assert.equal(JSON.parse(t.disk[STORAGE_KEY]).saved[0].name, 'Dip');
});

test('changes of other devices arrive on return, not more often than every 15 s', async () => {
  const t = setup();
  t.prefs.setOwner('0xa');
  await t.idle();
  t.account.favorites = ['BNBUSDT'];
  t.prefs.refresh();
  await t.idle();
  assert.deepEqual(favs(t), DEFAULT_FAVORITES);
  t.now += 16_000; t.prefs.refresh();
  await t.idle();
  assert.deepEqual(favs(t), ['BNBUSDT']);
});

test('saved filter differences', () => {
  assert.equal(savedChange([filter('A')], [filter('A')]), null);
  assert.deepEqual(savedChange([filter('A'), filter('B')], [filter('B'), filter('C')]), { save: [filter('C')], unsave: ['A'] });
  assert.deepEqual(savedChange([filter('A')], [filter('a', 5)]), { save: [filter('a', 5)], unsave: [] });
});

test('the chart algo belongs to the account; one chosen before signing in moves there', async () => {
  const t = setup({ [ALGO_KEY]: 'pippo-4h-original' }); // as the first version stored it
  t.prefs.setOwner(null);
  assert.equal(t.prefs.snapshot().algo, 'pippo-4h-original');
  t.prefs.setAlgo('pippo-30m-alpha');
  assert.equal(t.disk[ALGO_KEY], '"pippo-30m-alpha"');
  t.prefs.setOwner('0xa');
  await t.idle();
  assert.equal(t.calls[0][1].algo, 'pippo-30m-alpha');
  assert.equal(t.disk[ALGO_KEY], undefined);
  assert.equal(t.account.algo, 'pippo-30m-alpha');
  t.prefs.setAlgo(null);
  assert.equal(t.prefs.snapshot().algo, null);
  await t.idle();
  assert.equal(t.account.algo, null);
  const sent = t.calls.length;
  t.prefs.setAlgo(null); // nothing new to send
  assert.equal(t.calls.length, sent);
  t.prefs.toggleFavorite('XRPUSDT');
  await t.idle();
  t.prefs.setOwner(null);
  assert.equal(t.prefs.snapshot().algo, null);
});

test('a broken stored algo counts as none', () => {
  for (const raw of ['"', '{}', '<b>', '""', 'x'.repeat(50)]) {
    const t = setup({ [ALGO_KEY]: raw });
    assert.equal(t.prefs.snapshot().algo, null);
  }
});
