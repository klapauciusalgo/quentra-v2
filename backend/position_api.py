"""Manage open Hyperliquid positions from the Positions panel: set/update/remove
TP and SL, close (part of) a position, close every position.

Works for every perp position on the account, manual or opened by an algo. Orders
are signed by the wallet's trade-only agent. Rules:
* TP/SL are position-level orders (grouping positionTpsl, size 0): Hyperliquid
  sizes them to the whole position, keeps them through partial closes and
  cancels them when the position is flat. The new order is placed before the
  old one is cancelled, so the position is never left unprotected.
* Levels must sit on the right side of the current price (a long's stop below,
  its take-profit above; the reverse for a short).
* A position an algo manages keeps a stop-loss: it can be moved, not removed.
  Its new level is written back so the algo's later stop moves start from it.
* Partial closes must clear Hyperliquid's $10 minimum, and a remainder that
  would fall under it is closed in full.
* Every action holds the executor lock, so it never interleaves with a signal,
  the reconcile loop or the kill switch.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

import execution_api
import wallet_api
from execution_store import ExecutionStore
from executor import MIN_ORDER_USD, ORDER_BUFFER, Executor, execution_enabled
from hl_exchange import ExchangeError, HyperliquidExchange
from portfolio_report import attach_tpsl, positions_from_state, tpsl_orders

router = APIRouter(prefix="/api/wallet/positions", tags=["positions"])

MIN_ORDER = MIN_ORDER_USD * ORDER_BUFFER
CLOSE_SLIPPAGE_MIN = 0.02


class PositionError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def _fmt(px: float) -> str:
    return f"${px:,.2f}" if px >= 1 else f"${px:,.6g}"


class PositionManager:
    def __init__(self, store: ExecutionStore, exe: Executor):
        self.store = store
        self.exe = exe

    def ex(self, net: str) -> HyperliquidExchange:
        return self.exe.exchange(net)

    # ------------------------------------------------------------ helpers
    def _algo_position(self, addr: str, net: str, coin: str, is_long: bool) -> Optional[dict]:
        return next((p for p in self.store.open_positions(addr, net)
                     if p["coin"] == coin and (p["side"] == "LONG") == is_long), None)

    async def _closing_orders(self, ex, addr: str, coin: str, is_long: bool) -> dict:
        side = "A" if is_long else "B"
        book = tpsl_orders(await ex.open_orders(addr)).get(coin, {"sl": [], "tp": []})
        return {k: [o for o in v if o["side"] == side] for k, v in book.items()}

    async def _cancel_quietly(self, ex, key: str, coin: str, oid) -> None:
        try:
            await ex.cancel(key, coin, int(oid))
        except ExchangeError:
            pass  # already triggered or gone with the position

    async def positions(self, addr: str, net: str) -> list[dict]:
        """Fresh (uncached) positions with TP/SL and algo labels."""
        ex = self.ex(net)
        state = await ex.info({"type": "clearinghouseState", "user": addr})
        mids = await ex.info({"type": "allMids"})
        orders = await ex.open_orders(addr)
        return label_algos(attach_tpsl(positions_from_state(state, mids), orders), addr, net, self.store)

    # ------------------------------------------------------------ TP / SL
    async def set_tpsl(self, addr: str, net: str, key: str, coin: str, changes: dict) -> list[str]:
        """changes: {"sl"|"tp": price or None (remove)}; keys left out stay as they are."""
        ex = self.ex(net)
        szi = await ex.position(addr, coin)
        if szi == 0:
            raise PositionError(404, f"No open {coin} position")
        is_long = szi > 0
        mark = await ex.mid(coin)
        side = "long" if is_long else "short"
        for kind, px in changes.items():
            if px is None:
                continue
            below = (kind == "sl") == is_long  # long SL / short TP sit below the price
            if below and px >= mark:
                raise PositionError(422, f"{'Stop-loss' if kind == 'sl' else 'Take-profit'} for a {side} must be below the current price ({_fmt(mark)})")
            if not below and px <= mark:
                raise PositionError(422, f"{'Stop-loss' if kind == 'sl' else 'Take-profit'} for a {side} must be above the current price ({_fmt(mark)})")
        algo_pos = self._algo_position(addr, net, coin, is_long)
        if algo_pos and "sl" in changes and changes["sl"] is None:
            raise PositionError(422, "This position is managed by an algo and always keeps a stop-loss. Move it instead.")

        before = await self._closing_orders(ex, addr, coin, is_long)
        place = {k: v for k, v in changes.items() if v is not None}
        if place:
            await ex.position_tpsl(key, coin, is_long, sl_px=place.get("sl"), tp_px=place.get("tp"))
        for kind in changes:  # replace: old orders go only after the new ones are live
            for o in before[kind]:
                await self._cancel_quietly(ex, key, coin, o["oid"])

        done = []
        for kind, px in changes.items():
            label = "Stop-loss" if kind == "sl" else "Take-profit"
            done.append(f"{label} {'removed' if px is None else 'set at ' + _fmt(px)}")
        if algo_pos and changes.get("sl") is not None:
            after = await self._closing_orders(ex, addr, coin, is_long)
            old = {o["oid"] for o in before["sl"]}
            new = next((o for o in after["sl"] if o["oid"] not in old), None)
            if new:
                self.store.update_position(algo_pos["id"], sl_oid=new["oid"], sl_px=new["px"])
        self.store.log(addr, net, "manual", f"{coin} {side}: " + ", ".join(done) + " (from the Positions panel)",
                       strategy_id=algo_pos["strategy_id"] if algo_pos else None, coin=coin)
        return done

    # ---------------------------------------------------------------- close
    async def close(self, addr: str, net: str, key: str, coin: str, fraction: float = 1.0,
                    reason: str = "Closed from the Positions panel") -> dict:
        ex = self.ex(net)
        szi = await ex.position(addr, coin)
        if szi == 0:
            raise PositionError(404, f"No open {coin} position")
        is_long = szi > 0
        size = abs(szi)
        mid = await ex.mid(coin)
        full = fraction >= 1.0
        qty = size if full else size * fraction
        if not full:
            if qty * mid < MIN_ORDER:
                raise PositionError(422, f"Closing {fraction:.0%} is {_fmt(qty * mid)}, below Hyperliquid's ${MIN_ORDER_USD:,.0f} minimum order")
            if (size - qty) * mid < MIN_ORDER:
                full, qty = True, size  # the remainder could not be closed later
        slip = max(int(self.store.settings(addr, net)["max_slippage_bps"]) / 10_000, CLOSE_SLIPPAGE_MIN)
        fill = await ex.market_order(key, coin, not is_long, qty, reduce_only=True, slippage=slip, mid=mid)
        if fill["filled"] <= 0:
            raise PositionError(502, f"Close order not filled within {slip:.0%} of {_fmt(mid)}; the position is unchanged")
        flat = fill["filled"] >= size - 1e-12
        algo_pos = self._algo_position(addr, net, coin, is_long)
        if flat:
            # position-level TP/SL vanish with the position; sized stops (executor) do not
            for orders in (await self._closing_orders(ex, addr, coin, is_long)).values():
                for o in orders:
                    await self._cancel_quietly(ex, key, coin, o["oid"])
            if algo_pos:
                self.store.close_position(algo_pos["id"], fill["avg_px"])
        elif algo_pos:
            self.store.update_position(algo_pos["id"], size=round(size - fill["filled"], 10))
            pos = self.store.open_position(addr, net, algo_pos["strategy_id"], coin)
            if pos and pos.get("sl_px"):
                await self.exe._replace_stop(net, ex, key, pos, coin, 0.0, "Stop resized", force=True)
        side = "long" if is_long else "short"
        what = "closed" if flat else f"closed {fill['filled']} of {size}"
        self.store.log(addr, net, "manual", f"{reason}: {what} {coin} {side} @ {_fmt(fill['avg_px'])}",
                       strategy_id=algo_pos["strategy_id"] if algo_pos else None, coin=coin)
        return {"coin": coin, "closed": fill["filled"], "avg_px": fill["avg_px"], "flat": flat}

    async def close_all(self, addr: str, net: str, key: str) -> list[dict]:
        state = await self.ex(net).info({"type": "clearinghouseState", "user": addr})
        coins = [r["position"]["coin"] for r in state.get("assetPositions", []) if float(r["position"].get("szi") or 0) != 0]
        out = []
        for coin in coins:
            try:
                r = await self.close(addr, net, key, coin, 1.0, "Close all")
                out.append({"coin": coin, "ok": True, "detail": f"Closed @ {_fmt(r['avg_px'])}"})
            except (PositionError, ExchangeError) as exc:
                out.append({"coin": coin, "ok": False, "detail": getattr(exc, "detail", str(exc))})
        return out


def label_algos(positions: list[dict], addr: str, net: str, store: Optional[ExecutionStore] = None) -> list[dict]:
    """Name the algo that holds each position (None = manual)."""
    store = store or execution_api.exec_store()
    held = {(p["coin"], p["side"]): p["strategy_id"] for p in store.open_positions(addr, net)}
    if not held:
        for p in positions:
            p.setdefault("algo", None)
        return positions
    try:
        names = {(a["strategy_id"], a["coin"]): a["name"] for a in execution_api.algo_catalog()}
    except Exception:  # engine not loaded (tests, startup)
        names = {}
    for p in positions:
        sid = held.get((p["coin"], p["side"]))
        p["algo"] = names.get((sid, p["coin"]), sid) if sid else None
    return positions


def label_daily_orders(daily: dict, addr: str, net: str, store: Optional[ExecutionStore] = None) -> dict:
    """Name the algo behind each order in the daily PnL breakdown (None = placed manually)."""
    store = store or execution_api.exec_store()
    oids = store.algo_order_ids(addr, net)
    history = None
    try:
        names = {a["strategy_id"]: a["name"] for a in execution_api.algo_catalog()}
    except Exception:  # engine not loaded (tests, startup)
        names = {}
    for day in daily.get("days", []):
        for o in day.get("orders", []):
            sid = oids.get(int(o["oid"])) if o.get("oid") is not None else None
            if sid is None:
                if history is None:
                    history = store.algo_order_events(addr, net)
                sid = _match_algo_fill(o, history)
            o["algo"] = names.get(sid, sid) if sid else None
    return daily


FILL_LOG_TOLERANCE_S = 120


def _match_algo_fill(order: dict, history: list[dict]) -> Optional[str]:
    """Strategy behind a fill without a recorded order id, or None if it was manual.

    1. The executor logged an entry/exit on the same coin within two minutes of the fill.
    2. A closing fill on the coin while an algo position was open (e.g. its exchange stop).
    """
    t = int(order.get("time", 0)) / 1000
    coin, closing = order.get("coin"), order.get("kind") != "open"
    want = ("close", "partial") if closing else ("open",)
    best = None
    for h in history:
        if h["kind"] == "event" and h["coin"] == coin and h["action"] in want:
            gap = abs(h["created_at"] - t)
            if gap <= FILL_LOG_TOLERANCE_S and (best is None or gap < best[0]):
                best = (gap, h["strategy_id"])
    if best:
        return best[1]
    if closing:
        d = str(order.get("dir", "")).lower()
        for h in history:
            if h["kind"] != "span" or h["coin"] != coin or h["side"].lower() not in d:
                continue
            end = (h["closed_at"] or float("inf")) + FILL_LOG_TOLERANCE_S
            if h["opened_at"] <= t <= end:
                return h["strategy_id"]
    return None


# ----------------------------------------------------------------- HTTP
_manager: Optional[PositionManager] = None


def manager() -> PositionManager:
    global _manager
    if _manager is None:
        _manager = PositionManager(execution_api.exec_store(), execution_api.executor())
    return _manager


def configure(m: Optional[PositionManager] = None) -> None:
    """Test hook."""
    global _manager
    _manager = m


class TpslIn(BaseModel):
    sl_px: Optional[float] = Field(default=None, gt=0, allow_inf_nan=False)
    tp_px: Optional[float] = Field(default=None, gt=0, allow_inf_nan=False)


class CloseIn(BaseModel):
    fraction: float = Field(default=1.0, gt=0, le=1)


def _trading_context(request: Request) -> tuple[str, str, str]:
    address = wallet_api.require_session(request)
    # Orders share one lock with the signal executor: keep one client from hogging it.
    wallet_api.rate_limit(request, "trade")
    net = wallet_api.network_for(address)
    if not execution_enabled(net):
        raise HTTPException(status_code=403, detail=f"Trading from Quentra is not enabled on {net} yet")
    agent = wallet_api.store().active_agent(address, net)
    if not agent:
        raise HTTPException(status_code=409, detail="Approve the trading agent first")
    return address, net, wallet_api.store().agent_private_key(agent)


async def _run(fn):
    try:
        return await fn()
    except PositionError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail)
    except ExchangeError as exc:
        raise HTTPException(status_code=502, detail=f"Hyperliquid rejected the order: {exc}")


def _coin(raw: str) -> str:
    coin = raw.strip()  # case matters on Hyperliquid (e.g. kPEPE)
    if not coin or len(coin) > 20:
        raise HTTPException(status_code=422, detail="Unknown market")
    return coin


@router.post("/{coin}/tpsl")
async def set_tpsl(coin: str, body: TpslIn, request: Request):
    address, net, key = _trading_context(request)
    changes = {k[:2]: getattr(body, k) for k in ("sl_px", "tp_px") if k in body.model_fields_set}
    if not changes:
        raise HTTPException(status_code=422, detail="Send sl_px and/or tp_px (null removes it)")
    m = manager()
    async with m.exe.lock:
        done = await _run(lambda: m.set_tpsl(address, net, key, _coin(coin), changes))
    return {"done": done, "positions": await _run(lambda: m.positions(address, net))}


@router.post("/{coin}/close")
async def close_position(coin: str, body: CloseIn, request: Request):
    address, net, key = _trading_context(request)
    m = manager()
    async with m.exe.lock:
        result = await _run(lambda: m.close(address, net, key, _coin(coin), body.fraction))
    return {"result": result, "positions": await _run(lambda: m.positions(address, net))}


@router.post("/close-all")
async def close_all(request: Request):
    address, net, key = _trading_context(request)
    m = manager()
    async with m.exe.lock:
        results = await _run(lambda: m.close_all(address, net, key))
    return {"results": results, "positions": await _run(lambda: m.positions(address, net))}
