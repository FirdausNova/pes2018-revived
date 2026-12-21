"""Server-authoritative SQLite store for myClub Reset Team, Onboarding/Tutorial, Daily Login Bonus & Event Feed."""

from __future__ import annotations

import datetime
import json
import sqlite3
import time
from typing import Any

from .constants import (
    DEFAULT_BASE_TEAM_ID,
    DEFAULT_COACH_ADAPTABILITY_RATE,
    DEFAULT_LEVEL_NEED_EXP,
    DEFAULT_MYCLUB_COINS,
    DEFAULT_MYCLUB_GP,
    DEFAULT_PLAYER_CONTRACT_TERM,
    DEFAULT_PLAYER_SLOT_MAX,
    DEFAULT_SCOUT_SLOT_MAX,
    RESET_TEAM_GP,
    STARTER_COACH_IDS,
    VALID_PROGRESS_STATUSES,
    WELCOME_INBOX_GP,
)
from .economy import deterministic_starter_selection
from .recruit_pool import LOAN_PLAYER_BY_ID, MARKET_COACHES
from .starter_managers import DEFAULT_STARTER_MANAGERS, STARTER_MANAGERS_BY_ID

# Authentic Konami PES 2018 7-day rolling Daily Login Bonus campaign (7,500 GP + 70 Coins / week)
DAILY_LOGIN_BONUS_SCHEDULE: tuple[tuple[str, str, int], ...] = (
    ("GP", "Daily Login Bonus - Day 1 (1,000 GP)", 1000),
    ("PES_POINT", "Daily Login Bonus - Day 2 (20 Coins)", 20),
    ("GP", "Daily Login Bonus - Day 3 (1,500 GP)", 1500),
    ("PES_POINT", "Daily Login Bonus - Day 4 (20 Coins)", 20),
    ("GP", "Daily Login Bonus - Day 5 (2,000 GP)", 2000),
    ("PES_POINT", "Daily Login Bonus - Day 6 (30 Coins)", 30),
    ("GP", "Daily Login Bonus - Day 7 (3,000 GP)", 3000),
)

_RESET_TABLES: tuple[str, ...] = (
    "myclub_players",
    "myclub_coaches",
    "myclub_squads",
    "myclub_staff",
    "myclub_items",
    "myclub_owned_agents",
    "myclub_agent_usage",
    "myclub_rental_players",
    "myclub_inbox",
    "myclub_player_numbers",
    "myclub_profile_extras",
    "myclub_vscom_state",
    "myclub_compev_entries",
    "myclub_division_seasons",
    "myclub_division_matches",
    "myclub_match_ratings",
    "myclub_achievements",
    "myclub_match_dedup",
    "myclub_auction_bids",
    "myclub_auction_watch",
    "myclub_auction_wish",
    "myclub_auction_refunds",
)


def next_myclub_progress_status(current: str) -> str:
    cur = str(current or "").strip().upper()
    if cur in VALID_PROGRESS_STATUSES:
        idx = VALID_PROGRESS_STATUSES.index(cur)
        return VALID_PROGRESS_STATUSES[min(idx + 1, len(VALID_PROGRESS_STATUSES) - 1)]
    return "PROGRESS_CONTINUE_MYCLUB"


