"""Notification settings of the signed-in wallet.

GET    /api/wallet/push               server key, this wallet's devices, preferences, algo list
POST   /api/wallet/push/subscribe     add or refresh this browser
POST   /api/wallet/push/unsubscribe   remove this browser
DELETE /api/wallet/push/devices/{id}  remove another device
PUT    /api/wallet/push/prefs         what to notify
POST   /api/wallet/push/test          send a test to this browser
GET    /api/wallet/push/activity      recent automation results (testnet and live)
"""
from __future__ import annotations

import os
import re
import time
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool

import push_messages
import wallet_api
from push_service import PushService, _default_name
from push_store import PushStore
from webpush import Vapid, check_endpoint, check_keys

router = APIRouter(prefix="/api/wallet/push", tags=["push"])
MAX_MUTED = 200
_ALGO_KEY = re.compile(r"^(BTC|ETH):[a-z0-9][a-z0-9_-]{0,63}$")

_service: Optional[PushService] = None


def service() -> PushService:
    global _service
    if _service is None:
        # Push services want a contact for the sender: the site's own address unless one is set.
        _service = PushService(PushStore(), Vapid(), contact=os.environ.get("QUENTRA_PUSH_CONTACT") or None)
    return _service


def configure(new: Optional[PushService]) -> None:
    """Test hook."""
    global _service
    _service = new


def _signed_out(address: Optional[str], token_hash: Optional[str]) -> None:
    if address:
        service().store.delete_for_address(address)
    elif token_hash:
        service().store.delete_for_session(token_hash)


wallet_api.logout_hooks.append(_signed_out)


def _email_connected(account_id: str, address: str) -> None:
    service().store.move_prefs(account_id, address)


wallet_api.link_hooks.append(_email_connected)


class Keys(BaseModel):
    p256dh: str = Field(max_length=200)
    auth: str = Field(max_length=100)


class SubscribeIn(BaseModel):
    endpoint: str = Field(max_length=1024)
    keys: Keys
    # The endpoint this one replaces, when the browser rotated the subscription.
    replaces: Optional[str] = Field(default=None, max_length=1024)
    installed: bool = False


class EndpointIn(BaseModel):
    endpoint: str = Field(max_length=1024)


class PrefsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entry: Optional[StrictBool] = None
    exit: Optional[StrictBool] = None
    protect: Optional[StrictBool] = None
    automation: Optional[StrictBool] = None
    altseason: Optional[StrictBool] = None
    muted: Optional[list[str]] = Field(default=None, max_length=MAX_MUTED)


def device_label(user_agent: str, installed: bool) -> str:
    ua = user_agent or ""
    system = next((name for mark, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("CrOS", "ChromeOS"),
                                           ("Windows", "Windows"), ("Macintosh", "Mac"), ("Linux", "Linux")) if mark in ua), "Device")
    if installed:
        return f"{system} · Quentra app"
    browser = next((name for mark, name in (("Edg", "Edge"), ("OPR/", "Opera"), ("SamsungBrowser", "Samsung Internet"),
                                            ("Firefox", "Firefox"), ("FxiOS", "Firefox"), ("CriOS", "Chrome"), ("Chrome", "Chrome"),
                                            ("Safari", "Safari")) if mark in ua), "")
    return f"{system} · {browser}" if browser else system


def _view(address: str) -> dict:
    svc = service()
    devices = [{"id": d["id"], "label": d["label"], "created_at": d["created_at"], "last_sent_at": d["last_sent_at"]}
               for d in svc.store.devices(address)]
    return {"public_key": svc.vapid.public_key(), "devices": devices, "prefs": svc.store.prefs(address)}


def _algos() -> list[dict]:
    from execution_api import algo_catalog
    return [{"key": f"{a['coin']}:{a['strategy_id']}", "coin": a["coin"], "name": a["name"], "timeframe": a["timeframe"]}
            for a in algo_catalog()]


@router.get("")
async def push_settings(request: Request):
    return {**_view(wallet_api.require_session(request)), "algos": _algos()}


@router.post("/subscribe")
async def push_subscribe(body: SubscribeIn, request: Request):
    address = wallet_api.require_session(request)
    wallet_api.rate_limit(request, "push")
    try:
        endpoint = check_endpoint(body.endpoint)
        p256dh, auth = check_keys(body.keys.p256dh, body.keys.auth)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    session = wallet_api.store().session(wallet_api.session_token(request))
    store = service().store
    if body.replaces and body.replaces != endpoint:
        store.delete_endpoint(address, body.replaces)
    origin = f"https://{wallet_api._host(request)}"
    device_id = store.save_device(address, endpoint, p256dh, auth, origin,
                                  device_label(request.headers.get("user-agent", ""), body.installed),
                                  session["token_hash"] if session else None)
    return {**_view(address), "device_id": device_id}


@router.post("/unsubscribe")
async def push_unsubscribe(body: EndpointIn, request: Request):
    address = wallet_api.require_session(request)
    service().store.delete_endpoint(address, body.endpoint)
    return _view(address)


@router.delete("/devices/{device_id}")
async def push_remove_device(device_id: int, request: Request):
    address = wallet_api.require_session(request)
    if not service().store.delete_device(address, device_id):
        raise HTTPException(status_code=404, detail="Device not found")
    return _view(address)


@router.put("/prefs")
async def push_prefs(body: PrefsIn, request: Request):
    address = wallet_api.require_session(request)
    changes = body.model_dump(exclude_none=True)
    if "muted" in changes:
        if not all(_ALGO_KEY.match(k) for k in changes["muted"]):
            raise HTTPException(status_code=422, detail="Unknown algo")
        changes["muted"] = sorted(set(changes["muted"]))
    return {"prefs": service().store.set_prefs(address, changes)}


@router.post("/test")
async def push_test(body: EndpointIn, request: Request):
    address = wallet_api.require_session(request)
    wallet_api.rate_limit(request, "push")
    svc = service()
    device = svc.store.device(address, body.endpoint)
    if not device:
        raise HTTPException(status_code=404, detail="Notifications are not on for this device")
    now = int(time.time() * 1000)
    ok, problem = await svc.deliver(device, {
        "kind": "test", "tone": "info", "key": f"test:{now}", "title": "Quentra notifications are on",
        "body": "Algo signals and order results will appear like this.", "url": "/app", "ts": now, "network": None}, retry=False)
    if not ok:
        gone = svc.store.device(address, body.endpoint) is None
        raise HTTPException(status_code=410 if gone else 502, detail=problem)
    return {"ok": True}


@router.get("/activity")
async def push_activity(request: Request):
    from execution_api import exec_store
    address = wallet_api.require_session(request)
    return {"items": push_messages.order_activity(exec_store().order_log(address), _default_name)}
