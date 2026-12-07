import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const read = (...p) => fs.readFileSync(path.join(here, ...p), 'utf8');
const app = read('..', 'App.jsx');
const dash = read('portfolio', 'PortfolioDashboard.jsx');
const cal = read('portfolio', 'DailyPnlCalendar.jsx');

test('App exposes a Portfolio view that renders only the dashboard', () => {
  assert.match(app, /setActiveView\('portfolio'\)/);
  assert.match(app, /activeView === 'portfolio' && \(/);
  assert.match(app, /<PortfolioDashboard \/>/);
});

test('dashboard composes option A cards plus the daily PnL calendar', () => {
  for (const c of ['PortfolioKpis', 'EquityCurveCard', 'DailyPnlCalendar', 'PositionsCard', 'AutomationCard', 'AllocationCard', 'ActivityCard', 'MonthlyReturnsCard', 'CostsCard']) {
    assert.match(dash, new RegExp(`<${c}\\b`), c);
  }
});

test('demo data is clearly labelled and the agent wallet is described as trade-only', () => {
  assert.match(dash, /Demo data\./);
  assert.match(dash, /cannot withdraw/);
});

test('calendar is accessible and month navigation is bounded by available data', () => {
  assert.match(cal, /role="grid"/);
  assert.match(cal, /label="Previous month"/);
  assert.match(cal, /disabled=\{!canPrev\}/);
  assert.match(cal, /disabled=\{!canNext\}/);
});

test('wallet connect card explains agent permissions and never asks for keys', () => {
  const card = read('portfolio', 'WalletConnectCard.jsx');
  assert.match(dash, /<WalletConnectCard onSession=\{setSession\} \/>/);
  assert.match(card, /Withdraw or transfer your funds/);
  assert.match(card, /No transaction, no gas/);
  assert.doesNotMatch(card, /private[_ ]?key\s*[:=]/i);
  const api = read('..', 'utils', 'walletApi.js');
  assert.match(api, /credentials: 'include'/);
  assert.match(api, /eth_signTypedData_v4|signTypedData/);
});

test('live automation: master switch, kill switch and confirmations', () => {
  const card = read('portfolio', 'LiveAutomationCard.jsx');
  assert.match(dash, /<LiveAutomationCard network=/);
  assert.match(card, /window\.confirm\(`Turn on automated trading\?/);
  assert.match(card, /Emergency stop/);
  assert.match(card, /closeAllPositions/);
  assert.match(card, /1 long \+ 1 short per coin/);
});

test('positions panel: TP/SL, close and close-all for every position', () => {
  const card = read('portfolio', 'PositionsCard.jsx');
  assert.match(dash, /<PositionsCard positions=\{data\.positions\} manage=\{manage\}/);
  assert.match(dash, /if \(isDemo \|\| !agentActive\) return undefined/); // demo data is never actionable
  assert.match(card, /TpslEditor/);
  assert.match(card, /ClosePanel/);
  assert.match(card, /window\.confirm\(text\)/); // close all asks first
  assert.match(card, /Algo positions always keep a stop-loss/);
  const api = read('..', 'utils', 'walletApi.js');
  assert.match(api, /\/positions\/close-all/);
  assert.match(api, /encodeURIComponent\(coin\)/);
});
