"""Manual order form: validation, market/limit/ALO/reduce-only, entry-attached TP/SL,
algo warning, open orders, cancels, leverage, HTTP auth paths."""
import asyncio

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import execution_api
import order_api
from execution_store import ExecutionStore
from executor import Executor
from hl_exchange import ExchangeError, round_price
from order_api import OrderError, OrderManager, format_orders
from wallet_store import WalletStore

ADDR = "0x1111111111111111111111111111111111111111"
NET = "testnet"
META = {"BTC": {"index": 0, "szDecimals": 5, "maxLeverage": 40}, "ETH": {"index": 1, "szDecimals": 4, "maxLeverage": 25}}


class FakeHL:
    """Hyperliquid stand-in: positions, leverage, resting limits, normalTpsl children."""

    def __init__(self):
        self.pos = {}
        self.mids = {"BTC": 50_000.0, "ETH": 2_000.0}
        self.lev = {"BTC": {"type": "isolated", "value": 1}, "ETH": {"type": "cross", "value": 3}}
        self.orders = []
        self.next_oid = 1000
        self.calls = []
        self.ts = 1_700_000_000_000
        self.ioc_fills = True

    def _oid(self):
        self.next_oid += 1
        return self.next_oid

    async def asset(self, coin):
        return META[coin]

    async def mid(self, coin):
        return self.mids[coin]

    async def position(self, user, coin):
        return self.pos.get(coin, 0.0)

    async def open_orders(self, user):
        return [dict(o) for o in self.orders]

    async def active_asset_data(self, user, coin):
        return {"coin": coin, "leverage": dict(self.lev[coin]), "markPx": str(self.mids[coin]),
                "availableToTrade": ["900.5", "880.25"], "maxTradeSzs": ["1", "1"]}

    async def info(self, body):
        if body["type"] == "allMids":
            return {k: str(v) for k, v in self.mids.items()}
        return {"withdrawable": "0.0", "assetPositions": [
            {"position": {"coin": c, "szi": str(s), "entryPx": str(self.mids[c]), "unrealizedPnl": "0", "returnOnEquity": "0",
                          "leverage": dict(self.lev[c])}} for c, s in self.pos.items() if s]}

    async def update_leverage(self, key, coin, leverage, is_cross=False):
        self.calls.append(("leverage", coin, leverage, is_cross))
        self.lev[coin] = {"type": "cross" if is_cross else "isolated", "value": leverage}

    def _add(self, coin, side, kind, px, size, *, trigger=None, reduce_only=False, tif=None):
        self.ts += 1
        oid = self._oid()
        order_type = "Limit" if kind == "limit" else "Stop Market" if kind == "sl" else "Take Profit Market"
        self.orders.append({"coin": coin, "oid": oid, "side": side, "limitPx": str(px), "sz": str(size), "origSz": str(size),
                            "isTrigger": kind != "limit", "triggerPx": str(trigger or 0.0), "reduceOnly": reduce_only,
                            "orderType": order_type, "tif": tif, "isPositionTpsl": False, "timestamp": self.ts})
        return oid

    def _fill(self, coin, is_buy, size):
        self.pos[coin] = round(self.pos.get(coin, 0.0) + (size if is_buy else -size), 10)
        if not self.pos[coin]:  # Hyperliquid drops TP/SL with the position
            self.orders = [o for o in self.orders if not (o["coin"] == coin and o["isTrigger"])]

    async def place_order(self, key, coin, is_buy, size, limit_px, *, tif, reduce_only=False, sl_px=None, tp_px=None, tpsl_slippage=0.05):
        self.calls.append(("order", coin, is_buy, size, limit_px, tif, reduce_only, sl_px, tp_px))
        mid = self.mids[coin]
        crosses = limit_px >= mid if is_buy else limit_px <= mid
        if tif == "Alo" and crosses:
            raise ExchangeError("Post only order would have immediately matched, bbo was 1. asset=1")
        if tif == "Ioc" and not (crosses and self.ioc_fills):
            raise ExchangeError("Order could not immediately match against any resting orders. asset=1")
        close = "A" if is_buy else "B"
        if crosses:
            if reduce_only:
                size = min(size, abs(self.pos.get(coin, 0.0)))
            self._fill(coin, is_buy, size)
            for kind, px in (("sl", sl_px), ("tp", tp_px)):
                if px is not None:
                    self._add(coin, close, kind, px, size, trigger=px, reduce_only=True)
            return {"oid": self._oid(), "filled": size, "avg_px": mid, "limit_px": limit_px, "size": size, "status": "filled"}
        oid = self._add(coin, "B" if is_buy else "A", "limit", limit_px, size, reduce_only=reduce_only, tif=tif)
        for kind, px in (("sl", sl_px), ("tp", tp_px)):
            if px is not None:
                self._add(coin, close, kind, px, size, trigger=px, reduce_only=True)
        return {"oid": oid, "filled": 0.0, "avg_px": None, "limit_px": limit_px, "size": size, "status": "resting"}

    async def cancel(self, key, coin, oid):
        before = len(self.orders)
        self.orders = [o for o in self.orders if o["oid"] != oid]
        self.calls.append(("cancel", coin, oid))
        if len(self.orders) == before:
            raise ExchangeError("Order was never placed, already canceled, or filled")


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(execution_api, "algo_catalog", lambda: [{"strategy_id": "aurelis-v2", "coin": "BTC", "name": "Aurelis V2"}])
    wallets = WalletStore(db_path=tmp_path / "w.db", key_file=tmp_path / "k.key")
    store = ExecutionStore(tmp_path / "w.db")
    hl = FakeHL()
    exe = Executor(store, wallets, lambda: NET, exchange_factory=lambda net: hl)
    return OrderManager(store, exe), store, hl


