"""Sign-in by emailed code: codes, limits, what an email session may do, connecting a wallet."""
import hashlib
import re
import socketserver
import stat
import threading

import pytest
from eth_account import Account
from eth_account.messages import encode_defunct
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

import email_login
import mailer
import manage_email
import manage_plans
import push_api
import wallet_api
from wallet_store import EMAIL_CODE_TTL_S, WalletStore

MAIL = "ana@example.com"
WALLET = "0x" + "ab" * 20


@pytest.fixture
def store(tmp_path):
    return WalletStore(db_path=tmp_path / "wallet.db", key_file=tmp_path / "secrets" / "master.key")


@pytest.fixture
def outbox(monkeypatch):
    sent = []
    monkeypatch.setattr(mailer, "configured", lambda: True)
    monkeypatch.setattr(mailer, "send", lambda to, subject, text, html: sent.append((to, subject, text, html)))
    return sent


@pytest.fixture
def clock(monkeypatch):
    """Moves time forward for the codes and their limits."""
    real, shift = email_login.time.time, [0.0]
    monkeypatch.setattr("time.time", lambda: real() + shift[0])
    return shift


@pytest.fixture
def app(store, tmp_path, monkeypatch):
    from push_store import PushStore

    class Service:
        store = PushStore(tmp_path / "wallet.db")

    monkeypatch.setattr(push_api, "service", lambda: Service)
    wallet_api.configure(wallet_store=store)
    wallet_api.reset_rate_limits()
    app = FastAPI()
    app.push = Service.store
    for r in (wallet_api.router, email_login.router):
        app.include_router(r)

    @app.api_route("/api/wallet/portfolio", methods=["GET", "POST"])
    @app.api_route("/api/wallet/push/prefs", methods=["GET", "PUT"])
    async def anything(request: Request):
        return {"owner": wallet_api.require_session(request)}
    return app


def browser(app, ip="1.1.1.1"):
    return TestClient(app, base_url="https://quentra.test", client=(ip, 50000))


def start(c, email=MAIL):
    wallet_api.reset_rate_limits()
    return c.post("/api/wallet/email/start", json={"email": email})


def code_in(outbox):
    return re.search(r"\b\d{6}\b", outbox[-1][2]).group()


def verify(c, challenge, code, **more):
    wallet_api.reset_rate_limits()
    return c.post("/api/wallet/email/verify", json={"challenge": challenge, "code": code, **more})


def sign_in(c, outbox, email=MAIL, **more):
    r = start(c, email)
    assert r.status_code == 200, r.text
    return verify(c, r.json()["challenge"], code_in(outbox), **more)


def wallet_sign_in(c, account, **more):
    wallet_api.reset_rate_limits()
    ch = c.post("/api/wallet/challenge", json={"address": account.address}).json()
    sig = account.sign_message(encode_defunct(text=ch["message"])).signature.hex().removeprefix("0x")
    return c.post("/api/wallet/verify", json={"address": account.address, "nonce": ch["nonce"], "signature": "0x" + sig, **more})


def wrong(code):
    return f"{(int(code) + 1) % 10 ** 6:06d}"


# --------------------------------------------------------------- the code
def test_first_code_creates_the_account_and_later_ones_reuse_it(app, outbox, store, clock):
    c = browser(app)
    r = sign_in(c, outbox, "  Ana@Example.com ")
    assert r.json() == {"email": MAIL, "address": None, "scope": "email"}
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "secure" in cookie
    me = c.get("/api/wallet/me").json()
    assert me["address"] is None and me["email"] == MAIL and me["scope"] == "email" and me["plan"] == "regular"
    clock[0] += 61
    sign_in(browser(app), outbox)
    assert store.email_account(MAIL)["id"] == me["account_id"]
    assert outbox[-1][0] == MAIL and outbox[-1][1].endswith(code_in(outbox))


def test_the_answer_does_not_tell_whether_an_account_exists(app, outbox, clock):
    c = browser(app)
    sign_in(c, outbox)
    clock[0] += 61
    known, unknown = start(browser(app)).json(), start(browser(app), "nobody@example.com").json()
    assert {**known, "challenge": 0, "email": 0} == {**unknown, "challenge": 0, "email": 0}


def test_code_works_once(app, outbox):
    challenge = start(browser(app)).json()["challenge"]
    assert verify(browser(app), challenge, code_in(outbox)).status_code == 200
    assert verify(browser(app), challenge, code_in(outbox)).status_code == 410


