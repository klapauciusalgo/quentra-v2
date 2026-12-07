from landing_summary import build_landing_summary


def _algo(i, total, trades, typ="LONG", years=None):
    return {"id": i, "name": i.title(), "type": typ, "timeframe": "30m",
            "metrics": {"total_return_pct": total, "max_drawdown_pct": -20.0, "profit_factor": 2.0,
                        "win_rate_pct": 55.0, "total_trades": trades},
            "yearly_stats": [{"year": y, "total_return_pct": v} for y, v in (years or {}).items()],
            "trades": [{"secret": True}], "markers": [1, 2, 3]}


def test_sorted_benchmark_flags_and_featured_needs_a_real_sample():
    cat = [_algo("weekly", 1800.0, 7), _algo("aur", 2136.0, 113, years={2025: 9.2, 2026: 6.0}),
           _algo("short", -3.2, 109, "SHORT"), _algo("mid", 500.0, 80)]
    market = [{"year": 2025, "return_pct": -6.3, "ytd": False}, {"year": 2026, "return_pct": -48.1, "ytd": True}]
    out = build_landing_summary(cat, "BTCUSDT", market, {"return_pct": 532.36, "start_date": "2020-01-01"})
    assert [a["id"] for a in out["algos"]] == ["aur", "weekly", "mid", "short"]
    assert [a["beats_buy_and_hold"] for a in out["algos"]] == [True, True, False, False]
    assert out["beat_count"] == 2 and out["total"] == 4
    assert out["featured"]["id"] == "aur"  # the 7-trade weekly model is not featured
    assert out["featured"]["years"] == [
        {"year": 2025, "algo_pct": 9.2, "buy_and_hold_pct": -6.3, "ytd": False},
        {"year": 2026, "algo_pct": 6.0, "buy_and_hold_pct": -48.1, "ytd": True},
    ]
    # no trade logs or markers leak into the public summary
    assert all(set(a) >= {"id", "total_return_pct"} and "trades" not in a and "markers" not in a for a in out["algos"])


def test_missing_benchmark_does_not_claim_beats():
    out = build_landing_summary([_algo("a", 100.0, 50)], "ETHUSDT", [], None)
    assert out["beat_count"] is None and out["algos"][0]["beats_buy_and_hold"] is False

