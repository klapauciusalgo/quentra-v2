# Aurelis (pippo-30m-alpha) on ETH: entry and regime research, Dec 2026

Simulator: `../../trailing-2026-12/tlib.py`, imported read-only through `common.py`. `validate.py` reproduces
the ledgers exactly: ETH 126/126 trades and BTC 113/113, with zero return differences. Returns are static per
trade and compounded, and years are grouped by entry year (the app's method). IS = 2020–2023, OOS = 2024–2026.

Scripts, in run order: `validate.py`, `diag.py` (writes `trades_context.csv` with the entry context of every
trade), `buckets.py`, `egrid.py` (first grid, about 110 variants, `egrid_wide.csv`), `egrid2.py` (neighbourhoods
and combinations, `egrid2_wide.csv`), `mech.py`, `finalists.py` (`finalists.csv`), `robust.py`. To view a grid,
run `show.py <wide.csv> [regex]`.

## 2026 diagnosis (ETH, 21 trades, −30.4%)
- Every 2026 entry had ETH below its weekly MA55, and 19 of 21 had ETH below its daily SMA200. BTC was below
  its weekly MA55 for all 21. All 21 used normal mode (none was strong-bull).
- Win rate was 14%: 7 full stops at −5.18%, 9 breakeven scratches at +0.02%, and the rest small. These were
  bear-market rallies that cleared the 4H SMA111 and 1H EMA50 gates, reached +3% and then reversed.
- 2022 had the same profile (19 trades, all below SMA200) and ended at +5%. So 2026 is the known weakness of a
  long breakout system in a bear market, not a new failure mode.
- Bear-regime trades were weak but still positive in IS: bucketed by ETH SMA200 or BTC weekly MA55, they
  compounded to about +47% in 2020–2023. This is why a hard macro gate costs IS return.
- No help: ETH/BTC relative strength (every rs_ma/rs_ret gate hurt badly), volatility caps and floors,
  extension caps, minimum breakout margin, and loss-streak cooldowns. Shorter entry swings (24/30) fix 2026
  but are flat in IS and hurt BTC in 2026, so they cannot be chosen on IS.

## Candidates (see finalists.csv)
| variant | ETH IS | ETH 24-25 | ETH 2026 | ETH total | ETH DD closed/MTM | n | BTC IS | BTC 24-25 | BTC 2026 | BTC total | BTC DD | n |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| base | 1945 | 195 | −30.4 | 4105 | −43.4/−48.9 | 126 | 783 | 139 | 6.0 | 2136 | −20.9 | 113 |
| mom30≥−10% | 2138 | 183 | −18.3 | 5069 | −33.6/−48.4 | 98 | 887 | 147 | 10.6 | 2599 | −16.6 | 98 |
| confirm3 | 2589 | 176 | −20.8 | 5772 | −32.4/−48.4 | 104 | 812 | 143 | 8.8 | 2315 | −18.6 | 101 |
| confirm3 + mom30≥−10% | 3022 | 141 | −12.0 | 6533 | −28.7/−48.4 | 86 | 961 | 157 | 14.2 | 3007 | −15.2 | 86 |
| BTC weekly ≥ MA55−10% (ETH only) | 1210 | 209 | +0.4 | 3965 | −25.1/−48.4 | 77 | (shared: 549 / 147 / 5.0 / 1586) | | | | | |

## Recommendations
1. **mom30 gate (shared BTC+ETH)**: enter only if the last closed daily close divided by the daily close 30
   days earlier, minus 1, is ≥ −0.10. It ranked near the top on IS alone. The plateau is −0.05 to −0.15 on both
   assets, with 0 too strict. It beats base from every start date from 2020-01 to 2021-11 on both assets.
2. **Optional, medium confidence: breakout confirmation, N=3, on top of 1.** After an entry signal at bar i
   (crossed level L = 36-bar swing high), enter at the close of bar i+3 if the closes of i+1, i+2 and i+3 are all
   above L. On ETH every N from 1 to 8 beats base in IS. On BTC only N=2–4 do. Caveat: the gain comes from
   timing and sequencing, not from dropping failed breakouts. At their original prices those failed breakouts
   were net positive. ETH 2024–25 is lower (141 vs 195). It also needs pending-signal state in the engine.
3. Not recommended as a hard rule: macro gates (ETH SMA200, own or BTC weekly MA55). They are the only filters
   that bring 2026 to about 0, but they cut ETH IS by 35–60% and hurt BTC. Reducing risk in bear regimes is
   better done through sizing or exits (the other agent's scope).
MTM DD (about −48%) does not change with any entry filter. It comes from an intra-trade drawdown, which is on
the exit side.
