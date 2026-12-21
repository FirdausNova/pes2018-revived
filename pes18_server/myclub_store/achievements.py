"""Server-authoritative SQLite store for myClub Phase 4e Achievements, Coach & Training Polish."""

from __future__ import annotations

import sqlite3
import time
from typing import Any

from .constants import (
    COACH_CONTRACT_NORMA_TARGET,
    DEFAULT_COACH_CONTRACT_TERM,
    DEFAULT_LEVEL_NEED_EXP,
    DEFAULT_PLAYER_CONTRACT_COINS,
    DEFAULT_PLAYER_CONTRACT_GP,
    DEFAULT_PLAYER_SELL_GP,
)
from .training import _compute_level_from_exp

# Authentic Konami PES 2018 myClub Records/Achievements rewards (myClub Coins: 50 / 100 / 200)
MYCLUB_ACHIEVEMENT_DEFS: tuple[tuple[str, str, tuple[tuple[int, int], ...]], ...] = (
    ("PLAY_VSCOM_MATCH", "VS COM Matches", ((1, 50), (5, 100), (20, 200))),
    ("JOIN_VSCOM_COMPE", "VS COM Challenge Cup", ((1, 50), (3, 100))),
    ("PLAY_RANK_MATCH", "myClub Divisions Matches", ((1, 50), (5, 100), (20, 200))),
    ("PLAY_RANK_MATCH_COACH", "myClub Divisions (SIM)", ((1, 50), (5, 100))),
    ("GET_PLAYER_BY_TOP_AGENT", "Top Agent Signings", ((1, 50), (5, 100))),
    ("GET_PLAYER_BY_SPECIAL_AGENT", "Special Agent Signings", ((1, 50), (5, 100))),
    ("GET_PLAYER_BY_SCOUT", "Scout Signings", ((1, 50), (5, 100))),
    ("GET_COACH", "Managers Signed", ((1, 50), (3, 100))),
    ("EXTEND_PLAYER_CONTRACT", "Contract Renewals", ((1, 50), (10, 100))),
    ("RECV_PRESENT", "Inbox Claims", ((1, 50), (5, 100))),
)
_ACHIEVEMENT_MAP = {cat: (title, miles) for cat, title, miles in MYCLUB_ACHIEVEMENT_DEFS}


