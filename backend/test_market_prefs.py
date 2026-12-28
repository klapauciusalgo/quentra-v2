"""Favorites and saved Screener filters per account."""
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import market_prefs
import wallet_api
from wallet_store import WalletStore

ANA, BEN, MAIL = "0x" + "a1" * 20, "0x" + "b2" * 20, "acct_" + "c" * 24
URL = "/api/wallet/markets"


def rsi(value=30, name="Dip", **more):
    return {"name": name, "match": "all", "conditions": [{"kind": "rsi", "op": "below", "value": value, "tf": "4h"}], **more}


@pytest.fixture
def client(tmp_path):
    store = WalletStore(db_path=tmp_path / "wallet.db", key_file=tmp_path / "k")
    wallet_api.configure(wallet_store=store)
    wallet_api.reset_rate_limits()
    app = FastAPI()
    app.include_router(market_prefs.router)

    def make(owner=None, scope="full"):
        c = TestClient(app, base_url="https://quentra.test")
        if owner:
            c.cookies.set(wallet_api.COOKIE, store.create_session(owner, scope=scope))
        return c
    return make


def test_lists_belong_to_the_account_not_the_device(client):
    pc, phone, other = client(ANA), client(ANA, "linked"), client(BEN)
    assert pc.get(URL).json() == {"favorites": ["BTCUSDT", "ETHUSDT", "SOLUSDT"], "saved": []}
    pc.post(URL, json={"add": ["XRPUSDT"], "save": [rsi()]})
    phone.post(URL, json={"remove": ["SOLUSDT"]})
    want = {"favorites": ["BTCUSDT", "ETHUSDT", "XRPUSDT"], "saved": [rsi()]}
    assert pc.get(URL).json() == phone.get(URL).json() == client(ANA, "email").get(URL).json() == want
    assert other.get(URL).json()["favorites"] == ["BTCUSDT", "ETHUSDT", "SOLUSDT"]


def test_an_empty_list_stays_empty(client):
    c = client(ANA)
    assert c.post(URL, json={"remove": ["BTCUSDT", "ETHUSDT", "SOLUSDT"]}).json()["favorites"] == []
    assert c.get(URL).json()["favorites"] == []


def test_saving_under_a_taken_name_replaces_it_and_unsave_removes(client):
    c = client(ANA)
    c.post(URL, json={"save": [rsi(30, "Dip")]})
    assert c.post(URL, json={"save": [rsi(25, "dip")]}).json()["saved"] == [rsi(25, "dip")]
    assert c.post(URL, json={"unsave": ["DIP"]}).json()["saved"] == []


def test_import_merges_and_can_be_repeated(client):
    c = client(ANA)
    # A new account takes the browser's list as it is, without the default coins.
    assert c.post(f"{URL}/import", json={"favorites": ["XRPUSDT"], "saved": [rsi(30)]}).json()["favorites"] == ["XRPUSDT"]
    body = {"favorites": ["XRPUSDT", "BNBUSDT"], "saved": [rsi(30), rsi(20)]}
    first = c.post(f"{URL}/import", json=body).json()
    assert first == {"favorites": ["XRPUSDT", "BNBUSDT"], "saved": [rsi(30), rsi(20, "Dip 2")]}
    assert c.post(f"{URL}/import", json=body).json() == first


def test_connecting_a_wallet_joins_the_lists(client):
    mail, wallet = client(MAIL, "email"), client(ANA)
    mail.post(URL, json={"add": ["XRPUSDT"], "save": [rsi()]})
    wallet.post(URL, json={"add": ["BNBUSDT"], "remove": ["SOLUSDT"]})
    for hook in wallet_api.link_hooks:
        if hook.__module__ == "market_prefs":
            hook(MAIL, ANA)
    doc = wallet.get(URL).json()
    assert doc["favorites"] == ["BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT", "XRPUSDT"] and doc["saved"] == [rsi()]
    assert mail.get(URL).json()["saved"] == []


def test_who_may_use_it(client):
    assert client().get(URL).status_code == 401
    assert client().post(URL, json={"add": ["XRPUSDT"]}).status_code == 401
    assert client(ANA).post(URL, json={"add": ["XRPUSDT"]}, headers={"origin": "https://evil.test"}).status_code == 403
    assert client(MAIL, "email").post(URL, json={"add": ["XRPUSDT"]}).status_code == 200


@pytest.mark.parametrize("body", [
    {"add": ["<b>"]}, {"add": ["x" * 31]}, {"add": ["BTCUSDT"] * 501}, {"extra": 1}, {"save": [rsi(name=" ")]}, {"save": [rsi(name="a\u202eb")]},
    {"save": [rsi(name="x" * 41)]}, {"save": [rsi(99999)]}, {"save": [rsi("abc")]}, {"save": [{**rsi(), "conditions": []}]},
    {"save": [{**rsi(), "conditions": rsi()["conditions"] * 13}]}, {"save": [{**rsi(), "conditions": [{"kind": "x", "op": "above"}]}]},
    {"save": [{**rsi(), "conditions": [{"kind": "rsi", "op": "above", "note": "x" * 1000}]}]}])
def test_bad_input_is_refused(client, body):
    c = client(ANA)
    assert c.post(URL, json=body).status_code == 422
    assert c.get(URL).json()["saved"] == []


def test_number_is_finite_and_unfinished_conditions_survive(client):
    c = client(ANA)
    r = c.post(URL, content=json.dumps({"save": [rsi(float("nan"))]}), headers={"content-type": "application/json"})
    assert r.json()["saved"] == [rsi("")]
    assert c.post(URL, json={"save": [rsi("")]}).json()["saved"] == [rsi("")]


def test_size_is_capped(client):
    c = client(ANA)
    for i in range(3):
        c.post(URL, json={"add": [f"C{i}X{n}" for n in range(300)], "save": [rsi(name=f"f{i} {n}") for n in range(30)]})
    doc = c.get(URL).json()
    assert len(doc["favorites"]) == 500 and len(doc["saved"]) == 50 and doc["saved"][-1]["name"] == "f2 29"
