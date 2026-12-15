"""Portfolio report for a Hyperliquid account, built from raw info-API payloads.

Pure functions only (no network), so every number on the dashboard can be
unit-tested with fixture payloads. Conventions:

* Period return = PnL change over the period / account value at its start.
  Hyperliquid's ``pnlHistory`` excludes deposits and withdrawals, so this is a
  trading return, not a balance change.
* Daily PnL (calendar) = realized PnL of fills - trading fees + funding, per WIB
  (UTC+7) day; months are WIB calendar months too. Unrealized moves are not attributed to days.
* Monthly returns come from the all-time PnL curve (linear between its points).
* Funding sign: positive = received, negative = paid.
"""
from __future__ import annotations

import calendar
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from typing import Callable, Iterable, Optional

PERIODS = {"day": "day", "week": "week", "month": "month", "allTime": "allTime"}
DAY_MS = 86_400_000


def _f(value, default: float = 0.0) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    return out if out == out else default


# Display time zone of the terminal: WIB (UTC+7, no DST).
WIB = timezone(timedelta(hours=7), "WIB")


def _wib(ms: int) -> datetime:
    """Epoch ms as a WIB datetime (all day/month buckets are WIB)."""
    return datetime.fromtimestamp(ms / 1000, tz=WIB)


def _month_bounds(month: str) -> tuple[int, int]:
    y, m = (int(x) for x in month.split("-"))
    start = datetime(y, m, 1, tzinfo=WIB)
    end = datetime(y + (m == 12), 1 if m == 12 else m + 1, 1, tzinfo=WIB)
    return int(start.timestamp() * 1000), int(end.timestamp() * 1000)


def month_bounds(month: str) -> tuple[int, int]:
    """[start, end) in epoch ms for a 'YYYY-MM' month (WIB calendar)."""
    return _month_bounds(month)


def _interp(points: list[tuple[int, float]], t: int) -> Optional[float]:
    if not points or t < points[0][0]:
        return None
    if t >= points[-1][0]:
        return points[-1][1]
    lo, hi = 0, len(points) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if points[mid][0] <= t:
            lo = mid
        else:
            hi = mid
    (t0, v0), (t1, v1) = points[lo], points[hi]
    return v0 + (v1 - v0) * (t - t0) / (t1 - t0) if t1 > t0 else v0


def _history(portfolio: Iterable, name: str) -> tuple[list[tuple[int, float]], list[tuple[int, float]], float]:
    for entry in portfolio or []:
        if entry and entry[0] == name:
            d = entry[1] or {}
            av = [(int(t), _f(v)) for t, v in d.get("accountValueHistory", [])]
            pnl = [(int(t), _f(v)) for t, v in d.get("pnlHistory", [])]
            return av, pnl, _f(d.get("vlm"))
    return [], [], 0.0


def _latest_total_value(portfolio: Iterable) -> Optional[float]:
    """Latest total account value (perps + spot) from Hyperliquid's own history.

    ``clearinghouseState`` only covers the perps sub-account. Accounts in
    unified / portfolio-margin mode keep their USDC in spot, so perps equity
    alone would read $0. The non-``perp*`` histories cover the whole account
    and their last point is stamped at request time.
    """
    for name in ("day", "week", "month", "allTime"):
        av, _, _ = _history(portfolio, name)
        if av:
            return av[-1][1]
    return None


def _spot_usdc(spot: Optional[dict]) -> float:
    return sum(_f(b.get("total")) for b in (spot or {}).get("balances", []) if b.get("coin") == "USDC")


def account_summary(state: dict, positions: list[dict], spot: Optional[dict] = None,
                    portfolio: Optional[list] = None) -> dict:
    ms = (state or {}).get("marginSummary") or {}
    perp_equity = _f(ms.get("accountValue"))
    spot_usdc = _spot_usdc(spot)
    total = _latest_total_value(portfolio) if portfolio else None
    value = total if total is not None and total > 0 else perp_equity + spot_usdc
    margin = _f(ms.get("totalMarginUsed"))
    notional = _f(ms.get("totalNtlPos"))
    return {
        "value": value,
        "perp_equity": perp_equity,
        "spot_usdc": spot_usdc,
        "withdrawable": _f((state or {}).get("withdrawable")),
        "margin_used": margin,
        "margin_usage_pct": margin / value * 100 if value > 0 else 0.0,
        "notional": notional,
        "leverage": notional / value if value > 0 else 0.0,
        "unrealized_pnl": sum(p["unrealized_pnl"] for p in positions),
    }


