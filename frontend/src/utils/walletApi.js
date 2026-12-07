import { API_BASE } from '../config';
import { requestAccount, currentChainId, personalSign, signTypedData } from './wallet';

// The wallet session is an httpOnly, SameSite=Strict cookie scoped to
// /api/wallet, so these calls must be same-origin with credentials included.
async function call(path, { method = 'GET', body } = {}) {
  const res = await fetch(`${API_BASE}/api/wallet${path}`, {
    method,
    credentials: 'include',
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `Request failed (${res.status})`);
  return data;
}

export const walletConfig = () => call('/config');
export const walletMe = (verify = false) => call(`/me${verify ? '?verify=true' : ''}`);
export const walletLogout = () => call('/logout', { method: 'POST' });
export const revokeAgent = () => call('/agent/revoke', { method: 'POST' });

/** Step 1: connect + sign the sign-in message. Returns the signed-in address. */
export async function signInWithWallet(provider) {
  const address = await requestAccount(provider);
  const chainId = await currentChainId(provider);
  const { message, nonce } = await call('/challenge', { method: 'POST', body: { address, chain_id: chainId } });
  const signature = await personalSign(provider, address, message);
  return (await call('/verify', { method: 'POST', body: { address, nonce, signature } })).address;
}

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
export const closeAllPositions = () => call('/execution/close-all', { method: 'POST' });

// Positions panel (any position on the account, manual or algo)
const coinPath = (coin) => `/positions/${encodeURIComponent(coin)}`;
/** body: { sl_px?, tp_px? } — a number sets the level, null removes it, a missing key keeps it. */
export const setPositionTpsl = (coin, body) => call(`${coinPath(coin)}/tpsl`, { method: 'POST', body });
export const closePosition = (coin, fraction = 1) => call(`${coinPath(coin)}/close`, { method: 'POST', body: { fraction } });
export const closeEveryPosition = () => call('/positions/close-all', { method: 'POST' });
