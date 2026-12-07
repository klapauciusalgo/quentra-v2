# Close-based trailing stop on the existing algorithms, Dec 2026

Question: which existing algorithms would benefit from the trailing stop used by Aurelis Short
(stop = best close since entry ± trail, only tightening, effective next candle)?

`tlib.py` is a generic engine-exact simulator for the swing-breakout algorithms. It reproduces every BTC
ledger exactly (Elaris 130, Aurelis 113, Orvane 154, Tessara 126, Noxara 110, Velora 139, Sorevia 107
trades, identical returns) and the ETH ledgers to within one early trade. Returns are static per trade and
compounded (the app's method). Not tested: Novera/Kairon (MA-squeeze model with a 20% target and MA force
close), Mavora (weekly regime, always in the market), Orvane VT (same signals as Orvane).

`sweep.py` (trail 3–30%) and the neighbourhood check:
- Long algorithms (Elaris, Aurelis, Orvane, Tessara): tight trails (3–10%) cut total return by 50–90% on BTC
  and ETH; wide trails (≥15–25%) rarely trigger and change nothing. They earn from runners with deep
  pullbacks, so a trail cuts the winners. Not recommended.
- Short algorithms (Noxara, Velora, Sorevia): single values look better (Noxara 5%, Velora 3%) but the
  neighbouring values disagree (e.g. Velora 2% −23% vs 3% +43% on BTC; Noxara 4% IS −12% vs 5% +8%):
  noise, not a robust effect. On ETH every trail reduces losses, but all three still lose money there.
- Conclusion: do not add the trailing stop to any existing algorithm. Separate finding: Noxara, Velora and
  Sorevia lose money on ETH since 2020 (−38%, −74%, −34%) with or without a trail.