class MyClubAchievementsMixin:
    """SQLite persistence for myClub Records/Achievements, Coach Norma updates & Coin ledger."""

    _conn: sqlite3.Connection

    def _compute_live_achievement_values(self, pid: int) -> dict[str, int]:
        pid = int(pid)
        vscom = self._conn.execute("SELECT match_num FROM myclub_vscom_state WHERE pid = ?", (pid,)).fetchone()
        compev = self._conn.execute("SELECT COUNT(*) FROM myclub_compev_entries WHERE pid = ?", (pid,)).fetchone()[0]
        div_on = self._conn.execute(
            "SELECT win_num + draw_num + lose_num FROM myclub_division_seasons WHERE pid = ? AND is_coach = 0", (pid,)
        ).fetchone()
        div_sim = self._conn.execute(
            "SELECT win_num + draw_num + lose_num FROM myclub_division_seasons WHERE pid = ? AND is_coach = 1", (pid,)
        ).fetchone()
        coaches = self._conn.execute("SELECT COUNT(*) FROM myclub_coaches WHERE pid = ?", (pid,)).fetchone()[0]
        claimed = self._conn.execute(
            "SELECT COUNT(*) FROM myclub_inbox WHERE pid = ? AND claimed = 1", (pid,)
        ).fetchone()[0]
        top_ag = self._conn.execute(
            "SELECT COUNT(*) FROM myclub_economy_ledger WHERE pid = ? AND reason LIKE 'buy_agent:10%'", (pid,)
        ).fetchone()[0]
        spec_ag = self._conn.execute(
            "SELECT COUNT(*) FROM myclub_economy_ledger WHERE pid = ? AND (reason LIKE 'buy_agent:20%' OR reason = 'use_agent:special')",
            (pid,),
        ).fetchone()[0]
        scout_sign = self._conn.execute(
            "SELECT COUNT(*) FROM myclub_economy_ledger WHERE pid = ? AND (reason LIKE '%scout%' OR reason = 'use_agent:scout')",
            (pid,),
        ).fetchone()[0]
        ext_cnt = self._conn.execute(
            "SELECT COUNT(*) FROM myclub_economy_ledger WHERE pid = ? AND reason LIKE 'extend_player%'", (pid,)
        ).fetchone()[0]
        return {
            "PLAY_VSCOM_MATCH": int(vscom[0]) if vscom else 0,
            "JOIN_VSCOM_COMPE": int(compev or 0),
            "PLAY_RANK_MATCH": int(div_on[0]) if div_on else 0,
            "PLAY_RANK_MATCH_COACH": int(div_sim[0]) if div_sim else 0,
            "GET_PLAYER_BY_TOP_AGENT": int(top_ag or 0),
            "GET_PLAYER_BY_SPECIAL_AGENT": int(spec_ag or 0),
            "GET_PLAYER_BY_SCOUT": int(scout_sign or 0),
            "GET_COACH": max(0, int(coaches or 0) - 1),
            "EXTEND_PLAYER_CONTRACT": int(ext_cnt or 0),
            "RECV_PRESENT": int(claimed or 0),
        }

    def list_myclub_achievements(self, pid: int) -> list[dict[str, Any]]:
        pid = int(pid)
        self.ensure_myclub_profile(pid)
        live = self._compute_live_achievement_values(pid)
        stored = {
            str(r["category"]): dict(r)
            for r in self._conn.execute("SELECT * FROM myclub_achievements WHERE pid = ?", (pid,)).fetchall()
        }
        now = int(time.time())
        out: list[dict[str, Any]] = []
        for idx, (cat, title, miles) in enumerate(MYCLUB_ACHIEVEMENT_DEFS, start=1):
            st = stored.get(cat)
            val = max(int(live.get(cat, 0)), int(st["value"]) if st else 0)
            recv_lvl = int(st["received_level"]) if st else 0
            is_new_flag = int(st["is_new"]) if st else (1 if val >= miles[0][0] else 0)
            received_all = recv_lvl >= len(miles)
            out.append(
                {
                    "achievement_id": idx,
                    "category": cat,
                    "title": title,
                    "milestones": miles,
                    "value": val,
                    "received_level": recv_lvl,
                    "received_all": received_all,
                    "is_new": bool(is_new_flag and not received_all),
                    "created_at": now,
                }
            )
        return out

    def set_myclub_achievement(self, pid: int, category: str, increment: int = 1) -> int:
        pid, cat = int(pid), str(category or "").strip().upper()
        if not cat:
            return 0
        now = int(time.time())
        with self._conn:
            row = self._conn.execute(
                "SELECT value FROM myclub_achievements WHERE pid = ? AND category = ?", (pid, cat)
            ).fetchone()
            new_val = (int(row["value"]) if row else 0) + max(1, int(increment))
            self._conn.execute(
                """
                INSERT INTO myclub_achievements (pid, category, value, received_level, is_new, updated_at)
                VALUES (?, ?, ?, 0, 1, ?)
                ON CONFLICT(pid, category) DO UPDATE SET value = MAX(value, excluded.value), is_new = 1, updated_at = excluded.updated_at
                """,
                (pid, cat, new_val, now),
            )
            return new_val

    def _finish_records_tutorial_in_tx(self, pid: int, now: int) -> None:
        self._conn.execute(
            """
            UPDATE myclub_profiles SET progress_status = 'PROGRESS_CONTINUE_MYCLUB', updated_at = ?
            WHERE pid = ? AND progress_status IN (
                'PROGRESS_CONTRACT_SPECIAL_AGENT', 'PROGRESS_SCOUT_SETTING',
                'PROGRESS_ACHIEVEMENT_LIST', 'PROGRESS_INFO_MYCLUB'
            )
            """,
            (now, int(pid)),
        )

    def mark_myclub_achievements_read(self, pid: int, categories: list[str]) -> None:
        pid, now = int(pid), int(time.time())
        with self._conn:
            if not categories:
                self._conn.execute("UPDATE myclub_achievements SET is_new = 0, updated_at = ? WHERE pid = ?", (now, pid))
            else:
                for cat in categories:
                    c = str(cat or "").strip().upper()
                    if not c:
                        continue
                    self._conn.execute(
                        """
                        INSERT INTO myclub_achievements (pid, category, value, received_level, is_new, updated_at)
                        VALUES (?, ?, 0, 0, 0, ?)
                        ON CONFLICT(pid, category) DO UPDATE SET is_new = 0, updated_at = excluded.updated_at
                        """,
                        (pid, c, now),
                    )
            self._finish_records_tutorial_in_tx(pid, now)

    def claim_myclub_achievements(
        self, pid: int, category: str = "", claim_all: bool = False
    ) -> list[dict[str, Any]]:
        """Atomically claim eligible myClub Records milestone Coin rewards."""
        pid = int(pid)
        items = self.list_myclub_achievements(pid)
        target_cat = str(category or "").strip().upper()
        now = int(time.time())
        claimed: list[dict[str, Any]] = []
        with self._conn:
            cur_coins = int(
                self._conn.execute("SELECT pes_point FROM myclub_profiles WHERE pid = ?", (pid,)).fetchone()["pes_point"]
            )
            total_added = 0
            for item in items:
                cat = str(item["category"])
                if not claim_all and target_cat and cat != target_cat:
                    continue
                miles = item["milestones"]
                val = int(item["value"])
                recv = int(item["received_level"])
                new_recv = recv
                for lvl_idx, (target_v, reward_coins) in enumerate(miles, start=1):
                    if lvl_idx <= recv or val < target_v:
                        continue
                    new_recv = lvl_idx
                    total_added += int(reward_coins)
                    self._conn.execute(
                        "INSERT INTO myclub_economy_ledger (pid, delta_gp, delta_coins, reason, created_at) VALUES (?, 0, ?, ?, ?)",
                        (pid, int(reward_coins), f"achievement:{cat}:lv{lvl_idx}", now),
                    )
                    claimed.append(
                        {
                            "achievement_id": int(item["achievement_id"]),
                            "category": cat,
                            "title": f"{item['title']} Lv.{lvl_idx}",
                            "item_type": "PES_POINT",
                            "amount": int(reward_coins),
                            "received_level": lvl_idx,
                            "received_all": lvl_idx >= len(miles),
                            "created_at": now,
                        }
                    )
                if new_recv > recv:
                    self._conn.execute(
                        """
                        INSERT INTO myclub_achievements (pid, category, value, received_level, is_new, updated_at)
                        VALUES (?, ?, ?, ?, 0, ?)
                        ON CONFLICT(pid, category) DO UPDATE
                        SET value = MAX(value, excluded.value), received_level = excluded.received_level, is_new = 0, updated_at = excluded.updated_at
                        """,
                        (pid, cat, val, new_recv, now),
                    )
            if total_added > 0:
                new_coins = cur_coins + total_added
                self._conn.execute(
                    "UPDATE myclub_profiles SET pes_point = ?, updated_at = ? WHERE pid = ?",
                    (new_coins, now, pid),
                )
                self._conn.execute("UPDATE players SET pes_point = ? WHERE pid = ?", (new_coins, pid))
            self._finish_records_tutorial_in_tx(pid, now)
        return claimed

    def update_myclub_coach_contract(self, pid: int, coach_unique_id: int) -> dict[str, int]:
        """Extend manager contract (free Norma renewal) & reset current_point counters."""
        pid, cid = int(pid), int(coach_unique_id)
        with self._conn:
            row = self._conn.execute(
                "SELECT contract_term FROM myclub_coaches WHERE pid = ? AND coach_unique_id = ?", (pid, cid)
            ).fetchone()
            if row is None:
                return {"next_norma": COACH_CONTRACT_NORMA_TARGET, "contract_term": DEFAULT_COACH_CONTRACT_TERM}
            new_term = min(99, max(0, int(row["contract_term"])) + DEFAULT_COACH_CONTRACT_TERM)
            self._conn.execute(
                """
                UPDATE myclub_coaches
                SET contract_term = ?, current_point_division = 0, current_point_sim = 0, current_point_vscom = 0
                WHERE pid = ? AND coach_unique_id = ?
                """,
                (new_term, pid, cid),
            )
            return {"next_norma": COACH_CONTRACT_NORMA_TARGET, "contract_term": new_term}

    def use_myclub_special_training_item(
        self, pid: int, gameplayer_id: int, use_items: list[tuple[str, int]]
    ) -> dict[str, Any]:
        """Atomically apply Special Training Coach items to an owned player."""
        pid, gpid = int(pid), int(gameplayer_id)
        total_cnt = max(1, sum(max(1, int(cnt)) for _, cnt in use_items)) if use_items else 1
        with self._conn:
            row = self._conn.execute(
                "SELECT level, level_limit, exp_total FROM myclub_players WHERE pid = ? AND gameplayer_id = ?",
                (pid, gpid),
            ).fetchone()
            if row is None:
                return {"ok": False}
            pre_lvl, lvl_lim, pre_exp = int(row["level"]), int(row["level_limit"]), int(row["exp_total"])
            _, pre_to_next = _compute_level_from_exp(pre_exp, lvl_lim)
            max_exp = DEFAULT_LEVEL_NEED_EXP[min(lvl_lim - 1, len(DEFAULT_LEVEL_NEED_EXP) - 1)]
            exp_add = 0 if pre_lvl >= lvl_lim else min(total_cnt * 1000, max(0, max_exp - pre_exp))
            post_exp = pre_exp + exp_add
            post_lvl, post_to_next = _compute_level_from_exp(post_exp, lvl_lim)
            self._conn.execute(
                "UPDATE myclub_players SET level = ?, exp_total = ? WHERE pid = ? AND gameplayer_id = ?",
                (post_lvl, post_exp, pid, gpid),
            )
            for ivar, cnt in use_items:
                if ivar:
                    self._conn.execute(
                        "UPDATE myclub_items SET count = MAX(0, count - ?) WHERE pid = ? AND item_variation = ?",
                        (max(1, int(cnt)), pid, str(ivar)),
                    )
        return {
            "ok": True,
            "exp_added": exp_add,
            "pre": (pre_lvl, lvl_lim, pre_exp, pre_to_next),
            "post": (post_lvl, lvl_lim, post_exp, post_to_next),
            "sell_gp": DEFAULT_PLAYER_SELL_GP + post_lvl * 10,
            "contract_gp": DEFAULT_PLAYER_CONTRACT_GP,
            "contract_pes_point": DEFAULT_PLAYER_CONTRACT_COINS,
        }

    def list_myclub_increased_coins(self, pid: int, start_index: int = 0, limit: int = 20) -> dict[str, Any]:
        pid, off = int(pid), max(0, int(start_index))
        prof = self.ensure_myclub_profile(pid)
        total = int(
            self._conn.execute(
                "SELECT COUNT(*) FROM myclub_economy_ledger WHERE pid = ? AND delta_coins > 0", (pid,)
            ).fetchone()[0]
        )
        rows = self._conn.execute(
            """
            SELECT delta_coins, reason, created_at FROM myclub_economy_ledger
            WHERE pid = ? AND delta_coins > 0
            ORDER BY id DESC LIMIT ? OFFSET ?
            """,
            (pid, max(1, min(50, int(limit))), off),
        ).fetchall()
        cur_coins = int(prof["pes_point"])
        entries = [
            {
                "pes_point": int(r["delta_coins"]),
                "no_use_pes_point": int(r["delta_coins"]),
                "pes_point_type": "FREE",
                "gain_date": int(r["created_at"]),
                "expiration_date": 0,
            }
            for r in rows
        ]
        return {
            "entries": entries,
            "total": total,
            "pes_point_buy": 0,
            "pes_point_free": cur_coins,
        }

    def get_myclub_achievement_summary(self, pid: int) -> dict[str, Any]:
        """Return (achievement_num, achievement_total_num, achievement_notice_kind) for Main Menu."""
        items = self.list_myclub_achievements(int(pid))
        total, cleared, claimable = 0, 0, False
        for item in items:
            val = int(item["value"])
            recv = int(item["received_level"])
            for lvl_idx, (target_v, _) in enumerate(item["milestones"], start=1):
                total += 1
                if val >= target_v:
                    cleared += 1
                    if lvl_idx > recv:
                        claimable = True
        return {
            "achievement_num": cleared,
            "achievement_total_num": total,
            "achievement_notice_kind": "PRESENT" if claimable else "NONE",
        }