def positions_from_state(state: dict, mids: dict) -> list[dict]:
    out = []
    for row in (state or {}).get("assetPositions", []):
        p = row.get("position") or {}
        szi = _f(p.get("szi"))
        if szi == 0:
            continue
        coin = p.get("coin")
        entry = _f(p.get("entryPx"))
        mark = _f((mids or {}).get(coin), entry)
        liq = p.get("liquidationPx")
        liq = _f(liq) if liq not in (None, "") else None
        lev = p.get("leverage") or {}
        out.append({
            "coin": coin,
            "side": "LONG" if szi > 0 else "SHORT",
            "size": abs(szi),
            "entry": entry,
            "mark": mark,
            "value": abs(szi) * mark,
            "leverage": _f(lev.get("value")),
            "leverage_type": lev.get("type") or "cross",
            "liquidation": liq,
            "liq_distance_pct": abs(liq / mark - 1) * 100 if liq and mark else None,
            "unrealized_pnl": _f(p.get("unrealizedPnl")),
            "roe_pct": _f(p.get("returnOnEquity")) * 100,
            "margin_used": _f(p.get("marginUsed")),
            # Hyperliquid reports cumulative funding paid as positive; flip so + = received.
            "funding_since_open": -_f((p.get("cumFunding") or {}).get("sinceOpen")),
        })
    out.sort(key=lambda p: p["value"], reverse=True)
    return out


def tpsl_orders(open_orders: list) -> dict:
    """Reduce-only trigger orders per coin, split into stop-loss and take-profit.

    Covers position-level TP/SL (Hyperliquid UI, Quentra Positions panel) and the
    sized stops the executor places. Returns {coin: {"sl": [...], "tp": [...]}},
    each order as {oid, px, side, size, position_level}.
    """
    out: dict = {}
    for o in open_orders or []:
        if not (o.get("isTrigger") and o.get("reduceOnly")):
            continue
        kind = str(o.get("orderType") or "")
        bucket = "sl" if kind.startswith("Stop") else "tp" if kind.startswith("Take Profit") else None
        if not bucket:
            continue
        out.setdefault(o.get("coin"), {"sl": [], "tp": []})[bucket].append({
            "oid": o.get("oid"), "px": _f(o.get("triggerPx")), "side": o.get("side"),
            "size": _f(o.get("sz")), "position_level": bool(o.get("isPositionTpsl")),
        })
    return out


def attach_tpsl(positions: list[dict], open_orders: list) -> list[dict]:
    """Add the active stop-loss / take-profit level to each position (closing side only)."""
    book = tpsl_orders(open_orders)
    for p in positions:
        close_side = "A" if p["side"] == "LONG" else "B"
        mine = book.get(p["coin"], {"sl": [], "tp": []})
        sl = [o for o in mine["sl"] if o["side"] == close_side]
        tp = [o for o in mine["tp"] if o["side"] == close_side]
        # the protective level is the one closest to the market
        pick_sl = (max if p["side"] == "LONG" else min)
        pick_tp = (min if p["side"] == "LONG" else max)
        p["sl"] = pick_sl(o["px"] for o in sl) if sl else None
        p["tp"] = pick_tp(o["px"] for o in tp) if tp else None
        p["sl_orders"] = len(sl)
        p["tp_orders"] = len(tp)
    return positions


def exposure(positions: list[dict], account: dict) -> dict:
    long_ = sum(p["value"] for p in positions if p["side"] == "LONG")
    short = sum(p["value"] for p in positions if p["side"] == "SHORT")
    gross = long_ + short
    markets = [{"coin": p["coin"], "side": p["side"], "notional": p["value"],
                "share_pct": p["value"] / gross * 100 if gross else 0.0} for p in positions]
    return {"long": long_, "short": short, "net": long_ - short, "gross": gross,
            "free_collateral": account["withdrawable"], "by_market": markets}


