"""Wallet sign-in, encrypted agent storage and the approveAgent relay."""
import json
import os
import stat

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import hl_signing
import wallet_api
from wallet_store import WalletStore

ADDR = "0x" + "ab" * 20


@pytest.fixture
def wstore(tmp_path):
    return WalletStore(db_path=tmp_path / "wallet.db", key_file=tmp_path / "secrets" / "master.key")


def make_client(wstore, handler=None, peer="testclient"):
    calls = []

    def _handler(request: httpx.Request):
        calls.append((request.url.path, json.loads(request.content)))
        return handler(request) if handler else httpx.Response(200, json={"status": "ok", "response": {"type": "default"}})

    wallet_api.configure(wallet_store=wstore, transport=httpx.MockTransport(_handler))
    wallet_api.reset_rate_limits()
    app = FastAPI()
    app.include_router(wallet_api.router)
    return TestClient(app, base_url="https://quentra.test", client=(peer, 50000)), calls


# --------------------------------------------------------------- store
def test_agent_key_is_encrypted_at_rest_and_master_key_is_private(wstore, tmp_path):
    secret = "0x" + "11" * 32
    agent_id = wstore.create_pending_agent(ADDR, "testnet", "0xAgent", secret, 1, 42161)
    raw = (tmp_path / "wallet.db").read_bytes()
    assert secret.encode() not in raw
    key_file = tmp_path / "secrets" / "master.key"
    assert stat.S_IMODE(os.stat(key_file).st_mode) == 0o600
    assert wstore.agent_private_key(wstore.pending_agent(ADDR, "testnet")) == secret
    # a different master key cannot decrypt it
    other = WalletStore(db_path=tmp_path / "wallet.db", key_file=tmp_path / "other.key")
    with pytest.raises(RuntimeError):
        other.agent_private_key(other.pending_agent(ADDR, "testnet"))
    wstore.activate_agent(agent_id)
    assert wstore.active_agent(ADDR, "testnet")["agent_address"] == "0xAgent"


def test_new_approval_replaces_and_wipes_previous_agent(wstore):
    first = wstore.create_pending_agent(ADDR, "testnet", "0xA1", "k1", 1, 1)
    wstore.activate_agent(first)
    second = wstore.create_pending_agent(ADDR, "testnet", "0xA2", "k2", 2, 1)
    wstore.activate_agent(second)
    assert wstore.active_agent(ADDR, "testnet")["agent_address"] == "0xA2"
    with wstore._conn() as c:
        old = dict(c.execute("SELECT * FROM agents WHERE id = ?", (first,)).fetchone())
    assert old["status"] == "replaced" and old["agent_key_enc"] is None
    assert wstore.revoke_agents(ADDR, "testnet") == 1
    assert wstore.active_agent(ADDR, "testnet") is None


def test_nonce_is_single_use_and_bound_to_address(wstore):
    import time
    wstore.put_nonce("n1", ADDR, "msg", time.time() + 60)
    assert wstore.take_nonce("n1", "0x" + "cd" * 20) is None  # wrong address burns it
    wstore.put_nonce("n2", ADDR, "msg", time.time() + 60)
    assert wstore.take_nonce("n2", ADDR) == "msg"
    assert wstore.take_nonce("n2", ADDR) is None
    wstore.put_nonce("n3", ADDR, "msg", time.time() - 1)
    assert wstore.take_nonce("n3", ADDR) is None


def test_sessions_store_only_token_hashes(wstore, tmp_path):
    token = wstore.create_session(ADDR)
    assert token.encode() not in (tmp_path / "wallet.db").read_bytes()
    assert wstore.session_address(token) == ADDR
    wstore.delete_session(token)
    assert wstore.session_address(token) is None
    expired = wstore.create_session(ADDR, ttl_s=-1)
    assert wstore.session_address(expired) is None


