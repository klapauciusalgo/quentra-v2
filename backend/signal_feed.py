"""Signal activity feed: which algos are active right now, and when each algo
was activated (entry) or deactivated (exit), across BTCUSDT and ETHUSDT.

Trade and chart times use the candle-open label of the bar that triggered the
action; the action itself happens when that candle closes. Feed events
therefore report ``event_time`` = label + timeframe, the moment the algo
actually switched on or off.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

TIMEFRAME_SECONDS = {"30m": 1800, "1h": 3600, "4h": 14400, "1d": 86400, "1w": 604800}
SYMBOLS = ("BTCUSDT", "ETHUSDT")


def _parse_label(value: Any) -> Optional[datetime]:
    text = str(value or "").replace(" UTC", "").replace("T", " ").rstrip("Z").strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(text[:19], fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def candle_close_iso(label: Any, timeframe: str) -> Optional[str]:
    """Candle-open label -> ISO UTC time at which that candle closed."""
    opened = _parse_label(label)
    if opened is None:
        return None
    closed = opened + timedelta(seconds=TIMEFRAME_SECONDS.get(str(timeframe).lower(), 0))
    return closed.strftime("%Y-%m-%dT%H:%M:%SZ")


def event_key(kind: str, asset: str, strategy_id: str, entry_label: Any) -> str:
    """Stable identity shared by feed events and live WebSocket events."""
    opened = _parse_label(entry_label)
    label = opened.strftime("%Y-%m-%d %H:%M:%S") if opened else str(entry_label)
    return f"{kind}:{asset}:{strategy_id}:{label}"


def _trade_events(asset: str, strategy: dict) -> Iterable[dict]:
    sid = strategy.get("id")
    name = strategy.get("name") or sid
    tf = str(strategy.get("timeframe") or "30m").lower()
    for trade in strategy.get("trades") or []:
        entry_label = trade.get("entry_time")
        side = str(trade.get("side") or trade.get("type") or strategy.get("type") or "LONG").upper()
        base = {
            "asset": asset,
            "strategy_id": sid,
            "strategy_name": name,
            "timeframe": tf,
            "direction": side,
            "action": "BUY" if side == "LONG" else "SELL",
            "trade_no": trade.get("trade_no"),
            "entry_price": trade.get("entry_price"),
            "entry_time": entry_label,
        }
        activated_at = candle_close_iso(entry_label, tf)
        if activated_at:
            yield {
                **base,
                "type": "ALGO_ACTIVATED",
                "event_key": event_key("ENTRY", asset, sid, entry_label),
                "event_time": activated_at,
                "price": trade.get("entry_price"),
            }
        status = str(trade.get("status") or "").upper()
        if status in {"CLOSED", "EXITED", "FLAT"}:
            deactivated_at = candle_close_iso(trade.get("exit_time"), tf)
            if deactivated_at:
                yield {
                    **base,
                    "type": "ALGO_DEACTIVATED",
                    "event_key": event_key("EXIT", asset, sid, entry_label),
                    "event_time": deactivated_at,
                    "price": trade.get("exit_price"),
                    "exit_time": trade.get("exit_time"),
                    "pnl_pct": trade.get("net_return_pct"),
                    "reason": trade.get("exit_reason") or trade.get("reason"),
                }


def recent_events(catalogs: Dict[str, List[dict]], limit: int = 30) -> List[dict]:
    events = [
        event
        for asset, strategies in catalogs.items()
        for strategy in strategies or []
        for event in _trade_events(asset, strategy)
    ]
    events.sort(key=lambda event: (event["event_time"], event["type"] == "ALGO_ACTIVATED"), reverse=True)
    return events[: max(1, int(limit))]


def algo_states(engine: Any) -> Dict[str, List[dict]]:
    """Live engine state: active positions and standby (flat) algos."""
    active, standby = [], []
    for asset in SYMBOLS:
        price = float(engine.get_last_price(asset) or 0.0)
        for sid, model in engine.get_models(asset).items():
            tf = str(model.timeframe).lower()
            row = {
                "asset": asset,
                "strategy_id": sid,
                "strategy_name": model.name,
                "timeframe": tf,
                "direction": model.direction,
            }
            if model.position_status != "OPEN":
                standby.append({**row, "regime_ok": bool(getattr(model, "regime_ok", False))})
                continue
            entry = float(model.entry_price or 0.0)
            pnl = 0.0
            if entry > 0 and price > 0:
                pnl = ((price - entry) if model.direction == "LONG" else (entry - price)) / entry * 100.0
            active.append({
                **row,
                "action": "BUY" if model.direction == "LONG" else "SELL",
                "entry_price": entry,
                "entry_time": model.entry_time,
                "activated_at": candle_close_iso(model.entry_time, tf),
                "current_price": price,
                "floating_pnl_pct": round(pnl, 4),
                "stop_loss": float(model.current_sl or 0.0) or None,
                "take_profit": float(model.target_tp or 0.0) or None,
                "be_active": bool(model.be_active),
                "partial_taken": bool(model.partial_taken),
                "position_size": float(getattr(model, "position_size", 1.0) or 1.0),
                "event_key": event_key("ENTRY", asset, sid, model.entry_time),
            })
    active.sort(key=lambda row: row.get("activated_at") or "", reverse=True)
    return {"active": active, "standby": standby}


def build_signal_feed(engine: Any, catalogs: Dict[str, List[dict]], limit: int = 30) -> dict:
    states = algo_states(engine)
    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "active": states["active"],
        "standby": states["standby"],
        "events": recent_events(catalogs, limit=limit),
    }
