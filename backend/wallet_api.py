"""Wallet sign-in and Hyperliquid agent-wallet approval (stage 1: connect only).

Flow
1. POST /api/wallet/challenge   -> EIP-4361 message with a single-use nonce
2. wallet personal_sign          -> POST /api/wallet/verify -> httpOnly session cookie
3. POST /api/wallet/agent/prepare -> server generates an agent key (encrypted at
   rest) and returns the approveAgent EIP-712 payload
4. wallet eth_signTypedData_v4   -> POST /api/wallet/agent/approve: the server
   checks the signer is the signed-in wallet, relays to Hyperliquid /exchange,
   and marks the agent active only if Hyperliquid accepts it.

No orders are placed here.

Networks: every wallet picks Hyperliquid testnet or mainnet (PUT /api/wallet/network,
stored per wallet). Agents, automation settings and positions are kept per network.
Wallets that never chose use the server default (``QUENTRA_HL_NETWORK``, testnet).

Cookie-session endpoints reject cross-origin browser requests: the Origin check
plus SameSite=Strict keeps another site from acting with a user's session.

Phones usually have no wallet in the browser, so a signed-in browser can link one
with a single-use code (POST /link/start, /link/redeem). A linked session is
view-only: see require_session.

Signing in with an emailed code is in email_login; those sessions (scope 'email')
are view-only too, and have no wallet until one is connected.

The same session signs the user in to the whole terminal: the cookie is scoped
to /api so every API call carries it (main.request_verified_user reads it).
Sign-in endpoints are rate limited per client IP.
"""
from __future__ import annotations

import os
import re
import secrets
import time
from typing import Any, Optional
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

import hl_signing
import security
from hl_signing import SigningUnavailable
from hyperliquid_info import normalize_address
import mailer
from wallet_store import LINK_CODE_TTL_S, LINKED_TTL_S, SESSION_TTL_S, WalletStore, is_account

COOKIE = "quentra_wallet"
COOKIE_PATH = "/api"
LEGACY_COOKIE_PATH = "/api/wallet"  # sessions issued before the terminal-wide login
# (requests, seconds) per client IP
RATE_LIMITS = {"challenge": (20, 60), "verify": (10, 60), "agent": (10, 60), "portfolio": (60, 60),
               "trade": (60, 60), "link": (10, 60), "push": (30, 60), "widget": (60, 60),
               "email": (5, 60), "email_verify": (10, 60), "markets": (120, 60),
               "drawings": (120, 60), "algo": (60, 60)}
PENDING_TTL_S = 15 * 60
# What a linked phone or an email session may change: its own notifications, favorite coins,
# Screener filters and chart drawings, and signing out.
_LINKED_WRITES = ("/api/wallet/push", "/api/wallet/markets", "/api/wallet/logout-all")
_HEX_SIG = re.compile(r"^0x[0-9a-fA-F]{130}$")

router = APIRouter(prefix="/api/wallet", tags=["wallet"])

_store: Optional[WalletStore] = None
_transport: Optional[httpx.AsyncBaseTransport] = None  # tests inject a MockTransport
# Called as fn(address, token_hash) when a session ends; one of the two is None.
logout_hooks: list = []
# Called as fn(account_id, address) when an email account is connected to a wallet.
link_hooks: list = []


def store() -> WalletStore:
    global _store
    if _store is None:
        _store = WalletStore()
    return _store


def configure(*, wallet_store: Optional[WalletStore] = None, transport: Optional[httpx.AsyncBaseTransport] = None) -> None:
    """Test hook: swap the store and the outbound HTTP transport."""
    global _store, _transport
    if wallet_store is not None:
        _store = wallet_store
    _transport = transport


def network() -> str:
    """Server default network (wallets that never picked one, and signed-out visitors)."""
    net = os.environ.get("QUENTRA_HL_NETWORK", "testnet").strip().lower()
    return net if net in hl_signing.NETWORKS else "testnet"


def network_for(address: Optional[str]) -> str:
    """The Hyperliquid network this wallet trades on."""
    if address:
        pref = store().network_pref(address)
        if pref in hl_signing.NETWORKS:
            return pref
    return network()


