import test from 'node:test';
import assert from 'node:assert/strict';
import {
  roundSize, roundPx, usdToSize, sizeToUsd, buyingPower, sizeFromPct, refPrice, parseSize, sizeText,
  validateOrder, estLiquidation, orderPreview, orderBody, orderKindLabel,
  marginModeLabel, marginHint, submitLabel, tradeErrorText, errorField,
} from './orders.js';

const info = { coin: 'ETH', margin_mode: 'cross', leverage: 5, max_leverage: 25, sz_decimals: 4, mark: 2_000, available_usd: 200, min_order_usd: 10, position: null, algo: null };
const draft = (o = {}) => ({ side: 'long', type: 'market', size: 0.1, limitPx: null, reduceOnly: false, sl: null, tp: null, ...o });

test('size rounding and USD <-> coin conversion', () => {
  assert.equal(roundSize(0.123456, 4), 0.1234); // floors
  assert.equal(roundSize(0.3, 1), 0.3); // no float drift
  assert.equal(roundSize(-1, 4), 0);
  assert.equal(usdToSize(100, 2_000, 4), 0.05);
  assert.equal(usdToSize(15, 97_000, 5), 0.00015);
  assert.equal(sizeToUsd(0.05, 2_000), 100);
  assert.equal(roundPx(97_123.456, 5), 97_123);
  assert.equal(roundPx(2_012.345, 4), 2_012.3);
  assert.equal(roundPx(0, 4), null);
});

test('buying power and % sizing', () => {
  assert.equal(buyingPower(info), 1_000);
  assert.equal(sizeFromPct(info, 2_000, 50), 0.25);
  assert.equal(sizeFromPct(info, 2_000, 100), 0.5);
  assert.equal(buyingPower(null), 0);
});

test('size field parsing in both units', () => {
  assert.equal(parseSize('', 'usd', 2_000, 4), null);
  assert.deepEqual(parseSize('$100', 'usd', 2_000, 4), { size: 0.05, usd: 100 });
  assert.deepEqual(parseSize('0.05', 'coin', 2_000, 4), { size: 0.05, usd: 100 });
  assert.ok(Number.isNaN(parseSize('abc', 'coin', 2_000, 4).size));
  assert.equal(sizeText(0.05, 'usd', 2_000), '100');
  assert.equal(sizeText(0.05, 'coin', 2_000, 4), '0.05');
  assert.equal(sizeText(0, 'coin', 2_000), '');
});

test('reference price: mark for market, limit price for limit', () => {
  assert.equal(refPrice('market', 1_900, 2_000), 2_000);
  assert.equal(refPrice('limit', 1_900, 2_000), 1_900);
  assert.equal(refPrice('limit', null, 2_000), null);
});

test('validation: minimum, limit price, buying power, reduce-only', () => {
  assert.deepEqual(validateOrder(draft(), info, 2_000), {});
  assert.match(validateOrder(draft({ size: 0.004 }), info, 2_000).size, /Minimum order is \$10/);
  assert.match(validateOrder(draft({ size: null }), info, 2_000).size, /Enter a size/);
  assert.match(validateOrder(draft({ type: 'limit' }), info, 2_000).price, /Enter a limit price/);
  assert.match(validateOrder(draft({ type: 'limit', limitPx: NaN }), info, 2_000).price, /valid price/);
  assert.match(validateOrder(draft({ size: 0.6 }), info, 2_000).size, /Not enough buying power \(max \$1,000 at 5×\)/);
  // a limit below the mark is checked at the limit price
  assert.deepEqual(validateOrder(draft({ type: 'limit', limitPx: 1_000, size: 0.9 }), info, 2_000), {});
  assert.match(validateOrder(draft({ reduceOnly: true }), info, 2_000).size, /needs an open short position/);
  const withLong = { ...info, position: { side: 'long', size: 0.2, entry: 1_900 } };
  assert.deepEqual(validateOrder(draft({ side: 'short', reduceOnly: true, size: 0.2 }), withLong, 2_000), {});
  assert.match(validateOrder(draft({ side: 'short', reduceOnly: true, size: 0.3 }), withLong, 2_000).size, /larger than your position/);
});

test('validation: TP/SL side relative to the entry price', () => {
  assert.match(validateOrder(draft({ sl: 2_100 }), info, 2_000).sl, /Stop-loss must be below the current price/);
  assert.match(validateOrder(draft({ tp: 1_900 }), info, 2_000).tp, /Take-profit must be above the current price/);
  assert.deepEqual(validateOrder(draft({ sl: 1_900, tp: 2_200 }), info, 2_000), {});
  // short: stop above, target below
  assert.match(validateOrder(draft({ side: 'short', sl: 1_900 }), info, 2_000).sl, /above/);
  // limit: relative to the limit price, not the mark
  const lim = validateOrder(draft({ type: 'limit', limitPx: 1_500, size: 0.1, sl: 1_600 }), info, 2_000);
  assert.match(lim.sl, /below the limit price/);
  assert.equal(validateOrder(draft({ type: 'limit', limitPx: 1_500, size: 0.1, sl: 1_400 }), info, 2_000).sl, undefined);
  assert.match(validateOrder(draft({ sl: NaN }), info, 2_000).sl, /valid price/);
});

