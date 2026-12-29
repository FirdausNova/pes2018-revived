"""SQLite persistence mixin for /api/web/v1 one-time login codes and Bearer sessions."""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
import time
from typing import Any

WEB_LOGIN_CODE_TTL = 60
WEB_SESSION_TTL = 3600

_WEB_AUTH_SCHEMA_DDL = """
CREATE TABLE IF NOT EXISTS web_login_codes (
    code_hash TEXT PRIMARY KEY,
    account_id INTEGER NOT NULL,
    pid INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    used INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_web_login_codes_account ON web_login_codes(account_id);
CREATE INDEX IF NOT EXISTS idx_web_login_codes_expires ON web_login_codes(expires_at);

CREATE TABLE IF NOT EXISTS web_sessions (
    token_hash TEXT PRIMARY KEY,
    account_id INTEGER NOT NULL,
    pid INTEGER NOT NULL,
    auth_method TEXT NOT NULL DEFAULT 'launcher_code',
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_web_sessions_account ON web_sessions(account_id);
CREATE INDEX IF NOT EXISTS idx_web_sessions_expires ON web_sessions(expires_at);
"""


def sha256_hex(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


class WebAuthStoreMixin:
    """Single-use SHA-256 hashed 60s login codes and 1-hour Bearer sessions (no cookies).

    Expects on `self`:
      - `self._conn`: sqlite3.Connection
    """

    _conn: sqlite3.Connection

    def _init_web_auth_schema(self) -> None:
        self._conn.executescript(_WEB_AUTH_SCHEMA_DDL)
        cols = {str(r["name"]) for r in self._conn.execute("PRAGMA table_info(web_sessions)").fetchall()}
        if "auth_method" not in cols:
            self._conn.execute(
                "ALTER TABLE web_sessions ADD COLUMN auth_method TEXT NOT NULL DEFAULT 'launcher_code'"
            )
        self._conn.commit()

    def create_web_login_code(
        self, account_id: int, pid: int, *, now: int | None = None
    ) -> tuple[str, int]:
        """Mint a 192-bit single-use 60s login code, invalidating prior unused codes for account_id."""
        ts = int(time.time()) if now is None else int(now)
        expires_at = ts + WEB_LOGIN_CODE_TTL
        code = secrets.token_urlsafe(24)
        code_hash = sha256_hex(code)
        with self._conn:
            self._conn.execute("DELETE FROM web_login_codes WHERE expires_at <= ?", (ts,))
            self._conn.execute("DELETE FROM web_login_codes WHERE account_id = ?", (int(account_id),))
            self._conn.execute(
                """
                INSERT INTO web_login_codes (code_hash, account_id, pid, created_at, expires_at, used)
                VALUES (?, ?, ?, ?, ?, 0)
                """,
                (code_hash, int(account_id), int(pid), ts, expires_at),
            )
        return code, expires_at

    def exchange_web_login_code(
        self, code: str, *, now: int | None = None
    ) -> dict[str, Any] | None:
        """Atomically consume a valid 60s code and mint a 1-hour Bearer session."""
        cleaned = str(code or "").strip()
        if not cleaned or len(cleaned) > 128:
            return None
        ts = int(time.time()) if now is None else int(now)
        code_hash = sha256_hex(cleaned)
        with self._conn:
            cur = self._conn.execute(
                """
                UPDATE web_login_codes
                   SET used = 1
                 WHERE code_hash = ? AND used = 0 AND expires_at > ?
                """,
                (code_hash, ts),
            )
            if cur.rowcount != 1:
                return None
            row = self._conn.execute(
                "SELECT account_id, pid FROM web_login_codes WHERE code_hash = ?",
                (code_hash,),
            ).fetchone()
            if row is None:
                return None
            account_id, pid = int(row["account_id"]), int(row["pid"])
            player_row = self._conn.execute(
                "SELECT pid, name, division, rating FROM players WHERE pid = ? AND account_id = ?",
                (pid, account_id),
            ).fetchone()
            if player_row is None:
                return None
            self._conn.execute("DELETE FROM web_sessions WHERE expires_at <= ?", (ts,))
            token = secrets.token_urlsafe(32)
            token_hash = sha256_hex(token)
            expires_at = ts + WEB_SESSION_TTL
            self._conn.execute(
                """
                INSERT INTO web_sessions (token_hash, account_id, pid, auth_method, created_at, expires_at)
                VALUES (?, ?, ?, 'launcher_code', ?, ?)
                """,
                (token_hash, account_id, pid, ts, expires_at),
            )
        return {
            "token": token,
            "expires_in": WEB_SESSION_TTL,
            "expires_at": expires_at,
            "player": {
                "pid": int(player_row["pid"]),
                "name": str(player_row["name"]),
                "division": int(player_row["division"]),
                "rating": int(player_row["rating"]),
            },
        }

    def create_web_session(
        self,
        account_id: int,
        pid: int,
        *,
        auth_method: str = "password",
        now: int | None = None,
    ) -> dict[str, Any] | None:
        """Mint a 1-hour Bearer session for a verified account + player."""
        ts = int(time.time()) if now is None else int(now)
        method = str(auth_method or "password").strip().lower()
        with self._conn:
            player_row = self._conn.execute(
                "SELECT pid, name, division, rating FROM players WHERE pid = ? AND account_id = ?",
                (int(pid), int(account_id)),
            ).fetchone()
            if player_row is None:
                return None
            self._conn.execute("DELETE FROM web_sessions WHERE expires_at <= ?", (ts,))
            token = secrets.token_urlsafe(32)
            token_hash = sha256_hex(token)
            expires_at = ts + WEB_SESSION_TTL
            self._conn.execute(
                """
                INSERT INTO web_sessions (token_hash, account_id, pid, auth_method, created_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (token_hash, int(account_id), int(pid), method, ts, expires_at),
            )
        return {
            "token": token,
            "expires_in": WEB_SESSION_TTL,
            "expires_at": expires_at,
            "player": {
                "pid": int(player_row["pid"]),
                "name": str(player_row["name"]),
                "division": int(player_row["division"]),
                "rating": int(player_row["rating"]),
            },
        }

    def resolve_web_session(
        self, token: str, *, now: int | None = None
    ) -> tuple[str, dict[str, Any] | None]:
        """Validate a Bearer token. Returns ('ok', session) | ('expired', None) | ('unauthorized', None)."""
        cleaned = str(token or "").strip()
        if not cleaned or len(cleaned) > 256:
            return "unauthorized", None
        ts = int(time.time()) if now is None else int(now)
        token_hash = sha256_hex(cleaned)
        row = self._conn.execute(
            "SELECT account_id, pid, auth_method, expires_at FROM web_sessions WHERE token_hash = ?",
            (token_hash,),
        ).fetchone()
        if row is None:
            return "unauthorized", None
        expires_at = int(row["expires_at"])
        if expires_at <= ts:
            with self._conn:
                self._conn.execute("DELETE FROM web_sessions WHERE expires_at <= ?", (ts,))
            return "expired", None
        return "ok", {
            "account_id": int(row["account_id"]),
            "pid": int(row["pid"]),
            "auth_method": str(row["auth_method"] or "launcher_code"),
            "expires_at": expires_at,
        }

    def revoke_web_session(self, token: str) -> bool:
        """Immediately revoke a single Bearer session token."""
        cleaned = str(token or "").strip()
        if not cleaned or len(cleaned) > 256:
            return False
        token_hash = sha256_hex(cleaned)
        with self._conn:
            cur = self._conn.execute("DELETE FROM web_sessions WHERE token_hash = ?", (token_hash,))
            return cur.rowcount > 0