def period_report(portfolio: list, period: str, btc_price_at: Optional[Callable[[int], Optional[float]]] = None) -> dict:
    av, pnl, vlm = _history(portfolio, PERIODS.get(period, "month"))
    if not av or not pnl:
        return {"name": period, "series": [], "pnl": 0.0, "return_pct": None, "start_value": None, "volume": vlm,
                "max_drawdown_pct": None, "btc_return_pct": None, "vs_btc_pct": None}
    pnl_by_t = dict(pnl)
    # Start where the account first held money: a history that begins before
    # the first deposit (value 0) would make every return undefined.
    funded = [i for i, (_, v) in enumerate(av) if v > 0]
    if funded:
        av = av[funded[0]:]
    t0, v0 = av[0]
    p0 = pnl_by_t.get(t0, pnl[0][1])
    btc0 = btc_price_at(t0) if btc_price_at else None
    series, peak, max_dd = [], None, 0.0
    for t, v in av:
        raw = pnl_by_t.get(t)
        if raw is None:
            raw = _interp(pnl, t)
        p = (p0 if raw is None else raw) - p0
        equity = v0 + p
        peak = equity if peak is None else max(peak, equity)
        if peak > 0:
            max_dd = min(max_dd, equity / peak - 1)
        btc = btc_price_at(t) if btc_price_at else None
        series.append({"t": t, "value": v, "pnl": p,
                       "btc_pct": (btc / btc0 - 1) * 100 if btc and btc0 else None})
    total = series[-1]["pnl"]
    ret = total / v0 * 100 if v0 > 0 else None
    btc_ret = series[-1]["btc_pct"]
    return {"name": period, "series": series, "pnl": total, "return_pct": ret, "start_value": v0, "volume": vlm,
            "max_drawdown_pct": max_dd * 100, "btc_return_pct": btc_ret,
            "vs_btc_pct": ret - btc_ret if ret is not None and btc_ret is not None else None}


def _add_fill(day_orders: "OrderedDict[tuple, dict]", f: dict, t: int) -> None:
    """Merge the partial fills of one order (same oid and direction) into a single row."""
    key = (f.get("oid"), f.get("coin"), f.get("dir"))
    sz, px = _f(f.get("sz")), _f(f.get("px"))
    o = day_orders.get(key)
    if o is None:
        day_orders[key] = {
            "oid": f.get("oid"), "time": t, "last_time": t, "coin": f.get("coin"), "dir": f.get("dir") or "",
            "side": "BUY" if f.get("side") == "B" else "SELL", "size": sz, "notional": sz * px,
            "fee": _f(f.get("fee")), "closed_pnl": _f(f.get("closedPnl")), "fills": 1,
            "taker": bool(f.get("crossed")), "liquidation": bool(f.get("liquidation")),
        }
        return
    o["size"] += sz; o["notional"] += sz * px; o["fee"] += _f(f.get("fee"))
    o["closed_pnl"] += _f(f.get("closedPnl")); o["fills"] += 1; o["last_time"] = t
    o["taker"] = o["taker"] or bool(f.get("crossed")); o["liquidation"] = o["liquidation"] or bool(f.get("liquidation"))


def _finish_order(o: dict) -> dict:
    out = dict(o)
    out["price"] = out["notional"] / out["size"] if out["size"] else 0.0
    out["net"] = out["closed_pnl"] - out["fee"]
    d = out["dir"].lower()
    out["kind"] = "liquidation" if out["liquidation"] else "close" if ("close" in d or out["closed_pnl"]) else "open"
    out["algo"] = None
    return out


def daily_pnl(month: str, fills: list, funding: list, truncated: bool = False, now_ms: Optional[int] = None) -> dict:
    start, end = _month_bounds(month)
    y, m = (int(x) for x in month.split("-"))
    days = OrderedDict()
    for d in range(1, calendar.monthrange(y, m)[1] + 1):
        key = f"{month}-{d:02d}"
        day_start = start + (d - 1) * DAY_MS
        days[key] = {"date": key, "realized": 0.0, "fees": 0.0, "funding": 0.0, "pnl": 0.0, "trades": 0,
                     "future": bool(now_ms is not None and day_start > now_ms)}
    orders: dict[str, set] = {}
    detail: dict[str, "OrderedDict[tuple, dict]"] = {}
    closes: dict = {}
    for f in sorted(fills or [], key=lambda f: int(f.get("time", 0))):
        t = int(f.get("time", 0))
        if not start <= t < end:
            continue
        key = _wib(t).strftime("%Y-%m-%d")
        day = days[key]
        day["realized"] += _f(f.get("closedPnl"))
        day["fees"] += _f(f.get("fee"))
        orders.setdefault(key, set()).add(f.get("oid"))
        _add_fill(detail.setdefault(key, OrderedDict()), f, t)
        if "close" in str(f.get("dir", "")).lower() or _f(f.get("closedPnl")):
            closes[f.get("oid")] = closes.get(f.get("oid"), 0.0) + _f(f.get("closedPnl")) - _f(f.get("fee"))
    funding_by_coin: dict[str, dict] = {}
    for f in funding or []:
        t = int(f.get("time", 0))
        if not start <= t < end:
            continue
        key = _wib(t).strftime("%Y-%m-%d")
        delta = f.get("delta") or {}
        usdc = _f(delta.get("usdc"))
        days[key]["funding"] += usdc
        coin = delta.get("coin") or "?"
        row = funding_by_coin.setdefault(key, {}).setdefault(coin, {"coin": coin, "usdc": 0.0, "payments": 0})
        row["usdc"] += usdc
        row["payments"] += 1
    for key, day in days.items():
        day["trades"] = len(orders.get(key, ()))
        day["orders"] = [_finish_order(o) for o in detail.get(key, {}).values()]
        day["funding_by_coin"] = sorted(funding_by_coin.get(key, {}).values(), key=lambda r: r["usdc"])
        day["pnl"] = day["realized"] - day["fees"] + day["funding"]
    active = [d for d in days.values() if d["trades"] or d["funding"]]
    return {
        "month": month,
        "days": list(days.values()),
        "total": sum(d["pnl"] for d in days.values()),
        "fees": sum(d["fees"] for d in days.values()),
        "funding": sum(d["funding"] for d in days.values()),
        "realized": sum(d["realized"] for d in days.values()),
        "green_days": sum(1 for d in active if d["pnl"] > 0),
        "red_days": sum(1 for d in active if d["pnl"] < 0),
        "best": max(active, key=lambda d: d["pnl"])["date"] if active else None,
        "worst": min(active, key=lambda d: d["pnl"])["date"] if active else None,
        "closed_trades": len(closes),
        "winning_trades": sum(1 for v in closes.values() if v > 0),
        "truncated": truncated,
    }


