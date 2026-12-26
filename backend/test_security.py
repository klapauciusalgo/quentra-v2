"""Hardening: admin gate, demo signals, host/origin checks, limits, CSP, WebSocket isolation."""
import asyncio
import time

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

import binance_ws
import main
import security
import wallet_api
from wallet_store import WalletStore

ADDR, ADMIN = "0x" + "ab" * 20, "0x" + "cd" * 20
ADMIN_CALLS = ["/api/signals/close?strategy_id=pippo-30m-alpha", "/api/floor/simulate-signal", "/api/floor/select-agent?agent_id=quant"]


@pytest.fixture
def store(tmp_path, monkeypatch):
    s = WalletStore(db_path=tmp_path / "wallet.db", key_file=tmp_path / "secrets" / "k")
    monkeypatch.setattr(wallet_api, "_store", s)
    monkeypatch.setattr(main, "LOCAL_ADMIN_MODE", False)
    return s


def client_for(store, address=None):
    c = TestClient(main.app, base_url="https://quentra.test")
    if address:
        c.cookies.set("quentra_wallet", store.create_session(address), domain="quentra.test", path="/api")
    return c


# ------------------------------------------------------------- admin gate
@pytest.mark.parametrize("path", ADMIN_CALLS)
def test_shared_state_is_admin_only_even_for_pro_wallets(store, monkeypatch, path):
    monkeypatch.delenv("QUENTRA_ADMIN_WALLETS", raising=False)
    sent = []

    async def broadcast(message):
        sent.append(message)

    monkeypatch.setattr(main.binance_manager, "broadcast", broadcast)
    assert client_for(store).post(path).status_code == 401
    store.set_plan(ADDR, "pro")
    assert client_for(store, ADDR).post(path).status_code == 403
    monkeypatch.setenv("QUENTRA_ADMIN_WALLETS", ADMIN)
    assert client_for(store, ADDR).post(path).status_code == 403
    assert sent == []


def test_listed_admin_passes_the_gate_but_not_from_another_site(store, monkeypatch):
    monkeypatch.setenv("QUENTRA_ADMIN_WALLETS", f" {ADMIN.upper().replace('0X', '0x')} ,")
    before = main.floor_engine.active_agent_id
    try:
        c = client_for(store, ADMIN)
        assert c.post(ADMIN_CALLS[2]).status_code == 200
        assert c.post(ADMIN_CALLS[2], headers={"origin": "https://evil.test"}).status_code == 403
    finally:
        main.floor_engine.active_agent_id = before


def test_demo_signals_never_reach_the_executor():
    from executor import Executor

    exe = Executor(store=None, wallets=None, network=lambda: ["testnet"])  # any store access would raise
    asyncio.run(exe.submit({"type": "NEW_SIGNAL", "simulated": True, "ticket": {}}))
    asyncio.run(exe.submit({"type": "NEW_SIGNAL", "ticket": {"simulated": True}}))
    assert exe._queue.empty() and exe._worker is None
    asyncio.run(exe.handle({"type": "NEW_SIGNAL", "simulated": True, "asset": "BTCUSDT", "strategy_id": "x", "ticket": {}}))


# ----------------------------------------------------------- host / origin
def test_forwarded_host_cannot_choose_the_sign_in_domain(store):
    c = client_for(store)
    r = c.post("/api/wallet/challenge", json={"address": ADDR}, headers={"x-forwarded-host": "evil.test"})
    assert r.status_code == 200 and "evil.test" not in r.json()["message"] and "quentra.test" in r.json()["message"]
    r = c.post("/api/wallet/challenge", json={"address": ADDR}, headers={"x-forwarded-host": "evil.test", "origin": "https://evil.test"})
    assert r.status_code == 403


def test_allowed_hosts_are_enforced_when_configured(store, monkeypatch):
    c = client_for(store)
    monkeypatch.setenv("QUENTRA_ALLOWED_HOSTS", "app.quentra.test")
    assert c.post("/api/wallet/challenge", json={"address": ADDR}).status_code == 403
    monkeypatch.setenv("QUENTRA_ALLOWED_HOSTS", "quentra.test")
    assert c.post("/api/wallet/challenge", json={"address": ADDR}).status_code == 200
    local = TestClient(main.app, base_url="http://localhost:8090")
    assert local.post("/api/wallet/challenge", json={"address": ADDR}).status_code == 200


def test_other_sites_cannot_read_the_api(store):
    r = client_for(store, ADDR).get("/api/wallet/me", headers={"origin": "https://evil.test"})
    assert "access-control-allow-origin" not in r.headers
    assert client_for(store).get("/openapi.json").status_code == 404


# ----------------------------------------------------------------- privacy
def test_portfolio_needs_sign_in_and_hides_other_wallets_algos(store, monkeypatch):
    import portfolio_report
    import position_api

    class Client:
        def __getattr__(self, name):
            async def call(*_a, **_k):
                return ([], False) if name.endswith("_between") else {}
            return call

    labelled = []
    monkeypatch.setattr(main, "_hl_client", lambda _net="testnet": Client())
    monkeypatch.setattr(portfolio_report, "build_report", lambda **_k: {"positions": [], "daily": {}})
    monkeypatch.setattr(position_api, "label_algos", lambda _p, addr, _n: labelled.append(addr))
    url = f"/api/portfolio/hyperliquid?address={ADMIN}"
    assert client_for(store).get(url).status_code == 401
    c = client_for(store, ADDR)
    assert c.get(url).status_code == 200 and labelled == []
    assert c.get("/api/wallet/portfolio").status_code == 200 and labelled == [ADDR]


