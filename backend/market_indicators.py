"""EMA 25/50/111 and RSI 14 on five timeframes for the Screener (pure functions, no I/O).

Per coin and timeframe only a small state is kept: the averages up to the last closed bar. The
running bar is always the current price, so a value moves with every price refresh and needs new
candles only when a bar closes. Formulas are those of the charts: an EMA starts from the simple
average of its first bars, the RSI uses Wilder's smoothing.
"""
from __future__ import annotations

import json
import math
from typing import Any, NamedTuple, Optional

TIMEFRAMES = ("30m", "1h", "4h", "1d", "1w")
EMA_PERIODS = (25, 50, 111)
SEED_BARS = 500          # the start of a 111-bar EMA has faded to about 0.01% by then
RSI_PERIOD = 14
MAX_AGE = 999


# ----------------------------------------------------------------------- RSI
class RsiState(NamedTuple):
    """Wilder averages after `changes` price changes."""
    changes: int
    gain: float
    loss: float
    close: float


def rsi_step(state: RsiState, close: float) -> RsiState:
    """One more bar, exactly as calculateRsiData in frontend/src/components/TradingChart.jsx."""
    n = state.changes + 1
    delta = close - state.close
    up, down = max(delta, 0.0), max(-delta, 0.0)
    if n <= RSI_PERIOD:
        return RsiState(n, state.gain + up / RSI_PERIOD, state.loss + down / RSI_PERIOD, close)
    return RsiState(n, (state.gain * (RSI_PERIOD - 1) + up) / RSI_PERIOD,
                    (state.loss * (RSI_PERIOD - 1) + down) / RSI_PERIOD, close)


def rsi_value(state: Optional[RsiState]) -> Optional[float]:
    if state is None or state.changes < RSI_PERIOD:
        return None
    if state.loss == 0:
        return 100.0
    return round(100 - 100 / (1 + state.gain / state.loss), 4)


# ----------------------------------------------------------------------- EMA
class Ema(NamedTuple):
    """`value` is the running sum until `count` reaches the period, then the average."""
    count: int = 0
    value: float = 0.0
    side: int = 0                 # last closed bar: 1 above its EMA, -1 below, 0 none yet
    age: Optional[int] = None     # closed bars since the price changed sides; None: never seen


def _side(close: float, average: float, before: int) -> int:
    return 1 if close > average else -1 if close < average else before  # touching is not crossing


def ema_step(state: Ema, close: float, period: int) -> Ema:
    count = state.count + 1
    if count < period:
        return Ema(count, state.value + close)
    if count == period:
        value = (state.value + close) / period
    else:
        value = state.value + 2 / (period + 1) * (close - state.value)
    side = _side(close, value, state.side)
    if state.side and side != state.side:
        age: Optional[int] = 0
    else:
        age = None if state.age is None else min(state.age + 1, MAX_AGE)
    return Ema(count, value, side, age)


# ------------------------------------------------------------------ per frame
class Frame(NamedTuple):
    """One coin on one timeframe. Immutable, so threads can read it."""
    bar: int                      # open time of the running bar; everything below ends before it
    rsi: Optional[RsiState]
    emas: tuple


def advance(old: Optional[Frame], bars: list[tuple[int, float]]) -> Optional[Frame]:
    """Add closes [(open time, close)], ascending. The last one is the running bar: it is not
    added but marks where to go on. With `old`, bars it already contains are skipped."""
    if not bars:
        return old
    rsi, emas = (old.rsi, old.emas) if old else (None, (Ema(),) * len(EMA_PERIODS))
    for opened, close in bars[:-1]:
        if old and opened < old.bar:
            continue
        rsi = RsiState(0, 0.0, 0.0, close) if rsi is None else rsi_step(rsi, close)
        emas = tuple(ema_step(e, close, n) for e, n in zip(emas, EMA_PERIODS))
    return Frame(max(bars[-1][0], old.bar if old else 0), rsi, emas)


def snapshot(frame: Frame, price: float) -> list:
    """[distance to EMA 25, 50, 111 in %, bars since the cross 25, 50, 111, RSI] at `price`.

    A distance is None while the coin has too few bars for that EMA. Its sign is always the exact
    side: a gap too small for three decimals is shown as 0.001. Bars since the cross: 0 is the
    running bar, None means no cross within the bars that were read."""
    distances, ages = [], []
    for state, period in zip(frame.emas, EMA_PERIODS):
        live = ema_step(state, price, period)
        if live.count < period:
            distances.append(None)
            ages.append(None)
            continue
        gap = (price / live.value - 1) * 100
        shown = round(gap, 3)
        if not shown and price != live.value:
            shown = math.copysign(0.001, price - live.value)
        distances.append(shown)
        ages.append(live.age)
    rsi = rsi_value(rsi_step(frame.rsi, price)) if frame.rsi else None
    return [*distances, *ages, None if rsi is None else round(rsi, 1)]


def parse_closes(raw: bytes) -> list[tuple[int, float]]:
    """[(open time in seconds, close)] ascending from a klines answer; bad closes are left out."""
    bars: dict[int, float] = {}
    for row in json.loads(raw):
        close = _positive(row[4])
        if close is not None:
            bars[int(row[0]) // 1000] = close
    return sorted(bars.items())


def _positive(value: Any) -> Optional[float]:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) and out > 0 else None