def monthly_returns(portfolio: list, now_ms: int, months: int = 12) -> list[dict]:
    av, pnl, _ = _history(portfolio, "allTime")
    if not av or not pnl:
        return []
    now = _wib(now_ms)
    y, m = now.year, now.month
    keys = []
    for _ in range(months):
        keys.append(f"{y:04d}-{m:02d}")
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    out = []
    for key in reversed(keys):
        start, end = _month_bounds(key)
        end = min(end, now_ms)
        p0, p1, v0 = _interp(pnl, start), _interp(pnl, end), _interp(av, start)
        if p0 is None or p1 is None:
            out.append({"month": key, "pnl": None, "return_pct": None})
            continue
        change = p1 - p0
        out.append({"month": key, "pnl": change, "return_pct": change / v0 * 100 if v0 and v0 > 0 else None,
                    "partial": end < _month_bounds(key)[1]})
    return out


def activity(fills: list, limit: int = 15) -> list[dict]:
    """Most recent orders, with partial fills of one order merged."""
    grouped: "OrderedDict[tuple, dict]" = OrderedDict()
    for f in sorted(fills or [], key=lambda f: int(f.get("time", 0)), reverse=True):
        key = (f.get("oid"), f.get("coin"), f.get("dir"))
        sz, px = _f(f.get("sz")), _f(f.get("px"))
        g = grouped.get(key)
        if g is None:
            if len(grouped) >= limit:
                continue
            grouped[key] = {"time": int(f.get("time", 0)), "coin": f.get("coin"), "dir": f.get("dir"),
                            "side": "BUY" if f.get("side") == "B" else "SELL", "size": sz, "notional": sz * px,
                            "fee": _f(f.get("fee")), "closed_pnl": _f(f.get("closedPnl")), "fills": 1}
        else:
            g["size"] += sz; g["notional"] += sz * px; g["fee"] += _f(f.get("fee"))
            g["closed_pnl"] += _f(f.get("closedPnl")); g["fills"] += 1
    out = []
    for g in grouped.values():
        g["price"] = g.pop("notional") / g["size"] if g["size"] else 0.0
        out.append(g)
    return out


def build_report(*, address: str, state: dict, portfolio: list, mids: dict, recent_fills: list, open_orders: list,
                 month: str, month_fills: list, month_funding: list, fills_truncated: bool, period: str, now_ms: int,
                 btc_price_at: Optional[Callable[[int], Optional[float]]] = None, spot: Optional[dict] = None,
                 network: str = "mainnet") -> dict:
    positions = attach_tpsl(positions_from_state(state, mids), open_orders)
    account = account_summary(state, positions, spot, portfolio)
    periods = {name: period_report(portfolio, name, btc_price_at) for name in PERIODS}
    return {
        "address": address,
        "network": network,
        "as_of": now_ms,
        "account": account,
        "period": periods.get(period) or period_report(portfolio, period, btc_price_at),
        "periods": periods,
        "positions": positions,
        "exposure": exposure(positions, account),
        "open_orders": len(open_orders or []),
        "daily": daily_pnl(month, month_fills, month_funding, fills_truncated, now_ms),
        "monthly": monthly_returns(portfolio, now_ms),
        "activity": activity(recent_fills),
    }
