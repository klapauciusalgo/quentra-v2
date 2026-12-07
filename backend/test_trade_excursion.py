import numpy as np

from trade_excursion import trade_excursion, TF_MS

BAR = 30 * 60 * 1000
T0 = 1_767_225_600_000  # 2026-01-01 00:00 UTC


def candles(rows):
    ts = np.array([T0 + i * BAR for i in range(len(rows))], dtype=np.int64)
    high, low, close = (np.array([r[k] for r in rows], float) for k in range(3))
    return ts, high, low, close


def t(**kw):
    base = {"trade_no": 1, "status": "CLOSED", "side": "LONG", "entry_time": "2026-01-01 00:00:00",
            "entry_price": 100.0, "position_size": 1.0}
    base.update(kw)
    return base


def test_long_runup_then_giveback_is_a_drawdown_even_when_trade_wins():
    # entry at close of bar 0 (100); rallies to 110, closes out at 101
    ts, h, l, c = candles([(100, 100, 100), (106, 99, 105), (111, 104, 110), (110, 100.5, 101)])
    net = (0.01 - 0.0018) * 100
    ex = trade_excursion(t(exit_time="2026-01-01 01:30:00", exit_price=101.0, net_return_pct=net,
                           exit_reason="Structure_Exit"), ts, h, l, c, TF_MS["30m"])
    assert ex["bars"] == 3
    assert abs(ex["mae_pct"] - -1.0) < 1e-9
    assert abs(ex["mfe_pct"] - 11.0) < 1e-9
    peak = 1 + (0.10 - 0.0009)
    assert abs(ex["mtm_dd_pct"] - round(((1 + (0.005 - 0.0009)) / peak - 1) * 100, 4)) < 1e-9


def test_stop_exit_never_counts_prices_beyond_the_fill():
    ts, h, l, c = candles([(100, 100, 100), (101, 90, 92)])
    net = (-0.05 - 0.0018) * 100
    ex = trade_excursion(t(exit_time="2026-01-01 00:30:00", exit_price=95.0, net_return_pct=net,
                           exit_reason="Stop_Loss"), ts, h, l, c, TF_MS["30m"])
    assert abs(ex["mae_pct"] - -5.0) < 1e-9
    assert abs(ex["mtm_dd_pct"] - round(net, 4)) < 1e-6


def test_short_partial_take_profit_and_position_size():
    ts, h, l, c = candles([(100, 100, 100), (100, 95, 96), (101, 96, 100.5), (100, 99.8, 99.8)])
    # 30% covered at 96 (+4%), rest closed at break-even stop 99.8 (+0.2%), half size
    price_ret = 0.3 * 0.04 + 0.7 * 0.002
    net = 0.5 * (price_ret - 0.0018) * 100
    ex = trade_excursion(t(side="SHORT", exit_time="2026-01-01 01:30:00", exit_price=99.8, net_return_pct=net,
                           exit_reason="Fast_Breakeven", partial_taken=True, partial_exit_price=96.0,
                           partial_position_pct=30.0, position_size=0.5), ts, h, l, c, TF_MS["30m"])
    assert abs(ex["mfe_pct"] - 5.0) < 1e-9
    assert abs(ex["mae_pct"] - -1.0) < 1e-9
    # peak at the partial fill (96), trough when price spikes to 101 on the 70% left
    peak = 1 + 0.5 * (0.012 + 0.7 * 0.04 - 0.0009)
    trough = 1 + 0.5 * (0.012 + 0.7 * -0.01 - 0.0009)
    assert abs(ex["mtm_dd_pct"] - round((trough / peak - 1) * 100, 4)) < 1e-9


def test_uncovered_or_open_trades_are_skipped():
    ts, h, l, c = candles([(100, 100, 100), (101, 99, 100)])
    assert trade_excursion(t(status="OPEN", exit_time=None, exit_price=0), ts, h, l, c, BAR) is None
    assert trade_excursion(t(exit_time="2026-01-02 00:00:00", exit_price=100, net_return_pct=0), ts, h, l, c, BAR) is None
