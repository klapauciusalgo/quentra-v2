"""Signal -> order execution rules, against a fake exchange (no network)."""
import asyncio
import time
from datetime import datetime, timezone

import pytest

from execution_store import ExecutionStore
from executor import Executor
from hl_exchange import ExchangeError, float_to_wire, round_price, round_size, sign_l1_action, l1_typed_data, action_hash
from wallet_store import WalletStore

ADDR = "0x" + "ab" * 20
NOW = 1_800_000_000.0


class FakeExchange:
    def __init__(self, mid=50_000.0, position=0.0):
        self.mid_px = mid
        self.pos = position
        self.calls = []
        self.next_oid = 100
        self.fill_ratio = 1.0

    async def position(self, user, coin):
        return self.pos

    async def update_leverage(self, key, coin, lev, is_cross=False):
        self.calls.append(("leverage", coin, lev, is_cross))

    async def mid(self, coin):
        return self.mid_px

    async def market_order(self, key, coin, is_buy, size, *, reduce_only=False, slippage=0.01, mid=None):
        filled = round(size * self.fill_ratio, 5)
        self.calls.append(("market", coin, is_buy, filled, reduce_only))
        self.pos += filled if is_buy else -filled
        self.next_oid += 1
        return {"oid": self.next_oid, "filled": filled, "avg_px": self.mid_px, "limit_px": 0, "size": size, "status": "filled"}

    async def stop_order(self, key, coin, is_buy, size, trigger_px, slippage=0.05):
        self.next_oid += 1
        self.calls.append(("stop", coin, is_buy, size, round(trigger_px, 2), self.next_oid))
        return {"oid": self.next_oid, "trigger_px": round(trigger_px, 2)}

    async def cancel(self, key, coin, oid):
        self.calls.append(("cancel", coin, oid))

    equity = 2_000.0

    async def available_equity(self, user):
        if isinstance(self.equity, Exception):
            raise self.equity
        return self.equity


def iso(ts):
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.delenv("QUENTRA_EXECUTION", raising=False)
    wallets = WalletStore(db_path=tmp_path / "w.db", key_file=tmp_path / "k.key")
    agent_id = wallets.create_pending_agent(ADDR, "testnet", "0xAgent", "0x" + "11" * 32, 1, 1)
    wallets.activate_agent(agent_id)
    store = ExecutionStore(tmp_path / "w.db")
    store.set_settings(ADDR, "testnet", trading_enabled=True, max_slippage_bps=100)
    store.set_algo(ADDR, "testnet", "pippo-30m-alpha", "BTC", enabled=True, alloc_usd=1000, leverage=2)
    ex = FakeExchange()
    exe = Executor(store, wallets, lambda: "testnet", exchange_factory=lambda net: ex, clock=lambda: NOW)
    return exe, store, ex


def entry(entry_time="2027-01-15 10:00:00", stop=47_500.0, age=60):
    return {"type": "NEW_SIGNAL", "asset": "BTCUSDT", "event_time": iso(NOW - age),
            "ticket": {"strategy_id": "pippo-30m-alpha", "direction": "LONG", "entry_price": 50_000.0,
                       "stop_loss": stop, "entry_time": entry_time}}


def run(coro):
    return asyncio.run(coro)


def test_entry_sizes_by_budget_and_sets_percentage_stop(env):
    exe, store, ex = env
    ex.mid_px = 52_000.0  # venue trades above the signal price
    run(exe.handle(entry()))
    kinds = [c[0] for c in ex.calls]
    assert kinds == ["leverage", "market", "stop"]
    _, _, is_buy, size, reduce_only = ex.calls[1]
    assert is_buy and not reduce_only and size == round(1000 * 2 / 52_000, 5)
    # engine stop is -5% of its entry -> exchange stop -5% of the fill
    assert ex.calls[2][4] == round(52_000 * 0.95, 2) and ex.calls[2][2] is False
    pos = store.open_position(ADDR, "testnet", "pippo-30m-alpha", "BTC")
    assert pos["sl_px"] == round(52_000 * 0.95, 2)
    # the same signal again (e.g. re-broadcast) is not executed twice
    run(exe.handle(entry()))
    assert [c[0] for c in ex.calls].count("market") == 1


