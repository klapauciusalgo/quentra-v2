"""Hyperliquid signing helpers: wallet sign-in messages and agent approval.

Two kinds of signatures are involved in connecting a wallet (stage 1):

* Sign-in: the user signs a plain EIP-4361 style text message with
  ``personal_sign``. It proves they own the address; it is not a transaction
  and costs no gas.
* Agent approval: the user signs Hyperliquid's ``approveAgent`` EIP-712
  action. It authorises an agent ("API") wallet that Quentra holds to place
  and cancel orders on their account. Agent wallets cannot withdraw or
  transfer funds; Hyperliquid enforces that, not Quentra.

The typed-data builders are pure dicts. Anything that needs secp256k1 /
keccak comes from ``eth-account``, imported lazily so the rest of the API
keeps working on a server where it is not installed yet.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

NETWORKS = {
    "testnet": {"chain": "Testnet", "api": "https://api.hyperliquid-testnet.xyz", "app": "https://app.hyperliquid-testnet.xyz"},
    "mainnet": {"chain": "Mainnet", "api": "https://api.hyperliquid.xyz", "app": "https://app.hyperliquid.xyz"},
}
AGENT_NAME = "Quentra"
ZERO_ADDRESS = "0x0000000000000000000000000000000000000000"
SIGN_IN_TTL = timedelta(minutes=10)


class SigningUnavailable(RuntimeError):
    """eth-account is not installed on this server."""


def _eth():
    try:
        from eth_account import Account
        from eth_account.messages import encode_defunct, encode_typed_data
    except ImportError as exc:  # pragma: no cover - depends on the host
        raise SigningUnavailable("Wallet signing needs the eth-account package on the server") from exc
    return Account, encode_defunct, encode_typed_data


def signing_available() -> bool:
    try:
        _eth()
    except SigningUnavailable:
        return False
    return True


def network_config(network: str) -> dict:
    if network not in NETWORKS:
        raise ValueError(f"Unknown Hyperliquid network: {network}")
    return NETWORKS[network]


# ------------------------------------------------------------------- sign-in
def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sign_in_message(*, domain: str, origin: str, address: str, chain_id: int, nonce: str,
                    issued_at: Optional[datetime] = None) -> tuple[str, datetime]:
    """EIP-4361 ("Sign-In with Ethereum") text and its expiry time."""
    issued = issued_at or datetime.now(timezone.utc)
    expires = issued + SIGN_IN_TTL
    text = (
        f"{domain} wants you to sign in with your Ethereum account:\n"
        f"{checksum_address(address)}\n\n"
        "Sign in to Quentra. This does not send a transaction and costs no gas.\n\n"
        f"URI: {origin}\n"
        "Version: 1\n"
        f"Chain ID: {chain_id}\n"
        f"Nonce: {nonce}\n"
        f"Issued At: {_iso(issued)}\n"
        f"Expiration Time: {_iso(expires)}"
    )
    return text, expires


def checksum_address(address: str) -> str:
    """EIP-55 form (EIP-4361 requires it; wallets flag lower-case sign-in messages)."""
    try:
        from eth_utils import to_checksum_address
    except ImportError:  # pragma: no cover - eth-account ships eth-utils
        return address
    return to_checksum_address(address)


def recover_personal_sign(message: str, signature: str) -> str:
    """Address (lower-case) that produced a personal_sign signature of `message`."""
    Account, encode_defunct, _ = _eth()
    try:
        return Account.recover_message(encode_defunct(text=message), signature=signature).lower()
    except Exception as exc:  # malformed signature bytes
        raise ValueError("Signature could not be verified") from exc


# ------------------------------------------------------------ agent approval
def approve_agent_typed_data(*, network: str, agent_address: str, nonce: int, signature_chain_id: int,
                             agent_name: str = AGENT_NAME) -> dict:
    """EIP-712 payload for ``eth_signTypedData_v4``, exactly as Hyperliquid verifies it.

    `signature_chain_id` is the chain the user's wallet is on: wallets refuse
    to sign typed data for another chain, and Hyperliquid accepts any id as
    long as the action carries the same one.
    """
    return {
        "domain": {"name": "HyperliquidSignTransaction", "version": "1", "chainId": int(signature_chain_id),
                   "verifyingContract": ZERO_ADDRESS},
        "types": {
            "EIP712Domain": [
                {"name": "name", "type": "string"}, {"name": "version", "type": "string"},
                {"name": "chainId", "type": "uint256"}, {"name": "verifyingContract", "type": "address"},
            ],
            "HyperliquidTransaction:ApproveAgent": [
                {"name": "hyperliquidChain", "type": "string"}, {"name": "agentAddress", "type": "address"},
                {"name": "agentName", "type": "string"}, {"name": "nonce", "type": "uint64"},
            ],
        },
        "primaryType": "HyperliquidTransaction:ApproveAgent",
        "message": {"hyperliquidChain": network_config(network)["chain"], "agentAddress": agent_address,
                    "agentName": agent_name, "nonce": int(nonce)},
    }


def approve_agent_action(typed: dict) -> dict:
    """The /exchange action matching a signed approveAgent typed-data payload."""
    msg = typed["message"]
    return {
        "type": "approveAgent",
        "signatureChainId": hex(typed["domain"]["chainId"]),
        "hyperliquidChain": msg["hyperliquidChain"],
        "agentAddress": msg["agentAddress"],
        "agentName": msg["agentName"],
        "nonce": msg["nonce"],
    }


def split_signature(signature: str) -> dict:
    """0x{r}{s}{v} (65 bytes) -> {"r", "s", "v"} as Hyperliquid expects."""
    sig = (signature or "").strip()
    raw = sig[2:] if sig.startswith("0x") else sig
    if len(raw) != 130:
        raise ValueError("Signature must be 65 bytes")
    try:
        v = int(raw[128:], 16)
        int(raw[:128], 16)
    except ValueError as exc:
        raise ValueError("Signature is not hexadecimal") from exc
    if v < 27:
        v += 27
    return {"r": "0x" + raw[:64], "s": "0x" + raw[64:128], "v": v}


def recover_typed_data(typed: dict, signature: str) -> str:
    Account, _, encode_typed_data = _eth()
    try:
        return Account.recover_message(encode_typed_data(full_message=typed), signature=signature).lower()
    except Exception as exc:
        raise ValueError("Signature could not be verified") from exc


def new_agent_key() -> tuple[str, str]:
    """(address, private key hex) of a fresh agent wallet."""
    Account, _, _ = _eth()
    acct = Account.create()
    key = acct.key.hex()
    return acct.address, key if key.startswith("0x") else "0x" + key
