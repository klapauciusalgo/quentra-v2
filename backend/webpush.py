"""Web Push without extra dependencies: message encryption (RFC 8291, aes128gcm)
and VAPID authentication (RFC 8292).

The push service (Google, Apple, Mozilla, Microsoft) relays the message but
cannot read it: only the browser that created the subscription holds the key.
Endpoints come from clients, so they are accepted only on the known push hosts;
otherwise a crafted subscription could make this server call internal addresses.
"""
from __future__ import annotations

import base64
import json
import os
import re
import struct
import time
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

DEFAULT_KEY_FILE = Path(__file__).resolve().parent / "runtime" / "secrets" / "vapid.key"
MAX_PLAINTEXT = 3500  # push services take 4096 bytes including overhead
RECORD_SIZE = 4096
TOKEN_TTL_S = 12 * 3600

PUSH_HOSTS = {"fcm.googleapis.com", "android.googleapis.com", "jmt17.google.com", "updates.push.services.mozilla.com"}
PUSH_HOST_SUFFIXES = (".push.apple.com", ".notify.windows.com", ".push.services.mozilla.com")
_ENDPOINT = re.compile(r"^[\x21-\x7e]{1,1024}$")


def b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def unb64url(text: str) -> bytes:
    if not re.fullmatch(r"[A-Za-z0-9_\-+/]*={0,2}", text or ""):
        raise ValueError("not base64url")
    text = text.rstrip("=").replace("+", "-").replace("/", "_")
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _public_bytes(key: ec.EllipticCurvePublicKey) -> bytes:
    return key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)


def check_endpoint(endpoint: str) -> str:
    """The endpoint if it belongs to a known push service, else ValueError."""
    if not _ENDPOINT.match(endpoint or ""):
        raise ValueError("Invalid push endpoint")
    try:
        parts = urlsplit(endpoint)
        port = parts.port
    except ValueError as exc:
        raise ValueError("Invalid push endpoint") from exc
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or port not in (None, 443) or "@" in parts.netloc or "\\" in endpoint:
        raise ValueError("Invalid push endpoint")
    if host not in PUSH_HOSTS and not host.endswith(PUSH_HOST_SUFFIXES):
        raise ValueError("This browser's push service is not supported")
    return endpoint


def check_keys(p256dh: str, auth: str) -> tuple[str, str]:
    """Normalised subscription keys, or ValueError."""
    try:
        point, secret = unb64url(p256dh), unb64url(auth)
        if len(point) != 65 or len(secret) != 16:
            raise ValueError
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), point)
    except ValueError as exc:
        raise ValueError("Invalid push subscription keys") from exc
    return b64url(point), b64url(secret)


def _hkdf(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(ikm)


def encrypt(plaintext: bytes, p256dh: str, auth: str, *, salt: Optional[bytes] = None,
            sender: Optional[ec.EllipticCurvePrivateKey] = None) -> bytes:
    """aes128gcm body for one subscription. `salt` and `sender` are fixed only in tests."""
    if len(plaintext) > MAX_PLAINTEXT:
        raise ValueError("Push message is too large")
    receiver_raw = unb64url(p256dh)
    receiver = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), receiver_raw)
    sender = sender or ec.generate_private_key(ec.SECP256R1())
    salt = salt or os.urandom(16)
    sender_raw = _public_bytes(sender.public_key())
    shared = sender.exchange(ec.ECDH(), receiver)
    ikm = _hkdf(unb64url(auth), shared, b"WebPush: info\x00" + receiver_raw + sender_raw, 32)
    key = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    sealed = AESGCM(key).encrypt(nonce, plaintext + b"\x02", None)
    return salt + struct.pack("!IB", RECORD_SIZE, len(sender_raw)) + sender_raw + sealed


class Vapid:
    """This server's push identity. The private key is created on first use (0600)
    in runtime/secrets, or read from QUENTRA_VAPID_PRIVATE_KEY (base64url, 32 bytes).
    Changing it invalidates every existing subscription."""

    def __init__(self, key_file: Path | str = DEFAULT_KEY_FILE):
        self._key_file = Path(key_file)
        self._key: Optional[ec.EllipticCurvePrivateKey] = None
        self._tokens: dict[tuple[str, str], tuple[str, float]] = {}

    def _private(self) -> ec.EllipticCurvePrivateKey:
        if self._key is None:
            text = os.environ.get("QUENTRA_VAPID_PRIVATE_KEY", "").strip()
            if not text and self._key_file.exists():
                text = self._key_file.read_text().strip()
            if not text:
                value = ec.generate_private_key(ec.SECP256R1()).private_numbers().private_value
                text = b64url(value.to_bytes(32, "big"))
                self._key_file.parent.mkdir(parents=True, exist_ok=True)
                os.chmod(self._key_file.parent, 0o700)
                fd = os.open(self._key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "w") as fh:
                    fh.write(text)
            self._key = ec.derive_private_key(int.from_bytes(unb64url(text), "big"), ec.SECP256R1())
        return self._key

    def public_key(self) -> str:
        """applicationServerKey for pushManager.subscribe()."""
        return b64url(_public_bytes(self._private().public_key()))

    def authorization(self, endpoint: str, contact: str, now: Optional[float] = None) -> str:
        now = time.time() if now is None else now
        parts = urlsplit(endpoint)
        audience = f"{parts.scheme}://{parts.netloc}"
        token, expires = self._tokens.get((audience, contact), ("", 0.0))
        if expires - now < 3600:
            expires = now + TOKEN_TTL_S
            token = self._sign({"aud": audience, "exp": int(expires), "sub": contact})
            if len(self._tokens) > 200:
                self._tokens.clear()
            self._tokens[(audience, contact)] = (token, expires)
        return f"vapid t={token}, k={self.public_key()}"

    def _sign(self, claims: dict) -> str:
        dump = lambda d: b64url(json.dumps(d, separators=(",", ":")).encode())
        unsigned = f"{dump({'typ': 'JWT', 'alg': 'ES256'})}.{dump(claims)}"
        r, s = decode_dss_signature(self._private().sign(unsigned.encode(), ec.ECDSA(hashes.SHA256())))
        return f"{unsigned}.{b64url(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"