# ----------------------------------------------------------------- api
def test_typed_data_matches_hyperliquid_spec():
    typed = hl_signing.approve_agent_typed_data(network="testnet", agent_address="0xAgent", nonce=123, signature_chain_id=421614)
    assert typed["primaryType"] == "HyperliquidTransaction:ApproveAgent"
    assert typed["domain"] == {"name": "HyperliquidSignTransaction", "version": "1", "chainId": 421614,
                               "verifyingContract": "0x0000000000000000000000000000000000000000"}
    assert typed["message"] == {"hyperliquidChain": "Testnet", "agentAddress": "0xAgent", "agentName": "Quentra", "nonce": 123}
    action = hl_signing.approve_agent_action(typed)
    assert action["type"] == "approveAgent" and action["signatureChainId"] == "0x66eee"
    sig = hl_signing.split_signature("0x" + "1" * 64 + "2" * 64 + "01")
    assert sig == {"r": "0x" + "1" * 64, "s": "0x" + "2" * 64, "v": 28}


def test_challenge_rejects_cross_origin_and_bad_address(wstore):
    client, _ = make_client(wstore)
    assert client.post("/api/wallet/challenge", json={"address": "nope"}).status_code == 422
    r = client.post("/api/wallet/challenge", json={"address": ADDR}, headers={"origin": "https://evil.example"})
    assert r.status_code == 403
    r = client.post("/api/wallet/challenge", json={"address": ADDR, "chain_id": 42161}, headers={"origin": "https://quentra.test"})
    assert r.status_code == 200
    msg = r.json()["message"]
    assert msg.startswith("quentra.test wants you to sign in") and "Chain ID: 42161" in msg
    # EIP-4361 requires the EIP-55 checksummed address
    assert "\n0xABaBaBaBABabABabAbAbABAbABabababaBaBABaB\n" in msg
    assert "URI: https://quentra.test" in msg


def test_agent_endpoints_require_a_session(wstore):
    client, _ = make_client(wstore)
    assert client.post("/api/wallet/agent/prepare", json={"chain_id": 1}).status_code == 401
    assert client.post("/api/wallet/agent/approve", json={"signature": "0x"}).status_code == 401
    assert client.get("/api/wallet/me").json()["address"] is None


# --------------------------------------------------- full signing flow
def test_sign_in_and_agent_approval_end_to_end(wstore):
    pytest.importorskip("eth_account")
    from eth_account import Account
    from eth_account.messages import encode_defunct, encode_typed_data

    user = Account.create()
    address = user.address.lower()
    client, calls = make_client(wstore)

    ch = client.post("/api/wallet/challenge", json={"address": user.address, "chain_id": 42161}).json()
    sig = user.sign_message(encode_defunct(text=ch["message"])).signature.hex()
    r = client.post("/api/wallet/verify", json={"address": user.address, "nonce": ch["nonce"], "signature": "0x" + sig.removeprefix("0x")})
    assert r.status_code == 200, r.text
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "secure" in cookie
    # the nonce cannot be replayed
    assert client.post("/api/wallet/verify", json={"address": user.address, "nonce": ch["nonce"], "signature": "0x" + sig.removeprefix("0x")}).status_code == 401

    prep = client.post("/api/wallet/agent/prepare", json={"chain_id": 42161}).json()
    typed = prep["typed_data"]
    assert typed["message"]["agentAddress"] == prep["agent_address"]

    # signed by someone else -> rejected, nothing relayed
    intruder = Account.create()
    bad = intruder.sign_message(encode_typed_data(full_message=typed)).signature.hex()
    assert client.post("/api/wallet/agent/approve", json={"signature": "0x" + bad.removeprefix("0x")}).status_code == 401
    assert calls == []

    good = user.sign_message(encode_typed_data(full_message=typed)).signature.hex()
    r = client.post("/api/wallet/agent/approve", json={"signature": "0x" + good.removeprefix("0x")})
    assert r.status_code == 200, r.text
    assert r.json()["agent"]["status"] == "active"
    path, body = calls[0]
    assert path == "/exchange"
    assert body["action"]["type"] == "approveAgent" and body["action"]["signatureChainId"] == "0xa4b1"
    assert body["nonce"] == typed["message"]["nonce"]
    # the stored key really controls the approved agent address
    agent = wstore.active_agent(address, "testnet")
    assert Account.from_key(wstore.agent_private_key(agent)).address == prep["agent_address"]

    me = client.get("/api/wallet/me").json()
    assert me["address"] == address and me["agent"]["status"] == "active"
    assert client.post("/api/wallet/agent/revoke").json()["revoked"] == 1
    client.post("/api/wallet/logout")
    assert client.get("/api/wallet/me").json()["address"] is None


