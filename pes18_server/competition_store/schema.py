"""SQLite schema initialization and default seeding for Online Competitions (COMPLG)."""

from __future__ import annotations

import sqlite3
import time
from typing import Any

from .constants import COMPETITION_TEMPLATES

_COMPETITION_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS competitions (
    compe_id INTEGER PRIMARY KEY AUTOINCREMENT,
    compe_mode TEXT NOT NULL DEFAULT 'NORMAL',
    compe_kind TEXT NOT NULL DEFAULT 'WEPES_CLUB_OPEN',
    compe_license TEXT NOT NULL DEFAULT 'NO_LICENSE',
    compe_name TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    use_national TEXT NOT NULL DEFAULT 'YES',
    use_club TEXT NOT NULL DEFAULT 'YES',
    gametime_pre TEXT NOT NULL DEFAULT 'TIME_10',
    gametime_playoff TEXT NOT NULL DEFAULT 'TIME_10',
    gametime_final TEXT NOT NULL DEFAULT 'TIME_10',
    condition TEXT NOT NULL DEFAULT 'NORMAL',
    player_capacity INTEGER NOT NULL DEFAULT 100,
    duration_minutes INTEGER NOT NULL DEFAULT 60,
    is_coach_mode TEXT NOT NULL DEFAULT 'NO',
    is_random_selection TEXT NOT NULL DEFAULT 'NO',
    is_e_sports TEXT NOT NULL DEFAULT 'NO',
    is_equalization TEXT NOT NULL DEFAULT 'NO',
    enabled INTEGER NOT NULL DEFAULT 1,
    updated_at INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS comp_entries (
    compe_id INTEGER NOT NULL,
    pid INTEGER NOT NULL,
    team_id INTEGER NOT NULL DEFAULT 0,
    team_name TEXT NOT NULL DEFAULT '',
    member_json TEXT NOT NULL DEFAULT '[]',
    joined_at INTEGER NOT NULL,
    win_count INTEGER NOT NULL DEFAULT 0,
    lose_count INTEGER NOT NULL DEFAULT 0,
    draw_count INTEGER NOT NULL DEFAULT 0,
    point INTEGER NOT NULL DEFAULT 0,
    score INTEGER NOT NULL DEFAULT 0,
    loss INTEGER NOT NULL DEFAULT 0,
    continuous_win INTEGER NOT NULL DEFAULT 0,
    updated_at INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (compe_id, pid)
);

CREATE TABLE IF NOT EXISTS comp_matches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    compe_id INTEGER NOT NULL,
    played_at INTEGER NOT NULL,
    home_pid INTEGER NOT NULL,
    away_pid INTEGER NOT NULL,
    home_team_id INTEGER NOT NULL DEFAULT 0,
    home_team_name TEXT NOT NULL DEFAULT '',
    away_team_id INTEGER NOT NULL DEFAULT 0,
    away_team_name TEXT NOT NULL DEFAULT '',
    home_score INTEGER NOT NULL DEFAULT 0,
    away_score INTEGER NOT NULL DEFAULT 0,
    home_pk INTEGER NOT NULL DEFAULT 0,
    away_pk INTEGER NOT NULL DEFAULT 0,
    winner_side TEXT NOT NULL DEFAULT 'WINNER_NONE',
    gameend_reason TEXT NOT NULL DEFAULT 'NORMAL_END'
);

CREATE TABLE IF NOT EXISTS comp_assets (
    compe_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    filename TEXT NOT NULL UNIQUE,
    png_data BLOB NOT NULL,
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (compe_id, kind)
);

CREATE TABLE IF NOT EXISTS comp_playoffs (
    compe_id INTEGER PRIMARY KEY,
    phase TEXT NOT NULL DEFAULT 'QUALIFIER',
    current_round INTEGER NOT NULL DEFAULT 0,
    round_start_time INTEGER NOT NULL DEFAULT 0,
    bracket_json TEXT NOT NULL DEFAULT '{}',
    updated_at INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_comp_entries_pid
    ON comp_entries(pid);
CREATE INDEX IF NOT EXISTS idx_comp_matches_compe
    ON comp_matches(compe_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_comp_assets_filename
    ON comp_assets(filename);
"""


class CompetitionSchemaMixin:
    """Initializes competition SQLite tables, default seeds, and in-memory state.

    Expects on `self`:
      - `self._conn`: sqlite3.Connection
      - `self._migrate_asset_filenames()` (from CompetitionAssetsMixin)
    """

    _conn: sqlite3.Connection
    comp_watchers: dict[int, set[int]]
    comp_active_matches: dict[int, dict[int, dict[str, Any]]]
    comp_windows: dict[int, tuple[int, int]]
    comp_playoff_ready: dict[tuple[int, int], set[int]]

    def _init_competition_schema(self) -> None:
        self.comp_watchers = {}
        self.comp_active_matches = {}
        self.comp_windows = {}
        self.comp_playoff_ready = {}
        self._conn.executescript(_COMPETITION_SCHEMA_SQL)
        self._seed_default_competitions()
        self._migrate_asset_filenames()
        self._conn.commit()

    def _seed_default_competitions(self) -> None:
        row = self._conn.execute("SELECT COUNT(*) AS cnt FROM competitions").fetchone()
        has_any = bool(row and int(row["cnt"]) > 0)
        mc_row = self._conn.execute(
            "SELECT COUNT(*) AS cnt FROM competitions WHERE compe_mode = 'MYCLUB'"
        ).fetchone()
        has_myclub = bool(mc_row and int(mc_row["cnt"]) > 0)
        if has_any and has_myclub:
            return
        now = int(time.time())
        for tpl in COMPETITION_TEMPLATES:
            if has_any and str(tpl["compe_mode"]) != "MYCLUB":
                continue
            gt = list(tpl["gametime"])
            self._conn.execute(
                """
                INSERT OR IGNORE INTO competitions (
                    compe_id, compe_mode, compe_kind, compe_license, compe_name,
                    category, use_national, use_club,
                    gametime_pre, gametime_playoff, gametime_final,
                    condition, player_capacity, duration_minutes,
                    is_coach_mode, is_random_selection, is_e_sports, is_equalization,
                    enabled, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(tpl["compe_id"]),
                    str(tpl["compe_mode"]),
                    str(tpl["compe_kind"]),
                    str(tpl["compe_license"]),
                    str(tpl["compe_name"]),
                    str(tpl["category"]),
                    str(tpl["use_national"]),
                    str(tpl["use_club"]),
                    str(gt[0]),
                    str(gt[1]),
                    str(gt[2]),
                    str(tpl["condition"]),
                    int(tpl["player_capacity"]),
                    int(tpl.get("duration_minutes", 60)),
                    str(tpl["is_coach_mode"]),
                    str(tpl["is_random_selection"]),
                    str(tpl["is_e_sports"]),
                    str(tpl["is_equalization"]),
                    int(tpl.get("enabled", 1)),
                    now,
                ),
            )

    def clear_competition_store(self) -> None:
        if hasattr(self, "comp_watchers"):
            self.comp_watchers.clear()
        if hasattr(self, "comp_active_matches"):
            self.comp_active_matches.clear()
        if hasattr(self, "comp_windows"):
            self.comp_windows.clear()
        if hasattr(self, "comp_playoff_ready"):
            self.comp_playoff_ready.clear()
