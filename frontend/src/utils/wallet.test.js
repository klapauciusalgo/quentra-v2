import test from 'node:test';
import assert from 'node:assert/strict';
import { shortAddress, utf8ToHex, walletErrorMessage, walletStage } from './wallet.js';
import { walletName, walletOptions, safeIcon } from './wallet.js';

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

test('wallet name for the sign-in button', () => {
  assert.equal(walletName(null), 'your wallet');
  assert.equal(walletName({ isMetaMask: true }), 'MetaMask');
  assert.equal(walletName({ isMetaMask: true, isRabby: true }), 'Rabby'); // Rabby also sets isMetaMask
  assert.equal(walletName({}), 'your wallet');
});

test('wallet picker: detected first (last used on top), then the rest with install / open-in-app links', () => {
  const announced = [
    { info: { rdns: 'io.rabby', name: 'Rabby Wallet', icon: 'data:image/svg+xml;base64,AA' } },
    { info: { rdns: 'io.metamask', name: 'MetaMask', icon: null } },
    { info: { rdns: 'xyz.unknown', name: 'Some Wallet', icon: null } },
  ];
  const { detected, more } = walletOptions({ announced, preferred: 'io.metamask' });
  assert.deepEqual(detected.map((w) => w.id), ['io.metamask', 'io.rabby', 'xyz.unknown']);
  assert.equal(detected[0].lastUsed, true);
  assert.equal(detected[1].icon, 'data:image/svg+xml;base64,AA');
  assert.deepEqual(more.map((w) => w.id), ['com.coinbase.wallet', 'com.okex.wallet', 'com.trustwallet.app']);
  assert.ok(more.every((w) => w.action === 'install' && w.href.startsWith('https://')));

  const phone = walletOptions({ mobile: true, url: 'https://app.example/app' });
  assert.equal(phone.detected.length, 0);
  const mm = phone.more.find((w) => w.id === 'io.metamask');
  assert.equal(mm.action, 'open');
  assert.equal(mm.href, 'https://metamask.app.link/dapp/app.example/app');
  assert.equal(phone.more.find((w) => w.id === 'io.rabby').action, 'install'); // no deep link

  // legacy window.ethereum when no wallet announced itself
  const legacy = walletOptions({ legacy: { isMetaMask: true, isRabby: true, request() {} } });
  assert.equal(legacy.detected[0].id, 'injected');
  assert.equal(legacy.detected[0].name, 'Rabby');
  assert.ok(!legacy.more.some((w) => w.id === 'io.rabby'));
});

test('wallet icons: only inline images are rendered', () => {
  assert.equal(safeIcon('data:image/png;base64,AAA'), 'data:image/png;base64,AAA');
  assert.equal(safeIcon('https://evil.example/x.png'), null);
  assert.equal(safeIcon('javascript:alert(1)'), null);
  assert.equal(safeIcon('data:text/html;base64,AAA'), null);
});
