"""Turns live algo signals into Hyperliquid orders for subscribed wallets.

Event sources: the live engine's candle-close broadcasts (NEW_SIGNAL,
SIGNAL_EXIT, PARTIAL_TAKE_PROFIT, BREAKEVEN_LOCKED, STOP_UPDATED). Catch-up
replays use a null broadcaster, so they never reach this module; events older
than ``STALE_AFTER_S`` are refused as a second line of defence.

Safety rules
* Signals run on every network Quentra trades (testnet and mainnet); each
  network has its own agents, settings and positions.
* Nothing trades unless: execution is on for the network (mainnet needs
  QUENTRA_EXECUTION_MAINNET=1), the wallet switched automated trading on, the
  algo is enabled with a budget, and the wallet has an active agent.
* Per wallet and coin: at most one long algo and one short algo. Hyperliquid
  nets positions per coin, so only one of them holds a position at a time:
  an entry is skipped while the coin already has any position (the other
  algo's, or one Quentra did not open).
* Entries/exits are IOC limit orders capped at the wallet's max slippage.
* Every entry gets an exchange-side reduce-only stop, so the position stays
  protected if Quentra goes offline. Stops are translated by percentage from
  the engine's (Binance) levels to the actual fill price.
* Stops only tighten; the new stop is placed before the old one is cancelled.
* Each entry signal is executed at most once per wallet (open_key).
Events are processed one at a time, in order, by a single worker.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import datetime, timezone
from typing import Callable, Optional

from execution_store import ExecutionStore
from hl_exchange import ExchangeError, HyperliquidExchange
from wallet_store import WalletStore

logger = logging.getLogger("quentra_executor")

STALE_AFTER_S = 15 * 60
COINS = {"BTCUSDT": "BTC", "ETHUSDT": "ETH"}
HANDLED = {"NEW_SIGNAL", "SIGNAL_EXIT", "PARTIAL_TAKE_PROFIT", "BREAKEVEN_LOCKED", "STOP_UPDATED"}
MAX_LEVERAGE = 10
MIN_POSITION_USD = 100.0   # budget x leverage, so partial exits stay above the venue minimum
MIN_ORDER_USD = 10.0       # Hyperliquid rejects orders below $10 notional
ORDER_BUFFER = 1.05        # margin over the venue minimum for price moves between check and fill


def execution_enabled(network: str) -> bool:
    if os.environ.get("QUENTRA_EXECUTION", "on").lower() in ("off", "0", "false"):
        return False
    if network == "mainnet":
        return os.environ.get("QUENTRA_EXECUTION_MAINNET") == "1"
    return True


def _simulated(event: dict) -> bool:
    """Demo signals (the pixel floor) must never reach an exchange."""
    ticket = event.get("ticket")
    return bool(event.get("simulated") or (isinstance(ticket, dict) and ticket.get("simulated")))


def _algo_name(strategy_id: str, ticket: dict) -> str:
    try:
        from strategy_branding import get_strategy_branding
        brand = get_strategy_branding(strategy_id) or {}
    except Exception:  # branding is cosmetic; never block execution on it
        brand = {}
    return str(brand.get("name") or ticket.get("strategy_name") or strategy_id)


def _exit_reason(trade: dict) -> str:
    return trade.get("exit_reason") or trade.get("reason") or "Algo exit"


def _event_age_s(event: dict, now: float) -> Optional[float]:
    raw = event.get("event_time")
    if not raw:
        return None
    try:
        t = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return now - t.timestamp()


def _f(v, default=0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


class Executor:
    def __init__(self, store: ExecutionStore, wallets: WalletStore, network: Callable[[], "str | list[str]"],
                 exchange_factory: Optional[Callable[[str], HyperliquidExchange]] = None,
                 clock: Callable[[], float] = time.time):
        self.store = store
        self.wallets = wallets
        self.network = network
        self._exchanges: dict[str, HyperliquidExchange] = {}
        self._factory = exchange_factory or (lambda net: HyperliquidExchange(net))
        self._clock = clock
        self._queue: "asyncio.Queue[dict]" = asyncio.Queue()
        self._worker: Optional[asyncio.Task] = None
        # One order flow at a time per process: signal handling, reconcile, kill switch and
        # manual actions from the Positions panel all take this lock.
        self.lock = asyncio.Lock()
        self._idle_seen: set[tuple] = set()  # signals already logged as missed (re-broadcasts are not logged twice)

    def networks(self) -> list[str]:
        """Networks to act on: every network Quentra trades, each with its own wallets and positions."""
        nets = self.network()
        nets = [nets] if isinstance(nets, str) else list(nets)
        return [n for n in nets if execution_enabled(n)]

    def exchange(self, net: str) -> HyperliquidExchange:
        if net not in self._exchanges:
            self._exchanges[net] = self._factory(net)
        return self._exchanges[net]

    # ------------------------------------------------------------ plumbing
    async def submit(self, event: dict) -> None:
        """Broadcast listener: cheap filter, then queue for the worker."""
        if not isinstance(event, dict) or event.get("type") not in HANDLED or _simulated(event):
            return
        if self._worker is None or self._worker.done():
            self._worker = asyncio.create_task(self._run())
        await self._queue.put(dict(event))

    async def _run(self) -> None:
        while True:
            event = await self._queue.get()
            try:
                async with self.lock:
                    await self.handle(event)
            except Exception:  # never let one bad event stop execution
                logger.exception("Execution failed for %s", event.get("type"))
            finally:
                self._queue.task_done()

    async def drain(self) -> None:
        await self._queue.join()

    # ------------------------------------------------------------ dispatch
    async def handle(self, event: dict) -> None:
        if _simulated(event):
            return
        for net in self.networks():
            await self._handle_net(net, event)

    async def _handle_net(self, net: str, event: dict) -> None:
        kind = event["type"]
        ticket = event.get("ticket") or {}
        strategy_id = event.get("strategy_id") or ticket.get("strategy_id")
        coin = COINS.get(str(event.get("asset") or ticket.get("asset") or "").upper())
        if not strategy_id or not coin:
            return
        age = _event_age_s(event, self._clock())
        if age is None or age <= STALE_AFTER_S:
            self._log_idle(net, kind, strategy_id, coin, event, ticket)
        subs = self.store.subscribers(net, strategy_id, coin)
        if not subs:
            return
        for sub in subs:
            addr = sub["address"]
            if age is not None and age > STALE_AFTER_S:
                self.store.log(addr, net, "skip", f"Ignored a {kind} from {int(age // 60)} min ago (too old to act on)",
                               ok=False, strategy_id=strategy_id, coin=coin)
                continue
            agent = self.wallets.active_agent(addr, net)
            if not agent:
                self.store.log(addr, net, "skip", "No active agent wallet: approve Quentra again to trade",
                               ok=False, strategy_id=strategy_id, coin=coin)
                continue
            try:
                key = self.wallets.agent_private_key(agent)
                if kind == "NEW_SIGNAL":
                    await self._open(net, sub, coin, ticket, key, event)
                elif kind == "SIGNAL_EXIT":
                    reason = _exit_reason(event.get("trade") or {})
                    await self._close(net, sub, coin, key, 1.0, str(reason).replace("_", " "))
                elif kind == "PARTIAL_TAKE_PROFIT":
                    await self._close(net, sub, coin, key, _f(event.get("partial_pct")) / 100.0, "Partial take-profit",
                                      new_engine_stop=_f(event.get("new_stop_loss")))
                else:  # BREAKEVEN_LOCKED / STOP_UPDATED
                    await self._move_stop(net, sub, coin, key, _f(event.get("new_stop_loss")),
                                          "Breakeven" if kind == "BREAKEVEN_LOCKED" else "Trailing stop")
            except ExchangeError as exc:
                self.store.log(addr, net, "error", f"Hyperliquid rejected the order: {exc}", ok=False, strategy_id=strategy_id, coin=coin)
            except Exception as exc:  # decrypt failure, network, bugs
                logger.exception("Execution error for %s", addr)
                self.store.log(addr, net, "error", f"Execution error: {exc.__class__.__name__}: {exc}", ok=False,
                               strategy_id=strategy_id, coin=coin)

    def _log_idle(self, net: str, kind: str, strategy_id: str, coin: str, event: dict, ticket: dict) -> None:
        """Wallets that armed this algo but left automated trading off get a log line per signal they missed."""
        idle = self.store.idle_subscribers(net, strategy_id, coin)
        if not idle:
            return
        key = (net, kind, strategy_id, coin, str(ticket.get("entry_time") or ""), str(event.get("event_time") or ""),
               _f(event.get("new_stop_loss")))
        if key in self._idle_seen:
            return
        if len(self._idle_seen) > 5000:
            self._idle_seen.clear()
        self._idle_seen.add(key)
        name = _algo_name(strategy_id, ticket)
        side = str(ticket.get("direction") or "").upper()
        px = _f(ticket.get("entry_price"))
        for sub in idle:
            addr = sub["address"]
            if kind == "NEW_SIGNAL":
                at = f" @ ${px:,.2f}" if px > 0 else ""
                detail = f"{name} {side.lower() + ' ' if side else ''}entry{at} not executed: automated trading is off"
            elif not self.store.open_position(addr, net, strategy_id, coin):
                continue  # nothing of this algo to manage on this account
            elif kind == "SIGNAL_EXIT":
                detail = f"{name} exit not executed: automated trading is off. Your position stays open with its exchange stop"
            elif kind == "PARTIAL_TAKE_PROFIT":
                detail = f"{name} partial take-profit not executed: automated trading is off"
            else:
                detail = f"{name} stop update not applied: automated trading is off. The exchange stop stays where it was"
            self.store.log(addr, net, "skip", detail, ok=False, strategy_id=strategy_id, coin=coin,
                           data={"reason": "trading_off", "kind": kind, "side": side or None, "price": px or None,
                                 "signal_time": ticket.get("entry_time") or event.get("event_time")})

    # -------------------------------------------------------------- actions
    async def _open(self, net: str, sub: dict, coin: str, ticket: dict, key: str, event: dict) -> None:
        addr, sid = sub["address"], sub["strategy_id"]
        side = str(ticket.get("direction") or "").upper()
        engine_entry = _f(ticket.get("entry_price"))
        if side not in ("LONG", "SHORT") or engine_entry <= 0:
            return
        open_key = str(ticket.get("entry_time") or event.get("event_time") or engine_entry)
        if self.store.has_open_key(addr, net, sid, coin, open_key):
            return
        if self.store.open_position(addr, net, sid, coin):
            self.store.log(addr, net, "skip", "Entry skipped: this algo already holds a position", ok=False, strategy_id=sid, coin=coin)
            return
        ex = self.exchange(net)
        live = await ex.position(addr, coin)
        if live != 0:
            held = "long" if live > 0 else "short"
            mine = next((p for p in self.store.open_positions(addr, net)
                         if p["coin"] == coin and p["strategy_id"] != sid and (p["side"] == "LONG") == (live > 0)), None)
            detail = (f"{side.title()} entry skipped: your {held} algo already holds {coin} (one position per coin on Hyperliquid)"
                      if mine else f"Entry skipped: your account already has a {coin} {held} Quentra did not open")
            self.store.log(addr, net, "skip", detail, ok=False, strategy_id=sid, coin=coin)
            return
        lev = max(1, min(int(sub["leverage"]), MAX_LEVERAGE))
        sizing = {}
        if sub.get("alloc_mode") == "pct":
            # Margin = a share of the equity free right now, read at every entry.
            pct = max(0.0, min(float(sub.get("alloc_pct") or 0), 100.0))
            try:
                available = await ex.available_equity(addr)
            except Exception as exc:  # noqa: BLE001 - any read failure must skip, never guess a size
                self.store.log(addr, net, "error", f"Entry skipped: could not read your available equity ({exc})", ok=False,
                               strategy_id=sid, coin=coin)
                return
            margin = available * pct / 100.0
            sizing = {"alloc_mode": "pct", "alloc_pct": pct, "available_equity": round(available, 2), "margin": round(margin, 2)}
            if margin * lev < MIN_POSITION_USD:
                self.store.log(addr, net, "skip",
                               f"Entry skipped: {pct:g}% of ${available:,.2f} available equity × {lev} = ${margin * lev:,.2f}, "
                               f"below the ${MIN_POSITION_USD:,.0f} minimum position", ok=False, strategy_id=sid, coin=coin, data=sizing)
                return
        else:
            margin = float(sub["alloc_usd"])
            if margin * lev < MIN_POSITION_USD:
                self.store.log(addr, net, "skip", f"Entry skipped: position size must be at least ${MIN_POSITION_USD:,.0f} (budget × leverage)",
                               ok=False, strategy_id=sid, coin=coin)
                return
        try:
            await ex.update_leverage(key, coin, lev, is_cross=False)
        except ExchangeError:
            await ex.update_leverage(key, coin, lev, is_cross=True)
        mid = await ex.mid(coin)
        size = margin * lev / mid
        is_long = side == "LONG"
        slip = int(sub.get("max_slippage_bps") or 100) / 10_000
        fill = await ex.market_order(key, coin, is_long, size, slippage=slip, mid=mid)
        if fill["filled"] <= 0:
            self.store.log(addr, net, "error", f"{side} entry not filled within {slip:.2%} of ${mid:,.2f}", ok=False,
                           strategy_id=sid, coin=coin, data=fill)
            return
        pos_id = self.store.record_open(addr, net, sid, coin, side=side, size=fill["filled"], entry_px=fill["avg_px"],
                                        engine_entry=engine_entry, open_key=open_key)
        self.store.log(addr, net, "open", f"Opened {side.lower()} {fill['filled']} {coin} @ ${fill['avg_px']:,.2f}",
                       strategy_id=sid, coin=coin, data={"mid": mid, "leverage": lev, "oid": fill["oid"], "margin": round(margin, 2),
                             "side": side, "qty": fill["filled"], "px": fill["avg_px"], **sizing})
        engine_stop = _f(ticket.get("stop_loss"))
        if engine_stop > 0:
            sl_px = fill["avg_px"] * engine_stop / engine_entry
            try:
                stop = await ex.stop_order(key, coin, not is_long, fill["filled"], sl_px)
                self.store.update_position(pos_id, sl_oid=stop["oid"], sl_px=stop["trigger_px"])
                self.store.log(addr, net, "stop", f"Stop-loss set at ${stop['trigger_px']:,.2f}", strategy_id=sid, coin=coin,
                               data={"oid": stop.get("oid"), "trigger_px": stop["trigger_px"]})
            except ExchangeError as exc:
                self.store.log(addr, net, "error", f"Position is open but the exchange stop failed: {exc}", ok=False,
                               strategy_id=sid, coin=coin)

    async def _close(self, net: str, sub: dict, coin: str, key: str, fraction: float, reason: str,
                     new_engine_stop: float = 0.0) -> None:
        addr, sid = sub["address"], sub["strategy_id"]
        pos = self.store.open_position(addr, net, sid, coin)
        if not pos or fraction <= 0:
            return
        ex = self.exchange(net)
        is_long = pos["side"] == "LONG"
        live = await ex.position(addr, coin)
        available = abs(live) if (live > 0) == is_long and live != 0 else 0.0
        qty = min(pos["size"] * min(fraction, 1.0), available)
        if qty <= 0:
            await self._cancel_quietly(ex, key, coin, pos.get("sl_oid"))
            self.store.close_position(pos["id"], None)
            self.store.log(addr, net, "close", f"{reason}: position was already closed on Hyperliquid (exchange stop)",
                           strategy_id=sid, coin=coin)
            return
        full = fraction >= 1.0 or qty >= pos["size"] - 1e-12
        if not full:
            mid = await ex.mid(coin)
            min_order = MIN_ORDER_USD * ORDER_BUFFER
            if qty * mid < min_order:
                self.store.log(addr, net, "skip", f"{reason} skipped: ${qty * mid:,.2f} is below Hyperliquid's ${MIN_ORDER_USD:,.0f} "
                                                  f"minimum order; the position stays open with its stop", ok=False, strategy_id=sid, coin=coin)
                if new_engine_stop > 0:
                    await self._replace_stop(net, ex, key, pos, coin, new_engine_stop, "Stop moved")
                return
            if (pos["size"] - qty) * mid < min_order:
                full = True  # the remainder would be too small to close later: close it all now
                reason = f"{reason} (remainder below ${MIN_ORDER_USD:,.0f}, closed in full)"
        if full:
            qty = min(pos["size"], available)
        slip = int(sub.get("max_slippage_bps") or 100) / 10_000
        fill = await ex.market_order(key, coin, not is_long, qty, reduce_only=True, slippage=max(slip, 0.02))
        if fill["filled"] <= 0:
            self.store.log(addr, net, "error", f"{reason}: close order not filled, position still open", ok=False,
                           strategy_id=sid, coin=coin, data=fill)
            return
        pnl_pct = ((fill["avg_px"] / pos["entry_px"]) - 1) * (100 if is_long else -100)
        done = {"oid": fill.get("oid"), "side": pos["side"], "qty": fill["filled"], "px": fill["avg_px"],
                "pnl_pct": round(pnl_pct, 4), "reason": reason}
        if full:
            await self._cancel_quietly(ex, key, coin, pos.get("sl_oid"))
            self.store.close_position(pos["id"], fill["avg_px"])
            self.store.log(addr, net, "close", f"{reason}: closed {pos['side'].lower()} {fill['filled']} {coin} @ ${fill['avg_px']:,.2f} ({pnl_pct:+.2f}%)",
                           strategy_id=sid, coin=coin, data=done)
            return
        remaining = max(pos["size"] - fill["filled"], 0.0)
        self.store.update_position(pos["id"], size=remaining)
        self.store.log(addr, net, "partial", f"{reason}: closed {fill['filled']} {coin} @ ${fill['avg_px']:,.2f} ({pnl_pct:+.2f}%)",
                       strategy_id=sid, coin=coin, data=done)
        # resize the protective stop to the remaining size (and tighten it if the engine moved it)
        pos = self.store.open_position(addr, net, sid, coin)
        await self._replace_stop(net, ex, key, pos, coin, new_engine_stop, "Stop resized", force=True)

    async def _move_stop(self, net: str, sub: dict, coin: str, key: str, new_engine_stop: float, label: str) -> None:
        pos = self.store.open_position(sub["address"], net, sub["strategy_id"], coin)
        if not pos or new_engine_stop <= 0:
            return
        await self._replace_stop(net, self.exchange(net), key, pos, coin, new_engine_stop, label)

    async def _replace_stop(self, net: str, ex: HyperliquidExchange, key: str, pos: dict, coin: str,
                            new_engine_stop: float, label: str, force: bool = False) -> None:
        addr, sid = pos["address"], pos["strategy_id"]
        is_long = pos["side"] == "LONG"
        target = pos["entry_px"] * new_engine_stop / pos["engine_entry"] if new_engine_stop > 0 else pos.get("sl_px")
        if not target:
            return
        old = pos.get("sl_px")
        tighter = old is None or (target > old if is_long else target < old)
        if not tighter:
            if not force:
                return
            target = old  # resize only, keep the level
        stop = await ex.stop_order(key, coin, not is_long, pos["size"], target)
        await self._cancel_quietly(ex, key, coin, pos.get("sl_oid"))
        self.store.update_position(pos["id"], sl_oid=stop["oid"], sl_px=stop["trigger_px"])
        self.store.log(addr, net, "stop", f"{label}: stop-loss now ${stop['trigger_px']:,.2f}", strategy_id=sid, coin=coin,
                       data={"oid": stop.get("oid")})

    @staticmethod
    async def _cancel_quietly(ex: HyperliquidExchange, key: str, coin: str, oid) -> None:
        if not oid:
            return
        try:
            await ex.cancel(key, coin, int(oid))
        except ExchangeError:
            pass  # already triggered or cancelled with the position

    # ------------------------------------------------------- reconcile
    async def reconcile(self, engine_status: Callable[[str, str], Optional[tuple]], min_age_s: float = 180) -> int:
        async with self.lock:
            return await self._reconcile(engine_status, min_age_s)

    async def _reconcile(self, engine_status: Callable[[str, str], Optional[tuple]], min_age_s: float) -> int:
        """Close Quentra positions whose algo is no longer in a trade.

        Covers exits that fired while this server was down (catch-up replays
        never broadcast). `engine_status(strategy_id, coin)` returns
        (position_status, direction) or None if the algo is unknown.
        Returns the number of positions closed.
        """
        closed = 0
        for net in self.networks():
            closed += await self._reconcile_net(net, engine_status, min_age_s)
        return closed

    async def _reconcile_net(self, net: str, engine_status: Callable[[str, str], Optional[tuple]], min_age_s: float) -> int:
        closed = 0
        for pos in self.store.all_open_positions(net):
            if self._clock() - pos["opened_at"] < min_age_s:
                continue  # let the entry settle (the engine may still be mid-candle)
            status = engine_status(pos["strategy_id"], pos["coin"])
            if status is None:
                continue
            state, direction = status
            if state == "OPEN" and direction == pos["side"]:
                continue
            agent = self.wallets.active_agent(pos["address"], net)
            if not agent:
                continue
            sub = {"address": pos["address"], "strategy_id": pos["strategy_id"], "max_slippage_bps": 200}
            try:
                await self._close(net, sub, pos["coin"], self.wallets.agent_private_key(agent), 1.0,
                                  "Reconciled (algo exited while Quentra was offline)")
                closed += 1
            except ExchangeError as exc:
                self.store.log(pos["address"], net, "error", f"Reconcile close failed: {exc}", ok=False,
                               strategy_id=pos["strategy_id"], coin=pos["coin"])
        return closed

    # ---------------------------------------------------------- emergency
    async def close_all(self, address: str, net: str) -> list[str]:
        """Flatten every Quentra-opened position for a wallet (kill switch)."""
        async with self.lock:
            return await self._close_all(address, net)

    async def _close_all(self, address: str, net: str) -> list[str]:
        agent = self.wallets.active_agent(address, net)
        if not agent:
            return ["No active agent wallet"]
        key = self.wallets.agent_private_key(agent)
        out = []
        for pos in self.store.open_positions(address, net):
            sub = {"address": address, "strategy_id": pos["strategy_id"], "max_slippage_bps": 300}
            try:
                await self._close(net, sub, pos["coin"], key, 1.0, "Emergency close")
                out.append(f"{pos['coin']} closed")
            except ExchangeError as exc:
                self.store.log(address, net, "error", f"Emergency close failed: {exc}", ok=False,
                               strategy_id=pos["strategy_id"], coin=pos["coin"])
                out.append(f"{pos['coin']} failed: {exc}")
        return out
