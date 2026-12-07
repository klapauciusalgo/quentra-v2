// Order panel helpers (pure, unit-tested). Mirrors the server rules of
// POST /api/wallet/orders so the form can explain a problem before sending.
import { MIN_ORDER_USD, validateLevel, parsePrice } from './positions.js';

export const TRADE_COINS = ['BTC', 'ETH'];
export const SIZE_PCTS = [25, 50, 75, 100];

/** Round a coin amount down to the coin's size decimals (never more than asked). */
export function roundSize(size, szDecimals = 4) {
  if (!Number.isFinite(size) || size <= 0) return 0;
  const f = 10 ** szDecimals;
  return Math.floor(size * f + 1e-9) / f;
}

/** Hyperliquid price: 5 significant figures and at most 6 - szDecimals decimals. */
export function roundPx(px, szDecimals = 4) {
  if (!Number.isFinite(px) || px <= 0) return null;
  const sig = Number(px.toPrecision(5));
  const d = Math.max(0, 6 - szDecimals);
  return Number(sig.toFixed(d));
}

/** USD notional -> coin size at `price`, rounded to the size decimals. */
export function usdToSize(usd, price, szDecimals) {
  if (!Number.isFinite(usd) || !price) return 0;
  return roundSize(usd / price, szDecimals);
}

export const sizeToUsd = (size, price) => (Number.isFinite(size) && price ? size * price : 0);

/** Free collateral for a new order on `side` (per-side value when the server gives one). */
export function availableUsd(info, side) {
  const bySide = side ? info?.available_usd_by_side?.[side] : undefined;
  return Math.max(0, Number(bySide ?? info?.available_usd) || 0);
}

/** Notional the account can open: free collateral × leverage. */
export const buyingPower = (info, side) => availableUsd(info, side) * (Number(info?.leverage) || 1);

/** Coin size for `pct` % of the buying power at `price`. */
export function sizeFromPct(info, price, pct, side) {
  return usdToSize((buyingPower(info, side) * pct) / 100, price, info?.sz_decimals);
}

/** Price the order is expected to execute at: the mark for market, the limit price for limit. */
export function refPrice(type, limitPx, mark) {
  if (type === 'limit') return limitPx != null && Number.isFinite(limitPx) ? limitPx : null;
  return Number.isFinite(mark) && mark > 0 ? mark : null;
}

/**
 * Parse the size field. unit 'usd' takes a notional, 'coin' a coin amount.
 * Returns { size, usd } (size rounded to sz decimals), null when empty, NaN size when invalid.
 */
export function parseSize(raw, unit, price, szDecimals) {
  const s = String(raw ?? '').replace(/[$,\s]/g, '');
  if (!s) return null;
  const v = Number(s);
  if (!Number.isFinite(v) || v <= 0) return { size: NaN, usd: NaN };
  if (unit === 'usd') {
    const size = usdToSize(v, price, szDecimals);
    return { size, usd: price ? size * price : v };
  }
  const size = roundSize(v, szDecimals);
  return { size, usd: sizeToUsd(size, price) };
}

/** Text for the size field when switching units or picking a % of buying power. */
export function sizeText(size, unit, price, szDecimals = 4) {
  if (!size || !Number.isFinite(size)) return '';
  if (unit === 'usd') return price ? String(Math.floor(size * price * 100) / 100) : '';
  return String(Number(size.toFixed(szDecimals)));
}

const sideTag = (side) => (side === 'short' ? 'SHORT' : 'LONG');

/**
 * Field errors for an order draft ({} when it can be sent).
 * draft: { side:'long'|'short', type:'market'|'limit', size, limitPx, reduceOnly, sl, tp }
 *   (size in coin units, prices as numbers, null when empty, NaN when invalid)
 * info: trade-info; mark: live price.
 */
export function validateOrder(draft, info, mark) {
  const errors = {};
  const { side, type, size, limitPx, reduceOnly } = draft;
  const minUsd = Number(info?.min_order_usd) || MIN_ORDER_USD;

  if (type === 'limit') {
    if (limitPx == null) errors.price = 'Enter a limit price';
    else if (Number.isNaN(limitPx)) errors.price = 'Enter a valid price';
  }
  const px = refPrice(type, limitPx, mark);

  if (size == null) errors.size = 'Enter a size';
  else if (Number.isNaN(size) || size <= 0) errors.size = 'Enter a valid size';
  else if (px) {
    const notional = size * px;
    if (notional < minUsd) errors.size = `Minimum order is $${minUsd} (Hyperliquid)`;
    else if (reduceOnly) {
      const pos = info?.position;
      const opposite = side === 'long' ? 'short' : 'long';
      if (!pos || String(pos.side).toLowerCase() !== opposite) errors.size = `Reduce-only needs an open ${opposite} position`;
      else if (size > Math.abs(Number(pos.size)) + 1e-12) errors.size = `Reduce-only is larger than your position (${Math.abs(Number(pos.size))} ${info.coin})`;
    } else if (info && notional > buyingPower(info, side) * 1.0001) {
      errors.size = `Not enough buying power (max $${Math.floor(buyingPower(info, side)).toLocaleString('en-US')} at ${info.leverage}×)`;
    }
  }

  if (px) {
    const where = type === 'limit' ? 'the limit price' : 'the current price';
    for (const kind of ['sl', 'tp']) {
      const err = validateLevel(kind, draft[kind] ?? null, { side: sideTag(side), mark: px });
      if (err) errors[kind] = err.replace('the current price', where);
    }
  }
  return errors;
}

