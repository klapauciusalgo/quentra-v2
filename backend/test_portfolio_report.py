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


def test_daily_lists_each_order_once_with_partial_fills_merged():
    t = 1796083200000  # 2026-12-01T00:00Z = 07:00 WIB
    fills = [
        {"time": t + 3000, "oid": 2, "coin": "ETH", "dir": "Close Long", "side": "A", "sz": "1", "px": "2100", "closedPnl": "100", "fee": "0.5", "crossed": True},
        {"time": t + 1000, "oid": 1, "coin": "ETH", "dir": "Open Long", "side": "B", "sz": "1", "px": "2000", "closedPnl": "0", "fee": "0.4"},
        {"time": t + 1500, "oid": 1, "coin": "ETH", "dir": "Open Long", "side": "B", "sz": "1", "px": "2010", "closedPnl": "0", "fee": "0.4"},
    ]
    funding = [{"time": t + 10, "delta": {"coin": "ETH", "usdc": "-0.2"}}, {"time": t + 20, "delta": {"coin": "ETH", "usdc": "-0.1"}}]
    day = daily_pnl("2026-12", fills, funding, now_ms=t + DAY)["days"][0]
    assert [o["oid"] for o in day["orders"]] == [1, 2]          # chronological
    opened, closed = day["orders"]
    assert opened["size"] == 2 and opened["fills"] == 2 and opened["price"] == 2005 and opened["kind"] == "open"
    assert round(opened["fee"], 6) == 0.8 and opened["side"] == "BUY" and opened["algo"] is None
    assert closed["kind"] == "close" and closed["net"] == 99.5 and closed["taker"] is True and closed["side"] == "SELL"
    assert day["funding_by_coin"] == [{"coin": "ETH", "usdc": -0.30000000000000004, "payments": 2}]
    assert day["trades"] == 2


def test_daily_orders_are_labelled_with_the_algo_that_placed_them(tmp_path):
    from execution_store import ExecutionStore
    from position_api import label_daily_orders
    st = ExecutionStore(str(tmp_path / "x.db"))
    st.log("0xa", "testnet", "open", "Opened", strategy_id="pippo-30m-grd", coin="BTC", data={"mid": 1, "oid": 11})
    st.log("0xa", "testnet", "close", "Closed", strategy_id="pippo-30m-grd", coin="BTC", data={"oid": 12})
    daily = {"days": [{"orders": [{"oid": 11}, {"oid": 12}, {"oid": 13}]}]}
    label_daily_orders(daily, "0xa", "testnet", store=st)
    assert [o["algo"] for o in daily["days"][0]["orders"]] in (["Kairon", "Kairon", None], ["pippo-30m-grd", "pippo-30m-grd", None])


def test_fills_without_recorded_order_ids_are_matched_by_time_and_position(tmp_path):
    import time
    from execution_store import ExecutionStore
    from position_api import label_daily_orders
    st = ExecutionStore(str(tmp_path / "x.db"))
    now = time.time()
    st.log("0xa", "testnet", "close", "Algo exit: closed long", strategy_id="pippo-30m-grd", coin="BTC")  # logged before oids were stored
    pid = st.record_open("0xa", "testnet", "b48-1h-breakout-runner", "ETH", side="LONG", size=1.0, entry_px=2000.0,
                         engine_entry=2000.0, open_key="k1")
    ms = lambda s: int((now + s) * 1000)
    orders = [
        {"oid": 1, "coin": "BTC", "kind": "close", "dir": "Close Long", "time": ms(-1)},     # executor exit a second earlier
        {"oid": 2, "coin": "ETH", "kind": "close", "dir": "Close Long", "time": ms(5)},      # exchange stop while B48 long is open
        {"oid": 3, "coin": "ETH", "kind": "close", "dir": "Close Short", "time": ms(5)},     # wrong side -> manual
        {"oid": 4, "coin": "BTC", "kind": "open", "dir": "Open Long", "time": ms(-1)},      # no entry logged -> manual
        {"oid": 5, "coin": "BTC", "kind": "close", "dir": "Close Long", "time": ms(-600)},  # 10 min away -> manual
    ]
    label_daily_orders({"days": [{"orders": orders}]}, "0xa", "testnet", store=st)
    got = [o["algo"] for o in orders]
    assert got[0] in ("Kairon", "pippo-30m-grd") and got[1] in ("B48 Runner", "b48-1h-breakout-runner")
    assert got[2:] == [None, None, None]
    st.close_position(pid, 2100.0)
