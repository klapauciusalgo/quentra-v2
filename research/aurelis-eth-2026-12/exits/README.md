# Aurelis on ETH, 2026: exits / risk / sizing study (Dec 2026)

Scope: exits, stops, breakeven, strong-bull exit parameters, time stops, sizing/throttles. Entries/regime are studied
separately (../). Read-only for the app. Python: scratchpad qenv; data: klines_v4.

## Files
- `tlib.py` copy of ../../trailing-2026-12/tlib.py (only the sys.path made absolute).
- `elib.py` extension: `bt2` (= tlib.bt for longs + exit-type codes, MFE/MAE, per-trade TP/time stop, BE lock level),
  `M2(sym).sim(**params)` (stop %, ATR stop, BE trigger/lock, exit swing length, strong-bull threshold/stop/exit/BE),
  post-hoc sizing (vol target, loss streak, DD throttle), metrics, and a **sequential** MTM drawdown.
  NB: `tlib.Model.mtm_dd` overstates MTM DD (it takes the trade's highest close before checking its lows, so an early
  low is compared with a later peak): BTC baseline −45.4% there vs −30.1% sequential; ETH −48.9% both.
- `baseline.py` validation + decomposition, `yearstats.py` per-year anatomy, `mech.py` breakeven mechanism,
  `grid1.py` one-factor sweeps, `grid2.py`/`an2.py` stop × BE × lock + ATR grids, `grid3.py` exit swing × BE × stop mode,
  `robust.py`/`final.py` path robustness (300/200 runs dropping a random 10% of entry signals, same mask for both),
  `dd_where.py` drawdown location. Logs/CSVs alongside.

Metrics: compounded static closed-trade returns, fee 0.18% RT, years by entry year, IS 2020–23, OOS 2024–Dec 2026.

## Baseline (validated: ETH 126/126, BTC 113/113 ledger trades, 0 return diffs)
ETH: total +4,105%, IS +1,945%, OOS +106%, 2026 −30.4% (21 trades), closed DD −43.4%, MTM DD −48.9% (Aug 2025 → Aug 2026).
BTC: total +2,136%, IS +783%, OOS +153%, 2026 +6.0%, closed DD −20.9%, MTM DD −30.1%.

## Why ETH 2026 lost (yearstats.log, baseline.log)
- 20 of 21 trades were normal mode (−31.7%); the single strong-bull trade made +1.9%. Strong-bull mode is not the problem.
- 6 full 5% stops (−27.3% compounded), 4 structure-exit losers (−12.9%), 8 breakeven scratches (≈0), 2 small winners.
- The real cause is **no winners**: one trade > +3% (best +5.5%), vs 3–8 big winners in every other year. The stop count
  is normal (5 in 2020, 4 in 2021, 5 in 2022). 2022 is the closest analogue (no strong-bull trades, 5 stops) and was saved by 3 winners.
- Stop-outs in 2026 first ran +2.5…2.9% (MFE) then failed: just under the +3% breakeven trigger. Across all years, ETH
  normal-mode trades with MFE in (2.5%, 3%] were all losers (9/9, mean −4.6%); trades reaching 3–4% scratched.

## One-factor results (grid1.log)
Rejected: time stops (all worse), TP levels (no effect ≥50%, worse below), loss-streak and DD throttles (cut IS; the DD
throttle that helps 2026 only does so at a level never hit in IS), vol-targeted size (return and DD scale down together,
no Calmar gain), trailing via shorter structure exit (48/72), strong-bull changes (disabling it: ETH total −46%; stop
8–12%, BE, SMA20/EMA21/EMA50/SMA100 exits, max-hold all worse or noise; momentum 25–30% helps ETH OOS but hurts IS and BTC).
ATR stops (4H ATR × k): help ETH on IS and OOS but hurt BTC OOS badly (+105% vs +153%, 2026 −6% vs +6%); no gain over the
simpler fixed-stop candidates below on ETH.

