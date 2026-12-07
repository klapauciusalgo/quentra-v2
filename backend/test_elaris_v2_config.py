import json
from pathlib import Path

from live_signal_engine import create_strategy_catalog

BACKEND = Path(__file__).resolve().parent


def test_elaris_runs_v2_risk_parameters_on_both_assets():
    for sym in ("BTCUSDT", "ETHUSDT"):
        cfg = create_strategy_catalog(sym)["pippo-1h-enhanced"].config
        assert cfg["sl_pct"] == 0.05 and cfg["be_pct"] == 0.04
        # signal logic is unchanged from the original Elaris
        assert (cfg["ent_swing"], cfg["ex_swing"], cfg["maj_swing"], cfg["tp_pct"], cfg["regime"]) == (
            16, 48, 50, 0.75, "4h_sma111")


def test_elaris_public_fallback_ledgers_respect_the_5pct_stop():
    # A stop exit can only be worse than -5.18% (5% + fees) when the bar gapped through the stop.
    data = BACKEND.parent / "frontend" / "src" / "data"
    for name in ("strategiesData.json", "strategiesData_eth.json"):
        s = next(x for x in json.loads((data / name).read_text()) if x["id"] == "pippo-1h-enhanced")
        losses = [t["net_return_pct"] for t in s["trades"] if t["net_return_pct"] < 0]
        assert losses and sum(v < -5.19 for v in losses) <= 2
        assert s["metrics"]["worst_trade_pct"] >= -5.2