def request_network(request: Request) -> str:
    return network_for(_session_address(request))


def _execution_enabled(net: str) -> bool:
    from executor import execution_enabled  # local import: executor imports wallet_store, not this module
    return execution_enabled(net)


# ------------------------------------------------------------------ helpers
def client_ip(request: Request) -> str:
    return security.client_key(request.client.host if request.client else None, request.headers.get("cf-connecting-ip"))


def rate_limit(request: Request, bucket: str) -> None:
    limit, window = RATE_LIMITS[bucket]
    retry = security.limiter.hit(bucket, client_ip(request), limit, window)
    if retry:
        what = "sign-in attempts" if bucket in ("challenge", "verify", "email", "email_verify") else "requests"
        raise HTTPException(status_code=429, detail=f"Too many {what}. Wait a minute and try again.",
                            headers={"Retry-After": str(retry)})


def reset_rate_limits() -> None:
    """Test hook."""
    security.limiter.reset()


def session_token(request: Request) -> Optional[str]:
    return request.cookies.get(COOKIE)


def _host(request: Request) -> str:
    # X-Forwarded-Host is ignored: proxies pass a client-sent copy through, and this
    # host ends up in the sign-in message. Trusting it would let a phishing site
    # request a message for its own domain and replay the signature here.
    return (request.headers.get("host") or "").strip().lower()


def require_known_host(request: Request) -> None:
    """Refuse hosts outside QUENTRA_ALLOWED_HOSTS (when set). Loopback always works."""
    allowed = security.allowed_hosts()
    host = _host(request)
    name = urlparse(f"//{host}").hostname or ""
    if allowed and host not in allowed and name not in allowed and name not in ("localhost", "127.0.0.1", "::1"):
        raise HTTPException(status_code=403, detail="This host is not enabled on this server")


def _is_https(request: Request) -> bool:
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "").split(",")[0].strip()
    return proto == "https"


def require_same_origin(request: Request) -> None:
    require_known_host(request)
    origin = request.headers.get("origin")
    if origin is None:  # non-browser clients; browsers always send Origin on cross-origin POSTs
        return
    if urlparse(origin).netloc.lower() != _host(request):
        raise HTTPException(status_code=403, detail="Cross-origin request rejected")


def _session_address(request: Request) -> Optional[str]:
    return store().session_address(session_token(request))


def session_address(request: Request) -> Optional[str]:
    """Signed-in wallet (lower-case) or email account id for this request, or None."""
    return _session_address(request)


def session_scope(request: Request) -> Optional[str]:
    """'full' (signed with the wallet), 'linked' (view-only phone), 'email' (view-only) or None."""
    session = store().session(session_token(request))
    return session["scope"] if session else None


def require_session(request: Request) -> str:
    """Signed-in wallet, or 401. Only a session signed with the wallet may change things: linked
    phones and email sessions are refused every write except _LINKED_WRITES. An email account
    without a wallet reaches nothing but those (and gets its id): deny by default, for all routers."""
    require_same_origin(request)
    session = store().session(session_token(request))
    if not session:
        raise HTTPException(status_code=401, detail="Connect and sign in with your wallet first")
    path = request.url.path
    own = any(path == p or path.startswith(p + "/") for p in _LINKED_WRITES)
    if is_account(session["address"]) and not own:
        raise HTTPException(status_code=403, detail="Connect your wallet to use this.")
    if session["scope"] != "full" and request.method not in ("GET", "HEAD") and not own:
        if session["scope"] == "email":
            raise HTTPException(status_code=403, detail="You are signed in with email, which is view-only. Sign in with your wallet to trade.")
        raise HTTPException(status_code=403, detail="This device is linked for viewing only. Trade from the browser where your wallet is.")
    return session["address"]


def start_session(request: Request, response: Response, owner: str, ttl_s: int, scope: str) -> None:
    """Every sign-in gets a fresh token (no session fixation); the session this browser held ends."""
    store().delete_session(session_token(request))
    token = store().create_session(owner, ttl_s=ttl_s, scope=scope)
    response.delete_cookie(COOKIE, path=LEGACY_COOKIE_PATH)
    response.set_cookie(COOKIE, token, max_age=ttl_s, httponly=True, samesite="strict",
                        secure=_is_https(request), path=COOKIE_PATH)


