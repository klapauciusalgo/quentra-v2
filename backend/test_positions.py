"""Positions panel: TP/SL and close actions on manual and algo positions."""
import asyncio

import pytest

from execution_store import ExecutionStore
from executor import Executor
from hl_exchange import ExchangeError
from portfolio_report import attach_tpsl
from position_api import PositionError, PositionManager, label_algos
from wallet_store import WalletStore

ADDR = "0x1111111111111111111111111111111111111111"
NET = "testnet"


class FakeHL:
    """Just enough Hyperliquid: positions, mids, trigger orders, position-level TP/SL."""

    def __init__(self):
        self.pos = {}
        self.mids = {"BTC": 50_000.0, "ETH": 2_000.0}
        self.orders = []
        self.next_oid = 1000
        self.calls = []

    def _oid(self):
        self.next_oid += 1
        return self.next_oid

    async def position(self, user, coin):
        return self.pos.get(coin, 0.0)

    async def mid(self, coin):
        return self.mids[coin]

    async def open_orders(self, user):
        return [dict(o) for o in self.orders]

    async def info(self, body):
        if body["type"] == "allMids":
            return {k: str(v) for k, v in self.mids.items()}
        return {"assetPositions": [{"position": {"coin": c, "szi": str(s), "entryPx": str(self.mids[c]), "unrealizedPnl": "0",
                                                 "returnOnEquity": "0", "leverage": {"type": "cross", "value": 1}}}
                                   for c, s in self.pos.items() if s]}

    def _add(self, coin, close_side, kind, px, size, position_level):
        oid = self._oid()
        self.orders.append({"coin": coin, "oid": oid, "side": close_side, "isTrigger": True, "reduceOnly": True,
                            "orderType": "Stop Market" if kind == "sl" else "Take Profit Market",
                            "triggerPx": str(px), "sz": str(size), "isPositionTpsl": position_level})
        return oid

    async def position_tpsl(self, key, coin, position_is_long, *, sl_px=None, tp_px=None, slippage=0.05):
        self.calls.append(("tpsl", coin, sl_px, tp_px))
        side = "A" if position_is_long else "B"
        for kind, px in (("sl", sl_px), ("tp", tp_px)):
            if px is not None:
                self._add(coin, side, kind, px, 0.0, True)

    async def stop_order(self, key, coin, is_buy, size, trigger_px, slippage=0.05):
        oid = self._add(coin, "B" if is_buy else "A", "sl", round(trigger_px, 2), size, False)
        self.calls.append(("stop", coin, size, round(trigger_px, 2)))
        return {"oid": oid, "trigger_px": round(trigger_px, 2)}

    async def cancel(self, key, coin, oid):
        before = len(self.orders)
        self.orders = [o for o in self.orders if o["oid"] != oid]
        self.calls.append(("cancel", coin, oid))
        if len(self.orders) == before:
            raise ExchangeError("Order was never placed, already canceled, or filled")

    async def market_order(self, key, coin, is_buy, size, *, reduce_only=False, slippage=0.01, mid=None):
        self.calls.append(("market", coin, is_buy, round(size, 8), reduce_only))
        self.pos[coin] = round(self.pos.get(coin, 0.0) + (size if is_buy else -size), 10)
        if not self.pos[coin]:  # Hyperliquid drops position-level TP/SL with the position
            self.orders = [o for o in self.orders if not (o["coin"] == coin and o["isPositionTpsl"])]
        return {"oid": self._oid(), "filled": size, "avg_px": self.mids[coin], "limit_px": 0, "size": size, "status": "filled"}


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def env(tmp_path):
    wallets = WalletStore(db_path=tmp_path / "w.db", key_file=tmp_path / "k.key")
    store = ExecutionStore(tmp_path / "w.db")
    hl = FakeHL()
    exe = Executor(store, wallets, lambda: NET, exchange_factory=lambda net: hl)
    return PositionManager(store, exe), store, hl


def kinds(hl, coin, kind):
    return [o for o in hl.orders if o["coin"] == coin and o["orderType"].startswith("Stop" if kind == "sl" else "Take")]


