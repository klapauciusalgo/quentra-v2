"""Signal Radar: how close every algo is to entering, and how close every open
position is to exiting, using the same rules as the live engine.

Entry rules evaluated (see live_signal_engine.on_kline_closed):
  * SMC algos: candle CLOSE crosses the entry swing level (LONG above /
    SHORT below) while the regime filter and the structure confluence hold.
  * MA-squeeze algos (Novera, Kairon): close inside the band just above both
    30M MAs, MA spread and ATR small, 1H regime (and 4H for Novera).
  * Weekly MA55 (Mavora): weekly close crosses the MA55.
Exit rules: stop loss / take profit (touched intrabar), structural exit
(candle close), MA force close (close), weekly regime flip (weekly close).

Proximity is measured in ATR of the algo's own timeframe so a 30M and a 4H
algo are comparable; percentages and prices are reported for display.
"""

from __future__ import annotations

import time
from collections import deque
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

TF_SECONDS = {"30m": 1800, "1h": 3600, "4h": 14400, "1d": 86400, "1w": 604800}
# Proximity tiers in ATR of the algo timeframe (wider -> earlier warning).
TIERS = (("tight", 0.5), ("normal", 1.0), ("early", 2.0))
TIER_RANK = {"early": 1, "normal": 2, "tight": 3}
RESET_ATR = 4.0  # a setup re-arms only after moving this far away
SQUEEZE_IDS = ("pippo-30m-new-gen", "pippo-30m-grd")
REGIME_TEXT = {
    "4h_sma111": "4H close above SMA111",
    "4h_sma111_and_1h_ema50": "4H close above SMA111 and 1H close above EMA50",
    "weekly_ma55_and_4h_sma111": "Weekly close below MA55 and 4H close below SMA111",
    "weekly_ma55": "Weekly close below MA55",
    "weekly_ma55_close": "Weekly close vs MA55",
    "weekly_bear_4h_1h_quality": "Early bear market (weekly, 4H, 1H bearish; not overextended)",
}


