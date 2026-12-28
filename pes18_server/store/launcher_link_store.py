"""SQLite persistence mixin for separate launcher player ID links and link confirmation challenges."""

from __future__ import annotations

import logging
import secrets
import sqlite3
import time

from ..models import AccountRecord
from ..steam_id import parse_decimal_steam_id64
from .web_auth_store import sha256_hex

log = logging.getLogger("pes18.launcher_link")

WEB_LINK_CHALLENGE_TTL = 120

_LAUNCHER_LINK_SCHEMA_DDL = """
CREATE TABLE IF NOT EXISTS launcher_links (
    launcher_id TEXT PRIMARY KEY,
    account_id INTEGER UNIQUE NOT NULL,
    linked_at INTEGER NOT NULL,
    linked_ip TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (account_id) REFERENCES accounts(id)
);

CREATE TABLE IF NOT EXISTS web_link_challenges (
    token_hash TEXT PRIMARY KEY,
    launcher_id TEXT NOT NULL,
    account_id INTEGER NOT NULL,
    pid INTEGER NOT NULL,
    client_ip TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    used INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_web_link_challenges_account ON web_link_challenges(account_id);
CREATE INDEX IF NOT EXISTS idx_web_link_challenges_expires ON web_link_challenges(expires_at);
"""