def test_stale_disabled_and_foreign_positions_are_skipped(env):
    exe, store, ex = env
    run(exe.handle(entry(age=3600)))
    assert ex.calls == [] and "too old" in store.recent_log(ADDR, "testnet")[0]["detail"]

    ex.pos = -0.5  # a manual short already on BTC
    run(exe.handle(entry(entry_time="b")))
    assert ex.calls == [] and "did not open" in store.recent_log(ADDR, "testnet")[0]["detail"]

    ex.pos = 0
    store.set_settings(ADDR, "testnet", trading_enabled=False)
    run(exe.handle(entry(entry_time="c")))
    assert ex.calls == []


def test_mainnet_needs_explicit_opt_in(env, monkeypatch):
    exe, store, ex = env
    exe.network = lambda: "mainnet"
    store.set_settings(ADDR, "mainnet", trading_enabled=True)
    store.set_algo(ADDR, "mainnet", "pippo-30m-alpha", "BTC", enabled=True, alloc_usd=1000, leverage=1)
    run(exe.handle(entry()))
    assert ex.calls == []
    monkeypatch.setenv("QUENTRA_EXECUTION", "off")
    exe.network = lambda: "testnet"
    run(exe.handle(entry()))
    assert ex.calls == []


def test_stops_only_tighten_and_new_stop_goes_in_before_old_is_cancelled(env):
    exe, store, ex = env
    run(exe.handle(entry()))
    old_oid = store.open_position(ADDR, "testnet", "pippo-30m-alpha", "BTC")["sl_oid"]
    ex.calls.clear()
    run(exe.handle({"type": "STOP_UPDATED", "asset": "BTCUSDT", "strategy_id": "pippo-30m-alpha", "new_stop_loss": 49_000.0,
                    "event_time": iso(NOW)}))
    assert [c[0] for c in ex.calls] == ["stop", "cancel"] and ex.calls[1][2] == old_oid
    ex.calls.clear()
    run(exe.handle({"type": "BREAKEVEN_LOCKED", "asset": "BTCUSDT", "strategy_id": "pippo-30m-alpha", "new_stop_loss": 48_000.0,
                    "event_time": iso(NOW)}))
    assert ex.calls == []  # looser -> ignored


def test_partial_take_profit_then_exit(env):
    exe, store, ex = env
    run(exe.handle(entry()))
    size = store.open_position(ADDR, "testnet", "pippo-30m-alpha", "BTC")["size"]
    ex.calls.clear()
    run(exe.handle({"type": "PARTIAL_TAKE_PROFIT", "asset": "BTCUSDT", "strategy_id": "pippo-30m-alpha", "partial_pct": 30,
                    "new_stop_loss": 50_100.0, "event_time": iso(NOW)}))
    assert ex.calls[0][0] == "market" and ex.calls[0][4] is True and ex.calls[0][3] == round(size * 0.3, 5)
    assert ex.calls[1][0] == "stop" and ex.calls[1][3] == pytest.approx(size - round(size * 0.3, 5))
    ex.calls.clear()
    run(exe.handle({"type": "SIGNAL_EXIT", "asset": "BTCUSDT", "strategy_id": "pippo-30m-alpha",
                    "trade": {"exit_reason": "Structure_Exit"}, "event_time": iso(NOW)}))
    assert ex.calls[0][0] == "market" and ex.calls[0][4] is True and ex.calls[1][0] == "cancel"
    assert store.open_position(ADDR, "testnet", "pippo-30m-alpha", "BTC") is None
    assert "Structure Exit" in store.recent_log(ADDR, "testnet")[0]["detail"]