def test_tpsl_on_a_manual_long_validates_sides_and_replaces_orders(env):
    m, store, hl = env
    hl.pos["BTC"] = 0.01
    with pytest.raises(PositionError, match="below the current price"):
        run(m.set_tpsl(ADDR, NET, "k", "BTC", {"sl": 51_000.0}))
    with pytest.raises(PositionError, match="above the current price"):
        run(m.set_tpsl(ADDR, NET, "k", "BTC", {"tp": 49_000.0}))
    assert hl.orders == []

    run(m.set_tpsl(ADDR, NET, "k", "BTC", {"sl": 48_000.0, "tp": 55_000.0}))
    assert [float(o["triggerPx"]) for o in kinds(hl, "BTC", "sl")] == [48_000.0]
    assert [float(o["triggerPx"]) for o in kinds(hl, "BTC", "tp")] == [55_000.0]
    tp_oid = kinds(hl, "BTC", "tp")[0]["oid"]

    hl.calls.clear()
    run(m.set_tpsl(ADDR, NET, "k", "BTC", {"sl": 49_000.0}))  # TP left out -> unchanged
    assert hl.calls[0][0] == "tpsl" and hl.calls[1][0] == "cancel"  # new stop first, then the old one goes
    assert [float(o["triggerPx"]) for o in kinds(hl, "BTC", "sl")] == [49_000.0]
    assert kinds(hl, "BTC", "tp")[0]["oid"] == tp_oid

    run(m.set_tpsl(ADDR, NET, "k", "BTC", {"tp": None}))  # remove TP
    assert kinds(hl, "BTC", "tp") == [] and len(kinds(hl, "BTC", "sl")) == 1
    assert "Take-profit removed" in store.recent_log(ADDR, NET)[0]["detail"]


def test_short_levels_are_mirrored(env):
    m, _, hl = env
    hl.pos["ETH"] = -1.0
    with pytest.raises(PositionError, match="Stop-loss for a short must be above"):
        run(m.set_tpsl(ADDR, NET, "k", "ETH", {"sl": 1_900.0}))
    run(m.set_tpsl(ADDR, NET, "k", "ETH", {"sl": 2_100.0, "tp": 1_800.0}))
    assert {o["side"] for o in hl.orders} == {"B"}


def test_no_position_is_a_404(env):
    m, _, _ = env
    with pytest.raises(PositionError) as e:
        run(m.set_tpsl(ADDR, NET, "k", "BTC", {"sl": 1.0}))
    assert e.value.status == 404


def algo_position(store, hl, size=0.004):
    hl.pos["BTC"] = size
    pid = store.record_open(ADDR, NET, "pippo-30m-alpha", "BTC", side="LONG", size=size, entry_px=50_000.0,
                            engine_entry=50_000.0, open_key="k1")
    oid = hl._add("BTC", "A", "sl", 47_500.0, size, False)  # the executor's sized stop
    store.update_position(pid, sl_oid=oid, sl_px=47_500.0)
    return pid, oid


def test_algo_stop_can_move_but_not_be_removed_and_db_follows(env):
    m, store, hl = env
    _, exec_oid = algo_position(store, hl)
    with pytest.raises(PositionError, match="always keeps a stop-loss"):
        run(m.set_tpsl(ADDR, NET, "k", "BTC", {"sl": None}))
    run(m.set_tpsl(ADDR, NET, "k", "BTC", {"sl": 49_000.0, "tp": 53_000.0}))
    sls = kinds(hl, "BTC", "sl")
    assert len(sls) == 1 and sls[0]["oid"] != exec_oid and sls[0]["isPositionTpsl"]
    pos = store.open_position(ADDR, NET, "pippo-30m-alpha", "BTC")
    assert pos["sl_oid"] == sls[0]["oid"] and pos["sl_px"] == 49_000.0


def test_partial_close_resizes_algo_position_and_enforces_minimum(env):
    m, store, hl = env
    algo_position(store, hl, size=0.004)  # $200
    with pytest.raises(PositionError, match="below Hyperliquid's \\$10"):
        run(m.close(ADDR, NET, "k", "BTC", 0.04))  # $8
    r = run(m.close(ADDR, NET, "k", "BTC", 0.5))
    assert not r["flat"] and hl.pos["BTC"] == pytest.approx(0.002)
    pos = store.open_position(ADDR, NET, "pippo-30m-alpha", "BTC")
    assert pos["size"] == pytest.approx(0.002)
    sls = kinds(hl, "BTC", "sl")
    assert len(sls) == 1 and float(sls[0]["sz"]) == pytest.approx(0.002) and float(sls[0]["triggerPx"]) == 47_500.0

    r = run(m.close(ADDR, NET, "k", "BTC", 0.95))  # remainder would be $5 -> all of it
    assert r["flat"] and hl.pos["BTC"] == 0 and hl.orders == []
    assert store.open_position(ADDR, NET, "pippo-30m-alpha", "BTC") is None


def test_close_all_flattens_manual_and_algo_positions(env):
    m, store, hl = env
    algo_position(store, hl)
    hl.pos["ETH"] = -0.5
    run(m.set_tpsl(ADDR, NET, "k", "ETH", {"sl": 2_200.0}))
    results = run(m.close_all(ADDR, NET, "k"))
    assert sorted(r["coin"] for r in results if r["ok"]) == ["BTC", "ETH"]
    assert hl.pos == {"BTC": 0.0, "ETH": 0.0} and hl.orders == []
    assert store.open_positions(ADDR, NET) == []