# ------------------------------------------------------------------ limits
def guarded_app():
    app = FastAPI()

    @app.api_route("/api/echo", methods=["GET", "POST"])
    async def echo(request: Request):
        return {"size": len(await request.body())}

    app.add_middleware(security.RequestGuard)
    return app


def test_api_requests_are_rate_limited_per_client(monkeypatch):
    monkeypatch.setattr(security, "API_WRITE_LIMIT", (3, 60))
    app = guarded_app()
    c = TestClient(app, client=("198.51.100.1", 1))
    assert [c.post("/api/echo").status_code for _ in range(4)] == [200, 200, 200, 429]
    # a direct client cannot dodge the limit with a forged proxy header
    assert c.post("/api/echo", headers={"cf-connecting-ip": "203.0.113.1"}).status_code == 429
    assert c.get("/api/echo").status_code == 200  # reads are counted separately
    assert TestClient(app, client=("198.51.100.2", 1)).post("/api/echo").status_code == 200


def test_oversized_bodies_are_rejected_with_and_without_a_length():
    c = TestClient(guarded_app())
    big = b"x" * (security.MAX_BODY_BYTES + 1)
    assert c.post("/api/echo", content=big).status_code == 413
    assert c.post("/api/echo", content=iter([big[:40_000], big[40_000:]])).status_code == 413
    assert c.post("/api/echo", content=iter([b"ab", b"cd"])).json() == {"size": 4}


def test_client_key_trusts_the_proxy_header_only_from_this_machine():
    assert security.client_key("127.0.0.1", "203.0.113.9") == "203.0.113.9"
    assert security.client_key("198.51.100.7", "203.0.113.9") == "198.51.100.7"
    assert security.client_key("2001:db8::1", None) == security.client_key("2001:db8::ffff", None)
    assert security.client_key("::ffff:198.51.100.7", None) == "198.51.100.7"
    assert security.client_key(None, None) == "unknown"


def test_limiter_memory_is_bounded(monkeypatch):
    monkeypatch.setattr(security.RateLimiter, "MAX_KEYS", 50)
    lim = security.RateLimiter()
    for i in range(500):
        lim.hit("b", str(i), 5, 60)
    assert len(lim._hits) <= 50


def test_non_finite_order_numbers_are_rejected():
    from order_api import _f
    from position_api import TpslIn

    assert _f("nan", -1) == -1 and _f(float("inf")) == 0.0 and _f("1.5") == 1.5
    with pytest.raises(ValueError):
        TpslIn(sl_px=float("inf"))


# --------------------------------------------------------------------- CSP
def test_app_shell_only_runs_its_own_scripts():
    c = TestClient(main.app)
    for path in ("/", "/app", "/nope"):
        r = c.get(path)
        script = next(d for d in r.headers["content-security-policy"].split("; ") if d.startswith("script-src"))
        assert "unsafe" not in script and script.count("'sha256-") == r.text.count("<script>") == 1
        assert "frame-ancestors 'none'" in r.headers["content-security-policy"]


# --------------------------------------------------------------- WebSocket
class FakeSocket:
    def __init__(self, stalled=False, ip="198.51.100.1"):
        self.stalled, self.sent, self.closed = stalled, [], None
        self.client = type("C", (), {"host": ip})()
        self.headers = {}

    async def accept(self):
        pass

    async def send_text(self, text):
        if self.stalled:
            await asyncio.sleep(3600)
        self.sent.append(text)

    async def close(self, code=1000):
        self.closed = code


def test_a_stalled_browser_does_not_delay_signals_or_other_clients(monkeypatch):
    monkeypatch.setattr(binance_ws, "WS_QUEUE_SIZE", 5)

    async def scenario():
        m = binance_ws.BinanceManager()
        got = []

        async def listener(message):
            got.append(message)

        m.listeners.append(listener)
        bad, good = FakeSocket(stalled=True), FakeSocket()
        assert await m.register(bad) and await m.register(good)
        start = time.monotonic()
        for i in range(20):
            await m.broadcast({"type": "TICKER", "n": i})
            await asyncio.sleep(0)
        await asyncio.sleep(0.05)
        assert time.monotonic() - start < 1
        assert len(got) == 20 and len(good.sent) == 21  # snapshot + 20
        assert bad not in m.connected_clients and bad.closed == 1013
        assert good in m.connected_clients
        m.unregister(good)

    asyncio.run(scenario())


def test_websocket_connections_are_capped_per_ip(monkeypatch):
    monkeypatch.setattr(binance_ws, "MAX_WS_CLIENTS_PER_IP", 2)

    async def scenario():
        m = binance_ws.BinanceManager()
        socks = [FakeSocket() for _ in range(3)]
        assert [await m.register(s) for s in socks] == [True, True, False]
        assert socks[2].closed == 1013
        assert await m.register(FakeSocket(ip="198.51.100.2"))
        for s in list(m.connected_clients):
            m.unregister(s)
        await asyncio.sleep(0)

    asyncio.run(scenario())
