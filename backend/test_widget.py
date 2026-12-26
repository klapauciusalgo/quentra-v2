"""iPhone widget: what its token opens, linking and removing it, and the summary."""
import asyncio
import time
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import wallet_api
import wallet_store
import widget_api
from hyperliquid_info import HyperliquidError
from portfolio_report import DAY_MS
from wallet_store import WalletStore

ADDR, OTHER = "0x" + "a" * 40, "0x" + "b" * 40
HOUR = 3_600_000


def order(px, side="A", coin="ETH"):
    return {"coin": coin, "isTrigger": True, "reduceOnly": True, "orderType": "Stop Market", "triggerPx": str(px), "side": side, "sz": "1", "oid": 1}


def held(coin, szi, entry, pnl):
    return {"position": {"coin": coin, "szi": str(szi), "entryPx": str(entry), "unrealizedPnl": str(pnl), "leverage": {"value": 2}}}


class FakeHl:
    def __init__(self):
        self.positions = [held("ETH", 2, 1546, 44.4), held("BTC", -0.01, 49000, -2.3)]
        self.orders = [order(1518), order(50500, "B", "BTC")]
        self.fail = self.fail_candles = False
        self.users = []

    async def _give(self, user, value):
        self.users.append(user)
        if self.fail:
            raise HyperliquidError("Hyperliquid unreachable")
        return value

    async def clearinghouse_state(self, user):
        return await self._give(user, {"assetPositions": self.positions, "marginSummary": {"accountValue": "100"}})

    async def spot_state(self, user):
        return await self._give(user, {"balances": []})

    async def portfolio(self, user):
        now = int(time.time() * 1000)
        hist = [[now - i * 2 * HOUR, str(1000 - i * 2)] for i in range(12 * 20, -1, -1)]
        return await self._give(user, [["month", {"accountValueHistory": [[now, "12480.4"]], "pnlHistory": hist, "vlm": "0"}]])

    async def all_mids(self):
        return {"ETH": "1568.2", "BTC": "49230"}

    async def open_orders(self, user):
        return await self._give(user, self.orders)

    async def candles(self, coin, interval, start, end):
        if self.fail_candles:
            raise HyperliquidError("rate limit")
        return [{"c": str(1540 + i)} for i in range(48)]


@pytest.fixture
def env(tmp_path, monkeypatch):
    wallet_api.reset_rate_limits()
    store = WalletStore(db_path=tmp_path / "w.db", key_file=tmp_path / "secrets" / "k.key")
    monkeypatch.setattr(wallet_api, "_store", store)
    hl, nets = FakeHl(), []
    monkeypatch.setattr(widget_api, "_hl_client", lambda net: nets.append(net) or hl)
    monkeypatch.setattr(widget_api, "_algos", lambda: {"long": 1})
    monkeypatch.setattr(widget_api, "_altseason", lambda: "WATCH")
    monkeypatch.setattr(widget_api, "_watch", lambda address, net: [address, net])
    app = FastAPI()
    app.include_router(widget_api.router)
    app.include_router(wallet_api.router)
    yield SimpleNamespace(store=store, hl=hl, nets=nets, client=lambda: TestClient(app))
    wallet_api.reset_rate_limits()


def link(env, address=ADDR):
    r = env.client().post("/api/wallet/widget/link", json={"code": env.store.create_link_code(address)})
    assert r.status_code == 200 and not r.cookies
    return {"Authorization": "Bearer " + r.json()["token"]}


def test_a_code_links_one_widget(env):
    code = env.store.create_link_code(ADDR)
    c = env.client()
    assert c.post("/api/wallet/widget/link", json={"code": f"{code[:4].lower()}-{code[4:]}"}).status_code == 200
    assert c.post("/api/wallet/widget/link", json={"code": code}).status_code == 401
    assert c.post("/api/wallet/widget/link", json={"code": "x"}).status_code == 401
    assert c.get("/api/wallet/widget").status_code == 401


def test_summary(env):
    auth = link(env)
    r = env.client().get("/api/wallet/widget", headers=auth)
    d = r.json()
    assert r.status_code == 200 and set(env.hl.users) == {ADDR}
    assert (d["network"], d["equity"], d["open_positions"], d["altseason"]) == ("TESTNET", 12480.4, 2, "WATCH")
    assert d["open_pnl"] == 42.1 and d["watch"] == [ADDR, "testnet"]
    p = d["position"]  # BTC is 2.6% from its stop, ETH 3.2%
    assert (p["coin"], p["side"], p["stop"], p["pnl_pct"]) == ("BTC", "SHORT", 50500, -0.47)
    assert p["stop_distance_pct"] == pytest.approx(2.58) and len(p["series"]) == 48 and p["series"][-1] == 49230
    assert len(d["days"]) == 14 and d["days"][3] == pytest.approx(24, abs=0.1) and d["today"] == d["days"][-1]
    env.store.set_network_pref(ADDR, "mainnet")
    assert env.client().get("/api/wallet/widget", headers=auth).json()["network"] == "LIVE" and env.nets == ["testnet", "mainnet"]


