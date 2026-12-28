// Installable app + push notifications: everything that touches the browser APIs.
// Pure helpers are exported separately and unit-tested in Node.

export function detectPlatform({ userAgent = '', maxTouchPoints = 0 } = {}) {
  if (/iPhone|iPod|iPad/.test(userAgent) || (/Macintosh/.test(userAgent) && maxTouchPoints > 1)) return 'ios';
  return /Android/.test(userAgent) ? 'android' : 'desktop';
}

/**
 * What this browser can do about notifications:
 *  insecure | ios-install (Safari only offers push to the installed app) | unsupported | denied | off | on
 */
export function pushStatus({ secure, platform, standalone, supported, permission, subscribed }) {
  if (!secure) return 'insecure';
  if (!supported) return platform === 'ios' && !standalone ? 'ios-install' : 'unsupported';
  if (permission === 'denied') return 'denied';
  return permission === 'granted' && subscribed ? 'on' : 'off';
}

const VIEWS = ['all', 'altseason', 'chart', 'catalog', 'risk', 'portfolio', 'markets', 'screener'];

/** "/app?strategy=x&asset=ETHUSDT&view=portfolio" -> what to open. Unknown values are dropped. */
export function parseAppLink(path) {
  const query = String(path || '').split('#')[0].split('?')[1] || '';
  const params = new URLSearchParams(query);
  const strategy = params.get('strategy') || params.get('algo');
  const asset = params.get('asset');
  const view = params.get('view');
  return {
    strategy: strategy && /^[a-z0-9_-]{1,64}$/i.test(strategy) ? strategy : null,
    asset: asset === 'BTCUSDT' || asset === 'ETHUSDT' ? asset : null,
    view: VIEWS.includes(view) ? view : null,
  };
}

/** Pairing code as typed or scanned: "abcd-efgh" -> "ABCDEFGH". */
export const cleanCode = (text) => String(text || '').toUpperCase().replace(/[^0-9A-Z]/g, '').slice(0, 8);
export const formatCode = (text) => {
  const code = cleanCode(text);
  return code.length > 4 ? `${code.slice(0, 4)}-${code.slice(4)}` : code;
};
export const codeFromHash = (hash) => {
  const code = cleanCode(/^#link=([0-9a-z-]{8,9})$/i.exec(hash || '')?.[1]);
  return code.length === 8 ? code : null;
};

export function keyBytes(base64url) {
  const text = base64url.replace(/-/g, '+').replace(/_/g, '/');
  return Uint8Array.from(atob(text + '='.repeat((4 - (text.length % 4)) % 4)), (c) => c.charCodeAt(0));
}

export function sameKey(buffer, base64url) {
  if (!buffer) return true; // not reported by this browser
  const a = new Uint8Array(buffer);
  const b = keyBytes(base64url);
  return a.length === b.length && a.every((v, i) => v === b[i]);
}

/** Order titles start with the network; the app shows that as a badge instead. */
export const splitNetwork = (title) => {
  const m = /^(TESTNET|LIVE) · (.*)$/s.exec(title || '');
  return m ? { network: m[1], title: m[2] } : { network: null, title: title || '' };
};

// ------------------------------------------------------------------ browser
const hasWindow = typeof window !== 'undefined';

export const platform = () => (hasWindow ? detectPlatform(navigator) : 'desktop');
export const isStandalone = () => hasWindow
  && (window.matchMedia?.('(display-mode: standalone)').matches || navigator.standalone === true);
const pushSupported = () => hasWindow && 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;

let installEvent = null;
const installListeners = new Set();

/** Call once at start-up: registers the service worker and keeps the install offer for our own button. */
export function startPwa() {
  if (!hasWindow) return;
  window.addEventListener('beforeinstallprompt', (event) => {
    event.preventDefault();
    installEvent = event;
    installListeners.forEach((fn) => fn());
  });
  window.addEventListener('appinstalled', () => {
    installEvent = null;
    installListeners.forEach((fn) => fn());
  });
  if ('serviceWorker' in navigator && window.isSecureContext && import.meta.env?.PROD) {
    navigator.serviceWorker.register('/sw.js', { scope: '/', updateViaCache: 'none' }).catch(() => { /* the site works without it */ });
  }
}

export const canInstall = () => Boolean(installEvent) && !isStandalone();
export function onInstallChange(fn) {
  installListeners.add(fn);
  return () => installListeners.delete(fn);
}
export async function install() {
  const event = installEvent;
  if (!event) return false;
  installEvent = null; // a prompt can be used once
  await event.prompt();
  const { outcome } = await event.userChoice;
  installListeners.forEach((fn) => fn());
  return outcome === 'accepted';
}

async function registration() {
  const ready = navigator.serviceWorker.ready;
  const late = new Promise((_, reject) => setTimeout(() => reject(new Error('The app is still starting. Reload the page and try again.')), 8000));
  return Promise.race([ready, late]);
}

export async function currentSubscription() {
  if (!pushSupported()) return null;
  const reg = await navigator.serviceWorker.getRegistration('/');
  return (await reg?.pushManager?.getSubscription()) || null;
}

export async function deviceStatus() {
  const subscription = await currentSubscription().catch(() => null);
  return {
    subscription,
    status: pushStatus({
      secure: hasWindow && window.isSecureContext, platform: platform(), standalone: isStandalone(), supported: pushSupported(),
      permission: pushSupported() ? Notification.permission : 'default', subscribed: Boolean(subscription),
    }),
  };
}

const payload = (subscription) => {
  const { endpoint, keys } = subscription.toJSON();
  return { endpoint, keys, installed: isStandalone() };
};

/** Ask for permission and subscribe. Must run directly from a tap; `save` stores it on the server. */
export async function enablePush(publicKey, save) {
  const permission = await Notification.requestPermission();
  if (permission !== 'granted') return { permission };
  const reg = await registration();
  let subscription = await reg.pushManager.getSubscription();
  if (subscription && !sameKey(subscription.options?.applicationServerKey, publicKey)) {
    await subscription.unsubscribe();
    subscription = null;
  }
  const isNew = !subscription;
  subscription = subscription || await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(publicKey) });
  try {
    return { permission, subscription, view: await save(payload(subscription)) };
  } catch (err) {
    if (isNew) await subscription.unsubscribe().catch(() => {});
    throw err;
  }
}

/** Turn this browser off. Works even when the server cannot be reached. */
export async function disablePush(remove) {
  const subscription = await currentSubscription();
  if (!subscription) return null;
  const { endpoint } = subscription;
  await subscription.unsubscribe();
  return remove ? remove(endpoint).catch(() => null) : null;
}

/** On start-up: refresh the server's copy of an existing subscription for the signed-in wallet. */
export async function syncPush(getPublicKey, save) {
  const subscription = await currentSubscription();
  if (!subscription || Notification.permission !== 'granted') return;
  const publicKey = await getPublicKey();
  if (sameKey(subscription.options?.applicationServerKey, publicKey)) await save(payload(subscription));
  else await enablePush(publicKey, save);
}

/** Messages from the service worker: { type: 'quentra:push' | 'quentra:open', ... } */
export function onWorkerMessage(fn) {
  if (!hasWindow || !('serviceWorker' in navigator)) return () => {};
  const handler = (event) => { if (String(event.data?.type || '').startsWith('quentra:')) fn(event.data); };
  navigator.serviceWorker.addEventListener('message', handler);
  navigator.serviceWorker.startMessages?.();
  return () => navigator.serviceWorker.removeEventListener('message', handler);
}