def _iso(epoch_s: float) -> str:
    return datetime.fromtimestamp(epoch_s, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _open_s(df: pd.DataFrame) -> int:
    if "timestamp" in df.columns:
        return int(df["timestamp"].iloc[-1]) // 1000
    return int(df["time"].iloc[-1])


def atr(df: Optional[pd.DataFrame], n: int = 14) -> Optional[float]:
    if df is None or len(df) < n + 1:
        return None
    h, l, c = (df[k].astype(float).to_numpy() for k in ("high", "low", "close"))
    pc = np.r_[np.nan, c[:-1]]
    tr = np.nanmax(np.vstack([h - l, np.abs(h - pc), np.abs(l - pc)]), axis=0)
    value = float(np.nanmean(tr[-n:]))
    return value if np.isfinite(value) and value > 0 else None


def tier_for(distance_atr: Optional[float]) -> Optional[str]:
    if distance_atr is None:
        return None
    for name, limit in TIERS:
        if distance_atr <= limit:
            return name
    return None


def _proximity(price: float, level: float, side_needs_above: bool, atr_value: Optional[float]) -> dict:
    """Signed gap from price to a level; negative gap means the level is already passed."""
    gap = (level - price) if side_needs_above else (price - level)
    return {
        "distance_pct": round(gap / price * 100.0, 3) if price else None,
        "distance_atr": round(max(gap, 0.0) / atr_value, 3) if atr_value else None,
        "passed": gap <= 0,
    }


def _next_close(df: Optional[pd.DataFrame], tf: str) -> Optional[str]:
    if df is None or df.empty or tf not in TF_SECONDS:
        return None
    # last buffered bar is closed; the forming bar closes one interval later
    return _iso(_open_s(df) + 2 * TF_SECONDS[tf])


def _last(df, col, default=None):
    if df is None or df.empty or col not in df.columns:
        return default
    value = df[col].iloc[-1]
    return float(value) if value == value else default


# ---------------------------------------------------------------- entries
def _entry_smc(model, buffers, macro, price) -> dict:
    tf = model.timeframe
    df = buffers.get(tf)
    level = float(model.next_entry_trigger or 0.0)
    long = model.direction == "LONG"
    a = atr(df, 14)
    prev_close = _last(df, "close")
    regime_rule = model.config.get("regime", "")
    detail = getattr(model, "regime_detail", None)
    regime_conditions = (
        [{"code": f"regime_{d['code']}", "label": d["label"], "ok": bool(d["ok"])} for d in detail]
        if detail else
        [{"code": "regime", "label": REGIME_TEXT.get(regime_rule, "Regime filter"), "ok": bool(model.regime_ok)}]
    )
    donchian = model.config.get("entry") == "donchian"
    conditions = regime_conditions + ([] if donchian else [
        {"code": "confluence", "label": "Entry swing differs from major swing (structure confluence)",
         "ok": bool(model.entry_confluence_ok)},
    ])
    needs = f"{tf.upper()} close {'above' if long else 'below'}"
    if donchian:
        needs += f" the {int(model.config.get('entry_hours', 48))}-hour high"
    out = {"kind": "breakout" if long else "breakdown", "level": round(level, 2) if level else None,
           "needs": needs, "conditions": conditions}
    if not level or not price:
        return out | {"state": "unavailable"}
    prox = _proximity(price, level, long, a)
    # The engine requires the previous close on the other side of the level.
    level_spent = prev_close is not None and ((prev_close > level) if long else (prev_close < level))
    out |= prox | {"level_spent": level_spent, "touched": prox["passed"] and not level_spent}
    if level_spent:
        out["state"] = "watching"
        out["note"] = "Price already closed beyond this level; waiting for a new swing level"
    elif all(c["ok"] for c in conditions):
        out["state"] = "armed"
    else:
        out["state"] = "blocked"
    return out


def _entry_squeeze(model, buffers, macro, price) -> dict:
    cfg = model.config
    d30, d1h = buffers.get("30m"), buffers.get("1h")
    m25, m50 = _last(d30, "MA25"), _last(d30, "MA50")
    out = {"kind": "ma_squeeze", "needs": "30M close inside entry band"}
    if not m25 or not m50 or not price:
        return out | {"state": "unavailable", "conditions": []}
    entry_dist = float(cfg.get("entry_dist", 0.008))
    band_low = max(m25, m50)
    band_high = min(m25, m50) * (1 + entry_dist)
    spread = abs(m25 - m50) / m50
    a = atr(d30, 14)
    atr_ratio = a / price if a else None
    c1h, m25h, m50h = _last(d1h, "close"), _last(d1h, "MA25"), _last(d1h, "MA50")
    rd = float(cfg.get("regime_dist_1h", 0.015))
    reg1h = bool(c1h and m25h and m50h and c1h > m25h and c1h > m50h
                 and (c1h - m25h) / m25h < rd and (c1h - m50h) / m50h < rd)
    conditions = [
        {"code": "spread", "label": f"30M MA25/MA50 spread below {cfg.get('spread_max', 0.0015) * 100:.2f}% (now {spread * 100:.2f}%)",
         "ok": spread < float(cfg.get("spread_max", 0.0015))},
        {"code": "atr", "label": f"30M ATR below {cfg.get('atr_max', 0.01) * 100:.1f}% of price (now {atr_ratio * 100:.2f}%)" if atr_ratio else "30M ATR filter",
         "ok": bool(atr_ratio is not None and atr_ratio <= float(cfg.get("atr_max", 0.01)))},
        {"code": "regime_1h", "label": f"1H close above MA25/MA50 and within {rd * 100:.1f}% of both", "ok": reg1h},
    ]
    if model.strat_id == "pippo-30m-new-gen":
        conditions.append({"code": "regime_4h", "label": "4H close above SMA111", "ok": bool(macro.get("is_4h_bullish"))})
    if band_high <= band_low:
        return out | {"state": "blocked", "conditions": conditions, "level": round(band_low, 2),
                      "band": [round(band_low, 2), round(band_high, 2)], "distance_pct": None, "distance_atr": None,
                      "note": "Entry band is empty while the MAs are this far apart"}
    if price < band_low:
        level, prox = band_low, _proximity(price, band_low, True, a)
    elif price > band_high:
        level, prox = band_high, _proximity(price, band_high, False, a)
    else:
        level, prox = price, {"distance_pct": 0.0, "distance_atr": 0.0, "passed": True}
    conditions.insert(0, {"code": "band", "label": f"Close between {band_low:,.2f} and {band_high:,.2f}",
                          "ok": band_low < price < band_high})
    non_price_ok = all(c["ok"] for c in conditions if c["code"] != "band")
    return out | prox | {"level": round(level, 2), "band": [round(band_low, 2), round(band_high, 2)],
                         "conditions": conditions, "state": "armed" if non_price_ok else "blocked",
                         "met": sum(c["ok"] for c in conditions), "total": len(conditions)}


def _entry_weekly(model, buffers, macro, price) -> dict:
    df = buffers.get("1w")
    ma55 = _last(df, "MA55")
    out = {"kind": "regime_flip", "needs": "Weekly close above", "conditions": []}
    if not ma55 or not price:
        return out | {"state": "unavailable"}
    prox = _proximity(price, ma55, True, atr(df, 14))
    return out | prox | {"level": round(ma55, 2), "state": "armed", "touched": prox["passed"]}


# ---------------------------------------------------------------- exits
def _exit_candidates(model, buffers, macro, price) -> List[dict]:
    long = model.direction == "LONG"
    tf = model.timeframe
    df = buffers.get(tf)
    a = atr(df, 14)
    out = []

    def add(kind, label, level, needs, adverse, by_close):
        if not level:
            return
        prox = _proximity(price, float(level), not long if adverse else long, a)
        out.append({"kind": kind, "label": label, "level": round(float(level), 2), "needs": needs,
                    "adverse": adverse, "by_close": by_close, **prox})

    if model.config.get("execution") == "weekly_ma55_regime":
        add("regime_flip", "Weekly MA55 flip", _last(df, "MA55"),
            f"Weekly close {'below' if long else 'above'}", True, True)
        return out
    if model.current_sl:
        add("stop", "Trailing stop" if (model.active_ticket or {}).get("trailing_active") else "Breakeven stop" if model.be_active else "Stop loss", model.current_sl,
            "Price touches", True, False)
    if model.target_tp:
        add("target", "Take profit", model.target_tp, "Price touches", False, False)
    if model.strat_id in SQUEEZE_IDS:
        d30 = buffers.get("30m")
        m25, m50 = _last(d30, "MA25"), _last(d30, "MA50")
        if m25 and m50:
            add("force_close", "MA force close", min(m25, m50) * (1 - float(model.config.get("fc_dist", 0.005))),
                "30M close below", True, True)
    elif getattr(model, "trade_mode", "normal") == "strong_bull" and model.config.get("strong_bull"):
        # Strong-bull trades ignore the structural floor and exit on the daily SMA50.
        add("daily_sma50", "Daily SMA50 exit", macro.get("sma50_1d"), "Daily close below", True, True)
    elif model.structural_floor and model.exit_confluence_ok:
        label = (f"{int(model.config.get('floor_hours', 168))}-hour low exit"
                 if model.config.get("entry") == "donchian" else "Structural exit")
        add("structure", label, model.structural_floor,
            f"{tf.upper()} close {'below' if long else 'above'}", True, True)
    return out


def evaluate_model(model, buffers: Dict[str, pd.DataFrame], macro: dict, price: float) -> dict:
    tf = str(model.timeframe).lower()
    base = {"strategy_id": model.strat_id, "strategy_name": model.name, "timeframe": tf,
            "direction": model.direction, "side": "BUY" if model.direction == "LONG" else "SELL",
            "next_check": _next_close(buffers.get(tf), tf)}
    if model.position_status == "OPEN":
        cands = _exit_candidates(model, buffers, macro, price)
        risk = [c for c in cands if c["adverse"]]
        nearest = min(risk, key=lambda c: c["distance_atr"] if c["distance_atr"] is not None else 1e9) if risk else None
        target = next((c for c in cands if not c["adverse"]), None)
        entry = float(model.entry_price or 0)
        pnl = ((price - entry) if model.direction == "LONG" else (entry - price)) / entry * 100 if entry and price else None
        return base | {"mode": "exit", "entry_price": entry, "floating_pnl_pct": round(pnl, 3) if pnl is not None else None,
                       "position_size": float(getattr(model, "position_size", 1.0) or 1.0),
                       "nearest_exit": nearest, "target": target, "exits": cands,
                       "tier": tier_for(nearest["distance_atr"]) if nearest else None}
    if model.config.get("execution") == "weekly_ma55_regime":
        if model.config.get("mode") != "long_only":
            return base | {"mode": "entry", "state": "unavailable", "note": "Always positioned (long/short regime)"}
        entry = _entry_weekly(model, buffers, macro, price)
    elif model.strat_id in SQUEEZE_IDS:
        entry = _entry_squeeze(model, buffers, macro, price)
    else:
        entry = _entry_smc(model, buffers, macro, price)
    tier = tier_for(entry.get("distance_atr")) if entry.get("state") in ("armed", "blocked") else None
    return base | {"mode": "entry"} | entry | {"tier": tier}


_CALIBRATION: Optional[dict] = None


def calibration() -> dict:
    """Historical trigger rates per tier (research/quant-2026-12/radar_calibration.py)."""
    global _CALIBRATION
    if _CALIBRATION is None:
        import json
        import os

        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "radar_calibration.json")
        try:
            with open(path) as f:
                _CALIBRATION = json.load(f)
        except (OSError, ValueError):
            _CALIBRATION = {}
    return _CALIBRATION


