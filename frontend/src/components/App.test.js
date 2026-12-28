import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const source = fs.readFileSync(path.join(here, '..', 'App.jsx'), 'utf8');
const authSource = fs.readFileSync(path.join(here, '..', 'context', 'AuthContext.jsx'), 'utf8');
const strategyDetailSource = fs.readFileSync(path.join(here, 'StrategyDetail.jsx'), 'utf8');
const tradingChartSource = fs.readFileSync(path.join(here, 'TradingChart.jsx'), 'utf8');
const catalogUtilsSource = fs.readFileSync(path.join(here, '..', 'utils', 'catalogUtils.js'), 'utf8');

test('terminal defaults to Novera on the chart when no strategy is in the URL', () => {
  assert.match(source, /return 'pippo-30m-new-gen';/);
  assert.match(source, /useState\(\(\) => findAlgo\(START_LINK\.strategy\)\?\.timeframe\?\.toLowerCase\(\) \|\| '30m'\);/);
});

test('live refresh callbacks bind requests to the current auth boundary', () => {
  assert.match(source, /const requestAuthBoundary = authBoundaryRef\.current;/);
  assert.doesNotMatch(source, /const requestAuthBoundary = authBoundaryKey;/);
});

test('auth boundary changes drop the previous identity algo activity', () => {
  assert.match(source, /signalFeedRequestRef\.current \+= 1;\n\s*knownSignalKeysRef\.current = null;\n\s*setSignalFeed\(EMPTY_SIGNAL_FEED\);\n\s*setLiveSignalEvents\(\[\]\);/);
  // Only read/clear timestamps are persisted, never notification contents.
  assert.doesNotMatch(source, /localStorage\.setItem\([^)]*JSON\.stringify/);
});

test('authoritative live refresh reconciles floor and a downgrade empties algo activity', () => {
  assert.match(source, /fetch\(`\$\{API_BASE\}\/api\/floor`, \{ headers: authHeaders \}\)/);
  assert.match(source, /response\.status === 401 \|\| response\.status === 403\) \{\n\s*setSignalFeed\(EMPTY_SIGNAL_FEED\);\n\s*setLiveSignalEvents\(\[\]\);/);
});

test('simulation failures do not fabricate proprietary execution signals', () => {
  assert.doesNotMatch(source, /Local simulation fallback/);
  assert.doesNotMatch(source, /stop_loss: Math\.round\(ticker\.price \* \(isLong \? 0\.92 : 1\.05\)\)/);
  assert.doesNotMatch(source, /take_profit: Math\.round\(ticker\.price \* \(isLong \? 1\.75 : 0\.88\)\)/);
});

test('terminal sign-in is the wallet session (no external identity provider)', () => {
  assert.doesNotMatch(authSource, /supabase/i);
  assert.match(authSource, /walletMe\(/);
  assert.match(authSource, /signInWithWallet\(provider, linkEmail\)/);
  assert.match(authSource, /isAuthenticated: Boolean\(user\)/);
  // switching wallet accounts ends the session
  assert.match(authSource, /'accountsChanged'/);
  assert.match(authSource, /current && current !== signedIn\) logout\(\)/);
  // no bearer token is kept in JS; the session is an httpOnly cookie
  assert.match(authSource, /session: null/);
});

test('free trade logs retain safe rows while protecting execution prices', () => {
  assert.match(strategyDetailSource, /Trade Logs \(\$\{trades\.length\}\)/);
  assert.match(strategyDetailSource, /Protected execution price/);
  assert.match(strategyDetailSource, /filteredTrades\.map\(\(t\) =>/);
});

test('client downgrade redaction never preserves entry or exit prices', () => {
  assert.doesNotMatch(catalogUtilsSource, /'entry_price',\n\s*'exit_price'/);
  assert.doesNotMatch(catalogUtilsSource, /PUBLIC_TRADE_KEYS = new Set\(\[([\s\S]*?)entry_price/);
});

test('free charts do not build a signal inspector from redacted trades', () => {
  assert.match(tradingChartSource, /activeStrategy\?\.entitlements\?\.execution_parameters === true/);
  assert.match(tradingChartSource, /const tradesList = canRenderExecutionTelemetry/);
});