def test_code_is_void_after_five_wrong_tries(app, outbox):
    c = browser(app)
    challenge, code = start(c).json()["challenge"], code_in(outbox)
    answers = [verify(c, challenge, wrong(code)) for _ in range(5)]
    assert [r.status_code for r in answers] == [401] * 4 + [410]
    assert "4 tries left" in answers[0].json()["detail"] and "1 try left" in answers[3].json()["detail"]
    assert verify(c, challenge, code).status_code == 410


def test_code_expires(app, outbox, clock):
    c = browser(app)
    challenge = start(c).json()["challenge"]
    clock[0] += EMAIL_CODE_TTL_S + 1
    assert verify(c, challenge, code_in(outbox)).status_code == 410


def test_code_needs_the_challenge_of_the_browser_that_asked(app, outbox, clock):
    """A stranger asking for a code for this address neither learns nor burns the owner's code."""
    owner = start(browser(app)).json()["challenge"]
    code = code_in(outbox)
    clock[0] += 61
    stranger = start(browser(app, "6.6.6.6")).json()["challenge"]
    for _ in range(5):
        verify(browser(app, "6.6.6.6"), stranger, "x")
    if code != code_in(outbox):
        assert verify(browser(app, "6.6.6.6"), stranger, code).status_code == 410
    assert verify(browser(app), owner, code).status_code == 200


def test_signing_in_voids_the_other_codes_of_that_address(app, outbox, clock):
    first, code = start(browser(app)).json()["challenge"], code_in(outbox)
    clock[0] += 61
    sign_in(browser(app), outbox)
    assert verify(browser(app), first, code).status_code == 410


def test_only_hashes_are_stored(app, outbox, tmp_path):
    challenge, code = start(browser(app)).json()["challenge"], code_in(outbox)
    raw = b"".join(p.read_bytes() for p in tmp_path.glob("wallet.db*"))
    assert challenge.encode() not in raw
    # The code alone cannot be found by hashing all one million of them.
    assert hashlib.sha256(code.encode()).hexdigest().encode() not in raw


def test_nothing_from_the_request_reaches_the_message(app, outbox):
    """Anyone can have a code sent to anyone: they must not be able to write part of the email."""
    c = browser(app)
    r = c.post("/api/wallet/email/start", json={"email": MAIL}, headers={
        "user-agent": "<a href='https://evil.test'>Chrome</a> Windows evil.test", "host": "evil.test"})
    assert r.status_code == 200
    for part in outbox[-1][1:]:
        assert "evil" not in part and "http" not in part and "<a" not in part
    assert "Windows · Chrome" in outbox[-1][3]


def test_gmail_sets_its_own_message_id(smtp, monkeypatch):
    mailer.send(MAIL, "s", "t", "h")
    monkeypatch.setenv("QUENTRA_EMAIL_FROM", "someone@gmail.com")
    mailer.send(MAIL, "s", "t", "h")
    assert "Message-ID:" in smtp.got[0] and "Message-ID:" not in smtp.got[1]


# ----------------------------------------------------------------- limits
def test_limits_per_address(app, outbox, clock):
    assert start(browser(app)).status_code == 200
    r = start(browser(app, "2.2.2.2"))
    assert r.status_code == 429 and 0 < int(r.headers["retry-after"]) <= 60
    for i in range(4):
        clock[0] += 61
        assert start(browser(app, f"3.3.3.{i}")).status_code == 200
    clock[0] += 61
    assert start(browser(app, "4.4.4.4")).status_code == 429  # five an hour, from anywhere
    assert start(browser(app, "4.4.4.4"), "someone@else.com").status_code == 200
    sent = 5
    while sent < 15:
        clock[0] += 3600
        for _ in range(5):
            clock[0] += 61
            sent += start(browser(app)).status_code == 200
    clock[0] += 3700
    assert start(browser(app)).status_code == 429  # fifteen a day


def test_limits_per_client_and_in_total(app, outbox, monkeypatch):
    c = browser(app)
    assert [start(c, f"u{i}@example.com").status_code for i in range(21)] == [200] * 20 + [429]
    monkeypatch.setenv("QUENTRA_EMAIL_DAILY_LIMIT", "21")
    assert start(browser(app, "2.2.2.2"), "a@example.com").status_code == 200
    assert start(browser(app, "3.3.3.3"), "b@example.com").status_code == 429
    assert len(outbox) == 21


