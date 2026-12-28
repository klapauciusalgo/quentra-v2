"""Local SQLite store for wallet sessions and agent wallets.

* Session tokens are random 256-bit values; only their SHA-256 is stored.
* Sign-in nonces are single-use and expire.
* Email sign-in codes are single-use, expire, and are stored only as a hash salted
  with a secret that stays in the browser that asked for the code.
* Agent private keys are encrypted with Fernet (AES-128-CBC + HMAC-SHA256).
  The master key lives outside the database: ``QUENTRA_AGENT_MASTER_KEY`` or
  ``runtime/secrets/agent_master.key`` (created with mode 0600 on first use).
  A copy of the database alone cannot sign anything.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import sqlite3
import threading
import time
from pathlib import Path
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken

BACKEND_DIR = Path(__file__).resolve().parent
DEFAULT_DB = BACKEND_DIR / "runtime" / "wallet.db"
DEFAULT_KEY_FILE = BACKEND_DIR / "runtime" / "secrets" / "agent_master.key"
SESSION_TTL_S = 7 * 24 * 3600
LINKED_TTL_S = 90 * 24 * 3600   # view-only phone sessions
WIDGET_TTL_S = 90 * 24 * 3600   # home-screen widgets; renewed while the widget is in use
# Browser sessions. A 'widget' token is not one: it opens only the widget's own endpoint.
BROWSER_SCOPES = ("full", "linked", "email")
EMAIL_TTL_S = 30 * 24 * 3600    # view-only sessions opened with an email code
EMAIL_CODE_TTL_S = 10 * 60
EMAIL_CODE_TRIES = 5
# Owner id of an email account that has no wallet; stands where wallets have their address.
ACCOUNT_PREFIX = "acct_"
LINK_CODE_TTL_S = 10 * 60
LINK_ALPHABET = "23456789ABCDEFGHJKMNPQRSTVWXYZ"  # no 0/O, 1/I/L, U
MAX_SESSIONS_PER_WALLET = 10
PLANS = {"regular", "pro"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS sign_in_nonces (
    nonce TEXT PRIMARY KEY,
    address TEXT NOT NULL,
    message TEXT NOT NULL,
    expires_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    address TEXT NOT NULL,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS link_codes (
    address TEXT PRIMARY KEY,
    code_hash TEXT NOT NULL UNIQUE,
    expires_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS wallet_plans (
    address TEXT PRIMARY KEY,
    plan TEXT NOT NULL,
    note TEXT,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS agents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    address TEXT NOT NULL,
    network TEXT NOT NULL,
    agent_address TEXT NOT NULL,
    agent_key_enc TEXT,
    status TEXT NOT NULL CHECK (status IN ('pending', 'active', 'replaced', 'revoked')),
    nonce INTEGER NOT NULL,
    signature_chain_id INTEGER NOT NULL,
    created_at REAL NOT NULL,
    approved_at REAL,
    ended_at REAL
);
CREATE INDEX IF NOT EXISTS agents_owner ON agents (address, network, status);
CREATE TABLE IF NOT EXISTS wallet_networks (
    address TEXT PRIMARY KEY,
    network TEXT NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS email_accounts (
    id TEXT PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    wallet TEXT UNIQUE,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS email_codes (
    challenge_hash TEXT PRIMARY KEY,
    email TEXT NOT NULL,
    code_hash TEXT NOT NULL,
    client TEXT NOT NULL,
    tries_left INTEGER NOT NULL,
    sent_at REAL NOT NULL,
    failed INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS email_codes_sent ON email_codes (sent_at);
"""


