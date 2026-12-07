# Aurelis (pippo-30m-alpha) improvement study, Dec 2026

Goal: win both when BTC rallies and when it falls (calendar-year return vs buy & hold).

## Method
- `alib.py` reproduces LiveSignalEngine exactly: 137/137 BTC trades, identical returns.
  Note: the engine's exit confluence compares the major swing **top** with the exit swing
  **bottom** (practically always true); `../quant-2026-12/smc.py` compares bottoms, so its
  exit filter was stricter than the engine's (this also affected the Elaris study's figures).
- Per-trade parameters fixed at entry (stop, breakeven, size, exit mode) to test regime-adaptive logic.
- Mark-to-market equity, fee 0.09%/side, IS 2020–2023 for selection, OOS 2024–2026-12 for checking,
  ETH as an out-of-asset check. Leveraged variants pay Binance perp funding on the full notional.

## Findings
1. Diagnosis: Aurelis is in the market only 36–56% of bull years; the moves it misses while flat
   (+26% in 2020, +36% in 2023) explain most of the gap to BTC. The same flat time saves it in bear years.
2. One-factor (`grid.py`): exit swing 96→192 is the best single change on BTC; looser breakeven/stop alone hurt.
3. Regime-adaptive (`grid.py`, 1,296 runs): in bull mode the best exit is "daily close < SMA50".
4. Leverage in bull mode (`grid2.py`, `finalists.py`): 1.5× beats BTC in 7/7 years **before** funding;
   after funding (≈11%/yr BTC, much higher in 2021) Calmar falls back to baseline with deeper drawdowns. Rejected.
5. Robustness (`robust.py`): D200 / golden-cross / weekly-MA55 bull modes overfit — none beat the baseline
   on BTC and ETH in both IS and OOS (ETH OOS got worse).
6. Strict bull mode (`strict.py`, `mom_sens.py`): price > daily SMA200 **and** 90-day return > +20%
   is the only definition that holds on both assets in IS and OOS, and is stable across thresholds 10–30%.

## Recommended: Aurelis v2
- Normal mode (unchanged): 36-bar breakout, 4H SMA111 + 1H EMA50, 5% stop, BE +3% → +0.2%, exit on 96-bar floor.
- Strong-bull mode (decided at entry: daily close > SMA200 and 90-day return > +20%):
  no breakeven, 15% stop, exit when the daily close is below the daily SMA50 (no 96-bar floor exit).

| | BTC now | BTC v2 | ETH now | ETH v2 |
|---|---|---|---|---|
| Total 2020–2026 | +1,315% | +2,079% | +2,192% | +4,082% |
| MTM max DD | −38.7% | −29.8% | −45.8% | −48.7% |
| Calmar IS / OOS | 1.59 / 0.89 | 2.41 / 1.35 | 2.24 / 0.59 | 3.31 / 0.59 |
| Years beating B&H | 3 / 7 | 4 / 7 | 4 / 7 | 4 / 7 |

A 1× long-only algo that is flat part of the time did not beat BTC in 2020, 2023 or 2024 in any robust variant.
