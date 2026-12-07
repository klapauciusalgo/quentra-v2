import test from 'node:test';
import assert from 'node:assert/strict';
import { shortAddress, utf8ToHex, walletErrorMessage, walletStage } from './wallet.js';

test('address shortening and utf-8 hex encoding for personal_sign', () => {
  assert.equal(shortAddress('0x7a3f00000000000000000000000000000000c21a'), '0x7a3f…c21a');
  assert.equal(shortAddress(null), '');
  assert.equal(utf8ToHex('Hi'), '0x4869');
  assert.equal(utf8ToHex('é'), '0xc3a9');
});

test('a closed wallet prompt is silent, other errors are readable', () => {
  assert.equal(walletErrorMessage({ code: 4001, message: 'User rejected the request.' }), null);
  assert.match(walletErrorMessage({ code: -32002 }), /already has a request open/);
  assert.equal(walletErrorMessage({ message: 'Error: Hyperliquid down' }), 'Hyperliquid down');
});

test('flow stage follows session and agent state', () => {
  assert.equal(walletStage({ hasProvider: false, me: { address: null } }), 'no-wallet');
  assert.equal(walletStage({ hasProvider: true, me: { address: null } }), 'connect');
  assert.equal(walletStage({ hasProvider: true, me: { address: '0x1', agent: null } }), 'approve');
  assert.equal(walletStage({ hasProvider: true, me: { address: '0x1', agent: { status: 'pending' } } }), 'approve');
  assert.equal(walletStage({ hasProvider: false, me: { address: '0x1', agent: { status: 'active' } } }), 'active');
  assert.equal(walletStage({ hasProvider: true, me: { address: '0x1', agent: { status: 'active', on_chain: false } } }), 'approve');
});