/**
 * Rough cross-margin liquidation price: the whole free collateral backs the new
 * position, liquidation when equity falls to the maintenance margin
 * (half the initial margin at max leverage). Ignores other positions: "est." only.
 */
export function estLiquidation({ side, size, price, availableUsd, maxLeverage }) {
  if (!size || !price || !Number.isFinite(size) || !Number.isFinite(price)) return null;
  const maint = (size * price) / (2 * (Number(maxLeverage) || 50));
  const budget = (Number(availableUsd) || 0) - maint;
  const px = side === 'short' ? price + budget / size : price - budget / size;
  return px > 0 ? px : null;
}

/** Preview rows for a valid-looking draft (null without a size and price). */
export function orderPreview(draft, info, mark) {
  const px = refPrice(draft.type, draft.limitPx, mark);
  const size = draft.size;
  if (!px || !size || !Number.isFinite(size)) return null;
  const notional = size * px;
  const lev = Number(info?.leverage) || 1;
  const dir = draft.side === 'short' ? -1 : 1;
  const pnlAt = (lvl) => (lvl != null && Number.isFinite(lvl) ? (lvl - px) * size * dir : null);
  return {
    price: px,
    notional,
    margin: draft.reduceOnly ? 0 : notional / lev,
    liq: draft.reduceOnly ? null : estLiquidation({ side: draft.side, size, price: px, availableUsd: availableUsd(info, draft.side), maxLeverage: info?.max_leverage }),
    tpPnl: pnlAt(draft.tp),
    slPnl: pnlAt(draft.sl),
  };
}

/** POST /api/wallet/orders body. */
export function orderBody(coin, draft, szDecimals) {
  const body = { coin, side: draft.side, type: draft.type, size: roundSize(draft.size, szDecimals) };
  if (draft.type === 'limit') {
    body.limit_px = roundPx(draft.limitPx, szDecimals);
    body.tif = draft.tif === 'Alo' ? 'Alo' : 'Gtc';
  }
  if (draft.reduceOnly) body.reduce_only = true;
  if (draft.sl != null && Number.isFinite(draft.sl)) body.sl_px = roundPx(draft.sl, szDecimals);
  if (draft.tp != null && Number.isFinite(draft.tp)) body.tp_px = roundPx(draft.tp, szDecimals);
  return body;
}

/** "Cross" / "Isolated" from trade-info. */
export const marginModeLabel = (info) => (String(info?.margin_mode || 'cross').toLowerCase() === 'isolated' ? 'Isolated' : 'Cross');

/** Hint when a flat coin is still isolated: the server switches it to cross on the next order. */
export function marginHint(info) {
  if (!info || marginModeLabel(info) === 'Cross') return null;
  return info.position ? 'This position uses isolated margin' : 'Switches to Cross on your next order';
}

/** Submit button text: side, size and coin. */
export function submitLabel(side, size, coin, fmt = String) {
  const verb = side === 'short' ? 'Sell / Short' : 'Buy / Long';
  return size > 0 && Number.isFinite(size) ? `${verb} ${fmt(size)} ${coin}` : `${verb} ${coin}`;
}

/** User-facing text for a failed write (status from walletApi errors). */
export function tradeErrorText(err) {
  const msg = err?.message || 'Request failed';
  if (err?.status === 401) return 'Your wallet session expired. Sign in again to trade.';
  if (err?.status === 409) return 'Approve the trading agent first (Wallet card above).';
  if (err?.status === 403) {
    return /cross-origin/i.test(msg) ? msg
      : `${msg.replace(/\.$/, '')}. Enable trading in Live automation first, then try again.`;
  }
  return msg;
}

/** Form field a server error belongs to, so it can be shown inline. */
export function errorField(msg) {
  const m = String(msg || '');
  if (/^stop-loss/i.test(m)) return 'sl';
  if (/^take-profit/i.test(m)) return 'tp';
  if (/post-only|\bALO\b|limit price|time in force/i.test(m)) return 'price';
  if (/size|minimum|reduce-only|order value|buying power|margin/i.test(m) && !/TP\/SL/.test(m)) return 'size';
  return 'submit';
}

/** Display type of an open order. */
export const orderKindLabel = (kind) => ({ limit: 'Limit', sl: 'Stop-loss', tp: 'Take-profit' }[kind] || kind);

export { parsePrice };
