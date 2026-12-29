"""Landing readings: same counts as the Signal Radar and the Screener, and no part hides another."""
import asyncio

import landing_now as ln
from test_market_data import FakeBinance, service, unpack


def row(algo, state="armed", atr=1.0, pct=0.5, level=100.0, direction="LONG", kind="breakout"):
    return {"strategy_id": algo, "state": state, "distance_atr": atr, "distance_pct": pct, "level": level,
            "direction": direction, "kind": kind}


def radar(btc=(), eth=(), exits=(), price=50_000.0):
    return {"assets": {"BTCUSDT": {"price": price, "entries": list(btc), "exits": list(exits)},
                       "ETHUSDT": {"price": 1_500.0, "entries": list(eth), "exits": []}}}


def test_algos_on_one_level_are_one_setup():
    out = ln.radar_counts(radar(btc=[row("a", pct=0.9), row("b", "blocked", atr=0.4, pct=0.3), row("c", level=120.0),
                                     row("d", direction="SHORT")], eth=[row("a")], exits=[{}, {}]))
    assert out == {"near": {"BTC": 3, "ETH": 1}, "nearest_pct": 0.3, "positions": {"BTC": 2, "ETH": 0}}


def test_far_unavailable_and_watching_setups_do_not_count():
    out = ln.radar_counts(radar(btc=[row("far", atr=2.01), row("none", atr=None, level=101.0),
                                     row("off", "unavailable", level=102.0), row("w", "watching", level=103.0)]))
    assert out["near"] == {"BTC": 0, "ETH": 0} and out["nearest_pct"] is None
    assert ln.radar_counts(radar(btc=[row("edge", atr=2.0)]))["near"]["BTC"] == 1


def test_a_missing_price_is_not_reported_as_zero_setups():
    assert ln.radar_counts(radar(price=0.0)) is None
    assert ln.radar_counts({"assets": {}}) is None


def test_altseason_counts_met_conditions():
    doc = {"state": "WATCH", "last_date": "2026-12-28", "watch": {"conditions": [{"met": True}, {"met": False}, {}]}}
    assert ln.altseason_status(doc) == {"state": "WATCH", "met": 1, "conditions": 3, "date": "2026-12-28"}


class Market:
    universe = {"A": 1, "B": 2}
    calls = 0

    async def breadth(self, tf, ema):
        self.calls += 1
        return {"above": 1, "total": 2}


def test_one_broken_source_leaves_the_others_and_the_answer_is_shared():
    clock = [0.0]
    now, market = ln.LandingNow(lambda: clock[0]), Market()

    def broken():
        raise OSError("no file")

    async def run():
        first = await now.read(lambda: radar(btc=[row("a")]), broken, market)
        assert first["altseason"] is None and first["breadth"] == {"above": 1, "total": 2}
        assert first["radar"]["near"]["BTC"] == 1 and first["coins"] == 2
        clock[0] = ln.CACHE_S - 0.1
        assert await now.read(broken, broken, market) is first and market.calls == 1
        clock[0] = ln.CACHE_S
        assert (await now.read(broken, broken, market))["radar"] is None and market.calls == 2
    asyncio.run(run())


def test_breadth_matches_the_screener_and_does_not_wake_the_scan():
    fake = FakeBinance(("BTCUSDT", "ETHUSDT", "SOLUSDT"))

    async def run():
        svc = service(fake)
        assert await svc.breadth("1d", 50) is None  # nothing scanned yet
        await svc.scan()
        read, calls = svc.last_read, len(fake.calls)
        got = await svc.breadth("1d", 50)
        assert svc.last_read == read and fake.calls[calls:] == [c for c in fake.calls[calls:] if c[1] == "ticker/24hr"]
        gaps = [c["tf"]["1d"][1] for c in unpack(await svc.coins(True))["coins"]]
        assert got == {"above": sum(g > 0 for g in gaps), "total": 3}
        svc.frames.pop("SOLUSDT"); svc.frames.pop("ETHUSDT")
        assert await svc.breadth("1d", 50) is None  # one coin of three says nothing about the market
        await svc.stop()
    asyncio.run(run())


def test_endpoint_is_public_and_holds_only_counts(monkeypatch):
    from fastapi.testclient import TestClient
    import main
    import market_data
    monkeypatch.setattr(ln, "landing_now", ln.LandingNow())
    monkeypatch.setattr(market_data, "service", Market())
    answer = TestClient(main.app).get("/api/landing/now")
    assert answer.status_code == 200
    body = answer.json()
    assert set(body) == {"as_of", "radar", "altseason", "breadth", "coins"}
    assert body["altseason"]["state"] in ("OFF", "WATCH", "CONFIRM", "HOLD")
    assert len(answer.content) < 600
