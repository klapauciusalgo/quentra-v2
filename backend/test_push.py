"""Web Push: encryption, subscriptions, what notifies whom, phone linking, PWA files."""
import asyncio
import base64
import json
import time

import httpx
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import FastAPI
from fastapi.testclient import TestClient

import execution_api
import push_api
import push_messages as pm
import wallet_api
import webpush
from execution_store import ExecutionStore
from push_service import PushService
from push_store import PushStore
from wallet_store import WalletStore

ADDR, OTHER = "0x" + "a" * 40, "0x" + "b" * 40
FCM = "https://fcm.googleapis.com/fcm/send/"


class Browser:
    """A subscribed browser that can read what the push service relays."""

    def __init__(self, name="one", host=FCM):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.auth = b"0123456789abcdef"
        self.endpoint = host + name
        self.keys = {"p256dh": webpush.b64url(webpush._public_bytes(self.key.public_key())), "auth": webpush.b64url(self.auth)}

    def read(self, body: bytes) -> dict:
        salt, sender, sealed = body[:16], body[21:86], body[86:]
        shared = self.key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), sender))
        ikm = webpush._hkdf(self.auth, shared, b"WebPush: info\x00" + webpush._public_bytes(self.key.public_key()) + sender, 32)
        plain = AESGCM(webpush._hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)).decrypt(
            webpush._hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12), sealed, None)
        assert plain[-1] == 2
        return json.loads(plain[:-1])


class Env:
    def __init__(self, tmp_path):
        self.sent, self.answers = [], {}
        self.wallets = WalletStore(db_path=tmp_path / "w.db", key_file=tmp_path / "secrets" / "master.key")
        self.store = PushStore(tmp_path / "w.db")
        self.log = ExecutionStore(tmp_path / "w.db")
        self.vapid = webpush.Vapid(tmp_path / "secrets" / "vapid.key")
        self.service = PushService(self.store, self.vapid, transport=httpx.MockTransport(self._relay),
                                   algo_name=lambda sid: {"mavora": "Mavora"}.get(sid, sid), retry_delays=(0, 0), stop_wait=0.02)
        self.log.listeners.append(self.service.on_order)

    def _relay(self, request):
        self.sent.append(request)
        answers = self.answers.get(str(request.url)) or [201]
        return httpx.Response(answers.pop(0) if len(answers) > 1 else answers[0])

    def add(self, browser, address=ADDR, session=None):
        return self.store.save_device(address, browser.endpoint, browser.keys["p256dh"], browser.keys["auth"],
                                      "https://quentra.test", "Android", session)

    def run(self, *steps):
        async def go():
            self.service.start()
            for step in steps:
                res = step()
                if asyncio.iscoroutine(res):
                    await res
            await asyncio.sleep(0.05)
            await self.service.drain()
            await self.service.stop()
        asyncio.run(go())

    def inbox(self, browser):
        return [browser.read(r.content) for r in self.sent if str(r.url) == browser.endpoint]


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def now_iso(ago=0):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - ago))


def entry(**kw):
    ticket = {"strategy_id": "mavora", "strategy_name": "Mavora", "direction": "LONG", "entry_price": 3412.5,
              "stop_loss": 3310, "entry_time": "2026-12-20 00:00:00"}
    return {"type": "NEW_SIGNAL", "asset": "ETHUSDT", "ticket": ticket, "timeframe": "30m", "event_time": now_iso(), **kw}


def closed(**kw):
    trade = {"strategy_id": "mavora", "entry_time": "2026-12-20 00:00:00", "exit_time": "2026-12-23 04:00:00",
             "exit_price": 3500, "net_return_pct": 2.411, "reason": "Take_Profit"}
    return {"type": "SIGNAL_EXIT", "asset": "ETHUSDT", "strategy_id": "mavora", "strategy_name": "Mavora", "trade": trade,
            "timeframe": "30m", "event_time": now_iso(), **kw}