def test_exit_after_exchange_stop_already_fired(env):
    exe, store, ex = env
    run(exe.handle(entry()))
    ex.pos = 0.0  # the exchange stop closed it while we were away
    ex.calls.clear()
    run(exe.handle({"type": "SIGNAL_EXIT", "asset": "BTCUSDT", "strategy_id": "pippo-30m-alpha", "event_time": iso(NOW)}))
    assert [c[0] for c in ex.calls] == ["cancel"]
    assert store.open_position(ADDR, "testnet", "pippo-30m-alpha", "BTC") is None


def test_unfilled_entry_records_nothing(env):
    exe, store, ex = env
    ex.fill_ratio = 0.0
    run(exe.handle(entry()))
    assert store.open_position(ADDR, "testnet", "pippo-30m-alpha", "BTC") is None
    assert "not filled" in store.recent_log(ADDR, "testnet")[0]["detail"]


def test_exchange_rejection_is_logged_not_raised(env):
    exe, store, ex = env

    async def boom(*a, **k):
        raise ExchangeError("Insufficient margin")
    ex.market_order = boom
    run(exe.handle(entry()))
    assert "Insufficient margin" in store.recent_log(ADDR, "testnet")[0]["detail"]


# ----------------------------------------------------------- wire format
def test_number_formatting_matches_hyperliquid_rules():
    assert float_to_wire(0.0012) == "0.0012" and float_to_wire(48212.0) == "48212"
    assert round_price(47734.56, 5, True) == 47735 and round_price(47734.56, 5, False) == 47734
    assert round_price(1512.345, 4) == 1512.3
    assert round_size(0.0012399, 5) == 0.00123


def test_l1_signature_recovers_to_agent():
    from eth_account import Account
    from eth_account.messages import encode_typed_data

    acct = Account.create()
    action = {"type": "order", "orders": [{"a": 3, "b": True, "p": "48212", "s": "0.001", "r": False, "t": {"limit": {"tif": "Ioc"}}}], "grouping": "na"}
    sig = sign_l1_action(acct.key.hex(), action, 1_700_000_000_000, is_mainnet=False)
    typed = l1_typed_data(action_hash(action, None, 1_700_000_000_000), False)
    recovered = Account.recover_message(encode_typed_data(full_message=typed), vrs=(sig["v"], int(sig["r"], 16), int(sig["s"], 16)))
    assert recovered == acct.address


