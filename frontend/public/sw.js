/* Quentra service worker: notifications, and an offline page.
 * Prices, positions and API answers are never cached: old numbers in a trading
 * app are worse than none. */
const CACHE = 'quentra-shell-v1';
const OFFLINE_FILES = ['/offline.html', '/icons/icon-192.png'];

self.addEventListener('install', (event) => {
  event.waitUntil(caches.open(CACHE)
    .then((cache) => cache.addAll(OFFLINE_FILES.map((url) => new Request(url, { cache: 'reload' }))))
    .then(() => self.skipWaiting()));
});

self.addEventListener('activate', (event) => {
  event.waitUntil(caches.keys()
    .then((names) => Promise.all(names.filter((n) => n.startsWith('quentra-') && n !== CACHE).map((n) => caches.delete(n))))
    .then(() => self.clients.claim()));
});

self.addEventListener('fetch', (event) => {
  const { request } = event;
  const url = new URL(request.url);
  if (request.method !== 'GET' || url.origin !== self.location.origin) return;
  if (request.mode === 'navigate') {
    event.respondWith(fetch(request).catch(() => caches.match('/offline.html')));
  } else if (url.pathname === '/icons/icon-192.png') {
    event.respondWith(fetch(request).catch(() => caches.match('/icons/icon-192.png')));
  }
});

const windows = () => self.clients.matchAll({ type: 'window', includeUncontrolled: true });

// Only our own pages can be opened from a notification.
function appPath(raw) {
  try {
    const url = new URL(raw || '/app', self.location.origin);
    return url.origin === self.location.origin && url.pathname === '/app' ? url.pathname + url.search : '/app';
  } catch {
    return '/app';
  }
}

self.addEventListener('push', (event) => {
  let data = {};
  try { data = event.data ? event.data.json() : {}; } catch { /* unreadable payload: show the generic text */ }
  const order = data.kind === 'automation';
  const options = {
    body: data.body || 'Open Quentra to see what changed.',
    icon: '/icons/icon-192.png',
    badge: '/icons/badge-96.png',
    timestamp: data.ts || Date.now(),
    // A problem with real money stays on screen until it is handled.
    requireInteraction: data.tone === 'alert' && data.network === 'mainnet',
    data: { url: appPath(data.url) },
    actions: data.kind === 'test' ? [] : [{ action: 'open', title: order ? 'View portfolio' : data.kind === 'altseason' ? 'View details' : 'View chart' }],
  };
  if (data.tag) options.tag = data.tag;
  event.waitUntil(Promise.all([
    self.registration.showNotification(data.title || 'Quentra', options),
    windows().then((list) => list.forEach((client) => client.postMessage({ type: 'quentra:push', kind: data.kind }))),
  ]));
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const path = appPath(event.notification.data?.url);
  event.waitUntil(windows().then(async (list) => {
    const open = list.find((c) => c.focused) || list.find((c) => new URL(c.url).pathname.startsWith('/app')) || list[0];
    if (open) {
      try {
        await open.focus();
        open.postMessage({ type: 'quentra:open', path });
        return undefined;
      } catch { /* the window is gone: open a new one */ }
    }
    return self.clients.openWindow(path);
  }));
});

// The browser may replace a subscription at any time; tell the server the new address.
self.addEventListener('pushsubscriptionchange', (event) => {
  const old = event.oldSubscription;
  event.waitUntil((async () => {
    let next = event.newSubscription;
    if (!next) {
      let key = old?.options?.applicationServerKey;
      if (!key) {
        const res = await fetch('/api/wallet/push', { credentials: 'include' });
        if (!res.ok) return;
        key = (await res.json()).public_key;
      }
      next = await self.registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key });
    }
    await fetch('/api/wallet/push/subscribe', {
      method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...next.toJSON(), expirationTime: undefined, replaces: old?.endpoint }),
    });
  })());
});