def test_hyperliquid_rejection_keeps_agent_pending(wstore):
    pytest.importorskip("eth_account")
    from eth_account import Account
    from eth_account.messages import encode_defunct, encode_typed_data

    user = Account.create()
    client, _ = make_client(wstore, handler=lambda req: httpx.Response(
        200, json={"status": "err", "response": f"User or API Wallet {user.address.lower()} does not exist."}))
    ch = client.post("/api/wallet/challenge", json={"address": user.address}).json()
    sig = user.sign_message(encode_defunct(text=ch["message"])).signature.hex()
    client.post("/api/wallet/verify", json={"address": user.address, "nonce": ch["nonce"], "signature": "0x" + sig.removeprefix("0x")})
    typed = client.post("/api/wallet/agent/prepare", json={"chain_id": 1}).json()["typed_data"]
    good = user.sign_message(encode_typed_data(full_message=typed)).signature.hex()
    r = client.post("/api/wallet/agent/approve", json={"signature": "0x" + good.removeprefix("0x")})
    assert r.status_code == 400 and "no Hyperliquid testnet account" in r.json()["detail"]
    assert wstore.active_agent(user.address.lower(), "testnet") is None


def test_must_deposit_error_is_explained():
    msg = "Must deposit before performing actions. User: 0x31990dea73831ef602b1957ff8748a92e874330a"
    assert "no Hyperliquid testnet account" in wallet_api._friendly_hl_error(msg, "testnet")
    assert "no Hyperliquid account" in wallet_api._friendly_hl_error(msg, "mainnet")


# ------------------------------------------------- terminal-wide wallet login
def _sign_in(client, account):
    from eth_account.messages import encode_defunct
    ch = client.post("/api/wallet/challenge", json={"address": account.address, "chain_id": 42161}).json()
    sig = account.sign_message(encode_defunct(text=ch["message"])).signature.hex()
    return client.post("/api/wallet/verify", json={"address": account.address, "nonce": ch["nonce"],
                                                   "signature": "0x" + sig.removeprefix("0x")})


def test_session_cookie_covers_the_whole_api_and_rotates(wstore):
    pytest.importorskip("eth_account")
    from eth_account import Account
    user = Account.create()
    client, _ = make_client(wstore)
    r = _sign_in(client, user)
    assert r.status_code == 200
    cookies = r.headers.get_list("set-cookie")
    assert any("quentra_wallet=" in c and "path=/api;" in c.lower() + ";" and "httponly" in c.lower() for c in cookies)
    first = client.cookies.get("quentra_wallet")
    # signing in again issues a new token and ends the old session
    assert _sign_in(client, user).status_code == 200
    assert client.cookies.get("quentra_wallet") != first
    assert wstore.session_address(first) is None