def test_request_rate_per_client(app, outbox):
    c = browser(app)
    wallet_api.reset_rate_limits()
    codes = [c.post("/api/wallet/email/start", json={"email": f"v{i}@example.com"}).status_code for i in range(6)]
    assert codes == [200] * 5 + [429]
    codes = [c.post("/api/wallet/email/verify", json={"challenge": "x" * 20, "code": "1"}).status_code for _ in range(11)]
    assert codes == [410] * 10 + [429]


@pytest.mark.parametrize("bad", [
    "", "ana", "ana@", "@example.com", "ana@localhost", "a b@example.com", "ana@example.com\nBcc: x@y.com", "ana@example.com,x@y.com",
    '"a"@example.com', "ana@exam_ple.com", "аna@example.com", ".ana@example.com", "a" * 65 + "@example.com", "<ana@example.com>"])
def test_bad_addresses_send_nothing(app, outbox, bad):
    assert start(browser(app), bad).status_code == 422 and not outbox


def test_other_sites_cannot_use_it(app, outbox):
    c = browser(app)
    evil = {"origin": "https://evil.test"}
    assert c.post("/api/wallet/email/start", json={"email": MAIL}, headers=evil).status_code == 403
    assert c.post("/api/wallet/email/verify", json={"challenge": "x" * 20, "code": "1"}, headers=evil).status_code == 403
    assert not outbox


def test_failed_send_voids_the_code_but_counts(app, outbox, store, monkeypatch):
    c = browser(app)
    seen = []

    def fail(exc):
        def send(to, subject, text, html):
            seen.append(text)
            raise exc
        return send
    monkeypatch.setattr(mailer, "send", fail(mailer.MailError("quota")))
    assert start(c).status_code == 502
    monkeypatch.setattr(mailer, "send", fail(mailer.RecipientRefused("no such user")))
    assert start(c).status_code == 422  # no waiting time after a failure
    for _ in range(3):
        start(c)
    assert start(c).status_code == 429 and len(seen) == 5


def test_off_without_a_mail_server(app, monkeypatch):
    monkeypatch.setattr(mailer, "configured", lambda: False)
    c = browser(app)
    assert start(c).status_code == 503
    assert c.get("/api/wallet/me").json()["email_sign_in"] is False


# ----------------------------------------------------- what it gives access to
def test_account_without_a_wallet_reaches_only_its_notifications(app, outbox):
    c = browser(app)
    sign_in(c, outbox)
    for method, path in [("get", "portfolio"), ("post", "portfolio"), ("post", "link/start"), ("get", "link/status"), ("put", "network"),
                         ("post", "agent/prepare"), ("post", "agent/approve"), ("post", "agent/revoke"), ("delete", "email")]:
        r = c.request(method, f"/api/wallet/{path}", json={"network": "mainnet", "chain_id": 1, "signature": "x"} if method in ("put", "post") else None)
        assert r.status_code == 403, path
    assert c.put("/api/wallet/push/prefs").json()["owner"].startswith("acct_")
    assert c.post("/api/wallet/logout-all").status_code == 200
    assert c.get("/api/wallet/portfolio").status_code == 401


def test_email_session_of_a_wallet_is_view_only(app, outbox, clock):
    user, desk, phone = Account.create(), browser(app), browser(app)
    sign_in(desk, outbox)
    assert wallet_sign_in(desk, user, link_email=MAIL).status_code == 200
    clock[0] += 61
    assert sign_in(phone, outbox).json()["address"] == user.address.lower()
    assert phone.get("/api/wallet/portfolio").json()["owner"] == user.address.lower()
    r = phone.post("/api/wallet/portfolio")
    assert r.status_code == 403 and "view-only" in r.json()["detail"]
    for path in ("link/start", "agent/revoke"):
        assert phone.post(f"/api/wallet/{path}").status_code == 403
    assert phone.delete("/api/wallet/email").status_code == 403
    assert desk.post("/api/wallet/portfolio").status_code == 200


