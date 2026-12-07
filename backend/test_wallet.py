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


def make_client(wstore, handler=None):
    calls = []

    def _handler(request: httpx.Request):
        calls.append((request.url.path, json.loads(request.content)))
        return handler(request) if handler else httpx.Response(200, json={"status": "ok", "response": {"type": "default"}})

    wallet_api.configure(wallet_store=wstore, transport=httpx.MockTransport(_handler))
    app = FastAPI()
    app.include_router(wallet_api.router)
    return TestClient(app, base_url="https://quentra.test"), calls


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
    assert msg.startswith("quentra.test wants you to sign in") and ADDR in msg and "Chain ID: 42161" in msg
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
    assert "no Hyperliquid testnet account" in wallet_api._friendly_hl_error(
        "Must deposit before performing actions. User: 0x31990dea73831ef602b1957ff8748a92e874330a")
