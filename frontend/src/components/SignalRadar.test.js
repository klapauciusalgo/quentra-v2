import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const dir = path.dirname(fileURLToPath(import.meta.url));
const source = fs.readFileSync(path.join(dir, 'SignalRadar.jsx'), 'utf8');
const app = fs.readFileSync(path.join(dir, '..', 'App.jsx'), 'utf8');

test('states are labelled in text, not colour only', () => {
  for (const label of ['ARMED', 'BLOCKED', 'WATCHING']) assert.match(source, new RegExp(`'${label}'`));
  assert.match(source, /aria-label=\{isLong \? 'Long' : 'Short'\}/);
  assert.match(source, /role="meter"/);
});

test('empty, loading, error and stale states are handled', () => {
  assert.match(source, /No algo is close to entry right now\./);
  assert.match(source, /No open positions on/);
  assert.match(source, /aria-busy="true"/);
  assert.match(source, /Radar unavailable/);
  assert.match(source, /stale/);
});

test('explains that signals are decided at candle close', () => {
  assert.match(source, /signals are only decided when the candle closes/);
  assert.match(source, /Touched intrabar — needs the candle to close beyond/);
});

test('settings popover stacks above the chart section', () => {
  assert.match(source, /showSettings \? 'z-40' : 'z-10'/);
  assert.match(app, /<section className="relative z-20">\s*<SignalRadar/);
});