# ------------------------------------------------------------------ API
def test_execution_api_rules(tmp_path, monkeypatch):
    import httpx
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    import execution_api
    import wallet_api

    wallets = WalletStore(db_path=tmp_path / "w.db", key_file=tmp_path / "k.key")
    wallet_api.configure(wallet_store=wallets, transport=httpx.MockTransport(lambda r: httpx.Response(200, json=[])))
    execution_api.configure(store=ExecutionStore(tmp_path / "w.db"))
    monkeypatch.setattr(execution_api, "algo_catalog", lambda: [
        {"strategy_id": "a", "coin": "BTC", "name": "Aurelis", "timeframe": "30m", "direction": "LONG", "experimental": False, "engine_status": "FLAT"},
        {"strategy_id": "b", "coin": "BTC", "name": "Elaris", "timeframe": "1h", "direction": "LONG", "experimental": False, "engine_status": "FLAT"},
        {"strategy_id": "b", "coin": "ETH", "name": "Elaris", "timeframe": "1h", "direction": "LONG", "experimental": False, "engine_status": "FLAT"},
        {"strategy_id": "s", "coin": "BTC", "name": "Shorty", "timeframe": "1h", "direction": "SHORT", "experimental": False, "engine_status": "FLAT"},
        {"strategy_id": "s2", "coin": "BTC", "name": "Shorty2", "timeframe": "4h", "direction": "SHORT", "experimental": False, "engine_status": "FLAT"},
    ])
    app = FastAPI()
    app.include_router(execution_api.router)
    client = TestClient(app, base_url="https://quentra.test")
    assert client.get("/api/wallet/execution").status_code == 401

    client.cookies.set("quentra_wallet", wallets.create_session(ADDR))
    # trading cannot be switched on without an approved agent
    assert client.put("/api/wallet/execution", json={"trading_enabled": True}).status_code == 409
    agent_id = wallets.create_pending_agent(ADDR, "testnet", "0xAgent", "k", 1, 1)
    wallets.activate_agent(agent_id)
    assert client.put("/api/wallet/execution", json={"trading_enabled": True}).json()["settings"]["trading_enabled"] is True

    assert client.put("/api/wallet/execution/algos", json={"strategy_id": "a", "coin": "BTC", "enabled": True, "alloc_usd": 5, "leverage": 1}).status_code == 422
    r = client.put("/api/wallet/execution/algos", json={"strategy_id": "a", "coin": "BTC", "enabled": True, "alloc_usd": 50, "leverage": 1})
    assert r.status_code == 422 and "at least $100" in r.json()["detail"]
    assert client.get("/api/wallet/execution").json()["min_position_usd"] == 100
    assert client.put("/api/wallet/execution/algos", json={"strategy_id": "a", "coin": "BTC", "enabled": True, "alloc_usd": 500, "leverage": 2}).status_code == 200
    r = client.put("/api/wallet/execution/algos", json={"strategy_id": "b", "coin": "BTC", "enabled": True, "alloc_usd": 500, "leverage": 2})
    assert r.status_code == 409 and "Aurelis already trades BTC long" in r.json()["detail"]
    # one long + one short per coin
    assert client.put("/api/wallet/execution/algos", json={"strategy_id": "s", "coin": "BTC", "enabled": True, "alloc_usd": 100, "leverage": 1}).status_code == 200
    r = client.put("/api/wallet/execution/algos", json={"strategy_id": "s2", "coin": "BTC", "enabled": True, "alloc_usd": 100, "leverage": 1})
    assert r.status_code == 409 and "Shorty already trades BTC short" in r.json()["detail"]
    snap = client.put("/api/wallet/execution/algos", json={"strategy_id": "b", "coin": "ETH", "enabled": True, "alloc_usd": 300, "leverage": 3}).json()
    enabled = {(a["strategy_id"], a["coin"]) for a in snap["algos"] if a["enabled"]}
    assert enabled == {("a", "BTC"), ("s", "BTC"), ("b", "ETH")}
    assert client.put("/api/wallet/execution/algos", json={"strategy_id": "a", "coin": "BTC", "enabled": True, "alloc_usd": 500, "leverage": 11}).status_code == 422
    assert client.put("/api/wallet/execution", json={"max_slippage_bps": 5}).status_code == 422
    execution_api.configure()


def test_reconcile_closes_positions_whose_algo_went_flat(env):
    exe, store, ex = env
    run(exe.handle(entry()))
    exe._clock = lambda: time.time() + 3600  # well past the settle window
    ex.calls.clear()
    assert run(exe.reconcile(lambda sid, coin: ("OPEN", "LONG"))) == 0 and ex.calls == []
    assert run(exe.reconcile(lambda sid, coin: None)) == 0
    assert run(exe.reconcile(lambda sid, coin: ("FLAT", "LONG"))) == 1
    assert ex.calls[0][0] == "market" and ex.calls[0][4] is True
    assert store.open_position(ADDR, "testnet", "pippo-30m-alpha", "BTC") is None
    assert "Reconciled" in store.recent_log(ADDR, "testnet")[0]["detail"]


def short_entry(entry_time="s1"):
    return {"type": "NEW_SIGNAL", "asset": "BTCUSDT", "event_time": iso(NOW - 60),
            "ticket": {"strategy_id": "pippo-30m-alpha-short", "direction": "SHORT", "entry_price": 50_000.0,
                       "stop_loss": 52_500.0, "entry_time": entry_time}}