def _ended(address: Optional[str] = None, token_hash: Optional[str] = None) -> None:
    for hook in logout_hooks:
        hook(address, token_hash)


def _require_signing() -> None:
    if not hl_signing.signing_available():
        raise HTTPException(status_code=503, detail="Wallet signing is not available on this server yet (eth-account missing)")


def _agent_view(agent: Optional[dict]) -> Optional[dict]:
    if not agent:
        return None
    return {"agent_address": agent["agent_address"], "status": agent["status"], "network": agent["network"],
            "created_at": agent["created_at"], "approved_at": agent.get("approved_at")}


async def _hl_post(path: str, body: dict, net: str) -> Any:
    url = hl_signing.network_config(net)["api"] + path
    try:
        async with httpx.AsyncClient(timeout=15.0, transport=_transport) as client:
            res = await client.post(url, json=body)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Hyperliquid unreachable ({exc.__class__.__name__})") from exc
    if res.status_code != 200:
        raise HTTPException(status_code=502, detail=f"Hyperliquid returned HTTP {res.status_code}")
    try:
        return res.json()
    except ValueError as exc:
        raise HTTPException(status_code=502, detail="Hyperliquid returned an unreadable response") from exc


def _friendly_hl_error(msg: str, network_name: str) -> str:
    low = msg.lower()
    if "does not exist" in low or "must deposit" in low:
        net = "testnet " if network_name == "testnet" else ""
        return f"This wallet has no Hyperliquid {net}account yet. Deposit USDC on Hyperliquid first, then approve again."
    if "nonce" in low:
        return "The approval expired. Please approve again."
    return f"Hyperliquid rejected the approval: {msg}"


# ------------------------------------------------------------------ models
class ChallengeIn(BaseModel):
    address: str
    chain_id: int = Field(default=1, ge=1)


class VerifyIn(BaseModel):
    address: str
    nonce: str = Field(min_length=8, max_length=64)
    signature: str
    # The email shown to the user when they chose to connect it to this wallet.
    link_email: Optional[str] = Field(default=None, max_length=254)


class PrepareIn(BaseModel):
    chain_id: int = Field(ge=1)


class ApproveIn(BaseModel):
    signature: str


class LinkIn(BaseModel):
    code: str = Field(min_length=1, max_length=32)


class NetworkIn(BaseModel):
    network: str


# ---------------------------------------------------------------- endpoints
def _networks_view(address: Optional[str] = None) -> dict:
    """Per network: app link, whether Quentra may trade there, and this wallet's agent status."""
    out = {}
    for net in hl_signing.NETWORKS:
        agent = None
        if address:
            agent = store().active_agent(address, net) or store().pending_agent(address, net)
        out[net] = {"app_url": hl_signing.NETWORKS[net]["app"], "execution_available": _execution_enabled(net),
                    "agent": agent["status"] if agent else None}
    return out


@router.get("/config")
async def wallet_config(request: Request):
    net = request_network(request)
    return {"network": net, "default_network": network(), "app_url": hl_signing.NETWORKS[net]["app"],
            "signing_available": hl_signing.signing_available(), "agent_name": hl_signing.AGENT_NAME,
            "networks": _networks_view(), "email_sign_in": mailer.configured()}


@router.post("/challenge")
async def wallet_challenge(body: ChallengeIn, request: Request):
    require_same_origin(request)
    rate_limit(request, "challenge")
    try:
        address = normalize_address(body.address)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    host = _host(request) or "quentra"
    origin = f"{'https' if _is_https(request) else 'http'}://{host}"
    nonce = secrets.token_hex(12)
    message, expires = hl_signing.sign_in_message(domain=host, origin=origin, address=address,
                                                  chain_id=body.chain_id, nonce=nonce)
    store().put_nonce(nonce, address, message, expires.timestamp())
    return {"message": message, "nonce": nonce}


