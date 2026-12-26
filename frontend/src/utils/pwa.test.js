import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import { cleanCode, codeFromHash, detectPlatform, formatCode, keyBytes, parseAppLink, pushStatus, sameKey, splitNetwork } from './pwa.js';

const base = { secure: true, platform: 'android', standalone: false, supported: true, permission: 'default', subscribed: false };

test('platform detection, including iPads that call themselves a Mac', () => {
  assert.equal(detectPlatform({ userAgent: 'Mozilla (iPhone; CPU iPhone OS 18_0)' }), 'ios');
  assert.equal(detectPlatform({ userAgent: 'Mozilla (Macintosh)', maxTouchPoints: 5 }), 'ios');
  assert.equal(detectPlatform({ userAgent: 'Mozilla (Macintosh)' }), 'desktop');
  assert.equal(detectPlatform({ userAgent: 'Mozilla (Linux; Android 15)' }), 'android');
});

test('notification status explains what is missing', () => {
  assert.equal(pushStatus(base), 'off');
  assert.equal(pushStatus({ ...base, permission: 'granted', subscribed: true }), 'on');
  assert.equal(pushStatus({ ...base, permission: 'granted' }), 'off');
  assert.equal(pushStatus({ ...base, permission: 'denied', subscribed: true }), 'denied');
  assert.equal(pushStatus({ ...base, platform: 'ios', supported: false }), 'ios-install');
  assert.equal(pushStatus({ ...base, platform: 'ios', supported: false, standalone: true }), 'unsupported');
  assert.equal(pushStatus({ ...base, supported: false }), 'unsupported');
  assert.equal(pushStatus({ ...base, secure: false }), 'insecure');
});

test('links from notifications: only known targets', () => {
  assert.deepEqual(parseAppLink('/app?strategy=pippo-30m-alpha&asset=ETHUSDT'), { strategy: 'pippo-30m-alpha', asset: 'ETHUSDT', view: null });
  assert.deepEqual(parseAppLink('/app?view=portfolio'), { strategy: null, asset: null, view: 'portfolio' });
  assert.deepEqual(parseAppLink('/app?strategy=<b>&asset=DOGE&view=admin'), { strategy: null, asset: null, view: null });
  assert.deepEqual(parseAppLink(undefined), { strategy: null, asset: null, view: null });
});

test('pairing codes survive typing and scanning', () => {
  assert.equal(cleanCode(' abcd-2345 '), 'ABCD2345');
  assert.equal(formatCode('abcd2'), 'ABCD-2');
  assert.equal(codeFromHash('#link=ABCD2345'), 'ABCD2345');
  assert.equal(codeFromHash('#link=ABC'), null);
  assert.equal(codeFromHash('#other'), null);
});

test('server key comparison', () => {
  assert.deepEqual([...keyBytes('AQID')], [1, 2, 3]);
  assert.equal(sameKey(new Uint8Array([1, 2, 3]).buffer, 'AQID'), true);
  assert.equal(sameKey(new Uint8Array([1, 2, 4]).buffer, 'AQID'), false);
});

test('the network moves from the title into a badge', () => {
  assert.deepEqual(splitNetwork('TESTNET · Opened long ETH'), { network: 'TESTNET', title: 'Opened long ETH' });
  assert.deepEqual(splitNetwork('BUY ETH · Mavora'), { network: null, title: 'BUY ETH · Mavora' });
});