test('preview: notional, margin, est. liquidation and PnL at TP/SL', () => {
  const p = orderPreview(draft({ size: 0.5, sl: 1_900, tp: 2_200 }), info, 2_000);
  assert.equal(p.notional, 1_000);
  assert.equal(p.margin, 200);
  assert.equal(Math.round(p.tpPnl), 100);
  assert.equal(Math.round(p.slPnl), -50);
  // long: 200 free collateral, maint 1000/50 = 20 -> 180 / 0.5 = 360 below
  assert.equal(Math.round(p.liq), 1_640);
  const s = orderPreview(draft({ side: 'short', size: 0.5, tp: 1_800 }), info, 2_000);
  assert.equal(Math.round(s.liq), 2_360);
  assert.equal(Math.round(s.tpPnl), 100);
  assert.equal(orderPreview(draft({ size: null }), info, 2_000), null);
  assert.equal(estLiquidation({ side: 'long', size: 0.01, price: 2_000, availableUsd: 1_000, maxLeverage: 25 }), null); // cannot be liquidated
  assert.equal(orderPreview(draft({ reduceOnly: true }), info, 2_000).margin, 0);
});

test('request body', () => {
  assert.deepEqual(orderBody('ETH', draft({ size: 0.123456 }), 4), { coin: 'ETH', side: 'long', type: 'market', size: 0.1234 });
  assert.deepEqual(
    orderBody('BTC', draft({ side: 'short', type: 'limit', limitPx: 97_123.4, tif: 'Alo', size: 0.001, reduceOnly: true, sl: 99_000.12, tp: 90_000 }), 5),
    { coin: 'BTC', side: 'short', type: 'limit', size: 0.001, limit_px: 97_123, tif: 'Alo', reduce_only: true, sl_px: 99_000, tp_px: 90_000 },
  );
  assert.equal(orderBody('ETH', draft({ type: 'limit', limitPx: 1_000 }), 4).tif, 'Gtc');
  assert.equal(orderKindLabel('sl'), 'Stop-loss');
});

test('per-side free collateral when the server reports it', () => {
  const sided = { ...info, available_usd_by_side: { long: 200, short: 50 } };
  assert.equal(buyingPower(sided, 'short'), 250);
  assert.equal(buyingPower(sided, 'long'), 1_000);
  assert.match(validateOrder(draft({ side: 'short', size: 0.2 }), sided, 2_000).size, /max \$250/);
});

test('margin mode label and the switch-to-cross hint', () => {
  assert.equal(marginModeLabel({ margin_mode: 'isolated' }), 'Isolated');
  assert.equal(marginModeLabel({ margin_mode: 'cross' }), 'Cross');
  assert.equal(marginHint({ margin_mode: 'isolated', position: null }), 'Switches to Cross on your next order');
  assert.match(marginHint({ margin_mode: 'isolated', position: { side: 'long', size: 1 } }), /isolated/);
  assert.equal(marginHint({ margin_mode: 'cross' }), null);
});

test('submit label states side, size and coin', () => {
  assert.equal(submitLabel('long', 0.012, 'ETH'), 'Buy / Long 0.012 ETH');
  assert.equal(submitLabel('short', null, 'BTC'), 'Sell / Short BTC');
});

test('server errors: friendly text and the field they belong to', () => {
  const e = (status, message) => Object.assign(new Error(message), { status });
  assert.match(tradeErrorText(e(403, 'Trading from Quentra is not enabled on testnet yet')), /Enable trading in Live automation/);
  assert.equal(tradeErrorText(e(403, 'Cross-origin request rejected')), 'Cross-origin request rejected');
  assert.match(tradeErrorText(e(409, 'Approve the trading agent first')), /Approve the trading agent/);
  assert.equal(tradeErrorText(e(422, 'x')), 'x');
  assert.equal(errorField('Post-only (ALO) order would have filled immediately; move the price away from the market'), 'price');
  assert.equal(errorField('Stop-loss for a long must be below the limit price ($1,000)'), 'sl');
  assert.equal(errorField('Take-profit for a long must be above the current price'), 'tp');
  assert.equal(errorField("Order value $5 is below Hyperliquid's $10 minimum"), 'size');
  assert.equal(errorField('TP/SL cannot be attached to a reduce-only order'), 'submit');
  assert.equal(errorField('Hyperliquid rejected the order: boom'), 'submit');
});
