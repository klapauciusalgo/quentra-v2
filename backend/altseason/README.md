# Altseason early-warning pipeline

Feeds the **Altseason** dashboard (`GET /api/altseason`, served by `backend/altseason_api.py`).

## Rule
- **WATCH:** `DOM_dlo365 > 8.48 pp` and `ASI30 < 30` and `BR200_chg30 > +4 pp` on the same daily close. An alert is the first such day after 90 quiet days.
- **CONFIRM:** a WATCH alert in the last 90 days and `ASI14_chg7 > 4`, with a 60-day cooldown.
- **HOLD:** WATCH is off today but it is less than 60 days since the last WATCH day.

Universe: top-50 Binance alts by 30-day median USD volume, re-ranked daily, delisted coins included. `BTC.D` excludes stablecoins.

## Files
| File | Role |
|---|---|
| `paths.py` | Data dir (`ALTSEASON_DATA_DIR`, default `backend/runtime/altseason_data/`) and last candle (`ALTSEASON_END`, default yesterday UTC) |
| `s01_symbols.py` … `s03b_stablecoins.py` | Bootstrap downloads: symbol universe, daily klines (Binance REST + data.binance.vision), CoinGecko snapshot, DefiLlama stablecoins |
| `s04_build_dataset.py` | Cleans and assembles the alt dataset (exclusions, USD prices, mcap proxy) |
| `s05_indices_labels.py` | Market indices (BTC.D, baskets, breadth) |
| `s10_features.py` | Point-in-time features used by the rule |
| `as_engine.py` | Research scoring engine (only for `export.py --seed`) |
| `export.py` | Builds the dashboard JSON |
| `refresh.py` | Daily job: incremental fetch → s04/s05/s10 → `export.py` |
| `research/` | Frozen research tables (episodes, validation, benchmarks, trading simulation) |

## Running
```bash
cd backend
python3 altseason/refresh.py --bootstrap   # first run on a new server (full download, ~1-2 h, no API keys)
python3 altseason/refresh.py               # daily, see ops/altseason-refresh.cron (~3 min)
python3 altseason/export.py --seed --data <research data dir>   # regenerate the committed fallback backend/data/altseason.json
```
The refresh writes `backend/runtime/altseason.json`. The API serves it when it is newer than the committed seed and picks it up without a restart.

Episodes, validation, benchmarks and the trading simulation are frozen research results and are not recomputed by the refresh.