def order(**kw):
    base = {"coin": "ETH", "side": "long", "type": "market", "size": 0.01}
    base.update(kw)
    return base


def err(m, body):
    with pytest.raises(OrderError) as e:
        run(m.place(ADDR, NET, "k", body))
    return e.value


# ------------------------------------------------------------------ validation
@pytest.mark.parametrize("body, status, text", [
    (order(coin="SOL"), 422, "Only BTC and ETH"),
    (order(side="up"), 422, "long or short"),
    (order(type="stop"), 422, "market or limit"),
    (order(size=0), 422, "greater than zero"),
    (order(size=-1), 422, "greater than zero"),
    (order(size="abc"), 422, "greater than zero"),
    (order(size=0.004), 422, "below Hyperliquid's $10 minimum"),          # $8
    (order(size=0.00001), 422, "rounds to zero"),
    (order(type="limit"), 422, "needs a limit price"),
    (order(type="limit", limit_px=1_900, tif="Ioc"), 422, "Gtc or Alo"),
    (order(type="limit", limit_px=1_000, size=0.009), 422, "below Hyperliquid's $10"),  # $9 at the limit price
    (order(sl_px=2_100), 422, "Stop-loss for a long must be below the current price"),
    (order(tp_px=1_900), 422, "Take-profit for a long must be above the current price"),
    (order(side="short", sl_px=1_900), 422, "Stop-loss for a short must be above"),
    (order(side="short", tp_px=2_100), 422, "Take-profit for a short must be below"),
    (order(type="limit", limit_px=1_800, sl_px=1_850), 422, "below the limit price ($1,800.00)"),
    (order(sl_px=-5), 422, "Stop-loss price must be greater than zero"),
    (order(reduce_only=True), 422, "needs an open short ETH position"),
])
def test_validation(env, body, status, text):
    m, _, hl = env
    e = err(m, body)
    assert e.status == status and text in e.detail
    assert [c for c in hl.calls if c[0] == "order"] == []