def test_long_and_short_algo_share_a_coin_one_position_at_a_time(env):
    exe, store, ex = env
    store.set_algo(ADDR, "testnet", "pippo-30m-alpha-short", "BTC", enabled=True, alloc_usd=500, leverage=1)
    run(exe.handle(entry()))  # long algo opens
    ex.calls.clear()
    run(exe.handle(short_entry()))  # short algo must not net against it
    assert ex.calls == []
    assert "long algo already holds BTC" in store.recent_log(ADDR, "testnet")[0]["detail"]
    assert store.open_position(ADDR, "testnet", "pippo-30m-alpha-short", "BTC") is None

    # the long gets stopped out on the exchange, then the short algo enters
    ex.pos = 0.0
    run(exe.handle(short_entry("s2")))
    short = store.open_position(ADDR, "testnet", "pippo-30m-alpha-short", "BTC")
    assert short and short["side"] == "SHORT" and ex.pos < 0
    # the long algo's late exit must not touch the short position
    ex.calls.clear()
    run(exe.handle({"type": "SIGNAL_EXIT", "asset": "BTCUSDT", "strategy_id": "pippo-30m-alpha", "event_time": iso(NOW - 30),
                    "trade": {"exit_reason": "TP"}}))
    assert [c[0] for c in ex.calls] == ["cancel"]  # only the old stop is cleaned up
    assert store.open_position(ADDR, "testnet", "pippo-30m-alpha", "BTC") is None
    assert store.open_position(ADDR, "testnet", "pippo-30m-alpha-short", "BTC") is not None


def partial(pct, new_stop=0.0):
    return {"type": "PARTIAL_TAKE_PROFIT", "asset": "BTCUSDT", "strategy_id": "pippo-30m-alpha", "event_time": iso(NOW - 30),
            "partial_pct": pct, "new_stop_loss": new_stop}


def test_partial_below_venue_minimum_is_skipped_and_stop_still_moves(env):
    exe, store, ex = env
    store.set_algo(ADDR, "testnet", "pippo-30m-alpha", "BTC", enabled=True, alloc_usd=20, leverage=1)  # legacy tiny row
    run(exe.handle(entry()))
    assert "at least $100" in store.recent_log(ADDR, "testnet")[0]["detail"] and ex.calls == []

    store.set_algo(ADDR, "testnet", "pippo-30m-alpha", "BTC", enabled=True, alloc_usd=100, leverage=1)
    run(exe.handle(entry(entry_time="t2")))  # 0.002 BTC = $100
    ex.calls.clear()
    run(exe.handle(partial(5, new_stop=49_000.0)))  # 5% = $5 < $10
    assert [c[0] for c in ex.calls] == ["stop", "cancel"]  # no market order, stop tightened
    assert "below Hyperliquid's $10" in store.recent_log(ADDR, "testnet")[1]["detail"]
    assert store.open_position(ADDR, "testnet", "pippo-30m-alpha", "BTC")["size"] == 0.002


def test_partial_leaving_a_dust_remainder_closes_in_full(env):
    exe, store, ex = env
    store.set_algo(ADDR, "testnet", "pippo-30m-alpha", "BTC", enabled=True, alloc_usd=100, leverage=1)
    run(exe.handle(entry()))  # $100
    ex.calls.clear()
    run(exe.handle(partial(95)))  # remainder $5 would be stranded
    market = [c for c in ex.calls if c[0] == "market"]
    assert len(market) == 1 and market[0][3] == 0.002 and market[0][4] is True
    assert store.open_position(ADDR, "testnet", "pippo-30m-alpha", "BTC") is None
    assert "closed in full" in store.recent_log(ADDR, "testnet")[0]["detail"]



def test_signals_missed_while_trading_off_are_logged_once(env):
    exe, store, ex = env
    store.set_settings(ADDR, "testnet", trading_enabled=False)
    run(exe.handle(entry()))
    run(exe.handle(entry()))  # re-broadcast of the same signal
    assert not [c for c in ex.calls if c[0] == "market"]
    skips = [r for r in store.recent_log(ADDR, "testnet") if r["action"] == "skip"]
    assert len(skips) == 1 and not skips[0]["ok"]
    assert "long entry @ $50,000.00 not executed: automated trading is off" in skips[0]["detail"]
    assert skips[0]["data"]["reason"] == "trading_off" and skips[0]["data"]["kind"] == "NEW_SIGNAL"
    missed = store.missed_signals(ADDR, "testnet", since=0)
    assert [m["id"] for m in missed] == [skips[0]["id"]]


