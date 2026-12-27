"""SQLite persistence mixin for Online Co-op Clan search/settings, Follow list, and Reject list."""

from __future__ import annotations

import sqlite3
import time
from typing import Any

from .coop_stats_store import CoopStatsStoreMixin


class CoopSocialStoreMixin(CoopStatsStoreMixin):
    """Extends CoopStoreMixin with Follow list, Reject list, Clan search, and Clan rename."""

    _conn: sqlite3.Connection

    def _init_coop_social_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS coop_follows (
                pid INTEGER NOT NULL,
                target_pid INTEGER NOT NULL,
                is_locked TEXT NOT NULL DEFAULT 'NO',
                created_at INTEGER NOT NULL,
                PRIMARY KEY (pid, target_pid)
            );

            CREATE TABLE IF NOT EXISTS coop_rejects (
                pid INTEGER NOT NULL,
                target_pid INTEGER NOT NULL,
                created_at INTEGER NOT NULL,
                PRIMARY KEY (pid, target_pid)
            );
            """
        )
        self._conn.commit()
        self._init_coop_stats_schema()

    def search_clans(
        self,
        *,
        clan_name: str = "",
        enable_request: str = "",
        joined_pid: int | None = None,
    ) -> list[dict[str, Any]]:
        """Query clans with optional name substring, enable_request filter, and membership filter."""
        sql = "SELECT c.* FROM clans c"
        params: list[Any] = []
        where: list[str] = []
        if joined_pid is not None:
            sql += " JOIN clan_members m ON m.clan_id = c.clan_id"
            where.append("m.pid = ?")
            params.append(int(joined_pid))
        qname = (clan_name or "").strip()
        if qname:
            where.append("LOWER(c.clan_name) LIKE ?")
            params.append(f"%{qname.lower()}%")
        er = (enable_request or "").strip().upper()
        if er in ("YES", "NO"):
            where.append("c.enable_request = ?")
            params.append(er)
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY c.clan_id ASC"
        rows = self._conn.execute(sql, tuple(params)).fetchall()
        return [self._hydrate_clan(r) for r in rows]  # type: ignore[attr-defined]

    def update_clan_basic_settings(
        self,
        owner_pid: int,
        *,
        clan_name: str | None = None,
        enable_request: str | None = None,
        clan_comment: str | None = None,
    ) -> tuple[bool, str]:
        """Update owned clan name, enable_request, and clan_comment atomically."""
        clan = self.get_clan_by_owner(owner_pid)  # type: ignore[attr-defined]
        if not clan:
            return False, "ERR_NOTFOUND"
        new_name = clan["clan_name"]
        if clan_name is not None:
            clean = str(clan_name).strip()[:32]
            if clean and clean != clan["clan_name"]:
                dup = self._conn.execute(
                    "SELECT clan_id FROM clans WHERE clan_name = ? AND owner_pid != ?",
                    (clean, int(owner_pid)),
                ).fetchone()
                if dup is not None:
                    return False, "ERR_ALREADYEXISTS"
                new_name = clean
        er = clan["enable_request"] if enable_request is None else str(enable_request)
        if er not in ("YES", "NO"):
            er = clan["enable_request"]
        cc = clan["clan_comment"] if clan_comment is None else str(clan_comment)[:128]
        with self._conn:
            self._conn.execute(
                "UPDATE clans SET clan_name = ?, enable_request = ?, clan_comment = ? WHERE owner_pid = ?",
                (new_name, er, cc, int(owner_pid)),
            )
        return True, "NOERR"

    def follow_users(self, pid: int, follow_pids: list[int], unfollow_pids: list[int]) -> None:
        now = int(time.time())
        with self._conn:
            for tpid in follow_pids:
                if int(tpid) > 0 and int(tpid) != int(pid):
                    self._conn.execute(
                        "INSERT OR IGNORE INTO coop_follows (pid, target_pid, is_locked, created_at) VALUES (?, ?, 'NO', ?)",
                        (int(pid), int(tpid), now),
                    )
            for tpid in unfollow_pids:
                self._conn.execute(
                    "DELETE FROM coop_follows WHERE pid = ? AND target_pid = ?",
                    (int(pid), int(tpid)),
                )

    def lock_follow_user(self, pid: int, target_pid: int, is_locked: str) -> None:
        flag = "YES" if str(is_locked).upper() == "YES" else "NO"
        with self._conn:
            self._conn.execute(
                "UPDATE coop_follows SET is_locked = ? WHERE pid = ? AND target_pid = ?",
                (flag, int(pid), int(target_pid)),
            )

    def get_follow_list(self, pid: int) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT target_pid, is_locked, created_at FROM coop_follows WHERE pid = ? ORDER BY created_at DESC",
            (int(pid),),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_followed_pids(self, pid: int) -> set[int]:
        rows = self._conn.execute(
            "SELECT target_pid FROM coop_follows WHERE pid = ?",
            (int(pid),),
        ).fetchall()
        return {int(r["target_pid"]) for r in rows}

    def update_coop_rejects(self, pid: int, add_pids: list[int], remove_pids: list[int]) -> list[int]:
        now = int(time.time())
        with self._conn:
            for tpid in add_pids:
                if int(tpid) > 0 and int(tpid) != int(pid):
                    self._conn.execute(
                        "INSERT OR IGNORE INTO coop_rejects (pid, target_pid, created_at) VALUES (?, ?, ?)",
                        (int(pid), int(tpid), now),
                    )
            for tpid in remove_pids:
                self._conn.execute(
                    "DELETE FROM coop_rejects WHERE pid = ? AND target_pid = ?",
                    (int(pid), int(tpid)),
                )
        return self.get_coop_reject_pids(pid)

    def get_coop_reject_pids(self, pid: int) -> list[int]:
        rows = self._conn.execute(
            "SELECT target_pid FROM coop_rejects WHERE pid = ? ORDER BY created_at DESC",
            (int(pid),),
        ).fetchall()
        return [int(r["target_pid"]) for r in rows]

    def remove_clan_invite(self, owner_pid: int, target_pid: int, kind: str | None = None) -> None:
        with self._conn:
            if kind:
                self._conn.execute(
                    "DELETE FROM clan_invites WHERE owner_pid = ? AND target_pid = ? AND kind = ? AND status = 'PENDING'",
                    (int(owner_pid), int(target_pid), str(kind)),
                )
            else:
                self._conn.execute(
                    "DELETE FROM clan_invites WHERE owner_pid = ? AND target_pid = ? AND status = 'PENDING'",
                    (int(owner_pid), int(target_pid)),
                )

    def reject_clan_invite(self, owner_pid: int, target_pid: int, kind: str) -> None:
        """Mark a pending invite/entry as REJECT so the sender receives the official result notification."""
        now = int(time.time())
        with self._conn:
            self._conn.execute(
                """
                UPDATE clan_invites SET status = 'REJECT', is_new = 'YES', created_at = ?
                 WHERE owner_pid = ? AND target_pid = ? AND kind = ? AND status = 'PENDING'
                """,
                (now, int(owner_pid), int(target_pid), str(kind)),
            )

    def confirm_clan_requests(self, pid: int, other_pids: list[int] | None = None) -> None:
        """Clear acknowledged ACCEPT/REJECT notifications for `pid` (and mark remaining seen)."""
        with self._conn:
            if other_pids:
                for opid in other_pids:
                    self._conn.execute(
                        """
                        DELETE FROM clan_invites
                         WHERE status IN ('ACCEPT', 'REJECT')
                           AND ((kind = 'INVITE' AND owner_pid = ? AND target_pid = ?)
                             OR (kind = 'ENTRY'  AND target_pid = ? AND owner_pid = ?))
                        """,
                        (int(pid), int(opid), int(pid), int(opid)),
                    )
            else:
                self._conn.execute(
                    """
                    DELETE FROM clan_invites
                     WHERE status IN ('ACCEPT', 'REJECT')
                       AND ((kind = 'INVITE' AND owner_pid = ?) OR (kind = 'ENTRY' AND target_pid = ?))
                    """,
                    (int(pid), int(pid)),
                )
            self._conn.execute(
                "UPDATE clan_invites SET is_new = 'NO' WHERE owner_pid = ? OR target_pid = ?",
                (int(pid), int(pid)),
            )
