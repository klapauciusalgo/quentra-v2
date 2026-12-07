# Aurelis short-side assessment, Dec 2026

Question: can Aurelis also make money with short positions while it is flat?

## Method
- `slib.py`: single-account backtester, one position at a time. The long side reproduces the live
  Aurelis ledger exactly (113/113 BTC trades). The short side mirrors Aurelis: close breaks below the last
  N-bar swing low with the 4H close < SMA111 and 1H close < EMA50, exit on a close above the last M-bar
  swing high, hard stop, breakeven, take-profit, optional trailing stop. Fee 0.09%/side; shorts are
  perpetual futures and receive/pay real Binance funding. Candles: Binance 2017→Dec 2026.
- IS 2020–2023 for selection, OOS 2024–2026, ETH as an out-of-asset check.

## Findings
1. `diag.py`: with the regime known at the previous close (no look-ahead), shorting every flat bar in a
   bearish 4H/1H regime has no edge (BTC −1.9% before costs). The edge exists only in real bear markets
   (2022, 2026); in other years most of the fall happens before the regime turns.
2. `grid.py` (1,944 configs × BTC/ETH): median short profit factor < 1 on both assets; no configuration is
   profitable in IS and OOS on both assets. Adding shorts usually lowers the combined Calmar.
3. BTC only: shorts gated by the weekly close below the weekly MA55 work and are parameter-stable
   (108/108 neighbours profitable IS and OOS), but they are concentrated in a few episodes and lose most
   of their gains in sharp rebounds; a 10% trailing stop fixes much of that (`variants.py`).
4. `quality.py`: winners are early in a bear move (≈17% below D200, 30-day vol ≈47%); losers are late
   (≈27% below D200, vol ≈71%), i.e. shorting into capitulation.
5. `filter_test.py`: a quality filter chosen on IS trades only (price no more than 25% below the daily
   SMA200 and 30-day vol < 70%) holds out of sample on BTC (9 OOS trades, +6.3%/trade, combined Calmar 3.93
   vs 1.34) and still fails on ETH.

## Candidate (BTC only, not deployed)
Short when: weekly close < weekly MA55, price within 25% below the daily SMA200, 30-day vol < 70%,
4H < SMA111 and 1H < EMA50, close breaks the last 48-bar swing low. Exit on a 192-bar swing-high break,
5% stop, breakeven at −3%, 10% trailing stop, 75% target.
BTC 2020–2026 (`final.py`): 21 shorts, 43% winners, +6.2%/trade (bootstrap P(mean≤0)=0.002, but the
filter was chosen on part of the same data), total +9,709% vs +2,079% long-only, closed-trade max
drawdown unchanged at −20.9%. Small sample, one asset, filter derived post hoc on 12 IS trades: treat as
a hypothesis to paper-trade, not a proven edge.

## Correction (Dec 2026)
The account equity in `slib.bt` compounds a short's return bar by bar (`br += -(c[i]/c[i-1]-1)`), which models a
short that is re-sized every 30 minutes, not a fixed short position. That overstates short gains in fast crashes.
Per-trade returns (`tr`, used for every short-side statistic and for choosing the rules) use the correct static
formula and match the engine ledger exactly (26/26). Totals, CAGR and yearly figures quoted above for accounts
with shorts are overstated; the correct values (closed trades compounded, `corrected.py`) are:

| BTC since Jan 2020 | closed trades | incl. open short at last price |
|---|---|---|
| Aurelis long only | +2,136% | +2,136% |
| Aurelis Short alone | +205% (max DD −8.5%) | +288% |
| Long + short, one account | +6,344% (max DD −20.9%) | +8,098% |

The app's YoY tab groups closed trades by entry year; that is the reference for published numbers.