// ------------------------------------------------------------ service worker
function worker({ windows = [], offline = false } = {}) {
  const handlers = {};
  const log = { shown: [], opened: [], cached: [] };
  const origin = 'https://quentra.test';
  const self = {
    location: { origin }, addEventListener: (type, fn) => { handlers[type] = fn; }, skipWaiting: () => {},
    registration: { showNotification: async (title, options) => { log.shown.push({ title, ...options }); } },
    clients: { matchAll: async () => windows, openWindow: async (path) => { log.opened.push(path); }, claim: async () => {} },
  };
  const caches = { open: async () => ({ addAll: async (r) => log.cached.push(...r.map((x) => x.url)) }), keys: async () => [], match: async (p) => `cached:${p}` };
  const fetch = async () => { if (offline) throw new Error('offline'); return 'network'; };
  class Request { constructor(url) { this.url = url; } }
  vm.runInNewContext(fs.readFileSync(new URL('../../public/sw.js', import.meta.url), 'utf8'), { self, caches, fetch, Request, URL, Date, Promise, JSON });
  const fire = async (type, event) => {
    let work; let answer;
    handlers[type]({ waitUntil: (p) => { work = p; }, respondWith: (p) => { answer = p; }, ...event });
    await work;
    return answer;
  };
  return { fire, log, origin };
}
const push = (data) => ({ data: { json: () => data } });
const tap = (url) => ({ notification: { close() {}, data: { url } } });

test('push shows a notification, even when the payload is unreadable', async () => {
  const sw = worker();
  await sw.fire('push', push({ kind: 'automation', tone: 'alert', network: 'mainnet', title: 'LIVE · ETH has no stop-loss', body: 'x', tag: 't', url: '/app?view=portfolio', ts: 5 }));
  await sw.fire('push', push({ kind: 'automation', tone: 'alert', network: 'testnet', title: 'TESTNET · ETH order failed' }));
  await sw.fire('push', { data: { json() { throw new Error('bad'); } } });
  const [live, testnet, unreadable] = sw.log.shown;
  assert.equal(live.data.url, '/app?view=portfolio');
  assert.equal(live.requireInteraction, true);
  assert.equal(live.tag, 't');
  assert.equal(testnet.requireInteraction, false);
  assert.equal(unreadable.title, 'Quentra');
});

test('tapping opens Quentra on the target, and never another site', async () => {
  const sw = worker();
  await sw.fire('notificationclick', tap('/app?strategy=a&asset=ETHUSDT'));
  await sw.fire('notificationclick', tap('https://evil.com/app'));
  assert.deepEqual(sw.log.opened, ['/app?strategy=a&asset=ETHUSDT', '/app']);
});

test('an open window is reused', async () => {
  const messages = [];
  const client = { url: 'https://quentra.test/app', focus: async () => {}, postMessage: (m) => messages.push({ ...m }) };
  const sw = worker({ windows: [client] });
  await sw.fire('notificationclick', tap('/app?view=portfolio'));
  assert.deepEqual(messages, [{ type: 'quentra:open', path: '/app?view=portfolio' }]);
  assert.deepEqual(sw.log.opened, []);
});

test('offline: pages get the offline screen, API answers are never cached', async () => {
  const sw = worker({ offline: true });
  const page = await sw.fire('fetch', { request: { method: 'GET', mode: 'navigate', url: `${sw.origin}/app` } });
  assert.equal(page, 'cached:/offline.html');
  assert.equal(await sw.fire('fetch', { request: { method: 'GET', mode: 'cors', url: `${sw.origin}/api/wallet/me` } }), undefined);
  await sw.fire('install', {});
  assert.deepEqual(sw.log.cached, ['/offline.html', '/icons/icon-192.png']);
});

test('manifest is installable and every icon exists', () => {
  const root = new URL('../../public/', import.meta.url);
  const manifest = JSON.parse(fs.readFileSync(new URL('manifest.webmanifest', root), 'utf8'));
  assert.equal(manifest.display, 'standalone');
  for (const purpose of ['any', 'maskable']) assert.ok(manifest.icons.some((i) => i.sizes === '512x512' && i.purpose === purpose));
  for (const icon of manifest.icons) {
    const png = fs.readFileSync(new URL(`.${icon.src}`, root));
    assert.equal(`${png.readUInt32BE(16)}x${png.readUInt32BE(20)}`, icon.sizes);
  }
});
