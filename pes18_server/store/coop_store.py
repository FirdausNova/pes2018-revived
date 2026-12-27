"""SQLite + in-memory repository mixin for Online Co-op profiles, clans, rooms, and matchmaking."""

from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass, field
from typing import Any

from .coop_social_store import CoopSocialStoreMixin


@dataclass
class CoopRoomRecord:
    """In-memory state for an Online Co-op Clan Match Room (up to 3 human players)."""

    room_id: int
    owner_pid: int
    room_name: str = "Co-op Room"
    clan_name: str = ""
    is_com_match: str = "NO"
    is_use_chat: str = "YES"
    is_same_level: str = "NO"
    team_level: str = "NONE"
    coop_level: str = "NONE"
    is_same_manner: str = "NO"
    coop_manner: str = "NONE"
    room_entry_restriction: str = "NONE"
    password: str = ""
    lang: str = "US"
    user_team_id: int = 0
    enemy_team_id: int = 0
    cpu_level: str = "NORMAL"
    kind: str = "COOP"
    compe_id: int = 0
    round_id: int = 0
    is_game: str = "NO"
    room_phase: str = "WAITING"
    is_start_count_down: str = "NO"
    countdown_end_time: int = 0
    is_stop_countdown: str = "NO"
    is_start_matching: str = "NO"
    members: list[int] = field(default_factory=list)
    ready: set[int] = field(default_factory=set)
    listening: set[int] = field(default_factory=set)
    guests: dict[int, list[dict[str, Any]]] = field(default_factory=dict)
    game_no: int = 0
    is_myclub_mode: bool = False
    goals: set[tuple[int, str]] = field(default_factory=set)
    pk_goals: set[tuple[int, str]] = field(default_factory=set)
    goal_events: list[Any] = field(default_factory=list)
    phase_timers: dict[str, int] = field(default_factory=dict)
    phases: dict[int, str] = field(default_factory=dict)
    shootout_gtimer: int | None = None
    verdict_pushed: bool = False
    verdict_body: dict[str, Any] | None = None


