import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const source = fs.readFileSync(path.join(here, 'LandingPage.jsx'), 'utf8');

test('landing drops unverifiable claims and the auto-trading wording', () => {
  for (const claim of [/Liquidation Rate/, /0\.0% LIQUIDATION/, /Latency/i, /117,338/, /ZERO BLACK BOX/, /AUTONOMOUS ENGINE/, />\s*Masuk\s*</]) {
    assert.doesNotMatch(source, claim);
  }
  assert.match(source, /does not place trades for you/);
  assert.match(source, /past performance does not guarantee future results/);
});

test('figures come from the live landing summary with the bundled catalog as fallback', () => {
  assert.match(source, /fetch\('\/api\/landing\/summary\?symbol=BTCUSDT'\)/);
  assert.match(source, /algosFromCatalog\(strategiesData\)/);
  assert.doesNotMatch(source, /532/); // buy & hold is never hard-coded
});

test('one tour with five real screenshots that follow the theme', () => {
  assert.match(source, /role="tablist" aria-label="Product tour"/);
  for (const shot of ['chart', 'radar', 'yoy', 'trades', 'risk']) {
    assert.ok(fs.existsSync(path.join(here, '..', '..', 'public', 'snapshots', 'v2', `${shot}-light.webp`)), shot);
    assert.ok(fs.existsSync(path.join(here, '..', '..', 'public', 'snapshots', 'v2', `${shot}-dark.webp`)), shot);
  }
  assert.match(source, /\/snapshots\/v2\/\$\{name\}-\$\{theme === 'dark' \? 'dark' : 'light'\}\.webp/);
  assert.doesNotMatch(source, /hero_quant_motion/);
});

test('leaderboard, bull vs bear years, FAQ and mobile sticky launch bar are present', () => {
  for (const id of ['leaderboard', 'years', 'tour', 'method', 'faq', 'risk-note']) {
    assert.match(source, new RegExp(`id="${id}"`));
  }
  assert.match(source, /IntersectionObserver/);
});
