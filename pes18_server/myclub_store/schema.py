"""Versioned SQLite schema and migration runner for PES 2018 myClub."""

from __future__ import annotations

import sqlite3
import time

from .constants import CONTRACT_MINUTES_PER_MATCH, MYCLUB_SCHEMA_VERSION

_SCHEMA_V1_DDL = """
CREATE TABLE IF NOT EXISTS myclub_schema_version (
    version INTEGER PRIMARY KEY,
    applied_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS myclub_profiles (
    pid INTEGER PRIMARY KEY,
    gp INTEGER NOT NULL DEFAULT 10000,
    pes_point INTEGER NOT NULL DEFAULT 250,
    progress_status TEXT NOT NULL DEFAULT 'PROGRESS_CONTINUE_MYCLUB',
    team_name TEXT NOT NULL DEFAULT 'PES 18 Revived FC',
    team_name_short TEXT NOT NULL DEFAULT 'REV',
    base_team_id INTEGER NOT NULL DEFAULT 108,
    main_squad_id INTEGER NOT NULL DEFAULT 0,
    cloud_squad_id INTEGER NOT NULL DEFAULT 0,
    player_slot_max INTEGER NOT NULL DEFAULT 50,
    scout_slot_max INTEGER NOT NULL DEFAULT 50,
    total_get_player_num INTEGER NOT NULL DEFAULT 18,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS myclub_economy_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pid INTEGER NOT NULL,
    delta_gp INTEGER NOT NULL DEFAULT 0,
    delta_coins INTEGER NOT NULL DEFAULT 0,
    reason TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS myclub_players (
    pid INTEGER NOT NULL,
    gameplayer_id INTEGER NOT NULL,
    level INTEGER NOT NULL DEFAULT 1,
    level_limit INTEGER NOT NULL DEFAULT 30,
    exp_total INTEGER NOT NULL DEFAULT 0,
    contract_term INTEGER NOT NULL DEFAULT 900,
    tiredness INTEGER NOT NULL DEFAULT 0,
    uniform_number INTEGER NOT NULL DEFAULT 1,
    games INTEGER NOT NULL DEFAULT 0,
    goals INTEGER NOT NULL DEFAULT 0,
    assists INTEGER NOT NULL DEFAULT 0,
    is_protected INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (pid, gameplayer_id)
);

CREATE TABLE IF NOT EXISTS myclub_coaches (
    coach_unique_id INTEGER PRIMARY KEY AUTOINCREMENT,
    pid INTEGER NOT NULL,
    coach_id INTEGER NOT NULL,
    contract_term INTEGER NOT NULL DEFAULT 25,
    management INTEGER NOT NULL DEFAULT 420,
    adaptability INTEGER NOT NULL DEFAULT 75
);

CREATE TABLE IF NOT EXISTS myclub_squads (
    squad_id INTEGER PRIMARY KEY AUTOINCREMENT,
    pid INTEGER NOT NULL,
    name TEXT NOT NULL DEFAULT 'Squad 1',
    coach_unique_id INTEGER NOT NULL DEFAULT 0,
    member_ids_json TEXT NOT NULL DEFAULT '[]',
    gameplan_data TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS myclub_inbox (
    present_id INTEGER PRIMARY KEY AUTOINCREMENT,
    pid INTEGER NOT NULL,
    title TEXT NOT NULL,
    item_type TEXT NOT NULL DEFAULT 'GP',
    amount INTEGER NOT NULL DEFAULT 0,
    claimed INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);
"""


class MyClubSchemaMixin:
    """Initializes and migrates versioned myClub SQLite tables.

    Expects on `self` (provided by Database):
      - `self._conn`: sqlite3.Connection
    """

    _conn: sqlite3.Connection

    def get_myclub_schema_version(self) -> int:
        row = self._conn.execute(
            "SELECT MAX(version) AS ver FROM myclub_schema_version"
        ).fetchone()
        return int(row["ver"]) if row and row["ver"] is not None else 0

    def _init_myclub_schema(self) -> None:
        self._conn.executescript(_SCHEMA_V1_DDL)
        current = self.get_myclub_schema_version()
        if current < MYCLUB_SCHEMA_VERSION:
            now = int(time.time())
            with self._conn:
                if current < 1:
                    self._conn.execute(
                        "INSERT OR REPLACE INTO myclub_schema_version (version, applied_at) VALUES (1, ?)",
                        (now,),
                    )
                if current < 2:
                    # v2: player contract_term uses minutes (90 = 1 match; PES2018.exe 0x140DFF64A)
                    self._conn.execute(
                        """
                        UPDATE myclub_players
                        SET contract_term = contract_term * ?
                        WHERE contract_term > 0 AND contract_term < ?
                        """,
                        (CONTRACT_MINUTES_PER_MATCH, CONTRACT_MINUTES_PER_MATCH),
                    )
                    self._conn.execute(
                        "INSERT OR REPLACE INTO myclub_schema_version (version, applied_at) VALUES (2, ?)",
                        (now,),
                    )
