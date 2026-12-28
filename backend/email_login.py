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

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

import mailer
import wallet_api
from wallet_store import EMAIL_CODE_TTL_S, EMAIL_TTL_S

logger = logging.getLogger(__name__)
RESEND_S = 60
MAX_PER_ADDRESS_HOUR = 5
MAX_PER_ADDRESS_DAY = 15
MAX_PER_CLIENT_HOUR = 20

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


def message(code: str) -> tuple[str, str, str]:
    """(subject, text, html)"""
    minutes = EMAIL_CODE_TTL_S // 60
    note = "Never share this code. Quentra will not ask for it by chat or phone. If you did not request it, ignore this email."
    text = f"Your Quentra sign-in code is {code}\n\nIt works once and expires in {minutes} minutes.\n\n{note}\n"
    html = f"""<!doctype html><html><body style="margin:0;padding:32px 16px;background:#f5f5f7;font-family:-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;color:#1d1d1f">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:440px;background:#ffffff;border-radius:20px;border:1px solid #e5e5ea"><tr><td style="padding:32px">
<p style="margin:0 0 20px;font-size:16px;font-weight:600">Quentra</p>
<p style="margin:0;font-size:15px;line-height:22px">Your sign-in code</p>
<p style="margin:12px 0;padding:16px 0;border-radius:14px;background:#f5f5f7;text-align:center;font-family:Menlo,Consolas,monospace;font-size:32px;font-weight:600;letter-spacing:8px">{code}</p>
<p style="margin:0;font-size:14px;line-height:20px">It works once and expires in {minutes} minutes.</p>
<p style="margin:20px 0 0;font-size:12px;line-height:18px;color:#6e6e73">{note}</p>
</td></tr></table></td></tr></table></body></html>"""
    return f"{code} is your Quentra code", text, html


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
    challenge, code = secrets.token_urlsafe(24), f"{secrets.randbelow(10 ** 6):06d}"
    store.put_email_code(challenge, email, code, client, now)  # first, so that parallel requests count
    try:
        await asyncio.get_running_loop().run_in_executor(_senders, mailer.send, email, *message(code))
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
