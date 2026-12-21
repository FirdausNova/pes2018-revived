"""Server-authoritative transactional economy and inbox operations for myClub."""

from __future__ import annotations

import json
import random
import sqlite3
import time
from typing import Any

from .constants import (
    DEFAULT_BASE_TEAM_ID,
    DEFAULT_COACH_ADAPTABILITY_RATE,
    DEFAULT_MYCLUB_COINS,
    DEFAULT_MYCLUB_GP,
    DEFAULT_PLAYER_CONTRACT_TERM,
    DEFAULT_PLAYER_SLOT_MAX,
    DEFAULT_SCOUT_SLOT_MAX,
    STARTER_COACH_IDS,
    STARTER_GK_IDS,
    STARTER_ITEMS,
    STARTER_OUTFIELD_IDS,
    WELCOME_INBOX_GP,
)
from .recruit_pool import STARTER_OWNED_AGENTS


def deterministic_starter_selection(pid: int) -> tuple[int, list[int]]:
    """Return a reproducible (coach_id, 22-player gameplayer_ids) tuple seeded from pid.

    First 18 players (2 GKs + 16 outfielders) form Squad 1; remaining 4 (1 GK + 3 outfielders)
    start as club Reserves so Release, Convert to Trainer, and Reserve swaps work immediately.
    """
    rng = random.Random((int(pid) * 2654435761) & 0xFFFFFFFF)
    coach_id = STARTER_COACH_IDS[int(pid) % len(STARTER_COACH_IDS)]
    gks = list(STARTER_GK_IDS)
    outfield = list(STARTER_OUTFIELD_IDS)
    rng.shuffle(gks)
    rng.shuffle(outfield)
    # 18 squad players (2 GKs + 16 outfield) + 4 reserves (1 GK + 3 outfield) = 22 total
    player_ids = gks[:2] + outfield[:16] + gks[2:3] + outfield[16:19]
    return coach_id, player_ids


