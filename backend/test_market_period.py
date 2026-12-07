import pandas as pd

from market_stats import merge_closed_daily, period_buy_and_hold

DAY = 86_400_000


def _daily(start, closes):
    t0 = int(pd.Timestamp(start, tz="UTC").value // 1_000_000)
    rows, prev = [], closes[0]
    for i, c in enumerate(closes):
        rows.append({"timestamp": t0 + i * DAY, "open": prev, "high": max(prev, c), "low": min(prev, c),
                     "close": c, "volume": 1.0})
        prev = c
    return pd.DataFrame(rows)


def test_period_buy_and_hold_starts_at_first_open_of_2020():
    df = _daily("2019-12-30", [90.0, 100.0, 110.0, 150.0])  # 2020-01-01 opens at 100
    r = period_buy_and_hold(df)
    assert r["start_date"] == "2020-01-01" and r["start_price"] == 100.0
    assert r["end_price"] == 150.0 and r["return_pct"] == 50.0 and r["as_of"] == "2020-01-02"


def test_merge_closed_daily_appends_only_newer_closed_candles():
    df = _daily("2020-01-01", [100.0, 110.0])
    last = int(df["timestamp"].iloc[-1])
    live = [
        {"time": last // 1000, "open": 1, "high": 1, "low": 1, "close": 999.0},          # already stored
        {"time": (last + DAY) // 1000, "open": 110, "high": 125, "low": 105, "close": 120.0},  # closed
        {"time": (last + 2 * DAY) // 1000, "open": 120, "high": 130, "low": 90, "close": 95.0},  # still forming
    ]
    merged = merge_closed_daily(df, live, now_ms=last + 2 * DAY + 3_600_000)
    assert list(merged["close"]) == [100.0, 110.0, 120.0]
    assert period_buy_and_hold(merged)["return_pct"] == 20.0
    assert merge_closed_daily(df, [], now_ms=0) is df