def _history(sym: str, row: dict) -> Optional[dict]:
    if row.get("mode") != "entry" or row.get("state") != "armed" or not row.get("tier"):
        return None
    cal = calibration()
    stats = cal.get("algos", {}).get(row["strategy_id"], {}).get(sym, {}).get(row["tier"])
    if not stats or stats.get("hit_rate") is None:
        return None
    return {"hit_rate": stats["hit_rate"], "samples": stats["n"], "horizon_candles": cal.get("horizon_candles")}


def build_radar(engine, symbols=("BTCUSDT", "ETHUSDT")) -> dict:
    assets = {}
    for sym in symbols:
        price = float(engine.get_last_price(sym) or 0.0)
        buffers = engine.get_candle_buffers(sym)
        macro = engine.get_macro_state(sym)
        rows = [evaluate_model(m, buffers, macro, price) for m in engine.get_models(sym).values()]
        for row in rows:
            row["history"] = _history(sym, row)
        assets[sym] = {"price": price,
                       "entries": [r for r in rows if r["mode"] == "entry"],
                       "exits": [r for r in rows if r["mode"] == "exit"]}
    return {"generated_at": _iso(time.time()), "tiers": dict(TIERS), "assets": assets}


# ---------------------------------------------------------------- alerts
class RadarTracker:
    """Hysteresis alerts: one event per setup per tier improvement, re-armed
    only after the price moves RESET_ATR away, the level changes, or the
    setup disappears. Algos sharing a level form one setup."""

    def __init__(self, maxlen: int = 200):
        self.events: deque = deque(maxlen=maxlen)
        self._state: Dict[str, dict] = {}
        # The first evaluation after start only records what is already near,
        # so a backend restart does not re-alert every existing setup.
        self._primed = False

    @staticmethod
    def _groups(radar: dict) -> Dict[str, dict]:
        groups: Dict[str, dict] = {}
        for sym, asset in radar["assets"].items():
            for row in asset["entries"]:
                if row.get("state") != "armed" or row.get("distance_atr") is None or not row.get("level"):
                    continue
                key = f"ENTRY:{sym}:{row['direction']}:{row['timeframe']}:{row['kind']}:{row['level']:.2f}"
                g = groups.setdefault(key, {"mode": "entry", "asset": sym, "level": row["level"], "side": row["side"],
                                            "direction": row["direction"], "timeframe": row["timeframe"],
                                            "needs": row.get("needs"), "kind": row["kind"], "algos": [],
                                            "distance_atr": row["distance_atr"], "distance_pct": row.get("distance_pct")})
                g["algos"].append({"id": row["strategy_id"], "name": row["strategy_name"]})
            for row in asset["exits"]:
                n = row.get("nearest_exit")
                if not n or n.get("distance_atr") is None:
                    continue
                key = f"EXIT:{sym}:{row['strategy_id']}:{n['kind']}:{n['level']:.2f}"
                groups[key] = {"mode": "exit", "asset": sym, "level": n["level"], "side": row["side"],
                               "direction": row["direction"], "timeframe": row["timeframe"], "needs": n["needs"],
                               "kind": n["kind"], "label": n["label"],
                               "algos": [{"id": row["strategy_id"], "name": row["strategy_name"]}],
                               "distance_atr": n["distance_atr"], "distance_pct": n.get("distance_pct")}
        return groups

    def update(self, radar: dict, now: Optional[float] = None) -> List[dict]:
        now = time.time() if now is None else now
        groups = self._groups(radar)
        emitted = []
        for key, g in groups.items():
            tier = tier_for(g["distance_atr"])
            st = self._state.setdefault(key, {"alerted": None})
            st["algos"] = [a["id"] for a in g["algos"]]
            if g["distance_atr"] > RESET_ATR:
                st["alerted"] = None
                continue
            if tier and (st["alerted"] is None or TIER_RANK[tier] > TIER_RANK[st["alerted"]]):
                st["alerted"] = tier
                emitted.append(self._event("EXIT_NEAR" if g["mode"] == "exit" else "ARMED", key, g, tier, now))
        for key in list(self._state):
            if key in groups:
                continue
            st = self._state.pop(key)
            if st.get("alerted") and key.startswith("ENTRY:") and not self._entered(radar, key, st.get("algos", [])):
                emitted.append({"type": "RADAR_EVENT", "event": "ARMED_CANCELLED", "event_key": f"CANCEL:{key}:{int(now)}",
                                "setup_key": key, "event_time": _iso(now), "asset": key.split(":")[1],
                                "level": float(key.rsplit(":", 1)[1]), "algos": [{"id": a} for a in st.get("algos", [])]})
        if not self._primed:
            self._primed = True
            return []
        self.events.extend(emitted)
        return emitted

    @staticmethod
    def _entered(radar: dict, key: str, algo_ids: List[str]) -> bool:
        """A vanished entry setup whose algo now holds a position triggered: no cancel alert."""
        sym = key.split(":")[1]
        open_ids = {r["strategy_id"] for r in radar["assets"].get(sym, {}).get("exits", [])}
        return any(a in open_ids for a in algo_ids)

    @staticmethod
    def _event(kind, key, g, tier, now):
        return {"type": "RADAR_EVENT", "event": kind, "event_key": f"{kind}:{key}:{tier}", "setup_key": key,
                "event_time": _iso(now), "tier": tier, **{k: g[k] for k in (
                    "asset", "level", "side", "direction", "timeframe", "needs", "kind", "algos",
                    "distance_atr", "distance_pct")}, **({"label": g["label"]} if "label" in g else {})}

    def recent(self, limit: int = 50) -> List[dict]:
        return list(self.events)[-limit:][::-1]
