"""Live connectivity checks against the real Hyperliquid testnet AND mainnet APIs.

Skipped by default. Run with:  QUENTRA_LIVE_HL=1 python3 -m pytest -q test_hl_live.py

Nothing here can move funds: signed actions use freshly generated, unfunded keys, so
Hyperliquid rejects them. What the rejections prove is that each network accepts our
request format and recovers exactly the signer we used (L1 agent signing with the right
source byte, and the user-signed EIP-712 approveAgent with the right hyperliquidChain).
"""
import asyncio
import json
import os
import time

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("QUENTRA_LIVE_HL") != "1", reason="live Hyperliquid checks (QUENTRA_LIVE_HL=1)")

NETS = ["testnet", "mainnet"]
WS = {"testnet": "wss://api.hyperliquid-testnet.xyz/ws", "mainnet": "wss://api.hyperliquid.xyz/ws"}


def run(coro):
    return asyncio.run(coro)


@pytest.mark.parametrize("net", NETS)
def test_market_data_and_asset_table(net):
    from hl_exchange import HyperliquidExchange
    ex = HyperliquidExchange(net)
    btc, eth = run(ex.asset("BTC")), run(ex.asset("ETH"))
    assert btc["index"] != eth["index"] and btc["szDecimals"] >= 3 and eth["szDecimals"] >= 2
    assert btc["maxLeverage"] >= 10 and eth["maxLeverage"] >= 10
    if net == "mainnet":  # mainnet universe order is fixed: BTC 0, ETH 1
        assert (btc["index"], eth["index"]) == (0, 1)
    assert run(ex.mid("BTC")) > 1_000 and run(ex.mid("ETH")) > 50
    book = run(ex.info({"type": "l2Book", "coin": "BTC"}))
    bids, asks = book["levels"]
    assert bids and asks and float(bids[0]["px"]) < float(asks[0]["px"])


@pytest.mark.parametrize("net", NETS)
def test_account_reads_used_by_the_portfolio_report(net):
    from eth_account import Account
    from hyperliquid_info import HyperliquidInfoClient, INFO_URL, TESTNET_INFO_URL
    from portfolio_report import build_report, month_bounds
    client = HyperliquidInfoClient(TESTNET_INFO_URL if net == "testnet" else INFO_URL)
    user = Account.create().address.lower()
    now = int(time.time() * 1000)
    month = time.strftime("%Y-%m", time.gmtime(now / 1000))
    start, end = month_bounds(month)

    async def go():
        return await asyncio.gather(client.clearinghouse_state(user), client.spot_state(user), client.portfolio(user),
                                    client.all_mids(), client.recent_fills(user), client.open_orders(user),
                                    client.fills_between(user, start, min(end, now)), client.funding_between(user, start, min(end, now)))
    state, spot, portfolio, mids, recent, orders, (fills, _), (funding, _) = run(go())
    assert "marginSummary" in state and "BTC" in mids and "ETH" in mids
    report = build_report(address=user, state=state, portfolio=portfolio, mids=mids, recent_fills=recent, open_orders=orders,
                          month=month, month_fills=fills, month_funding=funding, fills_truncated=False, period="month",
                          now_ms=now, spot=spot, network=net)
    assert report["account"]["value"] == 0 and report["positions"] == [] and report["daily"]["month"] == month


@pytest.mark.parametrize("net", NETS)
def test_agent_signed_order_actions_are_recovered_to_our_signer(net):
    """An L1 action signed for this network is attributed to exactly our (unfunded) agent key."""
    from eth_account import Account
    from hl_exchange import ExchangeError, HyperliquidExchange, cancel_action
    ex = HyperliquidExchange(net)
    agent = Account.create()
    btc = run(ex.asset("BTC"))
    with pytest.raises(ExchangeError) as err:
        run(ex._exchange(agent.key.hex(), cancel_action(btc["index"], 1)))
    msg = str(err.value).lower()
    assert agent.address.lower() in msg and "does not exist" in msg, msg


@pytest.mark.parametrize("net", NETS)
def test_user_signed_agent_approval_reaches_the_right_chain(net):
    """approveAgent typed data for this network is recovered to the signing wallet (it has no account, so it is refused)."""
    import wallet_api
    import hl_signing
    from eth_account import Account
    from eth_account.messages import encode_typed_data
    user, agent = Account.create(), Account.create()
    nonce = int(time.time() * 1000)
    typed = hl_signing.approve_agent_typed_data(network=net, agent_address=agent.address, nonce=nonce, signature_chain_id=42161)
    assert typed["message"]["hyperliquidChain"] == ("Mainnet" if net == "mainnet" else "Testnet")
    sig = "0x" + user.sign_message(encode_typed_data(full_message=typed)).signature.hex().removeprefix("0x")
    assert hl_signing.recover_typed_data(typed, sig) == user.address.lower()
    payload = {"action": hl_signing.approve_agent_action(typed), "nonce": nonce, "signature": hl_signing.split_signature(sig)}
    res = run(wallet_api._hl_post("/exchange", payload, net))
    assert res["status"] == "err"
    text = str(res["response"]).lower()
    assert user.address.lower() in text, text                       # recovered to our wallet on this chain
    assert "deposit" in text or "does not exist" in text
    assert "Hyperliquid" in wallet_api._friendly_hl_error(str(res["response"]), net)


@pytest.mark.parametrize("net", NETS)
def test_order_book_websocket_used_by_the_trade_panel(net):
    import websockets

    async def go():
        async with websockets.connect(WS[net], open_timeout=15) as ws:
            await ws.send(json.dumps({"method": "subscribe", "subscription": {"type": "l2Book", "coin": "ETH"}}))
            deadline = time.time() + 20
            while time.time() < deadline:
                msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=20))
                if msg.get("channel") == "l2Book":
                    return msg["data"]
        raise AssertionError("no l2Book message")
    data = run(go())
    assert data["coin"] == "ETH" and len(data["levels"]) == 2 and data["levels"][0]