def test_email_session_of_an_admin_wallet_is_not_admin(store, monkeypatch):
    import asyncio
    import main
    monkeypatch.setattr(main, "LOCAL_ADMIN_MODE", False)
    monkeypatch.setenv("QUENTRA_ADMIN_WALLETS", WALLET)
    wallet_api.configure(wallet_store=store)

    def request(scope):
        cookie = f"{wallet_api.COOKIE}={store.create_session(WALLET, scope=scope)}".encode()
        return Request({"type": "http", "method": "POST", "path": "/api/x", "scheme": "https", "query_string": b"",
                        "headers": [(b"host", b"quentra.test"), (b"cookie", cookie)]})
    assert asyncio.run(main.request_is_admin(request("full"))) is True
    for scope in ("email", "linked"):
        assert asyncio.run(main.request_is_admin(request(scope))) is False
        with pytest.raises(main.HTTPException) as exc:
            asyncio.run(main.require_admin(request(scope)))
        assert exc.value.status_code == 403


# ------------------------------------------------------ connecting a wallet
def test_connecting_a_wallet_moves_plan_and_prefs_and_ends_email_sessions(app, outbox, store, clock):
    user, desk, other = Account.create(), browser(app), browser(app)
    sign_in(desk, outbox)
    clock[0] += 61
    sign_in(other, outbox)
    acct = desk.get("/api/wallet/me").json()["account_id"]
    store.set_plan(acct, "pro")
    app.push.set_prefs(acct, {"exit": False})
    app.push.save_device(acct, "https://push/1", "k", "a", "o", "Phone", store.session(other.cookies["quentra_wallet"])["token_hash"])
    assert wallet_sign_in(desk, user, link_email=MAIL).status_code == 200
    me = desk.get("/api/wallet/me").json()
    assert (me["address"], me["email"], me["scope"], me["plan"]) == (user.address.lower(), MAIL, "full", "pro")
    assert store.plan(acct) == "regular" and app.push.prefs(me["address"])["exit"] is False
    assert other.get("/api/wallet/me").json()["address"] is None and "scope" not in other.get("/api/wallet/me").json()
    assert app.push.devices() == []


def test_wallet_sign_in_never_links_by_itself(app, outbox, store):
    c, user = browser(app), Account.create()
    sign_in(c, outbox)
    assert wallet_sign_in(c, user).status_code == 200
    assert store.email_account(MAIL)["wallet"] is None and c.get("/api/wallet/me").json()["email"] is None


def test_link_needs_the_email_the_user_saw(app, outbox, store):
    c, user = browser(app), Account.create()
    assert wallet_sign_in(c, user, link_email=MAIL).status_code == 409  # not signed in by email
    sign_in(c, outbox)
    assert wallet_sign_in(c, user, link_email="other@example.com").status_code == 409
    assert store.email_account(MAIL)["wallet"] is None
    assert c.get("/api/wallet/me").json()["scope"] == "email"  # still signed in as before


def test_one_email_per_wallet_and_one_wallet_per_email(app, outbox, store, clock):
    ana, ben, c = Account.create(), Account.create(), browser(app)
    sign_in(c, outbox)
    wallet_sign_in(c, ana, link_email=MAIL)
    sign_in(c, outbox, "second@example.com")
    assert wallet_sign_in(c, ana, link_email="second@example.com").status_code == 409
    clock[0] += 61
    sign_in(c, outbox)
    assert wallet_sign_in(c, ben, link_email=MAIL).status_code == 409
    assert store.email_account(MAIL)["wallet"] == ana.address.lower()


def test_wallet_user_adds_and_removes_an_email(app, outbox, store, clock):
    desk, phone, user = browser(app), browser(app), Account.create()
    wallet_sign_in(desk, user)
    before = desk.cookies["quentra_wallet"]
    assert sign_in(desk, outbox, connect=True).json() == {"email": MAIL, "address": user.address.lower(), "scope": "full"}
    assert desk.cookies["quentra_wallet"] == before and desk.get("/api/wallet/me").json()["email"] == MAIL
    clock[0] += 61
    sign_in(phone, outbox)
    assert phone.get("/api/wallet/me").json()["address"] == user.address.lower()
    assert desk.delete("/api/wallet/email").status_code == 200
    assert "scope" not in phone.get("/api/wallet/me").json() and desk.get("/api/wallet/me").json()["email"] is None
    clock[0] += 61
    assert sign_in(phone, outbox).json()["address"] is None  # the email account lives on, without the wallet