def test_wrong_signer_and_expired_nonce_are_rejected(wstore):
    pytest.importorskip("eth_account")
    from eth_account import Account
    from eth_account.messages import encode_defunct
    user, other = Account.create(), Account.create()
    client, _ = make_client(wstore)
    ch = client.post("/api/wallet/challenge", json={"address": user.address}).json()
    sig = other.sign_message(encode_defunct(text=ch["message"])).signature.hex()
    r = client.post("/api/wallet/verify", json={"address": user.address, "nonce": ch["nonce"], "signature": "0x" + sig.removeprefix("0x")})
    assert r.status_code == 401
    # the nonce was consumed by the failed attempt
    good = user.sign_message(encode_defunct(text=ch["message"])).signature.hex()
    r = client.post("/api/wallet/verify", json={"address": user.address, "nonce": ch["nonce"], "signature": "0x" + good.removeprefix("0x")})
    assert r.status_code == 401
    assert client.get("/api/wallet/me").json()["address"] is None


def test_sign_in_is_rate_limited_per_ip(wstore):
    client, _ = make_client(wstore, peer="127.0.0.1")  # a local proxy
    limit, _window = wallet_api.RATE_LIMITS["challenge"]
    for _ in range(limit):
        assert client.post("/api/wallet/challenge", json={"address": ADDR}).status_code == 200
    r = client.post("/api/wallet/challenge", json={"address": ADDR})
    assert r.status_code == 429 and "Retry-After" in r.headers
    # another client IP is not affected
    r = client.post("/api/wallet/challenge", json={"address": ADDR}, headers={"cf-connecting-ip": "203.0.113.9"})
    assert r.status_code == 200


def test_logout_all_ends_every_session_and_sessions_are_capped(wstore):
    import wallet_store
    tokens = [wstore.create_session(ADDR) for _ in range(wallet_store.MAX_SESSIONS_PER_WALLET + 3)]
    alive = [t for t in tokens if wstore.session_address(t)]
    assert len(alive) == wallet_store.MAX_SESSIONS_PER_WALLET and alive == tokens[-len(alive):]
    client, _ = make_client(wstore)
    client.cookies.set("quentra_wallet", tokens[-1], domain="quentra.test", path="/api")
    r = client.post("/api/wallet/logout-all")
    assert r.status_code == 200 and r.json()["sessions_ended"] == wallet_store.MAX_SESSIONS_PER_WALLET
    assert all(wstore.session_address(t) is None for t in tokens)
    assert client.post("/api/wallet/logout-all").status_code == 401


def test_terminal_access_comes_from_the_wallet_session(wstore, monkeypatch):
    import asyncio
    import main
    from starlette.requests import Request

    wallet_api.configure(wallet_store=wstore)
    monkeypatch.setattr(main, "LOCAL_ADMIN_MODE", False)

    def req(cookie=None):
        headers = [(b"cookie", f"quentra_wallet={cookie}".encode())] if cookie else []
        return Request({"type": "http", "method": "GET", "path": "/api/strategies", "headers": headers})

    assert asyncio.run(main.request_verified_user(req())) is None
    assert asyncio.run(main.request_verified_user(req("forged-token"))) is None
    assert asyncio.run(main.request_has_pro_access(req())) is False
    token = wstore.create_session(ADDR)
    user = asyncio.run(main.request_verified_user(req(token)))
    assert user["address"] == ADDR
    assert asyncio.run(main.request_has_pro_access(req(token))) is True
    wstore.delete_session(token)
    assert asyncio.run(main.request_verified_user(req(token))) is None


def test_security_headers_refuse_framing():
    import main
    from fastapi.testclient import TestClient
    r = TestClient(main.app).get("/api/wallet/config")
    assert r.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff"


# ------------------------------------------------------------ Regular / Pro
def test_wallets_default_to_regular_and_plans_are_stored(wstore):
    assert wstore.plan(ADDR) == "regular"
    wstore.set_plan(ADDR.upper().replace("0X", "0x"), "pro", note="test")
    assert wstore.plan(ADDR) == "pro"
    assert wstore.plans()[0]["address"] == ADDR
    wstore.set_plan(ADDR, "regular")
    assert wstore.plan(ADDR) == "regular" and wstore.plans() == []
    with pytest.raises(ValueError):
        wstore.set_plan(ADDR, "gold")


