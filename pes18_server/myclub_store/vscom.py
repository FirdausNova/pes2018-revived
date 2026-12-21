"""Server-authoritative SQLite store for myClub Phase 4a VS COM matches and bonuses."""

from __future__ import annotations

import datetime
import json
import random
import sqlite3
import time
from typing import Any

from ..msgpack_codec import unpackb
from .recruit_catalog import get_active_recruit_players, get_team_name
from .recruit_pool import (
    MARKET_COACHES,
    RecruitPlayer,
    compute_rate_info,
    filter_players_for_scouts,
)

# Verified PES2018.exe enum @ 0x1402B7260
CPU_LEVEL_ORDER: tuple[str, ...] = ("VERYEASY", "EASY", "NORMAL", "HARD", "VERYHARD", "HARDEST", "LEGEND")

# Rarity window & player level per CPU tier for realistic COM opponents
_CPU_TIER_PROFILE: dict[str, tuple[int, int, int, int]] = {
    # cpu_level: (min_rarity, max_rarity, player_level, game_rank_rate_x100)
    "VERYEASY": (0, 1, 10, 100),
    "EASY": (0, 2, 15, 105),
    "NORMAL": (1, 2, 20, 115),
    "HARD": (1, 3, 25, 125),
    "VERYHARD": (2, 4, 28, 135),
    "HARDEST": (3, 4, 30, 150),
    "LEGEND": (3, 4, 35, 175),
}

_COM_CLUBS_BY_TIER: dict[str, tuple[tuple[int, str, str], ...]] = {
    "VERYEASY": ((186, "UD LAS PALMAS", "LPA"), (179, "GETAFE CF", "GET"), (191, "CD LEGANES", "LEG")),
    "EASY": ((176, "REAL BETIS", "BET"), (195, "CELTA VIGO", "CEL"), (188, "UDINESE", "UDI")),
    "NORMAL": ((101, "ARSENAL FC", "ARS"), (125, "AS ROMA", "ROM"), (119, "AC MILAN", "MIL"), (116, "OLYMPIQUE LYON", "OL")),
    "HARD": ((103, "LIVERPOOL FC", "LIV"), (122, "SSC NAPOLI", "NAP"), (110, "VALENCIA CF", "VAL"), (172, "ATLETICO MADRID", "ATM")),
    "VERYHARD": ((120, "JUVENTUS FC", "JUV"), (114, "PARIS SG", "PSG"), (102, "CHELSEA FC", "CHE"), (173, "MANCHESTER CITY", "MCI")),
    "HARDEST": ((108, "FC BARCELONA", "FCB"), (109, "REAL MADRID", "RMA"), (120, "JUVENTUS FC", "JUV"), (114, "PARIS SG", "PSG")),
    "LEGEND": ((108, "FC BARCELONA", "FCB"), (109, "REAL MADRID", "RMA"), (173, "MANCHESTER CITY", "MCI"), (114, "PARIS SG", "PSG")),
}

_SCOUT_REWARD_SKILLS: tuple[str, ...] = (
    "LEAGUE_ENG", "LEAGUE_SPA", "LEAGUE_ITA", "LEAGUE_FRA",
    "POSITION_CF", "POSITION_CMF", "POSITION_CB", "NATION_EURO", "NATION_AME",
)


def _normalize_cpu_level(raw: Any) -> str:
    s = str(raw or "NORMAL").strip().upper()
    return s if s in CPU_LEVEL_ORDER else "NORMAL"


def _step_cpu_level(current: str, delta: int) -> str:
    idx = CPU_LEVEL_ORDER.index(_normalize_cpu_level(current))
    nxt = max(0, min(len(CPU_LEVEL_ORDER) - 1, idx + delta))
    return CPU_LEVEL_ORDER[nxt]


def _pick_group(pool: list[RecruitPlayer], group: str, count: int, used: set[int], rng: random.Random) -> list[RecruitPlayer]:
    avail = [p for p in pool if p.pos_group == group and p.gameplayer_id not in used]
    if len(avail) < count:
        extra = [p for p in get_active_recruit_players() if p.pos_group == group and p.gameplayer_id not in used]
        avail = avail + [p for p in extra if p not in avail]
    chosen = rng.sample(avail, k=min(count, len(avail))) if avail else []
    for p in chosen:
        used.add(p.gameplayer_id)
    return chosen


def _parse_team_ids(raw_team: Any) -> tuple[int, int]:
    """Extract (home_team_id, away_team_id) from CMD_SET_MYCLUB_VSCOM_GAMERESULT `team` uint list."""
    if isinstance(raw_team, (list, tuple)) and len(raw_team) >= 2:
        t0, t1 = raw_team[0], raw_team[1]
        if isinstance(t0, int) and isinstance(t1, int):
            return int(t0), int(t1)
    return 0, 0