## Finalists (final.log; rob_* = share of 200 random entry subsets where candidate beats baseline)
| variant | ETH IS | ETH OOS | ETH 2026 | ETH total | ETH DDc/DDm | n | rob IS/OOS/26 | BTC IS | BTC OOS | BTC 2026 | BTC total | BTC DDc/DDm | rob IS/OOS/26 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| baseline | 1945 | 106 | −30.4 | 4105 | −43/−49 | 126 | – | 783 | 153 | 6.0 | 2136 | −21/−30 | – |
| BE 2.5% | 2083 | 164 | −10.6 | 5665 | −27/−35 | 129 | .75/1/1 | 832 | 153 | 6.0 | 2254 | −21/−32 | .90/.10/.98 |
| BE 2.0% | 1927 | 151 | −15.2 | 4980 | −31/−38 | 137 | .18/.99/1 | 820 | 162 | 6.0 | 2314 | −21/−32 | .80/.90/.98 |
| exit swing 144 | 2450 | 125 | −21.0 | 5628 | −46/−52 | 113 | 1/.88/1 | 745 | 148 | 5.0 | 1992 | −22/−31 | .08/0/.02 |
| BE 2.5% + swing 144 | 2862 | 188 | +1.4 | 8443 | −30/−39 | 115 | 1/1/1 | 760 | 148 | 5.0 | 2029 | −22/−34 | .26/.09/.02 |
| BE 2.5% + swing 168 | 2323 | 185 | +0.3 | 6811 | −31/−39 | 114 | 1/1/1 | 768 | 136 | 3.1 | 1952 | −23/−34 | .44/0/0 |
| BE 2.5% + swing 192 | 2221 | 185 | +0.3 | 6518 | −31/−39 | 112 | .99/1/1 | 778 | 143 | 9.4 | 2033 | −22/−34 | .55/.05/.88 |
| BE 2.0% + swing 144 | 2877 | 174 | −3.8 | 8047 | −34/−42 | 123 | .91/1/1 | 807 | 161 | 5.0 | 2270 | −22/−34 | .73/.88/.02 |
| no breakeven | 2098 | 119 | −8.1 | 4712 | −28/−40 | 107 | .87/.66/1 | 689 | 184 | 17.8 | 2138 | −31/−39 | .04/1/1 |

## Robustness / overfitting notes
- BE 2.5%: on the IS stop×BE grid it is the best or near-best BE level for **every** stop size 3–7% on both assets.
  But its direct effect on IS trades with the same entry is negative (ETH: scratches 3 winners +18/+9/+6%, saves 4 losers;
  BTC: scratches a +18% winner, saves 2 losers); the IS gain comes from re-entries after earlier scratches (path effect),
  which the random-subset test shows is fairly systematic (ETH 75%, BTC 90%). It costs return in strong bull years
  (ETH 2020 +533% vs +590%) and pays in chop (2022, 2023, 2026). The 2026 gain (−30 → −11) is partly a threshold
  coincidence (five 2026 stop-outs had MFE 2.5–2.9%); BE 2.0% still gives −15%. Expect it to help ETH by less than shown in 2026.
- Exit swing 144 on ETH is the IS-best length in every BE/stop row of grid3 (chosen on IS, not on 2026); 120–240 all beat 96 on ETH
  IS+OOS when BE is 2–2.5%. On BTC it is consistently worse (rob 8% / 0%) → ETH-only. Plausible reason: ETH 4H ATR/price is
  ~1.3× BTC's (1.78% vs 1.35% median at entries), so a 2-day floor is too tight for ETH. Alone (BE 3%) it worsens ETH DD; with
  BE 2.5% it improves every DD measure.
- Extra cost +0.1%/trade does not change any ranking. Trade counts move little (113–137).
- MTM DD of ETH is set by the Aug 2025 → Aug 2026 slide in every variant; the candidates shrink it (−49 → −35/−39%) but do not remove it.

## Recommendations
1. Shared (BTC and ETH): normal-mode breakeven trigger +3% → **+2.5%** (stop to entry +0.2%, unchanged otherwise).
   ETH 2026 −30.4% → −10.6%, ETH total +4,105% → +5,665%, DD −43/−49 → −27/−35; BTC neutral-to-slightly positive
   (+2,136% → +2,254%, OOS unchanged, 2026 unchanged).
2. ETH-only (optional, second step): additionally exit swing 96 → **144** bars for normal-mode exits on ETH.
   ETH 2026 → +1.4%, IS +2,862%, OOS +188%, total +8,443%, DD −30/−39. Do NOT apply on BTC. Requires per-asset config.
Re-validate combined with any entry/regime change from the parallel study (exit effects are path-dependent).