class MyClubEconomyMixin:
    """Atomic GP/Coins ledger, profile provisioning, and inbox claims for myClub.

    Expects on `self` (provided by Database):
      - `self._conn`: sqlite3.Connection
    """

    _conn: sqlite3.Connection

    def _insert_starter_rows(
        self,
        pid: int,
        team_name: str,
        short_name: str,
        start_gp: int,
        start_coins: int,
        now: int,
    ) -> None:
        coach_id, player_ids = deterministic_starter_selection(pid)
        cur_c = self._conn.execute(
            """
            INSERT INTO myclub_coaches (pid, coach_id, contract_term, management, adaptability, adaptability_rate)
            VALUES (?, ?, 25, 420, 75, ?)
            """,
            (pid, coach_id, DEFAULT_COACH_ADAPTABILITY_RATE),
        )
        coach_uid = int(cur_c.lastrowid or 1)
        for idx, gp_id in enumerate(player_ids, start=1):
            self._conn.execute(
                """
                INSERT OR IGNORE INTO myclub_players
                    (pid, gameplayer_id, level, level_limit, exp_total, contract_term,
                     tiredness, uniform_number, games, goals, assists, is_protected)
                VALUES (?, ?, 1, 30, 0, ?, 0, ?, 0, 0, 0, 0)
                """,
                (pid, gp_id, DEFAULT_PLAYER_CONTRACT_TERM, idx),
            )
        cur_s = self._conn.execute(
            """
            INSERT INTO myclub_squads (pid, name, coach_unique_id, member_ids_json, gameplan_data)
            VALUES (?, 'Squad 1', ?, ?, '')
            """,
            (pid, coach_uid, json.dumps(player_ids[:18])),
        )
        squad_id = int(cur_s.lastrowid or 1)
        self._conn.execute(
            """
            INSERT INTO myclub_profiles
                (pid, gp, pes_point, progress_status, team_name, team_name_short,
                 base_team_id, main_squad_id, cloud_squad_id, player_slot_max,
                 scout_slot_max, total_get_player_num, created_at, updated_at)
            VALUES (?, ?, ?, 'PROGRESS_CONTINUE_MYCLUB', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                pid, start_gp, start_coins, team_name, short_name,
                DEFAULT_BASE_TEAM_ID, squad_id, squad_id,
                DEFAULT_PLAYER_SLOT_MAX, DEFAULT_SCOUT_SLOT_MAX,
                len(player_ids), now, now,
            ),
        )
        self._conn.execute(
            """
            INSERT INTO myclub_inbox (pid, title, item_type, amount, claimed, created_at)
            VALUES (?, 'Welcome to PES 2018 Revived myClub!', 'GP', ?, 0, ?)
            """,
            (pid, WELCOME_INBOX_GP, now),
        )
        self._conn.execute(
            """
            INSERT INTO myclub_economy_ledger (pid, delta_gp, delta_coins, reason, created_at)
            VALUES (?, ?, ?, 'starter_grant', ?)
            """,
            (pid, start_gp, start_coins, now),
        )
        self._conn.execute(
            "UPDATE players SET gp = ?, pes_point = ? WHERE pid = ?",
            (start_gp, start_coins, pid),
        )
        self._seed_starter_items_and_agents(pid)

    def _seed_starter_items_and_agents(self, pid: int) -> None:
        for itype, ivar, earg, cnt, price in STARTER_ITEMS:
            self._conn.execute(
                """
                INSERT OR IGNORE INTO myclub_items
                    (pid, item_type, item_variation, item_effect_arg, count, pes_point_price)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (pid, itype, ivar, earg, cnt, price),
            )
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

    def ensure_myclub_profile(self, pid: int, player_name: str = "") -> dict[str, Any]:
        """Ensure profile, deterministic starter squad/coach, and welcome inbox exist atomically."""
        pid = int(pid)
        existing = self._conn.execute(
            "SELECT * FROM myclub_profiles WHERE pid = ?",
            (pid,),
        ).fetchone()
        if existing is not None:
            return dict(existing)

        now = int(time.time())
        base_name = (player_name or f"Club {pid}").strip()[:20]
        team_name = f"{base_name} FC"[:24]
        short_name = "".join(ch for ch in base_name.upper() if ch.isalnum())[:3] or "REV"

        p_row = self._conn.execute(
            "SELECT gp, pes_point FROM players WHERE pid = ?",
            (pid,),
        ).fetchone()
        start_gp = max(DEFAULT_MYCLUB_GP, int(p_row["gp"])) if p_row else DEFAULT_MYCLUB_GP
        start_coins = max(DEFAULT_MYCLUB_COINS, int(p_row["pes_point"])) if p_row else DEFAULT_MYCLUB_COINS

        with self._conn:
            self._insert_starter_rows(pid, team_name, short_name, start_gp, start_coins, now)
        row = self._conn.execute("SELECT * FROM myclub_profiles WHERE pid = ?", (pid,)).fetchone()
        return dict(row)

    def apply_myclub_currency_delta(
        self,
        pid: int,
        delta_gp: int = 0,
        delta_coins: int = 0,
        reason: str = "",
    ) -> tuple[bool, dict[str, int] | str]:
        """Atomically update GP and myClub Coins inside a single SQLite transaction."""
        pid = int(pid)
        profile = self.ensure_myclub_profile(pid)
        new_gp = int(profile["gp"]) + int(delta_gp)
        new_coins = int(profile["pes_point"]) + int(delta_coins)
        if new_gp < 0:
            return False, "Insufficient GP"
        if new_coins < 0:
            return False, "Insufficient myClub Coins"
        now = int(time.time())
        with self._conn:
            self._conn.execute(
                "UPDATE myclub_profiles SET gp = ?, pes_point = ?, updated_at = ? WHERE pid = ?",
                (new_gp, new_coins, now, pid),
            )
            self._conn.execute(
                "UPDATE players SET gp = ?, pes_point = ? WHERE pid = ?",
                (new_gp, new_coins, pid),
            )
            self._conn.execute(
                """
                INSERT INTO myclub_economy_ledger (pid, delta_gp, delta_coins, reason, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (pid, int(delta_gp), int(delta_coins), str(reason or "adjust")[:64], now),
            )
        return True, {"gp": new_gp, "pes_point": new_coins}

    def list_myclub_inbox(self, pid: int, unclaimed_only: bool = True) -> list[dict[str, Any]]:
        self.ensure_myclub_profile(int(pid))
        clause = "AND claimed = 0" if unclaimed_only else ""
        rows = self._conn.execute(
            f"SELECT * FROM myclub_inbox WHERE pid = ? {clause} ORDER BY present_id ASC",
            (int(pid),),
        ).fetchall()
        return [dict(r) for r in rows]

    def _apply_inbox_payload_in_tx(self, pid: int, item_type: str, amount: int, meta: dict[str, Any], title: str) -> None:
        if item_type in ("SPECIAL_AGENT", "TOP_AGENT", "SCOUT"):
            atype = "SCOUT" if item_type == "SCOUT" else ("TOP" if item_type == "TOP_AGENT" else "SPECIAL")
            aid = int(meta.get("entity_id") or (5099 if atype == "SCOUT" else 9001))
            skill = str(meta.get("skill") or ("LEAGUE_ENG" if atype == "SCOUT" else "SPECIAL"))
            grade = max(1, min(5, int(meta.get("grade") or (3 if atype == "SCOUT" else 5))))
            tid, nid = int(meta.get("team_id") or 0), int(meta.get("nation_id") or 0)
            tlvl = max(1, min(50, int(meta.get("target_level") or (1 if atype == "SCOUT" else 30))))
            name = str(meta.get("name") or ("" if atype == "SCOUT" else title))
            sell_gp = int(meta.get("sell_gp") or (grade * 100 if atype == "SCOUT" else 0))
            bgm_id = int(meta.get("bgm_id") or (0 if atype == "SCOUT" else 1))
            self._conn.execute(
                """
                INSERT INTO myclub_owned_agents
                    (pid, agent_id, agent_type, skill, grade, team_id, nation_id, count, target_level, name, sell_gp, bgm_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(pid, agent_id, agent_type, skill, grade, team_id, nation_id)
                DO UPDATE SET count = count + excluded.count, name = COALESCE(NULLIF(excluded.name, ''), name)
                """,
                (pid, aid, atype, skill, grade, tid, nid, max(1, amount), tlvl, name, sell_gp, bgm_id),
            )
        elif item_type == "ITEM":
            sub = str(meta.get("item_sub_type") or "EXTEND_PLAYER").strip().upper()
            var = str(meta.get("item_variation") or "NONE").strip().upper() or "NONE"
            earg = int(meta.get("item_effect_arg") or 0)
            price = int(meta.get("pes_point_price") or (10 if sub == "RECOVERY_ALL" else 0))
            self._conn.execute(
                """
                INSERT INTO myclub_items (pid, item_type, item_variation, item_effect_arg, count, pes_point_price)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(pid, item_type, item_variation) DO UPDATE SET count = count + excluded.count
                """,
                (pid, sub, var, earg, max(1, amount), price),
            )

    def claim_myclub_inbox_item(self, pid: int, present_id: int) -> tuple[bool, str]:
        """Atomically claim a single inbox item (GP, Coins, Special/Top Agent, Scout, or Item)."""
        pid, present_id = int(pid), int(present_id)
        now = int(time.time())
        with self._conn:
            row = self._conn.execute(
                "SELECT * FROM myclub_inbox WHERE present_id = ? AND pid = ?",
                (present_id, pid),
            ).fetchone()
            if row is None:
                return False, "Inbox item not found"
            if int(row["claimed"]) != 0:
                return False, "Inbox item already claimed"
            amount = int(row["amount"])
            item_type = str(row["item_type"]).upper()
            raw_meta = row["payload_json"] if "payload_json" in row.keys() else "{}"
            try:
                meta = json.loads(raw_meta or "{}") if isinstance(raw_meta, str) else {}
            except Exception:
                meta = {}
            d_gp = amount if item_type == "GP" else 0
            d_coins = amount if item_type == "PES_POINT" else 0
            self._conn.execute(
                "UPDATE myclub_inbox SET claimed = 1 WHERE present_id = ? AND pid = ?",
                (present_id, pid),
            )
            if d_gp or d_coins:
                self._conn.execute(
                    "UPDATE myclub_profiles SET gp = gp + ?, pes_point = pes_point + ?, updated_at = ? WHERE pid = ?",
                    (d_gp, d_coins, now, pid),
                )
                self._conn.execute(
                    "UPDATE players SET gp = gp + ?, pes_point = pes_point + ? WHERE pid = ?",
                    (d_gp, d_coins, pid),
                )
            else:
                self._apply_inbox_payload_in_tx(pid, item_type, amount, meta, str(row["title"] or "Gift"))
            self._conn.execute(
                """
                INSERT INTO myclub_economy_ledger (pid, delta_gp, delta_coins, reason, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (pid, d_gp, d_coins, f"inbox_claim:{present_id}", now),
            )
        return True, f"Claimed {amount} {item_type}"
