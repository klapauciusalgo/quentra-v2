"""Outgoing email over SMTP (sign-in codes). Works with any provider: Gmail, Resend, SES, Brevo...

Settings come from ``runtime/secrets/email.json`` (mode 0600, written by ``manage_email.py``) or
from the environment, which wins: QUENTRA_SMTP_HOST, QUENTRA_SMTP_PORT, QUENTRA_SMTP_USER,
QUENTRA_SMTP_PASSWORD, QUENTRA_EMAIL_FROM. They are read on every use, so no restart is needed.
Without a host and a sender, email sign-in is off and only wallets can sign in.

Port 465 uses TLS from the start; every other port must offer STARTTLS. Unencrypted sending is
possible only to this machine itself.
"""
from __future__ import annotations

import json
import logging
import os
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from pathlib import Path
from typing import NamedTuple, Optional

logger = logging.getLogger(__name__)
SETTINGS_FILE = Path(__file__).resolve().parent / "runtime" / "secrets" / "email.json"
TIMEOUT_S = 15
LOOPBACK = ("localhost", "127.0.0.1", "::1")
# Plain ASCII addresses only: no quoted local parts, no look-alike characters, no line breaks.
ADDRESS_RE = re.compile(r"[a-z0-9!#$%&'*+/=?^_`{|}~-]+(\.[a-z0-9!#$%&'*+/=?^_`{|}~-]+)*"
                        r"@([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]([a-z0-9-]{0,61}[a-z0-9])?")


class MailError(Exception):
    """The message was not accepted for delivery."""


class RecipientRefused(MailError):
    """The mail server refused this address."""


class Settings(NamedTuple):
    host: str
    port: int
    user: str
    password: str
    sender: str


def normalize_email(value: str) -> str:
    """Lower-case address, or ValueError."""
    email = (value or "").strip().lower()
    local, _, _ = email.partition("@")
    if len(email) > 254 or len(local) > 64 or not ADDRESS_RE.fullmatch(email):
        raise ValueError("Enter a valid email address.")
    return email


def settings() -> Optional[Settings]:
    stored: dict = {}
    try:
        stored = json.loads(SETTINGS_FILE.read_text())
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        logger.warning("Email settings file is unreadable")
    if not isinstance(stored, dict):
        stored = {}

    def get(env: str, key: str) -> str:
        return str(os.environ.get(env) or stored.get(key) or "").strip()

    host, sender = get("QUENTRA_SMTP_HOST", "host"), get("QUENTRA_EMAIL_FROM", "from")
    try:
        port = int(get("QUENTRA_SMTP_PORT", "port") or 587)
        sender = normalize_email(sender)
    except ValueError:
        return None
    if not host:
        return None
    return Settings(host, port, get("QUENTRA_SMTP_USER", "user"), get("QUENTRA_SMTP_PASSWORD", "password"), sender)


def configured() -> bool:
    return settings() is not None


def _connect(cfg: Settings) -> smtplib.SMTP:
    tls = ssl.create_default_context()
    if cfg.port == 465:
        return smtplib.SMTP_SSL(cfg.host, cfg.port, timeout=TIMEOUT_S, context=tls)
    server = smtplib.SMTP(cfg.host, cfg.port, timeout=TIMEOUT_S)
    try:
        server.ehlo()
        if server.has_extn("starttls"):
            server.starttls(context=tls)
            server.ehlo()
        elif cfg.host not in LOOPBACK:
            raise MailError("the mail server does not offer encryption")
    except BaseException:
        server.close()
        raise
    return server


def send(to: str, subject: str, text: str, html: str) -> None:
    """Blocking: call it from a thread. Raises MailError; never logs the recipient or the text."""
    cfg = settings()
    if cfg is None:
        raise MailError("email is not set up")
    msg = EmailMessage()
    msg["From"] = formataddr(("Quentra", cfg.sender))
    msg["To"] = to
    msg["Subject"] = subject
    msg["Date"] = formatdate()
    domain = cfg.sender.partition("@")[2]
    if domain not in ("gmail.com", "googlemail.com"):  # Gmail adds its own; one made here would look forged
        msg["Message-ID"] = make_msgid(domain=domain)
    msg["Auto-Submitted"] = "auto-generated"
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    try:
        with _connect(cfg) as server:
            if cfg.user:
                server.login(cfg.user, cfg.password)
            server.send_message(msg)
    except smtplib.SMTPRecipientsRefused as exc:
        codes = [code for code, _ in exc.recipients.values()]
        # 5xx: this address does not work. 4xx: try later (greylisting, quota).
        raise (RecipientRefused if codes and all(c >= 500 for c in codes) else MailError)("recipient refused") from exc
    except smtplib.SMTPAuthenticationError as exc:
        raise MailError("the mail server refused the user name or password") from exc
    except (smtplib.SMTPException, OSError, UnicodeError) as exc:
        raise MailError(f"{type(exc).__name__}") from exc