def test_chart_and_side_data_are_optional_but_the_account_is_not(env, monkeypatch):
    auth = link(env)
    env.hl.fail_candles = True
    monkeypatch.setattr(widget_api, "_algos", lambda: 1 / 0)
    d = env.client().get("/api/wallet/widget", headers=auth).json()
    assert d["position"]["series"] == [] and d["algos"] is None and d["equity"] == 12480.4
    env.hl.fail = True
    assert env.client().get("/api/wallet/widget", headers=auth).status_code == 502


def test_the_token_opens_nothing_else(env):
    token = link(env)["Authorization"].split()[1]
    c = env.client()
    c.cookies.set(wallet_api.COOKIE, token)
    assert c.get("/api/wallet/me").json()["address"] is None
    assert c.get("/api/wallet/widget").status_code == 401  # never from a cookie
    assert c.get("/api/wallet/widget/links").status_code == 401
    assert c.post("/api/wallet/link/start").status_code == 401
    assert c.put("/api/wallet/network", json={"network": "mainnet"}).status_code == 401
    # and a browser session is not a widget token
    for scope in ("full", "linked"):
        session = env.store.create_session(ADDR, scope=scope)
        assert env.client().get("/api/wallet/widget", headers={"Authorization": f"Bearer {session}"}).status_code == 401


def test_main_does_not_accept_a_widget_token(env):
    import main
    token = env.store.create_session(ADDR, scope="widget")
    c = TestClient(main.app)
    assert c.get("/api/signals/feed", cookies={wallet_api.COOKIE: token}).status_code == 403
    assert c.get("/api/wallet/portfolio", cookies={wallet_api.COOKIE: token}).status_code == 401


def test_removing_widgets(env):
    first, second, other = link(env), link(env), link(env, OTHER)
    owner, phone = env.client(), env.client()
    owner.cookies.set(wallet_api.COOKIE, env.store.create_session(ADDR))
    phone.cookies.set(wallet_api.COOKIE, env.store.create_session(ADDR, scope="linked"))
    ids = [w["id"] for w in owner.get("/api/wallet/widget/links").json()["widgets"]]
    assert len(ids) == 2
    assert phone.delete(f"/api/wallet/widget/links/{ids[0]}").status_code == 403
    assert owner.delete(f"/api/wallet/widget/links/{env.store.widgets(OTHER)[0]['id']}").status_code == 404
    assert len(owner.delete(f"/api/wallet/widget/links/{ids[0]}").json()["widgets"]) == 1
    c = env.client()
    assert sorted(c.get("/api/wallet/widget", headers=a).status_code for a in (first, second)) == [200, 401]
    alive = next(a for a in (first, second) if c.get("/api/wallet/widget", headers=a).status_code == 200)
    assert c.delete("/api/wallet/widget/link", headers=alive).status_code == 200
    assert c.get("/api/wallet/widget", headers=alive).status_code == 401
    env.store.delete_sessions_for(OTHER)  # "Sign out on all devices"
    assert c.get("/api/wallet/widget", headers=other).status_code == 401


def test_sign_ins_do_not_push_out_a_widget_and_use_keeps_it_alive(env, monkeypatch):
    token = env.store.create_session(ADDR, ttl_s=3600, scope="widget")
    for _ in range(wallet_store.MAX_SESSIONS_PER_WALLET + 2):
        env.store.create_session(ADDR)
    assert env.store.widget_session(token)
    later = time.time() + 30 * 24 * 3600
    monkeypatch.setattr(wallet_store.time, "time", lambda: later)
    assert env.store.widget_session(token)


def test_position_choice():
    def p(coin, mark, sl, value=1):
        return {"coin": coin, "mark": mark, "sl": sl, "value": value}
    assert widget_api.pick_position([]) is None
    assert widget_api.pick_position([p("A", 100, None, 9), p("B", 100, 90), p("C", 100, 104)])["coin"] == "C"
    assert widget_api.pick_position([p("A", 100, None, 1), p("B", 100, None, 5)])["coin"] == "B"


