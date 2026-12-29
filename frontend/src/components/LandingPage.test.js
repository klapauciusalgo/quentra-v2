import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const source = fs.readFileSync(path.join(here, 'LandingPage.jsx'), 'utf8');

test('landing drops unverifiable claims and says how orders really happen', () => {
  for (const claim of [/Liquidation Rate/, /0\.0% LIQUIDATION/, /Latency/i, /117,338/, /ZERO BLACK BOX/, /AUTONOMOUS ENGINE/, />\s*Masuk\s*</]) {
    assert.doesNotMatch(source, claim);
  }
  assert.doesNotMatch(source, /does not place trades for you/); // automation exists since then
  assert.match(source, /Quentra never places an order unless you place it yourself or switch automation on/);
  assert.match(source, /past performance does not guarantee future results/);
});

test('figures are read from the server, never typed in', () => {
  assert.match(source, /fetch\('\/api\/landing\/summary\?symbol=BTCUSDT'\)/);
  assert.match(source, /algosFromCatalog\(strategiesData\)/);
  assert.match(source, /useLandingNow\(\)/);
  assert.doesNotMatch(source, /\b(394|392|532|581)\b/); // coin count and buy & hold move
});

test('every screenshot exists in light and dark, with the size the page reserves for it', () => {
  const shot = fs.readFileSync(path.join(here, 'landing', 'Snapshot.jsx'), 'utf8');
  const sizes = new Map([...shot.matchAll(/'?([\w-]+)'?: \[(\d+), (\d+)\]/g)].map((m) => [m[1], [Number(m[2]), Number(m[3])]]));
  const used = new Set([...source.matchAll(/<Snapshot name="([\w-]+)"(?: phone="([\w-]+)")?/g)].flatMap((m) => [m[1], m[2]]).filter(Boolean));
  assert.ok(used.size >= 9);
  assert.deepEqual([...used].sort(), [...sizes.keys()].sort());
  for (const name of used) {
    for (const mode of ['light', 'dark']) {
      const file = fs.readFileSync(path.join(here, '..', '..', 'public', 'snapshots', 'v3', `${name}-${mode}.webp`));
      assert.equal(file.toString('latin1', 12, 16), 'VP8 ', `${name}-${mode}`);
      assert.deepEqual([file.readUInt16LE(26) & 0x3fff, file.readUInt16LE(28) & 0x3fff], sizes.get(name), `${name}-${mode}`);
    }
  }
});

test('sections, old deep links and the mobile launch bar are present', () => {
  const ids = ['features', 'record', 'leaderboard', 'years', 'method', 'automation', 'faq', 'risk-note'];
  for (const id of ids) assert.match(source, new RegExp(`id="${id}"`));
  const footer = fs.readFileSync(path.join(here, 'Footer.jsx'), 'utf8');
  for (const [, id] of footer.matchAll(/'\/#([\w-]+)'/g)) assert.ok(ids.includes(id), id);
  assert.match(source, /IntersectionObserver/);
});
