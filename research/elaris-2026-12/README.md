# Elaris improvement study (2026-12)

Baseline = live engine config of `pippo-1h-enhanced` (1H, entry swing 16, exit swing 48, major 50,
4H close >= SMA111, SL 8%, BE +5% -> +0.2%, TP 75%, 0.18% round-trip fee). Mark-to-market metrics.
Selection on IS 2020-2023, verification on OOS 2024-2026-12, both BTC and ETH.
Replica matches the catalog's 123 BTC trades (plus one position carried over from Dec 2019).

* `elaris_study.py` - one-factor variations -> `one_factor.csv`
* `combos.py` - SL x BE x vol-target x entry-swing grid -> `combos.csv`
* `yearly.py` - per-year return / drawdown of the candidates

Result: SL 5% + BE at +4% improves IS and OOS on both assets (robust plateau SL 4-6%, BE 3.5-4.5%).
Vol targeting 40% roughly halves BTC mark-to-market drawdown at a lower CAGR.
Rejected: longer exit swing (IS-only gain), weekly MA55 filter, regime exit, D200 regime, max-hold.