# ---------------------------------------------------------------- encryption
def test_encryption_matches_the_rfc_8291_example():
    private = lambda t: ec.derive_private_key(int.from_bytes(webpush.unb64url(t), "big"), ec.SECP256R1())
    body = webpush.encrypt(
        b"When I grow up, I want to be a watermelon",
        "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4", "BTBZMqHH6r4Tts7J_aSIgg",
        salt=webpush.unb64url("DGv6ra1nlYgDCS1FRnbzlw"), sender=private("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"))
    assert webpush.b64url(body) == (
        "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_"
        "yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")


def test_vapid_token_is_signed_for_the_push_service_and_the_key_is_private(tmp_path):
    vapid = webpush.Vapid(tmp_path / "secrets" / "vapid.key")
    header = vapid.authorization(FCM + "x", "https://quentra.test")
    token, key = header.removeprefix("vapid t=").split(", k=")
    head, claims, sig = token.split(".")
    assert json.loads(webpush.unb64url(claims))["aud"] == "https://fcm.googleapis.com"
    assert 0 < json.loads(webpush.unb64url(claims))["exp"] - time.time() <= 24 * 3600
    raw = webpush.unb64url(sig)
    pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), webpush.unb64url(key))
    pub.verify(encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")),
               f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))
    assert (tmp_path / "secrets" / "vapid.key").stat().st_mode & 0o777 == 0o600
    assert webpush.Vapid(tmp_path / "secrets" / "vapid.key").public_key() == key  # survives a restart


@pytest.mark.parametrize("bad", [
    "http://fcm.googleapis.com/x", "https://127.0.0.1/x", "https://evil.com/x", "https://fcm.googleapis.com.evil.com/x",
    "https://fcm.googleapis.com@evil.com/x", "https://user@fcm.googleapis.com/x", "https://fcm.googleapis.com:8443/x",
    "https://push.apple.com.evil.com/", "https://evilpush.apple.com.co/", "https://evil.com\\@fcm.googleapis.com/", "", "x" * 2000])
def test_only_known_push_services_are_contacted(bad):
    with pytest.raises(ValueError):
        webpush.check_endpoint(bad)


def test_real_push_services_are_accepted():
    for url in (FCM + "abc:def", "https://web.push.apple.com/QH", "https://updates.push.services.mozilla.com/wpush/v2/x",
                "https://wns2-by3p.notify.windows.com/w/?token=a%2b"):
        assert webpush.check_endpoint(url) == url


# ------------------------------------------------------------------ messages
def test_signal_texts():
    m = pm.signal_message(entry())
    assert (m["title"], m["body"]) == ("BUY ETH · Mavora", "Long entry $3,412.50 · Stop $3,310.00 · 30m signal")
    assert m["url"] == "/app?strategy=mavora&asset=ETHUSDT" and m["network"] is None
    m = pm.signal_message(closed())
    assert (m["title"], m["body"], m["tone"]) == ("Mavora closed ETH +2.41%", "Exit $3,500.00 · Take profit · Held 3d 4h · 30m signal", "win")
    assert pm.signal_message({"type": "TICKER"}) is None
    assert pm.signal_message({**closed(), "type": "POSITION_CLOSED"}) is None  # same exit, sent once


def row(action, detail, network="testnet", id=1, at=1000.0, **kw):
    return {"id": id, "address": ADDR, "network": network, "strategy_id": "mavora", "coin": "ETH", "action": action,
            "detail": detail, "data": kw or None, "created_at": at}


