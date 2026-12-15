import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const read = (...p) => fs.readFileSync(path.join(here, ...p), 'utf8');
const app = read('..', 'App.jsx');
const dash = read('altseason', 'AltseasonDashboard.jsx');

test('App exposes an Altseason view right after Full Platform that renders only the dashboard', () => {
  const full = app.indexOf("setActiveView('all')");
  const alts = app.indexOf("setActiveView('altseason')");
  const chart = app.indexOf("setActiveView('chart')");
  assert.ok(full > 0 && full < alts && alts < chart);
  assert.match(app, /activeView === 'altseason' && \(/);
  assert.match(app, /<AltseasonDashboard \/>/);
  assert.doesNotMatch(app, /activeView === 'all' \|\| activeView === 'altseason'/);
});

test('dashboard composes every section and handles loading and errors', () => {
  for (const c of ['HeroStatus', 'ConditionCards', 'SignalChart', 'HowItWorks', 'EpisodeTable', 'TrackRecord', 'ActionGuide', 'Skeleton', 'ErrorState']) {
    assert.match(dash, new RegExp(`<${c}\\b`), c);
  }
  assert.match(dash, /Try again/);
  assert.match(read('altseason', 'useAltseason.js'), /\$\{API_BASE\}\/api\/altseason/);
});

test('chart is keyboard accessible and the not-advice note is shown', () => {
  const chart = read('altseason', 'SignalChart.jsx');
  assert.match(chart, /tabIndex=\{0\}/);
  assert.match(chart, /e\.key === 'ArrowLeft'/);
  assert.match(chart, /aria-live="polite"/);
  assert.match(read('altseason', 'Explainer.jsx'), /Research tool, not investment advice\./);
});
