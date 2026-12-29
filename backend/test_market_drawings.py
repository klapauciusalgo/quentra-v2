"""Chart drawings per account and coin."""
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import market_drawings
import wallet_api
from wallet_store import WalletStore

ANA, BEN, MAIL = "0x" + "a1" * 20, "0x" + "b2" * 20, "acct_" + "c" * 24
URL = "/api/wallet/markets/drawings"


def line(n=1, **more):
    return {"id": f"drawing{n:05d}", "tool": "trend", "points": [{"t": 1766966400, "p": 48908.82}, {"t": 1767052800, "p": 0.00000123}],
            "color": "blue", "width": 2, "dash": False, "locked": False, **more}


@pytest.fixture
def client(tmp_path):
    store = WalletStore(db_path=tmp_path / "wallet.db", key_file=tmp_path / "k")
    wallet_api.configure(wallet_store=store)
    wallet_api.reset_rate_limits()
    app = FastAPI()
    app.include_router(market_drawings.router)

    def make(owner=None, scope="full"):
        c = TestClient(app, base_url="https://quentra.test")
        if owner:
            c.cookies.set(wallet_api.COOKIE, store.create_session(owner, scope=scope))
        return c
    return make


def get(c, symbol="BTCUSDT"):
    return c.get(URL, params={"symbol": symbol}).json()["drawings"]


def post(c, symbol="BTCUSDT", **body):
    return c.post(URL, json={"symbol": symbol, **body})


def test_drawings_belong_to_one_account_and_one_coin(client):
    pc, phone = client(ANA), client(ANA, "linked")
    assert post(pc, put=[line(1)]).json() == {"symbol": "BTCUSDT", "drawings": [line(1)]}
    assert get(phone) == get(client(ANA, "email")) == [line(1)]
    assert get(pc, "ETHUSDT") == [] and get(client(BEN)) == []
    # The same id under another account or coin is another drawing.
    post(client(BEN), put=[line(1, color="red")])
    post(client(BEN), **{"del": [line(1)["id"]]})
    assert get(pc) == [line(1)]


def test_two_devices_keep_both_results_and_the_order(client):
    pc, phone = client(ANA), client(ANA, "linked")
    post(pc, put=[line(1), line(2)])
    post(phone, put=[line(3)])
    post(pc, put=[line(1, locked=True)])
    assert get(phone) == [line(1, locked=True), line(2), line(3)]
    post(phone, **{"del": [line(2)["id"]]})
    post(phone, **{"del": [line(2)["id"]]})  # repeating is harmless
    assert get(pc) == [line(1, locked=True), line(3)]


def test_connecting_a_wallet_joins_the_drawings(client):
    mail, wallet = client(MAIL, "email"), client(ANA)
    post(mail, put=[line(1, color="red"), line(2)])
    post(wallet, put=[line(1)])
    for hook in wallet_api.link_hooks:
        if hook.__module__ == "market_drawings":
            hook(MAIL, ANA)
    assert get(wallet) == [line(1), line(2)] and get(mail) == []


def test_who_may_use_it(client):
    assert client().get(URL, params={"symbol": "BTCUSDT"}).status_code == 401
    assert post(client(), put=[line()]).status_code == 401
    r = client(ANA).post(URL, json={"symbol": "BTCUSDT", "put": [line()]}, headers={"origin": "https://evil.test"})
    assert r.status_code == 403
    assert post(client(MAIL, "email"), put=[line()]).status_code == 200


@pytest.mark.parametrize("bad", [
    {"id": "short"}, {"id": "<script>alert"}, {"id": "a" * 25}, {"id": "drawing00001\n"}, {"tool": "measure"}, {"color": "#fff"}, {"width": 9},
    {"note": "x"}, {"points": []}, {"points": [{"t": 1, "p": 1}]}, {"points": [{"t": 1, "p": 1}] * 3}, {"tool": "hline"},
    {"points": [{"t": -5, "p": 1}, {"t": 1, "p": 1}]}, {"points": [{"t": 1, "p": 1e13}, {"t": 1, "p": 1}]},
    {"points": [{"t": 1, "p": "x"}, {"t": 1, "p": 1}]}])
def test_bad_drawings_are_refused(client, bad):
    c = client(ANA)
    assert post(c, put=[line(1), {**line(2), **bad}]).status_code == 422
    assert get(c) == []


@pytest.mark.parametrize("number", ["NaN", "Infinity", "1e999"])
def test_a_price_is_a_finite_number(client, number):
    c = client(ANA)
    raw = json.dumps({"symbol": "BTCUSDT", "put": [line()]}).replace("48908.82", number)
    # The refused value cannot be echoed as JSON; what matters is that nothing is stored.
    try:
        assert c.post(URL, content=raw, headers={"content-type": "application/json"}).status_code >= 400
    except ValueError:
        pass
    assert get(c) == []


def test_bad_coin_is_refused(client):
    c = client(ANA)
    assert post(c, "btc/usdt", put=[line()]).status_code == 422
    assert c.get(URL, params={"symbol": "../x"}).status_code == 422
    assert c.get(URL).status_code == 422


def test_limits_refuse_the_whole_change_but_allow_edits(client, monkeypatch):
    c = client(ANA)
    assert post(c, put=[line(n) for n in range(100)]).status_code == 200
    r = post(c, put=[line(5, color="red"), line(500)])
    assert r.status_code == 409 and "Delete some first" in r.json()["detail"]
    assert len(get(c)) == 100 and get(c)[5]["color"] == "blue"
    assert post(c, put=[line(5, color="red")]).status_code == 200
    assert post(c, put=[line(500)], **{"del": [line(1)["id"]]}).status_code == 200
    monkeypatch.setattr(market_drawings, "MAX_PER_ACCOUNT", 101)
    assert post(c, "ETHUSDT", put=[line(1)]).status_code == 200
    assert post(c, "SOLUSDT", put=[line(1)]).status_code == 409