class CoopStoreMixin(CoopSocialStoreMixin):
    """SQLite persistence for Co-op profiles & clans, plus transient Co-op rooms & queues.

    Expects on `self` (provided by Database):
      - `self._conn`: sqlite3.Connection
      - `self.get_player_by_pid(pid)`
    """

    _conn: sqlite3.Connection

    def _init_coop_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS coop_profiles (
                pid INTEGER PRIMARY KEY,
                coop_level INTEGER NOT NULL DEFAULT 1,
                coop_level_point INTEGER NOT NULL DEFAULT 0,
                coop_manner TEXT NOT NULL DEFAULT 'AAA',
                is_coop_beginner TEXT NOT NULL DEFAULT 'NO',
                online_match INTEGER NOT NULL DEFAULT 0,
                vscom_match INTEGER NOT NULL DEFAULT 0,
                match_data TEXT NOT NULL DEFAULT '',
                match_data_size INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS clans (
                clan_id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner_pid INTEGER UNIQUE NOT NULL,
                clan_name TEXT UNIQUE NOT NULL,
                clan_comment TEXT NOT NULL DEFAULT '',
                enable_request TEXT NOT NULL DEFAULT 'YES',
                created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS clan_members (
                clan_id INTEGER NOT NULL,
                pid INTEGER NOT NULL,
                joined_at INTEGER NOT NULL,
                PRIMARY KEY (clan_id, pid)
            );

            CREATE TABLE IF NOT EXISTS clan_invites (
                invite_id INTEGER PRIMARY KEY AUTOINCREMENT,
                clan_id INTEGER NOT NULL,
                owner_pid INTEGER NOT NULL,
                target_pid INTEGER NOT NULL,
                kind TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'PENDING',
                is_new TEXT NOT NULL DEFAULT 'YES',
                created_at INTEGER NOT NULL,
                UNIQUE(clan_id, target_pid, kind)
            );
            """
        )
        self._conn.commit()
        self._init_coop_social_schema()
        self._init_coop_store()

    def _init_coop_store(self) -> None:
        self.coop_rooms: dict[int, CoopRoomRecord] = {}
        self.coop_qm_options: dict[int, dict[str, str]] = {}
        self.coop_group_queues: dict[str, list[dict[str, Any]]] = {}
        self.coop_match_queues: dict[str, list[dict[str, Any]]] = {}
        self.myclub_coop_members: dict[int, list[dict[str, Any]]] = {}
        self.myclub_coop_elected: dict[int, list[dict[str, Any]]] = {}
        self._next_coop_room_id = 1
        self._next_coop_group_id = 1

    # --- Co-op Profiles (SQLite) ---

    def get_or_create_coop_profile(self, pid: int) -> dict[str, Any]:
        row = self._conn.execute("SELECT * FROM coop_profiles WHERE pid = ?", (int(pid),)).fetchone()
        if row is not None:
            return dict(row)
        with self._conn:
            self._conn.execute("INSERT OR IGNORE INTO coop_profiles (pid) VALUES (?)", (int(pid),))
        row = self._conn.execute("SELECT * FROM coop_profiles WHERE pid = ?", (int(pid),)).fetchone()
        assert row is not None
        return dict(row)

    def update_coop_match_data(self, pid: int, match_data: str, match_data_size: int) -> None:
        self.get_or_create_coop_profile(pid)
        with self._conn:
            self._conn.execute(
                "UPDATE coop_profiles SET match_data = ?, match_data_size = ? WHERE pid = ?",
                (str(match_data or ""), int(match_data_size or 0), int(pid)),
            )

    def add_coop_level_points(self, pid: int, points: int, *, vscom: bool = False) -> tuple[int, int, int, int]:
        """Add Co-op XP points and return (before_pts, after_pts, before_lvl, after_lvl)."""
        prof = self.get_or_create_coop_profile(pid)
        before_pts = int(prof["coop_level_point"])
        before_lvl = int(prof["coop_level"])
        after_pts = before_pts + max(0, int(points))
        after_lvl = min(99, 1 + after_pts // 1000)
        col = "vscom_match" if vscom else "online_match"
        with self._conn:
            self._conn.execute(
                f"UPDATE coop_profiles SET coop_level_point = ?, coop_level = ?, {col} = {col} + 1 WHERE pid = ?",
                (after_pts, after_lvl, int(pid)),
            )
        return before_pts, after_pts, before_lvl, after_lvl

    # --- Clans (SQLite) ---

    def create_clan(self, owner_pid: int, clan_name: str) -> tuple[bool, dict[str, Any] | str]:
        clean = (clan_name or "").strip()[:32]
        if not clean:
            return False, "ERR_INVALID_NAME"
        if self._conn.execute("SELECT clan_id FROM clans WHERE clan_name = ?", (clean,)).fetchone():
            return False, "ERR_ALREADYEXISTS"
        if self._conn.execute("SELECT clan_id FROM clans WHERE owner_pid = ?", (int(owner_pid),)).fetchone():
            return False, "ERR_ALREADY_CLAN_MEMBER"
        now = int(time.time())
        with self._conn:
            cur = self._conn.execute(
                "INSERT INTO clans (owner_pid, clan_name, created_at) VALUES (?, ?, ?)",
                (int(owner_pid), clean, now),
            )
            clan_id = int(cur.lastrowid)
            self._conn.execute(
                "INSERT OR IGNORE INTO clan_members (clan_id, pid, joined_at) VALUES (?, ?, ?)",
                (clan_id, int(owner_pid), now),
            )
        clan = self.get_clan_by_owner(owner_pid)
        assert clan is not None
        return True, clan

    def _hydrate_clan(self, row: sqlite3.Row) -> dict[str, Any]:
        cid = int(row["clan_id"])
        mrows = self._conn.execute(
            "SELECT pid FROM clan_members WHERE clan_id = ? ORDER BY joined_at ASC",
            (cid,),
        ).fetchall()
        d = dict(row)
        d["member_pids"] = [int(m["pid"]) for m in mrows]
        return d

    def get_clan_by_owner(self, owner_pid: int) -> dict[str, Any] | None:
        r = self._conn.execute("SELECT * FROM clans WHERE owner_pid = ?", (int(owner_pid),)).fetchone()
        return self._hydrate_clan(r) if r else None

    def get_clans_for_player(self, pid: int) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            """
            SELECT c.* FROM clans c
              JOIN clan_members m ON m.clan_id = c.clan_id
             WHERE m.pid = ?
             ORDER BY c.clan_id ASC
            """,
            (int(pid),),
        ).fetchall()
        return [self._hydrate_clan(r) for r in rows]

    def update_clan_settings(self, owner_pid: int, *, enable_request: str | None = None, clan_comment: str | None = None) -> None:
        clan = self.get_clan_by_owner(owner_pid)
        if not clan:
            return
        er = clan["enable_request"] if enable_request is None else str(enable_request)
        cc = clan["clan_comment"] if clan_comment is None else str(clan_comment)[:128]
        with self._conn:
            self._conn.execute(
                "UPDATE clans SET enable_request = ?, clan_comment = ? WHERE owner_pid = ?",
                (er, cc, int(owner_pid)),
            )

    def leave_clan(self, pid: int, owner_pid: int = 0) -> None:
        with self._conn:
            if owner_pid > 0:
                clan = self.get_clan_by_owner(owner_pid)
                if not clan:
                    return
                if int(pid) == int(owner_pid):
                    self._conn.execute("DELETE FROM clan_members WHERE clan_id = ?", (clan["clan_id"],))
                    self._conn.execute("DELETE FROM clans WHERE clan_id = ?", (clan["clan_id"],))
                else:
                    self._conn.execute(
                        "DELETE FROM clan_members WHERE clan_id = ? AND pid = ?",
                        (clan["clan_id"], int(pid)),
                    )
            else:
                owned = self.get_clan_by_owner(pid)
                if owned:
                    self._conn.execute("DELETE FROM clan_invites WHERE clan_id = ?", (owned["clan_id"],))
                    self._conn.execute("DELETE FROM clan_members WHERE clan_id = ?", (owned["clan_id"],))
                    self._conn.execute("DELETE FROM clans WHERE clan_id = ?", (owned["clan_id"],))
                self._conn.execute("DELETE FROM clan_members WHERE pid = ?", (int(pid),))

    def add_clan_invite(self, owner_pid: int, target_pid: int, kind: str) -> tuple[bool, str]:
        """Create a clan invite (kind='INVITE') or entry request (kind='ENTRY')."""
        clan = self.get_clan_by_owner(owner_pid)
        if not clan:
            return False, "ERR_NOTFOUND"
        if int(target_pid) <= 0 or int(target_pid) == int(owner_pid):
            return False, "ERR_INVALID_PARAM"
        if int(target_pid) in clan["member_pids"]:
            return False, "ERR_ALREADY_CLAN_MEMBER"
        now = int(time.time())
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO clan_invites (clan_id, owner_pid, target_pid, kind, status, is_new, created_at)
                VALUES (?, ?, ?, ?, 'PENDING', 'YES', ?)
                ON CONFLICT(clan_id, target_pid, kind) DO UPDATE SET status='PENDING', is_new='YES', created_at=excluded.created_at
                """,
                (clan["clan_id"], int(owner_pid), int(target_pid), str(kind), now),
            )
        return True, "NOERR"

    def accept_clan_invite(self, owner_pid: int, member_pid: int, kind: str) -> tuple[bool, str]:
        clan = self.get_clan_by_owner(owner_pid)
        if not clan:
            return False, "ERR_NOTFOUND"
        row = self._conn.execute(
            "SELECT invite_id FROM clan_invites WHERE clan_id = ? AND target_pid = ? AND kind = ? AND status = 'PENDING'",
            (clan["clan_id"], int(member_pid), str(kind)),
        ).fetchone()
        if not row:
            return False, "ERR_NOTFOUND"
        now = int(time.time())
        with self._conn:
            self._conn.execute(
                "INSERT OR IGNORE INTO clan_members (clan_id, pid, joined_at) VALUES (?, ?, ?)",
                (clan["clan_id"], int(member_pid), now),
            )
            self._conn.execute(
                "UPDATE clan_invites SET status = 'ACCEPT', is_new = 'YES', created_at = ? WHERE invite_id = ?",
                (now, int(row["invite_id"])),
            )
            self._conn.execute(
                "DELETE FROM clan_invites WHERE clan_id = ? AND target_pid = ? AND invite_id != ?",
                (clan["clan_id"], int(member_pid), int(row["invite_id"])),
            )
        return True, "NOERR"

    def expel_clan_member(self, owner_pid: int, target_pid: int) -> None:
        clan = self.get_clan_by_owner(owner_pid)
        if not clan or int(target_pid) == int(owner_pid):
            return
        with self._conn:
            self._conn.execute("DELETE FROM clan_members WHERE clan_id = ? AND pid = ?", (clan["clan_id"], int(target_pid)))

    def get_clan_requests_for_pid(self, pid: int) -> list[dict[str, Any]]:
        """Incoming invites (owner->pid) + incoming entry requests to pid's owned clan."""
        rows = self._conn.execute(
            """
            SELECT i.*, c.clan_name FROM clan_invites i
              JOIN clans c ON c.clan_id = i.clan_id
             WHERE i.status = 'PENDING'
               AND ((i.kind = 'INVITE' AND i.target_pid = ?) OR (i.kind = 'ENTRY' AND i.owner_pid = ?))
             ORDER BY i.created_at DESC
            """,
            (int(pid), int(pid)),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_clan_pending_for_pid(self, pid: int) -> list[dict[str, Any]]:
        """Outgoing invites from pid's clan + outgoing entry requests sent by pid (incl. unconfirmed ACCEPT/REJECT)."""
        rows = self._conn.execute(
            """
            SELECT i.*, c.clan_name FROM clan_invites i
              JOIN clans c ON c.clan_id = i.clan_id
             WHERE i.status IN ('PENDING', 'ACCEPT', 'REJECT')
               AND ((i.kind = 'INVITE' AND i.owner_pid = ?) OR (i.kind = 'ENTRY' AND i.target_pid = ?))
             ORDER BY i.created_at DESC
            """,
            (int(pid), int(pid)),
        ).fetchall()
        return [dict(r) for r in rows]

    def mark_clan_requests_seen(self, pid: int) -> None:
        with self._conn:
            self._conn.execute(
                "UPDATE clan_invites SET is_new = 'NO' WHERE owner_pid = ? OR target_pid = ?",
                (int(pid), int(pid)),
            )

    # --- In-Memory Co-op Rooms & Cleanup ---

    def create_coop_room(self, owner_pid: int, **kwargs: Any) -> CoopRoomRecord:
        self.leave_coop_room(owner_pid)
        rid = self._next_coop_room_id
        self._next_coop_room_id += 1
        room = CoopRoomRecord(room_id=rid, owner_pid=owner_pid, members=[owner_pid], **kwargs)
        self.coop_rooms[rid] = room
        return room

    def get_coop_room_by_id(self, room_id: int) -> CoopRoomRecord | None:
        return self.coop_rooms.get(int(room_id))

    def get_coop_room_for_player(self, pid: int) -> CoopRoomRecord | None:
        for rm in self.coop_rooms.values():
            if pid in rm.members:
                return rm
        return None

    def join_coop_room(self, room_id: int, pid: int, password: str = "") -> tuple[bool, str]:
        rm = self.coop_rooms.get(int(room_id))
        if rm is None:
            return False, "ERR_ROOMNOTFOUND"
        if rm.password and rm.password != password:
            return False, "ERR_INVALID_PASSWORD"
        if pid in rm.members:
            return True, "NOERR"
        if len(rm.members) >= 3:
            return False, "ERR_ROOMISFULL"
        self.leave_coop_room(pid)
        rm.members.append(pid)
        return True, "NOERR"

    def leave_coop_room(self, pid: int) -> tuple[CoopRoomRecord | None, bool]:
        """Remove `pid` from any Co-op room. Returns (room, broke_up)."""
        rm = self.get_coop_room_for_player(pid)
        if rm is None:
            return None, False
        if pid == rm.owner_pid or len(rm.members) <= 1:
            self.coop_rooms.pop(rm.room_id, None)
            return rm, True
        rm.members.remove(pid)
        rm.ready.discard(pid)
        rm.listening.discard(pid)
        rm.guests.pop(pid, None)
        return rm, False

    def cleanup_coop_player(self, pid: int) -> None:
        """Release transient per-player Co-op options and queues on disconnect."""
        self.coop_qm_options.pop(pid, None)
        for qmap in (self.coop_group_queues, self.coop_match_queues):
            empty: list[str] = []
            for key, queue in qmap.items():
                queue[:] = [e for e in queue if pid not in e.get("pids", ())]
                if not queue:
                    empty.append(key)
            for key in empty:
                qmap.pop(key, None)

    def clear_coop_store(self) -> None:
        self.coop_rooms.clear()
        self.coop_qm_options.clear()
        self.coop_group_queues.clear()
        self.coop_match_queues.clear()
        self.myclub_coop_members.clear()
        self.myclub_coop_elected.clear()
