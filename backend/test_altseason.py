"""Altseason early-warning dashboard: seed JSON contract, state logic, runtime override, endpoint."""
import json
import os
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import altseason_api

SEED = altseason_api.SEED_PATH


@pytest.fixture(scope="module")
def doc():
    with open(SEED) as fh:
        return json.load(fh)


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(altseason_api.router)
    return TestClient(app)


TOP_KEYS = {"generated_at": str, "last_date": str, "data_source": str, "state": str, "readiness": (int, float),
            "watch": dict, "confirm": dict, "hold": dict, "context": dict, "series": list, "alerts": list,
            "episodes": list, "neutral_episodes": list, "summary": dict, "validation": list, "benchmarks": list,
            "trading": list, "trading_cycles": list, "limitations": list}


def test_contract_keys_and_types(doc):
    for k, t in TOP_KEYS.items():
        assert isinstance(doc[k], t), k
    assert doc["state"] in {"OFF", "WATCH", "CONFIRM", "HOLD"}
    assert 0 <= doc["readiness"] <= 1
    for stage, n in (("watch", 3), ("confirm", 1)):
        b = doc[stage]
        assert set(b) >= {"on_now", "last_alert", "on_days_last30", "cooldown_days", "conditions"}
        assert len(b["conditions"]) == n
        for c in b["conditions"]:
            assert set(c) >= {"key", "label", "unit", "op", "threshold", "value", "met", "meaning"}
            assert c["op"] in {">", "<"} and isinstance(c["met"], bool)
    assert "recent_watch" in doc["confirm"] and "safe_range" in doc["watch"]["conditions"][0]
    assert set(doc["hold"]) == {"active", "last_trigger", "until", "days_left", "hold_days"}
    assert set(doc["context"]) >= {"btc_d", "btc_d_low365", "br200", "asi30", "asi90", "btc_usd",
                                   "btc_vs_sma200_pct", "eth_btc"}
    row_keys = {"d", "btc_d", "dom_dlo365", "asi30", "asi14_chg7", "br200", "br200_chg30", "alt_btc", "btc_usd",
                "eth_btc", "watch", "confirm", "hold"}
    assert all(set(r) == row_keys for r in doc["series"])
    assert set(doc["episodes"][0]) >= {"cls", "trough", "peak", "gain_pct", "watch_date", "lead_trough", "lead_peak",
                                       "capture", "confirm_date", "confirm_capture", "remaining_gain_pct"}
    assert set(doc["summary"]) >= {"major_capture", "minor_capture", "median_lead_trough", "median_lead_peak",
                                   "false_alarms_watch", "false_alarms_confirm", "alerts_total", "years"}
    assert all(set(v) >= {"cycle", "score", "percentile", "max", "verdict"} and v["verdict"] in {"works", "weak", "random"}
               for v in doc["validation"])
    assert sum(b["ours"] for b in doc["benchmarks"]) == 1
    assert all(set(t) >= {"strategy", "multiple", "max_dd"} for t in doc["trading"])
    assert all(set(t) >= {"cycle", "signal_eth", "btc", "winner"} for t in doc["trading_cycles"])
    assert os.path.getsize(SEED) < 1_200_000


def test_series_daily_ascending_from_2017_10(doc):
    s = doc["series"]
    assert s[0]["d"] == "2017-10-01" and s[-1]["d"] == doc["last_date"]
    dates = [r["d"] for r in s]
    assert dates == sorted(dates) and len(set(dates)) == len(dates)


def test_latest_values_match_research_docs(doc):
    assert doc["last_date"] == "2026-12-14"
    assert doc["state"] == "OFF" and doc["readiness"] == 0
    v = {c["key"]: c["value"] for c in doc["watch"]["conditions"] + doc["confirm"]["conditions"]}
    assert v["DOM_dlo365"] == pytest.approx(2.19, abs=0.01)
    assert v["ASI30"] == pytest.approx(76)
    assert v["BR200_chg30"] == pytest.approx(-12)
    assert v["ASI14_chg7"] == pytest.approx(-16)
    assert doc["watch"]["conditions"][0]["threshold"] == pytest.approx(8.4786)
    assert doc["watch"]["last_alert"] == "2025-06-29" and doc["confirm"]["last_alert"] == "2025-06-29"
    assert doc["context"]["btc_d"] == pytest.approx(67.7, abs=0.1)
    assert doc["context"]["br200"] == pytest.approx(10)
    assert doc["context"]["btc_vs_sma200_pct"] == pytest.approx(-34, abs=1)


