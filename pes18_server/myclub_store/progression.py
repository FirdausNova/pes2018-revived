"""Atomic post-match progression engine for myClub Phase 4b (EXP, stamina, contracts, Spirit & coach norma)."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from ..msgpack_codec import unpackb
from .constants import (
    COACH_CONTRACT_NORMA_TARGET,
    CONTRACT_MINUTES_PER_MATCH,
    DEFAULT_COACH_ADAPTABILITY_RATE,
    DEFAULT_COACH_CONTRACT_TERM,
    DEFAULT_LEVEL_NEED_EXP,
)
from .training import _compute_level_from_exp


def _parse_played_minutes(req: dict[str, Any]) -> dict[int, int]:
    """Extract {gameplayer_id: play_time_minutes} from gameplayer_played_info_list."""
    out: dict[int, int] = {}
    raw_list = req.get("gameplayer_played_info_list") or []
    if not isinstance(raw_list, (list, tuple)):
        return out
    for item in raw_list:
        obj = unpackb(item) if isinstance(item, (bytes, bytearray)) else item
        if not isinstance(obj, dict):
            continue
        gp_id = int(obj.get("gameplayer_id") or 0)
        mins = int(obj.get("play_time") or 0)
        if gp_id > 0 and mins > 0:
            out[gp_id] = max(out.get(gp_id, 0), mins)
    return out


def _count_player_events(raw_list: Any) -> dict[int, int]:
    counts: dict[int, int] = {}
    if not isinstance(raw_list, (list, tuple)):
        return counts
    for item in raw_list:
        gp_id = int(item) if isinstance(item, int) else 0
        if isinstance(item, (bytes, bytearray)):
            obj = unpackb(item)
            if isinstance(obj, dict):
                gp_id = int(obj.get("gameplayer_id") or 0)
        elif isinstance(item, dict):
            gp_id = int(item.get("gameplayer_id") or 0)
        if gp_id > 0:
            counts[gp_id] = counts.get(gp_id, 0) + 1
    return counts


class MyClubProgressionMixin:
    """Atomic SQLite post-match progression helpers (called inside record_myclub_vscom_result tx)."""

    _conn: sqlite3.Connection

    def _active_squad_and_coach_in_tx(self, pid: int) -> tuple[list[int], int]:
        prof = self._conn.execute(
            "SELECT main_squad_id FROM myclub_profiles WHERE pid = ?", (pid,)
        ).fetchone()
        main_sq_id = int(prof["main_squad_id"]) if prof else 0
        sq = self._conn.execute(
            "SELECT member_ids_json, coach_unique_id, coach_unique_ids_json FROM myclub_squads "
            "WHERE pid = ? AND squad_id = ?",
            (pid, main_sq_id),
        ).fetchone()
        if sq is None:
            sq = self._conn.execute(
                "SELECT member_ids_json, coach_unique_id, coach_unique_ids_json FROM myclub_squads "
                "WHERE pid = ? ORDER BY squad_id ASC LIMIT 1",
                (pid,),
            ).fetchone()
        if sq is None:
            return [], 0
        try:
            members = [int(x) for x in json.loads(sq["member_ids_json"] or "[]")]
        except (TypeError, ValueError):
            members = []
        coach_uid = int(sq["coach_unique_id"] or 0)
        try:
            cuids = [int(x) for x in json.loads(sq["coach_unique_ids_json"] or "[]")]
            if cuids and cuids[0] > 0:
                coach_uid = cuids[0]
        except (TypeError, ValueError):
            pass
        return members, coach_uid

    def _update_players_progression_in_tx(
        self,
        pid: int,
        played_map: dict[int, int],
        goal_counts: dict[int, int],
        assist_counts: dict[int, int],
        game_res: str,
        rank_rate: int,
    ) -> list[dict[str, Any]]:
        base_exp = 180 if game_res == "WIN" else (120 if game_res == "DRAW" else 90)
        affinity_delta = 3 if game_res == "WIN" else (2 if game_res == "DRAW" else 1)
        rows = self._conn.execute(
            "SELECT gameplayer_id, level, level_limit, exp_total, contract_term, tiredness, "
            "games, goals, assists, affinity FROM myclub_players WHERE pid = ?",
            (pid,),
        ).fetchall()
        exp_entries: list[dict[str, Any]] = []
        for r in rows:
            gp_id = int(r["gameplayer_id"])
            if gp_id in played_map:
                mins = max(1, min(90, int(played_map[gp_id])))
                g_cnt = goal_counts.get(gp_id, 0)
                a_cnt = assist_counts.get(gp_id, 0)
                scaled = max(45, int(round(base_exp * (mins / 90.0))))
                exp_gain = int(round((scaled + g_cnt * 60 + a_cnt * 40) * (rank_rate / 100.0)))
                pre_lvl, lvl_lim, pre_exp = int(r["level"]), int(r["level_limit"]), int(r["exp_total"])
                cap = max(1, min(lvl_lim, len(DEFAULT_LEVEL_NEED_EXP)))
                cap_exp = DEFAULT_LEVEL_NEED_EXP[cap - 1]
                pre_lvl = min(pre_lvl, cap)
                pre_exp = min(pre_exp, cap_exp)
                _, pre_to_next = _compute_level_from_exp(pre_exp, cap)
                if pre_lvl >= cap or pre_exp >= cap_exp:
                    exp_gain, post_exp, post_lvl, post_to_next = 0, cap_exp, cap, 0
                else:
                    post_exp = min(cap_exp, pre_exp + exp_gain)
                    exp_gain = post_exp - pre_exp
                    post_lvl, post_to_next = _compute_level_from_exp(post_exp, cap)
                new_contract = max(0, int(r["contract_term"]) - CONTRACT_MINUTES_PER_MATCH)
                drain = max(5, int(round(20 * (mins / 90.0))))
                new_tired = min(100, int(r["tiredness"]) + drain)
                new_aff = min(99, int(r["affinity"] or 80) + affinity_delta)
                self._conn.execute(
                    """
                    UPDATE myclub_players
                    SET level = ?, exp_total = ?, contract_term = ?, tiredness = ?,
                        games = games + 1, goals = goals + ?, assists = assists + ?, affinity = ?
                    WHERE pid = ? AND gameplayer_id = ?
                    """,
                    (post_lvl, post_exp, new_contract, new_tired, g_cnt, a_cnt, new_aff, pid, gp_id),
                )
                exp_entries.append(
                    {
                        "gameplayer_id": gp_id,
                        "exp_match": exp_gain,
                        "pre": [pre_lvl, lvl_lim, pre_exp, pre_to_next],
                        "post": [post_lvl, lvl_lim, post_exp, post_to_next],
                    }
                )
            elif int(r["tiredness"]) > 0:
                recovered = max(0, int(r["tiredness"]) - 25)
                self._conn.execute(
                    "UPDATE myclub_players SET tiredness = ? WHERE pid = ? AND gameplayer_id = ?",
                    (recovered, pid, gp_id),
                )
        return exp_entries

    def _update_coach_progression_in_tx(
        self, pid: int, coach_uid: int, game_res: str
    ) -> None:
        if coach_uid <= 0:
            row = self._conn.execute(
                "SELECT coach_unique_id, contract_term, adaptability_rate, current_point_vscom "
                "FROM myclub_coaches WHERE pid = ? ORDER BY coach_unique_id ASC LIMIT 1",
                (pid,),
            ).fetchone()
        else:
            row = self._conn.execute(
                "SELECT coach_unique_id, contract_term, adaptability_rate, current_point_vscom "
                "FROM myclub_coaches WHERE pid = ? AND coach_unique_id = ?",
                (pid, coach_uid),
            ).fetchone()
        if row is None:
            return
        cuid = int(row["coach_unique_id"])
        pts_add = 3 if game_res == "WIN" else (1 if game_res == "DRAW" else 0)
        new_pts = int(row["current_point_vscom"] or 0) + pts_add
        new_term = max(0, int(row["contract_term"]) - 1)
        new_adapt = min(
            DEFAULT_COACH_ADAPTABILITY_RATE,
            int(row["adaptability_rate"] or DEFAULT_COACH_ADAPTABILITY_RATE) + 2500,
        )
        if new_term == 0 and new_pts >= COACH_CONTRACT_NORMA_TARGET:
            new_term = DEFAULT_COACH_CONTRACT_TERM
            new_pts = 0
        self._conn.execute(
            """
            UPDATE myclub_coaches
            SET contract_term = ?, current_point_vscom = ?, adaptability_rate = ?
            WHERE pid = ? AND coach_unique_id = ?
            """,
            (new_term, new_pts, new_adapt, pid, cuid),
        )

    def _apply_postmatch_progression_in_tx(
        self, pid: int, req: dict[str, Any], game_res: str, rank_rate: int
    ) -> list[dict[str, Any]]:
        """Apply player EXP/stamina/contract/affinity and manager contract/norma inside an open tx."""
        members, coach_uid = self._active_squad_and_coach_in_tx(pid)
        played_map = _parse_played_minutes(req)
        if not played_map and members:
            played_map = {gid: 90 for gid in members[:11]}
        goal_counts = _count_player_events(req.get("goal_player_list"))
        assist_counts = _count_player_events(req.get("assist_player_list"))
        exp_entries = self._update_players_progression_in_tx(
            pid, played_map, goal_counts, assist_counts, game_res, rank_rate
        )
        self._update_coach_progression_in_tx(pid, coach_uid, game_res)
        return exp_entries

    def get_myclub_last_match_experience(self, pid: int) -> list[dict[str, Any]]:
        """Idempotently return latest post-match player EXP snapshot for CMD_GET_MYCLUB_GAMEPLAYER_EXPERIENCE."""
        st = self.ensure_myclub_vscom_state(int(pid))
        raw = str(st.get("last_exp_json") or "")
        if not raw:
            return []
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, list) else []
        except json.JSONDecodeError:
            return []

    def get_myclub_coach_contract_norma(self, pid: int, coach_unique_id: int) -> dict[str, Any]:
        """Return manager Contract Extension Option points & expiry flag for CMD_GET_MYCLUB_COACH_CONTRACT_NORMA."""
        pid, cuid = int(pid), int(coach_unique_id)
        self.ensure_myclub_profile(pid)
        row = None
        if cuid > 0:
            row = self._conn.execute(
                "SELECT contract_term, current_point_division, current_point_sim, current_point_vscom "
                "FROM myclub_coaches WHERE pid = ? AND coach_unique_id = ?",
                (pid, cuid),
            ).fetchone()
        if row is None:
            row = self._conn.execute(
                "SELECT contract_term, current_point_division, current_point_sim, current_point_vscom "
                "FROM myclub_coaches WHERE pid = ? ORDER BY coach_unique_id ASC LIMIT 1",
                (pid,),
            ).fetchone()
        if row is None:
            return {
                "current_point_division": 0,
                "current_point_sim": 0,
                "current_point_vscom": 0,
                "norma_point_division": COACH_CONTRACT_NORMA_TARGET,
                "norma_point_sim": COACH_CONTRACT_NORMA_TARGET,
                "norma_point_vscom": COACH_CONTRACT_NORMA_TARGET,
                "is_contract_end": "NO",
            }
        return {
            "current_point_division": int(row["current_point_division"] or 0),
            "current_point_sim": int(row["current_point_sim"] or 0),
            "current_point_vscom": int(row["current_point_vscom"] or 0),
            "norma_point_division": COACH_CONTRACT_NORMA_TARGET,
            "norma_point_sim": COACH_CONTRACT_NORMA_TARGET,
            "norma_point_vscom": COACH_CONTRACT_NORMA_TARGET,
            "is_contract_end": "YES" if int(row["contract_term"]) <= 0 else "NO",
        }
