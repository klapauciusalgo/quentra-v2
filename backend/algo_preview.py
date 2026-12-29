"""An algo laid over the chart of any coin: calculated on request, never stored.

GET /api/markets/algos                       the algos that can be shown
GET /api/markets/algo?symbol=&algo=          its trades on that coin

BTC and ETH answer with the published trades of the live engine. Every other coin is a preview: the
same rules, with parameters read from the engine's own catalog, run over recent Binance candles by
`simulate`, which touches no engine state, no file and no order. (The live engine itself cannot be
used: it treats every coin but ETH as BTC, writes what it does to disk and rounds stops to cents.)
Results stay in memory until the next candle. Signed-in users only, like all trade prices.
"""
from __future__ import annotations

import asyncio
import gzip
import json
import time
from collections import OrderedDict
from typing import Any, Awaitable, Callable, Optional

import numpy as np
import pandas as pd
from fastapi import APIRouter, HTTPException, Request

import market_data
import wallet_api
from live_signal_engine import StrategyModel, compute_swings_arr, create_strategy_catalog
from strategy_branding import get_strategy_branding

STEP = market_data.INTERVALS
FEE = 0.0018                 # round trip, as in the engine
PAGES = {"30m": 5, "1h": 5, "4h": 4, "1d": 2, "1w": 1}  # of 1000 candles, for the algo's own timeframe
WARMUP = {"1d": 215, "4h": 120, "1h": 400, "1w": 56}    # bars a filter needs before the first signal
SETTLE = 6                   # seconds after a close before Binance is expected to have the candle
PUBLISHED_SETTLE = 10        # the live engine gets the candle by WebSocket and then writes its trade
RETRY_TTL = 15               # a result that misses the newest candle is kept this long
MAX_RESULTS = 60

REASONS = (("breakeven", "Breakeven stop"), ("trailing", "Trailing stop"), ("stop", "Stop loss"), ("take_profit", "Take profit"),
           ("take profit", "Take profit"), ("flip", "Weekly flip"), ("sma50", "Trend exit"), ("force", "MA exit"), ("structure", "Structure exit"))


# -------------------------------------------------------------------- rules
def catalog() -> dict[str, StrategyModel]:
    """The BTC catalog holds every algo; it is what other coins run."""
    return create_strategy_catalog("BTCUSDT")


def needed_frames(cfg: dict, tf: str) -> list[str]:
    """Timeframes the rules read, the algo's own first."""
    regime, frames = cfg.get("regime", ""), [tf]
    if "4h" in regime or "pippo_new_gen" in regime:
        frames.append("4h")
    if "1h" in regime or "pippo_" in regime:
        frames.append("1h")
    if cfg.get("strong_bull") or cfg.get("mom30_min") is not None or cfg.get("vol_target") or "quality" in regime:
        frames.append("1d")
    if "weekly" in regime:
        frames.append("1w")
    return list(dict.fromkeys(frames))


def _last_level(levels: np.ndarray) -> np.ndarray:
    """The most recent swing level at every bar (swings mark only the bar where they appear)."""
    seen = np.maximum.accumulate(np.where(levels > 0, np.arange(len(levels)), -1))
    return np.where(seen >= 0, levels[np.maximum(seen, 0)], np.nan)


def _before(values: np.ndarray, length: int, how: str) -> np.ndarray:
    """max/min of the `length` bars before each bar, itself excluded."""
    return getattr(pd.Series(values).shift(1).rolling(length), how)().to_numpy()


