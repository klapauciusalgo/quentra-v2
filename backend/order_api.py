"""Manual trading from the Portfolio page: order form (long/short, market/limit),
cross leverage, open orders list and cancels. BTC and ETH perps only.

Orders are signed by the wallet's trade-only agent, like the Positions panel.
Rules:
* Market = IOC limit priced at the wallet's max slippage (default 1 %) beyond
  the mid, so a fill is never worse than that cap; the unfilled rest is cancelled.
* Limit = GTC or ALO (post-only). Sizes are rounded down to the coin's lot size,
  prices to Hyperliquid's 5 significant figures / (6 - szDecimals) decimals.
* Notional (size x limit price, or x mid for market) must be at least $10. A
  reduce-only order is clamped to the position and may be smaller when it
  closes the whole position.
* TP/SL in the order ticket are entry-attached (grouping normalTpsl): reduce-only
  trigger-market orders sized like the entry. Hyperliquid activates them when
  the entry fills (also for the IOC market entry), removes them when a resting
  entry is cancelled and cancels them when the position is flat. Verified on
  testnet. They must sit on the right side of the entry (limit price, or mid
  for market).
* Margin mode is cross. Leverage changes use updateLeverage with isCross; an
  order on a flat coin whose leverage is still isolated switches it to cross at
  the same leverage first.
* Manual orders on a coin an algo holds are allowed (Hyperliquid nets per coin)
  and come back with a warning naming the algo.
* "Cancel all" cancels limit orders only. TP/SL triggers stay (children of a
  cancelled resting entry go with it, as Hyperliquid ties them to the entry).
* After an action the fresh orders/positions are read back best-effort (one
  retry); if Hyperliquid does not answer they come back as null with a note in
  `warning`, so a flaky read never reports a placed order as failed.
* Every action holds the executor lock, so it never interleaves with a signal,
  the reconcile loop, the kill switch or the Positions panel.
"""
from __future__ import annotations

import asyncio
import math
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

import execution_api
import position_api
import wallet_api
from execution_store import ExecutionStore
from executor import COINS, MIN_ORDER_USD, Executor
from hl_exchange import ExchangeError, HyperliquidExchange, round_price, round_size
from position_api import PositionManager, _fmt, _trading_context

router = APIRouter(prefix="/api/wallet", tags=["orders"])

TRADE_COINS = tuple(COINS.values())  # ("BTC", "ETH")
TIFS = {"gtc": "Gtc", "alo": "Alo"}


class OrderError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def _f(v, default: float = 0.0) -> float:
    try:
        n = float(v)
    except (TypeError, ValueError, OverflowError):
        return default
    return n if math.isfinite(n) else default  # JSON may carry NaN/Infinity


def check_coin(raw) -> str:
    coin = str(raw or "").strip().upper()
    if coin not in TRADE_COINS:
        raise OrderError(422, f"Only {' and '.join(TRADE_COINS)} can be traded here")
    return coin


def format_orders(raw: list) -> list[dict]:
    """frontendOpenOrders -> the order list the UI shows (BTC/ETH only, newest first)."""
    out = []
    for o in raw or []:
        if o.get("coin") not in TRADE_COINS:
            continue
        trig = bool(o.get("isTrigger"))
        kind = "limit" if not trig else ("sl" if str(o.get("orderType") or "").startswith("Stop") else "tp")
        out.append({
            "oid": int(o["oid"]),
            "coin": o["coin"],
            "side": "long" if o.get("side") == "B" else "short",
            "kind": kind,
            "limit_px": _f(o.get("limitPx")),
            "trigger_px": _f(o.get("triggerPx")) if trig else None,
            "size": _f(o.get("sz")),
            "orig_size": _f(o.get("origSz"), _f(o.get("sz"))),
            "reduce_only": bool(o.get("reduceOnly")),
            "tif": o.get("tif"),
            "position_level": bool(o.get("isPositionTpsl")),
            "timestamp": int(o.get("timestamp") or 0),
        })
    out.sort(key=lambda o: (o["timestamp"], o["oid"]), reverse=True)
    return out