def test_adding_an_email_needs_the_wallets_own_session(app, outbox, store):
    c = browser(app)
    challenge = start(c).json()["challenge"]
    for scope in (None, "linked", "email"):
        if scope:
            c.cookies.set("quentra_wallet", store.create_session(WALLET, scope=scope))
        assert verify(c, challenge, code_in(outbox), connect=True).status_code == 403
    assert store.email_account(MAIL) is None
    c.cookies.clear()
    assert verify(c, challenge, code_in(outbox)).status_code == 200  # the refusals did not spend the code


# --------------------------------------------------------------- mail server
class Sink(socketserver.StreamRequestHandler):
    """Just enough SMTP to receive one message. `refuse` rejects every recipient."""

    def handle(self):
        say = lambda line: self.wfile.write(line.encode() + b"\r\n")
        say("220 sink")
        while line := self.rfile.readline().decode().strip():
            cmd = line.upper()
            if cmd.startswith("RCPT") and self.server.refuse:
                say(f"{self.server.refuse} no")
            elif cmd == "DATA":
                say("354 go")
                body = b""
                while (part := self.rfile.readline()) != b".\r\n":
                    body += part
                self.server.got.append(body.decode())
                say("250 ok")
            elif cmd == "QUIT":
                return say("221 bye")
            else:
                say("250 ok")


@pytest.fixture
def smtp(monkeypatch, tmp_path):
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Sink)
    server.daemon_threads, server.got, server.refuse = True, [], None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    for k in ("QUENTRA_SMTP_HOST", "QUENTRA_SMTP_PORT", "QUENTRA_SMTP_USER", "QUENTRA_SMTP_PASSWORD", "QUENTRA_EMAIL_FROM"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(mailer, "SETTINGS_FILE", tmp_path / "secrets" / "email.json")
    manage_email.save({"host": "127.0.0.1", "port": server.server_address[1], "user": "", "password": "", "from": "codes@quentra.test"})
    yield server
    server.shutdown()
    server.server_close()


def test_message_reaches_the_mail_server(smtp, app):
    assert stat.S_IMODE(mailer.SETTINGS_FILE.stat().st_mode) == 0o600
    r = start(browser(app))
    assert r.status_code == 200
    raw = smtp.got[0]
    assert f"To: {MAIL}" in raw and "From: Quentra <codes@quentra.test>" in raw and "text/html" in raw
    code = re.search(r"sign-in code is (\d{6})", raw).group(1)
    assert verify(browser(app), r.json()["challenge"], code).status_code == 200


def test_mail_server_refusals(smtp, monkeypatch):
    smtp.refuse = 550
    with pytest.raises(mailer.RecipientRefused):
        mailer.send(MAIL, "s", "t", "h")
    smtp.refuse = 450
    with pytest.raises(mailer.MailError) as exc:
        mailer.send(MAIL, "s", "t", "h")
    assert not isinstance(exc.value, mailer.RecipientRefused)
    # A server elsewhere without encryption gets neither the password nor the code.
    smtp.refuse = None
    monkeypatch.setattr(mailer, "LOOPBACK", ())
    with pytest.raises(mailer.MailError, match="encryption"):
        mailer.send(MAIL, "s", "t", "h")
    assert smtp.got == []


def test_settings(smtp, monkeypatch, capsys):
    monkeypatch.setenv("QUENTRA_SMTP_HOST", "mail.example.com")
    monkeypatch.setenv("QUENTRA_SMTP_PASSWORD", "hunter2-secret")
    assert mailer.settings().host == "mail.example.com"
    assert manage_email.main(["status"]) == 0
    assert "hunter2" not in capsys.readouterr().out
    monkeypatch.delenv("QUENTRA_SMTP_HOST")
    assert manage_email.main(["off"]) == 0 and not mailer.configured()
    mailer.SETTINGS_FILE.write_text("{broken")
    assert not mailer.configured()


def test_plans_by_email(app, outbox, store, monkeypatch, capsys):
    monkeypatch.setattr(manage_plans, "WalletStore", lambda: store)
    assert manage_plans.main(["pro", MAIL]) == 2  # never signed in
    c = browser(app)
    sign_in(c, outbox)
    assert manage_plans.main(["pro", "Ana@example.com"]) == 0
    assert c.get("/api/wallet/me").json()["plan"] == "pro"
    manage_plans.main(["list"])
    assert MAIL in capsys.readouterr().out
