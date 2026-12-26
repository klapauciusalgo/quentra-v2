"""Notification texts. Pure functions: engine event, execution-log row or altseason
state -> one message dict, used both for phone push and the in-app trade activity.

Three families that must never be confused:
* algo signal      what an algo did (no order by itself)
* TESTNET order    automation on Hyperliquid testnet (simulated funds)
* LIVE order       automation on Hyperliquid mainnet (real funds)
Order titles always start with TESTNET or LIVE.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable, Optional
from urllib.parse import urlencode

from signal_feed import _parse_label, event_key

ASSETS = {"BTCUSDT": "BTC", "ETHUSDT": "ETH"}
SYMBOLS = {coin: sym for sym, coin in ASSETS.items()}
NETWORK_LABEL = {"testnet": "TESTNET", "mainnet": "LIVE"}
EXIT_REASONS = {
    "Structure_Exit": "Structure exit", "Force_Close_MA": "MA force close", "Stop_Loss": "Stop loss",
    "Trailing_Stop": "Trailing stop", "Fast_Breakeven": "Breakeven stop", "Take_Profit": "Take profit",
    "Weekly_MA55_Regime_Flip": "MA55 regime flip", "Daily_SMA50_Exit": "Daily SMA50 exit", "Manual_Exit": "Manual exit",
}
ALTSEASON = {
    "OFF": ("Altseason: OFF", "The early-warning conditions are no longer met."),
    "WATCH": ("Altseason: WATCH", "Early warning is on. Not confirmed yet."),
    "CONFIRM": ("Altseason: CONFIRM", "Rotation into alts is confirmed by the rules."),
    "HOLD": ("Altseason: HOLD", "No new trigger, the 60-day hold window is still running."),
}


def _num(value) -> Optional[float]:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if out == out and abs(out) != float("inf") else None


def price(value) -> str:
    v = _num(value)
    return f"${v:,.2f}" if v else ""


def pct(value) -> str:
    v = _num(value)
    return "" if v is None else f"{v:+.2f}%"


def reason_label(raw) -> str:
    text = str(raw or "").strip()
    return EXIT_REASONS.get(text) or text.replace("_", " ") or "Algo exit"


def held(entry_label, exit_label) -> str:
    start, end = _parse_label(entry_label), _parse_label(exit_label)
    if not start or not end or end <= start:
        return ""
    minutes = int((end - start).total_seconds() // 60)
    days, hours, mins = minutes // 1440, minutes % 1440 // 60, minutes % 60
    if days:
        return f"Held {days}d {hours}h" if hours else f"Held {days}d"
    return f"Held {hours}h {mins}m" if hours and mins else f"Held {hours}h" if hours else f"Held {mins}m"


def join(*parts) -> str:
    return " · ".join(str(p) for p in parts if p)


def algo_url(strategy_id: str, asset: str) -> str:
    return "/app?" + urlencode({"strategy": strategy_id, "asset": asset})


def _ts(iso) -> int:
    try:
        moment = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        moment = datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return int(moment.timestamp() * 1000)


def is_simulated(event: dict) -> bool:
    ticket = event.get("ticket")
    return bool(event.get("simulated") or (isinstance(ticket, dict) and ticket.get("simulated")))


def signal_message(event: dict) -> Optional[dict]:
    """Message for a live-engine event, or None when it is not worth a notification."""
    kind = event.get("type")
    ticket = event.get("ticket") or {}
    trade = event.get("trade") or {}
    asset = str(event.get("asset") or ticket.get("asset") or trade.get("asset") or "").upper()
    sid = event.get("strategy_id") or ticket.get("strategy_id") or trade.get("strategy_id")
    coin = ASSETS.get(asset)
    if not coin or not sid or is_simulated(event):
        return None
    name = event.get("strategy_name") or ticket.get("strategy_name") or trade.get("strategy_name") or sid
    tf = str(event.get("timeframe") or ticket.get("timeframe") or "").lower()
    base = {"algo": f"{coin}:{sid}", "url": algo_url(sid, asset), "ts": _ts(event.get("event_time")), "network": None}

    if kind == "NEW_SIGNAL":
        short = str(ticket.get("direction") or "LONG").upper() == "SHORT"
        entry, stop, target = price(ticket.get("entry_price")), price(ticket.get("stop_loss")), price(ticket.get("take_profit"))
        return {**base, "kind": "entry", "tone": "sell" if short else "buy",
                "key": event_key("ENTRY", asset, sid, ticket.get("entry_time") or event.get("candle_time")),
                "title": f"{'SELL' if short else 'BUY'} {coin} · {name}",
                "body": join(f"{'Short' if short else 'Long'} entry {entry}".strip(), stop and f"Stop {stop}",
                             target and f"Target {target}", tf and f"{tf} signal")}
    if kind == "SIGNAL_EXIT":  # POSITION_CLOSED announces the same exit and is ignored
        result = _num(trade.get("net_return_pct"))
        return {**base, "kind": "exit", "tone": "win" if (result or 0) > 0 else "loss" if (result or 0) < 0 else "info",
                "key": event_key("EXIT", asset, sid, trade.get("entry_time")),
                "title": f"{name} closed {coin} {pct(result)}".strip(),
                "body": join(f"Exit {price(trade.get('exit_price'))}".strip(), reason_label(trade.get("exit_reason") or trade.get("reason")),
                             held(trade.get("entry_time"), trade.get("exit_time")), tf and f"{tf} signal")}
    if kind in ("BREAKEVEN_LOCKED", "PARTIAL_TAKE_PROFIT"):
        stop = price(event.get("new_stop_loss"))
        key = f"{kind}:{asset}:{sid}:{event.get('event_time') or event.get('timestamp')}"
        if kind == "BREAKEVEN_LOCKED":
            return {**base, "kind": "protect", "tone": "info", "key": key, "title": f"{name} · {coin} breakeven locked",
                    "body": join(stop and f"Stop moved to {stop}", price(event.get("price")) and f"Price {price(event.get('price'))}")}
        share = _num(event.get("partial_pct"))
        return {**base, "kind": "protect", "tone": "win", "key": key, "title": f"{name} · {coin} partial take profit",
                "body": join(share and f"Closed {share:g}% at {price(event.get('price'))}", stop and f"Stop moved to {stop}")}
    return None


# --------------------------------------------------------------- automation
ORDER_ACTIONS = ("open", "close", "partial", "skip", "error", "stop")


def order_message(row: dict, algo_name: Callable[[str], str], stop: Optional[float] = None) -> Optional[dict]:
    """Message for one execution-log row, or None for housekeeping rows."""
    action, detail = row.get("action"), str(row.get("detail") or "")
    if action not in ORDER_ACTIONS or (action == "stop" and not detail.startswith("Breakeven")):
        return None
    data = row.get("data") or {}
    coin, sid = row.get("coin") or "", row.get("strategy_id") or ""
    name = algo_name(sid) if sid else ""
    net = NETWORK_LABEL.get(row.get("network"), str(row.get("network") or "").upper())
    side, qty, px = str(data.get("side") or "").lower(), data.get("qty"), price(data.get("px"))
    fill = f"{qty:g} {coin} at {px}" if _num(qty) and px else ""
    tone = "info"
    body = detail if name and detail.startswith(name) else join(join(name, coin), detail)

    if action == "open":
        title, tone = f"Opened {side} {coin}" if fill else f"Opened {coin} position", "sell" if side == "short" else "buy"
        if fill:
            body = join(name, fill, stop and f"Stop {price(stop)}")
    elif action in ("close", "partial"):
        result = _num(data.get("pnl_pct"))
        if result is not None and fill:
            tone = "win" if result > 0 else "loss" if result < 0 else "info"
            title = f"{'Closed' if action == 'close' else 'Took profit on'} {side} {coin} {pct(result)}"
            body = join(name, fill, reason_label(str(data.get("reason") or "").replace(" ", "_")))
        else:
            title = f"{coin} position closed" if action == "close" else f"{coin} partial close"
    elif action == "stop":
        title = f"{coin} stop at breakeven"
        body = join(name, detail.split(": ", 1)[-1].capitalize())
    elif action == "skip":
        title, tone = f"{coin} order skipped", "warn"
    else:
        tone = "alert"
        title = (f"{coin} has no stop-loss" if detail.startswith("Position is open")
                 else f"{coin} close failed" if "still open" in detail else f"{coin} order failed")
    return {"kind": "automation", "tone": tone, "key": f"order:{row.get('id')}", "algo": f"{coin}:{sid}",
            "title": f"{net} · {title}", "body": body, "url": "/app?view=portfolio", "network": row.get("network"),
            "ts": int(float(row.get("created_at") or 0) * 1000)}


def order_activity(rows: list[dict], algo_name: Callable[[str], str], limit: int = 20) -> list[dict]:
    """Newest-first log rows -> in-app list. Entries carry their stop level, and a
    warning that repeats back to back is shown once with a count."""
    out: list[dict] = []
    stops: dict[tuple, dict] = {}
    for row in rows:
        slot = (row.get("network"), row.get("strategy_id"), row.get("coin"))
        if row.get("action") == "stop" and str(row.get("detail") or "").startswith("Stop-loss set"):
            stops[slot] = row
            continue
        stop = None
        if row.get("action") == "open":
            placed = stops.pop(slot, None)
            if placed and placed["created_at"] - row["created_at"] < 60:
                stop = (placed.get("data") or {}).get("trigger_px")
        msg = order_message(row, algo_name, stop)
        if not msg:
            continue
        last = out[-1] if out else None
        if last and last["tone"] in ("warn", "alert") and (last["title"], last["body"]) == (msg["title"], msg["body"]):
            last["count"] += 1
            continue
        if len(out) >= limit:
            break
        out.append({**msg, "id": row.get("id"), "count": 1})
    return out


def altseason_message(state: str, date: str) -> Optional[dict]:
    if state not in ALTSEASON:
        return None
    title, body = ALTSEASON[state]
    return {"kind": "altseason", "tone": "info" if state in ("OFF", "HOLD") else "warn", "key": f"altseason:{state}:{date}",
            "algo": None, "title": title, "body": join(body, date and f"Data as of {date}"), "url": "/app?view=altseason",
            "network": None, "ts": int(datetime.now(timezone.utc).timestamp() * 1000)}