def test_market_long_uses_ioc_at_wallet_slippage_and_switches_flat_coin_to_cross(env):
    m, store, hl = env
    hl.lev["ETH"] = {"type": "isolated", "value": 4}
    store.set_settings(ADDR, NET, max_slippage_bps=50)
    out = run(m.place(ADDR, NET, "k", order(size=0.012345)))
    assert out["result"] == {"status": "filled", "oid": out["result"]["oid"], "avg_px": 2_000.0, "filled_size": 0.0123}
    assert out["warning"] is None
    assert ("leverage", "ETH", 4, True) in hl.calls
    o = next(c for c in hl.calls if c[0] == "order")
    assert o[3] == 0.0123 and o[4] == round_price(2_000 * 1.005, 4, True) and o[5] == "Ioc" and o[6] is False
    assert hl.pos["ETH"] == pytest.approx(0.0123)
    log = store.recent_log(ADDR, NET)[0]
    assert log["action"] == "manual" and "Manual market long 0.0123 ETH filled" in log["detail"] and log["coin"] == "ETH"


def test_market_default_slippage_is_one_percent_and_short_rounds_down(env):
    m, _, hl = env
    run(m.place(ADDR, NET, "k", order(side="short", size=0.02)))
    o = next(c for c in hl.calls if c[0] == "order")
    assert o[2] is False and o[4] == round_price(2_000 * 0.99, 4, False)
    assert hl.pos["ETH"] == pytest.approx(-0.02)
    assert not any(c[0] == "leverage" for c in hl.calls)  # ETH already cross


def test_market_not_filled_is_reported(env):
    m, _, hl = env
    hl.ioc_fills = False
    e = err(m, order())
    assert e.status == 502 and "not filled within 1.00%" in e.detail


def test_limit_rests_with_rounded_price_and_gtc_default(env):
    m, _, hl = env
    out = run(m.place(ADDR, NET, "k", order(type="limit", limit_px=1_812.3456, size=0.02)))
    assert out["result"]["status"] == "resting" and out["result"]["avg_px"] is None and out["result"]["filled_size"] is None
    o = next(c for c in hl.calls if c[0] == "order")
    assert o[4] == 1_812.3 and o[5] == "Gtc"
    view = run(m.orders(ADDR, NET))
    assert view[0]["kind"] == "limit" and view[0]["oid"] == out["result"]["oid"] and view[0]["tif"] == "Gtc"


def test_alo_post_only(env):
    m, _, hl = env
    out = run(m.place(ADDR, NET, "k", order(type="limit", limit_px=1_900, tif="Alo")))
    assert out["result"]["status"] == "resting" and next(c for c in hl.calls if c[0] == "order")[5] == "Alo"
    e = err(m, order(type="limit", limit_px=2_100, tif="alo"))
    assert e.status == 422 and "Post-only" in e.detail


def test_reduce_only_is_clamped_to_the_position_and_may_close_below_minimum(env):
    m, _, hl = env
    hl.pos["ETH"] = 0.004  # $8
    out = run(m.place(ADDR, NET, "k", order(side="short", size=1.0, reduce_only=True)))
    o = next(c for c in hl.calls if c[0] == "order")
    assert o[3] == 0.004 and o[6] is True and out["result"]["filled_size"] == 0.004 and hl.pos["ETH"] == 0
    hl.pos["ETH"] = 0.1
    e = err(m, order(side="long", reduce_only=True))
    assert "needs an open short" in e.detail and "a long position" in e.detail
    e = err(m, order(side="short", size=0.004, reduce_only=True))  # partial and below $10
    assert "minimum" in e.detail
    assert err(m, order(side="short", size=0.05, reduce_only=True, sl_px=2_100)).detail == "TP/SL cannot be attached to a reduce-only order"


def test_tpsl_are_attached_to_the_entry(env):
    m, _, hl = env
    run(m.place(ADDR, NET, "k", order(size=0.02, sl_px=1_900, tp_px=2_200)))
    o = next(c for c in hl.calls if c[0] == "order")
    assert (o[7], o[8]) == (1_900, 2_200)
    view = {o["kind"]: o for o in run(m.orders(ADDR, NET))}
    assert view["sl"]["trigger_px"] == 1_900 and view["tp"]["trigger_px"] == 2_200
    assert view["sl"]["side"] == "short" and view["sl"]["reduce_only"] and not view["sl"]["position_level"]
    pos = run(m.positions(ADDR, NET))[0]
    assert (pos["sl"], pos["tp"]) == (1_900, 2_200)

    hl.calls.clear()
    out = run(m.place(ADDR, NET, "k", order(side="short", type="limit", limit_px=2_100, sl_px=2_200, tp_px=1_900)))
    o = next(c for c in hl.calls if c[0] == "order")
    assert out["result"]["status"] == "resting" and (o[7], o[8]) == (2_200, 1_900)