class OrderManager:
    def __init__(self, store: ExecutionStore, exe: Executor):
        self.store = store
        self.exe = exe
        self.positions_view = PositionManager(store, exe)

    def ex(self, net: str) -> HyperliquidExchange:
        return self.exe.exchange(net)

    # ------------------------------------------------------------ reads
    def algo_holding(self, addr: str, net: str, coin: str) -> Optional[dict]:
        pos = next((p for p in self.store.open_positions(addr, net) if p["coin"] == coin), None)
        if not pos:
            return None
        try:
            names = {(a["strategy_id"], a["coin"]): a["name"] for a in execution_api.algo_catalog()}
        except Exception:  # engine not loaded (tests, startup)
            names = {}
        return {"name": names.get((pos["strategy_id"], coin), pos["strategy_id"]), "side": pos["side"],
                "strategy_id": pos["strategy_id"]}

    async def trade_info(self, addr: str, net: str, coin: str) -> dict:
        ex = self.ex(net)
        a = await ex.asset(coin)
        aad = await ex.active_asset_data(addr, coin) or {}
        state = await ex.info({"type": "clearinghouseState", "user": addr})
        row = next(((r.get("position") or {}) for r in (state or {}).get("assetPositions", [])
                    if (r.get("position") or {}).get("coin") == coin), {})
        szi = _f(row.get("szi"))
        lev = aad.get("leverage") or (row.get("leverage") or {})
        mark = _f(aad.get("markPx")) or await ex.mid(coin)
        avail = aad.get("availableToTrade") or []
        withdrawable = _f((state or {}).get("withdrawable"))
        by_side = {"long": _f(avail[0]) if len(avail) > 0 else withdrawable,
                   "short": _f(avail[1]) if len(avail) > 1 else withdrawable}
        algo = self.algo_holding(addr, net, coin)
        return {
            "coin": coin,
            "margin_mode": lev.get("type") or "cross",
            "leverage": int(_f(lev.get("value"), 1)) or 1,
            "max_leverage": int(a["maxLeverage"]),
            "sz_decimals": int(a["szDecimals"]),
            "mark": mark,
            "available_usd": by_side["long"],
            "available_usd_by_side": by_side,
            "min_order_usd": MIN_ORDER_USD,
            "position": ({"side": "LONG" if szi > 0 else "SHORT", "size": abs(szi), "entry": _f(row.get("entryPx"))}
                         if szi else None),
            "algo": {"name": algo["name"], "side": algo["side"]} if algo else None,
        }

    async def orders(self, addr: str, net: str) -> list[dict]:
        return format_orders(await self.ex(net).open_orders(addr))

    async def positions(self, addr: str, net: str) -> list[dict]:
        return await self.positions_view.positions(addr, net)

    # ---------------------------------------------------------- leverage
    async def set_leverage(self, addr: str, net: str, key: str, coin: str, leverage) -> None:
        ex = self.ex(net)
        a = await ex.asset(coin)
        raw = _f(leverage, -1)
        if not 1 <= raw <= int(a["maxLeverage"]) or raw != int(raw):
            raise OrderError(422, f"Leverage for {coin} must be a whole number from 1 to {int(a['maxLeverage'])}")
        lev = int(raw)
        await ex.update_leverage(key, coin, lev, is_cross=True)
        self.store.log(addr, net, "manual", f"{coin} leverage set to {lev}x cross (from the order form)", coin=coin)

    # ------------------------------------------------------------ orders
    async def place(self, addr: str, net: str, key: str, body: dict) -> dict:
        coin = check_coin(body.get("coin"))
        side = str(body.get("side") or "").lower()
        if side not in ("long", "short"):
            raise OrderError(422, "Side must be long or short")
        otype = str(body.get("type") or "").lower()
        if otype not in ("market", "limit"):
            raise OrderError(422, "Order type must be market or limit")
        size = _f(body.get("size"), -1)
        if not size > 0:
            raise OrderError(422, "Size must be greater than zero")
        reduce_only = bool(body.get("reduce_only"))
        sl_px, tp_px = body.get("sl_px"), body.get("tp_px")
        for name, v in (("Stop-loss", sl_px), ("Take-profit", tp_px)):
            if v is not None and not _f(v) > 0:
                raise OrderError(422, f"{name} price must be greater than zero")
        sl_px = _f(sl_px) if sl_px is not None else None
        tp_px = _f(tp_px) if tp_px is not None else None
        if reduce_only and (sl_px or tp_px):
            raise OrderError(422, "TP/SL cannot be attached to a reduce-only order")
        if otype == "limit":
            tif = TIFS.get(str(body.get("tif") or "Gtc").lower())
            if not tif:
                raise OrderError(422, "Time in force must be Gtc or Alo")
            if body.get("limit_px") is None or not _f(body.get("limit_px")) > 0:
                raise OrderError(422, "A limit order needs a limit price")
        else:
            tif = "Ioc"

        ex = self.ex(net)
        a = await ex.asset(coin)
        dec = int(a["szDecimals"])
        is_buy = side == "long"
        mid = await ex.mid(coin)
        slip = int(self.store.settings(addr, net)["max_slippage_bps"]) / 10_000 or 0.01
        if otype == "limit":
            px = round_price(_f(body["limit_px"]), dec)
            ref = px
        else:
            px = round_price(mid * (1 + slip if is_buy else 1 - slip), dec, is_buy)
            ref = mid

        szi = await ex.position(addr, coin)
        sz = round_size(size, dec)
        closes_all = False
        if reduce_only:
            if szi == 0 or (szi > 0) == is_buy:
                held = "no" if szi == 0 else ("a long" if szi > 0 else "a short")
                raise OrderError(422, f"Reduce-only {side} needs an open {'short' if is_buy else 'long'} {coin} position to reduce; you have {held} position")
            if sz >= abs(szi):
                sz, closes_all = round_size(abs(szi), dec), True
        if sz <= 0:
            raise OrderError(422, f"Size rounds to zero ({coin} trades in steps of {10 ** -dec:g})")
        notional = sz * ref
        if notional < MIN_ORDER_USD and not closes_all:
            raise OrderError(422, f"Order value {_fmt(notional)} is below Hyperliquid's ${MIN_ORDER_USD:,.0f} minimum")
        where = "limit price" if otype == "limit" else "current price"
        for kind, lvl in (("sl", sl_px), ("tp", tp_px)):
            if lvl is None:
                continue
            below = (kind == "sl") == is_buy  # long SL / short TP sit below the entry
            label = "Stop-loss" if kind == "sl" else "Take-profit"
            if below and lvl >= ref:
                raise OrderError(422, f"{label} for a {side} must be below the {where} ({_fmt(ref)})")
            if not below and lvl <= ref:
                raise OrderError(422, f"{label} for a {side} must be above the {where} ({_fmt(ref)})")

        if szi == 0 and not reduce_only:  # cross only: switch a flat coin still set to isolated
            lev = (await ex.active_asset_data(addr, coin) or {}).get("leverage") or {}
            if lev.get("type") and lev.get("type") != "cross":
                await ex.update_leverage(key, coin, int(_f(lev.get("value"), 1)) or 1, is_cross=True)

        try:
            fill = await ex.place_order(key, coin, is_buy, sz, px, tif=tif, reduce_only=reduce_only, sl_px=sl_px, tp_px=tp_px)
        except ExchangeError as exc:
            msg = str(exc)
            if otype == "market" and "could not immediately match" in msg.lower():
                raise OrderError(502, f"Market order not filled within {slip:.2%} of {_fmt(mid)}; nothing was traded")
            if "post only" in msg.lower():
                raise OrderError(422, "Post-only (ALO) order would have filled immediately; move the price away from the market")
            raise
        if otype == "market" and fill["filled"] <= 0:
            raise OrderError(502, f"Market order not filled within {slip:.2%} of {_fmt(mid)}; nothing was traded")

        status = "filled" if fill["filled"] > 0 else "resting"
        result = {"status": status, "oid": fill.get("oid"), "avg_px": fill.get("avg_px"),
                  "filled_size": fill["filled"] if fill["filled"] > 0 else None}

        algo = self.algo_holding(addr, net, coin)
        warnings = []
        if algo:
            warnings.append(f"{algo['name']} ({algo['side']}) algo is managing {coin}. This manual order changes the same net position.")
        if fill.get("tpsl_error"):
            warnings.append(f"The order was placed but Hyperliquid rejected its TP/SL: {fill['tpsl_error']}")

        what = f"{otype} {'reduce-only ' if reduce_only else ''}{side} {sz} {coin}"
        what += f" filled {fill['filled']} @ {_fmt(fill['avg_px'])}" if status == "filled" else f" resting @ {_fmt(px)} ({tif})"
        extras = [f"SL {_fmt(sl_px)}" if sl_px else "", f"TP {_fmt(tp_px)}" if tp_px else ""]
        extras = ", ".join(e for e in extras if e)
        self.store.log(addr, net, "manual", f"Manual {what}" + (f" with {extras}" if extras else "") + " (from the order form)",
                       strategy_id=algo["strategy_id"] if algo else None, coin=coin,
                       data={"oid": result["oid"], "limit_px": px, "tif": tif, "mid": mid})
        return {"result": result, "warning": " ".join(warnings) or None}

    async def cancel(self, addr: str, net: str, key: str, coin: str, oid: int) -> None:
        ex = self.ex(net)
        if not any(o["oid"] == oid and o["coin"] == coin for o in await self.orders(addr, net)):
            raise OrderError(404, f"No open {coin} order {oid} (already filled or cancelled)")
        try:
            await ex.cancel(key, coin, oid)
        except ExchangeError as exc:
            if "already canceled" in str(exc).lower() or "never placed" in str(exc).lower():
                raise OrderError(404, f"No open {coin} order {oid} (already filled or cancelled)")
            raise
        self.store.log(addr, net, "manual", f"Cancelled {coin} order {oid} (from the order form)", coin=coin)

    async def cancel_all(self, addr: str, net: str, key: str, coin: Optional[str]) -> int:
        ex = self.ex(net)
        targets = [o for o in await self.orders(addr, net) if o["kind"] == "limit" and (coin is None or o["coin"] == coin)]
        done = 0
        for o in targets:
            try:
                await ex.cancel(key, o["coin"], o["oid"])
                done += 1
            except ExchangeError:
                pass  # filled or cancelled meanwhile
        if targets:
            self.store.log(addr, net, "manual", f"Cancelled {done} {coin or 'BTC/ETH'} limit order(s) (from the order form)", coin=coin)
        return done


