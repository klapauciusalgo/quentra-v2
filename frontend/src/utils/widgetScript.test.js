import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { run, SERVER, texts, walk } from '../../scripts/scriptable-mock.mjs';

const wait = { side: 'LONG', active: false, auto: false, state: 'armed', level: 50704.68, level_distance_pct: 2.74 };
const trade = { side: 'LONG', active: true, auto: false, entry: 1554, stop: 1522, pnl_pct: 0.92, stop_distance_pct: 2.9 };
const sample = (over = {}) => ({
  as_of: Date.now(), network: 'LIVE', equity: 12480.4, today: 186.2, days: [42, -28, 65, 88, -51, -19, 74, 31, -66, 112, 58, -24, 95, 186.2],
  open_positions: 1, open_pnl: 44.4, position: { coin: 'ETH', side: 'LONG', entry: 1546, mark: 1568.2, stop: 1518, pnl_usd: 44.4, pnl_pct: 1.44, stop_distance_pct: 3.2 },
  watch: [
    { coin: 'BTC', price: 49320, algos: [{ ...wait, name: 'B48 Runner', short: 'B48' }, { ...wait, name: 'Aurelis V2', short: 'V2', state: 'blocked' }] },
    { coin: 'ETH', price: 1568.2, algos: [{ ...trade, name: 'Aurelis', short: 'Aur' }, { ...trade, name: 'B48 Runner', short: 'B48', auto: true, entry: 1546, stop: 1518, pnl_pct: -1.44, stop_distance_pct: 3.2 }] },
  ],
  altseason: 'WATCH', ...over,
});
const TOKEN = { 'quentra.widget.token': 'secret' };
const ok = (body) => () => ({ status: 200, body });
const offline = () => { throw new Error('offline'); };
const show = async (family, data = sample(), more = {}) => {
  const out = await run({ family, respond: ok(data), keychain: { ...TOKEN }, ...more });
  assert.equal(out.completed, true);
  return { ...out, text: texts(out.widget) };
};

test('large names the four algos, what runs and what is missing', async () => {
  const { text, widget, requests } = await show('large');
  for (const s of ['LIVE', '$12,480', '▲ $186 today', 'BTC', '49,320', 'B48 Runner', 'Aurelis V2', 'Buys above 50,705', 'Level 50,705, filters not met', '2.7% away', 'ETH', 'Aurelis',
    '▲ Long +0.92%', 'Entry 1,554, stop 1,522', '2.9% to stop', '▲ Long \u22121.44%', '1 open position', '+$44.40', 'WATCH']) assert.ok(text.includes(s), s);
  assert.equal(text.filter((s) => s === 'Waiting').length, 2);
  assert.equal(text.filter((s) => s === 'Auto').length, 1);
  const dots = walk(widget).filter((n) => n.type === 'stack' && n.size?.width === 8);
  assert.deepEqual(dots.map((n) => n.borderWidth), [1.5, 1.5, 0, 0]); // ring, ring, filled, filled
  assert.equal(requests[0].url, `${SERVER}/api/wallet/widget`);
  assert.equal(requests[0].headers.Authorization, 'Bearer secret');
  assert.equal(requests[0].onRedirect(), null);
  assert.equal(widget.url, `${SERVER}/app?view=portfolio`);
});

test('medium and Lock Screen show the same algos', async () => {
  const medium = (await show('medium')).text;
  for (const s of ['$12,480', '▲ $186', 'BTC', 'Waiting, 2.7% away', 'ETH', '▲ Long +0.92%', 'Auto']) assert.ok(medium.includes(s), s);
  assert.deepEqual((await show('accessoryRectangular')).text, ['$12,480 ▲ $186', 'BTC B48 –  V2 –', 'ETH Aur ▲  B48 ▲']);
  assert.deepEqual((await show('accessoryInline')).text, ['Quentra ▲ $186 today']);
  assert.deepEqual((await show('accessoryCircular')).text, ['3.2%', 'to stop']);
  assert.deepEqual((await show('accessoryCircular', sample(), { parameter: 'algos' })).text, ['2/4', 'active']);
  assert.deepEqual((await show('accessoryCircular', sample(), { parameter: 'Altseason' })).text, ['ALT', 'WATCH']);
});

test('simulated money is always labelled', async () => {
  for (const family of ['large', 'medium', 'accessoryRectangular', 'accessoryInline']) {
    const { text } = await show(family, sample({ network: 'TESTNET' }));
    assert.ok(text.join(' ').includes('TESTNET'), family);
    assert.ok(!text.join(' ').includes('LIVE'), family);
  }
});

