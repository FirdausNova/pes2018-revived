"""SQLite persistence mixin for account passwords, admin roles, and admin web sessions."""

from __future__ import annotations

import secrets
import sqlite3
import time
from typing import Any

from ..models import AccountRecord, PlayerRecord
from ..password_auth import VALID_ACCOUNT_ROLES
from .web_auth_store import sha256_hex

ADMIN_SESSION_TTL = 8 * 3600

_ADMIN_AUTH_SCHEMA_DDL = """
CREATE TABLE IF NOT EXISTS admin_sessions (
    token_hash TEXT PRIMARY KEY,
    account_id INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_admin_sessions_account ON admin_sessions(account_id);
CREATE INDEX IF NOT EXISTS idx_admin_sessions_expires ON admin_sessions(expires_at);
"""


class AccountAuthStoreMixin:
    """Account password hashes, admin role management, and server-side admin sessions.

    Expects on `self`:
      - `self._conn`: sqlite3.Connection
      - `self._row_to_account(row)`
      - `self._row_to_player(row)`
    """

    _conn: sqlite3.Connection

    def _init_admin_auth_schema(self) -> None:
        self._conn.executescript(_ADMIN_AUTH_SCHEMA_DDL)
        self._conn.commit()

    def _revoke_account_sessions_in_tx(
        self, account_id: int, *, keep_web_token_hash: str | None = None
    ) -> None:
        acc_id = int(account_id)
        tables = {
            str(r["name"])
            for r in self._conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' "
                "AND name IN ('web_login_codes', 'web_sessions', 'admin_sessions')"
            ).fetchall()
        }
        if "web_login_codes" in tables:
            self._conn.execute("DELETE FROM web_login_codes WHERE account_id = ?", (acc_id,))
        if "admin_sessions" in tables:
            self._conn.execute("DELETE FROM admin_sessions WHERE account_id = ?", (acc_id,))
        if "web_sessions" in tables:
            if keep_web_token_hash:
                self._conn.execute(
                    "DELETE FROM web_sessions WHERE account_id = ? AND token_hash != ?",
                    (acc_id, keep_web_token_hash),
                )
            else:
                self._conn.execute("DELETE FROM web_sessions WHERE account_id = ?", (acc_id,))

    def find_account_player_by_name_ci(self, raw_name: str) -> tuple[AccountRecord, PlayerRecord] | None:
        """Resolve a single unambiguous non-orphan (account, player) by case-insensitive player name."""
        cleaned = str(raw_name or "").strip(" ")
        if not cleaned:
            return None
        target = cleaned.casefold()
        rows = self._conn.execute(
            """
            SELECT p.pid, p.name, p.account_id
              FROM players p
              JOIN accounts a ON a.id = p.account_id
             WHERE a.username NOT LIKE 'steam_%'
            """
        ).fetchall()
        matches = [r for r in rows if str(r["name"]).casefold() == target]
        if len(matches) != 1:
            return None
        acc = self.get_account_by_id(int(matches[0]["account_id"]))  # type: ignore[attr-defined]
        player = self.get_player_by_pid(int(matches[0]["pid"]))  # type: ignore[attr-defined]
        if acc is None or player is None:
            return None
        return acc, player

    def get_account_password_hash(self, account_id: int) -> str:
        row = self._conn.execute(
            "SELECT password_hash FROM accounts WHERE id = ?",
            (int(account_id),),
        ).fetchone()
        return str(row["password_hash"] or "") if row is not None else ""

    def set_account_password_hash(
        self,
        account_id: int,
        new_hash: str,
        *,
        keep_web_token: str | None = None,
        now: int | None = None,
    ) -> bool:
        """Persist scrypt hash and revoke other (first setup) or all (change) sessions atomically."""
        ts = int(time.time()) if now is None else int(now)
        keep_hash = sha256_hex(keep_web_token.strip()) if keep_web_token else None
        with self._conn:
            cur = self._conn.execute(
                "UPDATE accounts SET password_hash = ?, password_updated_at = ? WHERE id = ?",
                (str(new_hash), ts, int(account_id)),
            )
            if cur.rowcount != 1:
                return False
            self._revoke_account_sessions_in_tx(int(account_id), keep_web_token_hash=keep_hash)
        return True

    def admin_reset_account_password(self, account_id: int) -> tuple[bool, str]:
        """Clear an account's password hash and revoke ALL active sessions."""
        acc_id = int(account_id)
        with self._conn:
            row = self._conn.execute(
                "SELECT id, username, password_hash FROM accounts WHERE id = ?",
                (acc_id,),
            ).fetchone()
            if row is None:
                return False, f"Account #{acc_id} not found"
            self._conn.execute(
                "UPDATE accounts SET password_hash = '', password_updated_at = 0 WHERE id = ?",
                (acc_id,),
            )
            self._revoke_account_sessions_in_tx(acc_id, keep_web_token_hash=None)
        return True, f"Reset password and revoked all sessions for account #{acc_id} ({row['username']})"

    def admin_set_account_role(self, account_id: int, role: str) -> tuple[bool, str]:
        """Assign 'player' or 'admin' role from /admin; revokes admin_sessions when demoted."""
        acc_id = int(account_id)
        clean_role = str(role or "").strip().lower()
        if clean_role not in VALID_ACCOUNT_ROLES:
            return False, "Role must be 'player' or 'admin'"
        with self._conn:
            row = self._conn.execute(
                "SELECT id, username, role FROM accounts WHERE id = ?",
                (acc_id,),
            ).fetchone()
            if row is None:
                return False, f"Account #{acc_id} not found"
            self._conn.execute(
                "UPDATE accounts SET role = ? WHERE id = ?",
                (clean_role, acc_id),
            )
            if clean_role != "admin":
                self._conn.execute("DELETE FROM admin_sessions WHERE account_id = ?", (acc_id,))
        return True, f"Updated role for account #{acc_id} ({row['username']}) to {clean_role}"

    def has_any_passworded_admin(self) -> bool:
        row = self._conn.execute(
            """
            SELECT 1 FROM accounts
             WHERE role = 'admin'
               AND COALESCE(password_hash, '') != ''
               AND username NOT LIKE 'steam_%'
             LIMIT 1
            """
        ).fetchone()
        return row is not None

    def create_admin_session(self, account_id: int, *, now: int | None = None) -> tuple[str, int]:
        ts = int(time.time()) if now is None else int(now)
        expires_at = ts + ADMIN_SESSION_TTL
        token = secrets.token_urlsafe(32)
        token_hash = sha256_hex(token)
        with self._conn:
            self._conn.execute("DELETE FROM admin_sessions WHERE expires_at <= ?", (ts,))
            self._conn.execute(
                """
                INSERT INTO admin_sessions (token_hash, account_id, created_at, expires_at)
                VALUES (?, ?, ?, ?)
                """,
                (token_hash, int(account_id), ts, expires_at),
            )
        return token, expires_at

    def resolve_admin_session(
        self, token: str, *, now: int | None = None
    ) -> dict[str, Any] | None:
        cleaned = str(token or "").strip()
        if not cleaned or len(cleaned) > 256:
            return None
        ts = int(time.time()) if now is None else int(now)
        token_hash = sha256_hex(cleaned)
        row = self._conn.execute(
            """
            SELECT s.account_id, s.expires_at, a.role, a.password_hash
              FROM admin_sessions s
              JOIN accounts a ON a.id = s.account_id
             WHERE s.token_hash = ?
            """,
            (token_hash,),
        ).fetchone()
        if row is None:
            return None
        if int(row["expires_at"]) <= ts:
            with self._conn:
                self._conn.execute("DELETE FROM admin_sessions WHERE expires_at <= ?", (ts,))
            return None
        if str(row["role"] or "player") != "admin" or not str(row["password_hash"] or ""):
            with self._conn:
                self._conn.execute("DELETE FROM admin_sessions WHERE token_hash = ?", (token_hash,))
            return None
        return {"account_id": int(row["account_id"]), "expires_at": int(row["expires_at"]), "role": "admin"}

    def revoke_admin_session(self, token: str) -> bool:
        cleaned = str(token or "").strip()
        if not cleaned or len(cleaned) > 256:
            return False
        token_hash = sha256_hex(cleaned)
        with self._conn:
            cur = self._conn.execute("DELETE FROM admin_sessions WHERE token_hash = ?", (token_hash,))
            return cur.rowcount > 0