# ----------------------------------------------------------------- HTTP
_manager: Optional[OrderManager] = None


def manager() -> OrderManager:
    global _manager
    if _manager is None:
        _manager = OrderManager(execution_api.exec_store(), execution_api.executor())
    return _manager


def configure(m: Optional[OrderManager] = None) -> None:
    """Test hook."""
    global _manager
    _manager = m


# Loose models: the manager validates every field and answers with one English sentence.
class LeverageIn(BaseModel):
    coin: Any = None
    leverage: Any = None


class OrderIn(BaseModel):
    coin: Any = None
    side: Any = None
    type: Any = None
    size: Any = None
    limit_px: Any = None
    tif: Any = None
    reduce_only: bool = False
    sl_px: Any = None
    tp_px: Any = None


class CancelAllIn(BaseModel):
    coin: Any = None


def _read_context(request: Request) -> tuple[str, str]:
    """Reads need a wallet session only (no agent), so the form can render before approval."""
    address = wallet_api.require_session(request)
    return address, wallet_api.network_for(address)


async def _run(fn):
    try:
        return await fn()
    except OrderError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail)
    except position_api.PositionError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail)
    except ExchangeError as exc:
        raise HTTPException(status_code=502, detail=f"Hyperliquid rejected the order: {exc}")


