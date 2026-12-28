"""Sign up and sign in with an email address and a 6-digit code.

1. POST /api/wallet/email/start  {email}            -> code by email, challenge to this browser
2. POST /api/wallet/email/verify {challenge, code}  -> httpOnly session cookie

The first sign-in creates the account. The answer to step 1 is the same whether or not the
address has one. A code works once, for ten minutes, for five tries, and only together with the
challenge of the browser that asked for it. Only hashes are stored.

An email session (scope 'email') is view-only: it can read and manage its notifications. Trading
always takes a session signed with the wallet, so a stolen mailbox cannot place orders. An account
without a wallet has an id like ``acct_…`` where wallets have their address; the wallet's own
endpoints refuse it (wallet_api.require_session).

Connecting a wallet: /verify with ``link_email`` while signed in by email. From then on the email
opens that wallet's view. A wallet session can also add an email: /verify here with ``connect``. DELETE /api/wallet/email, from a wallet session, undoes it.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import hashlib
import logging
import os
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

import mailer
import push_api
import wallet_api
from wallet_store import EMAIL_CODE_TTL_S, EMAIL_TTL_S

logger = logging.getLogger(__name__)
RESEND_S = 60
MAX_PER_ADDRESS_HOUR = 5
MAX_PER_ADDRESS_DAY = 15
MAX_PER_CLIENT_HOUR = 20
DISPLAY_ZONE = timezone(timedelta(hours=7))  # the time zone the app shows

# Its own two threads: a slow mail server never holds up the threads the trading engine uses.
_senders = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="email")

router = APIRouter(prefix="/api/wallet/email", tags=["wallet"])


def daily_limit() -> int:
    """All codes sent in 24 hours: protects the sender's quota and reputation."""
    try:
        return max(1, int(os.environ.get("QUENTRA_EMAIL_DAILY_LIMIT", "300")))
    except ValueError:
        return 300


class StartIn(BaseModel):
    email: str = Field(max_length=320)


class CodeIn(BaseModel):
    challenge: str = Field(min_length=16, max_length=100)
    code: str = Field(max_length=20)
    # Add the email to the wallet this browser is signed in with, instead of signing in by email.
    connect: bool = False


def message(code: str, device: str = "", when: Optional[datetime] = None) -> tuple[str, str, str]:
    """(subject, text, html). `device` must come from push_api.device_label, never raw from the
    request; the Host header is left out for the same reason. No links and no remote images:
    nothing to click in a sign-in email, and spam filters trust it more."""
    minutes = EMAIL_CODE_TTL_S // 60
    at = (when or datetime.now(timezone.utc)).astimezone(DISPLAY_ZONE)
    stamp = f"{at.day} {at:%b %Y, %H:%M} (GMT+7)"
    rows = ([("Device", device)] if device else []) + [("Requested", stamp), ("Valid for", f"{minutes} minutes, one use")]
    ignore = "If you did not request this code, you can ignore this email. Nobody can sign in without it."
    private = "Keep the code to yourself. The Quentra team will never ask you for it."
    text = (f"Your Quentra sign-in code is {code}\n\nEnter it on the page where you asked to sign in.\n\n"
            + "\n".join(f"{k}: {v}" for k, v in rows)
            + f"\n\n{ignore} {private}\n\n--\nQuentra - Algorithmic signals and trading for BTC and ETH\nAutomated message about your sign-in request.\n")
    details = "".join(
        f'<tr><td class="q-dim" style="padding:6px 0;font-size:13px;line-height:20px;color:#6e6e73">{k}</td>'
        f'<td class="q-ink" align="right" style="padding:6px 0;font-size:13px;line-height:20px;color:#1d1d1f">{v}</td></tr>' for k, v in rows)
    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light dark"><meta name="supported-color-schemes" content="light dark"><title>Your Quentra sign-in code</title>
