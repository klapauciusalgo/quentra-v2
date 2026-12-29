import { API_BASE } from '../config';
import { requestAccount, currentChainId, personalSign, signTypedData } from './wallet';

// The wallet session is an httpOnly, SameSite=Strict cookie scoped to
// /api/wallet, so these calls must be same-origin with credentials included.
async function call(path, { method = 'GET', body, keepalive = false } = {}) {
  const res = await fetch(`${API_BASE}/api/wallet${path}`, {
    method,
    credentials: 'include',
    keepalive,
    cache: 'no-store',
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = Array.isArray(data.detail) ? data.detail.map((d) => d?.msg).filter(Boolean).join('; ') : data.detail;
    const err = new Error(typeof detail === 'string' && detail ? detail : `Request failed (${res.status})`);
    err.status = res.status;
    throw err;
  }
  return data;
}

export const walletConfig = () => call('/config');
export const walletMe = (verify = false) => call(`/me${verify ? '?verify=true' : ''}`);
export const walletLogout = () => call('/logout', { method: 'POST' });
export const walletLogoutAll = () => call('/logout-all', { method: 'POST' });
export const revokeAgent = () => call('/agent/revoke', { method: 'POST' });

/** Step 1: connect + sign the sign-in message. Returns the signed-in address.
 *  `linkEmail`: the email of the current email session, to connect it to this wallet. */
export async function signInWithWallet(provider, linkEmail = null) {
  const address = await requestAccount(provider);
  const chainId = await currentChainId(provider);
  const { message, nonce } = await call('/challenge', { method: 'POST', body: { address, chain_id: chainId } });
  const signature = await personalSign(provider, address, message);
  return (await call('/verify', { method: 'POST', body: { address, nonce, signature, link_email: linkEmail || undefined } })).address;
}

// Email sign-in: a code goes to the address; `challenge` ties it to this browser.
export const startEmail = (email) => call('/email/start', { method: 'POST', body: { email } });
/** `connect`: add the email to the signed-in wallet instead of signing in by email. */
export const verifyEmailCode = (challenge, code, connect = false) => call('/email/verify', { method: 'POST', body: { challenge, code, connect } });
export const removeEmail = () => call('/email', { method: 'DELETE' });

/** Step 2: approve Quentra's agent wallet on Hyperliquid (trade-only, no withdrawals). */
export async function approveAgent(provider, address) {
  const chainId = await currentChainId(provider);
  const { typed_data: typed } = await call('/agent/prepare', { method: 'POST', body: { chain_id: chainId } });
  const signature = await signTypedData(provider, address, typed);
  return (await call('/agent/approve', { method: 'POST', body: { signature } })).agent;
}

/** Live portfolio report of the signed-in wallet (daily PnL for `month`, YYYY-MM). */
export const fetchLivePortfolio = (month) => call(`/portfolio?period=month${month ? `&month=${month}` : ''}`);

// ---- automated execution (stage 2)
export const fetchExecution = () => call('/execution');
export const saveExecutionSettings = (body) => call('/execution', { method: 'PUT', body });
export const saveAlgo = (body) => call('/execution/algos', { method: 'PUT', body });
export const fetchAvailableEquity = () => call('/execution/equity');
export const closeAllPositions = () => call('/execution/close-all', { method: 'POST' });

// Positions panel (any position on the account, manual or algo)
const coinPath = (coin) => `/positions/${encodeURIComponent(coin)}`;
/** body: { sl_px?, tp_px? } — a number sets the level, null removes it, a missing key keeps it. */
export const setPositionTpsl = (coin, body) => call(`${coinPath(coin)}/tpsl`, { method: 'POST', body });
export const closePosition = (coin, fraction = 1) => call(`${coinPath(coin)}/close`, { method: 'POST', body: { fraction } });
export const closeEveryPosition = () => call('/positions/close-all', { method: 'POST' });

// Manual trading (order panel + open orders). BTC and ETH, cross margin.
export const getTradeInfo = (coin) => call(`/trade-info?coin=${encodeURIComponent(coin)}`);
export const setLeverage = (coin, leverage) => call('/leverage', { method: 'POST', body: { coin, leverage } });
/** body: { coin, side:'long'|'short', type:'market'|'limit', size, limit_px?, tif?, reduce_only?, sl_px?, tp_px? } */
export const placeOrder = (body) => call('/orders', { method: 'POST', body });
export const getOpenOrders = () => call('/orders');
export const cancelOrder = (coin, oid) => call(`/orders/${encodeURIComponent(coin)}/${encodeURIComponent(oid)}`, { method: 'DELETE' });
/** Cancels resting limit orders only (TP/SL stay); coin null = every coin. */
export const cancelAllOrders = (coin = null) => call('/orders/cancel-all', { method: 'POST', body: { coin } });

/** Switch the signed-in wallet between Hyperliquid testnet and mainnet. Returns the new /me payload. */
export const setWalletNetwork = (network) => call('/network', { method: 'PUT', body: { network } });

// Notifications (this wallet's devices, what to notify, order results in the bell)
export const fetchPush = () => call('/push');
export const savePushDevice = (body) => call('/push/subscribe', { method: 'POST', body });
export const removePushEndpoint = (endpoint) => call('/push/unsubscribe', { method: 'POST', body: { endpoint } });
export const removePushDevice = (id) => call(`/push/devices/${id}`, { method: 'DELETE' });
export const savePushPrefs = (body) => call('/push/prefs', { method: 'PUT', body });
export const sendPushTest = (endpoint) => call('/push/test', { method: 'POST', body: { endpoint } });
export const fetchOrderActivity = () => call('/push/activity');

// Favorite coins and saved Screener filters of the account. `keepalive`: a click right before closing the page still counts.
export const fetchMarketPrefs = () => call('/markets');
export const changeMarketPrefs = (body) => call('/markets', { method: 'POST', body, keepalive: true });
export const importMarketPrefs = (body) => call('/markets/import', { method: 'POST', body });

// Chart drawings of the account, one coin at a time.
export const fetchDrawings = (symbol) => call(`/markets/drawings?symbol=${encodeURIComponent(symbol)}`);
export const changeDrawings = (body) => call('/markets/drawings', { method: 'POST', body, keepalive: JSON.stringify(body).length < 30_000 });

// Phone linking: a signed-in browser shows a single-use code, the phone redeems it (view-only).
export const startLink = () => call('/link/start', { method: 'POST' });
export const linkStatus = () => call('/link/status');
export const redeemLink = (code) => call('/link/redeem', { method: 'POST', body: { code } });

// iPhone widgets linked to this wallet (they hold their own read-only token).
export const fetchWidgets = () => call('/widget/links');
export const removeWidget = (id) => call(`/widget/links/${encodeURIComponent(id)}`, { method: 'DELETE' });
