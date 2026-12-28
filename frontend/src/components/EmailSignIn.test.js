import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';

const read = (p) => fs.readFileSync(new URL(p, import.meta.url), 'utf8');
const form = read('./EmailSignIn.jsx');
const modal = read('./AuthModal.jsx');
const auth = read('../context/AuthContext.jsx');
const card = read('./portfolio/WalletConnectCard.jsx');
const portfolio = read('./portfolio/PortfolioDashboard.jsx');

test('the code field works with the phone keyboard and code autofill', () => {
  assert.match(form, /autoComplete="one-time-code"/);
  assert.match(form, /inputMode="numeric"/);
  assert.match(form, /type="email"/);
});

test('email sign-in is offered only when the server can send codes; wallets stay available', () => {
  assert.match(modal, /!linkCode && emailSignIn &&/);
  assert.match(modal, /const showWallets = mode !== 'add' && !codeSentTo;/);
  assert.match(auth, /setEmailSignIn\(Boolean\(me\?\.email_sign_in\)\)/);
});

test('a wallet is connected to an email only where the user is shown that email', () => {
  assert.match(modal, /signIn\(wallet\.id, mode === 'connect' \? user\.email : null\)/);
  assert.match(modal, /It will be connected to/);
  assert.match(card, /signInWithWallet\(provider, emailToLink\)/);
  assert.match(card, /The wallet is then connected to \$\{emailToLink\}/);
});

test('email sessions are view-only, and switching wallets does not sign them out', () => {
  assert.match(auth, /isViewOnly: user\?\.scope === 'linked' \|\| user\?\.scope === 'email'/);
  assert.match(auth, /addressRef\.current = next\?\.provider === 'wallet' \? next\.address : null/);
  assert.match(portfolio, /const viewOnly = byEmail \|\| session\?\.scope === 'linked'/);
});

test('codes are never written to storage', () => {
  assert.doesNotMatch(form, /localStorage/);
  assert.doesNotMatch(form, /saveSent\([^)]*code[^)]*\)/);
});
