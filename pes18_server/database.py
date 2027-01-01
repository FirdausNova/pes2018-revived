"""SQLite persistence layer for PES 2018 Revived private server."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from .store.account_auth_store import AccountAuthStoreMixin
from .store.account_store import AccountStoreMixin
from .store.avatar_store import AvatarStoreMixin
from .competition_store import CompetitionStoreMixin
from .store.coop_store import CoopStoreMixin
from .store.division_store import DivisionStoreMixin
from .store.dmm_store import DmmStoreMixin
from .store.info_store import InfoStoreMixin
from .store.launcher_link_store import LauncherLinkStoreMixin
from .store.match_store import MatchStoreMixin
from .models import AccountRecord, MatchRecord, PlayerRecord, RoomRecord
from .myclub_store import MyClubStoreMixin
from .pesleague_store import PesLeagueStoreMixin
from .store.room_store import RoomStoreMixin
from .steam_id import SteamLinkStoreMixin
from .store.teamplay_store import TeamPlayStoreMixin
from .store.web_auth_store import WebAuthStoreMixin

__all__ = ["AccountRecord", "MatchRecord", "PlayerRecord", "RoomRecord", "Database"]

_CORE_SCHEMA_DDL = """
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    steam_id TEXT DEFAULT '',
    password_hash TEXT DEFAULT '',
    role TEXT NOT NULL DEFAULT 'player',
    password_updated_at INTEGER NOT NULL DEFAULT 0,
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

CREATE TABLE IF NOT EXISTS player_gameplans (
    pid INTEGER NOT NULL,
    mode TEXT NOT NULL,
    gameplan_data_size INTEGER NOT NULL DEFAULT 0,
    gameplan_data TEXT NOT NULL DEFAULT '',
    updated_at INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (pid, mode)
);
"""

_ACCOUNT_MIGRATION_COLS = {
    "password_hash": "TEXT DEFAULT ''",
    "role": "TEXT NOT NULL DEFAULT 'player'",
    "password_updated_at": "INTEGER NOT NULL DEFAULT 0",
    "language": "TEXT DEFAULT 'en'",
    "psid_high": "INTEGER NOT NULL DEFAULT 0",
    "psid_low": "INTEGER NOT NULL DEFAULT 0",
    "xb1_device_id": "TEXT DEFAULT ''",
    "last_login_at": "INTEGER NOT NULL DEFAULT 0",
}

_PLAYER_MIGRATION_COLS = {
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
}


class Database(
    AccountStoreMixin,
    AccountAuthStoreMixin,
    AvatarStoreMixin,
    SteamLinkStoreMixin,
    LauncherLinkStoreMixin,
    RoomStoreMixin,
    MatchStoreMixin,
    DivisionStoreMixin,
    CoopStoreMixin,
    CompetitionStoreMixin,
    PesLeagueStoreMixin,
    InfoStoreMixin,
    DmmStoreMixin,
    MyClubStoreMixin,
    TeamPlayStoreMixin,
    WebAuthStoreMixin,
):
    """SQLite persistence for accounts, players, and mode domain stores."""

    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()
        self._init_match_schema()
        self._init_division_schema()
        self._init_coop_schema()
        self._init_competition_schema()
        self._init_pesleague_schema()
        self._init_info_schema()
        self._init_dmm_schema()
        self._init_myclub_schema()
        self._init_teamplay_schema()
        self._init_web_auth_schema()
        self._init_admin_auth_schema()
        self._init_avatar_schema()
        self._init_launcher_link_schema()
        self._init_room_store()

    def _ensure_columns(self, table: str, columns: dict[str, str]) -> None:
        existing = {
            str(r["name"])
            for r in self._conn.execute(f"PRAGMA table_info({table})").fetchall()
        }
        for col, ddl in columns.items():
            if col not in existing:
                self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")

    def _init_schema(self) -> None:
        self._conn.cursor().executescript(_CORE_SCHEMA_DDL)
        self._ensure_columns("accounts", _ACCOUNT_MIGRATION_COLS)
        self._ensure_columns("players", _PLAYER_MIGRATION_COLS)
        self._conn.commit()

    def close(self) -> None:
        self.clear_room_store()
        self.clear_coop_store()
        self.clear_competition_store()
        self._conn.close()
