"""Hyperliquid exchange actions signed by an agent wallet (orders, cancels, leverage).

L1 actions are signed as an EIP-712 "phantom agent": keccak(msgpack(action) ||
nonce || vault flag) becomes the ``connectionId`` of an ``Agent`` struct on
the "Exchange" domain (chainId 1337). Field order inside every action dict
matters (msgpack keeps insertion order) and mirrors the official Python SDK.

Market orders are IOC limit orders priced `slippage` beyond the mid, so a
fill can never be worse than that cap; whatever does not fill is cancelled.
"""
from __future__ import annotations

import asyncio
import time
from decimal import Decimal
from typing import Any, Optional

import httpx

from hl_signing import NETWORKS, network_config

DEFAULT_SLIPPAGE = 0.01  # 1 %


class ExchangeError(RuntimeError):
    """Hyperliquid rejected an action or could not be reached."""


# ------------------------------------------------------------------ numbers
def float_to_wire(x: float) -> str:
    """Decimal string without float noise or trailing zeros (as the SDK sends it)."""
    rounded = f"{x:.8f}"
    if abs(float(rounded) - x) >= 1e-12:
        raise ValueError(f"float_to_wire causes rounding: {x}")
    if rounded == "-0.00000000":
        rounded = "0.00000000"
    normalized = Decimal(rounded).normalize()
    return f"{normalized:f}"


def round_price(px: float, sz_decimals: int, is_buy: Optional[bool] = None) -> float:
    """Perp prices: at most 5 significant figures and (6 - szDecimals) decimals.

    With `is_buy` the rounding goes away from the book (up for buys, down for
    sells) so an IOC limit stays at least as aggressive as requested.
    """
    if px <= 0:
        raise ValueError("price must be positive")
    max_dec = max(0, 6 - sz_decimals)
    sig = float(f"{px:.5g}")
    if is_buy is not None and sig != px:
        # nudge one tick of the 5th significant figure in the aggressive direction
        from math import floor, log10
        step = 10 ** (floor(log10(px)) - 4)
        sig = (floor(px / step) + (1 if is_buy else 0)) * step
    return round(sig, max_dec)


