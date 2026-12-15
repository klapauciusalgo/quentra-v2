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
  for (const c of ['PortfolioKpis', 'EquityCurveCard', 'DailyPnlCalendar', 'PositionsCard', 'AutomationCard', 'AllocationCard', 'ActivityCard', 'MonthlyReturnsCard']) {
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
  // clicking a day opens its trade list, with keyboard stepping and close
  assert.match(cal, /<DayDetail/);
  assert.match(cal, /label="Previous active day"/);
  assert.match(cal, /label="Close day details"/);
  assert.match(cal, /e.key === 'Escape'/);
});

test('wallet connect card explains agent permissions and never asks for keys', () => {
  const card = read('portfolio', 'WalletConnectCard.jsx');
  assert.match(dash, /<WalletConnectCard onSession=\{setSession\} network=\{session\?\.network\} \/>/);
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

test('manual trading: order book + order ticket share one coin and one market feed', () => {
  const panel = read('portfolio', 'OrderPanel.jsx');
  const orders = read('portfolio', 'OpenOrdersCard.jsx');
  assert.equal(dash.match(/useHlMarket\(/g).length, 1); // the feed is opened once
  assert.match(dash, /useHlMarket\(tradeCoin, network\)/);
  assert.match(dash, /<MarketPanel coin=\{tradeCoin\} network=\{network\} market=\{market\} onPickPrice=\{onPickPrice\} \/>/);
  assert.match(dash, /<OrderPanel coin=\{tradeCoin\} onCoin=\{setTradeCoin\} market=\{market\} trade=\{trade\}/);
  assert.match(dash, /if \(isDemo\) return undefined; \/\/ reads need only the wallet session/);
  assert.match(dash, /canWrite: agentActive, \/\/ same gate as `manage`/);
  assert.match(dash, /Array\.isArray\(res\?\.positions\) \? res\.positions : shownPositions\.current/); // null read-back -> refetch
  assert.match(dash, /placeOrder\(body\)\.then\(after\)/); // positions patched + actionTick
  assert.ok(dash.indexOf('<OpenOrdersCard') > dash.indexOf('<PositionsCard'), 'open orders sit under positions');
  assert.match(panel, /submitLabel\(side, /); // side, size and coin on the button
  assert.match(panel, /disabled=\{reduceOnly\}/); // no TP/SL on reduce-only
  assert.match(panel, /e\.key === 'Escape'/);
  assert.match(panel, /marginHint\(info\)/);
  assert.match(orders, /else load\(\)/); // null orders after a write -> refetch
  assert.match(orders, /No open orders/);
  assert.match(panel, /A manual order changes the same net position/);
  assert.match(panel, /message\.warning/);
  assert.match(panel, /Liq\. price \(est\.\)/);
  assert.match(panel, /setType\('limit'\)/); // order book click -> limit at that price
  assert.match(panel, /<fieldset disabled=\{!enabled\}/);
  assert.match(orders, /Take-profit and stop-loss orders stay in place/);
  assert.match(orders, /window\.confirm/);
  assert.match(orders, /REFRESH_MS = 10_000/);
  const api = read('..', 'utils', 'walletApi.js');
  for (const fn of ['getTradeInfo', 'setLeverage', 'placeOrder', 'getOpenOrders', 'cancelOrder', 'cancelAllOrders']) assert.match(api, new RegExp(`export const ${fn} =`), fn);
  assert.match(api, /\/orders\/cancel-all/);
});