def test_warning_when_an_algo_holds_the_coin(env):
    m, store, hl = env
    hl.pos["BTC"] = 0.004
    store.record_open(ADDR, NET, "aurelis-v2", "BTC", side="LONG", size=0.004, entry_px=50_000, engine_entry=50_000, open_key="k1")
    out = run(m.place(ADDR, NET, "k", order(coin="BTC", size=0.001)))
    assert out["warning"] == "Aurelis V2 (LONG) algo is managing BTC. This manual order changes the same net position."
    assert store.recent_log(ADDR, NET)[0]["strategy_id"] == "aurelis-v2"
    assert run(m.place(ADDR, NET, "k", order(coin="ETH")))["warning"] is None
    info = run(m.trade_info(ADDR, NET, "BTC"))
    assert info["algo"] == {"name": "Aurelis V2", "side": "LONG"}
    assert info["position"] == {"side": "LONG", "size": 0.005, "entry": 50_000.0}


def test_trade_info_shape(env):
    m, _, hl = env
    info = run(m.trade_info(ADDR, NET, "ETH"))
    assert info == {"coin": "ETH", "margin_mode": "cross", "leverage": 3, "max_leverage": 25, "sz_decimals": 4, "mark": 2_000.0,
                    "available_usd": 900.5, "available_usd_by_side": {"long": 900.5, "short": 880.25}, "min_order_usd": 10,
                    "position": None, "algo": None}


def test_set_leverage_is_cross_and_bounded(env):
    m, store, hl = env
    run(m.set_leverage(ADDR, NET, "k", "BTC", 5))
    assert hl.calls[-1] == ("leverage", "BTC", 5, True)
    info = run(m.trade_info(ADDR, NET, "BTC"))
    assert (info["leverage"], info["margin_mode"]) == (5, "cross")
    for bad in (0, 41, 2.5, "x", None):
        with pytest.raises(OrderError) as e:
            run(m.set_leverage(ADDR, NET, "k", "BTC", bad))
        assert e.value.status == 422 and "from 1 to 40" in e.value.detail
    assert "leverage set to 5x cross" in store.recent_log(ADDR, NET)[0]["detail"]


def test_list_cancel_and_cancel_all_only_touch_limits(env):
    m, _, hl = env
    hl.pos["ETH"] = 0.1
    sl = hl._add("ETH", "A", "sl", 1_800, 0.1, trigger=1_800, reduce_only=True)
    eth_lim = hl._add("ETH", "B", "limit", 1_500, 0.02, tif="Gtc")
    btc_lim = hl._add("BTC", "A", "limit", 60_000, 0.001, tif="Alo")
    btc_lim2 = hl._add("BTC", "B", "limit", 40_000, 0.001, tif="Gtc")
    hl.orders.append({"coin": "SOL", "oid": 1, "side": "B", "isTrigger": False, "orderType": "Limit", "sz": "1", "timestamp": 1})
    view = run(m.orders(ADDR, NET))
    assert [o["oid"] for o in view] == [btc_lim2, btc_lim, eth_lim, sl]  # newest first, SOL hidden
    assert view[1]["side"] == "short" and view[1]["tif"] == "Alo" and view[3]["kind"] == "sl" and view[3]["tif"] is None

    run(m.cancel(ADDR, NET, "k", "BTC", btc_lim2))
    with pytest.raises(OrderError) as e:
        run(m.cancel(ADDR, NET, "k", "BTC", btc_lim2))
    assert e.value.status == 404
    with pytest.raises(OrderError) as e:
        run(m.cancel(ADDR, NET, "k", "BTC", eth_lim))  # wrong coin
    assert e.value.status == 404

    assert run(m.cancel_all(ADDR, NET, "k", "ETH")) == 1
    assert {o["oid"] for o in hl.orders} == {sl, btc_lim, 1}
    assert run(m.cancel_all(ADDR, NET, "k", None)) == 1
    assert {o["oid"] for o in hl.orders} == {sl, 1}  # stop-loss kept


