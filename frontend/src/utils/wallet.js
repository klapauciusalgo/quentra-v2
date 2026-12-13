// Browser-wallet helpers (EIP-1193: MetaMask, Rabby, Coinbase Wallet, OKX …)
// and the stage model of the "connect wallet → approve agent" flow. Pure
// functions are exported separately so they can be unit-tested in Node.

export const shortAddress = (a) => (a && a.length > 12 ? `${a.slice(0, 6)}…${a.slice(-4)}` : a || '');

/** UTF-8 text -> 0x-hex, the form personal_sign expects. */
export function utf8ToHex(text) {
  const bytes = new TextEncoder().encode(text);
  return `0x${Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')}`;
}

/** Normalise a wallet error into a short message (null = user just closed the prompt). */
export function walletErrorMessage(err) {
  const code = err?.code ?? err?.error?.code;
  if (code === 4001 || /user (rejected|denied)/i.test(err?.message || '')) return null;
  if (code === -32002) return 'Your wallet already has a request open. Check the wallet window.';
  return err?.message?.replace(/^.*?:\s*/, '') || 'Wallet request failed';
}

/**
 * Which step of the flow to show.
 *  no-wallet  -> no injected provider
 *  connect    -> not signed in
 *  approve    -> signed in, no active agent
 *  active     -> agent approved (on Hyperliquid unless on_chain === false)
 */
export function walletStage({ hasProvider, me }) {
  if (me?.address) {
    if (me.agent?.status === 'active' && me.agent.on_chain !== false) return 'active';
    return 'approve';
  }
  return hasProvider ? 'connect' : 'no-wallet';
}

/** Display name of an injected EIP-1193 wallet (falls back to "your wallet"). */
export function walletName(provider) {
  if (!provider) return 'your wallet';
  if (provider.isRabby) return 'Rabby';
  if (provider.isCoinbaseWallet) return 'Coinbase Wallet';
  if (provider.isOkxWallet || provider.isOKExWallet) return 'OKX Wallet';
  if (provider.isTrust || provider.isTrustWallet) return 'Trust Wallet';
  if (provider.isBraveWallet) return 'Brave Wallet';
  if (provider.isMetaMask) return 'MetaMask';
  return 'your wallet';
}

// ------------------------------------------------------------------ wallet choice
// Installed wallets announce themselves through EIP-6963 (name, icon, rdns and
// their own provider), so several extensions can coexist without fighting over
// window.ethereum. The user's pick is remembered by rdns.

/** Well-known wallets, shown even when not installed (with install / open-in-app links). */
export const WALLET_CATALOG = [
  { rdns: 'io.metamask', name: 'MetaMask', color: '#F6851B', flag: 'isMetaMask', install: 'https://metamask.io/download/',
    deeplink: (url) => `https://metamask.app.link/dapp/${url.replace(/^https?:\/\//, '')}` },
  { rdns: 'io.rabby', name: 'Rabby', color: '#7084FF', flag: 'isRabby', install: 'https://rabby.io/' },
  { rdns: 'com.coinbase.wallet', name: 'Coinbase Wallet', color: '#0052FF', flag: 'isCoinbaseWallet', install: 'https://www.coinbase.com/wallet/downloads',
    deeplink: (url) => `https://go.cb-w.com/dapp?cb_url=${encodeURIComponent(url)}` },
  { rdns: 'com.okex.wallet', name: 'OKX Wallet', color: '#111111', flag: 'isOkxWallet', install: 'https://www.okx.com/web3' },
  { rdns: 'com.trustwallet.app', name: 'Trust Wallet', color: '#0500FF', flag: 'isTrust', install: 'https://trustwallet.com/download',
    deeplink: (url) => `https://link.trustwallet.com/open_url?coin_id=60&url=${encodeURIComponent(url)}` },
];

const PREF_KEY = 'quentra_wallet_rdns';
const LEGACY_RDNS = 'injected';
const discovered = new Map(); // rdns -> { info, provider }
const subscribers = new Set();
let discoveryStarted = false;

/** Only inline images are rendered (EIP-6963 recommends data URIs; never fetch remote icons). */
export const safeIcon = (icon) => (typeof icon === 'string' && /^data:image\/(png|svg\+xml|webp|jpeg|gif)[;,]/i.test(icon) ? icon : null);

