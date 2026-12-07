import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const sourcePath = path.join(path.dirname(fileURLToPath(import.meta.url)), 'NotificationBell.jsx');
const source = fs.readFileSync(sourcePath, 'utf8');

test('lists active algos before the activity history', () => {
  assert.ok(source.indexOf('Active Algos (') < source.indexOf('Recent Activity'));
  assert.match(source, /Standby \(flat, waiting for entry\)/);
});

test('optional stop/target never render a bare 0', () => {
  assert.doesNotMatch(source, /\{algo\.(stop_loss|take_profit) &&/);
  assert.match(source, /algo\.stop_loss \? \(/);
  assert.match(source, /algo\.take_profit \? \(/);
});

test('bell cannot close real positions or broadcast simulated signals', () => {
  assert.doesNotMatch(source, /onCloseSignal|onSimulateSignal|Simulate/);
});

test('footer shows each asset with its own price', () => {
  assert.match(source, /BTC: \{btcPrice/);
  assert.match(source, /ETH: \{ethPrice/);
});