test('every state renders at every size', async () => {
  const one = (a) => ({ watch: [{ coin: 'BTC', price: 49320, algos: [{ name: 'X', short: 'X', side: 'LONG', auto: true, ...a }] }] });
  const cases = [
    { position: null, open_positions: 0, open_pnl: 0 }, { today: null, days: Array(14).fill(null), equity: 0 }, { days: Array(14).fill(0), today: 0 },
    { watch: null, altseason: null }, { watch: [] }, { equity: 1284900 },
    one({ active: false, state: 'unavailable', level: null, level_distance_pct: null }), one({ active: false, state: 'armed', level: 50000, level_distance_pct: 0 }),
    one({ side: 'SHORT', active: false, state: 'armed', level: 48000, level_distance_pct: 1 }), one({ side: 'SHORT', active: true, entry: 50000, stop: null, stop_distance_pct: null, pnl_pct: null }),
  ];
  for (const over of cases) for (const family of ['large', 'medium', 'accessoryRectangular', 'accessoryCircular', 'accessoryInline']) for (const width of [320, 375, 393, 440, 1024]) {
    const { text } = await show(family, sample(over), { width });
    assert.ok(!/NaN|undefined|null|Infinity/.test(text.join(' ')), `${family}: ${text}`);
  }
  const large = async (i) => (await show('large', sample(cases[i]))).text;
  assert.ok((await large(0)).includes('No open position'));
  assert.ok((await large(3)).includes('Algos are starting'));
  assert.ok((await large(6)).includes('No entry level yet'));
  assert.ok((await large(7)).includes('At the level'));
  assert.ok((await large(8)).includes('Sells below 48,000'));
  assert.ok((await large(9)).includes('No stop'));
});

test('without a connection old numbers are marked, never shown as new', async () => {
  const files = {};
  await show('large', sample({ as_of: new Date().setHours(9, 5, 0, 0) }), { files });
  for (const respond of [offline, () => ({ status: 502, body: { detail: 'x' } }), () => ({ status: 530, body: '<html>' })]) {
    const { text } = await show('large', null, { files, respond });
    assert.ok(text.includes('From 09:05') && text.includes('$12,480'));
  }
  assert.ok((await show('medium', null, { respond: offline })).text.includes('No connection'));
});

test('a removed widget hides the balance and asks for a new link', async () => {
  const files = {}; const keychain = { ...TOKEN };
  await show('large', sample(), { files, keychain });
  const { text, widget } = await show('large', null, { files, keychain, respond: () => ({ status: 401, body: {} }) });
  assert.ok(text.includes('Link this iPhone'));
  assert.equal(widget.url, 'scriptable:///run/Quentra');
  assert.deepEqual([files, keychain], [{}, {}]);
});

test('linking in the app: wrong code, right code, unlink', async () => {
  const wrong = await run({ respond: () => ({ status: 401, body: { detail: 'This code is wrong' } }), answers: [{ button: 0, text: 'AAAA' }] });
  assert.equal(wrong.alerts.at(-1).message, 'This code is wrong');
  assert.deepEqual(wrong.keychain, {});

  const good = await run({ respond: (r) => (r.method === 'POST' ? { status: 200, body: { token: 'fresh' } } : { status: 200, body: sample() }), answers: [{ button: 0, text: 'ABCD-2345' }, 0] });
  assert.deepEqual(good.keychain, { 'quentra.widget.token': 'fresh' });
  assert.equal(JSON.parse(good.requests[0].body).code, 'ABCD-2345');
  assert.equal(good.requests[0].headers.Authorization, undefined);
  assert.deepEqual(good.previews, ['large']);

  const gone = await run({ respond: ok({ ok: true }), keychain: { ...TOKEN }, answers: [4] });
  assert.equal(gone.requests[0].method, 'DELETE');
  assert.deepEqual(gone.keychain, {});
});

test('the script holds no address until the setup page fills it in', async () => {
  const out = await run({ family: 'medium', respond: offline, server: '__QUENTRA_SERVER__' });
  assert.match(texts(out.widget)[0], /Copy the script again/);
  const page = readFileSync(new URL('../../public/widget.html', import.meta.url), 'utf8');
  assert.match(page, /replace\('__QUENTRA_SERVER__', location\.origin\)/);
});
