// Hyperliquid network choice (testnet / mainnet). Pure helpers, unit-tested in Node.

export const NETWORKS = ['testnet', 'mainnet'];

export const NETWORK_META = {
  testnet: { label: 'Testnet', tone: 'orange', cssVar: '--apple-orange', funds: 'Test USDC, no real value', app: 'https://app.hyperliquid-testnet.xyz' },
  mainnet: { label: 'Mainnet', tone: 'green', cssVar: '--apple-green', funds: 'Real USDC', app: 'https://app.hyperliquid.xyz' },
};

export const normalizeNetwork = (n) => (NETWORKS.includes(String(n || '').toLowerCase()) ? String(n).toLowerCase() : 'testnet');

/** Agent state of a network from /api/wallet/me `networks`: 'active' | 'pending' | null. */
export const agentState = (networks, net) => networks?.[net]?.agent ?? null;

/**
 * What switching from `from` to `to` means for this wallet.
 * Mainnet always asks for confirmation (real funds); testnet never does.
 */
export function networkSwitchPlan(from, to, networks = {}) {
  const target = normalizeNetwork(to);
  const info = networks?.[target] || {};
  const agentReady = info.agent === 'active';
  const executionAvailable = info.execution_available !== false;
  const notes = [];
  if (target === 'mainnet') {
    notes.push('Orders use real USDC from your Hyperliquid account.');
    notes.push('Your testnet agent, algos and budgets stay on testnet. Mainnet keeps its own, and automated trading starts switched off.');
    notes.push(agentReady ? 'Your mainnet trading agent is already approved.' : 'You will approve a separate mainnet trading agent (one signature, no gas).');
    if (!executionAvailable) notes.push('Trading from Quentra is not enabled on mainnet on this server yet: you can view your account but not place orders.');
  }
  return { from: normalizeNetwork(from), to: target, changes: normalizeNetwork(from) !== target, needsConfirm: target === 'mainnet', agentReady, executionAvailable, notes };
}
