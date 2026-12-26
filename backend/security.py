"""Request hardening shared by every endpoint: client identity, rate limits,
body-size cap, admin wallets and the Content-Security-Policy.

Environment
QUENTRA_ADMIN_WALLETS   comma-separated wallets allowed to use operator actions
                        (close an algo signal, floor demo). Empty: nobody.
QUENTRA_ALLOWED_HOSTS   comma-separated public host names. When set, wallet
                        actions are refused on any other host.
QUENTRA_CORS_ORIGINS    comma-separated origins allowed to read the API from
                        another site. Empty: same origin only.
QUENTRA_API_DOCS        1 serves /docs, /redoc and /openapi.json.
"""
from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import os
import re
import threading
import time
from collections import deque
from typing import Optional

MAX_BODY_BYTES = 64 * 1024  # the largest legitimate request is a small JSON form
# Per client IP and minute. The app itself stays far below both.
API_READ_LIMIT = (600, 60)
API_WRITE_LIMIT = (120, 60)
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def _env_list(name: str) -> list[str]:
    return [v.strip().lower().rstrip("/") for v in os.environ.get(name, "").split(",") if v.strip()]


def admin_wallets() -> set[str]:
    return set(_env_list("QUENTRA_ADMIN_WALLETS"))


def allowed_hosts() -> set[str]:
    return set(_env_list("QUENTRA_ALLOWED_HOSTS"))


def cors_origins() -> list[str]:
    # "*" is ignored on purpose: list the sites that need access.
    return [o for o in _env_list("QUENTRA_CORS_ORIGINS") if o != "*"]


def api_docs_enabled() -> bool:
    return os.environ.get("QUENTRA_API_DOCS") == "1"


# ---------------------------------------------------------------- client IP
def _is_loopback(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def client_key(peer: Optional[str], cf_connecting_ip: Optional[str]) -> str:
    """Identity used for rate limits. The CF-Connecting-IP header counts only when
    the peer is a proxy on this machine; from anyone else it is client-controlled.
    IPv6 clients are grouped by /64, the block a single customer controls."""
    host = (peer or "").strip()
    if cf_connecting_ip and _is_loopback(host):
        host = cf_connecting_ip.strip()
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return host[:64] or "unknown"
    if ip.version == 6 and ip.ipv4_mapped is None:
        return str(ipaddress.ip_network((ip, 64), strict=False))
    return str(ip.ipv4_mapped or ip) if ip.version == 6 else str(ip)


# -------------------------------------------------------------- rate limits
class RateLimiter:
    """Sliding window per (bucket, client). In memory: the app is one process."""

    MAX_KEYS = 10_000

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hits: dict[tuple[str, str], deque] = {}

    def hit(self, bucket: str, client: str, limit: int, window: float) -> int:
        """Count one request. Returns 0 when allowed, else seconds until the next try."""
        now = time.monotonic()
        with self._lock:
            hits = self._hits.get((bucket, client))
            if hits is None:
                if len(self._hits) >= self.MAX_KEYS:
                    self._prune(now)
                hits = self._hits[(bucket, client)] = deque()
            while hits and now - hits[0] > window:
                hits.popleft()
            if len(hits) >= limit:
                return int(window - (now - hits[0])) + 1
            hits.append(now)
            return 0

    def _prune(self, now: float, max_window: float = 60) -> None:
        for k in [k for k, v in self._hits.items() if not v or now - v[-1] > max_window]:
            del self._hits[k]
        while len(self._hits) >= self.MAX_KEYS:  # still full: drop the oldest entries
            del self._hits[next(iter(self._hits))]

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = RateLimiter()


class RequestGuard:
    """ASGI middleware: request rate per client IP on /api, and a request-body cap."""

    def __init__(self, app, max_body: int = MAX_BODY_BYTES):
        self.app = app
        self.max_body = max_body

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = dict(scope.get("headers") or [])
        if scope["path"].startswith("/api"):
            safe = scope["method"] in _SAFE_METHODS
            limit, window = API_READ_LIMIT if safe else API_WRITE_LIMIT
            client = client_key((scope.get("client") or ("", 0))[0], headers.get(b"cf-connecting-ip", b"").decode("latin-1"))
            retry = limiter.hit("api-read" if safe else "api-write", client, limit, window)
            if retry:
                return await self._reject(send, 429, "Too many requests. Wait a moment and try again.", retry)
        length = headers.get(b"content-length", b"")
        if length and (not length.isdigit() or int(length) > self.max_body):
            return await self._reject(send, 413, "Request body is too large")
        if scope["method"] in _SAFE_METHODS or length:
            return await self.app(scope, receive, send)

        # No declared length (chunked): read it here, up to the cap.
        body, more = b"", True
        while more:
            msg = await receive()
            if msg["type"] == "http.disconnect":
                return
            body += msg.get("body", b"")
            more = msg.get("more_body", False)
            if len(body) > self.max_body:
                return await self._reject(send, 413, "Request body is too large")
        sent = False

        async def replay():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)

    @staticmethod
    async def _reject(send, status: int, detail: str, retry: int = 0) -> None:
        body = json.dumps({"detail": detail}).encode()
        headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
        if retry:
            headers.append((b"retry-after", str(retry).encode()))
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": body})


# ---------------------------------------------------------------------- CSP
_INLINE_SCRIPT = re.compile(r"<script>(.*?)</script>", re.S)
# Public market data the browser reads directly (order book, price fallback).
_CONNECT = ("https://api.bybit.com", "wss://stream.bybit.com", "wss://stream.binance.com:9443",
            "wss://api.hyperliquid.xyz", "wss://api.hyperliquid-testnet.xyz")
BASE_CSP = "frame-ancestors 'none'; base-uri 'self'; object-src 'none'"


def page_csp(index_html: str) -> str:
    """Policy for the app shell: only our own scripts run, plus the inline theme
    script of index.html, allowed by hash so a rebuild never needs a manual update."""
    hashes = " ".join("'sha256-" + base64.b64encode(hashlib.sha256(s.encode()).digest()).decode() + "'"
                      for s in _INLINE_SCRIPT.findall(index_html))
    return "; ".join((
        "default-src 'self'",
        f"script-src 'self' {hashes}".strip(),
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
        "font-src 'self' https://fonts.gstatic.com",
        "img-src 'self' data: blob:",
        "media-src 'self'",
        "connect-src 'self' " + " ".join(_CONNECT),
        "form-action 'self'",
        BASE_CSP,
    ))