def test_exit_while_trading_off_is_logged_only_with_a_position(env):
    exe, store, ex = env
    run(exe.handle(entry()))  # opens while on
    store.set_settings(ADDR, "testnet", trading_enabled=False)
    ev = {"type": "SIGNAL_EXIT", "asset": "BTCUSDT", "event_time": iso(NOW - 30), "strategy_id": "pippo-30m-alpha",
          "trade": {"exit_reason": "Structure_Exit"}}
    run(exe.handle(ev))
    assert store.open_position(ADDR, "testnet", "pippo-30m-alpha", "BTC") is not None  # nothing closed
    skip = store.recent_log(ADDR, "testnet")[0]
    assert skip["action"] == "skip" and "exit not executed" in skip["detail"]
    # a different algo with no position: its exit is not worth a log line
    store.set_algo(ADDR, "testnet", "pippo-1h-enhanced", "BTC", enabled=True, alloc_usd=100, leverage=1)
    n = len(store.recent_log(ADDR, "testnet", 100))
    run(exe.handle({**ev, "strategy_id": "pippo-1h-enhanced"}))
    assert len(store.recent_log(ADDR, "testnet", 100)) == n


def test_stale_signals_are_not_reported_as_missed(env):
    exe, store, ex = env
    store.set_settings(ADDR, "testnet", trading_enabled=False)
    run(exe.handle(entry(age=3600)))
    assert store.missed_signals(ADDR, "testnet", since=0) == []


def test_one_signal_trades_each_network_with_its_own_wallets_and_exchange(tmp_path, monkeypatch):
    monkeypatch.delenv("QUENTRA_EXECUTION", raising=False)
    wallets = WalletStore(db_path=tmp_path / "w.db", key_file=tmp_path / "k.key")
    store = ExecutionStore(tmp_path / "w.db")
    T, M = "0x" + "a1" * 20, "0x" + "b2" * 20
    for addr, net, key in ((T, "testnet", "0x" + "11" * 32), (M, "mainnet", "0x" + "22" * 32)):
        wallets.activate_agent(wallets.create_pending_agent(addr, net, "0xAgent" + net, key, 1, 1))
        store.set_settings(addr, net, trading_enabled=True, max_slippage_bps=100)
        store.set_algo(addr, net, "pippo-30m-alpha", "BTC", enabled=True, alloc_usd=1000, leverage=2)
    venues = {"testnet": FakeExchange(mid=50_000.0), "mainnet": FakeExchange(mid=50_100.0)}
    exe = Executor(store, wallets, lambda: ["testnet", "mainnet"], exchange_factory=lambda net: venues[net], clock=lambda: NOW)

    monkeypatch.delenv("QUENTRA_EXECUTION_MAINNET", raising=False)   # mainnet off: testnet only
    assert exe.networks() == ["testnet"]
    run(exe.handle(entry(entry_time="t1")))
    assert [c[0] for c in venues["testnet"].calls].count("market") == 1 and venues["mainnet"].calls == []
    assert store.open_position(M, "mainnet", "pippo-30m-alpha", "BTC") is None

    monkeypatch.setenv("QUENTRA_EXECUTION_MAINNET", "1")
    assert exe.networks() == ["testnet", "mainnet"]
    exit_ev = {"type": "SIGNAL_EXIT", "asset": "BTCUSDT", "strategy_id": "pippo-30m-alpha", "event_time": iso(NOW - 30), "trade": {}}
    run(exe.handle(exit_ev))                                           # closes the testnet position
    run(exe.handle(entry(entry_time="t2")))                            # both networks open
    m_pos = store.open_position(M, "mainnet", "pippo-30m-alpha", "BTC")
    t_pos = store.open_position(T, "testnet", "pippo-30m-alpha", "BTC")
    assert m_pos and t_pos and m_pos["entry_px"] == 50_100.0 and t_pos["entry_px"] == 50_000.0
    assert store.open_position(T, "mainnet", "pippo-30m-alpha", "BTC") is None   # wallets never cross networks
    assert any(r["action"] == "open" for r in store.recent_log(M, "mainnet"))
    assert not any(r["action"] == "open" for r in store.recent_log(M, "testnet"))
    # reconcile covers both networks: the algo is flat now, so both positions close
    closed = run(exe.reconcile(lambda sid, coin: ("FLAT", None), min_age_s=0))
    assert closed == 2
    assert store.open_position(M, "mainnet", "pippo-30m-alpha", "BTC") is None