def test_order_texts_name_the_network_first():
    name = lambda sid: "Mavora"
    m = pm.order_message(row("open", "Opened…", side="LONG", qty=0.062, px=1612.1), name, stop=1531.5)
    assert (m["title"], m["body"]) == ("TESTNET · Opened long ETH", "Mavora · 0.062 ETH at $1,612.10 · Stop $1,531.50")
    m = pm.order_message(row("close", "…", "mainnet", side="LONG", qty=0.062, px=1700, pnl_pct=5.45, reason="Take Profit"), name)
    assert (m["title"], m["body"]) == ("LIVE · Closed long ETH +5.45%", "Mavora · 0.062 ETH at $1,700.00 · Take profit")
    m = pm.order_message(row("error", "Position is open but the exchange stop failed: x", "mainnet"), name)
    assert m["title"] == "LIVE · ETH has no stop-loss" and m["tone"] == "alert"
    m = pm.order_message(row("skip", "Mavora long entry not executed: automated trading is off"), name)
    assert m["body"].count("Mavora") == 1
    # rows written before fills were stored as data still read well
    assert pm.order_message(row("close", "Algo exit: closed long 0.01 ETH @ $1.00 (+1.00%)"), name)["title"] == "TESTNET · ETH position closed"
    assert pm.order_message(row("settings", "x"), name) is None
    assert pm.order_message(row("stop", "Trailing stop: stop-loss now $1"), name) is None


def test_activity_merges_the_stop_and_repeated_warnings():
    rows = [row("skip", "No active agent wallet", id=9), row("skip", "No active agent wallet", id=8),
            row("stop", "Stop-loss set at $1,531.50", id=7, at=1001, trigger_px=1531.5),
            row("open", "Opened", id=6, side="LONG", qty=1, px=1600), row("settings", "x", id=5)]
    items = pm.order_activity(rows, lambda s: "Mavora")
    assert [(i["id"], i["count"]) for i in items] == [(9, 2), (6, 1)]
    assert "Stop $1,531.50" in items[1]["body"]


# ------------------------------------------------------------------ delivery
def test_a_signal_reaches_every_subscribed_device_once(env):
    a, b = Browser("a"), Browser("b", "https://web.push.apple.com/")
    env.add(a); env.add(b, OTHER)
    env.run(lambda: env.service.on_signal(entry()), lambda: env.service.on_signal(entry()), lambda: env.service.on_signal(closed()))
    assert [m["title"] for m in env.inbox(a)] == ["BUY ETH · Mavora", "Mavora closed ETH +2.41%"]
    assert len(env.inbox(b)) == 2
    h = env.sent[0].headers
    assert h["content-encoding"] == "aes128gcm" and h["urgency"] == "high" and int(h["ttl"]) > 0


def test_demo_and_old_signals_never_notify(env):
    env.add(Browser())
    demo = entry(); demo["ticket"] = {**demo["ticket"], "simulated": True}
    env.run(lambda: env.service.on_signal(entry(simulated=True)), lambda: env.service.on_signal(demo),
            lambda: env.service.on_signal(entry(event_time=now_iso(3600))), lambda: env.service.on_signal({"type": "TICKER"}))
    assert env.sent == []


def test_preferences_and_muted_algos(env):
    a, b = Browser("a"), Browser("b")
    env.add(a); env.add(b, OTHER)
    env.store.set_prefs(ADDR, {"entry": False})
    env.store.set_prefs(OTHER, {"muted": ["ETH:mavora"]})
    env.run(lambda: env.service.on_signal(entry()), lambda: env.service.on_signal(closed()),
            lambda: env.log.log(OTHER, "mainnet", "error", "boom", ok=False, strategy_id="mavora", coin="ETH"))
    assert [m["kind"] for m in env.inbox(a)] == ["exit"]
    assert [m["kind"] for m in env.inbox(b)] == ["automation"]  # muting signals keeps order results