def test_daily_results_of_a_young_account():
    now = 20_000 * DAY_MS + 5 * HOUR  # 12:00 WIB
    midnight = 20_000 * DAY_MS - 7 * HOUR
    hist = [[midnight - 10 * HOUR, "0"], [midnight, "5"], [now, "2"]]
    days = widget_api.daily_results([["allTime", {"accountValueHistory": [], "pnlHistory": hist}]], now)
    assert days == [None] * 12 + [5.0, -3.0]
    assert widget_api.daily_results([], now) == [None] * 14


def test_algo_view():
    def model(status, direction="LONG"):
        return SimpleNamespace(name="Aurelis", timeframe="30m", direction=direction, position_status=status, entry_price=100, entry_time="2026-12-01 00:00:00",
                               current_sl=90, target_tp=0, be_active=False, partial_taken=False)
    models = {"BTCUSDT": {"a": model("OPEN"), "b": model("FLAT"), "c": model("OPEN", "SHORT")}, "ETHUSDT": {"a": model("FLAT")}}
    engine = SimpleNamespace(get_models=lambda s: models[s], get_last_price=lambda s: 110)
    trade = {"entry_time": "2026-12-01 00:00:00", "exit_time": "2026-12-02 00:00:00", "status": "CLOSED", "side": "LONG", "net_return_pct": 2.5}
    v = widget_api.algo_view(engine, {"BTCUSDT": [{"id": "a", "name": "Aurelis", "timeframe": "30m", "trades": [trade]}]})
    assert (v["long"], v["short"], v["waiting"]) == (1, 1, 2)
    assert v["coins"] == [{"coin": "BTC", "cells": [1, 0, -1]}, {"coin": "ETH", "cells": [0]}]
    assert [(e["kind"], e["pnl_pct"]) for e in v["latest"]] == [("exit", 2.5), ("entry", None)]


def test_watchlist(monkeypatch):
    import signal_radar

    def model(sid, status, **kw):
        return SimpleNamespace(**{"strat_id": sid, "name": sid, "direction": "LONG", "position_status": status, "entry_price": 1600, "current_sl": 1520, **kw})
    B48, V2, AUR = "b48-1h-breakout-runner", "pippo-30m-alpha-v2", "pippo-30m-alpha"
    models = {"BTCUSDT": {AUR: model(AUR, "OPEN"), V2: model(V2, "FLAT"), B48: model(B48, "FLAT")},
              "ETHUSDT": {B48: model(B48, "OPEN", current_sl=0), AUR: model(AUR, "OPEN")}}
    entry = {V2: {"state": "blocked", "level": 50704.68, "distance_pct": 2.741, "level_spent": False},
             B48: {"state": "watching", "level": 48000, "distance_pct": -1.0, "level_spent": True}}
    monkeypatch.setattr(signal_radar, "evaluate_model", lambda m, *a: entry[m.strat_id])
    engine = SimpleNamespace(get_models=lambda s: models[s], get_last_price=lambda s: 1568, get_candle_buffers=lambda s: {}, get_macro_state=lambda s: {})
    btc, eth = widget_api.watch_view(engine, {(B48, "ETH")})
    assert [a["name"] for a in btc["algos"]] == [B48, V2] and [a["name"] for a in eth["algos"]] == [AUR, B48]
    assert [a["auto"] for a in btc["algos"] + eth["algos"]] == [False, False, False, True]
    assert (btc["algos"][0]["level"], btc["algos"][1]["level"], btc["algos"][1]["state"]) == (None, 50704.68, "blocked")
    assert eth["algos"][0]["pnl_pct"] == -2.0 and eth["algos"][0]["stop_distance_pct"] == pytest.approx(3.06) and eth["algos"][1]["stop"] is None


def test_auto_needs_every_switch(env, tmp_path, monkeypatch):
    import execution_api
    from execution_store import ExecutionStore
    st = ExecutionStore(tmp_path / "w.db")
    monkeypatch.setattr(execution_api, "_exec_store", st)
    monkeypatch.setenv("QUENTRA_EXECUTION", "on")
    st.set_algo(ADDR, "testnet", "a", "ETH", enabled=True, alloc_usd=50, leverage=1)
    st.set_algo(ADDR, "testnet", "b", "BTC", enabled=False, alloc_usd=50, leverage=1)
    assert widget_api._automated(ADDR, "testnet") == set()
    st.set_settings(ADDR, "testnet", trading_enabled=True)
    assert widget_api._automated(ADDR, "testnet") == set()  # no trading agent yet
    env.store.activate_agent(env.store.create_pending_agent(ADDR, "testnet", "0x" + "c" * 40, "0x" + "1" * 64, 1, 1))
    assert widget_api._automated(ADDR, "testnet") == {("a", "ETH")}