# ------------------------------------------------------------ % of available equity
def test_entry_sizes_from_percentage_of_available_equity(env):
    exe, store, ex = env
    store.set_algo(ADDR, "testnet", "pippo-30m-alpha", "BTC", enabled=True, alloc_usd=0, leverage=3,
                   alloc_mode="pct", alloc_pct=25)
    ex.equity = 2_000.0  # 25% = $500 margin, x3 = $1,500 notional
    run(exe.handle(entry()))
    market = [c for c in ex.calls if c[0] == "market"]
    assert market and market[0][3] == round(500 * 3 / 50_000, 5)
    opened = next(l for l in store.recent_log(ADDR, "testnet") if l["action"] == "open")
    assert opened["data"]["margin"] == 500 and opened["data"]["available_equity"] == 2000 and opened["data"]["alloc_pct"] == 25


def test_percentage_entry_skips_below_minimum_and_on_equity_read_failure(env):
    exe, store, ex = env
    store.set_algo(ADDR, "testnet", "pippo-30m-alpha", "BTC", enabled=True, alloc_usd=0, leverage=1,
                   alloc_mode="pct", alloc_pct=10)
    ex.equity = 500.0  # 10% = $50 x1 < $100
    run(exe.handle(entry()))
    assert not [c for c in ex.calls if c[0] == "market"]
    assert "below the $100 minimum" in store.recent_log(ADDR, "testnet")[0]["detail"]

    ex.equity = RuntimeError("timeout")
    run(exe.handle(entry(entry_time="2027-01-15 11:00:00")))
    assert not [c for c in ex.calls if c[0] == "market"]
    assert "could not read your available equity" in store.recent_log(ADDR, "testnet")[0]["detail"]


def test_percentage_algo_is_a_subscriber_without_a_usd_budget(tmp_path):
    store = ExecutionStore(tmp_path / "w.db")
    store.set_settings(ADDR, "testnet", trading_enabled=True)
    store.set_algo(ADDR, "testnet", "x", "BTC", enabled=True, alloc_usd=0, leverage=1, alloc_mode="pct", alloc_pct=20)
    subs = store.subscribers("testnet", "x", "BTC")
    assert len(subs) == 1 and subs[0]["alloc_mode"] == "pct" and subs[0]["alloc_pct"] == 20
    # switching back to a fixed budget clears the percentage
    store.set_algo(ADDR, "testnet", "x", "BTC", enabled=True, alloc_usd=200, leverage=1)
    row = store.algo_settings(ADDR, "testnet")[0]
    assert row["alloc_mode"] == "usd" and row["alloc_pct"] == 0 and row["alloc_usd"] == 200


