"""Versioned SQLite schema and migration runner for PES 2018 myClub."""

from __future__ import annotations

import sqlite3
import time

from .constants import (
    CONTRACT_MINUTES_PER_MATCH,
    DEFAULT_COACH_ADAPTABILITY_RATE,
    MYCLUB_SCHEMA_VERSION,
    STARTER_ITEMS,
)
from .recruit_pool import MARKET_AGENTS, STARTER_OWNED_AGENTS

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
    adaptability INTEGER NOT NULL DEFAULT 75,
    adaptability_rate INTEGER NOT NULL DEFAULT 100000
);

CREATE TABLE IF NOT EXISTS myclub_squads (
    squad_id INTEGER PRIMARY KEY AUTOINCREMENT,
    pid INTEGER NOT NULL,
    name TEXT NOT NULL DEFAULT 'Squad 1',
    coach_unique_id INTEGER NOT NULL DEFAULT 0,
    coach_unique_ids_json TEXT NOT NULL DEFAULT '',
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

CREATE TABLE IF NOT EXISTS myclub_items (
    pid INTEGER NOT NULL,
    item_type TEXT NOT NULL,
    item_variation TEXT NOT NULL DEFAULT 'NONE',
    item_effect_arg INTEGER NOT NULL DEFAULT 0,
    count INTEGER NOT NULL DEFAULT 0,
    pes_point_price INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (pid, item_type, item_variation)
);

CREATE TABLE IF NOT EXISTS myclub_staff (
    staff_id INTEGER PRIMARY KEY AUTOINCREMENT,
    pid INTEGER NOT NULL,
    gameplayer_id INTEGER NOT NULL,
    gameplayer_level INTEGER NOT NULL DEFAULT 1,
    registered_position TEXT NOT NULL DEFAULT 'CMF',
    position_json TEXT NOT NULL DEFAULT '[]',
    stronger_foot TEXT NOT NULL DEFAULT 'STRONGER_FOOT_RIGHT',
    overall INTEGER NOT NULL DEFAULT 65,
    ability_json TEXT NOT NULL DEFAULT '[]',
    play_style TEXT NOT NULL DEFAULT 'PLAY_STYLE_NONE',
    nation_id INTEGER NOT NULL DEFAULT 0,
    club_team_id INTEGER NOT NULL DEFAULT 0,
    base_exp INTEGER NOT NULL DEFAULT 1200
);

CREATE TABLE IF NOT EXISTS myclub_player_numbers (
    pid INTEGER NOT NULL,
    player_id INTEGER NOT NULL,
    number INTEGER NOT NULL,
    PRIMARY KEY (pid, player_id)
);

CREATE TABLE IF NOT EXISTS myclub_profile_extras (
    pid INTEGER PRIMARY KEY,
    commentary_id INTEGER NOT NULL DEFAULT 0,
    hometown_nation_id INTEGER NOT NULL DEFAULT 0,
    hometown_label TEXT NOT NULL DEFAULT '',
    hometown_name TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS myclub_owned_agents (
    pid INTEGER NOT NULL,
    agent_id INTEGER NOT NULL,
    agent_type TEXT NOT NULL DEFAULT 'SCOUT',
    skill TEXT NOT NULL DEFAULT 'SPECIAL',
    grade INTEGER NOT NULL DEFAULT 3,
    team_id INTEGER NOT NULL DEFAULT 0,
    nation_id INTEGER NOT NULL DEFAULT 0,
    count INTEGER NOT NULL DEFAULT 1,
    target_level INTEGER NOT NULL DEFAULT 1,
    name TEXT NOT NULL DEFAULT '',
    sell_gp INTEGER NOT NULL DEFAULT 0,
    bgm_id INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (pid, agent_id, agent_type, skill, grade, team_id, nation_id)
);

CREATE TABLE IF NOT EXISTS myclub_agent_usage (
    pid INTEGER NOT NULL,
    agent_id INTEGER NOT NULL,
    use_count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (pid, agent_id)
);

CREATE TABLE IF NOT EXISTS myclub_rental_players (
    pid INTEGER NOT NULL,
    gameplayer_id INTEGER NOT NULL,
    contract_term INTEGER NOT NULL DEFAULT 900,
    rented_at INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (pid, gameplayer_id)
);

CREATE TABLE IF NOT EXISTS myclub_auctions (
    product_id INTEGER PRIMARY KEY AUTOINCREMENT,
    scout_id INTEGER NOT NULL,
    skill TEXT NOT NULL,
    grade INTEGER NOT NULL,
    team_id INTEGER NOT NULL DEFAULT 0,
    nation_id INTEGER NOT NULL DEFAULT 0,
    price_start INTEGER NOT NULL DEFAULT 1000,
    price_now INTEGER NOT NULL DEFAULT 1000,
    second_price INTEGER NOT NULL DEFAULT 0,
    third_price INTEGER NOT NULL DEFAULT 0,
    bid_num INTEGER NOT NULL DEFAULT 0,
    highest_bidder_pid INTEGER NOT NULL DEFAULT 0,
    start_time INTEGER NOT NULL,
    end_time INTEGER NOT NULL,
    finalround_end_time INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'OPEN',
    updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS myclub_auction_bids (
    product_id INTEGER NOT NULL,
    pid INTEGER NOT NULL,
    bid_gp INTEGER NOT NULL DEFAULT 0,
    reservation_gp INTEGER NOT NULL DEFAULT 0,
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (product_id, pid)
);

CREATE TABLE IF NOT EXISTS myclub_auction_watch (
    pid INTEGER NOT NULL,
    product_id INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    PRIMARY KEY (pid, product_id)
);

CREATE TABLE IF NOT EXISTS myclub_auction_wish (
    wishlist_id INTEGER PRIMARY KEY AUTOINCREMENT,
    pid INTEGER NOT NULL,
    skill TEXT NOT NULL,
    grade INTEGER NOT NULL,
    team_id INTEGER NOT NULL DEFAULT 0,
    nation_id INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS myclub_auction_refunds (
    refund_id INTEGER PRIMARY KEY AUTOINCREMENT,
    pid INTEGER NOT NULL,
    product_id INTEGER NOT NULL,
    amount_gp INTEGER NOT NULL,
    claimed INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS myclub_custom_agents (
    agent_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    gp INTEGER NOT NULL DEFAULT 10000,
    pes_point INTEGER NOT NULL DEFAULT 250,
    target_level INTEGER NOT NULL DEFAULT 30,
    limit_count INTEGER NOT NULL DEFAULT 0,
    bgm_id INTEGER NOT NULL DEFAULT 1,
    pos_filter TEXT NOT NULL DEFAULT '',
    min_rarity INTEGER NOT NULL DEFAULT 0,
    max_rarity INTEGER NOT NULL DEFAULT 4,
    league_filter TEXT NOT NULL DEFAULT '',
    team_id INTEGER NOT NULL DEFAULT 0,
    team_ids TEXT NOT NULL DEFAULT '',
    nation_id INTEGER NOT NULL DEFAULT 0,
    player_ids TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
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
                if current < 3:
                    self._migrate_myclub_v3(now)
                if current < 4:
                    self._migrate_myclub_v4(now)
                if current < 5:
                    self._migrate_myclub_v5(now)
                if current < 6:
                    self._migrate_myclub_v6(now)

    def _migrate_myclub_v3(self, now: int) -> None:
        """v3: add coach adaptability_rate, multi-coach squad slots, items, staff & extras."""
        c_cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(myclub_coaches)").fetchall()}
        if "adaptability_rate" not in c_cols:
            self._conn.execute(
                f"ALTER TABLE myclub_coaches ADD COLUMN adaptability_rate INTEGER NOT NULL DEFAULT {DEFAULT_COACH_ADAPTABILITY_RATE}"
            )
        s_cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(myclub_squads)").fetchall()}
        if "coach_unique_ids_json" not in s_cols:
            self._conn.execute(
                "ALTER TABLE myclub_squads ADD COLUMN coach_unique_ids_json TEXT NOT NULL DEFAULT ''"
            )
        for row in self._conn.execute("SELECT pid FROM myclub_profiles").fetchall():
            pid = int(row["pid"])
            for itype, ivar, earg, cnt, price in STARTER_ITEMS:
                self._conn.execute(
                    """
                    INSERT OR IGNORE INTO myclub_items
                        (pid, item_type, item_variation, item_effect_arg, count, pes_point_price)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (pid, itype, ivar, earg, cnt, price),
                )
        self._conn.execute(
            "INSERT OR REPLACE INTO myclub_schema_version (version, applied_at) VALUES (3, ?)",
            (now,),
        )

    def _migrate_myclub_v4(self, now: int) -> None:
        """v4: seed starter Scouts + welcome Special Agent ticket for existing accounts."""
        for row in self._conn.execute("SELECT pid FROM myclub_profiles").fetchall():
            pid = int(row["pid"])
            for ag in STARTER_OWNED_AGENTS:
                self._conn.execute(
                    """
                    INSERT OR IGNORE INTO myclub_owned_agents
                        (pid, agent_id, agent_type, skill, grade, team_id, nation_id,
                         count, target_level, name, sell_gp, bgm_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                    """,
                    (
                        pid, int(ag["agent_id"]), str(ag["type"]), str(ag["skill"]),
                        int(ag["grade"]), int(ag["team_id"]), int(ag["nation_id"]),
                        int(ag["count"]), int(ag["target_level"]), str(ag["name"]),
                        int(ag["sell_gp"]),
                    ),
                )
        self._conn.execute(
            "INSERT OR REPLACE INTO myclub_schema_version (version, applied_at) VALUES (4, ?)",
            (now,),
        )

    def _migrate_myclub_v5(self, now: int) -> None:
        """v5: seed default Special Agents (2001..2003) into editable myclub_custom_agents table."""
        for ag in MARKET_AGENTS:
            if ag.get("type") != "SPECIAL":
                continue
            leagues = ",".join(ag.get("league_filter") or ())
            self._conn.execute(
                """
                INSERT OR IGNORE INTO myclub_custom_agents
                    (agent_id, name, gp, pes_point, target_level, limit_count, bgm_id,
                     pos_filter, min_rarity, max_rarity, league_filter, team_id, nation_id,
                     enabled, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 4, ?, 0, 0, 1, ?, ?)
                """,
                (
                    int(ag["agent_id"]), str(ag["name"]), int(ag["gp"]), int(ag["pes_point"]),
                    int(ag["target_level"]), int(ag.get("limit_count") or 0), int(ag.get("bgm_id") or 1),
                    str(ag.get("pos_filter") or ""), int(ag.get("min_rarity") or 0), leagues,
                    now, now,
                ),
            )
        self._conn.execute(
            "INSERT OR REPLACE INTO myclub_schema_version (version, applied_at) VALUES (5, ?)",
            (now,),
        )

    def _migrate_myclub_v6(self, now: int) -> None:
        """v6: add multi-club (team_ids CSV) and custom player list (player_ids CSV) columns."""
        cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(myclub_custom_agents)").fetchall()}
        if "team_ids" not in cols:
            self._conn.execute("ALTER TABLE myclub_custom_agents ADD COLUMN team_ids TEXT NOT NULL DEFAULT ''")
        if "player_ids" not in cols:
            self._conn.execute("ALTER TABLE myclub_custom_agents ADD COLUMN player_ids TEXT NOT NULL DEFAULT ''")
        self._conn.execute(
            "INSERT OR REPLACE INTO myclub_schema_version (version, applied_at) VALUES (6, ?)",
            (now,),
        )
