"""SQLite persistence layer for PES 2018 Revived private server."""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class AccountRecord:
    id: int
    username: str
    steam_id: str
    language: str
    psid_high: int
    psid_low: int
    xb1_device_id: str
    created_at: int
    last_login_at: int


@dataclass
class PlayerRecord:
    pid: int
    account_id: int
    name: str
    rating: int
    division: int
    point: int
    match_num: int
    created_at: int
    win_num: int = 0
    lose_num: int = 0
    draw_num: int = 0
    cont_win_num: int = 0
    cont_win_max_num: int = 0
    goal: int = 0
    lost_goal: int = 0
    manner: str = "AAA"
    disconnect_rate: str = "0"
    favorite_team: str = ""
    favorite_player: str = ""
    intro: str = ""
    is_enable_mypes: int = 0
    gp: int = 10000
    pes_point: int = 0
    achievement_bits: list[int] = field(default_factory=lambda: [0] * 16)
    avatar_data: str = ""
    avatar_data_size: int = 0
    avatar_md5: str = ""


@dataclass
class RoomRecord:
    room_id: int
    lobby_id: int
    owner_pid: int
    name: str
    match_type: str
    max_players: int
    password: str
    members: list[int]
    gameenv_bytes: bytes = b""
    state: str = "WAITING"
    game_no: int = 0
    entries: dict[int, int] = field(default_factory=dict)
    listening: set[int] = field(default_factory=set)
    left_game: set[int] = field(default_factory=set)


def _parse_achievement_bits(raw: str | None) -> list[int]:
    if not raw:
        return [0] * 16
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [int(x) & 0xFFFFFFFF for x in parsed]
    except Exception:
        pass
    return [0] * 16


