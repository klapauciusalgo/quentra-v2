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

export function getProvider() {
  return typeof window !== 'undefined' ? window.ethereum || null : null;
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