def test_me_reports_the_plan(wstore):
    client, _ = make_client(wstore)
    assert client.get("/api/wallet/me").json()["plan"] is None
    token = wstore.create_session(ADDR)
    client.cookies.set("quentra_wallet", token, domain="quentra.test", path="/api")
    assert client.get("/api/wallet/me").json()["plan"] == "regular"
    wstore.set_plan(ADDR, "pro")
    assert client.get("/api/wallet/me").json()["plan"] == "pro"


def test_regular_wallet_sees_trades_but_not_the_rules():
    from entitlements import redact_strategy_payload
    strategy = {
        "id": "s", "logic_summary": "secret thesis", "recommended_for": "secret profile",
        "parameters": {"timeframe": "30m", "entry_swing": "36 bars", "regime_filter": "4H SMA 111", "commission": "0.09%"},
        "markers": [{"time": 1}], "active_ticket": {"entry_price": 1},
        "trades": [{"trade_no": 1, "status": "CLOSED", "entry_price": 100.0, "exit_price": 110.0, "stop_loss": 95.0}],
    }
    regular = redact_strategy_payload(strategy, is_pro=True, can_view_rules=False)
    assert "logic_summary" not in regular and "recommended_for" not in regular
    assert regular["parameters"] == {"timeframe": "30m", "commission": "0.09%"}
    assert regular["locked_parameters"] == ["entry_swing", "regime_filter"]
    assert "secret" not in json.dumps(regular) and "36 bars" not in json.dumps(regular)
    # the rest of the signed-in view is unchanged
    assert regular["markers"] and regular["active_ticket"] and regular["trades"][0]["entry_price"] == 100.0
    assert regular["entitlements"] == {"strategy_logic": True, "execution_parameters": True, "strategy_rules": False}

    pro = redact_strategy_payload(strategy, is_pro=True, can_view_rules=True)
    assert pro["logic_summary"] == "secret thesis" and pro["parameters"]["entry_swing"] == "36 bars"
    assert pro["entitlements"]["strategy_rules"] is True and "locked_parameters" not in pro

    anon = redact_strategy_payload(strategy, is_pro=False)
    assert "secret" not in json.dumps(anon) and anon["entitlements"]["strategy_rules"] is False


def test_strategy_rules_follow_the_wallet_plan(wstore, monkeypatch):
    import asyncio
    import main
    from starlette.requests import Request

    wallet_api.configure(wallet_store=wstore)
    monkeypatch.setattr(main, "LOCAL_ADMIN_MODE", False)
    token = wstore.create_session(ADDR)
    req = lambda: Request({"type": "http", "method": "GET", "path": "/", "headers": [(b"cookie", f"quentra_wallet={token}".encode())]})
    assert asyncio.run(main.request_has_pro_access(req())) is True
    assert asyncio.run(main.request_can_view_rules(req())) is False
    wstore.set_plan(ADDR, "pro")
    assert asyncio.run(main.request_can_view_rules(req())) is True
    anon = Request({"type": "http", "method": "GET", "path": "/", "headers": []})
    assert asyncio.run(main.request_can_view_rules(anon)) is False


def test_manage_plans_cli(wstore, monkeypatch, capsys):
    import manage_plans
    monkeypatch.setattr(manage_plans, "WalletStore", lambda: wstore)
    assert manage_plans.main(["pro", ADDR, "--note", "x"]) == 0
    assert wstore.plan(ADDR) == "pro"
    assert manage_plans.main(["list"]) == 0 and ADDR in capsys.readouterr().out
    assert manage_plans.main(["regular", ADDR]) == 0 and wstore.plan(ADDR) == "regular"
    assert manage_plans.main(["pro", "nope"]) == 2