def test_format_orders_shape():
    raw = [{"coin": "ETH", "side": "A", "limitPx": "1540.2", "sz": "0.0169", "oid": 7, "timestamp": 5, "triggerCondition": "Price above 1621.3",
            "isTrigger": True, "triggerPx": "1621.3", "children": [], "isPositionTpsl": True, "reduceOnly": True,
            "orderType": "Take Profit Market", "origSz": "0.0169", "tif": None, "cloid": None}]
    assert format_orders(raw) == [{"oid": 7, "coin": "ETH", "side": "short", "kind": "tp", "limit_px": 1540.2, "trigger_px": 1621.3,
                                   "size": 0.0169, "orig_size": 0.0169, "reduce_only": True, "tif": None, "position_level": True,
                                   "timestamp": 5}]


def test_exchange_place_order_builds_normal_tpsl(monkeypatch):
    """The real client: one entry + reduce-only trigger children under grouping normalTpsl."""
    from hl_exchange import HyperliquidExchange
    ex = HyperliquidExchange("testnet")
    sent = {}

    async def fake_asset(coin):
        return META[coin]

    async def fake_exchange(key, action):
        sent.update(action)
        return {"status": "ok", "response": {"data": {"statuses": [{"filled": {"totalSz": "0.01", "avgPx": "2000", "oid": 9}},
                                                                   "waitingForTrigger", {"error": "bad tp"}]}}}
    monkeypatch.setattr(ex, "asset", fake_asset)
    monkeypatch.setattr(ex, "_exchange", fake_exchange)
    out = asyncio.run(ex.place_order("k", "ETH", True, 0.01, 2020.0, tif="Ioc", sl_px=1900.0, tp_px=2200.0))
    assert sent["grouping"] == "normalTpsl" and len(sent["orders"]) == 3
    entry, sl, tp = sent["orders"]
    assert entry["t"] == {"limit": {"tif": "Ioc"}} and entry["r"] is False and entry["b"] is True
    assert sl["b"] is False and sl["r"] is True and sl["s"] == "0.01" and sl["t"]["trigger"] == {"isMarket": True, "triggerPx": "1900", "tpsl": "sl"}
    assert tp["t"]["trigger"]["tpsl"] == "tp" and float(sl["p"]) < 1900
    assert out["filled"] == 0.01 and out["tpsl_error"] == "bad tp"
    asyncio.run(ex.place_order("k", "ETH", False, 0.01, 2100.0, tif="Gtc"))
    assert sent["grouping"] == "na" and len(sent["orders"]) == 1


