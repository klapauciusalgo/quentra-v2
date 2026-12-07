"""Small public summary for the landing page.

Only figures that are already public (the static fallback catalog ships them):
per-algorithm totals, the asset's buy & hold over the same window, and the
year-by-year comparison for one featured algorithm. No trade logs, markers or
execution parameters.
"""
from __future__ import annotations

from typing import Iterable, Optional

# The featured algorithm must have a meaningful sample; Mavora's 7 weekly
# trades are shown in the leaderboard but are not used as the headline case.
MIN_FEATURED_TRADES = 30


def _num(value) -> Optional[float]:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if out == out else None  # drop NaN


def build_landing_summary(catalog: Iterable[dict], symbol: str, market_yearly: list, since_start: Optional[dict]) -> dict:
    algos = []
    yearly_by_id = {}
    for s in catalog or []:
        m = s.get("metrics") or {}
        total = _num(m.get("total_return_pct", s.get("total_return_pct")))
        if total is None:
            continue
        algos.append({
            "id": s.get("id"),
            "name": s.get("short_name") or s.get("name"),
            "type": s.get("type"),
            "timeframe": s.get("timeframe"),
            "total_return_pct": round(total, 2),
            "max_drawdown_pct": _num(m.get("max_drawdown_pct")),
            "profit_factor": _num(m.get("profit_factor")),
            "win_rate_pct": _num(m.get("win_rate_pct")),
            "total_trades": int(m.get("total_trades") or 0),
            "experimental": bool(s.get("experimental")),
        })
        yearly_by_id[s.get("id")] = {
            int(y["year"]): _num(y.get("total_return_pct"))
            for y in (s.get("yearly_stats") or []) if y.get("year") is not None
        }
    algos.sort(key=lambda a: a["total_return_pct"], reverse=True)

    bh = _num((since_start or {}).get("return_pct"))
    for a in algos:
        a["beats_buy_and_hold"] = bh is not None and a["total_return_pct"] > bh

    featured = next((a for a in algos if a["total_trades"] >= MIN_FEATURED_TRADES and not a["experimental"]),
                    algos[0] if algos else None)
    featured_years = []
    if featured:
        algo_years = yearly_by_id.get(featured["id"], {})
        for row in market_yearly or []:
            year = int(row["year"])
            featured_years.append({
                "year": year,
                "algo_pct": algo_years.get(year),
                "buy_and_hold_pct": _num(row.get("return_pct")),
                "ytd": bool(row.get("ytd")),
            })

    return {
        "symbol": symbol,
        "buy_and_hold": since_start,
        "algos": algos,
        "beat_count": sum(1 for a in algos if a["beats_buy_and_hold"]) if bh is not None else None,
        "total": len(algos),
        "featured": {"id": featured["id"], "name": featured["name"], "timeframe": featured["timeframe"],
                     "years": featured_years} if featured else None,
    }
