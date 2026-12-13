"""Portfolio report maths on fixture payloads (no network)."""
from portfolio_report import account_summary, daily_pnl, period_report

DAY = 86_400_000


def _pf(name, av, pnl):
    return [name, {"accountValueHistory": [[t, str(v)] for t, v in av], "pnlHistory": [[t, str(v)] for t, v in pnl], "vlm": "0"}]


def test_unified_account_value_comes_from_total_history_not_perps():
    state = {"marginSummary": {"accountValue": "0.0", "totalMarginUsed": "0.0", "totalNtlPos": "0.0"}, "withdrawable": "0.0"}
    spot = {"balances": [{"coin": "USDC", "total": "908.76057"}, {"coin": "HYPE", "total": "3"}]}
    portfolio = [_pf("day", [(1, 900.0), (2, 908.76057)], [(1, 0), (2, 0)]), _pf("perpDay", [(1, 0), (2, 0)], [(1, 0), (2, 0)])]
    acc = account_summary(state, [], spot, portfolio)
    assert acc["value"] == 908.76057 and acc["perp_equity"] == 0 and acc["spot_usdc"] == 908.76057
    # without history it falls back to perps + spot USDC
    assert account_summary(state, [], spot, [])["value"] == 908.76057


def test_period_starts_at_first_funded_point():
    pf = [_pf("allTime", [(0, 0.0), (DAY, 1000.0), (2 * DAY, 1100.0)], [(0, 0), (DAY, -50), (2 * DAY, 50)])]
    rep = period_report(pf, "allTime")
    assert rep["start_value"] == 1000.0
    assert round(rep["return_pct"], 6) == 10.0
    assert rep["series"][0]["t"] == DAY


def test_daily_counts_closed_trades_and_wins():
    t = 1796083200000  # 2026-12-01T00:00Z
    fills = [
        {"time": t + 1000, "oid": 1, "dir": "Open Long", "closedPnl": "0", "fee": "0.1"},
        {"time": t + 2000, "oid": 2, "dir": "Close Long", "closedPnl": "40", "fee": "0.1"},
        {"time": t + DAY, "oid": 3, "dir": "Close Short", "closedPnl": "-5", "fee": "0.1"},
    ]
    d = daily_pnl("2026-12", fills, [{"time": t + 5, "delta": {"usdc": "1.5"}}], now_ms=t + 2 * DAY)
    assert d["closed_trades"] == 2 and d["winning_trades"] == 1
    assert round(d["days"][0]["pnl"], 6) == round(40 - 0.2 + 1.5, 6)
    assert d["days"][5]["future"] is True


def test_daily_buckets_use_wib_days():
    # 2026-12-01 18:30 UTC = 2026-12-02 01:30 WIB -> lands on Dec 2, not Dec 1.
    t = 1796149800000
    fills = [{"time": t, "oid": 9, "dir": "Close Long", "closedPnl": "10", "fee": "0"}]
    d = daily_pnl("2026-12", fills, [], now_ms=t + DAY)
    assert d["days"][0]["pnl"] == 0 and d["days"][1]["pnl"] == 10
    # 2026-11-30 17:30 UTC = 2026-12-01 00:30 WIB -> belongs to December.
    early = [{"time": 1796059800000, "oid": 10, "dir": "Close Long", "closedPnl": "3", "fee": "0"}]
    assert daily_pnl("2026-12", early, [], now_ms=t)["days"][0]["pnl"] == 3
