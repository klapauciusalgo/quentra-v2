"""Automated-execution settings for the signed-in wallet (stage 2).

GET  /api/wallet/execution            settings, algo list with budgets, open algo positions, decision log
PUT  /api/wallet/execution            master switch + max slippage
PUT  /api/wallet/execution/algos      enable/disable one algo on one coin, budget, leverage
POST /api/wallet/execution/close-all  kill switch: trading off + flatten Quentra positions
"""
from __future__ import annotations

import time
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

import wallet_api
from execution_store import ExecutionStore
from executor import MIN_POSITION_USD, COINS, MAX_LEVERAGE, Executor, execution_enabled

MISSED_WINDOW_S = 7 * 24 * 3600  # missed signals shown in the Automation card

router = APIRouter(prefix="/api/wallet/execution", tags=["execution"])

_exec_store: Optional[ExecutionStore] = None
_executor: Optional[Executor] = None


def exec_store() -> ExecutionStore:
    global _exec_store
    if _exec_store is None:
        _exec_store = ExecutionStore()
    return _exec_store


def executor() -> Executor:
    global _executor
    if _executor is None:
        _executor = Executor(exec_store(), wallet_api.store(), lambda: list(wallet_api.hl_signing.NETWORKS))
    return _executor


def configure(*, store: Optional[ExecutionStore] = None, exe: Optional[Executor] = None) -> None:
    """Test hook."""
    global _exec_store, _executor
    _exec_store, _executor = store, exe


def algo_catalog() -> list[dict]:
    """Every live algo per coin, from the running engine."""
    from live_signal_engine import live_signal_engine

    out = []
    for sym, coin in COINS.items():
        for sid, m in live_signal_engine.get_models(sym).items():
            out.append({"strategy_id": sid, "coin": coin, "name": m.name, "timeframe": m.timeframe, "direction": m.direction,
                        "experimental": bool(m.config.get("experimental")), "engine_status": m.position_status,
                        "engine_entry_time": m.entry_time if m.position_status == "OPEN" else None})
    return out


class SettingsIn(BaseModel):
    trading_enabled: Optional[bool] = None
    max_slippage_bps: Optional[int] = Field(default=None, ge=10, le=300)


class AlgoIn(BaseModel):
    strategy_id: str
    coin: str
    enabled: bool
    alloc_usd: float = Field(default=0, ge=0, le=1_000_000)
    leverage: int = Field(ge=1, le=MAX_LEVERAGE)
    # 'usd': fixed margin per trade (alloc_usd). 'pct': alloc_pct % of the equity available at each entry.
    alloc_mode: Literal["usd", "pct"] = "usd"
    alloc_pct: float = Field(default=0, ge=0, le=100)


def _snapshot(address: str, net: str) -> dict:
    st = exec_store()
    saved = {(a["strategy_id"], a["coin"]): a for a in st.algo_settings(address, net)}
    positions = {(p["strategy_id"], p["coin"]): p for p in st.open_positions(address, net)}
    algos = []
    for a in algo_catalog():
        k = (a["strategy_id"], a["coin"])
        s = saved.get(k, {})
        p = positions.get(k)
        algos.append({**a, "enabled": bool(s.get("enabled")), "alloc_usd": float(s.get("alloc_usd") or 0),
                      "alloc_mode": s.get("alloc_mode") or "usd", "alloc_pct": float(s.get("alloc_pct") or 0),
                      "leverage": int(s.get("leverage") or 1),
                      "position": {"side": p["side"], "size": p["size"], "entry_px": p["entry_px"], "sl_px": p["sl_px"]} if p else None})
    agent = wallet_api.store().active_agent(address, net)
    return {"network": net, "execution_available": execution_enabled(net), "agent_active": agent is not None,
            "settings": st.settings(address, net), "algos": algos, "log": st.recent_log(address, net, 25),
            "missed": st.missed_signals(address, net, time.time() - MISSED_WINDOW_S),
            "max_leverage": MAX_LEVERAGE, "min_position_usd": MIN_POSITION_USD}


@router.get("")
async def get_execution(request: Request):
    address = wallet_api.require_session(request)
    return _snapshot(address, wallet_api.network_for(address))


