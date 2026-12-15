"""Shared locations for the altseason pipeline.

ALTSEASON_DATA_DIR  data dir (raw klines, CoinGecko snapshot, built parquet files).
                    Default: backend/runtime/altseason_data/ (gitignored, ~140 MB).
ALTSEASON_END       last daily candle to include (YYYY-MM-DD). Default: yesterday UTC (last closed candle).
"""
import os

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
D = os.path.join(os.environ.get('ALTSEASON_DATA_DIR') or os.path.join(BACKEND, 'runtime', 'altseason_data'), '')
RESEARCH = os.path.join(HERE, 'research', '')          # frozen research tables (committed)
SEED_OUT = os.path.join(BACKEND, 'data', 'altseason.json')      # committed fallback served by the API
LIVE_OUT = os.path.join(BACKEND, 'runtime', 'altseason.json')   # daily refresh output (gitignored)


def end_date():
    env = os.environ.get('ALTSEASON_END')
    if env:
        return pd.Timestamp(env)
    return pd.Timestamp.now(tz='UTC').tz_localize(None).normalize() - pd.Timedelta(days=1)