def _score_from_entry(obj: dict[str, Any]) -> int:
    if "score" in obj:
        return int(obj.get("score") or 0)
    return (
        int(obj.get("score_1st") or 0)
        + int(obj.get("score_2nd") or 0)
        + int(obj.get("score_ex1st") or 0)
        + int(obj.get("score_ex2nd") or 0)
    )


def _parse_vscom_scores(req: dict[str, Any]) -> tuple[int, int]:
    """Extract (home_score, away_score) from `score` (real wire format) or `team` (fallback).

    Verified in PES2018.exe sub_1418CC8D0 @ 0x1418CD28A..0x1418CD57E:
    `req["score"]` is a 2-element list of packb({score_1st, score_2nd, score_ex1st, score_ex2nd, score_pk}).
    """
    for key in ("score", "team"):
        raw = req.get(key)
        entries: list[dict[str, Any]] = []
        if isinstance(raw, (bytes, bytearray)):
            obj = unpackb(raw)
            if isinstance(obj, dict):
                entries.append(obj)
        elif isinstance(raw, dict):
            entries.append(raw)
        elif isinstance(raw, (list, tuple)):
            for item in raw:
                obj = unpackb(item) if isinstance(item, (bytes, bytearray)) else item
                if isinstance(obj, dict):
                    entries.append(obj)
        if len(entries) >= 2:
            return _score_from_entry(entries[0]), _score_from_entry(entries[1])
        if len(entries) == 1:
            return _score_from_entry(entries[0]), 0
    return 0, 0


def _resolve_vscom_result(req: dict[str, Any], user_team_id: int) -> tuple[str, int, int]:
    """Return (game_res, user_goals, opp_goals) accounting for HOME/AWAY side."""
    winner_side = str(req.get("winner_side") or "WINNER_NONE").strip().upper()
    h_score, a_score = _parse_vscom_scores(req)
    t_home, t_away = _parse_team_ids(req.get("team"))
    user_is_away = bool(user_team_id > 0 and t_away == user_team_id and t_home != user_team_id)
    user_goals, opp_goals = (a_score, h_score) if user_is_away else (h_score, a_score)
    user_win = "WINNER_AWAY" if user_is_away else "WINNER_HOME"
    opp_win = "WINNER_HOME" if user_is_away else "WINNER_AWAY"
    if winner_side == user_win or (winner_side not in (user_win, opp_win) and user_goals > opp_goals):
        return "WIN", user_goals, opp_goals
    if winner_side == opp_win or (winner_side not in (user_win, opp_win) and user_goals < opp_goals):
        return "LOSE", user_goals, opp_goals
    return "DRAW", user_goals, opp_goals


