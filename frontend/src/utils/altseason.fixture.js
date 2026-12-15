// Small /api/altseason payload for unit tests (real values from the 2026-12-14 research snapshot,
// series trimmed to a few rows).
export const ALTSEASON_FIXTURE = {
 "generated_at": "2026-12-15T01:00:00Z",
 "last_date": "2026-12-14",
 "data_source": "Binance daily, top-50 alts by 30d median volume, BTC.D ex-stablecoins (proxy)",
 "state": "OFF",
 "readiness": 0.0,
 "watch": {
  "on_now": false,
  "last_alert": "2025-06-29",
  "on_days_last30": 0,
  "cooldown_days": 90,
  "conditions": [
   {
    "key": "DOM_dlo365",
    "label": "BTC dominance above 1y low",
    "unit": "pp",
    "op": ">",
    "threshold": 8.4786,
    "value": 2.194,
    "met": false,
    "safe_range": [
     8.5,
     9.9
    ],
    "meaning": "BTC season has matured"
   },
   {
    "key": "ASI30",
    "label": "Alts beating BTC (30d)",
    "unit": "%",
    "op": "<",
    "threshold": 30,
    "value": 76,
    "met": false,
    "safe_range": [
     24,
     38
    ],
    "meaning": "Alts are still losing to BTC (capitulation)"
   },
   {
    "key": "BR200_chg30",
    "label": "USD breadth change (30d)",
    "unit": "pp",
    "op": ">",
    "threshold": 4,
    "value": -12,
    "met": false,
    "safe_range": [
     4,
     null
    ],
    "meaning": "Alt breadth in USD is starting to recover"
   }
  ]
 },
 "confirm": {
  "on_now": false,
  "last_alert": "2025-06-29",
  "on_days_last30": 0,
  "cooldown_days": 60,
  "recent_watch": false,
  "conditions": [
   {
    "key": "ASI14_chg7",
    "label": "Short-term breadth vs BTC (7d change of ASI14)",
    "unit": "pts",
    "op": ">",
    "threshold": 4,
    "value": -16,
    "met": false,
    "meaning": "Breadth jangka pendek vs BTC mulai naik"
   }
  ]
 },
 "hold": {
  "active": false,
  "last_trigger": "2025-07-02",
  "until": "2025-08-31",
  "days_left": 0,
  "hold_days": 60
 },
 "context": {
  "btc_d": 67.7,
  "btc_d_low365": 65.5,
  "br200": 10,
  "asi30": 76,
  "asi90": null,
  "btc_usd": 45740.0,
  "btc_vs_sma200_pct": -34,
  "eth_btc": 0.03027
 },
 "series": [
  {
   "d": "2020-05-01",
   "btc_d": 66.99,
   "dom_dlo365": 11.42,
   "asi30": 50.0,
   "asi14_chg7": -38.0,
   "br200": 48.0,
   "br200_chg30": 32.0,
   "alt_btc": 0.25398,
   "btc_usd": 8827.0,
   "eth_btc": 0.02402,
   "watch": 0,
   "confirm": 0,
   "hold": 0
  },
  {
   "d": "2020-05-02",
   "btc_d": 66.92,
   "dom_dlo365": 11.12,
   "asi30": 56.0,
   "asi14_chg7": -42.0,
   "br200": 50.0,
   "br200_chg30": 28.0,
   "alt_btc": 0.25484,
   "btc_usd": 8972.0,
   "eth_btc": 0.02384,
   "watch": 0,
   "confirm": 0,
   "hold": 0
  },
  {
   "d": "2020-05-03",
   "btc_d": 67.35,
   "dom_dlo365": 11.55,
   "asi30": 46.0,
   "asi14_chg7": -48.0,
   "br200": 50.0,
   "br200_chg30": 28.0,
   "alt_btc": 0.24833,
   "btc_usd": 8894.0,
   "eth_btc": 0.0236,
   "watch": 0,
   "confirm": 0,
   "hold": 0
  },
  {
   "d": "2020-05-04",
   "btc_d": 67.46,
   "dom_dlo365": 11.66,
   "asi30": 46.0,
   "asi14_chg7": -26.0,
   "br200": 52.0,
   "br200_chg30": 28.0,
   "alt_btc": 0.25019,
   "btc_usd": 8872.0,
   "eth_btc": 0.02327,
   "watch": 0,
   "confirm": 0,
   "hold": 0
  },
  {
   "d": "2020-05-05",
   "btc_d": 67.94,
   "dom_dlo365": 12.15,
   "asi30": 44.0,
   "asi14_chg7": -36.0,
   "br200": 54.0,
   "br200_chg30": 34.0,
   "alt_btc": 0.24677,
   "btc_usd": 9022.0,
   "eth_btc": 0.02275,
   "watch": 0,
   "confirm": 0,
   "hold": 0
  },
  {
   "d": "2020-05-06",
   "btc_d": 68.89,
   "dom_dlo365": 13.09,
   "asi30": 30.0,
   "asi14_chg7": -22.0,
   "br200": 46.0,
   "br200_chg30": 22.0,
   "alt_btc": 0.23713,
   "btc_usd": 9143.0,
   "eth_btc": 0.02176,
   "watch": 0,
   "confirm": 0,
   "hold": 0
  },
  {
   "d": "2020-05-07",
   "btc_d": 69.81,
   "dom_dlo365": 14.01,
   "asi30": 22.0,
   "asi14_chg7": -14.0,
   "br200": 58.0,
   "br200_chg30": 34.0,
   "alt_btc": 0.2247,
   "btc_usd": 9986.0,
   "eth_btc": 0.02123,
   "watch": 1,
   "confirm": 0,
   "hold": 0
  },
  {
   "d": "2020-05-08",
   "btc_d": 69.16,
   "dom_dlo365": 13.36,
   "asi30": 26.0,
   "asi14_chg7": -10.0,
   "br200": 60.0,
   "br200_chg30": 30.0,
   "alt_btc": 0.23839,
   "btc_usd": 9800.0,
   "eth_btc": 0.02156,
   "watch": 1,
   "confirm": 0,
   "hold": 0
  },
  {
   "d": "2020-05-09",
   "btc_d": 68.7,
   "dom_dlo365": 12.91,
   "asi30": 28.0,
   "asi14_chg7": -16.0,
   "br200": 62.0,
   "br200_chg30": 32.0,
   "alt_btc": 0.24197,
   "btc_usd": 9539.0,
   "eth_btc": 0.02202,
   "watch": 1,
   "confirm": 0,
   "hold": 0
  },
  {
   "d": "2020-05-10",
   "btc_d": 69.02,
   "dom_dlo365": 13.22,
   "asi30": 28.0,
   "asi14_chg7": -16.0,
   "br200": 34.0,
   "br200_chg30": 12.0,
   "alt_btc": 0.24074,
   "btc_usd": 8723.0,
   "eth_btc": 0.0215,
   "watch": 1,
   "confirm": 0,
   "hold": 0
  },
  {
   "d": "2020-05-11",
   "btc_d": 69.01,
   "dom_dlo365": 13.21,
   "asi30": 24.0,
   "asi14_chg7": -26.0,
   "br200": 36.0,
   "br200_chg30": 12.0,
   "alt_btc": 0.23953,
   "btc_usd": 8562.0,
   "eth_btc": 0.02169,
   "watch": 1,
   "confirm": 0,
   "hold": 0
  },
  {
   "d": "2020-05-12",
   "btc_d": 68.96,
   "dom_dlo365": 13.16,
   "asi30": 32.0,
   "asi14_chg7": -14.0,
   "br200": 48.0,
   "br200_chg30": 28.0,
   "alt_btc": 0.2459,
   "btc_usd": 8811.0,
   "eth_btc": 0.02154,
   "watch": 0,
   "confirm": 0,
   "hold": 1
  },
  {
   "d": "2026-12-10",
   "btc_d": 67.51,
   "dom_dlo365": 2.03,
   "asi30": 62.0,
   "asi14_chg7": -18.0,
   "br200": 10.0,
   "br200_chg30": -28.0,
   "alt_btc": 0.00908,
   "btc_usd": 46920.0,
   "eth_btc": 0.03089,
   "watch": 0,
   "confirm": 0,
   "hold": 0
  },
  {
   "d": "2026-12-11",
   "btc_d": 67.51,
   "dom_dlo365": 2.03,
   "asi30": 74.0,
   "asi14_chg7": -16.0,
   "br200": 10.0,
   "br200_chg30": -32.0,
   "alt_btc": 0.00915,
   "btc_usd": 46963.0,
   "eth_btc": 0.03087,
   "watch": 0,
   "confirm": 0,
   "hold": 0
  },
  {
   "d": "2026-12-12",
   "btc_d": 67.73,
   "dom_dlo365": 2.25,
   "asi30": 64.0,
   "asi14_chg7": -20.0,
   "br200": 10.0,
   "br200_chg30": -30.0,
   "alt_btc": 0.00899,
   "btc_usd": 47625.0,
   "eth_btc": 0.03062,
   "watch": 0,
   "confirm": 0,
   "hold": 0
  },
  {
   "d": "2026-12-13",
   "btc_d": 67.55,
   "dom_dlo365": 2.07,
   "asi30": 62.0,
   "asi14_chg7": -20.0,
   "br200": 12.0,
   "br200_chg30": -20.0,
   "alt_btc": 0.00908,
   "btc_usd": 47601.0,
   "eth_btc": 0.03088,
   "watch": 0,
   "confirm": 0,
   "hold": 0
  },
  {
   "d": "2026-12-14",
   "btc_d": 67.68,
   "dom_dlo365": 2.19,
   "asi30": 76.0,
   "asi14_chg7": -16.0,
   "br200": 10.0,
   "br200_chg30": -12.0,
   "alt_btc": 0.00907,
   "btc_usd": 45740.0,
   "eth_btc": 0.03027,
   "watch": 0,
   "confirm": 0,
   "hold": 0
  }
 ],
 "alerts": [
  {
   "date": "2017-12-06",
   "stage": "watch",
   "false_positive": false
  },
  {
   "date": "2017-12-06",
   "stage": "confirm",
   "false_positive": false
  },
  {
   "date": "2018-10-01",
   "stage": "watch",
   "false_positive": false
  },
  {
   "date": "2018-10-01",
   "stage": "confirm",
   "false_positive": false
  },
  {
   "date": "2020-01-13",
   "stage": "watch",
   "false_positive": false
  },
  {
   "date": "2020-01-14",
   "stage": "confirm",
   "false_positive": false
  },
  {
   "date": "2020-05-07",
   "stage": "watch",
   "false_positive": false
  },
  {
   "date": "2020-11-19",
   "stage": "watch",
   "false_positive": false
  },
  {
   "date": "2020-11-19",
   "stage": "confirm",
   "false_positive": false
  },
  {
   "date": "2021-07-28",
   "stage": "watch",
   "false_positive": false
  },
  {
   "date": "2021-07-30",
   "stage": "confirm",
   "false_positive": false
  },
  {
   "date": "2022-12-14",
   "stage": "watch",
   "false_positive": false
  },
  {
   "date": "2022-12-27",
   "stage": "confirm",
   "false_positive": false
  },
  {
   "date": "2023-04-02",
   "stage": "watch",
   "false_positive": true
  },
  {
   "date": "2023-09-17",
   "stage": "watch",
   "false_positive": false
  },
  {
   "date": "2023-09-21",
   "stage": "confirm",
   "false_positive": false
  },
  {
   "date": "2024-10-29",
   "stage": "watch",
   "false_positive": false
  },
  {
   "date": "2024-11-08",
   "stage": "confirm",
   "false_positive": false
  },
  {
   "date": "2025-06-29",
   "stage": "watch",
   "false_positive": false
  },
  {
   "date": "2025-06-29",
   "stage": "confirm",
   "false_positive": false
  }
 ],
 "episodes": [
  {
   "cls": "major",
   "trough": "2017-12-07",
   "peak": "2018-01-12",
   "gain_pct": 384.0,
   "watch_date": "2017-12-06",
   "lead_trough": 1.0,
   "lead_peak": 37.0,
   "capture": 0.83,
   "confirm_date": "2017-12-06",
   "confirm_capture": 0.83,
   "remaining_gain_pct": 268.0
  },
  {
   "cls": "minor",
   "trough": "2019-01-13",
   "peak": "2019-04-01",
   "gain_pct": 34.0,
   "watch_date": "2018-10-01",
   "lead_trough": 104.0,
   "lead_peak": 182.0,
   "capture": 0.08,
   "confirm_date": "2018-10-01",
   "confirm_capture": 0.08,
   "remaining_gain_pct": 2.0
  },
  {
   "cls": "minor",
   "trough": "2020-01-08",
   "peak": "2020-02-14",
   "gain_pct": 39.0,
   "watch_date": "2020-01-13",
   "lead_trough": -5.0,
   "lead_peak": 32.0,
   "capture": 0.92,
   "confirm_date": "2020-01-14",
   "confirm_capture": 0.97,
   "remaining_gain_pct": 36.0
  },
  {
   "cls": "major",
   "trough": "2020-05-07",
   "peak": "2020-08-16",
   "gain_pct": 110.0,
   "watch_date": "2020-05-07",
   "lead_trough": 0.0,
   "lead_peak": 101.0,
   "capture": 1.0,
   "confirm_date": "2020-01-14",
   "confirm_capture": 0.94,
   "remaining_gain_pct": 110.0
  },
  {
   "cls": "minor",
   "trough": "2020-11-05",
   "peak": "2020-11-23",
   "gain_pct": 30.0,
   "watch_date": "2020-11-19",
   "lead_trough": -14.0,
   "lead_peak": 4.0,
   "capture": 0.51,
   "confirm_date": "2020-11-19",
   "confirm_capture": 0.51,
   "remaining_gain_pct": 14.0
  },
  {
   "cls": "major",
   "trough": "2021-01-08",
   "peak": "2021-05-18",
   "gain_pct": 324.0,
   "watch_date": "2020-11-19",
   "lead_trough": 50.0,
   "lead_peak": 180.0,
   "capture": 0.72,
   "confirm_date": "2020-11-19",
   "confirm_capture": 0.72,
   "remaining_gain_pct": 181.0
  },
  {
   "cls": "minor",
   "trough": "2021-07-20",
   "peak": "2021-09-12",
   "gain_pct": 42.0,
   "watch_date": "2021-07-28",
   "lead_trough": -8.0,
   "lead_peak": 46.0,
   "capture": 0.94,
   "confirm_date": "2021-07-30",
   "confirm_capture": 0.94,
   "remaining_gain_pct": 39.0
  },
  {
   "cls": "minor",
   "trough": "2021-10-19",
   "peak": "2021-11-25",
   "gain_pct": 33.0,
   "watch_date": "2021-07-28",
   "lead_trough": 83.0,
   "lead_peak": 120.0,
   "capture": 0.93,
   "confirm_date": "2021-07-30",
   "confirm_capture": 0.94,
   "remaining_gain_pct": 30.0
  },
  {
   "cls": "minor",
   "trough": "2022-12-30",
   "peak": "2023-02-07",
   "gain_pct": 42.0,
   "watch_date": "2022-12-14",
   "lead_trough": 16.0,
   "lead_peak": 55.0,
   "capture": 0.59,
   "confirm_date": "2022-12-27",
   "confirm_capture": 0.86,
   "remaining_gain_pct": 23.0
  },
  {
   "cls": "minor",
   "trough": "2023-10-24",
   "peak": "2023-12-26",
   "gain_pct": 38.0,
   "watch_date": "2023-09-17",
   "lead_trough": 37.0,
   "lead_peak": 100.0,
   "capture": 0.62,
   "confirm_date": "2023-09-21",
   "confirm_capture": 0.61,
   "remaining_gain_pct": 22.0
  },
  {
   "cls": "minor",
   "trough": "2024-11-04",
   "peak": "2024-12-07",
   "gain_pct": 43.0,
   "watch_date": "2024-10-29",
   "lead_trough": 6.0,
   "lead_peak": 39.0,
   "capture": 0.67,
   "confirm_date": "2024-11-08",
   "confirm_capture": 0.75,
   "remaining_gain_pct": 27.0
  },
  {
   "cls": "minor",
   "trough": "2025-06-22",
   "peak": "2025-07-21",
   "gain_pct": 39.0,
   "watch_date": "2025-06-29",
   "lead_trough": -7.0,
   "lead_peak": 22.0,
   "capture": 0.73,
   "confirm_date": "2025-06-29",
   "confirm_capture": 0.73,
   "remaining_gain_pct": 27.0
  }
 ],
 "neutral_episodes": [
  {
   "trough": "2018-03-18",
   "peak": "2018-05-02"
  },
  {
   "trough": "2022-06-12",
   "peak": "2022-08-06"
  }
 ],
 "summary": {
  "major_capture": 0.85,
  "minor_capture": 0.67,
  "median_lead_trough": 3,
  "median_lead_peak": 50,
  "false_alarms_watch": 1,
  "false_alarms_confirm": 0,
  "alerts_total": 14,
  "years": 9
 },
 "validation": [
  {
   "cycle": "2017–18",
   "score": 2.49,
   "percentile": 96,
   "max": 3,
   "verdict": "works"
  },
  {
   "cycle": "2019–21",
   "score": 4.91,
   "percentile": 81,
   "max": 11,
   "verdict": "works"
  },
  {
   "cycle": "2022–24",
   "score": 0.79,
   "percentile": 31,
   "max": 3,
   "verdict": "weak"
  },
  {
   "cycle": "2025–26",
   "score": 0.18,
   "percentile": 59,
   "max": 1,
   "verdict": "random"
  }
 ],
 "benchmarks": [
  {
   "rule": "WATCH (this rule)",
   "score": 13,
   "false_alarms": 1,
   "ours": true
  },
  {
   "rule": "BTC.D −3pp from 180d high + BTC > SMA200",
   "score": 6.55,
   "false_alarms": 6,
   "ours": false
  },
  {
   "rule": "Alt/BTC ratio at 90d high",
   "score": 5.71,
   "false_alarms": 2,
   "ours": false
  },
  {
   "rule": "Breadth thrust (ASI30>60, ASI90<50)",
   "score": 5.08,
   "false_alarms": 10,
   "ours": false
  },
  {
   "rule": "ETH/BTC trend",
   "score": 3.78,
   "false_alarms": 3,
   "ours": false
  },
  {
   "rule": "Stablecoin dominance falling",
   "score": 3.21,
   "false_alarms": 6,
   "ours": false
  },
  {
   "rule": "Altcoin Season Index 90d ≥ 75",
   "score": 2.05,
   "false_alarms": 4,
   "ours": false
  },
  {
   "rule": "BTC vol compression after ATH",
   "score": 0.75,
   "false_alarms": 1,
   "ours": false
  }
 ],
 "trading": [
  {
   "strategy": "WATCH → ETH, else BTC",
   "multiple": 69.8,
   "max_dd": -81
  },
  {
   "strategy": "WATCH → TOTAL3 index",
   "multiple": 35.8,
   "max_dd": -85
  },
  {
   "strategy": "WATCH → top-50 basket",
   "multiple": 36.4,
   "max_dd": -85
  },
  {
   "strategy": "Buy & hold BTC",
   "multiple": 8.0,
   "max_dd": -83
  },
  {
   "strategy": "Buy & hold ETH",
   "multiple": 4.1,
   "max_dd": -94
  },
  {
   "strategy": "Buy & hold top-50 basket",
   "multiple": 0.06,
   "max_dd": -99
  }
 ],
 "trading_cycles": [
  {
   "cycle": "2017–18",
   "signal_eth": 1.71,
   "btc": 0.65,
   "winner": "signal"
  },
  {
   "cycle": "2019–21",
   "signal_eth": 26.1,
   "btc": 12.2,
   "winner": "signal"
  },
  {
   "cycle": "2022–24",
   "signal_eth": 1.74,
   "btc": 1.96,
   "winner": "btc"
  },
  {
   "cycle": "2025–26",
   "signal_eth": 0.84,
   "btc": 0.48,
   "winner": "signal"
  }
 ],
 "limitations": [
  "Very small sample: only 3 major and 9 minor altseasons; the best of 10.8 million rules, so in-sample results are too optimistic.",
  "Weak since 2022: altseasons are shorter and narrower (token dilution, unlocks, flows into BTC ETFs).",
  "Data proxy: market cap dan dominance adalah proxy, universe hanya Binance.",
  "Tidak ada sinyal exit yang andal; hold 60 hari hanya ilustrasi.",
  "Biaya rebalancing keranjang top-50 tidak dimodelkan."
 ]
};