def simulate(cfg: dict, direction: str, tf: str, frames: dict[str, pd.DataFrame], start: int = 0, decimals: int = 8) -> dict:
    """Run one algo over closed candles (columns time, open, high, low, close), starting flat at `start`.

    Mirrors LiveSignalEngine: _evaluate_strategy_levels, _evaluate_closed_position, on_kline_closed.
    A filter that cannot be calculated yet blocks entries. `ready` tells
    whether every filter is known on the last candle, `since` from which candle on they were.
    """
    f = frames[tf]
    t = f["time"].to_numpy(np.int64)
    o, h, l, c = (f[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    n, end = len(t), t + STEP[tf]
    if n < 3:
        return {"trades": [], "open": None, "ready": False, "since": None}

    def at(frame: str, values: pd.Series) -> np.ndarray:
        """The value of the latest `frame` candle that had closed when each bar closed."""
        i = np.searchsorted(frames[frame]["time"].to_numpy(np.int64) + STEP[frame], end, side="right") - 1
        return np.where(i >= 0, values.to_numpy(float)[np.maximum(i, 0)], np.nan) if len(values) else np.full(n, np.nan)

    close = {k: v["close"].astype(float) for k, v in frames.items()}
    regime, need = cfg.get("regime", ""), []
    ok = np.ones(n, bool)
    if "4h" in frames and regime != "":
        c4, s4 = at("4h", close["4h"]), at("4h", close["4h"].rolling(111).mean())
        bull4 = c4 >= s4
        if any(k in regime for k in ("4h", "pippo_new_gen")):
            need.append(s4)
            ok &= bull4 if direction == "LONG" else ~bull4
    if "4h_1h" in regime or "1h_ema50" in regime:
        c1, e1 = at("1h", close["1h"]), at("1h", close["1h"].ewm(span=50, adjust=False, min_periods=50).mean())
        need.append(e1)
        ok &= (c1 >= e1) if direction == "LONG" else (c1 < e1)
    if "weekly" in regime:
        cw, mw = at("1w", close["1w"]), at("1w", close["1w"].rolling(55).mean())
        need.append(mw)
        if direction == "SHORT":
            ok &= cw < mw
    strong = np.zeros(n, bool)
    if "1d" in frames:
        d = close["1d"]
        cd, d50, d200 = at("1d", d), at("1d", d.rolling(50).mean()), at("1d", d.rolling(200).mean())
        vol30 = at("1d", np.log(d).diff().rolling(30).std(ddof=1) * np.sqrt(365.0))
        size_vol = at("1d", d.pct_change(fill_method=None).rolling(30).std(ddof=1) * np.sqrt(365.0))
        if cfg.get("mom30_min") is not None:
            mom30 = at("1d", d / d.shift(30) - 1.0)
            need.append(mom30)
            ok &= mom30 >= float(cfg["mom30_min"])
        if cfg.get("strong_bull"):
            strong = (cd >= d200) & (at("1d", d / d.shift(90) - 1.0) > float(cfg["strong_bull"].get("mom_min", 0.20)))
        if "quality" in regime:
            need += [d200, vol30]
            ok &= (c / d200 - 1.0 > -float(cfg.get("max_below_d200", 0.25))) & (vol30 < float(cfg.get("max_vol30", 0.70)))

    weekly, squeeze, donchian = cfg.get("execution") == "weekly_ma55_regime", "ma_squeeze" in regime, cfg.get("entry") == "donchian"
    leave = np.zeros(n, bool)
    before = np.r_[np.nan, c[:-1]]
    if weekly:
        enter = np.isfinite(mw)
    elif squeeze:
        def near(price, m25, m50, reach):
            return (price > m25) & (price > m50) & ((price - m25) / m25 < reach) & ((price - m50) / m50 < reach)
        m25, m50 = (pd.Series(c).rolling(w).mean().to_numpy() for w in (25, 50))
        h25, h50 = (at("1h", close["1h"].rolling(w).mean()) for w in (25, 50))
        prev = pd.Series(c).shift()
        tr = np.maximum(h - l, np.maximum((pd.Series(h) - prev).abs(), (pd.Series(l) - prev).abs()))
        atr = pd.Series(tr).rolling(14).mean().to_numpy() / c
        need += [m50, h50]
        ok &= near(at("1h", close["1h"]), h25, h50, float(cfg.get("regime_dist_1h", 0.015)))
        enter = near(c, m25, m50, float(cfg.get("entry_dist", 0.008))) & (np.abs(m25 - m50) / m50 < float(cfg.get("spread_max", 0.0015))) & (atr <= float(cfg.get("atr_max", 0.01)))
        away = float(cfg.get("fc_dist", 0.005))
        leave, why = (c < m25) & (c < m50) & ((m25 - c) / m25 >= away) & ((m50 - c) / m50 >= away), "Force_Close_MA"
    elif donchian:
        top, floor = _before(h, int(cfg.get("entry_hours", 48)), "max"), _before(l, int(cfg.get("floor_hours", 168)), "min")
        need.append(top)
        enter = (c > top) & (before <= np.r_[np.nan, top[:-1]])
        leave, why = (c < floor) & (before >= np.r_[np.nan, floor[:-1]]), "Structure_Exit"
    else:
        long = direction == "LONG"
        level = lambda key, high: np.round(_last_level(compute_swings_arr(h, l, min(int(cfg[key]), n - 1))[0 if high else 1]), decimals)
        major, trigger, floor = level("maj_swing", long), level("ent_swing", long), level("ex_swing", not long)
        need += [major, trigger]
        enter = (((c > trigger) & (before <= trigger)) if long else ((c < trigger) & (before >= trigger))) & ~np.isclose(major, trigger)
        leave = (((c < floor) & (before >= floor)) if long else ((c > floor) & (before <= floor))) & ~np.isclose(major, floor)
        why = "Structure_Exit"
    known = np.isfinite(np.vstack(need)).all(axis=0) if need else np.ones(n, bool)
    enter = enter & ok & known

    trades: list[dict] = []
    pos: Optional[dict] = None
    partial, weight = float(cfg.get("partial_tp") or 0), float(cfg.get("partial_weight") or 0)
    trail, target_vol = float(cfg.get("trail_pct") or 0), float(cfg.get("vol_target") or 0)

    def price(value: float) -> float:
        return round(float(value), decimals)

    def open_at(i: int, side: str) -> dict:
        hard = bool(strong[i])
        own = cfg["strong_bull"] if hard else {}
        up = 1 if side == "LONG" else -1
        stop, target = float(own.get("sl_pct", cfg.get("sl_pct", 0.05))), float(cfg.get("tp_pct", 0.75))
        size = 1.0
        if target_vol and np.isfinite(size_vol[i]) and size_vol[i] > 0:
            size = round(min(1.0, target_vol / size_vol[i]), 4)
        return {"side": side, "up": up, "entry_t": int(t[i]), "entry": float(c[i]), "hard": hard, "size": size,
                "stop": price(c[i] * (1 - up * stop)) if stop > 0 else 0.0, "target": price(c[i] * (1 + up * target)) if target > 0 else 0.0,
                "be_pct": float(own.get("be_pct", cfg.get("be_pct", 0.0))), "be": False, "trailed": False, "part": None, "best": float(c[i])}

    def close_at(i: int, out: float, reason: str) -> None:
        nonlocal pos
        gain = lambda p: pos["up"] * (p - pos["entry"]) / pos["entry"]
        total = gain(out) if pos["part"] is None else weight * gain(pos["part"]) + (1 - weight) * gain(out)
        trades.append({"side": pos["side"], "entry_t": pos["entry_t"], "entry": pos["entry"], "exit_t": int(t[i]), "exit": float(out),
                       "net": round(float(pos["size"] * (total - FEE) * 100), 4), "reason": reason})
        pos = None

    for i in range(max(1, int(np.searchsorted(t, start))), n):
        if pos:
            up, stop, target, was_be = pos["up"], pos["stop"], pos["target"], pos["be"]
            worst, best = (l[i], h[i]) if up > 0 else (h[i], l[i])
            hit_stop = stop > 0 and up * (worst - stop) <= 0
            hit_target = target > 0 and up * (best - target) >= 0
            lock = price(pos["entry"] * (1 + up * 0.002))
            if partial and weight and pos["part"] is None and up * (best - pos["entry"] * (1 + up * partial)) >= 0:
                goal = price(pos["entry"] * (1 + up * partial))
                pos.update(part=float(o[i]) if up * (o[i] - goal) > 0 else goal, be=True, stop=lock)
            if pos["be_pct"] > 0 and not pos["be"] and up * (best - pos["entry"] * (1 + up * pos["be_pct"])) >= 0:
                pos["be"] = True
                if pos["stop"] <= 0 or up * (lock - pos["stop"]) > 0:
                    pos["stop"] = lock
            if hit_stop:  # both touched in one candle: the stop is assumed to come first
                close_at(i, float(o[i]) if up * (o[i] - stop) < 0 else stop, "Trailing_Stop" if pos["trailed"] else "Fast_Breakeven" if was_be else "Stop_Loss")
                continue
            if hit_target:
                close_at(i, float(o[i]) if up * (o[i] - target) > 0 else target, "Take_Profit")
                continue
            if trail:
                pos["best"] = max(pos["best"], c[i]) if up > 0 else min(pos["best"], c[i])
                level_now = price(pos["best"] * (1 - up * trail))
                if pos["stop"] <= 0 or up * (level_now - pos["stop"]) > 0:
                    pos.update(stop=level_now, trailed=True)
        if weekly:
            if not enter[i]:
                continue
            side = "LONG" if c[i] >= mw[i] else "SHORT"
            if pos and pos["side"] != side:
                close_at(i, c[i], "Weekly_MA55_Regime_Flip")
            if pos is None and not (side == "SHORT" and cfg.get("mode") == "long_only"):
                pos = open_at(i, side)
        elif pos is None:
            if enter[i]:
                pos = open_at(i, direction)
        elif cd[i] < d50[i] if pos["hard"] else leave[i]:
            close_at(i, c[i], "Daily_SMA50_Exit" if pos["hard"] else why)

    running = None
    if pos:
        running = {k: pos[k] for k in ("side", "entry_t", "entry")} | {
            "stop": pos["stop"] or None, "target": pos["target"] or None, "breakeven": bool(pos["be"]), "size": float(pos["size"])}
    usable = np.flatnonzero(known & (t >= start))
    return {"trades": trades, "open": running, "ready": bool(known[-1]), "since": int(t[usable[0]]) if len(usable) else None}


# ------------------------------------------------------------------- answers
def reason_text(raw: Any) -> str:
    low = str(raw or "").lower()
    return next((text for key, text in REASONS if key in low), "Closed")


def summary(trades: list[dict]) -> dict:
    """Compounded result of the closed trades, fees included."""
    wins = sum(1 for x in trades if x["net"] > 0)
    total = float(np.prod([1 + x["net"] / 100 for x in trades])) - 1 if trades else 0.0
    return {"trades": len(trades), "wins": wins, "win_rate": round(100 * wins / len(trades), 1) if trades else None, "total": round(total * 100, 2)}


def _seconds(label: Any) -> Optional[int]:
    try:
        return int(pd.Timestamp(str(label).replace(" UTC", ""), tz="UTC").timestamp())
    except (ValueError, TypeError):
        return None


def published(strategy: dict) -> dict:
    """The live engine's own trades in the form of a preview."""
    trades, running = [], None
    for x in strategy.get("trades") or []:
        side, entered = str(x.get("side") or "LONG").upper(), _seconds(x.get("entry_time"))
        if entered is None:
            continue
        if str(x.get("status", "")).upper() == "OPEN":
            ticket = strategy.get("active_ticket") or {}
            running = {"side": side, "entry_t": entered, "entry": float(x["entry_price"]),
                       "stop": ticket.get("stop_loss") or x.get("stop_loss") or None, "target": ticket.get("take_profit") or x.get("take_profit") or None,
                       "breakeven": bool(x.get("be_activated") or ticket.get("be_active")), "size": float(x.get("position_size") or 1.0)}
        elif _seconds(x.get("exit_time")) is not None:
            trades.append({"side": side, "entry_t": entered, "entry": float(x["entry_price"]), "exit_t": _seconds(x["exit_time"]),
                           "exit": float(x["exit_price"]), "net": round(float(x["net_return_pct"]), 4), "reason": x.get("exit_reason") or x.get("reason")})
    return {"trades": trades, "open": running}


def _candles(pages: list[dict], step: int) -> tuple[pd.DataFrame, bool]:
    """Closed candles of the pages (oldest first), and whether they reach the present."""
    newest = pages[-1]
    # Judged by the time of the request: a page read just before a close holds that candle unfinished.
    rows = [c for p in pages for c in p["candles"] if c["time"] + step <= newest["as_of"]]
    frame = pd.DataFrame(rows, columns=["time", "open", "high", "low", "close"])
    return frame.drop_duplicates("time").reset_index(drop=True), bool(rows) and rows[-1]["time"] + 2 * step > time.time() - SETTLE


async def _load(symbol: str, tf: str, since: Optional[int], pages: int) -> tuple[pd.DataFrame, bool]:
    out, end = [], None
    for _ in range(pages):
        page = json.loads(await asyncio.to_thread(gzip.decompress, await market_data.service.klines(symbol, tf, 1000, end)))
        if not page["candles"]:
            break
        out.insert(0, page)
        end = page["candles"][0]["time"]
        if not page["has_more"] or (since is not None and end <= since):
            break
    return _candles(out, STEP[tf]) if out else (pd.DataFrame(columns=["time", "open", "high", "low", "close"]), False)


def _missing(cfg: dict, frames: dict[str, pd.DataFrame]) -> str:
    """Why a young coin has no signals yet."""
    if "1w" in frames and len(frames["1w"]) < 55:
        return f"This algo needs 55 weeks of price history. This coin has {len(frames['1w'])}."
    if "1d" in frames and "quality" in cfg.get("regime", "") and len(frames["1d"]) < 200:
        return f"This algo needs 200 days of price history. This coin has {len(frames['1d'])}."
    return "This coin does not have enough price history for this algo yet."


async def preview(symbol: str, model: StrategyModel) -> tuple[dict, bool]:
    tf, cfg = model.timeframe, model.config
    own, fresh = await _load(symbol, tf, None, PAGES[tf])
    if own.empty:
        return {"trades": [], "open": None, "missing": _missing(cfg, {}), "since": None}, fresh
    first = int(own["time"].iloc[0])
    others = [k for k in needed_frames(cfg, tf) if k != tf]
    loaded = await asyncio.gather(*(_load(symbol, k, first - WARMUP[k] * STEP[k], 8) for k in others))
    frames = {tf: own, **{k: frame for k, (frame, _) in zip(others, loaded)}}
    # The first bars only teach the rules where the swings are.
    start = first if tf == "1w" else int(own["time"].iloc[min(len(own) - 1, 300)])
    listing = market_data.service.universe.get(symbol)
    result = await asyncio.to_thread(simulate, cfg, model.direction, tf, frames, start, listing.decimals if listing else 8)
    missing = None if result.pop("ready") else _missing(cfg, frames)
    return {**result, "missing": missing}, fresh and all(ok for _, ok in loaded)


# --------------------------------------------------------------------- routes
router = APIRouter(prefix="/api/markets", tags=["markets"])
_official: Callable[[str, str], Optional[dict]] = lambda symbol, algo: None


async def _nobody(request: Request) -> bool:
    return False

_allowed: Callable[[Request], Awaitable[bool]] = _nobody
_results: "OrderedDict[tuple, tuple[float, dict]]" = OrderedDict()
_running: dict[tuple, asyncio.Future] = {}


def configure(official: Callable[[str, str], Optional[dict]], allowed: Callable[[Request], Awaitable[bool]]) -> None:
    """main.py lends its catalog of published trades and its sign-in check."""
    global _official, _allowed
    _official, _allowed = official, allowed


async def _gate(request: Request) -> None:
    if not await _allowed(request):
        raise HTTPException(401, "Sign in to see algo trades.")
    wallet_api.rate_limit(request, "algo")


def _describe(model: StrategyModel) -> dict:
    brand = get_strategy_branding(model.strat_id) or {}
    weekly = model.config.get("mode") == "long_short"
    return {"id": model.strat_id, "name": model.name, "timeframe": model.timeframe, "step": STEP[model.timeframe],
            "direction": "LONG / SHORT" if weekly else model.direction, "about": brand.get("subtitle", ""),
            "experimental": bool(model.config.get("experimental"))}


@router.get("/algos")
async def list_algos(request: Request):
    await _gate(request)
    return {"algos": [_describe(m) for m in catalog().values()]}


def _next_close(tf: str) -> float:
    offset, step = market_data.WEEK_OFFSET if tf == "1w" else 0, STEP[tf]
    return (time.time() - offset) // step * step + offset + step


async def _preview(symbol: str, model: StrategyModel) -> dict:
    """One calculation per coin, algo and candle, shared by everyone looking at it."""
    key = (symbol, model.strat_id)
    held = _results.get(key)
    if held and time.time() < held[0]:
        _results.move_to_end(key)
        return held[1]
    if key not in _running:
        async def work() -> dict:
            body, fresh = await preview(symbol, model)
            _results[key] = (_next_close(model.timeframe) + SETTLE if fresh else time.time() + RETRY_TTL, body)
            _results.move_to_end(key)
            while len(_results) > MAX_RESULTS:
                _results.popitem(last=False)
            return body
        task = _running[key] = asyncio.ensure_future(work())
        task.add_done_callback(lambda done: (_running.pop(key, None), done.cancelled() or done.exception()))
    return await asyncio.shield(_running[key])


@router.get("/algo")
async def get_algo(request: Request, symbol: str = "", algo: str = ""):
    await _gate(request)
    model = catalog().get(algo)
    if model is None:
        raise HTTPException(404, "Unknown algo.")
    if len(symbol) > 40 or not market_data.SYMBOL_RE.fullmatch(symbol):
        raise HTTPException(404, "Unknown symbol. Only active Binance spot USDT pairs are available.")
    strategy = await asyncio.to_thread(_official, symbol, algo) if symbol in ("BTCUSDT", "ETHUSDT") else None
    if strategy is not None:
        body = {**published(strategy), "missing": None}
        entries = [x["entry_t"] for x in body["trades"]] + ([body["open"]["entry_t"]] if body["open"] else [])
        body["since"] = min(entries) if entries else None
        due = _next_close(model.timeframe) + PUBLISHED_SETTLE
    else:
        try:
            body = await _preview(symbol, model)
            held = _results.get((symbol, algo))
            due = held[0] if held else time.time() + RETRY_TTL
        except market_data.UnknownSymbol:
            raise HTTPException(404, "Unknown symbol. Only active Binance spot USDT pairs are available.")
        except market_data.UpstreamError:
            raise HTTPException(503, market_data.UNAVAILABLE, headers={"Retry-After": "10"})
    return {"symbol": symbol, "algo": _describe(model), "source": "preview" if strategy is None else "published", **body,
            "trades": [{**x, "reason": reason_text(x["reason"])} for x in body["trades"]], "summary": summary(body["trades"]),
            # When to ask again, as a wait: the browser's own clock may be wrong.
            "refresh_in": round(max(1.0, due - time.time()) + 1, 1)}
