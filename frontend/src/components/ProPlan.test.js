import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const read = (...p) => fs.readFileSync(path.join(here, ...p), 'utf8');
const detail = read('StrategyDetail.jsx');
const locked = read('LockedRules.jsx');
const upgrade = read('UpgradeModal.jsx');
const auth = read('..', 'context', 'AuthContext.jsx');
const header = read('Header.jsx');

test('thesis and parameters follow the Pro plan (strategy_rules), not just sign-in', () => {
  assert.match(detail, /entitlements\?\.strategy_rules/);
  assert.match(detail, /canViewRules \? \(/);
  assert.match(detail, /<LockedThesis \/>/);
  assert.match(detail, /<LockedParameters parameters=\{params\} locked=\{strategy\?\.locked_parameters/);
});

test('locked view shows parameter names with lock chips and never values', () => {
  assert.match(locked, /locked\.map\(\(k\) => \[k, null\]\)/);
  assert.match(locked, /value === null \?/);
  assert.match(locked, /parameters locked/);
  assert.match(locked, /Unlock with Pro/);
  assert.match(locked, /What&apos;s in Pro\?/);
});

test('upgrade explainer: copy address, reach out on X, check status', () => {
  assert.match(upgrade, /https:\/\/x\.com\/i_setyawans/);
  assert.match(upgrade, /handle: 'i_setyawans'/);
  assert.match(upgrade, /navigator\.clipboard\.writeText\(address\)/);
  assert.match(upgrade, /Check my status/);
  assert.match(upgrade, /rel="noopener noreferrer"/);
});

test('wallets default to the Regular plan; the menu shows the plan', () => {
  assert.match(auth, /plan: plan === 'pro' \? 'pro' : 'regular'/);
  assert.match(auth, /isPro: user\?\.plan === 'pro'/);
  assert.match(header, /Upgrade to Pro/);
  assert.match(header, />Regular</);
});