@router.put("")
async def put_execution(body: SettingsIn, request: Request):
    address = wallet_api.require_session(request)
    net = wallet_api.network_for(address)
    if body.trading_enabled:
        if not execution_enabled(net):
            raise HTTPException(status_code=403, detail=f"Automated execution is not enabled on {net} yet")
        if not wallet_api.store().active_agent(address, net):
            raise HTTPException(status_code=409, detail="Approve the trading agent first")
    exec_store().set_settings(address, net, trading_enabled=body.trading_enabled, max_slippage_bps=body.max_slippage_bps)
    if body.trading_enabled is not None:
        exec_store().log(address, net, "settings", "Automated trading switched " + ("on" if body.trading_enabled else "off"))
    return _snapshot(address, net)


async def _available_equity(address: str, net: str) -> float:
    return float(await executor().exchange(net).available_equity(address))


@router.get("/equity")
async def get_equity(request: Request):
    """USDC free for new positions on the user's network (sizing preview for % of equity)."""
    address = wallet_api.require_session(request)
    net = wallet_api.network_for(address)
    try:
        available = await _available_equity(address, net)
    except Exception:  # noqa: BLE001
        raise HTTPException(status_code=502, detail="Could not read your Hyperliquid balance. Try again in a moment.")
    return {"network": net, "available_equity": round(available, 2), "min_position_usd": MIN_POSITION_USD}


@router.put("/algos")
async def put_algo(body: AlgoIn, request: Request):
    address = wallet_api.require_session(request)
    net = wallet_api.network_for(address)
    coin = body.coin.upper()
    catalog = {(a["strategy_id"], a["coin"]): a for a in algo_catalog()}
    algo = catalog.get((body.strategy_id, coin))
    if not algo:
        raise HTTPException(status_code=404, detail="Unknown algo for this coin")
    pct_mode = body.alloc_mode == "pct"
    if body.enabled:
        if pct_mode:
            if body.alloc_pct < 1:
                raise HTTPException(status_code=422, detail="Set at least 1% of your available equity")
            try:
                available = await _available_equity(address, net)
            except Exception:  # noqa: BLE001
                raise HTTPException(status_code=502, detail="Could not read your Hyperliquid balance. Try again in a moment.")
            position = available * body.alloc_pct / 100 * body.leverage
            if position < MIN_POSITION_USD:
                raise HTTPException(status_code=422, detail=(
                    f"{body.alloc_pct:g}% of ${available:,.2f} available × {body.leverage} = ${position:,.2f}. "
                    f"Position size must be at least ${MIN_POSITION_USD:,.0f}: raise the % or the leverage"))
        else:
            if body.alloc_usd < 10:
                raise HTTPException(status_code=422, detail="Set a budget of at least $10")
            if body.alloc_usd * body.leverage < MIN_POSITION_USD:
                raise HTTPException(status_code=422, detail=f"Position size (budget × leverage) must be at least ${MIN_POSITION_USD:,.0f}")
        side = algo["direction"]
        clash = next((a for a in exec_store().algo_settings(address, net)
                      if a["enabled"] and a["coin"] == coin and a["strategy_id"] != body.strategy_id
                      and catalog.get((a["strategy_id"], coin), {}).get("direction") == side), None)
        if clash:
            name = catalog.get((clash["strategy_id"], coin), {}).get("name", clash["strategy_id"])
            raise HTTPException(status_code=409, detail=f"{name} already trades {coin} {side.lower()}. "
                                                        f"Each coin can run one long algo and one short algo.")
    exec_store().set_algo(address, net, body.strategy_id, coin, enabled=body.enabled, alloc_usd=0 if pct_mode else body.alloc_usd,
                          leverage=body.leverage, alloc_mode=body.alloc_mode, alloc_pct=body.alloc_pct)
    budget = f"{body.alloc_pct:g}% of available equity" if pct_mode else f"${body.alloc_usd:,.0f}"
    exec_store().log(address, net, "settings",
                     f"{algo['name']} {coin} {'enabled' if body.enabled else 'disabled'} · {budget} × {body.leverage}",
                     strategy_id=body.strategy_id, coin=coin)
    return _snapshot(address, net)


@router.post("/close-all")
async def close_all(request: Request):
    address = wallet_api.require_session(request)
    net = wallet_api.network_for(address)
    exec_store().set_settings(address, net, trading_enabled=False)
    exec_store().log(address, net, "settings", "Kill switch: automated trading off, closing Quentra positions")
    results = await executor().close_all(address, net)
    return {**_snapshot(address, net), "results": results}
