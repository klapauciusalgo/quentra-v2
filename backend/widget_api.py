"""Home-screen widget (iPhone, Scriptable): one read-only summary of the account.

POST   /api/wallet/widget/link         {code} -> {token}; the code comes from a signed-in computer
GET    /api/wallet/widget              summary, needs "Authorization: Bearer <token>"
DELETE /api/wallet/widget/link         the widget unlinks itself (same header)
GET    /api/wallet/widget/links        widgets of the signed-in wallet (browser session)
DELETE /api/wallet/widget/links/{id}   remove one of them

A widget token opens only the endpoints above. It is never read from a cookie and
is not a browser session, so it cannot trade, change settings or open the terminal.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Callable, Optional

from fastapi import APIRouter, HTTPException, Request

import wallet_api
from hyperliquid_info import HyperliquidError
from portfolio_report import DAY_MS, WIB, _history, _interp, account_summary, attach_tpsl, positions_from_state
from signal_feed import algo_states, recent_events
from wallet_store import WIDGET_TTL_S

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/wallet/widget", tags=["widget"])

BAR_DAYS = 14
CHART_HOURS = 48
LATEST = 3
COINS = {"BTCUSDT": "BTC", "ETHUSDT": "ETH"}
# Algos the widget names, per coin, with a short name for the Lock Screen.
WATCHLIST = {
    "BTCUSDT": (("b48-1h-breakout-runner", "B48"), ("pippo-30m-alpha-v2", "V2")),
    "ETHUSDT": (("pippo-30m-alpha", "Aur"), ("b48-1h-breakout-runner", "B48")),
}

_hl_client: Optional[Callable] = None
_catalogs: Callable[[], dict] = dict


def configure(*, hl_client: Callable, catalogs: Callable[[], dict]) -> None:
    """Set by main: the shared Hyperliquid client per network and the strategy catalogs."""
    global _hl_client, _catalogs
    _hl_client, _catalogs = hl_client, catalogs


# ------------------------------------------------------------------ summary
def daily_results(portfolio: list, now_ms: int, days: int = BAR_DAYS) -> list[Optional[float]]:
    """Account result per WIB day, oldest first, today last. Open positions count,
    deposits do not. None for days before the account existed."""
    offset = int(WIB.utcoffset(None).total_seconds() * 1000)
    today = (now_ms + offset) // DAY_MS * DAY_MS - offset
    # Finest history first: each one covers a longer time with fewer points.
    series = [h for h in (_history(portfolio, name)[1] for name in ("day", "week", "month", "allTime")) if len(h) > 1]
    out = []
    for i in range(days - 1, -1, -1):
        start, end = today - i * DAY_MS, min(today - (i - 1) * DAY_MS, now_ms)
        points = next((s for s in series if s[0][0] <= start), None)
        if points is None:  # the account started during this day, or later
            points = next((s for s in reversed(series) if s[0][0] < end), None)
        if points is None:
            out.append(None)
            continue
        before = _interp(points, start)
        out.append(round(_interp(points, end) - (points[0][1] if before is None else before), 2))
    return out


def pick_position(positions: list[dict]) -> Optional[dict]:
    """The position nearest to its stop; ones without a stop only when no other is left."""
    def distance(p):
        return (p["sl"] is None, abs(p["mark"] - p["sl"]) / p["mark"] if p["sl"] and p["mark"] else 0, -p["value"])
    return min(positions, key=distance) if positions else None


def position_view(p: dict, candles: list) -> dict:
    sign = 1 if p["side"] == "LONG" else -1
    mark, entry, stop = p["mark"], p["entry"], p["sl"]
    closes = [float(c["c"]) for c in candles or []]
    return {
        "coin": p["coin"], "side": p["side"], "entry": entry, "mark": mark, "stop": stop,
        "pnl_usd": round(p["unrealized_pnl"], 2),
        "pnl_pct": round((mark / entry - 1) * 100 * sign, 2) if entry else 0.0,
        "stop_distance_pct": round(max(0.0, (mark - stop) / mark * 100 * sign), 2) if stop and mark else None,
        "series": [*closes[:-1], mark] if len(closes) > 1 else [],
    }


def algo_view(engine, catalogs: dict) -> dict:
    states = algo_states(engine)
    side = {(r["asset"], r["strategy_id"]): 1 if r["direction"] == "LONG" else -1 for r in states["active"]}
    coins = [{"coin": coin, "cells": [side.get((sym, sid), 0) for sid in engine.get_models(sym)]} for sym, coin in COINS.items()]
    latest = [{"name": e["strategy_name"], "coin": COINS.get(e["asset"], e["asset"]), "side": e["direction"],
               "kind": "entry" if e["type"] == "ALGO_ACTIVATED" else "exit", "pnl_pct": e.get("pnl_pct"), "at": e["event_time"]}
              for e in recent_events(catalogs, limit=LATEST)]
    values = list(side.values())
    return {"long": values.count(1), "short": values.count(-1), "waiting": len(states["standby"]), "coins": coins, "latest": latest}


def watch_view(engine, automated: set) -> list[dict]:
    """The chosen algos: running trade, or what a waiting one still needs."""
    from signal_radar import evaluate_model
    out = []
    for sym, chosen in WATCHLIST.items():
        price = float(engine.get_last_price(sym) or 0.0)
        models, buffers, macro = engine.get_models(sym), engine.get_candle_buffers(sym), engine.get_macro_state(sym)
        rows = []
        for sid, short in chosen:
            model = models.get(sid)
            if model is None:
                continue
            row = {"name": model.name, "short": short, "side": model.direction, "active": model.position_status == "OPEN",
                   "auto": (sid, COINS[sym]) in automated}
            if row["active"]:
                sign = 1 if model.direction == "LONG" else -1
                entry, stop = float(model.entry_price or 0), float(model.current_sl or 0) or None
                row |= {"entry": entry, "stop": stop, "pnl_pct": round((price / entry - 1) * 100 * sign, 2) if entry and price else None,
                        "stop_distance_pct": round(max(0.0, (price - stop) / price * 100 * sign), 2) if stop and price else None}
            else:
                e = evaluate_model(model, buffers, macro, price)
                usable = e.get("level") and e.get("distance_pct") is not None and not e.get("level_spent")
                # 'armed': only the price is missing. 'blocked': the algo's filters are not met either.
                row |= {"state": e["state"], "level": e["level"] if usable else None,
                        "level_distance_pct": round(max(0.0, e["distance_pct"]), 2) if usable else None}
            rows.append(row)
        out.append({"coin": COINS[sym], "price": price, "algos": rows})
    return out


def _automated(address: str, network: str) -> set:
    """(strategy, coin) pairs that place orders for this wallet right now."""
    from execution_api import exec_store
    from executor import execution_enabled
    st = exec_store()
    if not (execution_enabled(network) and st.settings(address, network)["trading_enabled"]
            and wallet_api.store().active_agent(address, network)):
        return set()
    return {(a["strategy_id"], a["coin"]) for a in st.algo_settings(address, network) if a["enabled"]}


def _watch(address: str, network: str) -> Optional[list]:
    from live_signal_engine import live_signal_engine
    if not getattr(live_signal_engine, "is_initialized", False):
        return None
    return watch_view(live_signal_engine, _automated(address, network))


def _algos() -> Optional[dict]:
    from live_signal_engine import live_signal_engine
    if not getattr(live_signal_engine, "is_initialized", False):
        return None
    return algo_view(live_signal_engine, _catalogs())


def _altseason() -> Optional[str]:
    from altseason_api import load_document
    return str(load_document()[1]["state"])


async def _optional(what: str, fn, *args):
    """A part the widget can do without: never fail the whole summary for it."""
    try:
        return await asyncio.to_thread(fn, *args)
    except Exception:
        logger.exception("Widget: could not read %s", what)
        return None


async def build_summary(address: str, network: str) -> dict:
    client = _hl_client(network)
    now_ms = int(time.time() * 1000)
    state, spot, portfolio, mids, orders = await asyncio.gather(
        client.clearinghouse_state(address), client.spot_state(address), client.portfolio(address), client.all_mids(),
        client.open_orders(address))
    positions = attach_tpsl(positions_from_state(state, mids), orders)
    shown = pick_position(positions)
    candles = []
    if shown:
        try:
            candles = await client.candles(shown["coin"], "1h", now_ms - CHART_HOURS * 3_600_000, now_ms)
        except HyperliquidError:
            pass  # the numbers still stand without the chart
    days = daily_results(portfolio, now_ms)
    algos, watch, altseason = await asyncio.gather(
        _optional("algos", _algos), _optional("watchlist", _watch, address, network), _optional("altseason", _altseason))
    return {
        "as_of": now_ms, "network": "TESTNET" if network == "testnet" else "LIVE",
        "equity": round(account_summary(state, positions, spot, portfolio)["value"], 2),
        "today": days[-1], "days": days, "open_positions": len(positions),
        "open_pnl": round(sum(p["unrealized_pnl"] for p in positions), 2),
        "position": position_view(shown, candles) if shown else None,
        "watch": watch, "altseason": altseason,
        # Not used by the current script: "algos" and the price series keep the first version,
        # which lives on phones as a pasted copy, working until it is replaced.
        "algos": algos,
    }


# ----------------------------------------------------------------- endpoints
def _bearer(request: Request) -> Optional[str]:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    return token.strip() if scheme.lower() == "bearer" and token else None


def _widget(request: Request) -> dict:
    wallet_api.require_known_host(request)
    wallet_api.rate_limit(request, "widget")
    session = wallet_api.store().widget_session(_bearer(request))
    if not session:
        raise HTTPException(status_code=401, detail="This widget is not linked")
    return session


@router.post("/link")
async def link_widget(body: wallet_api.LinkIn, request: Request):
    wallet_api.require_same_origin(request)
    wallet_api.rate_limit(request, "link")
    address = wallet_api.take_code(body.code)
    return {"token": wallet_api.store().create_session(address, ttl_s=WIDGET_TTL_S, scope="widget")}


@router.get("")
async def widget_summary(request: Request):
    address = _widget(request)["address"]
    try:
        return await build_summary(address, wallet_api.network_for(address))
    except HyperliquidError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.delete("/link")
async def unlink_widget(request: Request):
    _widget(request)
    wallet_api.store().delete_session(_bearer(request))
    return {"ok": True}


@router.get("/links")
async def list_widgets(request: Request):
    return {"widgets": wallet_api.store().widgets(wallet_api.require_session(request))}


@router.delete("/links/{widget_id}")
async def remove_widget(widget_id: str, request: Request):
    address = wallet_api.require_session(request)
    if not wallet_api.store().delete_widget(address, widget_id):
        raise HTTPException(status_code=404, detail="Widget not found")
    return {"widgets": wallet_api.store().widgets(address)}