@pytest.mark.parametrize("network,label", [("testnet", "TESTNET"), ("mainnet", "LIVE")])
def test_orders_notify_only_their_wallet_with_the_network_label(env, network, label):
    a, b = Browser("a"), Browser("b")
    env.add(a); env.add(b, OTHER)
    log = lambda *args, **kw: lambda: env.log.log(ADDR, network, *args, strategy_id="mavora", coin="ETH", **kw)
    env.run(log("open", "Opened", data={"side": "LONG", "qty": 0.062, "px": 1612.1}),
            log("stop", "Stop-loss set at $1,531.50", data={"trigger_px": 1531.5}))
    assert [(m["title"], m["body"], m["network"]) for m in env.inbox(a)] == [
        (f"{label} · Opened long ETH", "Mavora · 0.062 ETH at $1,612.10 · Stop $1,531.50", network)]
    assert env.inbox(b) == []


def test_entry_without_a_stop_is_still_announced_and_a_failed_stop_warns(env):
    a = Browser()
    env.add(a)
    data = {"side": "LONG", "qty": 1, "px": 10}
    env.run(lambda: env.log.log(ADDR, "mainnet", "open", "Opened", strategy_id="mavora", coin="ETH", data=data),
            lambda: env.log.log(ADDR, "mainnet", "error", "Position is open but the exchange stop failed: x", ok=False,
                                strategy_id="mavora", coin="ETH"),
            lambda: env.log.log(ADDR, "testnet", "open", "Opened", strategy_id="mavora", coin="BTC", data=data))
    assert sorted(m["title"] for m in env.inbox(a)) == ["LIVE · ETH has no stop-loss", "LIVE · Opened long ETH", "TESTNET · Opened long BTC"]


def test_the_same_warning_is_pushed_once(env):
    a = Browser()
    env.add(a)
    skip = lambda sid: lambda: env.log.log(ADDR, "testnet", "skip", "No active agent wallet: approve", ok=False, strategy_id=sid, coin="ETH")
    env.run(skip("x"), skip("y"), skip("x"))
    assert len(env.inbox(a)) == 1


def test_gone_devices_are_removed_and_busy_services_retried(env):
    gone, busy, refused = Browser("gone"), Browser("busy"), Browser("refused")
    for browser in (gone, busy, refused):
        env.add(browser)
    env.answers = {gone.endpoint: [410], busy.endpoint: [503, 429, 201], refused.endpoint: [403]}
    env.run(lambda: env.service.on_signal(entry()))
    left = {d["endpoint"]: d["failures"] for d in env.store.devices(ADDR)}
    assert left == {busy.endpoint: 0, refused.endpoint: 1}
    assert len(env.inbox(busy)) == 3 and len(env.inbox(refused)) == 1


def test_a_push_problem_never_reaches_the_order_flow(env):
    def broken(row):
        raise RuntimeError("x")
    env.log.listeners.insert(0, broken)
    env.log.log(ADDR, "mainnet", "open", "Opened")  # no exception, row stored
    assert len(env.log.order_log(ADDR)) == 1


def test_altseason_notifies_on_change_only(env):
    a = Browser()
    env.add(a)
    env.run(*[lambda s=s: env.service.check_altseason(s, "2026-12-25") for s in ("OFF", "OFF", "WATCH", "WATCH", "CONFIRM", "junk")])
    assert sorted(m["title"] for m in env.inbox(a)) == ["Altseason: CONFIRM", "Altseason: WATCH"]


# ----------------------------------------------------------------------- API
@pytest.fixture
def api(env, monkeypatch):
    wallet_api.configure(wallet_store=env.wallets)
    push_api.configure(env.service)
    monkeypatch.setattr(execution_api, "_exec_store", env.log)
    monkeypatch.setattr(push_api, "_algos", lambda: [])
    app = FastAPI()
    for r in (wallet_api.router, push_api.router, execution_api.router):
        app.include_router(r)

    def client(address=None, scope="full"):
        c = TestClient(app, base_url="https://quentra.test")
        if address:
            c.cookies.set("quentra_wallet", env.wallets.create_session(address, scope=scope), domain="quentra.test", path="/api")
        return c
    yield client
    push_api.configure(None)


def sub(browser):
    return {"endpoint": browser.endpoint, "keys": browser.keys}


