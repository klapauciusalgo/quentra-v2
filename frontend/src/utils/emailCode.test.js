import test from 'node:test';
import assert from 'node:assert/strict';
import { clockText, digitsOf, loadSent, looksLikeEmail, saveSent } from './emailCode.js';

const memory = () => { const m = {}; return { getItem: (k) => m[k] ?? null, setItem: (k, v) => { m[k] = v; }, removeItem: (k) => { delete m[k]; } }; };

test('email and code input', () => {
  for (const ok of ['a@b.co', ' ana.b+x@mail.example.com ']) assert.equal(looksLikeEmail(ok), true);
  for (const bad of ['', 'ana', 'ana@b', 'a b@c.de', 'a@b.co,c@d.co', null]) assert.equal(looksLikeEmail(bad), false);
  assert.equal(digitsOf('12 34-56 78'), '123456');
  assert.equal(digitsOf(null), '');
  assert.equal(clockText(60), '1:00');
  assert.equal(clockText(9), '0:09');
});

test('a pending code survives a reload of the tab, until it expires or is for another purpose', () => {
  const store = memory();
  const sent = { challenge: 'c', email: 'a@b.co', mode: 'signin', expiresAt: 1000, resendAt: 60 };
  saveSent(sent, store);
  assert.deepEqual(loadSent('signin', 999, store), sent);
  assert.equal(loadSent('signin', 1000, store), null);
  assert.equal(loadSent('add', 999, store), null);
  saveSent(null, store);
  assert.equal(loadSent('signin', 999, store), null);
  store.setItem('quentra:email-code', '{broken');
  assert.equal(loadSent('signin', 0, store), null);
  assert.equal(loadSent('signin', 0, null), null);
});