class Database:
    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()
        # In-memory transient state for active lobbies and rooms
        self.lobby_members: dict[int, set[int]] = {}
        self.rooms: dict[int, RoomRecord] = {}
        self.player_ntl_endpoints: dict[int, dict[str, object]] = {}
        self._next_room_id = 1

    def _ensure_columns(self, table: str, columns: dict[str, str]) -> None:
        existing = {
            str(r["name"])
            for r in self._conn.execute(f"PRAGMA table_info({table})").fetchall()
        }
        for col, ddl in columns.items():
            if col not in existing:
                self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")

    def _init_schema(self) -> None:
        cur = self._conn.cursor()
        cur.executescript(
            """
            CREATE TABLE IF NOT EXISTS accounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                steam_id TEXT DEFAULT '',
                password_hash TEXT DEFAULT '',
                language TEXT DEFAULT 'en',
                psid_high INTEGER NOT NULL DEFAULT 0,
                psid_low INTEGER NOT NULL DEFAULT 0,
                xb1_device_id TEXT DEFAULT '',
                created_at INTEGER NOT NULL,
                last_login_at INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS players (
                pid INTEGER PRIMARY KEY AUTOINCREMENT,
                account_id INTEGER NOT NULL,
                name TEXT UNIQUE NOT NULL,
                rating INTEGER NOT NULL DEFAULT 400,
                division INTEGER NOT NULL DEFAULT 12,
                point INTEGER NOT NULL DEFAULT 0,
                match_num INTEGER NOT NULL DEFAULT 0,
                win_num INTEGER NOT NULL DEFAULT 0,
                lose_num INTEGER NOT NULL DEFAULT 0,
                draw_num INTEGER NOT NULL DEFAULT 0,
                cont_win_num INTEGER NOT NULL DEFAULT 0,
                cont_win_max_num INTEGER NOT NULL DEFAULT 0,
                goal INTEGER NOT NULL DEFAULT 0,
                lost_goal INTEGER NOT NULL DEFAULT 0,
                manner TEXT NOT NULL DEFAULT 'AAA',
                disconnect_rate TEXT NOT NULL DEFAULT '0',
                favorite_team TEXT NOT NULL DEFAULT '',
                favorite_player TEXT NOT NULL DEFAULT '',
                intro TEXT NOT NULL DEFAULT '',
                is_enable_mypes INTEGER NOT NULL DEFAULT 0,
                gp INTEGER NOT NULL DEFAULT 10000,
                pes_point INTEGER NOT NULL DEFAULT 0,
                achievement_bits TEXT NOT NULL DEFAULT '[0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0]',
                avatar_data TEXT NOT NULL DEFAULT '',
                avatar_data_size INTEGER NOT NULL DEFAULT 0,
                avatar_md5 TEXT NOT NULL DEFAULT '',
                created_at INTEGER NOT NULL,
                FOREIGN KEY (account_id) REFERENCES accounts(id)
            );

            CREATE TABLE IF NOT EXISTS account_bindings (
                login_username TEXT PRIMARY KEY,
                active_account_id INTEGER NOT NULL DEFAULT 0
            );
            """
        )
        # Safe in-place migration for existing databases created with earlier schema
        self._ensure_columns(
            "accounts",
            {
                "language": "TEXT DEFAULT 'en'",
                "psid_high": "INTEGER NOT NULL DEFAULT 0",
                "psid_low": "INTEGER NOT NULL DEFAULT 0",
                "xb1_device_id": "TEXT DEFAULT ''",
                "last_login_at": "INTEGER NOT NULL DEFAULT 0",
            },
        )
        self._ensure_columns(
            "players",
            {
                "win_num": "INTEGER NOT NULL DEFAULT 0",
                "lose_num": "INTEGER NOT NULL DEFAULT 0",
                "draw_num": "INTEGER NOT NULL DEFAULT 0",
                "cont_win_num": "INTEGER NOT NULL DEFAULT 0",
                "cont_win_max_num": "INTEGER NOT NULL DEFAULT 0",
                "goal": "INTEGER NOT NULL DEFAULT 0",
                "lost_goal": "INTEGER NOT NULL DEFAULT 0",
                "manner": "TEXT NOT NULL DEFAULT 'AAA'",
                "disconnect_rate": "TEXT NOT NULL DEFAULT '0'",
                "favorite_team": "TEXT NOT NULL DEFAULT ''",
                "favorite_player": "TEXT NOT NULL DEFAULT ''",
                "intro": "TEXT NOT NULL DEFAULT ''",
                "is_enable_mypes": "INTEGER NOT NULL DEFAULT 0",
                "gp": "INTEGER NOT NULL DEFAULT 10000",
                "pes_point": "INTEGER NOT NULL DEFAULT 0",
                "achievement_bits": "TEXT NOT NULL DEFAULT '[0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0]'",
                "avatar_data": "TEXT NOT NULL DEFAULT ''",
                "avatar_data_size": "INTEGER NOT NULL DEFAULT 0",
                "avatar_md5": "TEXT NOT NULL DEFAULT ''",
            },
        )
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def _row_to_account(self, r: sqlite3.Row) -> AccountRecord:
        return AccountRecord(
            id=int(r["id"]),
            username=str(r["username"]),
            steam_id=str(r["steam_id"] or ""),
            language=str(r["language"] or "en"),
            psid_high=int(r["psid_high"] or 0),
            psid_low=int(r["psid_low"] or 0),
            xb1_device_id=str(r["xb1_device_id"] or ""),
            created_at=int(r["created_at"]),
            last_login_at=int(r["last_login_at"] or 0),
        )

    def _row_to_player(self, r: sqlite3.Row) -> PlayerRecord:
        return PlayerRecord(
            pid=int(r["pid"]),
            account_id=int(r["account_id"]),
            name=str(r["name"]),
            rating=int(r["rating"]),
            division=int(r["division"]),
            point=int(r["point"]),
            match_num=int(r["match_num"]),
            created_at=int(r["created_at"]),
            win_num=int(r["win_num"]),
            lose_num=int(r["lose_num"]),
            draw_num=int(r["draw_num"]),
            cont_win_num=int(r["cont_win_num"]),
            cont_win_max_num=int(r["cont_win_max_num"]),
            goal=int(r["goal"]),
            lost_goal=int(r["lost_goal"]),
            manner=str(r["manner"] or "AAA"),
            disconnect_rate=str(r["disconnect_rate"] or "0"),
            favorite_team=str(r["favorite_team"] or ""),
            favorite_player=str(r["favorite_player"] or ""),
            intro=str(r["intro"] or ""),
            is_enable_mypes=int(r["is_enable_mypes"] or 0),
            gp=int(r["gp"]),
            pes_point=int(r["pes_point"]),
            achievement_bits=_parse_achievement_bits(r["achievement_bits"]),
            avatar_data=str(r["avatar_data"] or ""),
            avatar_data_size=int(r["avatar_data_size"] or 0),
            avatar_md5=str(r["avatar_md5"] or ""),
        )

    def get_or_create_account(self, username: str, steam_id: str = "") -> int:
        cur = self._conn.cursor()
        now = int(time.time())
        row = cur.execute("SELECT id, steam_id FROM accounts WHERE username = ?", (username,)).fetchone()
        if row:
            acc_id = int(row["id"])
            if steam_id and not row["steam_id"]:
                cur.execute(
                    "UPDATE accounts SET steam_id = ?, last_login_at = ? WHERE id = ?",
                    (steam_id, now, acc_id),
                )
            else:
                cur.execute("UPDATE accounts SET last_login_at = ? WHERE id = ?", (now, acc_id))
            self._conn.commit()
            return acc_id
        cur.execute(
            "INSERT INTO accounts (username, steam_id, created_at, last_login_at) VALUES (?, ?, ?, ?)",
            (username, steam_id, now, now),
        )
        self._conn.commit()
        return int(cur.lastrowid)

    def get_account_by_id(self, account_id: int) -> AccountRecord | None:
        r = self._conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
        return self._row_to_account(r) if r else None

    def set_account_language(self, account_id: int, lang: str) -> None:
        clean = (lang or "en").strip()[:16] or "en"
        self._conn.execute("UPDATE accounts SET language = ? WHERE id = ?", (clean, account_id))
        self._conn.commit()

    def set_account_psid(
        self,
        account_id: int,
        psid_high: int,
        psid_low: int,
        xb1_device_id: str = "",
    ) -> None:
        self._conn.execute(
            "UPDATE accounts SET psid_high = ?, psid_low = ?, xb1_device_id = ? WHERE id = ?",
            (int(psid_high), int(psid_low), str(xb1_device_id or "")[:64], account_id),
        )
        self._conn.commit()

    def get_players_for_account(self, account_id: int) -> list[PlayerRecord]:
        rows = self._conn.execute(
            "SELECT * FROM players WHERE account_id = ? ORDER BY pid ASC",
            (account_id,),
        ).fetchall()
        return [self._row_to_player(r) for r in rows]

    def get_player_by_pid(self, pid: int) -> PlayerRecord | None:
        r = self._conn.execute("SELECT * FROM players WHERE pid = ?", (pid,)).fetchone()
        return self._row_to_player(r) if r else None

    def create_player(self, account_id: int, name: str) -> tuple[bool, PlayerRecord | str]:
        clean = name.strip()
        if not clean or len(clean) > 32:
            return False, "ERR_INVALID_NAME"
        existing = self._conn.execute("SELECT pid FROM players WHERE name = ?", (clean,)).fetchone()
        if existing:
            return False, "ERR_ALREADYEXISTS"
        now = int(time.time())
        cur = self._conn.cursor()
        cur.execute(
            "INSERT INTO players (account_id, name, created_at) VALUES (?, ?, ?)",
            (account_id, clean, now),
        )
        self._conn.commit()
        rec = self.get_player_by_pid(int(cur.lastrowid))
        assert rec is not None
        return True, rec

    def update_player_profile(
        self,
        pid: int,
        *,
        favorite_team: str | None = None,
        favorite_player: str | None = None,
        intro: str | None = None,
        is_enable_mypes: int | None = None,
    ) -> PlayerRecord | None:
        p = self.get_player_by_pid(pid)
        if not p:
            return None
        ft = p.favorite_team if favorite_team is None else str(favorite_team)[:64]
        fp = p.favorite_player if favorite_player is None else str(favorite_player)[:64]
        it = p.intro if intro is None else str(intro)[:256]
        mp = p.is_enable_mypes if is_enable_mypes is None else int(bool(is_enable_mypes))
        self._conn.execute(
            """
            UPDATE players
               SET favorite_team = ?,
                   favorite_player = ?,
                   intro = ?,
                   is_enable_mypes = ?
             WHERE pid = ?
            """,
            (ft, fp, it, mp, pid),
        )
        self._conn.commit()
        return self.get_player_by_pid(pid)

    def update_player_gp_achievement(
        self,
        pid: int,
        *,
        gp_delta: int = 0,
        all_gp: int | None = None,
        achievement_bits: list[int] | None = None,
    ) -> PlayerRecord | None:
        p = self.get_player_by_pid(pid)
        if not p:
            return None
        new_gp = max(0, int(all_gp) if all_gp is not None else p.gp + int(gp_delta))
        if achievement_bits is not None:
            merged = list(p.achievement_bits)
            if len(achievement_bits) > len(merged):
                merged.extend([0] * (len(achievement_bits) - len(merged)))
            for idx, val in enumerate(achievement_bits):
                merged[idx] = (merged[idx] | (int(val) & 0xFFFFFFFF)) & 0xFFFFFFFF
        else:
            merged = p.achievement_bits
        self._conn.execute(
            "UPDATE players SET gp = ?, achievement_bits = ? WHERE pid = ?",
            (new_gp, json.dumps(merged), pid),
        )
        self._conn.commit()
        return self.get_player_by_pid(pid)

    def resolve_login_account(self, login_username: str) -> int:
        """Resolve login username through account_bindings (supports server-side logout/switch)."""
        cur = self._conn.cursor()
        now = int(time.time())
        binding = cur.execute(
            "SELECT active_account_id FROM account_bindings WHERE login_username = ?",
            (login_username,),
        ).fetchone()
        if binding is not None:
            bound_id = int(binding["active_account_id"])
            if bound_id > 0:
                exists = cur.execute("SELECT id FROM accounts WHERE id = ?", (bound_id,)).fetchone()
                if exists:
                    cur.execute("UPDATE accounts SET last_login_at = ? WHERE id = ?", (now, bound_id))
                    self._conn.commit()
                    return bound_id
            # bound_id == 0 means user clicked "Logout & Create New Account"
            slot = 2
            while True:
                candidate = f"{login_username}#slot{slot}"
                if not cur.execute("SELECT id FROM accounts WHERE username = ?", (candidate,)).fetchone():
                    break
                slot += 1
            cur.execute(
                "INSERT INTO accounts (username, steam_id, created_at, last_login_at) VALUES (?, '', ?, ?)",
                (candidate, now, now),
            )
            new_id = int(cur.lastrowid)
            cur.execute(
                "INSERT OR REPLACE INTO account_bindings (login_username, active_account_id) VALUES (?, ?)",
                (login_username, new_id),
            )
            self._conn.commit()
            return new_id

        acc_id = self.get_or_create_account(login_username)
        cur.execute(
            "INSERT OR REPLACE INTO account_bindings (login_username, active_account_id) VALUES (?, ?)",
            (login_username, acc_id),
        )
        self._conn.commit()
        return acc_id

    def prepare_new_account_on_next_login(self, login_username: str | None = None) -> int:
        """Mark login_username (or all bound logins) to create a fresh account on next login."""
        cur = self._conn.cursor()
        if login_username:
            cur.execute(
                "INSERT OR REPLACE INTO account_bindings (login_username, active_account_id) VALUES (?, 0)",
                (login_username,),
            )
            self._conn.commit()
            return 1
        rows = cur.execute("SELECT login_username FROM account_bindings").fetchall()
        if rows:
            cur.execute("UPDATE account_bindings SET active_account_id = 0")
            self._conn.commit()
            return len(rows)
        # Fallback: bind any existing non-steam_ accounts
        accs = cur.execute("SELECT username FROM accounts WHERE username NOT LIKE 'steam_%' AND username NOT LIKE '%#slot%'").fetchall()
        for r in accs:
            cur.execute(
                "INSERT OR REPLACE INTO account_bindings (login_username, active_account_id) VALUES (?, 0)",
                (str(r["username"]),),
            )
        self._conn.commit()
        return len(accs)

    def switch_active_account(self, account_id: int, login_username: str | None = None) -> bool:
        cur = self._conn.cursor()
        row = cur.execute("SELECT id, username FROM accounts WHERE id = ?", (account_id,)).fetchone()
        if not row:
            return False
        if login_username:
            cur.execute(
                "INSERT OR REPLACE INTO account_bindings (login_username, active_account_id) VALUES (?, ?)",
                (login_username, account_id),
            )
        else:
            # Update all existing bindings, or derive base login_username from account username
            existing = cur.execute("SELECT login_username FROM account_bindings").fetchall()
            if existing:
                cur.execute("UPDATE account_bindings SET active_account_id = ?", (account_id,))
            else:
                base_user = str(row["username"]).split("#slot", 1)[0]
                cur.execute(
                    "INSERT OR REPLACE INTO account_bindings (login_username, active_account_id) VALUES (?, ?)",
                    (base_user, account_id),
                )
        self._conn.commit()
        return True

    def list_accounts_summary(self) -> list[dict[str, object]]:
        rows = self._conn.execute(
            """
            SELECT a.id AS account_id, a.username, a.language, a.last_login_at,
                   p.pid, p.name AS player_name, p.gp, p.rating, p.avatar_data_size,
                   CASE WHEN EXISTS (
                       SELECT 1 FROM account_bindings b WHERE b.active_account_id = a.id
                   ) THEN 1 ELSE 0 END AS is_active
              FROM accounts a
              LEFT JOIN players p ON p.account_id = a.id
             WHERE a.username NOT LIKE 'steam_%'
             ORDER BY a.id ASC
            """
        ).fetchall()
        return [dict(r) for r in rows]

    def update_player_avatar(
        self,
        pid: int,
        avatar_data: str,
        avatar_md5: str,
        avatar_data_size: int = 0,
    ) -> None:
        self._conn.execute(
            "UPDATE players SET avatar_data = ?, avatar_data_size = ?, avatar_md5 = ? WHERE pid = ?",
            (avatar_data, int(avatar_data_size), avatar_md5, pid),
        )
        self._conn.commit()

    # --- Lobbies & Rooms ---

    def join_lobby(self, lobby_id: int, pid: int) -> None:
        self.leave_all_lobbies(pid)
        self.lobby_members.setdefault(lobby_id, set()).add(pid)

    def leave_all_lobbies(self, pid: int) -> None:
        for members in self.lobby_members.values():
            members.discard(pid)

    def lobby_player_count(self, lobby_id: int) -> int:
        return len(self.lobby_members.get(lobby_id, set()))

    def create_room(
        self,
        lobby_id: int,
        owner_pid: int,
        name: str,
        match_type: str = "PL_VS_PL",
        max_players: int = 2,
        password: str = "",
    ) -> RoomRecord:
        self.leave_room(owner_pid)
        rid = self._next_room_id
        self._next_room_id += 1
        room = RoomRecord(
            room_id=rid,
            lobby_id=lobby_id,
            owner_pid=owner_pid,
            name=name or f"Room {rid}",
            match_type=match_type,
            max_players=max(2, min(max_players, 22)),
            password=password,
            members=[owner_pid],
        )
        self.rooms[rid] = room
        return room

    def join_room(self, room_id: int, pid: int, password: str = "") -> tuple[bool, str]:
        room = self.rooms.get(room_id)
        if not room:
            return False, "ERR_ROOMNOTEXIST"
        if room.password and room.password != password:
            return False, "ERR_INVALID_PASSWORD"
        if pid in room.members:
            return True, "NOERR"
        if len(room.members) >= room.max_players:
            return False, "ERR_ROOMISFULL"
        self.leave_room(pid)
        room.members.append(pid)
        return True, "NOERR"

    def leave_room(self, pid: int) -> None:
        empty: list[int] = []
        for rid, room in self.rooms.items():
            if pid in room.members:
                room.members.remove(pid)
                if not room.members:
                    empty.append(rid)
                elif room.owner_pid == pid:
                    room.owner_pid = room.members[0]
        for rid in empty:
            self.rooms.pop(rid, None)

    def get_room_for_player(self, pid: int) -> RoomRecord | None:
        for room in self.rooms.values():
            if pid in room.members:
                return room
        return None

    def get_rooms_in_lobby(self, lobby_id: int) -> list[RoomRecord]:
        return [r for r in self.rooms.values() if r.lobby_id == lobby_id]

    def get_room_by_id(self, room_id: int) -> RoomRecord | None:
        return self.rooms.get(room_id)