def test_positions_view_has_levels_and_algo_names(env, monkeypatch):
    import execution_api
    m, store, hl = env
    monkeypatch.setattr(execution_api, "algo_catalog", lambda: [{"strategy_id": "pippo-30m-alpha", "coin": "BTC", "name": "Aurelis"}])
    algo_position(store, hl)
    hl.pos["ETH"] = 1.0
    run(m.set_tpsl(ADDR, NET, "k", "ETH", {"sl": 1_900.0, "tp": 2_300.0}))
    view = {p["coin"]: p for p in run(m.positions(ADDR, NET))}
    assert view["BTC"]["algo"] == "Aurelis" and view["BTC"]["sl"] == 47_500.0 and view["BTC"]["tp"] is None
    assert view["ETH"]["algo"] is None and (view["ETH"]["sl"], view["ETH"]["tp"]) == (1_900.0, 2_300.0)


def test_attach_tpsl_picks_the_nearest_closing_orders():
    positions = [{"coin": "BTC", "side": "LONG"}]
    orders = [
        {"coin": "BTC", "oid": 1, "side": "A", "isTrigger": True, "reduceOnly": True, "orderType": "Stop Market", "triggerPx": "45000", "sz": "0"},
        {"coin": "BTC", "oid": 2, "side": "A", "isTrigger": True, "reduceOnly": True, "orderType": "Stop Limit", "triggerPx": "47000", "sz": "0.1"},
        {"coin": "BTC", "oid": 3, "side": "A", "isTrigger": True, "reduceOnly": True, "orderType": "Take Profit Market", "triggerPx": "60000", "sz": "0"},
        {"coin": "BTC", "oid": 4, "side": "B", "isTrigger": True, "reduceOnly": True, "orderType": "Stop Market", "triggerPx": "52000", "sz": "0"},
        {"coin": "BTC", "oid": 5, "side": "A", "isTrigger": False, "reduceOnly": False, "orderType": "Limit", "triggerPx": "0", "sz": "1"},
    ]
    p = attach_tpsl(positions, orders)[0]
    assert (p["sl"], p["tp"], p["sl_orders"], p["tp_orders"]) == (47_000.0, 60_000.0, 2, 1)


def test_api_requires_agent_and_distinguishes_omitted_from_null(tmp_path, monkeypatch):
    import httpx
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    import position_api
    import wallet_api

    monkeypatch.delenv("QUENTRA_EXECUTION", raising=False)
    wallets = WalletStore(db_path=tmp_path / "w.db", key_file=tmp_path / "k.key")
    wallet_api.configure(wallet_store=wallets, transport=httpx.MockTransport(lambda r: httpx.Response(200, json=[])))
    store = ExecutionStore(tmp_path / "w.db")
    hl = FakeHL()
    position_api.configure(PositionManager(store, Executor(store, wallets, lambda: NET, exchange_factory=lambda n: hl)))
    monkeypatch.setattr(position_api, "label_algos", lambda positions, *a, **k: positions)
    app = FastAPI()
    app.include_router(position_api.router)
    client = TestClient(app, base_url="https://quentra.test")
    try:
        assert client.post("/api/wallet/positions/BTC/close", json={}).status_code == 401
        client.cookies.set("quentra_wallet", wallets.create_session(ADDR))
        assert client.post("/api/wallet/positions/BTC/close", json={}).status_code == 409
        agent_id = wallets.create_pending_agent(ADDR, NET, "0xAgent", "0x" + "11" * 32, 1, 1)
        wallets.activate_agent(agent_id)
        assert client.post("/api/wallet/positions/BTC/close", json={}).status_code == 404
        hl.pos["BTC"] = 0.01
        assert client.post("/api/wallet/positions/BTC/tpsl", json={}).status_code == 422
        r = client.post("/api/wallet/positions/BTC/tpsl", json={"sl_px": 48_000, "tp_px": 56_000})
        assert r.status_code == 200 and r.json()["positions"][0]["sl"] == 48_000.0
        r = client.post("/api/wallet/positions/BTC/tpsl", json={"tp_px": None})
        assert r.json()["positions"][0]["tp"] is None and r.json()["positions"][0]["sl"] == 48_000.0
        r = client.post("/api/wallet/positions/BTC/tpsl", json={"sl_px": 51_000})
        assert r.status_code == 422 and "below the current price" in r.json()["detail"]
        assert client.post("/api/wallet/positions/BTC/close", json={"fraction": 1.5}).status_code == 422
        r = client.post("/api/wallet/positions/close-all")
        assert r.status_code == 200 and r.json()["results"][0]["ok"] and r.json()["positions"] == []
        assert client.post("/api/wallet/positions/BTC/tpsl", json={"sl_px": 1}, headers={"origin": "https://evil.test"}).status_code == 403
    finally:
        position_api.configure()
        wallet_api.configure()