# ------------------------------------------------------------------ HTTP
def test_http_contract(tmp_path, monkeypatch):
    monkeypatch.delenv("QUENTRA_EXECUTION", raising=False)
    monkeypatch.setattr(execution_api, "algo_catalog", lambda: [])
    import position_api
    import wallet_api
    monkeypatch.setattr(position_api, "label_algos", lambda positions, *a, **k: positions)
    wallets = WalletStore(db_path=tmp_path / "w.db", key_file=tmp_path / "k.key")
    wallet_api.configure(wallet_store=wallets, transport=httpx.MockTransport(lambda r: httpx.Response(200, json=[])))
    store = ExecutionStore(tmp_path / "w.db")
    hl = FakeHL()
    order_api.configure(OrderManager(store, Executor(store, wallets, lambda: NET, exchange_factory=lambda n: hl)))
    app = FastAPI()
    app.include_router(order_api.router)
    client = TestClient(app, base_url="https://quentra.test")
    body = {"coin": "ETH", "side": "long", "type": "market", "size": 0.01, "sl_px": 1_900, "tp_px": 2_200}
    try:
        assert client.get("/api/wallet/trade-info?coin=ETH").status_code == 401
        assert client.post("/api/wallet/orders", json=body).status_code == 401
        assert client.get("/api/wallet/orders").status_code == 401
        client.cookies.set("quentra_wallet", wallets.create_session(ADDR))
        assert client.get("/api/wallet/trade-info?coin=ETH").json()["leverage"] == 3  # reads need no agent
        assert client.get("/api/wallet/orders").json() == {"orders": []}
        assert client.post("/api/wallet/orders", json=body).status_code == 409
        assert client.post("/api/wallet/leverage", json={"coin": "ETH", "leverage": 5}).status_code == 409
        assert client.delete("/api/wallet/orders/ETH/1").status_code == 409
        assert client.post("/api/wallet/orders/cancel-all", json={"coin": "ETH"}).status_code == 409
        agent_id = wallets.create_pending_agent(ADDR, NET, "0xAgent", "0x" + "11" * 32, 1, 1)
        wallets.activate_agent(agent_id)

        r = client.post("/api/wallet/orders", json=body)
        assert r.status_code == 200, r.text
        j = r.json()
        assert set(j) == {"result", "warning", "orders", "positions"}
        assert j["result"]["status"] == "filled" and j["warning"] is None
        assert {o["kind"] for o in j["orders"]} == {"sl", "tp"} and j["positions"][0]["coin"] == "ETH"

        r = client.post("/api/wallet/orders", json={**body, "size": 0.001, "sl_px": None, "tp_px": None})
        assert r.status_code == 422 and isinstance(r.json()["detail"], str) and "minimum" in r.json()["detail"]
        assert client.post("/api/wallet/orders", json={"coin": "ETH"}).status_code == 422
        assert client.get("/api/wallet/trade-info?coin=DOGE").status_code == 422

        r = client.post("/api/wallet/orders", json={"coin": "ETH", "side": "short", "type": "limit", "size": 0.01, "limit_px": 2_500})
        lim = r.json()["result"]["oid"]
        assert r.json()["result"]["status"] == "resting"
        r = client.post("/api/wallet/leverage", json={"coin": "ETH", "leverage": 7})
        assert r.status_code == 200 and r.json()["leverage"] == 7 and r.json()["margin_mode"] == "cross"
        assert client.post("/api/wallet/leverage", json={"coin": "ETH", "leverage": 99}).status_code == 422

        r = client.delete(f"/api/wallet/orders/ETH/{lim}")
        assert r.status_code == 200 and lim not in [o["oid"] for o in r.json()["orders"]]
        assert client.delete(f"/api/wallet/orders/ETH/{lim}").status_code == 404

        client.post("/api/wallet/orders", json={"coin": "ETH", "side": "long", "type": "limit", "size": 0.01, "limit_px": 1_500})
        r = client.post("/api/wallet/orders/cancel-all", json={"coin": "ETH"})
        assert r.json()["cancelled"] == 1 and {o["kind"] for o in r.json()["orders"]} == {"sl", "tp"}
        assert client.post("/api/wallet/orders/cancel-all", json={}).json()["cancelled"] == 0

        evil = {"origin": "https://evil.test"}
        assert client.post("/api/wallet/orders", json=body, headers=evil).status_code == 403
        assert client.delete("/api/wallet/orders/ETH/1", headers=evil).status_code == 403
        assert client.post("/api/wallet/leverage", json={"coin": "ETH", "leverage": 2}, headers=evil).status_code == 403
        assert client.post("/api/wallet/orders/cancel-all", json={}, headers=evil).status_code == 403
        assert client.get("/api/wallet/trade-info", headers=evil).status_code == 403

        monkeypatch.setenv("QUENTRA_EXECUTION", "off")
        assert client.post("/api/wallet/orders", json=body).status_code == 403  # execution disabled, as position_api
    finally:
        order_api.configure()
        wallet_api.configure()


