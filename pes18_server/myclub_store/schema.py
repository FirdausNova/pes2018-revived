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
from .schema_ddl import MYCLUB_SCHEMA_DDL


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
        self._conn.executescript(MYCLUB_SCHEMA_DDL)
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
                if current < 7:
                    self._migrate_myclub_v7(now)
                if current < 8:
                    self._migrate_myclub_v8(now)
                if current < 9:
                    self._migrate_myclub_v9(now)
                if current < 10:
                    self._migrate_myclub_v10(now)
                if current < 11:
                    self._migrate_myclub_v11(now)
                if current < 12:
                    self._migrate_myclub_v12(now)
                if current < 13:
                    self._migrate_myclub_v13(now)
                if current < 14:
                    self._migrate_myclub_v14(now)
                if current < 15:
                    self._migrate_myclub_v15(now)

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

    def _migrate_myclub_v7(self, now: int) -> None:
        """v7: record Phase 4a myclub_vscom_state migration (table created via MYCLUB_SCHEMA_DDL)."""
        self._conn.execute(
            "INSERT OR REPLACE INTO myclub_schema_version (version, applied_at) VALUES (7, ?)",
            (now,),
        )

    def _migrate_myclub_v8(self, now: int) -> None:
        """v8: add Phase 4b player affinity, coach norma points, last_exp_json & match dedup."""
        p_cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(myclub_players)").fetchall()}
        if "affinity" not in p_cols:
            self._conn.execute("ALTER TABLE myclub_players ADD COLUMN affinity INTEGER NOT NULL DEFAULT 80")
        c_cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(myclub_coaches)").fetchall()}
        for col in ("current_point_division", "current_point_sim", "current_point_vscom"):
            if col not in c_cols:
                self._conn.execute(f"ALTER TABLE myclub_coaches ADD COLUMN {col} INTEGER NOT NULL DEFAULT 0")
        v_cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(myclub_vscom_state)").fetchall()}
        if "last_exp_json" not in v_cols:
            self._conn.execute("ALTER TABLE myclub_vscom_state ADD COLUMN last_exp_json TEXT NOT NULL DEFAULT ''")
        self._conn.execute(
            "INSERT OR REPLACE INTO myclub_schema_version (version, applied_at) VALUES (8, ?)",
            (now,),
        )

    def _migrate_myclub_v9(self, now: int) -> None:
        """v9: seed Phase 4c VS COM Challenge Cup (COMPEV) catalog."""
        self._seed_compev_catalog_in_tx(now)
        self._conn.execute(
            "INSERT OR REPLACE INTO myclub_schema_version (version, applied_at) VALUES (9, ?)",
            (now,),
        )

    def _migrate_myclub_v10(self, now: int) -> None:
        """v10: record Phase 4d myClub Divisions (1v1 & SIM) & match ratings tables."""
        self._conn.execute(
            "INSERT OR REPLACE INTO myclub_schema_version (version, applied_at) VALUES (10, ?)",
            (now,),
        )

    def _migrate_myclub_v11(self, now: int) -> None:
        """v11: add Phase 4e achievements & auction wishlist priority column."""
        w_cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(myclub_auction_wish)").fetchall()}
        if "priority" not in w_cols:
            self._conn.execute("ALTER TABLE myclub_auction_wish ADD COLUMN priority INTEGER NOT NULL DEFAULT 0")
        self._conn.execute(
            "INSERT OR REPLACE INTO myclub_schema_version (version, applied_at) VALUES (11, ?)",
            (now,),
        )

    def _migrate_myclub_v12(self, now: int) -> None:
        """v12: seed Online Challenge Cups (5101..5102) & backfill pre-v12 COMPEV matches into `matches`."""
        import json as _json

        self._seed_compev_catalog_in_tx(now)
        rows = self._conn.execute(
            """
            SELECT e.pid, e.match_history_json, e.updated_at, COALESCE(m.team_name, 'myClub') AS team_name,
                   COALESCE(m.base_team_id, 108) AS base_team_id
            FROM myclub_compev_entries e
            LEFT JOIN myclub_profiles m ON m.pid = e.pid
            """
        ).fetchall()
        for r in rows:
            pid = int(r["pid"])
            has_vscom = self._conn.execute(
                "SELECT 1 FROM matches WHERE home_pid = ? AND match_category = 'VSCOM' LIMIT 1", (pid,)
            ).fetchone()
            if has_vscom is not None:
                continue
            try:
                hist = _json.loads(r["match_history_json"] or "[]")
            except _json.JSONDecodeError:
                hist = []
            for idx, h in enumerate(hist, start=1):
                wl = str(h.get("win_lose") or "WIN").upper()
                ws = "WINNER_HOME" if wl == "WIN" else ("WINNER_AWAY" if wl == "LOSE" else "WINNER_NONE")
                self._insert_match_row((
                    f"vscom_legacy_{pid}_{idx}", 0, int(r["updated_at"] or now), pid, 0,
                    str(r["team_name"]), str(h.get("enemy_name") or "COM"),
                    int(r["base_team_id"]), int(h.get("enemy_team_id") or 101),
                    int(h.get("home_score") or 0), int(h.get("away_score") or 0), 0, 0,
                    ws, "NORMAL_END", "VSCOM", 400, 400, 400, 400,
                ))
        self._conn.execute(
            "INSERT OR REPLACE INTO myclub_schema_version (version, applied_at) VALUES (12, ?)",
            (now,),
        )

    def _migrate_myclub_v13(self, now: int) -> None:
        """v13: record myclub_login_bonus table creation (via MYCLUB_SCHEMA_DDL)."""
        self._conn.execute(
            "INSERT OR REPLACE INTO myclub_schema_version (version, applied_at) VALUES (13, ?)",
            (now,),
        )

    def _migrate_myclub_v14(self, now: int) -> None:
        """v14: rebalance Challenge Cup GP rewards to authentic PES 2018 scale & unstick looped tutorials."""
        from .compev_catalog import DEFAULT_COMPEV_CUPS

        for c in DEFAULT_COMPEV_CUPS:
            self._conn.execute(
                "UPDATE myclub_compev_catalog SET first_reward_gp = ?, repeat_reward_gp = ?, updated_at = ? WHERE compe_id = ?",
                (int(c["first_reward_gp"]), int(c["repeat_reward_gp"]), now, int(c["compe_id"])),
            )
        self._conn.execute(
            "INSERT OR REPLACE INTO myclub_schema_version (version, applied_at) VALUES (14, ?)",
            (now,),
        )

    def _migrate_myclub_v15(self, now: int) -> None:
        """v15: add myclub_inbox.payload_json for Special Agent, Top Agent, Scout & Item inbox gifts."""
        cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(myclub_inbox)").fetchall()}
        if "payload_json" not in cols:
            self._conn.execute("ALTER TABLE myclub_inbox ADD COLUMN payload_json TEXT NOT NULL DEFAULT '{}'")
        self._conn.execute(
            "INSERT OR REPLACE INTO myclub_schema_version (version, applied_at) VALUES (15, ?)",
            (now,),
        )