async def _refresh(fn, retries: int = 1):
    """Read-back after an action that already happened: retry once, then give up quietly
    (None) so a flaky Hyperliquid read never reports a placed order as failed."""
    for attempt in range(retries + 1):
        try:
            return await fn()
        except ExchangeError:
            if attempt == retries:
                return None
            await asyncio.sleep(0.5)


REFRESH_FAILED = "Refreshing orders/positions from Hyperliquid failed; reload to see the latest state."


def _coin(raw) -> str:
    try:
        return check_coin(raw)
    except OrderError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail)


@router.get("/trade-info")
async def trade_info(request: Request, coin: str = "BTC"):
    address, net = _read_context(request)
    c = _coin(coin)
    return await _run(lambda: manager().trade_info(address, net, c))


@router.post("/leverage")
async def set_leverage(body: LeverageIn, request: Request):
    address, net, key = _trading_context(request)
    c = _coin(body.coin)
    m = manager()
    async with m.exe.lock:
        await _run(lambda: m.set_leverage(address, net, key, c, body.leverage))
    info = await _refresh(lambda: m.trade_info(address, net, c))
    if info is None:
        raise HTTPException(status_code=502, detail=f"Leverage set, but reading {c} back from Hyperliquid failed; reload")
    return info


@router.get("/orders")
async def list_orders(request: Request):
    address, net = _read_context(request)
    return {"orders": await _run(lambda: manager().orders(address, net))}


@router.post("/orders/cancel-all")
async def cancel_all(body: CancelAllIn, request: Request):
    address, net, key = _trading_context(request)
    c = _coin(body.coin) if body.coin else None
    m = manager()
    async with m.exe.lock:
        n = await _run(lambda: m.cancel_all(address, net, key, c))
    return {"cancelled": n, "orders": await _refresh(lambda: m.orders(address, net))}


@router.post("/orders")
async def place_order(body: OrderIn, request: Request):
    address, net, key = _trading_context(request)
    m = manager()
    async with m.exe.lock:
        out = await _run(lambda: m.place(address, net, key, body.model_dump()))
    out["orders"] = await _refresh(lambda: m.orders(address, net))
    out["positions"] = await _refresh(lambda: m.positions(address, net))
    if out["orders"] is None or out["positions"] is None:
        out["warning"] = " ".join(w for w in (out["warning"], REFRESH_FAILED) if w)
    return out


@router.delete("/orders/{coin}/{oid}")
async def cancel_order(coin: str, oid: int, request: Request):
    address, net, key = _trading_context(request)
    c = _coin(coin)
    m = manager()
    async with m.exe.lock:
        await _run(lambda: m.cancel(address, net, key, c, oid))
    return {"orders": await _refresh(lambda: m.orders(address, net))}