def test_old_algo_settings_table_is_migrated(tmp_path):
    import sqlite3
    db = tmp_path / "old.db"
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE algo_settings (address TEXT NOT NULL, network TEXT NOT NULL, strategy_id TEXT NOT NULL, "
                  "coin TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 0, alloc_usd REAL NOT NULL DEFAULT 0, "
                  "leverage INTEGER NOT NULL DEFAULT 1, updated_at REAL NOT NULL, PRIMARY KEY (address, network, strategy_id, coin))")
        c.execute("INSERT INTO algo_settings VALUES (?, 'testnet', 'x', 'BTC', 1, 150, 2, 0)", (ADDR,))
    store = ExecutionStore(db)
    row = store.algo_settings(ADDR, "testnet")[0]
    assert row["alloc_mode"] == "usd" and row["alloc_pct"] == 0 and row["alloc_usd"] == 150


def test_execution_api_percentage_budget(tmp_path, monkeypatch):
    import httpx
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    import execution_api
    import wallet_api

    wallets = WalletStore(db_path=tmp_path / "w.db", key_file=tmp_path / "k.key")
    wallet_api.configure(wallet_store=wallets, transport=httpx.MockTransport(lambda r: httpx.Response(200, json=[])))
    store = ExecutionStore(tmp_path / "w.db")
    ex = FakeExchange()
    exe = Executor(store, wallets, lambda: "testnet", exchange_factory=lambda net: ex, clock=lambda: NOW)
    execution_api.configure(store=store, exe=exe)
    monkeypatch.setattr(execution_api, "algo_catalog", lambda: [
        {"strategy_id": "a", "coin": "BTC", "name": "Aurelis", "timeframe": "30m", "direction": "LONG", "experimental": False, "engine_status": "FLAT"},
    ])
    app = FastAPI()
    app.include_router(execution_api.router)
    client = TestClient(app, base_url="https://quentra.test")
    client.cookies.set("quentra_wallet", wallets.create_session(ADDR))

    ex.equity = 1_234.5
    assert client.get("/api/wallet/execution/equity").json()["available_equity"] == 1234.5
    body = {"strategy_id": "a", "coin": "BTC", "enabled": True, "leverage": 1, "alloc_mode": "pct"}
    assert client.put("/api/wallet/execution/algos", json={**body, "alloc_pct": 0.5}).status_code == 422
    assert client.put("/api/wallet/execution/algos", json={**body, "alloc_pct": 101}).status_code == 422
    r = client.put("/api/wallet/execution/algos", json={**body, "alloc_pct": 5})  # $61.73 < $100
    assert r.status_code == 422 and "at least $100" in r.json()["detail"]
    snap = client.put("/api/wallet/execution/algos", json={**body, "alloc_pct": 25, "leverage": 2}).json()
    algo = snap["algos"][0]
    assert algo["enabled"] and algo["alloc_mode"] == "pct" and algo["alloc_pct"] == 25 and algo["alloc_usd"] == 0
    assert "25% of available equity × 2" in snap["log"][0]["detail"]

    ex.equity = RuntimeError("down")
    assert client.get("/api/wallet/execution/equity").status_code == 502
    assert client.put("/api/wallet/execution/algos", json={**body, "alloc_pct": 25}).status_code == 502
    execution_api.configure()


def test_available_equity_reads_perps_or_unified_spot_usdc():
    import json as _json
    import httpx
    from hl_exchange import HyperliquidExchange

    def make(perp_value, withdrawable, spot):
        def handler(request):
            body = _json.loads(request.content)
            if body["type"] == "clearinghouseState":
                return httpx.Response(200, json={"marginSummary": {"accountValue": str(perp_value)}, "withdrawable": str(withdrawable)})
            return httpx.Response(200, json={"balances": spot})
        return HyperliquidExchange("testnet", transport=httpx.MockTransport(handler))

    # standard account: free perps margin
    assert run(make(1500, 900.5, []).available_equity(ADDR)) == 900.5
    # unified account: perps equity reads 0, USDC lives in spot (minus what is on hold)
    spot = [{"coin": "HYPE", "total": "3", "hold": "0"}, {"coin": "USDC", "total": "2500", "hold": "400"}]
    assert run(make(0, 0, spot).available_equity(ADDR)) == 2100
    assert run(make(0, 0, []).available_equity(ADDR)) == 0