@router.post("/verify")
async def wallet_verify(body: VerifyIn, request: Request, response: Response):
    require_same_origin(request)
    rate_limit(request, "verify")
    _require_signing()
    try:
        address = normalize_address(body.address)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    message = store().take_nonce(body.nonce, address)
    if not message:
        raise HTTPException(status_code=401, detail="Sign-in request expired. Please try again.")
    try:
        signer = hl_signing.recover_personal_sign(message, body.signature)
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    if signer != address:
        raise HTTPException(status_code=401, detail="Signature does not match this wallet")
    if body.link_email:
        _link_email(request, address, body.link_email)
    start_session(request, response, address, SESSION_TTL_S, "full")
    return {"address": address}


def _link_email(request: Request, address: str, email: str) -> None:
    """Connect the email this browser is signed in with. The client names it, so a wallet is
    never tied to an account other than the one its owner saw on screen."""
    session = store().session(session_token(request))
    account = store().account_of(session["address"]) if session and session["scope"] == "email" else None
    if not account or account["email"] != email.strip().lower():
        raise HTTPException(status_code=409, detail="Your email session has ended. Sign in with your email again, then connect the wallet.")
    connect_account(account["id"], address)


def connect_account(account_id: str, address: str) -> None:
    """Tie an email account to a wallet. Both must have been proven by the caller."""
    try:
        ended = store().link_email(account_id, address)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail="This wallet or email is already connected to another account. "
                                                    "Sign in with the wallet and disconnect the old email first.") from exc
    for hook in link_hooks:
        hook(account_id, address)
    for token_hash in ended:
        _ended(token_hash=token_hash)


@router.post("/link/start")
async def link_start(request: Request):
    """A code that signs one phone in to this wallet, view-only. Needs the wallet's own session."""
    address = require_session(request)
    rate_limit(request, "link")
    return {"code": store().create_link_code(address), "expires_in": LINK_CODE_TTL_S}


@router.get("/link/status")
async def link_status(request: Request):
    """Whether the code shown on this screen is still unused."""
    return {"pending": store().link_pending(require_session(request))}


def take_code(raw: str) -> str:
    """Consume a link code; returns its wallet or raises 401."""
    code = re.sub(r"[^0-9A-Z]", "", raw.upper())
    address = store().take_link_code(code) if len(code) == 8 else None
    if not address:
        raise HTTPException(status_code=401, detail="This code is wrong, already used or expired. Create a new one on your computer.")
    return address


@router.post("/link/redeem")
async def link_redeem(body: LinkIn, request: Request, response: Response):
    require_same_origin(request)
    rate_limit(request, "link")
    address = take_code(body.code)
    start_session(request, response, address, LINKED_TTL_S, "linked")
    return {"address": address, "scope": "linked"}


@router.get("/me")
async def wallet_me(request: Request, response: Response, verify: bool = False):
    session = store().session(session_token(request))
    address = session["address"] if session else None
    net = network_for(address)
    if not address:
        return {"address": None, "email_sign_in": mailer.configured(), "network": net, "agent": None, "plan": None, "networks": _networks_view()}
    # Sessions issued before the terminal-wide login had their cookie scoped to
    # /api/wallet only; re-issue the same token for /api so it covers the app.
    response.set_cookie(COOKIE, session_token(request), max_age=max(1, int(session["expires_at"] - time.time())), httponly=True,
                        samesite="strict", secure=_is_https(request), path=COOKIE_PATH)
    plan = store().plan(address)
    account = store().account_of(address) if session["scope"] in ("full", "email") else None
    mail = {"email_sign_in": mailer.configured(), "account_id": account["id"] if account else None, "email": account["email"] if account else None}
    if is_account(address):
        return {"address": None, **mail, "scope": session["scope"], "network": net, "agent": None, "plan": plan,
                "networks": _networks_view()}
    agent = store().active_agent(address, net) or store().pending_agent(address, net)
    view = _agent_view(agent)
    if verify and view and view["status"] == "active":
        # Confirm Hyperliquid still lists the agent (it can be removed from their UI).
        rows = await _hl_post("/info", {"type": "extraAgents", "user": address}, net)
        match = next((r for r in rows or [] if str(r.get("address", "")).lower() == view["agent_address"].lower()), None)
        view["on_chain"] = match is not None
        view["valid_until"] = match.get("validUntil") if match else None
    return {"address": address, **mail, "scope": session["scope"], "network": net, "agent": view, "plan": plan, "networks": _networks_view(address)}