def test_subscribe_test_and_unsubscribe(env, api):
    c, b = api(ADDR), Browser()
    assert api().get("/api/wallet/push").status_code == 401
    assert api().post("/api/wallet/push/subscribe", json=sub(b)).status_code == 401
    assert c.post("/api/wallet/push/subscribe", json=sub(b), headers={"origin": "https://evil.com"}).status_code == 403
    res = c.post("/api/wallet/push/subscribe", json={**sub(b), "installed": True}, headers={"user-agent": "Mozilla (iPhone)"})
    assert res.status_code == 200 and res.json()["devices"][0]["label"] == "iPhone · Quentra app"
    assert b.endpoint not in res.text  # endpoints are capabilities, never sent back
    assert c.post("/api/wallet/push/test", json={"endpoint": b.endpoint}).status_code == 200
    assert env.inbox(b)[0]["title"] == "Quentra notifications are on"
    assert api(OTHER).post("/api/wallet/push/test", json={"endpoint": b.endpoint}).status_code == 404
    env.answers = {b.endpoint: [410]}
    assert c.post("/api/wallet/push/test", json={"endpoint": b.endpoint}).status_code == 410  # and the device is gone
    device = c.post("/api/wallet/push/subscribe", json=sub(b)).json()["device_id"]
    assert api(OTHER).delete(f"/api/wallet/push/devices/{device}").status_code == 404
    assert c.post("/api/wallet/push/unsubscribe", json={"endpoint": b.endpoint}).json()["devices"] == []


def test_bad_subscriptions_are_rejected(api):
    c, b = api(ADDR), Browser()
    assert c.post("/api/wallet/push/subscribe", json={**sub(b), "endpoint": "https://169.254.169.254/x"}).status_code == 422
    assert c.post("/api/wallet/push/subscribe", json={**sub(b), "keys": {**b.keys, "p256dh": "AAAA"}}).status_code == 422
    off_curve = webpush.b64url(b"\x04" + b"\x01" * 64)
    assert c.post("/api/wallet/push/subscribe", json={**sub(b), "keys": {**b.keys, "p256dh": off_curve}}).status_code == 422


def test_preferences_api(api):
    c = api(ADDR)
    assert c.put("/api/wallet/push/prefs", json={"exit": False, "muted": ["ETH:mavora", "ETH:mavora"]}).json()["prefs"]["muted"] == ["ETH:mavora"]
    prefs = c.get("/api/wallet/push").json()["prefs"]
    assert prefs["exit"] is False and prefs["entry"] is True
    assert c.put("/api/wallet/push/prefs", json={"muted": ["<x>"]}).status_code == 422
    assert c.put("/api/wallet/push/prefs", json={"other": True}).status_code == 422


def test_signing_out_stops_notifications(env, api):
    c, a, b = api(ADDR), Browser("a"), Browser("b")
    c.post("/api/wallet/push/subscribe", json=sub(a))
    c2 = api(ADDR)
    c2.post("/api/wallet/push/subscribe", json=sub(b))
    c.post("/api/wallet/logout")
    assert [d["endpoint"] for d in env.store.devices(ADDR)] == [b.endpoint]
    c2.post("/api/wallet/logout-all")
    assert env.store.devices(ADDR) == []