class LauncherLinkStoreMixin:
    """Separate launcher player ID mapping (`launcher_links`) and 120s single-use confirm challenges.

    Keeps launcher-supplied player IDs strictly separate from `accounts.steam_id`
    (which comes from the game client's CMD_LOGIN).

    Expects on `self`:
      - `self._conn`: sqlite3.Connection
      - `self._row_to_account(row)`
      - `self._revoke_web_auth_for_account_in_tx(account_id)`
    """

    _conn: sqlite3.Connection

    def _init_launcher_link_schema(self) -> None:
        self._conn.executescript(_LAUNCHER_LINK_SCHEMA_DDL)
        self._conn.commit()

    def get_account_by_launcher_id(self, player_id: str) -> AccountRecord | None:
        """Resolve a single non-orphan account linked to `player_id` via `launcher_links`."""
        lid = parse_decimal_steam_id64(player_id)
        if not lid:
            return None
        row = self._conn.execute(
            """
            SELECT a.*
              FROM launcher_links ll
              JOIN accounts a ON a.id = ll.account_id
             WHERE ll.launcher_id = ? AND a.username NOT LIKE 'steam_%'
             LIMIT 1
            """,
            (lid,),
        ).fetchone()
        return self._row_to_account(row) if row is not None else None  # type: ignore[attr-defined]

    def get_launcher_id_for_account(self, account_id: int) -> str:
        """Return the linked launcher player ID for `account_id`, or ''."""
        aid = int(account_id or 0)
        if aid <= 0:
            return ""
        row = self._conn.execute(
            "SELECT launcher_id FROM launcher_links WHERE account_id = ? LIMIT 1",
            (aid,),
        ).fetchone()
        return str(row["launcher_id"] or "") if row is not None else ""

    def _check_launcher_link_state_in_tx(self, lid: str, aid: int) -> tuple[str, str]:
        acc_row = self._conn.execute(
            "SELECT id, username FROM accounts WHERE id = ?",
            (aid,),
        ).fetchone()
        if acc_row is None or str(acc_row["username"] or "").startswith("steam_"):
            return "invalid_account", "Game account is not eligible for linking."

        existing_by_id = self._conn.execute(
            "SELECT account_id FROM launcher_links WHERE launcher_id = ? LIMIT 1",
            (lid,),
        ).fetchone()
        if existing_by_id is not None:
            if int(existing_by_id["account_id"]) == aid:
                return "already_linked", ""
            return "link_conflict", "Player ID is already linked to another account."

        game_holder = self._conn.execute(
            """
            SELECT id FROM accounts
             WHERE steam_id = ? AND username NOT LIKE 'steam_%' AND id != ?
             LIMIT 1
            """,
            (lid, aid),
        ).fetchone()
        if game_holder is not None:
            return "link_conflict", "Player ID is already linked to another account."

        existing_for_acc = self._conn.execute(
            "SELECT launcher_id FROM launcher_links WHERE account_id = ? LIMIT 1",
            (aid,),
        ).fetchone()
        if existing_for_acc is not None and str(existing_for_acc["launcher_id"] or "") != lid:
            return "account_already_linked", "This game account is already linked to another player ID."

        return "ok", ""

    def check_launcher_link_eligibility(self, player_id: str, account_id: int) -> tuple[str, str]:
        """Check whether `player_id` can be linked to `account_id` without taking over any existing link."""
        lid = parse_decimal_steam_id64(player_id)
        aid = int(account_id or 0)
        if not lid or aid <= 0:
            return "invalid", "Invalid player ID or account."
        return self._check_launcher_link_state_in_tx(lid, aid)

    def create_launcher_link_challenge(
        self,
        player_id: str,
        account_id: int,
        pid: int,
        client_ip: str,
        *,
        now: int | None = None,
    ) -> tuple[str, int]:
        """Mint a single-use SHA-256 hashed 120s confirmation token bound to (player_id, account_id, client_ip)."""
        ts = int(time.time()) if now is None else int(now)
        expires_at = ts + WEB_LINK_CHALLENGE_TTL
        token = secrets.token_urlsafe(24)
        token_hash = sha256_hex(token)
        lid = parse_decimal_steam_id64(player_id)
        aid = int(account_id)
        with self._conn:
            self._conn.execute("DELETE FROM web_link_challenges WHERE expires_at <= ?", (ts,))
            self._conn.execute(
                "DELETE FROM web_link_challenges WHERE account_id = ? AND launcher_id = ?",
                (aid, lid),
            )
            self._conn.execute(
                """
                INSERT INTO web_link_challenges (
                    token_hash, launcher_id, account_id, pid, client_ip, created_at, expires_at, used
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 0)
                """,
                (token_hash, lid, aid, int(pid), str(client_ip or ""), ts, expires_at),
            )
        return token, expires_at

    def confirm_launcher_link(
        self,
        confirm_token: str,
        player_id: str,
        account_id: int,
        client_ip: str,
        *,
        now: int | None = None,
    ) -> tuple[bool, str, str]:
        """Atomically consume a valid confirm token and persist `launcher_links`."""
        raw = str(confirm_token or "").strip()
        lid = parse_decimal_steam_id64(player_id)
        aid = int(account_id or 0)
        ip = str(client_ip or "").strip()
        if not raw or len(raw) > 128 or not lid or aid <= 0 or not ip:
            return False, "INVALID_CONFIRM_TOKEN", "Confirmation token is invalid or expired."

        ts = int(time.time()) if now is None else int(now)
        token_hash = sha256_hex(raw)
        with self._conn:
            self._conn.execute("DELETE FROM web_link_challenges WHERE expires_at <= ?", (ts,))
            row = self._conn.execute(
                """
                SELECT launcher_id, account_id, client_ip, expires_at, used
                  FROM web_link_challenges
                 WHERE token_hash = ?
                """,
                (token_hash,),
            ).fetchone()
            if (
                row is None
                or int(row["used"] or 0) != 0
                or int(row["expires_at"] or 0) <= ts
                or str(row["launcher_id"] or "") != lid
                or int(row["account_id"] or 0) != aid
                or str(row["client_ip"] or "") != ip
            ):
                return False, "INVALID_CONFIRM_TOKEN", "Confirmation token is invalid or expired."

            state, msg = self._check_launcher_link_state_in_tx(lid, aid)
            if state == "link_conflict":
                return False, "LINK_CONFLICT", msg
            if state == "account_already_linked":
                return False, "ACCOUNT_ALREADY_LINKED", msg
            if state not in ("ok", "already_linked"):
                return False, "LINK_REQUEST_DENIED", msg or "Account link request denied."

            cur = self._conn.execute(
                """
                UPDATE web_link_challenges
                   SET used = 1
                 WHERE token_hash = ? AND used = 0 AND expires_at > ?
                """,
                (token_hash, ts),
            )
            if cur.rowcount != 1:
                return False, "INVALID_CONFIRM_TOKEN", "Confirmation token is invalid or expired."

            if state == "ok":
                self._conn.execute(
                    """
                    INSERT INTO launcher_links (launcher_id, account_id, linked_at, linked_ip)
                    VALUES (?, ?, ?, ?)
                    """,
                    (lid, aid, ts, ip),
                )
        log.info("Linked launcher player_id=%s -> account_id=%d (ip=%s)", lid, aid, ip)
        return True, "", ""

    def admin_unlink_launcher_id(self, account_id: int) -> tuple[bool, str, int]:
        """Admin-only action to remove a launcher player ID link and revoke web auth for `account_id`."""
        aid = int(account_id or 0)
        if aid <= 0:
            return False, "Invalid account_id", 400
        with self._conn:
            row = self._conn.execute(
                "SELECT launcher_id FROM launcher_links WHERE account_id = ? LIMIT 1",
                (aid,),
            ).fetchone()
            if row is None:
                return False, f"Account #{aid} has no linked launcher player ID", 404
            old_lid = str(row["launcher_id"] or "")
            self._conn.execute("DELETE FROM launcher_links WHERE account_id = ?", (aid,))
            self._conn.execute("DELETE FROM web_link_challenges WHERE account_id = ?", (aid,))
            self._revoke_web_auth_for_account_in_tx(aid)  # type: ignore[attr-defined]
        log.info("Admin unlinked launcher player_id=%s from account_id=%d", old_lid, aid)
        return True, f"Unlinked launcher player ID from account #{aid}", 200