def _compute_vscom_outcome(
    pid: int, st: dict[str, Any], req: dict[str, Any], user_team_id: int = 0
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Compute updated VS COM stats, CPU difficulty ladder step, GP reward, and free Scout."""
    old_level = _normalize_cpu_level(req.get("cpu_level") or st["cpu_level"])
    game_res, user_goals, opp_goals = _resolve_vscom_result(req, user_team_id)
    streak = int(st["level_streak"])
    new_level = old_level
    if game_res == "WIN":
        streak = streak + 1 if streak > 0 else 1
        if streak >= 2:
            new_level, streak = _step_cpu_level(old_level, 1), 0
    elif game_res == "LOSE":
        streak = streak - 1 if streak < 0 else -1
        if streak <= -2:
            new_level, streak = _step_cpu_level(old_level, -1), 0
    else:
        streak = 0

    match_num = int(st["match_num"]) + 1
    cont_win = (int(st["cont_win_num"]) + 1) if game_res == "WIN" else 0
    today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    is_first_win = game_res == "WIN" and str(st["first_win_day"]) != today
    base_gp = 1200 if game_res == "WIN" else (700 if game_res == "DRAW" else 450)
    rank_rate, team_rate = _CPU_TIER_PROFILE[old_level][3], 110
    gp_bonus_list = [
        {"bonus_kind": "TEAM_LEVEL", "bonus_rate": team_rate},
        {"bonus_kind": "GAME_RANK", "bonus_rate": rank_rate},
    ]
    gain_gp = int(round(base_gp * (team_rate / 100.0) * (rank_rate / 100.0))) + (3000 if is_first_win else 0)
    rng = random.Random(int(time.time() * 1000) ^ (pid << 4) ^ match_num)
    scout_skill = rng.choice(_SCOUT_REWARD_SKILLS)
    scout_grade = 4 if (game_res == "WIN" and old_level in ("VERYHARD", "HARDEST", "LEGEND")) else (
        3 if game_res == "WIN" else (2 if game_res == "DRAW" else 1)
    )
    scout_id = 6000 + (_SCOUT_REWARD_SKILLS.index(scout_skill) * 10) + scout_grade
    scout_row = {
        "agent_id": scout_id, "agent_type": "SCOUT", "skill": scout_skill, "grade": scout_grade,
        "team_id": 0, "nation_id": 0, "count": 1, "target_level": 1, "name": "", "sell_gp": scout_grade * 100, "bgm_id": 0,
    }
    stats_next = {
        "cpu_level": new_level, "match_num": match_num,
        "win_num": int(st["win_num"]) + (1 if game_res == "WIN" else 0),
        "draw_num": int(st["draw_num"]) + (1 if game_res == "DRAW" else 0),
        "lose_num": int(st["lose_num"]) + (1 if game_res == "LOSE" else 0),
        "cont_win_num": cont_win, "cont_win_max": max(int(st["cont_win_max"]), cont_win),
        "goal": int(st["goal"]) + max(0, user_goals), "lost_goal": int(st["lost_goal"]) + max(0, opp_goals),
        "level_streak": streak, "first_win_day": today if is_first_win else str(st["first_win_day"]),
    }
    bonus = {
        "gain_gp": gain_gp, "base_gp": base_gp, "gp_bonus_list": gp_bonus_list,
        "game_res": game_res, "match_num": match_num, "old_cpu_level": old_level, "new_cpu_level": new_level,
        "is_first_win": "YES" if is_first_win else "NO",
        "is_cpu_match_ss_trophy": "YES" if (game_res == "WIN" and old_level in ("HARDEST", "LEGEND") and cont_win >= 6) else "NO",
        "scout": scout_row,
    }
    return stats_next, bonus


class MyClubVscomMixin:
    """SQLite persistence and opponent/bonus generation for myClub Phase 4a VS COM."""

    _conn: sqlite3.Connection

    def ensure_myclub_vscom_state(self, pid: int) -> dict[str, Any]:
        pid = int(pid)
        row = self._conn.execute("SELECT * FROM myclub_vscom_state WHERE pid = ?", (pid,)).fetchone()
        if row is not None:
            return dict(row)
        now = int(time.time())
        with self._conn:
            self._conn.execute(
                "INSERT OR IGNORE INTO myclub_vscom_state (pid, updated_at) VALUES (?, ?)",
                (pid, now),
            )
        row = self._conn.execute("SELECT * FROM myclub_vscom_state WHERE pid = ?", (pid,)).fetchone()
        return dict(row)

    def build_myclub_vscom_opponent(
        self,
        pid: int,
        is_coach_mode: bool = False,
        is_team_power_lv: bool = False,
    ) -> dict[str, Any]:
        """Generate an authentic 18-man COM opponent squad scaled to the user's current cpu_level."""
        pid = int(pid)
        self.ensure_myclub_profile(pid)
        st = self.ensure_myclub_vscom_state(pid)
        cup_opp = self.get_active_compev_opponent(pid)
        cpu_level = _normalize_cpu_level(cup_opp["cpu_level"] if cup_opp else st["cpu_level"])
        min_r, max_r, p_lvl, _ = _CPU_TIER_PROFILE[cpu_level]
        rng = random.Random(int(time.time() * 1000) ^ (pid << 8) ^ int(st["match_num"]))

        all_players = list(get_active_recruit_players())
        tier_pool = [p for p in all_players if min_r <= p.rarity <= max_r] or all_players
        used: set[int] = set()
        starters = (
            _pick_group(tier_pool, "GK", 1, used, rng)
            + _pick_group(tier_pool, "DF", 4, used, rng)
            + _pick_group(tier_pool, "MF", 4, used, rng)
            + _pick_group(tier_pool, "FW", 2, used, rng)
        )
        bench = (
            _pick_group(tier_pool, "GK", 1, used, rng)
            + _pick_group(tier_pool, "DF", 2, used, rng)
            + _pick_group(tier_pool, "MF", 2, used, rng)
            + _pick_group(tier_pool, "FW", 2, used, rng)
        )
        squad_players = (starters + bench)[:18]
        if len(squad_players) < 18:
            rem = [p for p in all_players if p.gameplayer_id not in used]
            squad_players.extend(rem[: 18 - len(squad_players)])

        if cup_opp:
            club_id, fallback_name, short_name = cup_opp["team_id"], cup_opp["name"], cup_opp["short"]
        else:
            tier_clubs = _COM_CLUBS_BY_TIER.get(cpu_level) or _COM_CLUBS_BY_TIER["NORMAL"]
            club_id, fallback_name, short_name = rng.choice(tier_clubs)
        cpk_name = get_team_name(club_id)
        team_name = cpk_name if not cpk_name.startswith("Club #") else fallback_name
        coach_id = int(rng.choice(MARKET_COACHES)["coach_id"])
        # Verified in PES2018.exe sub_140EE5930 @ 0x140EE5A53 & sub_141A91130 @ 0x141A92F37:
        # pid == 0xFFFFFFFF (uint32 -> -1 signed) triggers authentic Team.bin COM club loader via base_team_id!
        cpu_pid = 0xFFFFFFFF
        return {
            "side": "AWAY",
            "cpu_level": cpu_level,
            "team_name": team_name[:32],
            "team_name_short": short_name,
            "base_team_id": club_id,
            "coach_id": coach_id,
            "cpu_pid": cpu_pid,
            "player_level": p_lvl,
            "member_ids": [p.gameplayer_id for p in squad_players],
            "is_coach_mode": bool(is_coach_mode),
            "is_team_power_lv": bool(is_team_power_lv),
        }

    def record_myclub_vscom_result(
        self, pid: int, req: dict[str, Any], match_key: str | None = None
    ) -> dict[str, Any]:
        """Atomically persist VS COM result, GP, Scout, EXP/stamina/contracts & coach norma."""
        pid = int(pid)
        prof = self.ensure_myclub_profile(pid)
        st = self.ensure_myclub_vscom_state(pid)
        nxt, bonus = _compute_vscom_outcome(pid, st, req, user_team_id=int(prof.get("base_team_id") or 0))
        scout, gain_gp, now = bonus["scout"], int(bonus["gain_gp"]), int(time.time())
        rank_rate = _CPU_TIER_PROFILE[bonus["old_cpu_level"]][3]
        with self._conn:
            if match_key:
                if self._conn.execute("SELECT 1 FROM myclub_match_dedup WHERE match_key = ?", (match_key,)).fetchone():
                    cached = self.claim_myclub_game_bonus(pid)
                    cached["cont_win_num"] = int(st["cont_win_num"])
                    cached["deduplicated"] = True
                    return cached
                self._conn.execute(
                    "INSERT INTO myclub_match_dedup (match_key, pid, created_at) VALUES (?, ?, ?)",
                    (match_key, pid, now),
                )
            cur_gp = int(self._conn.execute("SELECT gp FROM myclub_profiles WHERE pid = ?", (pid,)).fetchone()["gp"])
            new_gp = cur_gp + gain_gp
            self._conn.execute("UPDATE myclub_profiles SET gp = ?, updated_at = ? WHERE pid = ?", (new_gp, now, pid))
            self._conn.execute("UPDATE players SET gp = ? WHERE pid = ?", (new_gp, pid))
            self._conn.execute(
                "INSERT INTO myclub_economy_ledger (pid, delta_gp, delta_coins, reason, created_at) VALUES (?, ?, 0, ?, ?)",
                (pid, gain_gp, f"vscom_match:{bonus['game_res']}:{bonus['old_cpu_level']}", now),
            )
            self._conn.execute(
                "INSERT INTO myclub_owned_agents (pid, agent_id, agent_type, skill, grade, team_id, nation_id, count, target_level, name, sell_gp, bgm_id) "
                "VALUES (?, ?, 'SCOUT', ?, ?, 0, 0, 1, 1, '', ?, 0) "
                "ON CONFLICT(pid, agent_id, agent_type, skill, grade, team_id, nation_id) DO UPDATE SET count = count + 1",
                (pid, int(scout["agent_id"]), str(scout["skill"]), int(scout["grade"]), int(scout["sell_gp"])),
            )
            exp_entries = self._apply_postmatch_progression_in_tx(pid, req, bonus["game_res"], rank_rate)
            u_g = nxt["goal"] - int(st["goal"])
            o_g = nxt["lost_goal"] - int(st["lost_goal"])
            self._record_vscom_match_in_tx(pid, prof, req, bonus["game_res"], u_g, o_g, nxt["match_num"], now)
            self._advance_active_compev_in_tx(pid, bonus["game_res"], u_g, o_g, now)
            self._conn.execute(
                "UPDATE myclub_vscom_state SET cpu_level=?, match_num=?, win_num=?, draw_num=?, lose_num=?, "
                "cont_win_num=?, cont_win_max=?, goal=?, lost_goal=?, level_streak=?, first_win_day=?, "
                "last_bonus_json=?, last_exp_json=?, bonus_claimed=0, updated_at=? WHERE pid=?",
                (
                    nxt["cpu_level"], nxt["match_num"], nxt["win_num"], nxt["draw_num"], nxt["lose_num"],
                    nxt["cont_win_num"], nxt["cont_win_max"], nxt["goal"], nxt["lost_goal"], nxt["level_streak"],
                    nxt["first_win_day"], json.dumps(bonus), json.dumps(exp_entries), now, pid,
                ),
            )
        bonus["gp"], bonus["cont_win_num"], bonus["deduplicated"] = new_gp, nxt["cont_win_num"], False
        return bonus

    def claim_myclub_game_bonus(self, pid: int) -> dict[str, Any]:
        """Return latest post-match bonus snapshot for CMD_GET_MYCLUB_GAME_BONUS (idempotent)."""
        pid = int(pid)
        prof = self.ensure_myclub_profile(pid)
        st = self.ensure_myclub_vscom_state(pid)
        raw = str(st.get("last_bonus_json") or "")
        bonus: dict[str, Any] = {}
        if raw:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    bonus = parsed
            except json.JSONDecodeError:
                bonus = {}
        with self._conn:
            self._conn.execute("UPDATE myclub_vscom_state SET bonus_claimed = 1 WHERE pid = ?", (pid,))
        scout = bonus.get("scout") or {
            "agent_id": 6001, "agent_type": "SCOUT", "skill": "LEAGUE_ENG", "grade": 2,
            "team_id": 0, "nation_id": 0, "count": 1, "target_level": 1, "name": "", "sell_gp": 200, "bgm_id": 0,
        }
        pool = filter_players_for_scouts([scout])
        rt, cnts = compute_rate_info(pool)
        return {
            "gain_gp": int(bonus.get("gain_gp") or 0),
            "gp": int(prof["gp"]),
            "scout": scout,
            "scout_rate_table": rt,
            "scout_rate_counts": cnts,
            "gp_bonus_list": list(bonus.get("gp_bonus_list") or []),
            "base_gp": int(bonus.get("base_gp") or 0),
            "game_res": str(bonus.get("game_res") or "WIN"),
            "match_num": int(bonus.get("match_num") or st["match_num"]),
            "new_cpu_level": _normalize_cpu_level(bonus.get("new_cpu_level") or st["cpu_level"]),
            "old_cpu_level": _normalize_cpu_level(bonus.get("old_cpu_level") or st["cpu_level"]),
            "is_first_win": str(bonus.get("is_first_win") or "NO"),
            "is_cpu_match_ss_trophy": str(bonus.get("is_cpu_match_ss_trophy") or "NO"),
        }

    def get_myclub_squad_bonus_targets(self, compe_id: int) -> tuple[list[int], int]:
        """Return featured squad-bonus target player IDs for CMD_GET_MYCLUB_SQUAD_BONUS_TARGET_PLAYERLIST."""
        pool = sorted(
            get_active_recruit_players(),
            key=lambda p: (p.rarity, p.ovr, -p.gameplayer_id),
            reverse=True,
        )
        # Deterministic slice per compe_id (top 50 featured players, need 1 for squad bonus)
        ids = [p.gameplayer_id for p in pool[:50]]
        return ids, (1 if int(compe_id or 0) > 0 else 0)

    def _record_vscom_match_in_tx(
        self, pid: int, prof: dict[str, Any], req: dict[str, Any],
        game_res: str, u_g: int, o_g: int, match_num: int, now: int,
    ) -> None:
        u_tid = int(prof.get("base_team_id") or 108)
        t_h, t_a = _parse_team_ids(req.get("team"))
        opp_tid = (t_h if t_a == u_tid and t_h > 0 else (t_a if t_a > 0 else 0))
        if opp_tid <= 0:
            cup_opp = self.get_active_compev_opponent(pid)
            opp_tid = int(cup_opp["team_id"]) if cup_opp else 101
        opp_name = get_team_name(opp_tid)
        ws = "WINNER_HOME" if game_res == "WIN" else ("WINNER_AWAY" if game_res == "LOSE" else "WINNER_NONE")
        self._insert_match_row((
            f"vscom_{pid}_{match_num}", 0, now, pid, 0, str(prof.get("team_name") or f"Player{pid}"), opp_name,
            u_tid, opp_tid, int(u_g), int(o_g), 0, 0, ws, "NORMAL_END", "VSCOM", 400, 400, 400, 400,
        ))