<style>@media (prefers-color-scheme:dark){{.q-page{{background:#0b0c10!important}}.q-card{{background:#15171d!important;border-color:#2a2d36!important}}.q-ink{{color:#f5f5f7!important}}.q-dim{{color:#a1a1a8!important}}.q-code{{background:#1e2129!important;border-color:#343845!important}}.q-line{{border-color:#2a2d36!important}}}}</style></head>
<body class="q-page" style="margin:0;padding:0;background:#f5f5f7;-webkit-text-size-adjust:100%">
<div style="display:none;max-height:0;overflow:hidden">Enter it to finish signing in. Valid for {minutes} minutes.</div>
<table role="presentation" class="q-page" width="100%" cellpadding="0" cellspacing="0" style="background:#f5f5f7;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"><tr><td align="center" style="padding:40px 16px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:480px">
<tr><td style="padding:0 4px 20px"><table role="presentation" cellpadding="0" cellspacing="0"><tr>
<td width="32" height="32" align="center" style="width:32px;height:32px;border-radius:9px;background:#0071e3;color:#ffffff;font-size:16px;font-weight:700;line-height:32px">Q</td>
<td class="q-ink" style="padding-left:10px;font-size:18px;font-weight:600;color:#1d1d1f">Quentra</td></tr></table></td></tr>
<tr><td class="q-card" style="padding:32px 28px;background:#ffffff;border:1px solid #e5e5ea;border-radius:18px">
<h1 class="q-ink" style="margin:0;font-size:22px;line-height:28px;font-weight:600;color:#1d1d1f">Your sign-in code</h1>
<p class="q-dim" style="margin:8px 0 24px;font-size:15px;line-height:22px;color:#6e6e73">Enter it on the page where you asked to sign in.</p>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td class="q-code q-ink" align="center" style="padding:20px 8px 20px 16px;background:#f5f8fd;border:1px solid #d9e6f7;border-radius:14px;font-family:'SF Mono',Menlo,Consolas,monospace;font-size:34px;line-height:40px;font-weight:600;letter-spacing:8px;color:#1d1d1f">{code}</td></tr></table>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin-top:20px">{details}</table>
<p class="q-dim q-line" style="margin:20px 0 0;padding-top:20px;border-top:1px solid #e5e5ea;font-size:13px;line-height:20px;color:#6e6e73">{ignore}<br><br>{private}</p>
</td></tr>
<tr><td class="q-dim" align="center" style="padding:24px 12px 0;font-size:12px;line-height:18px;color:#6e6e73">Quentra &middot; Algorithmic signals and trading for BTC and ETH<br>Automated message about your sign-in request.</td></tr>
</table></td></tr></table></body></html>"""
    return f"Your Quentra sign-in code: {code}", text, html


def _too_many(detail: str, retry: int) -> HTTPException:
    return HTTPException(status_code=429, detail=detail, headers={"Retry-After": str(max(1, retry))})


@router.post("/start")
async def email_start(body: StartIn, request: Request):
    wallet_api.require_same_origin(request)
    wallet_api.rate_limit(request, "email")
    if not mailer.configured():
        raise HTTPException(status_code=503, detail="Email sign-in is not available on this server.")
    try:
        email = mailer.normalize_email(body.email)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    store, now = wallet_api.store(), time.time()
    client = hashlib.sha256(f"email:{wallet_api.client_ip(request)}".encode()).hexdigest()[:32]
    sent = store.email_codes_sent(email, client, now)
    if sent["last"] and now - sent["last"] < RESEND_S:
        raise _too_many("A code was just sent. Check your inbox, or wait a minute for a new one.", int(RESEND_S - (now - sent["last"])) + 1)
    if sent["hour"] >= MAX_PER_ADDRESS_HOUR or sent["day"] >= MAX_PER_ADDRESS_DAY or sent["client_hour"] >= MAX_PER_CLIENT_HOUR:
        raise _too_many("Too many codes requested. Try again in an hour, or sign in with your wallet.", 3600)
    if sent["all_day"] >= daily_limit():
        logger.warning("Email sign-in: the daily limit of %d codes is reached", daily_limit())
        raise _too_many("Email sign-in is busy right now. Try again later, or sign in with your wallet.", 3600)
    device = push_api.device_label(request.headers.get("user-agent", ""), installed=False)
    challenge, code = secrets.token_urlsafe(24), f"{secrets.randbelow(10 ** 6):06d}"
    store.put_email_code(challenge, email, code, client, now)  # first, so that parallel requests count
    try:
        await asyncio.get_running_loop().run_in_executor(_senders, mailer.send, email, *message(code, device))
    except mailer.RecipientRefused as exc:
        store.fail_email_code(challenge)
        raise HTTPException(status_code=422, detail="This address cannot receive email. Check the spelling.") from exc
    except mailer.MailError as exc:
        store.fail_email_code(challenge)
        logger.warning("Email sign-in: code not sent: %s", exc)
        raise HTTPException(status_code=502, detail="The code could not be sent. Try again in a moment, or sign in with your wallet.") from exc
    return {"challenge": challenge, "email": email, "expires_in": EMAIL_CODE_TTL_S, "resend_in": RESEND_S}


@router.post("/verify")
async def email_verify(body: CodeIn, request: Request, response: Response):
    wallet_api.require_same_origin(request)
    wallet_api.rate_limit(request, "email_verify")
    session = None
    if body.connect:  # checked before the code, so that a refusal does not spend it
        session = wallet_api.store().session(wallet_api.session_token(request))
        if not session or session["scope"] != "full":
            raise HTTPException(status_code=403, detail="Sign in with your wallet first, then add your email.")
    code = "".join(ch for ch in body.code if ch in "0123456789")
    store = wallet_api.store()
    email, left = store.take_email_code(body.challenge, code)
    if email is None:
        if left:
            raise HTTPException(status_code=401, detail=f"That code is not right. {left} {'try' if left == 1 else 'tries'} left.")
        raise HTTPException(status_code=410, detail="This code has expired or was used. Request a new one.")
    account = store.email_account(email, create=True)
    if session:
        wallet_api.connect_account(account["id"], session["address"])
        return {"email": email, "address": session["address"], "scope": "full"}
    wallet_api.start_session(request, response, account["wallet"] or account["id"], EMAIL_TTL_S, "email")
    return {"email": email, "address": account["wallet"], "scope": "email"}


@router.delete("")
async def email_unlink(request: Request):
    """Disconnect the email from this wallet and sign its sessions out. Needs the wallet's own session."""
    address = wallet_api.require_session(request)
    for token_hash in wallet_api.store().unlink_email(address):
        wallet_api._ended(token_hash=token_hash)
    return {"email": None}
