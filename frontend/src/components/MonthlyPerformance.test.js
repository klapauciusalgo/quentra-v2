import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const dir = path.dirname(fileURLToPath(import.meta.url));
const source = fs.readFileSync(path.join(dir, 'MonthlyPerformance.jsx'), 'utf8');
const detail = fs.readFileSync(path.join(dir, 'StrategyDetail.jsx'), 'utf8');

test('monthly section lives in the YoY tab and reuses the compare selection', () => {
  assert.match(detail, /<MonthlyPerformance[\s\S]*compareAlgos=\{compareAlgos\}/);
});

test('year picker is keyboard and screen-reader friendly', () => {
  assert.match(source, /role="group" aria-label="Select year"/);
  assert.match(source, /aria-label="Previous year"/);
  assert.match(source, /aria-pressed=\{y === activeYear\}/);
});

test('empty, upcoming, partial and loading months are labelled', () => {
  for (const text of ['No trades', 'Upcoming', 'MTD', 'Loading ']) assert.ok(source.includes(text), text);
  assert.match(source, /<caption className="sr-only">/);
});

test('narrow screens scroll the table instead of wrapping cells', () => {
  assert.match(source, /whitespace-nowrap/);
  assert.match(source, /sticky left-0/);
});