def test_alerts_episodes_and_summary(doc):
    watch = [a["date"] for a in doc["alerts"] if a["stage"] == "watch"]
    assert watch[0] == "2017-12-06" and watch[-1] == "2025-06-29"
    assert {"2020-05-07", "2020-11-19", "2021-07-28", "2023-04-02"} <= set(watch)
    fps = [(a["stage"], a["date"]) for a in doc["alerts"] if a["false_positive"]]
    assert fps == [("watch", "2023-04-02")]
    s = doc["summary"]
    assert s["alerts_total"] == len(watch)
    assert s["major_capture"] == pytest.approx(0.85) and s["minor_capture"] == pytest.approx(0.67)
    assert s["false_alarms_watch"] == 1 and s["false_alarms_confirm"] == 0
    assert s["median_lead_trough"] == 3 and s["median_lead_peak"] == 50
    majors = [e for e in doc["episodes"] if e["cls"] == "major"]
    assert [e["watch_date"] for e in majors] == ["2017-12-06", "2020-05-07", "2020-11-19"]
    assert majors[0]["gain_pct"] == 384 and majors[0]["capture"] == pytest.approx(0.83)
    assert len(doc["episodes"]) == 12 and len(doc["neutral_episodes"]) == 2
    eth = next(t for t in doc["trading"] if t["strategy"].startswith("WATCH") and "ETH" in t["strategy"])
    assert eth["multiple"] == pytest.approx(69.75) and eth["max_dd"] == pytest.approx(-81.4)
    assert [v["percentile"] for v in doc["validation"]] == [96, 81, 31, 59]


def test_daily_state_logic_is_consistent(doc):
    s = doc["series"]
    on = [i for i, r in enumerate(s) if r["watch"]]
    for i, r in enumerate(s):
        # HOLD = WATCH off but within 60 days of the last WATCH on-day
        prev = [j for j in on if j <= i]
        in_window = bool(prev) and i - prev[-1] < 60
        assert r["hold"] == int(in_window and not r["watch"]), r["d"]
        if r["watch"]:
            assert r["dom_dlo365"] > 8.4786 and r["asi30"] < 30 and r["br200_chg30"] > 4, r["d"]
    # every alert date is an on-day of its stage
    by_d = {r["d"]: r for r in s}
    for a in doc["alerts"]:
        assert by_d[a["date"]][a["stage"]] == 1
    # the last trigger/hold window in the header matches the series
    last_on = s[on[-1]]["d"]
    assert doc["hold"]["last_trigger"] == last_on and doc["hold"]["hold_days"] == 60
    assert doc["hold"]["active"] is False and doc["hold"]["days_left"] == 0


def test_endpoint_serves_seed(client):
    r = client.get("/api/altseason")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/json")
    body = r.json()
    assert body["state"] in {"OFF", "WATCH", "CONFIRM", "HOLD"} and len(body["series"]) > 3000


def test_runtime_override_when_newer(tmp_path, monkeypatch, client):
    seed = tmp_path / "seed.json"
    runtime = tmp_path / "runtime.json"
    base = {"state": "OFF", "series": [], "last_date": "2026-12-14"}
    seed.write_text(json.dumps(base))
    monkeypatch.setattr(altseason_api, "SEED_PATH", str(seed))
    monkeypatch.setattr(altseason_api, "RUNTIME_PATH", str(runtime))
    assert client.get("/api/altseason").json()["last_date"] == "2026-12-14"
    runtime.write_text(json.dumps(dict(base, state="WATCH", last_date="2026-12-15")))
    t = time.time() + 5
    os.utime(runtime, (t, t))
    assert client.get("/api/altseason").json()["state"] == "WATCH"
    # an older runtime file loses to the seed
    os.utime(runtime, (t - 100, t - 100))
    assert client.get("/api/altseason").json()["last_date"] == "2026-12-14"
    # a corrupt runtime file falls back to the seed
    runtime.write_text("{not json")
    os.utime(runtime, (t + 10, t + 10))
    assert client.get("/api/altseason").json()["last_date"] == "2026-12-14"


def test_missing_files_return_503(tmp_path, monkeypatch, client):
    monkeypatch.setattr(altseason_api, "SEED_PATH", str(tmp_path / "nope.json"))
    monkeypatch.setattr(altseason_api, "RUNTIME_PATH", str(tmp_path / "nope2.json"))
    assert client.get("/api/altseason").status_code == 503


# ------------------------------------------------------------------ pipeline (backend/altseason/)
def _load_pipeline_module(name):
    import importlib.util
    import sys
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "altseason")
    if here not in sys.path:
        sys.path.insert(0, here)
    spec = importlib.util.spec_from_file_location(f"altseason_{name}", os.path.join(here, f"{name}.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_pipeline_paths_are_repo_relative(monkeypatch):
    paths = _load_pipeline_module("paths")
    backend = os.path.dirname(os.path.abspath(__file__))
    assert paths.SEED_OUT == os.path.join(backend, "data", "altseason.json")
    assert paths.LIVE_OUT == os.path.join(backend, "runtime", "altseason.json")
    assert os.path.isdir(paths.RESEARCH)
    monkeypatch.setenv("ALTSEASON_END", "2026-12-14")
    assert str(paths.end_date().date()) == "2026-12-14"
    monkeypatch.delenv("ALTSEASON_END")
    import pandas as pd
    assert paths.end_date() < pd.Timestamp.now(tz="UTC").tz_localize(None).normalize()


def test_pipeline_has_no_machine_specific_paths():
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "altseason")
    for f in os.listdir(here):
        if f.endswith(".py"):
            src = open(os.path.join(here, f)).read()
            assert "cursor-btc" not in src and "/home/ubuntu" not in src, f


def test_export_research_tables_match_seed(doc):
    export = _load_pipeline_module("export")
    tb = export.research_tables(export.RESEARCH)
    assert tb["episodes"] == doc["episodes"]
    assert tb["validation"] == doc["validation"]
    assert tb["trading"] == doc["trading"]