@router.put("/network")
async def wallet_network(body: NetworkIn, request: Request, response: Response):
    """Switch this wallet between Hyperliquid testnet and mainnet (agents and settings are per network)."""
    address = require_session(request)
    net = body.network.strip().lower()
    if net not in hl_signing.NETWORKS:
        raise HTTPException(status_code=422, detail="network must be testnet or mainnet")
    store().set_network_pref(address, net)
    return await wallet_me(request, response)


@router.post("/logout")
async def wallet_logout(request: Request, response: Response):
    require_same_origin(request)
    session = store().session(session_token(request))
    store().delete_session(session_token(request))
    if session:
        _ended(token_hash=session["token_hash"])
    response.delete_cookie(COOKIE, path=COOKIE_PATH)
    response.delete_cookie(COOKIE, path=LEGACY_COOKIE_PATH)
    return {"ok": True}


@router.post("/logout-all")
async def wallet_logout_all(request: Request, response: Response):
    """Sign this wallet out on every device."""
    address = require_session(request)
    ended = store().delete_sessions_for(address)
    _ended(address=address)
    response.delete_cookie(COOKIE, path=COOKIE_PATH)
    response.delete_cookie(COOKIE, path=LEGACY_COOKIE_PATH)
    return {"ok": True, "sessions_ended": ended}


@router.post("/agent/prepare")
async def agent_prepare(body: PrepareIn, request: Request):
    address = require_session(request)
    rate_limit(request, "agent")
    _require_signing()
    net = network_for(address)
    agent_address, private_key = hl_signing.new_agent_key()
    nonce = int(time.time() * 1000)
    store().create_pending_agent(address, net, agent_address, private_key, nonce, body.chain_id)
    typed = hl_signing.approve_agent_typed_data(network=net, agent_address=agent_address, nonce=nonce,
                                                signature_chain_id=body.chain_id)
    return {"agent_address": agent_address, "typed_data": typed, "network": net}


@router.post("/agent/approve")
async def agent_approve(body: ApproveIn, request: Request):
    address = require_session(request)
    rate_limit(request, "agent")
    _require_signing()
    if not _HEX_SIG.match(body.signature or ""):
        raise HTTPException(status_code=422, detail="Signature must be 65 bytes of hex")
    net = network_for(address)
    pending = store().pending_agent(address, net)
    if not pending or time.time() - pending["created_at"] > PENDING_TTL_S:
        raise HTTPException(status_code=409, detail="No approval in progress. Start again.")
    typed = hl_signing.approve_agent_typed_data(network=net, agent_address=pending["agent_address"],
                                                nonce=pending["nonce"], signature_chain_id=pending["signature_chain_id"])
    try:
        signer = hl_signing.recover_typed_data(typed, body.signature)
    except (ValueError, SigningUnavailable) as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    if signer != address:
        raise HTTPException(status_code=401, detail="Approval was signed by a different wallet")
    payload = {"action": hl_signing.approve_agent_action(typed), "nonce": pending["nonce"],
               "signature": hl_signing.split_signature(body.signature)}
    result = await _hl_post("/exchange", payload, net)
    if not isinstance(result, dict) or result.get("status") != "ok":
        msg = result.get("response") if isinstance(result, dict) else str(result)
        raise HTTPException(status_code=400, detail=_friendly_hl_error(str(msg), net))
    store().activate_agent(pending["id"])
    return {"agent": _agent_view(store().active_agent(address, net))}


@router.post("/agent/revoke")
async def agent_revoke(request: Request):
    address = require_session(request)
    net = network_for(address)
    changed = store().revoke_agents(address, net)
    return {"revoked": changed, "network": net, "app_url": hl_signing.NETWORKS[net]["app"]}