def round_size(sz: float, sz_decimals: int) -> float:
    """Round size DOWN to the asset's lot precision (never exceed the budget)."""
    q = Decimal(1).scaleb(-sz_decimals)
    return float((Decimal(str(sz)) // q) * q)


# ------------------------------------------------------------------ signing
def _eth():
    from eth_account import Account
    from eth_account.messages import encode_typed_data
    from eth_utils import keccak
    return Account, encode_typed_data, keccak


def action_hash(action: dict, vault_address: Optional[str], nonce: int, expires_after: Optional[int] = None) -> bytes:
    import msgpack

    _, _, keccak = _eth()
    data = msgpack.packb(action)
    data += nonce.to_bytes(8, "big")
    if vault_address is None:
        data += b"\x00"
    else:
        data += b"\x01" + bytes.fromhex(vault_address.removeprefix("0x"))
    if expires_after is not None:
        data += b"\x00" + expires_after.to_bytes(8, "big")
    return keccak(data)


def l1_typed_data(connection_id: bytes, is_mainnet: bool) -> dict:
    return {
        "domain": {"chainId": 1337, "name": "Exchange", "verifyingContract": "0x0000000000000000000000000000000000000000", "version": "1"},
        "types": {
            "Agent": [{"name": "source", "type": "string"}, {"name": "connectionId", "type": "bytes32"}],
            "EIP712Domain": [
                {"name": "name", "type": "string"}, {"name": "version", "type": "string"},
                {"name": "chainId", "type": "uint256"}, {"name": "verifyingContract", "type": "address"},
            ],
        },
        "primaryType": "Agent",
        "message": {"source": "a" if is_mainnet else "b", "connectionId": connection_id},
    }


def sign_l1_action(private_key: str, action: dict, nonce: int, is_mainnet: bool, vault_address: Optional[str] = None) -> dict:
    Account, encode_typed_data, _ = _eth()
    typed = l1_typed_data(action_hash(action, vault_address, nonce), is_mainnet)
    signed = Account.from_key(private_key).sign_message(encode_typed_data(full_message=typed))
    return {"r": f"0x{signed.r:064x}", "s": f"0x{signed.s:064x}", "v": signed.v}


# ------------------------------------------------------------------ actions
def order_wire(asset: int, is_buy: bool, px: float, sz: float, reduce_only: bool, order_type: dict) -> dict:
    if "limit" in order_type:
        t = {"limit": {"tif": order_type["limit"]["tif"]}}
    else:
        trig = order_type["trigger"]
        t = {"trigger": {"isMarket": trig["isMarket"], "triggerPx": float_to_wire(trig["triggerPx"]), "tpsl": trig["tpsl"]}}
    return {"a": asset, "b": is_buy, "p": float_to_wire(px), "s": float_to_wire(sz), "r": reduce_only, "t": t}


def order_action(wires: list[dict]) -> dict:
    return {"type": "order", "orders": wires, "grouping": "na"}


def cancel_action(asset: int, oid: int) -> dict:
    return {"type": "cancel", "cancels": [{"a": asset, "o": oid}]}


def leverage_action(asset: int, leverage: int, is_cross: bool) -> dict:
    return {"type": "updateLeverage", "asset": asset, "isCross": is_cross, "leverage": int(leverage)}


class _Nonces:
    """Strictly increasing millisecond nonces (Hyperliquid rejects reused ones per signer)."""

    def __init__(self):
        self._last = 0
        self._lock = asyncio.Lock()

    async def next(self) -> int:
        async with self._lock:
            n = max(int(time.time() * 1000), self._last + 1)
            self._last = n
            return n


_NONCES = _Nonces()


class HyperliquidExchange:
    """Async client for one network; stateless apart from a short meta cache."""

    def __init__(self, network: str, transport: Optional[httpx.AsyncBaseTransport] = None, timeout: float = 10.0):
        self.network = network
        self.base = network_config(network)["api"]
        self.is_mainnet = network == "mainnet"
        self._transport = transport
        self._timeout = timeout
        self._meta: Optional[tuple[float, dict]] = None

    async def _post(self, path: str, body: dict) -> Any:
        try:
            async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
                res = await client.post(self.base + path, json=body)
        except httpx.HTTPError as exc:
            raise ExchangeError(f"Hyperliquid unreachable ({exc.__class__.__name__})") from exc
        if res.status_code != 200:
            raise ExchangeError(f"Hyperliquid returned HTTP {res.status_code}: {res.text[:200]}")
        return res.json()

    async def info(self, body: dict) -> Any:
        return await self._post("/info", body)

    async def asset(self, coin: str) -> dict:
        """{'index', 'szDecimals', 'maxLeverage'} for a perp coin (meta cached 10 min)."""
        if not self._meta or time.time() - self._meta[0] > 600:
            meta = await self.info({"type": "meta"})
            table = {a["name"]: {"index": i, "szDecimals": a["szDecimals"], "maxLeverage": a.get("maxLeverage", 1)}
                     for i, a in enumerate(meta.get("universe", []))}
            self._meta = (time.time(), table)
        if coin not in self._meta[1]:
            raise ExchangeError(f"{coin} is not listed on Hyperliquid {self.network}")
        return self._meta[1][coin]

    async def mid(self, coin: str) -> float:
        mids = await self.info({"type": "allMids"})
        if coin not in mids:
            raise ExchangeError(f"No mid price for {coin}")
        return float(mids[coin])

    async def position(self, user: str, coin: str) -> float:
        """Signed position size for `coin` (+ long, − short, 0 flat)."""
        state = await self.info({"type": "clearinghouseState", "user": user})
        for row in state.get("assetPositions", []):
            p = row.get("position") or {}
            if p.get("coin") == coin:
                return float(p.get("szi") or 0)
        return 0.0

    async def available_equity(self, user: str) -> float:
        """USDC free to open new positions: the perps account's withdrawable margin, or, for
        unified accounts whose USDC sits in spot (perps equity reads 0), spot USDC minus holds."""
        state = await self.info({"type": "clearinghouseState", "user": user}) or {}
        perp_equity = float(((state.get("marginSummary") or {}).get("accountValue")) or 0)
        if perp_equity > 0:
            return max(0.0, float(state.get("withdrawable") or 0))
        spot = await self.info({"type": "spotClearinghouseState", "user": user}) or {}
        for b in spot.get("balances", []):
            if b.get("coin") == "USDC":
                return max(0.0, float(b.get("total") or 0) - float(b.get("hold") or 0))
        return 0.0

    async def open_orders(self, user: str) -> list:
        return await self.info({"type": "frontendOpenOrders", "user": user})

    async def _exchange(self, private_key: str, action: dict) -> dict:
        nonce = await _NONCES.next()
        signature = sign_l1_action(private_key, action, nonce, self.is_mainnet)
        res = await self._post("/exchange", {"action": action, "nonce": nonce, "signature": signature})
        if not isinstance(res, dict) or res.get("status") != "ok":
            raise ExchangeError(str(res.get("response") if isinstance(res, dict) else res))
        return res

    async def update_leverage(self, private_key: str, coin: str, leverage: int, is_cross: bool = False) -> None:
        a = await self.asset(coin)
        await self._exchange(private_key, leverage_action(a["index"], min(int(leverage), int(a["maxLeverage"])), is_cross))

    async def market_order(self, private_key: str, coin: str, is_buy: bool, size: float, *, reduce_only: bool = False,
                           slippage: float = DEFAULT_SLIPPAGE, mid: Optional[float] = None) -> dict:
        """IOC limit at mid ± slippage. Returns {'oid','filled','avg_px','limit_px'} (filled may be 0)."""
        a = await self.asset(coin)
        sz = round_size(size, a["szDecimals"])
        if sz <= 0:
            raise ExchangeError("Order size rounds to zero")
        ref = mid or await self.mid(coin)
        px = round_price(ref * (1 + slippage if is_buy else 1 - slippage), a["szDecimals"], is_buy)
        res = await self._exchange(private_key, order_action([order_wire(a["index"], is_buy, px, sz, reduce_only, {"limit": {"tif": "Ioc"}})]))
        return _first_status(res, limit_px=px, size=sz)

    async def stop_order(self, private_key: str, coin: str, is_buy: bool, size: float, trigger_px: float,
                         slippage: float = 0.05) -> dict:
        """Reduce-only stop-market trigger (protects the position if Quentra is offline)."""
        a = await self.asset(coin)
        sz = round_size(size, a["szDecimals"])
        tpx = round_price(trigger_px, a["szDecimals"])
        limit = round_price(tpx * (1 + slippage if is_buy else 1 - slippage), a["szDecimals"], is_buy)
        res = await self._exchange(private_key, order_action([order_wire(
            a["index"], is_buy, limit, sz, True, {"trigger": {"isMarket": True, "triggerPx": tpx, "tpsl": "sl"}})]))
        out = _first_status(res, limit_px=limit, size=sz)
        out["trigger_px"] = tpx
        return out

    async def active_asset_data(self, user: str, coin: str) -> dict:
        """Per-coin leverage setting, mark price and available-to-trade for a user."""
        return await self.info({"type": "activeAssetData", "user": user, "coin": coin})

    async def place_order(self, private_key: str, coin: str, is_buy: bool, size: float, limit_px: float, *, tif: str,
                          reduce_only: bool = False, sl_px: Optional[float] = None, tp_px: Optional[float] = None,
                          tpsl_slippage: float = 0.05) -> dict:
        """One limit order (tif Gtc/Alo/Ioc), optionally with entry-attached TP/SL.

        With TP/SL the order goes out with grouping normalTpsl: the children are
        reduce-only trigger-market orders sized like the entry. Hyperliquid holds
        them until the entry fills ("waitingForFill"), activates them on fill
        ("waitingForTrigger"), drops them if the entry is cancelled, and cancels
        them when the position is flat. Size and price must already be rounded.
        Returns _first_status of the entry; a child rejection raises ExchangeError.
        """
        a = await self.asset(coin)
        wires = [order_wire(a["index"], is_buy, limit_px, size, reduce_only, {"limit": {"tif": tif}})]
        for kind, px in (("sl", sl_px), ("tp", tp_px)):
            if px is None:
                continue
            tpx = round_price(px, a["szDecimals"])
            lim = round_price(tpx * (1 - tpsl_slippage if is_buy else 1 + tpsl_slippage), a["szDecimals"], not is_buy)
            wires.append(order_wire(a["index"], not is_buy, lim, size, True,
                                    {"trigger": {"isMarket": True, "triggerPx": tpx, "tpsl": kind}}))
        grouping = "normalTpsl" if len(wires) > 1 else "na"
        res = await self._exchange(private_key, {"type": "order", "orders": wires, "grouping": grouping})
        out = _first_status(res, limit_px=limit_px, size=size)
        for st in ((((res.get("response") or {}).get("data") or {}).get("statuses")) or [])[1:]:
            if isinstance(st, dict) and "error" in st:
                out["tpsl_error"] = st["error"]
        return out

    async def cancel(self, private_key: str, coin: str, oid: int) -> None:
        a = await self.asset(coin)
        await self._exchange(private_key, cancel_action(a["index"], int(oid)))

    async def position_tpsl(self, private_key: str, coin: str, position_is_long: bool, *,
                            sl_px: Optional[float] = None, tp_px: Optional[float] = None, slippage: float = 0.05) -> None:
        """Position-level TP/SL (grouping positionTpsl, size 0): Hyperliquid sizes them to the
        whole position, follows partial closes and cancels them when the position is flat.
        The response carries no oids ("waitingForTrigger"); read them back from open orders."""
        a = await self.asset(coin)
        is_buy = not position_is_long
        wires = []
        for kind, px in (("sl", sl_px), ("tp", tp_px)):
            if px is None:
                continue
            tpx = round_price(px, a["szDecimals"])
            limit = round_price(tpx * (1 + slippage if is_buy else 1 - slippage), a["szDecimals"], is_buy)
            wires.append(order_wire(a["index"], is_buy, limit, 0.0, True,
                                    {"trigger": {"isMarket": True, "triggerPx": tpx, "tpsl": kind}}))
        if not wires:
            return
        res = await self._exchange(private_key, {"type": "order", "orders": wires, "grouping": "positionTpsl"})
        for st in (((res.get("response") or {}).get("data") or {}).get("statuses")) or []:
            if isinstance(st, dict) and "error" in st:
                raise ExchangeError(st["error"])


def _first_status(res: dict, *, limit_px: float, size: float) -> dict:
    statuses = (((res.get("response") or {}).get("data") or {}).get("statuses")) or []
    st = statuses[0] if statuses else {}
    if isinstance(st, dict) and "error" in st:
        raise ExchangeError(st["error"])
    if isinstance(st, dict) and "filled" in st:
        f = st["filled"]
        return {"oid": f.get("oid"), "filled": float(f.get("totalSz", 0)), "avg_px": float(f.get("avgPx", 0)),
                "limit_px": limit_px, "size": size, "status": "filled"}
    if isinstance(st, dict) and "resting" in st:
        return {"oid": st["resting"].get("oid"), "filled": 0.0, "avg_px": None, "limit_px": limit_px, "size": size, "status": "resting"}
    return {"oid": None, "filled": 0.0, "avg_px": None, "limit_px": limit_px, "size": size, "status": str(st)}


__all__ = ["HyperliquidExchange", "ExchangeError", "NETWORKS", "round_price", "round_size", "float_to_wire", "sign_l1_action"]