def is_account(owner: Optional[str]) -> bool:
    """An email account without a wallet (as opposed to a wallet address)."""
    return bool(owner) and owner.startswith(ACCOUNT_PREFIX)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class WalletStore:
    def __init__(self, db_path: Path | str = DEFAULT_DB, key_file: Path | str = DEFAULT_KEY_FILE,
                 master_key: Optional[str] = None):
        self._db_path = Path(db_path)
        self._key_file = Path(key_file)
        self._master_key = master_key or os.environ.get("QUENTRA_AGENT_MASTER_KEY")
        self._fernet: Optional[Fernet] = None
        self._lock = threading.Lock()
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            c.executescript(SCHEMA)
            # 'full': signed with the wallet. 'linked': a phone paired with a code, view-only.
            # 'email': signed in with an emailed code, view-only.
            if "scope" not in {r["name"] for r in c.execute("PRAGMA table_info(sessions)")}:
                c.execute("ALTER TABLE sessions ADD COLUMN scope TEXT NOT NULL DEFAULT 'full'")
        try:
            os.chmod(self._db_path, 0o600)
        except OSError:
            pass

    @property
    def path(self) -> Path:
        return self._db_path

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    # ---------------------------------------------------------- encryption
    def _cipher(self) -> Fernet:
        if self._fernet is None:
            key = self._master_key
            if not key:
                if self._key_file.exists():
                    key = self._key_file.read_text().strip()
                else:
                    key = Fernet.generate_key().decode()
                    self._key_file.parent.mkdir(parents=True, exist_ok=True)
                    os.chmod(self._key_file.parent, 0o700)
                    fd = os.open(self._key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    with os.fdopen(fd, "w") as fh:
                        fh.write(key)
            self._fernet = Fernet(key.encode() if isinstance(key, str) else key)
        return self._fernet

    def encrypt(self, secret: str) -> str:
        return self._cipher().encrypt(secret.encode()).decode()

    def decrypt(self, token: str) -> str:
        try:
            return self._cipher().decrypt(token.encode()).decode()
        except InvalidToken as exc:
            raise RuntimeError("Agent key cannot be decrypted with the configured master key") from exc

    # -------------------------------------------------------------- sign-in
    def put_nonce(self, nonce: str, address: str, message: str, expires_at: float) -> None:
        with self._lock, self._conn() as c:
            c.execute("DELETE FROM sign_in_nonces WHERE expires_at < ?", (time.time(),))
            c.execute("INSERT INTO sign_in_nonces VALUES (?, ?, ?, ?)", (nonce, address, message, expires_at))

    def take_nonce(self, nonce: str, address: str) -> Optional[str]:
        """Consume a nonce (single use). Returns its message if valid for `address`."""
        with self._lock, self._conn() as c:
            row = c.execute("SELECT * FROM sign_in_nonces WHERE nonce = ?", (nonce,)).fetchone()
            c.execute("DELETE FROM sign_in_nonces WHERE nonce = ?", (nonce,))
        if not row or row["address"] != address or row["expires_at"] < time.time():
            return None
        return row["message"]

    # ------------------------------------------------------------- sessions
    def create_session(self, address: str, ttl_s: int = SESSION_TTL_S, scope: str = "full") -> str:
        token = secrets.token_urlsafe(32)
        now = time.time()
        with self._lock, self._conn() as c:
            c.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
            c.execute("INSERT INTO sessions (token_hash, address, created_at, expires_at, scope) VALUES (?, ?, ?, ?, ?)",
                      (_hash(token), address, now, now + ttl_s, scope))
            # Cap concurrent sessions per wallet and kind: the oldest ones are signed out.
            # Counted per kind so that computer sign-ins never push out a phone or a widget.
            c.execute("""DELETE FROM sessions WHERE address = ? AND scope = ? AND token_hash NOT IN (
                           SELECT token_hash FROM sessions WHERE address = ? AND scope = ? ORDER BY created_at DESC LIMIT ?)""",
                      (address, scope, address, scope, MAX_SESSIONS_PER_WALLET))
        return token

    def session(self, token: Optional[str], scopes: tuple = BROWSER_SCOPES) -> Optional[dict]:
        """{address, scope, expires_at, token_hash} of a valid session of these kinds, else None."""
        if not token:
            return None
        with self._conn() as c:
            row = c.execute("SELECT * FROM sessions WHERE token_hash = ?", (_hash(token),)).fetchone()
        if not row or row["expires_at"] < time.time() or row["scope"] not in scopes:
            return None
        return dict(row)

    # -------------------------------------------------------------- widgets
    def widget_session(self, token: Optional[str]) -> Optional[dict]:
        """Session of a home-screen widget; one in use never expires (renewed at most daily)."""
        row = self.session(token, ("widget",))
        if row and row["expires_at"] < time.time() + WIDGET_TTL_S - 24 * 3600:
            with self._lock, self._conn() as c:
                c.execute("UPDATE sessions SET expires_at = ? WHERE token_hash = ?", (time.time() + WIDGET_TTL_S, row["token_hash"]))
        return row

    def widgets(self, address: str) -> list[dict]:
        with self._conn() as c:
            rows = c.execute("SELECT token_hash, created_at FROM sessions WHERE address = ? AND scope = 'widget' AND expires_at >= ? "
                             "ORDER BY created_at DESC", (address, time.time())).fetchall()
        return [{"id": r["token_hash"][:16], "created_at": r["created_at"]} for r in rows]

    def delete_widget(self, address: str, widget_id: str) -> bool:
        with self._lock, self._conn() as c:
            return c.execute("DELETE FROM sessions WHERE address = ? AND scope = 'widget' AND substr(token_hash, 1, 16) = ?",
                             (address, widget_id)).rowcount > 0

    def session_address(self, token: Optional[str]) -> Optional[str]:
        row = self.session(token)
        return row["address"] if row else None

    # ---------------------------------------------------------- phone links
    def create_link_code(self, address: str) -> str:
        """Single-use pairing code. A new code replaces the wallet's previous one."""
        code = "".join(secrets.choice(LINK_ALPHABET) for _ in range(8))
        now = time.time()
        with self._lock, self._conn() as c:
            c.execute("DELETE FROM link_codes WHERE expires_at < ?", (now,))
            c.execute("INSERT INTO link_codes VALUES (?, ?, ?) ON CONFLICT(address) DO UPDATE SET code_hash = excluded.code_hash, "
                      "expires_at = excluded.expires_at", (address, _hash(code), now + LINK_CODE_TTL_S))
        return code

    def take_link_code(self, code: str) -> Optional[str]:
        """Consume a code; returns the wallet it belongs to."""
        with self._lock, self._conn() as c:
            row = c.execute("SELECT address, expires_at FROM link_codes WHERE code_hash = ?", (_hash(code),)).fetchone()
            c.execute("DELETE FROM link_codes WHERE code_hash = ?", (_hash(code),))
        return row["address"] if row and row["expires_at"] >= time.time() else None

    def link_pending(self, address: str) -> bool:
        with self._conn() as c:
            return c.execute("SELECT 1 FROM link_codes WHERE address = ? AND expires_at >= ?",
                             (address, time.time())).fetchone() is not None

    # ------------------------------------------------------- email sign-in
    def email_codes_sent(self, email: str, client: str, now: float) -> dict:
        """How many codes went out lately. Failed sends count too, except for `last`."""
        with self._conn() as c:
            row = c.execute(
                "SELECT COUNT(*) AS all_day, COALESCE(SUM(email = :e), 0) AS day, "
                "COALESCE(SUM(email = :e AND sent_at > :h), 0) AS hour, "
                "COALESCE(SUM(client = :c AND sent_at > :h), 0) AS client_hour, "
                "MAX(CASE WHEN email = :e AND NOT failed THEN sent_at END) AS last "
                "FROM email_codes WHERE sent_at > :d",
                {"e": email, "c": client, "h": now - 3600, "d": now - 24 * 3600}).fetchone()
        return dict(row)

    def put_email_code(self, challenge: str, email: str, code: str, client: str, now: float) -> None:
        with self._lock, self._conn() as c:
            c.execute("DELETE FROM email_codes WHERE sent_at < ?", (now - 24 * 3600,))
            c.execute("INSERT INTO email_codes VALUES (?, ?, ?, ?, ?, ?, 0)",
                      (_hash(challenge), email, _hash(f"{challenge}:{code}"), client, EMAIL_CODE_TRIES, now))

    def fail_email_code(self, challenge: str) -> None:
        """The email did not go out: the code is void but still counts towards the limits."""
        with self._lock, self._conn() as c:
            c.execute("UPDATE email_codes SET failed = 1, tries_left = 0 WHERE challenge_hash = ?", (_hash(challenge),))

    def take_email_code(self, challenge: str, code: str) -> tuple[Optional[str], int]:
        """(email, 0) when right, and the code is spent; else (None, tries left)."""
        key = _hash(challenge)
        with self._lock, self._conn() as c:
            row = c.execute("SELECT * FROM email_codes WHERE challenge_hash = ?", (key,)).fetchone()
            if not row or row["tries_left"] <= 0 or row["sent_at"] + EMAIL_CODE_TTL_S < time.time():
                return None, 0
            right = hmac.compare_digest(row["code_hash"], _hash(f"{challenge}:{code}"))
            left = 0 if right else row["tries_left"] - 1
            c.execute("UPDATE email_codes SET tries_left = ? WHERE challenge_hash = ?", (left, key))
            if right:  # older codes for this address are void as well
                c.execute("UPDATE email_codes SET tries_left = 0 WHERE email = ?", (row["email"],))
        return (row["email"], 0) if right else (None, left)

    def email_account(self, email: str, create: bool = False) -> Optional[dict]:
        with self._lock, self._conn() as c:
            if create:
                c.execute("INSERT INTO email_accounts VALUES (?, ?, NULL, ?) ON CONFLICT(email) DO NOTHING",
                          (ACCOUNT_PREFIX + secrets.token_hex(12), email, time.time()))
            row = c.execute("SELECT * FROM email_accounts WHERE email = ?", (email,)).fetchone()
        return dict(row) if row else None

    def account_of(self, owner: str) -> Optional[dict]:
        """The email account behind an account id or a wallet."""
        with self._conn() as c:
            row = c.execute(f"SELECT * FROM email_accounts WHERE {'id' if is_account(owner) else 'wallet'} = ?", (owner,)).fetchone()
        return dict(row) if row else None

    def link_email(self, account_id: str, wallet: str) -> list[str]:
        """Connect an account to a wallet; a Pro plan moves along. Every email session of the
        account ends. Returns their token hashes; ValueError when either side is taken."""
        with self._lock, self._conn() as c:
            taken = c.execute("SELECT 1 FROM email_accounts WHERE wallet = ? AND id != ?", (wallet, account_id)).fetchone()
            if taken or not c.execute("UPDATE email_accounts SET wallet = ? WHERE id = ? AND (wallet IS NULL OR wallet = ?)",
                                      (wallet, account_id, wallet)).rowcount:
                raise ValueError("already linked")
            c.execute("INSERT INTO wallet_plans SELECT ?, plan, note, updated_at FROM wallet_plans WHERE address = ? "
                      "ON CONFLICT(address) DO NOTHING", (wallet, account_id))
            c.execute("DELETE FROM wallet_plans WHERE address = ?", (account_id,))
            ended = [r["token_hash"] for r in c.execute("SELECT token_hash FROM sessions WHERE address = ?", (account_id,))]
            c.execute("DELETE FROM sessions WHERE address = ?", (account_id,))
        return ended

    def unlink_email(self, wallet: str) -> list[str]:
        """Disconnect the email from a wallet; returns the token hashes of the sessions it had open."""
        with self._lock, self._conn() as c:
            c.execute("UPDATE email_accounts SET wallet = NULL WHERE wallet = ?", (wallet,))
            ended = [r["token_hash"] for r in c.execute("SELECT token_hash FROM sessions WHERE address = ? AND scope = 'email'", (wallet,))]
            c.execute("DELETE FROM sessions WHERE address = ? AND scope = 'email'", (wallet,))
        return ended

    # ---------------------------------------------------------------- plans
    def plan(self, address: str) -> str:
        """'pro' or 'regular'. Every wallet is regular until an admin sets it."""
        with self._conn() as c:
            row = c.execute("SELECT plan FROM wallet_plans WHERE address = ?", (address.lower(),)).fetchone()
        return row["plan"] if row and row["plan"] in PLANS else "regular"

    def set_plan(self, address: str, plan: str, note: Optional[str] = None) -> None:
        if plan not in PLANS:
            raise ValueError(f"plan must be one of {sorted(PLANS)}")
        with self._lock, self._conn() as c:
            if plan == "regular":
                c.execute("DELETE FROM wallet_plans WHERE address = ?", (address.lower(),))
            else:
                c.execute("INSERT INTO wallet_plans VALUES (?, ?, ?, ?) ON CONFLICT(address) DO UPDATE SET "
                          "plan = excluded.plan, note = excluded.note, updated_at = excluded.updated_at",
                          (address.lower(), plan, note, time.time()))

    # ------------------------------------------------------------- network
    def network_pref(self, address: str) -> Optional[str]:
        """Hyperliquid network this wallet chose ('testnet' / 'mainnet'), or None if it never chose."""
        with self._conn() as c:
            row = c.execute("SELECT network FROM wallet_networks WHERE address = ?", (address.lower(),)).fetchone()
        return row["network"] if row else None

    def set_network_pref(self, address: str, network: str) -> None:
        with self._lock, self._conn() as c:
            c.execute("INSERT INTO wallet_networks VALUES (?, ?, ?) ON CONFLICT(address) DO UPDATE SET "
                      "network = excluded.network, updated_at = excluded.updated_at", (address.lower(), network, time.time()))

    def plans(self) -> list[dict]:
        with self._conn() as c:
            return [dict(r) for r in c.execute("SELECT address, plan, note, updated_at FROM wallet_plans ORDER BY updated_at DESC")]

    def delete_sessions_for(self, address: str) -> int:
        """Sign a wallet out everywhere. Returns the number of sessions removed."""
        with self._lock, self._conn() as c:
            c.execute("DELETE FROM link_codes WHERE address = ?", (address,))
            return c.execute("DELETE FROM sessions WHERE address = ?", (address,)).rowcount

    def delete_session(self, token: Optional[str]) -> None:
        if token:
            with self._lock, self._conn() as c:
                c.execute("DELETE FROM sessions WHERE token_hash = ?", (_hash(token),))

    # --------------------------------------------------------------- agents
    def create_pending_agent(self, address: str, network: str, agent_address: str, private_key: str,
                             nonce: int, signature_chain_id: int) -> int:
        """Store a freshly generated agent; any older pending one for this wallet is discarded."""
        now = time.time()
        with self._lock, self._conn() as c:
            c.execute("UPDATE agents SET status = 'revoked', agent_key_enc = NULL, ended_at = ? "
                      "WHERE address = ? AND network = ? AND status = 'pending'", (now, address, network))
            cur = c.execute(
                "INSERT INTO agents (address, network, agent_address, agent_key_enc, status, nonce, signature_chain_id, created_at) "
                "VALUES (?, ?, ?, ?, 'pending', ?, ?, ?)",
                (address, network, agent_address, self.encrypt(private_key), int(nonce), int(signature_chain_id), now),
            )
            return int(cur.lastrowid)

    def pending_agent(self, address: str, network: str) -> Optional[dict]:
        with self._conn() as c:
            row = c.execute("SELECT * FROM agents WHERE address = ? AND network = ? AND status = 'pending' "
                            "ORDER BY id DESC LIMIT 1", (address, network)).fetchone()
        return dict(row) if row else None

    def activate_agent(self, agent_id: int) -> None:
        """Mark an approved agent active. Approving a new agent under the same
        name replaces the old one on Hyperliquid, so its key is wiped here too."""
        now = time.time()
        with self._lock, self._conn() as c:
            row = c.execute("SELECT address, network FROM agents WHERE id = ?", (agent_id,)).fetchone()
            if not row:
                raise KeyError(agent_id)
            c.execute("UPDATE agents SET status = 'replaced', agent_key_enc = NULL, ended_at = ? "
                      "WHERE address = ? AND network = ? AND status = 'active'", (now, row["address"], row["network"]))
            c.execute("UPDATE agents SET status = 'active', approved_at = ? WHERE id = ?", (now, agent_id))

    def active_agent(self, address: str, network: str) -> Optional[dict]:
        with self._conn() as c:
            row = c.execute("SELECT * FROM agents WHERE address = ? AND network = ? AND status = 'active' "
                            "ORDER BY id DESC LIMIT 1", (address, network)).fetchone()
        return dict(row) if row else None

    def agent_private_key(self, agent: dict) -> str:
        if not agent.get("agent_key_enc"):
            raise RuntimeError("Agent key is no longer stored")
        return self.decrypt(agent["agent_key_enc"])

    def revoke_agents(self, address: str, network: str) -> int:
        """Forget every pending/active agent key for this wallet. Returns rows changed."""
        with self._lock, self._conn() as c:
            cur = c.execute("UPDATE agents SET status = 'revoked', agent_key_enc = NULL, ended_at = ? "
                            "WHERE address = ? AND network = ? AND status IN ('pending', 'active')",
                            (time.time(), address, network))
            return cur.rowcount