# ------------------------------------------------------ testnet / mainnet
def test_each_wallet_picks_its_network_and_agents_stay_per_network(wstore, monkeypatch):
    pytest.importorskip("eth_account")
    from eth_account import Account
    from eth_account.messages import encode_defunct, encode_typed_data

    monkeypatch.delenv("QUENTRA_HL_NETWORK", raising=False)
    monkeypatch.setenv("QUENTRA_EXECUTION_MAINNET", "1")
    hosts = []

    def handler(req):
        hosts.append((req.url.host, req.url.path))
        return httpx.Response(200, json={"status": "ok", "response": {"type": "default"}})

    client, _ = make_client(wstore, handler=handler)
    user = Account.create()
    address = user.address.lower()
    # not signed in: the server default, and the switch needs a session
    me = client.get("/api/wallet/me").json()
    assert me["network"] == "testnet" and set(me["networks"]) == {"testnet", "mainnet"}
    assert client.put("/api/wallet/network", json={"network": "mainnet"}).status_code == 401
    cfg = client.get("/api/wallet/config").json()
    assert cfg["default_network"] == "testnet" and cfg["networks"]["mainnet"]["app_url"] == "https://app.hyperliquid.xyz"

    ch = client.post("/api/wallet/challenge", json={"address": user.address, "chain_id": 42161}).json()
    sig = user.sign_message(encode_defunct(text=ch["message"])).signature.hex()
    client.post("/api/wallet/verify", json={"address": user.address, "nonce": ch["nonce"], "signature": "0x" + sig.removeprefix("0x")})

    def approve():
        typed = client.post("/api/wallet/agent/prepare", json={"chain_id": 42161}).json()["typed_data"]
        good = user.sign_message(encode_typed_data(full_message=typed)).signature.hex()
        r = client.post("/api/wallet/agent/approve", json={"signature": "0x" + good.removeprefix("0x")})
        assert r.status_code == 200, r.text
        return typed

    t_typed = approve()
    assert t_typed["message"]["hyperliquidChain"] == "Testnet" and hosts[-1] == ("api.hyperliquid-testnet.xyz", "/exchange")

    assert client.put("/api/wallet/network", json={"network": "devnet"}).status_code == 422
    r = client.put("/api/wallet/network", json={"network": "MAINNET"})
    assert r.status_code == 200 and r.json()["network"] == "mainnet"
    me = r.json()
    assert me["agent"] is None                                   # nothing approved on mainnet yet
    assert me["networks"]["testnet"]["agent"] == "active" and me["networks"]["mainnet"]["agent"] is None
    assert me["networks"]["mainnet"]["execution_available"] is True

    m_typed = approve()
    assert m_typed["message"]["hyperliquidChain"] == "Mainnet" and hosts[-1] == ("api.hyperliquid.xyz", "/exchange")
    t_agent, m_agent = wstore.active_agent(address, "testnet"), wstore.active_agent(address, "mainnet")
    assert t_agent and m_agent and t_agent["agent_address"] != m_agent["agent_address"]
    assert client.get("/api/wallet/config").json()["network"] == "mainnet"

    # revoking on mainnet leaves the testnet agent alone; the choice persists across sign-ins
    assert client.post("/api/wallet/agent/revoke").json() == {"revoked": 1, "network": "mainnet", "app_url": "https://app.hyperliquid.xyz"}
    assert wstore.active_agent(address, "testnet") is not None
    assert wallet_api.network_for(address) == "mainnet" and wallet_api.network_for("0x" + "ee" * 20) == "testnet"
    client.put("/api/wallet/network", json={"network": "testnet"})
    assert client.get("/api/wallet/me").json()["agent"]["status"] == "active"


def test_mainnet_reports_execution_unavailable_until_enabled(wstore, monkeypatch):
    monkeypatch.delenv("QUENTRA_EXECUTION_MAINNET", raising=False)
    client, _ = make_client(wstore)
    nets = client.get("/api/wallet/config").json()["networks"]
    assert nets["testnet"]["execution_available"] is True and nets["mainnet"]["execution_available"] is False
