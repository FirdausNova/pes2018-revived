"""Server-authoritative Phase 2 items, EXP trainers (staff), and boost operations."""

from __future__ import annotations

import json
import sqlite3
import time
from typing import Any

from .constants import (
    BASE_TRAINER_EXP,
    DEFAULT_COACH_ADAPTABILITY_RATE,
    DEFAULT_LEVEL_NEED_EXP,
    MAX_COACH_ADAPTABILITY_RATE,
    MAX_COACH_MANAGEMENT,
    RECOVERY_COINS_COST,
)


def _compute_level_from_exp(exp_total: int, level_limit: int) -> tuple[int, int]:
    """Return (new_level, exp_to_next_level) using DEFAULT_LEVEL_NEED_EXP."""
    cap = max(1, min(int(level_limit), len(DEFAULT_LEVEL_NEED_EXP)))
    lvl = 1
    for candidate in range(1, cap + 1):
        if exp_total >= DEFAULT_LEVEL_NEED_EXP[candidate - 1]:
            lvl = candidate
        else:
            break
    if lvl >= cap:
        return lvl, 0
    return lvl, max(0, DEFAULT_LEVEL_NEED_EXP[lvl] - exp_total)


class MyClubTrainingMixin:
    """Consumable items, EXP trainer conversion/application, and coach/player boosts.

    Expects on `self`: `_conn`, `ensure_myclub_profile`, `_sync_balances_in_tx`,
    `_remove_players_from_squads_in_tx`, `list_myclub_players`.
    """

    _conn: sqlite3.Connection

    def list_myclub_items(self, pid: int) -> list[dict[str, Any]]:
        self.ensure_myclub_profile(int(pid))
        rows = self._conn.execute(
            "SELECT * FROM myclub_items WHERE pid = ? AND count > 0 ORDER BY item_type ASC",
            (int(pid),),
        ).fetchall()
        return [dict(r) for r in rows]

    def _consume_item_in_tx(self, pid: int, item_type: str, amount: int = 1) -> bool:
        row = self._conn.execute(
            "SELECT count FROM myclub_items WHERE pid = ? AND item_type = ? AND item_variation = 'NONE'",
            (pid, item_type),
        ).fetchone()
        cnt = int(row["count"]) if row else 0
        if cnt < amount:
            return False
        self._conn.execute(
            "UPDATE myclub_items SET count = ? WHERE pid = ? AND item_type = ? AND item_variation = 'NONE'",
            (cnt - amount, pid, item_type),
        )
        return True

    def list_myclub_staff(self, pid: int) -> list[dict[str, Any]]:
        self.ensure_myclub_profile(int(pid))
        rows = self._conn.execute(
            "SELECT * FROM myclub_staff WHERE pid = ? ORDER BY staff_id ASC",
            (int(pid),),
        ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            item["position"] = json.loads(item.get("position_json") or "[]")
            item["ability"] = json.loads(item.get("ability_json") or "[]")
            out.append(item)
        return out

    def create_myclub_staff_from_players(
        self, pid: int, player_infos: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Atomically convert unprotected owned players into EXP trainers (myclub_staff)."""
        pid = int(pid)
        self.ensure_myclub_profile(pid)
        created: list[dict[str, Any]] = []
        removed: set[int] = set()
        with self._conn:
            for info in player_infos:
                gp_id = int(info.get("gameplayer_id") or 0)
                if gp_id <= 0:
                    continue
                p_row = self._conn.execute(
                    "SELECT level, is_protected FROM myclub_players WHERE pid = ? AND gameplayer_id = ?",
                    (pid, gp_id),
                ).fetchone()
                if p_row is None or int(p_row["is_protected"]) != 0:
                    continue
                lvl = max(1, int(p_row["level"]))
                overall = int(info.get("overall") or 65)
                reg_pos = str(info.get("registared_position") or "CMF")
                positions = [str(x) for x in (info.get("position") or [])]
                foot = str(info.get("stronger_foot") or "STRONGER_FOOT_RIGHT")
                abilities = [int(x) for x in (info.get("ability") or []) if str(x).lstrip("-").isdigit()]
                play_style = str(info.get("play_style") or "PLAY_STYLE_NONE")
                nation_id = int(info.get("nation_id") or 0)
                club_team_id = int(info.get("club_team_id") or 0)
                base_exp = BASE_TRAINER_EXP + (lvl - 1) * 150 + max(0, overall - 60) * 20
                cur = self._conn.execute(
                    """
                    INSERT INTO myclub_staff
                        (pid, gameplayer_id, gameplayer_level, registered_position, position_json,
                         stronger_foot, overall, ability_json, play_style, nation_id, club_team_id, base_exp)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        pid, gp_id, lvl,
                        reg_pos,
                        json.dumps(positions),
                        foot,
                        overall,
                        json.dumps(abilities),
                        play_style,
                        nation_id,
                        club_team_id,
                        base_exp,
                    ),
                )
                self._conn.execute(
                    "DELETE FROM myclub_players WHERE pid = ? AND gameplayer_id = ?",
                    (pid, gp_id),
                )
                removed.add(gp_id)
                created.append(
                    {
                        "staff_id": int(cur.lastrowid or 1),
                        "gameplayer_id": gp_id,
                        "gameplayer_level": lvl,
                        "registered_position": reg_pos,
                        "position": positions,
                        "stronger_foot": foot,
                        "overall": overall,
                        "ability": abilities,
                        "play_style": play_style,
                        "nation_id": nation_id,
                        "club_team_id": club_team_id,
                        "base_exp": base_exp,
                    }
                )
            if removed:
                self._remove_players_from_squads_in_tx(pid, removed)
        return created

    def use_myclub_staff_on_player(
        self, pid: int, gameplayer_id: int, staff_ids: list[int]
    ) -> dict[str, Any] | None:
        """Atomically consume EXP trainers and apply EXP + level-up to target player."""
        pid, gp_id = int(pid), int(gameplayer_id)
        sids = [int(x) for x in staff_ids if int(x) > 0]
        if gp_id <= 0 or not sids:
            return None
        with self._conn:
            p_row = self._conn.execute(
                "SELECT level, level_limit, exp_total FROM myclub_players WHERE pid = ? AND gameplayer_id = ?",
                (pid, gp_id),
            ).fetchone()
            if p_row is None:
                return None
            trainers = self._conn.execute(
                f"SELECT staff_id, base_exp FROM myclub_staff WHERE pid = ? AND staff_id IN ({','.join('?' for _ in sids)})",
                [pid, *sids],
            ).fetchall()
            if not trainers:
                return None
            exp_added = sum(int(t["base_exp"]) for t in trainers)
            pre_lvl, lvl_lim, pre_exp = int(p_row["level"]), int(p_row["level_limit"]), int(p_row["exp_total"])
            cap = max(1, min(lvl_lim, len(DEFAULT_LEVEL_NEED_EXP)))
            cap_exp = DEFAULT_LEVEL_NEED_EXP[cap - 1]
            pre_lvl, pre_exp = min(pre_lvl, cap), min(pre_exp, cap_exp)
            _, pre_to_next = _compute_level_from_exp(pre_exp, cap)
            post_exp = min(cap_exp, pre_exp + exp_added)
            exp_added = max(0, post_exp - pre_exp)
            post_lvl, post_to_next = _compute_level_from_exp(post_exp, cap)
            self._conn.execute(
                "UPDATE myclub_players SET level = ?, exp_total = ? WHERE pid = ? AND gameplayer_id = ?",
                (post_lvl, post_exp, pid, gp_id),
            )
            used_ids = [int(t["staff_id"]) for t in trainers]
            self._conn.execute(
                f"DELETE FROM myclub_staff WHERE pid = ? AND staff_id IN ({','.join('?' for _ in used_ids)})",
                [pid, *used_ids],
            )
        return {
            "gameplayer_id": gp_id,
            "exp_added": exp_added,
            "pre": (pre_lvl, lvl_lim, pre_exp, pre_to_next),
            "post": (post_lvl, lvl_lim, post_exp, post_to_next),
        }

    def recover_myclub_players(
        self, pid: int, player_ids: list[int], is_all: bool, use_coins: bool
    ) -> tuple[bool, int]:
        """Atomically restore player stamina (`tiredness = 0`) via item or myClub Coins."""
        pid = int(pid)
        prof = self.ensure_myclub_profile(pid)
        cur_gp, cur_coins = int(prof["gp"]), int(prof["pes_point"])
        now = int(time.time())
        with self._conn:
            if use_coins:
                if cur_coins < RECOVERY_COINS_COST:
                    return False, cur_coins
                new_coins = cur_coins - RECOVERY_COINS_COST
                self._sync_balances_in_tx(pid, cur_gp, new_coins, 0, -RECOVERY_COINS_COST, "stamina_recovery", now)
            else:
                itype = "RECOVERY_ALL" if is_all else "RECOVERY_ONE"
                if not self._consume_item_in_tx(pid, itype, 1) and not self._consume_item_in_tx(pid, "RECOVERY_ALL", 1):
                    return False, cur_coins
                new_coins = cur_coins
            ids = [int(x) for x in player_ids if int(x) > 0]
            if is_all or not ids:
                self._conn.execute("UPDATE myclub_players SET tiredness = 0 WHERE pid = ?", (pid,))
            else:
                self._conn.execute(
                    f"UPDATE myclub_players SET tiredness = 0 WHERE pid = ? AND gameplayer_id IN ({','.join('?' for _ in ids)})",
                    [pid, *ids],
                )
        return True, new_coins

    def apply_tactical_training(
        self, pid: int, coach_unique_id: int, use_count: int = 1
    ) -> tuple[bool, list[dict[str, Any]]]:
        pid, cuid, cnt = int(pid), int(coach_unique_id), max(1, int(use_count))
        with self._conn:
            if not self._consume_item_in_tx(pid, "TACTICS_TRAINING", cnt):
                return False, []
            if cuid > 0:
                self._conn.execute(
                    "UPDATE myclub_coaches SET adaptability_rate = MIN(?, adaptability_rate + ?) WHERE pid = ? AND coach_unique_id = ?",
                    (MAX_COACH_ADAPTABILITY_RATE, 2500 * cnt, pid, cuid),
                )
        return True, self.list_myclub_players(pid)

    def boost_coach_adaptability(self, pid: int, coach_unique_id: int, use_count: int = 1) -> dict[str, Any] | None:
        pid, cuid, cnt = int(pid), int(coach_unique_id), max(1, int(use_count))
        with self._conn:
            row = self._conn.execute(
                "SELECT * FROM myclub_coaches WHERE pid = ? AND coach_unique_id = ?", (pid, cuid)
            ).fetchone()
            if row is None or not self._consume_item_in_tx(pid, "IMPROVE_TEAM_ADAPTABILITY_RATE", cnt):
                return None
            new_rate = min(
                MAX_COACH_ADAPTABILITY_RATE,
                int(row["adaptability_rate"] or DEFAULT_COACH_ADAPTABILITY_RATE) + 5000 * cnt,
            )
            self._conn.execute(
                "UPDATE myclub_coaches SET adaptability_rate = ? WHERE pid = ? AND coach_unique_id = ?",
                (new_rate, pid, cuid),
            )
            updated = self._conn.execute(
                "SELECT * FROM myclub_coaches WHERE pid = ? AND coach_unique_id = ?", (pid, cuid)
            ).fetchone()
            return dict(updated) if updated else None

    def boost_coach_management(self, pid: int, coach_unique_id: int, use_count: int = 1) -> dict[str, Any] | None:
        pid, cuid, cnt = int(pid), int(coach_unique_id), max(1, int(use_count))
        with self._conn:
            row = self._conn.execute(
                "SELECT * FROM myclub_coaches WHERE pid = ? AND coach_unique_id = ?", (pid, cuid)
            ).fetchone()
            if row is None or not self._consume_item_in_tx(pid, "IMPROVE_MANAGEMENT", cnt):
                return None
            new_mgmt = min(MAX_COACH_MANAGEMENT, int(row["management"]) + 10 * cnt)
            self._conn.execute(
                "UPDATE myclub_coaches SET management = ? WHERE pid = ? AND coach_unique_id = ?",
                (new_mgmt, pid, cuid),
            )
            updated = self._conn.execute(
                "SELECT * FROM myclub_coaches WHERE pid = ? AND coach_unique_id = ?", (pid, cuid)
            ).fetchone()
            return dict(updated) if updated else None
