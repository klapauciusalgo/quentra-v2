import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { NETWORKS, NETWORK_META, normalizeNetwork, agentState, networkSwitchPlan } from './network.js';

test('networks and their labels', () => {
  assert.deepEqual(NETWORKS, ['testnet', 'mainnet']);
  assert.equal(NETWORK_META.mainnet.app, 'https://app.hyperliquid.xyz');
  assert.equal(normalizeNetwork('MAINNET'), 'mainnet');
  assert.equal(normalizeNetwork('devnet'), 'testnet');
  assert.equal(normalizeNetwork(undefined), 'testnet');
  assert.equal(agentState({ mainnet: { agent: 'active' } }, 'mainnet'), 'active');
  assert.equal(agentState(undefined, 'mainnet'), null);
});

test('switching to mainnet always asks for confirmation and explains what changes', () => {
  const p = networkSwitchPlan('testnet', 'mainnet', { mainnet: { agent: null, execution_available: true } });
  assert.equal(p.changes, true); assert.equal(p.needsConfirm, true); assert.equal(p.agentReady, false);
  assert.ok(p.notes.some((n) => /real USDC/.test(n)));
  assert.ok(p.notes.some((n) => /separate mainnet trading agent/.test(n)));
  assert.ok(!p.notes.some((n) => /not enabled/.test(n)));
  const ready = networkSwitchPlan('testnet', 'mainnet', { mainnet: { agent: 'active', execution_available: false } });
  assert.ok(ready.notes.some((n) => /already approved/.test(n)));
  assert.ok(ready.notes.some((n) => /not enabled on mainnet/.test(n)));
});

test('switching to testnet needs no confirmation; staying put is a no-op', () => {
  const back = networkSwitchPlan('mainnet', 'testnet', {});
  assert.equal(back.needsConfirm, false); assert.equal(back.changes, true); assert.deepEqual(back.notes, []);
  assert.equal(networkSwitchPlan('mainnet', 'mainnet', {}).changes, false);
});

test('dashboard wires the switch and reloads every card per network', () => {
  const dash = readFileSync(new URL('../components/portfolio/PortfolioDashboard.jsx', import.meta.url), 'utf8');
  assert.match(dash, /<NetworkSwitch network=\{session\.network\} networks=\{session\.networks\} onSwitched=\{setSession\}/);
  assert.match(dash, /<React\.Fragment key=\{connected \? network : 'signed-out'\}>/);
  assert.match(dash, /useLivePortfolio\(session\?\.address \|\| null, session\?\.network\)/);
  const sw = readFileSync(new URL('../components/portfolio/NetworkSwitch.jsx', import.meta.url), 'utf8');
  assert.match(sw, /role="radiogroup"/);
  assert.match(sw, /aria-modal="true"/);
  assert.match(sw, /plan\.needsConfirm/);
  const api = readFileSync(new URL('./walletApi.js', import.meta.url), 'utf8');
  assert.match(api, /setWalletNetwork = \(network\) => call\('\/network', \{ method: 'PUT', body: \{ network \} \}\)/);
});