def test_failed_read_back_does_not_report_a_placed_order_as_failed(tmp_path, monkeypatch):
    monkeypatch.delenv("QUENTRA_EXECUTION", raising=False)
    import wallet_api
    wallets = WalletStore(db_path=tmp_path / "w.db", key_file=tmp_path / "k.key")
    wallet_api.configure(wallet_store=wallets, transport=httpx.MockTransport(lambda r: httpx.Response(200, json=[])))
    store = ExecutionStore(tmp_path / "w.db")
    hl = FakeHL()
    order_api.configure(OrderManager(store, Executor(store, wallets, lambda: NET, exchange_factory=lambda n: hl)))
    app = FastAPI()
    app.include_router(order_api.router)
    client = TestClient(app, base_url="https://quentra.test")
    client.cookies.set("quentra_wallet", wallets.create_session(ADDR))
    wallets.activate_agent(wallets.create_pending_agent(ADDR, NET, "0xAgent", "0x" + "11" * 32, 1, 1))

    async def down(user):
        raise ExchangeError("Hyperliquid unreachable (ConnectTimeout)")
    hl.open_orders = down
    try:
        r = client.post("/api/wallet/orders", json={"coin": "ETH", "side": "long", "type": "market", "size": 0.01})
        assert r.status_code == 200 and r.json()["result"]["status"] == "filled"
        assert r.json()["orders"] is None and "Refreshing orders/positions" in r.json()["warning"]
        assert hl.pos["ETH"] == pytest.approx(0.01)
    finally:
        order_api.configure()
        wallet_api.configure()


def test_orders_and_automation_follow_the_wallets_chosen_network(tmp_path, monkeypatch):
    import httpx
    import order_api
    import position_api
    import wallet_api
    monkeypatch.setattr(position_api, "label_algos", lambda positions, *a, **k: positions)
    monkeypatch.delenv("QUENTRA_EXECUTION", raising=False)
    monkeypatch.delenv("QUENTRA_EXECUTION_MAINNET", raising=False)
    wallets = WalletStore(db_path=tmp_path / "w.db", key_file=tmp_path / "k.key")
    wallet_api.configure(wallet_store=wallets, transport=httpx.MockTransport(lambda r: httpx.Response(200, json=[])))
    store = ExecutionStore(tmp_path / "w.db")
    venues = {"testnet": FakeHL(), "mainnet": FakeHL()}
    exe = Executor(store, wallets, lambda: ["testnet", "mainnet"], exchange_factory=lambda n: venues[n])
    order_api.configure(OrderManager(store, exe))
    execution_api.configure(store=store, exe=exe)
    app = FastAPI()
    app.include_router(order_api.router)
    app.include_router(execution_api.router)
    client = TestClient(app, base_url="https://quentra.test")
    client.cookies.set("quentra_wallet", wallets.create_session(ADDR))
    body = {"coin": "ETH", "side": "long", "type": "market", "size": 0.01}
    try:
        wallets.activate_agent(wallets.create_pending_agent(ADDR, "testnet", "0xT", "0x" + "11" * 32, 1, 1))
        assert client.post("/api/wallet/orders", json=body).status_code == 200
        placed = lambda n: sum(1 for c in venues[n].calls if c[0] == "order")
        assert placed("testnet") == 1 and placed("mainnet") == 0

        wallets.set_network_pref(ADDR, "mainnet")
        snap = client.get("/api/wallet/execution").json()
        assert snap["network"] == "mainnet" and snap["execution_available"] is False and snap["agent_active"] is False
        r = client.post("/api/wallet/orders", json=body)
        assert r.status_code == 403 and "mainnet" in r.json()["detail"]          # mainnet gate closed
        assert client.put("/api/wallet/execution", json={"trading_enabled": True}).status_code == 403

        monkeypatch.setenv("QUENTRA_EXECUTION_MAINNET", "1")
        assert client.post("/api/wallet/orders", json=body).status_code == 409   # the testnet agent does not count
        wallets.activate_agent(wallets.create_pending_agent(ADDR, "mainnet", "0xM", "0x" + "22" * 32, 1, 1))
        before = placed("testnet")
        assert client.post("/api/wallet/orders", json=body).status_code == 200
        assert placed("mainnet") == 1 and placed("testnet") == before
        assert client.put("/api/wallet/execution", json={"trading_enabled": True}).json()["settings"]["trading_enabled"] is True
        assert store.settings(ADDR, "testnet")["trading_enabled"] is False        # settings are per network
    finally:
        order_api.configure(None)
        execution_api.configure()