class MyClubOnboardingMixin:
    """Reset Team, First-Time Create Team, Tutorial Progression, Daily Login Bonus & Event Feed."""

    _conn: sqlite3.Connection

    def list_myclub_default_coaches(self) -> list[dict[str, Any]]:
        """Return the 4 authentic PES 2018 starter managers (Sabatini, Aramburu, Fischer, Roldan)."""
        return [dict(m) for m in DEFAULT_STARTER_MANAGERS]

    def reset_myclub_team(self, pid: int) -> dict[str, Any]:
        """Atomically wipe myClub club data & set progress_status=PROGRESS_CREATE_TEAM (preserves Coins)."""
        pid = int(pid)
        prof = self.ensure_myclub_profile(pid)
        keep_coins = max(0, int(prof["pes_point"]))
        now = int(time.time())
        with self._conn:
            for tbl in _RESET_TABLES:
                self._conn.execute(f"DELETE FROM {tbl} WHERE pid = ?", (pid,))
            self._conn.execute(
                "DELETE FROM matches WHERE (home_pid = ? OR away_pid = ?) AND (match_category = 'VSCOM' OR match_category LIKE 'MYCLUB%')",
                (pid, pid),
            )
            self._conn.execute(
                """
                UPDATE myclub_profiles
                SET gp = ?, pes_point = ?, progress_status = 'PROGRESS_CREATE_TEAM',
                    team_name = '', team_name_short = '', base_team_id = 0,
                    main_squad_id = 0, cloud_squad_id = 0,
                    player_slot_max = ?, scout_slot_max = ?, total_get_player_num = 0,
                    updated_at = ?
                WHERE pid = ?
                """,
                (RESET_TEAM_GP, keep_coins, DEFAULT_PLAYER_SLOT_MAX, DEFAULT_SCOUT_SLOT_MAX, now, pid),
            )
            self._conn.execute(
                "UPDATE players SET gp = ?, pes_point = ? WHERE pid = ?",
                (RESET_TEAM_GP, keep_coins, pid),
            )
            self._conn.execute(
                "INSERT INTO myclub_economy_ledger (pid, delta_gp, delta_coins, reason, created_at) VALUES (?, 0, 0, 'reset_team', ?)",
                (pid, now),
            )
        return {"gp": RESET_TEAM_GP, "pes_point": keep_coins, "progress_status": "PROGRESS_CREATE_TEAM"}

    def _provision_created_squad_in_tx(
        self, pid: int, sel_cid: int, mgmt: int, adapt: int,
        player_ids: list[int], rental_gpid: int, now: int,
    ) -> tuple[int, int]:
        for tbl in ("myclub_players", "myclub_coaches", "myclub_squads", "myclub_rental_players"):
            self._conn.execute(f"DELETE FROM {tbl} WHERE pid = ?", (pid,))
        cur_c = self._conn.execute(
            "INSERT INTO myclub_coaches (pid, coach_id, contract_term, management, adaptability, adaptability_rate) VALUES (?, ?, 25, ?, ?, ?)",
            (pid, sel_cid, mgmt, adapt, DEFAULT_COACH_ADAPTABILITY_RATE),
        )
        coach_uid = int(cur_c.lastrowid or 1)
        squad_ids = list(player_ids[:18])
        added_rental = rental_gpid > 0 and rental_gpid not in player_ids
        if added_rental:
            loan_meta = LOAN_PLAYER_BY_ID.get(rental_gpid, {})
            loan_term = int(loan_meta.get("matches") or 5) * 90
            loan_lim = max(30, min(50, int(loan_meta.get("level_limit") or 42)))
            squad_ids[10] = rental_gpid
            self._conn.execute(
                "INSERT OR REPLACE INTO myclub_players (pid, gameplayer_id, level, level_limit, exp_total, contract_term, tiredness, uniform_number, games, goals, assists, is_protected) VALUES (?, ?, 30, ?, ?, ?, 0, 10, 0, 0, 0, 0)",
                (pid, rental_gpid, loan_lim, DEFAULT_LEVEL_NEED_EXP[29], loan_term),
            )
            self._conn.execute(
                "INSERT OR REPLACE INTO myclub_rental_players (pid, gameplayer_id, contract_term, rented_at) VALUES (?, ?, ?, ?)",
                (pid, rental_gpid, loan_term, now),
            )
        for idx, gp_id in enumerate(player_ids, start=1):
            self._conn.execute(
                "INSERT OR IGNORE INTO myclub_players (pid, gameplayer_id, level, level_limit, exp_total, contract_term, tiredness, uniform_number, games, goals, assists, is_protected) VALUES (?, ?, 1, 30, 0, ?, 0, ?, 0, 0, 0, 0)",
                (pid, gp_id, DEFAULT_PLAYER_CONTRACT_TERM, idx),
            )
        cur_s = self._conn.execute(
            "INSERT INTO myclub_squads (pid, name, coach_unique_id, member_ids_json, gameplan_data) VALUES (?, 'Squad 1', ?, ?, '')",
            (pid, coach_uid, json.dumps(squad_ids)),
        )
        return int(cur_s.lastrowid or 1), len(player_ids) + (1 if added_rental else 0)

    def create_myclub_team(
        self,
        pid: int,
        *,
        team_name: str,
        team_name_short: str,
        base_team_id: int,
        coach_id: int,
        rental_gameplayer_id: int = 0,
        commentary_id: int = 0,
        hometown_nation_id: int = 0,
        hometown_label: str = "",
        hometown_name: str = "",
    ) -> dict[str, Any]:
        """Atomically provision a newly created myClub team from the first-time onboarding wizard."""
        pid = int(pid)
        prof = self.ensure_myclub_profile(pid)
        now = int(time.time())
        clean_name = (team_name or f"Club {pid} FC").strip()[:24] or f"Club {pid} FC"
        clean_short = (team_name_short or "".join(c for c in clean_name.upper() if c.isalnum())[:3] or "REV")[:3]
        base_tid = int(base_team_id) if int(base_team_id or 0) > 0 else DEFAULT_BASE_TEAM_ID
        default_cid, player_ids = deterministic_starter_selection(pid)
        sel_cid = int(coach_id) if int(coach_id or 0) > 0 else default_cid
        coach_meta = STARTER_MANAGERS_BY_ID.get(sel_cid) or next(
            (c for c in MARKET_COACHES if int(c["coach_id"]) == sel_cid), None
        )
        mgmt = int(coach_meta["management"]) if coach_meta else 280
        adapt = int(coach_meta["adaptability"]) if coach_meta else 65

        with self._conn:
            squad_id, total_players = self._provision_created_squad_in_tx(
                pid, sel_cid, mgmt, adapt, player_ids, int(rental_gameplayer_id or 0), now
            )
            self._conn.execute(
                """
                UPDATE myclub_profiles
                SET progress_status = 'PROGRESS_MEMBER_CHANGE',
                    team_name = ?, team_name_short = ?, base_team_id = ?,
                    main_squad_id = ?, cloud_squad_id = ?, total_get_player_num = ?, updated_at = ?
                WHERE pid = ?
                """,
                (clean_name, clean_short, base_tid, squad_id, squad_id, total_players, now, pid),
            )
            self._conn.execute(
                """
                INSERT INTO myclub_profile_extras (pid, commentary_id, hometown_nation_id, hometown_label, hometown_name)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(pid) DO UPDATE SET
                    commentary_id = excluded.commentary_id, hometown_nation_id = excluded.hometown_nation_id,
                    hometown_label = excluded.hometown_label, hometown_name = excluded.hometown_name
                """,
                (pid, int(commentary_id or 0), int(hometown_nation_id or 0), str(hometown_label or "")[:32], str(hometown_name or "")[:48]),
            )
            self._conn.execute(
                "INSERT INTO myclub_inbox (pid, title, item_type, amount, claimed, created_at) VALUES (?, 'Welcome to PES 2018 Revived myClub!', 'GP', ?, 0, ?)",
                (pid, WELCOME_INBOX_GP, now),
            )
            self._seed_starter_items_and_agents(pid)
        return {
            "team_name": clean_name, "team_name_short": clean_short, "base_team_id": base_tid,
            "coach_id": sel_cid, "squad_id": squad_id, "gp": int(prof["gp"]),
            "pes_point": int(prof["pes_point"]), "progress_status": "PROGRESS_MEMBER_CHANGE",
        }

    def advance_myclub_progress_status(self, pid: int, current_status: str) -> str:
        """Advance onboarding/tutorial state machine monotonically and persist next_status."""
        pid = int(pid)
        prof = self.ensure_myclub_profile(pid)
        db_cur = str(prof["progress_status"] or "PROGRESS_CONTINUE_MYCLUB").strip().upper()
        req_cur = str(current_status or db_cur).strip().upper()
        req_nxt = next_myclub_progress_status(req_cur)
        db_idx = VALID_PROGRESS_STATUSES.index(db_cur) if db_cur in VALID_PROGRESS_STATUSES else len(VALID_PROGRESS_STATUSES) - 1
        nxt_idx = VALID_PROGRESS_STATUSES.index(req_nxt) if req_nxt in VALID_PROGRESS_STATUSES else len(VALID_PROGRESS_STATUSES) - 1
        nxt = VALID_PROGRESS_STATUSES[max(db_idx, nxt_idx)]
        now = int(time.time())
        with self._conn:
            self._conn.execute(
                "UPDATE myclub_profiles SET progress_status = ?, updated_at = ? WHERE pid = ?",
                (nxt, now, pid),
            )
        return nxt

    def claim_myclub_daily_login_bonus(self, pid: int) -> dict[str, Any]:
        """Grant once-per-UTC-day 7-day Login Bonus campaign reward to Inbox atomically."""
        pid = int(pid)
        self.ensure_myclub_profile(pid)
        today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
        now = int(time.time())
        with self._conn:
            row = self._conn.execute("SELECT last_claim_day, day_index FROM myclub_login_bonus WHERE pid = ?", (pid,)).fetchone()
            already = row is not None and str(row["last_claim_day"]) == today
            if already:
                day_idx = max(1, min(len(DAILY_LOGIN_BONUS_SCHEDULE), int(row["day_index"])))
                is_bonus = False
            else:
                prev = int(row["day_index"]) if row is not None else 0
                day_idx = (prev % len(DAILY_LOGIN_BONUS_SCHEDULE)) + 1
                self._conn.execute(
                    """
                    INSERT INTO myclub_login_bonus (pid, last_claim_day, day_index, updated_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(pid) DO UPDATE SET last_claim_day = excluded.last_claim_day, day_index = excluded.day_index, updated_at = excluded.updated_at
                    """,
                    (pid, today, day_idx, now),
                )
                itype, title, amount = DAILY_LOGIN_BONUS_SCHEDULE[day_idx - 1]
                self._conn.execute(
                    "INSERT INTO myclub_inbox (pid, title, item_type, amount, claimed, created_at) VALUES (?, ?, ?, ?, 0, ?)",
                    (pid, title, itype, amount, now),
                )
                is_bonus = True
        items = [
            {
                "present_id": 9000 + i,
                "title": title,
                "item_type": itype,
                "amount": amount,
                "created_at": now,
            }
            for i, (itype, title, amount) in enumerate(DAILY_LOGIN_BONUS_SCHEDULE, start=1)
        ]
        return {"items": items, "today_bonus_number": day_idx, "is_bonus": is_bonus}

    def list_myclub_event_feed(self) -> list[dict[str, Any]]:
        """Build live server event ticker entries for CMD_GET_MYCLUB_EVENT_FEED (DB-backed with defaults)."""
        now = int(time.time())
        custom = self._conn.execute(
            """
            SELECT * FROM myclub_custom_news
            WHERE kind = 'EVENT' AND enabled = 1
              AND (begin_date <= 0 OR begin_date <= ?)
              AND (end_date <= 0 OR end_date >= ?)
            ORDER BY announce_id DESC
            """,
            (now, now),
        ).fetchall()
        if custom:
            return [
                {
                    "kind": "EVENT",
                    "announce_id": int(r["announce_id"]),
                    "begin_date": int(r["begin_date"] or (now - 3600)),
                    "end_date": int(r["end_date"] or (now + 7 * 86400)),
                    "match_num": 0,
                    "text": str(r["body"] or r["title"] or ""),
                    "category": str(r["category"] or "CAMPAIGN"),
                }
                for r in custom
            ]
        return [
            {
                "kind": "EVENT",
                "announce_id": 1,
                "begin_date": now - 3600,
                "end_date": now + 7 * 86400,
                "match_num": 0,
                "text": "PES 2018 Revived Daily Login Campaign active — log in daily for GP & myClub Coins!",
                "category": "CAMPAIGN",
            },
            {
                "kind": "EVENT",
                "announce_id": 2,
                "begin_date": now - 3600,
                "end_date": now + 7 * 86400,
                "match_num": 1,
                "text": "VS COM & Online Challenge Cups open now — earn up to 15,000 GP First-Time Rewards!",
                "category": "COMPE",
            },
        ]