def test_phone_link_is_single_use_and_view_only(env, api):
    pc, phone, b = api(ADDR), api(), Browser()
    code = pc.post("/api/wallet/link/start").json()["code"]
    assert pc.get("/api/wallet/link/status").json() == {"pending": True}
    res = phone.post("/api/wallet/link/redeem", json={"code": f"{code[:4].lower()}-{code[4:]}"})
    assert res.status_code == 200 and res.json()["address"] == ADDR
    assert "httponly" in res.headers["set-cookie"].lower()
    assert pc.get("/api/wallet/link/status").json() == {"pending": False}
    assert api().post("/api/wallet/link/redeem", json={"code": code}).status_code == 401
    me = phone.get("/api/wallet/me").json()
    assert me["address"] == ADDR and me["scope"] == "linked"
    # reads and its own notifications work
    assert phone.get("/api/wallet/push/activity").status_code == 200
    assert phone.post("/api/wallet/push/subscribe", json=sub(b)).status_code == 200
    # anything that can move money or widen access does not
    for method, path, body in (("PUT", "/network", {"network": "mainnet"}), ("POST", "/agent/revoke", None), ("POST", "/link/start", None),
                               ("PUT", "/execution", {"trading_enabled": True}), ("POST", "/execution/close-all", None),
                               ("POST", "/agent/prepare", {"chain_id": 1})):
        assert phone.request(method, "/api/wallet" + path, json=body).status_code == 403, path


def test_every_wallet_write_route_refuses_a_linked_phone(env, api):
    """New trading endpoints must stay closed to linked phones too."""
    import main
    phone = TestClient(main.app, base_url="https://quentra.test")
    phone.cookies.set("quentra_wallet", env.wallets.create_session(ADDR, scope="linked"), domain="quentra.test", path="/api")
    allowed = ("/api/wallet/push", "/api/wallet/markets", "/api/wallet/logout", "/api/wallet/challenge", "/api/wallet/verify", "/api/wallet/link/redeem")
    checked = 0
    for route in wallet_routes(main.app):
        for method in route.methods - {"GET", "HEAD", "OPTIONS"}:
            # Linking a widget needs a code, unlinking needs the widget's own token: no browser session involved.
            if route.path.startswith(allowed) or route.path == "/api/wallet/widget/link":
                continue
            path = route.path.replace("{coin}", "ETH").replace("{oid}", "1")
            status = phone.request(method, path, json={}).status_code
            assert status in (403, 422), (method, path, status)
            checked += 1
    assert checked >= 10


def test_an_admin_wallet_on_a_linked_phone_cannot_close_signals(env, api, monkeypatch):
    import main
    monkeypatch.setenv("QUENTRA_ADMIN_WALLETS", ADDR)
    phone = TestClient(main.app, base_url="https://quentra.test")
    phone.cookies.set("quentra_wallet", env.wallets.create_session(ADDR, scope="linked"), domain="quentra.test", path="/api")
    res = phone.post("/api/signals/close?strategy_id=x")
    assert res.status_code == 403 and "linked" in res.json()["detail"]


def wallet_routes(app):
    def walk(routes):
        for r in routes:
            if getattr(r, "methods", None) and getattr(r, "path", "").startswith("/api/"):
                yield r
            for name in ("routes", "original_router", "router"):
                inner = getattr(r, name, None)
                if inner is not None and not getattr(r, "methods", None):
                    yield from walk(getattr(inner, "routes", inner))
                    break
    return list(walk(app.router.routes))


def test_expired_link_code(env, api, monkeypatch):
    monkeypatch.setattr("wallet_store.LINK_CODE_TTL_S", -1)
    code = api(ADDR).post("/api/wallet/link/start").json()["code"]
    assert api().post("/api/wallet/link/redeem", json={"code": code}).status_code == 401


# ----------------------------------------------------------------- PWA files
def test_app_files_are_served_with_the_right_types():
    import main
    c = TestClient(main.app)
    for path, kind in (("/sw.js", "text/javascript"), ("/manifest.webmanifest", "application/manifest+json"),
                       ("/offline.html", "text/html"), ("/apple-touch-icon.png", "image/png")):
        res = c.get(path)
        assert res.status_code == 200 and res.headers["content-type"].startswith(kind), path
    assert c.get("/sw.js").headers["cache-control"] == "no-cache"
    manifest = c.get("/manifest.webmanifest").json()
    assert manifest["display"] == "standalone" and manifest["start_url"] == "/app"
    for icon in manifest["icons"]:
        assert c.get(icon["src"]).headers["content-type"] == "image/png"