export function startWalletDiscovery() {
  if (typeof window === 'undefined') return;
  if (!discoveryStarted) {
    discoveryStarted = true;
    window.addEventListener('eip6963:announceProvider', (event) => {
      const { info, provider } = event?.detail || {};
      if (!info?.rdns || !provider || typeof provider.request !== 'function') return;
      discovered.set(info.rdns, { info: { rdns: info.rdns, name: String(info.name || info.rdns).slice(0, 40), icon: safeIcon(info.icon) }, provider });
      subscribers.forEach((fn) => fn());
    });
  }
  window.dispatchEvent(new Event('eip6963:requestProvider'));
}

export function onWalletsChanged(fn) {
  subscribers.add(fn);
  return () => subscribers.delete(fn);
}

export const discoveredWallets = () => [...discovered.values()];

export function preferredWallet() {
  try { return localStorage.getItem(PREF_KEY) || null; } catch { return null; }
}

export function setPreferredWallet(rdns) {
  try { if (rdns) localStorage.setItem(PREF_KEY, rdns); } catch { /* private mode */ }
}

/** The provider to use: the wallet the user picked, else the legacy injected one. */
export function getProvider() {
  if (typeof window === 'undefined') return null;
  const pref = preferredWallet();
  if (pref && discovered.has(pref)) return discovered.get(pref).provider;
  return window.ethereum || null;
}

/** Provider for a wallet row id (an rdns, or 'injected' for window.ethereum). */
export function providerFor(id) {
  if (id === LEGACY_RDNS) return typeof window !== 'undefined' ? window.ethereum || null : null;
  return discovered.get(id)?.provider || null;
}

/**
 * Rows for the wallet picker (pure; unit-tested).
 *  - detected wallets first (last used on top), with their announced icon
 *  - a legacy window.ethereum wallet when nothing announced itself via EIP-6963
 *  - then well-known wallets that are not installed: install link on desktop,
 *    "open in app" deep link on phones
 */
export function walletOptions({ announced = [], legacy = null, preferred = null, mobile = false, url = '' } = {}) {
  const byRdns = new Map(WALLET_CATALOG.map((w) => [w.rdns, w]));
  const rows = announced.map(({ info }) => {
    const known = byRdns.get(info.rdns);
    return { id: info.rdns, name: info.name || known?.name || info.rdns, icon: info.icon || null,
      color: known?.color || '#8E8E93', installed: true, lastUsed: info.rdns === preferred };
  });
  if (!rows.length && legacy) {
    const known = WALLET_CATALOG.find((w) => legacy[w.flag] && !(w.flag === 'isMetaMask' && legacy.isRabby));
    rows.push({ id: LEGACY_RDNS, name: known?.name || walletName(legacy).replace(/^your wallet$/, 'Browser wallet'), icon: null,
      color: known?.color || '#8E8E93', installed: true, lastUsed: preferred === LEGACY_RDNS, catalogId: known?.rdns });
  }
  rows.sort((a, b) => Number(b.lastUsed) - Number(a.lastUsed));
  const present = new Set(rows.flatMap((r) => [r.id, r.catalogId]));
  const more = WALLET_CATALOG.filter((w) => !present.has(w.rdns)).map((w) => {
    const link = mobile && w.deeplink && url ? w.deeplink(url) : w.install;
    return { id: w.rdns, name: w.name, icon: null, color: w.color, installed: false,
      href: link, action: mobile && w.deeplink && url ? 'open' : 'install' };
  });
  return { detected: rows, more };
}

export async function requestAccount(provider) {
  const accounts = await provider.request({ method: 'eth_requestAccounts' });
  if (!accounts?.length) throw new Error('No account selected in your wallet');
  return accounts[0];
}

export async function currentChainId(provider) {
  return parseInt(await provider.request({ method: 'eth_chainId' }), 16);
}

export function personalSign(provider, address, message) {
  return provider.request({ method: 'personal_sign', params: [utf8ToHex(message), address] });
}

export function signTypedData(provider, address, typed) {
  return provider.request({ method: 'eth_signTypedData_v4', params: [address, JSON.stringify(typed)] });
}
