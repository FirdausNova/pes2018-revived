"""Server-authoritative Agents, Scouts, Managers, and Loan Players persistence for myClub Phase 3."""

from __future__ import annotations

import sqlite3
import time
from typing import Any

from .constants import (
    DEFAULT_COACH_ADAPTABILITY_RATE,
    DEFAULT_COACH_CONTRACT_TERM,
    DEFAULT_LEVEL_NEED_EXP,
    DEFAULT_PLAYER_CONTRACT_TERM,
)
from .recruit_catalog import get_active_coach_ids, get_active_recruit_players
from .recruit_pool import (
    LOAN_PLAYER_BY_ID,
    LOAN_PLAYERS,
    MARKET_COACH_BY_ID,
    MARKET_COACHES,
    build_lottery_ball_counts,
    compute_rate_info,
    filter_players_for_agent,
    filter_players_for_scouts,
    roll_player_from_pool,
)


class MyClubAgentsMixin:
    """Atomic Agent/Scout ball-spin, Manager Market, and Loan Player operations."""

    _conn: sqlite3.Connection

    def list_myclub_market_agents(self, pid: int) -> list[tuple[dict[str, Any], list[int], list[int], int]]:
        """Return (agent_def, rate_table[5], rate_player_num[5], use_count) for all Market Agents."""
        pid = int(pid)
        self.ensure_myclub_profile(pid)
        rows = self._conn.execute(
            "SELECT agent_id, use_count FROM myclub_agent_usage WHERE pid = ?",
            (pid,),
        ).fetchall()
        used = {int(r["agent_id"]): int(r["use_count"]) for r in rows}
        out: list[tuple[dict[str, Any], list[int], list[int], int]] = []
        for ag in self.get_effective_market_agents():
            pool = filter_players_for_agent(ag)
            rt, cnts = compute_rate_info(pool)
            out.append((ag, rt, cnts, used.get(int(ag["agent_id"]), 0)))
        return out

    def _pool_for_agent_id(self, agent_id: int) -> list[Any]:
        aid = int(agent_id)
        ag_def = self.get_effective_market_agent_by_id(aid)
        if ag_def is not None:
            return filter_players_for_agent(ag_def)
        if aid == 9001:
            return filter_players_for_agent({"min_rarity": 2, "max_rarity": 4})
        return [p for p in get_active_recruit_players() if not p.is_legend]

    def list_myclub_owned_agents(self, pid: int) -> list[tuple[dict[str, Any], list[int], list[int]]]:
        """Return (owned_row, rate_table[5], rate_player_num[5]) for owned Scouts & Special Agents."""
        pid = int(pid)
        self.ensure_myclub_profile(pid)
        rows = self._conn.execute(
            "SELECT * FROM myclub_owned_agents WHERE pid = ? AND count > 0 ORDER BY agent_type DESC, grade DESC, agent_id ASC",
            (pid,),
        ).fetchall()
        out: list[tuple[dict[str, Any], list[int], list[int]]] = []
        for r in rows:
            row = dict(r)
            pool = filter_players_for_scouts([row]) if row["agent_type"] == "SCOUT" else self._pool_for_agent_id(int(row["agent_id"]))
            rt, cnts = compute_rate_info(pool)
            out.append((row, rt, cnts))
        return out

    def count_myclub_owned_scouts(self, pid: int) -> int:
        row = self._conn.execute(
            "SELECT COALESCE(SUM(count), 0) AS c FROM myclub_owned_agents WHERE pid = ? AND agent_type = 'SCOUT'",
            (int(pid),),
        ).fetchone()
        return int(row["c"]) if row else 0

    def buy_myclub_market_agent(self, pid: int, agent_id: int, use_coins: bool = False) -> tuple[bool, dict[str, int]]:
        """Step 1 of 2-step ball-spin: atomically deduct GP/Coins and grant +1 owned agent."""
        pid, agent_id = int(pid), int(agent_id)
        prof = self.ensure_myclub_profile(pid)
        ag = self.get_effective_market_agent_by_id(agent_id)
        if ag is None:
            return False, {"lose_pes_point": 0, "gp": int(prof["gp"]), "pes_point": int(prof["pes_point"])}
        cost_gp = 0 if use_coins else int(ag["gp"])
        cost_coins = int(ag["pes_point"]) if use_coins else 0
        now = int(time.time())
        with self._conn:
            p = self._conn.execute("SELECT gp, pes_point FROM myclub_profiles WHERE pid = ?", (pid,)).fetchone()
            cur_gp, cur_coins = int(p["gp"]), int(p["pes_point"])
            limit_cnt = int(ag.get("limit_count") or 0)
            if limit_cnt > 0:
                u = self._conn.execute(
                    "SELECT use_count FROM myclub_agent_usage WHERE pid = ? AND agent_id = ?",
                    (pid, agent_id),
                ).fetchone()
                if u and int(u["use_count"]) >= limit_cnt:
                    return False, {"lose_pes_point": 0, "gp": cur_gp, "pes_point": cur_coins}
            if cur_gp < cost_gp or cur_coins < cost_coins:
                return False, {"lose_pes_point": 0, "gp": cur_gp, "pes_point": cur_coins}
            new_gp, new_coins = cur_gp - cost_gp, cur_coins - cost_coins
            self._conn.execute(
                "UPDATE myclub_profiles SET gp = ?, pes_point = ?, updated_at = ? WHERE pid = ?",
                (new_gp, new_coins, now, pid),
            )
            self._conn.execute("UPDATE players SET gp = ?, pes_point = ? WHERE pid = ?", (new_gp, new_coins, pid))
            self._conn.execute(
                """
                INSERT INTO myclub_economy_ledger (pid, delta_gp, delta_coins, reason, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (pid, -cost_gp, -cost_coins, f"buy_agent:{agent_id}", now),
            )
            self._conn.execute(
                """
                INSERT INTO myclub_owned_agents
                    (pid, agent_id, agent_type, skill, grade, team_id, nation_id, count, target_level, name, sell_gp, bgm_id)
                VALUES (?, ?, ?, ?, ?, 0, 0, 1, ?, ?, 0, ?)
                ON CONFLICT(pid, agent_id, agent_type, skill, grade, team_id, nation_id)
                DO UPDATE SET count = count + 1
                """,
                (pid, agent_id, str(ag["type"]), str(ag["skill"]), int(ag["grade"]), int(ag["target_level"]), str(ag["name"]), int(ag["bgm_id"])),
            )
            self._conn.execute(
                """
                INSERT INTO myclub_agent_usage (pid, agent_id, use_count) VALUES (?, ?, 1)
                ON CONFLICT(pid, agent_id) DO UPDATE SET use_count = use_count + 1
                """,
                (pid, agent_id),
            )
        return True, {"lose_pes_point": cost_coins, "gp": new_gp, "pes_point": new_coins}

    def _find_owned_agent_row(self, pid: int, spec: dict[str, Any]) -> dict[str, Any] | None:
        aid = int(spec.get("agent_id") or 0)
        atype = str(spec.get("type") or "")
        skill = str(spec.get("skill") or "")
        grade = int(spec.get("grade") or 0)
        tid = int(spec.get("team_id") or 0)
        nid = int(spec.get("nation_id") or 0)
        row = self._conn.execute(
            """
            SELECT * FROM myclub_owned_agents
            WHERE pid = ? AND agent_id = ? AND count > 0
              AND (? = '' OR agent_type = ?)
              AND (? = '' OR skill = ?)
              AND (? = 0 OR grade = ?)
              AND team_id = ? AND nation_id = ?
            LIMIT 1
            """,
            (pid, aid, atype, atype, skill, skill, grade, grade, tid, nid),
        ).fetchone()
        if row is None and aid > 0:
            row = self._conn.execute(
                "SELECT * FROM myclub_owned_agents WHERE pid = ? AND agent_id = ? AND count > 0 LIMIT 1",
                (pid, aid),
            ).fetchone()
        return dict(row) if row else None

    def _advance_agent_tutorial_in_tx(self, pid: int, is_scout: bool, now: int) -> None:
        self._conn.execute(
            "INSERT INTO myclub_economy_ledger (pid, delta_gp, delta_coins, reason, created_at) VALUES (?, 0, 0, ?, ?)",
            (pid, "use_agent:scout" if is_scout else "use_agent:special", now),
        )
        row = self._conn.execute("SELECT progress_status FROM myclub_profiles WHERE pid = ?", (pid,)).fetchone()
        cur_prog = str(row["progress_status"] or "") if row is not None else ""
        nxt_prog = cur_prog
        if cur_prog == "PROGRESS_CONTRACT_SPECIAL_AGENT" and not is_scout:
            nxt_prog = "PROGRESS_SCOUT_SETTING"
        elif cur_prog == "PROGRESS_SCOUT_SETTING" and is_scout:
            nxt_prog = "PROGRESS_ACHIEVEMENT_LIST"
        self._conn.execute(
            "UPDATE myclub_profiles SET total_get_player_num = total_get_player_num + 1, progress_status = ?, updated_at = ? WHERE pid = ?",
            (nxt_prog, now, pid),
        )

    def use_myclub_agents(self, pid: int, agent_specs: list[dict[str, Any]]) -> tuple[bool, dict[str, Any]]:
        """Step 2 of ball-spin / Scout combo signing: consume owned agents & sign rolled DP4 player."""
        pid = int(pid)
        self.ensure_myclub_profile(pid)
        if not agent_specs:
            return False, {}
        with self._conn:
            matched: list[dict[str, Any]] = []
            for spec in agent_specs[:3]:
                row = self._find_owned_agent_row(pid, spec)
                if row is None:
                    return False, {}
                matched.append(row)
            is_scout = all(m["agent_type"] == "SCOUT" for m in matched)
            if is_scout:
                candidates = filter_players_for_scouts(matched)
                target_level = 1
            else:
                candidates = self._pool_for_agent_id(int(matched[0]["agent_id"]))
                target_level = max(1, int(matched[0].get("target_level") or 30))
            owned_rows = self._conn.execute(
                "SELECT gameplayer_id, uniform_number FROM myclub_players WHERE pid = ?",
                (pid,),
            ).fetchall()
            owned_ids = {int(r["gameplayer_id"]) for r in owned_rows}
            used_nums = {int(r["uniform_number"]) for r in owned_rows}
            rolled = roll_player_from_pool(candidates, owned_ids)
            uni = next((n for n in range(1, 100) if n not in used_nums), 99)
            exp_total = DEFAULT_LEVEL_NEED_EXP[min(target_level - 1, len(DEFAULT_LEVEL_NEED_EXP) - 1)]
            self._conn.execute(
                """
                INSERT INTO myclub_players
                    (pid, gameplayer_id, level, level_limit, exp_total, contract_term,
                     tiredness, uniform_number, games, goals, assists, is_protected)
                VALUES (?, ?, ?, 30, ?, ?, 0, ?, 0, 0, 0, 0)
                ON CONFLICT(pid, gameplayer_id) DO UPDATE SET
                    level = MAX(level, excluded.level),
                    exp_total = MAX(exp_total, excluded.exp_total),
                    contract_term = MAX(contract_term, excluded.contract_term)
                """,
                (pid, rolled.gameplayer_id, target_level, exp_total, DEFAULT_PLAYER_CONTRACT_TERM, uni),
            )
            for m in matched:
                self._conn.execute(
                    """
                    UPDATE myclub_owned_agents SET count = count - 1
                    WHERE pid = ? AND agent_id = ? AND agent_type = ? AND skill = ? AND grade = ? AND team_id = ? AND nation_id = ?
                    """,
                    (pid, int(m["agent_id"]), str(m["agent_type"]), str(m["skill"]), int(m["grade"]), int(m["team_id"]), int(m["nation_id"])),
                )
            now = int(time.time())
            self._conn.execute("DELETE FROM myclub_owned_agents WHERE pid = ? AND count <= 0", (pid,))
            self._advance_agent_tutorial_in_tx(pid, is_scout, now)
            p_row = dict(
                self._conn.execute(
                    "SELECT * FROM myclub_players WHERE pid = ? AND gameplayer_id = ?",
                    (pid, rolled.gameplayer_id),
                ).fetchone()
            )
        balls = build_lottery_ball_counts(candidates or list(get_active_recruit_players()), rolled.rarity)
        effect = 1 if rolled.rarity >= 4 else 0
        return True, {"player": p_row, "lottery_ball_cnt_list": balls, "lottery_effect": effect}

    def sell_myclub_scouts(self, pid: int, agent_specs: list[dict[str, Any]]) -> tuple[int, int]:
        """Atomically release selected owned Scouts and credit GP."""
        pid = int(pid)
        prof = self.ensure_myclub_profile(pid)
        gain_gp = 0
        now = int(time.time())
        with self._conn:
            for spec in agent_specs:
                row = self._find_owned_agent_row(pid, spec)
                if row is None or row["agent_type"] != "SCOUT":
                    continue
                gain_gp += max(100, int(row.get("sell_gp") or int(row["grade"]) * 100))
                self._conn.execute(
                    """
                    UPDATE myclub_owned_agents SET count = count - 1
                    WHERE pid = ? AND agent_id = ? AND agent_type = ? AND skill = ? AND grade = ? AND team_id = ? AND nation_id = ?
                    """,
                    (pid, int(row["agent_id"]), str(row["agent_type"]), str(row["skill"]), int(row["grade"]), int(row["team_id"]), int(row["nation_id"])),
                )
            self._conn.execute("DELETE FROM myclub_owned_agents WHERE pid = ? AND count <= 0", (pid,))
            cur_gp = int(self._conn.execute("SELECT gp FROM myclub_profiles WHERE pid = ?", (pid,)).fetchone()["gp"])
            new_gp = cur_gp + gain_gp
            if gain_gp > 0:
                self._conn.execute("UPDATE myclub_profiles SET gp = ?, updated_at = ? WHERE pid = ?", (new_gp, now, pid))
                self._conn.execute("UPDATE players SET gp = ? WHERE pid = ?", (new_gp, pid))
                self._conn.execute(
                    "INSERT INTO myclub_economy_ledger (pid, delta_gp, delta_coins, reason, created_at) VALUES (?, ?, 0, 'sell_scout', ?)",
                    (pid, gain_gp, now),
                )
        return gain_gp, new_gp if gain_gp > 0 else int(prof["gp"])

    def list_procurable_for_agent(self, agent_id: int, limit: int = 1500) -> list[tuple[int, int]]:
        pool = self._pool_for_agent_id(int(agent_id))
        ranked = sorted(pool, key=lambda p: (p.rarity, p.ovr, -p.gameplayer_id), reverse=True)
        return [(p.gameplayer_id, 30) for p in ranked[:limit]]

    def list_procurable_for_scouts(
        self, scout_specs: list[dict[str, Any]], limit: int = 250
    ) -> tuple[list[tuple[int, int]], list[int], list[int]]:
        pool = filter_players_for_scouts(scout_specs)
        rt, cnts = compute_rate_info(pool)
        ranked = sorted(pool, key=lambda p: (p.rarity, p.ovr, -p.gameplayer_id), reverse=True)
        return [(p.gameplayer_id, 30) for p in ranked[:limit]], rt, cnts

    def list_procurable_scouts_for_player(self, pid: int, gameplayer_id: int) -> list[tuple[dict[str, Any], list[int], list[int]]]:
        target = next((p for p in get_active_recruit_players() if p.gameplayer_id == int(gameplayer_id)), None)
        owned = self.list_myclub_owned_agents(pid)
        if target is None:
            return [x for x in owned if x[0]["agent_type"] == "SCOUT"]
        return [
            item for item in owned
            if item[0]["agent_type"] == "SCOUT"
            and any(p.gameplayer_id == target.gameplayer_id for p in filter_players_for_scouts([item[0]]))
        ]

    def list_myclub_market_coaches(self, pid: int) -> list[tuple[dict[str, Any], bool]]:
        pid = int(pid)
        self.ensure_myclub_profile(pid)
        owned = {int(r["coach_id"]) for r in self._conn.execute("SELECT coach_id FROM myclub_coaches WHERE pid = ?", (pid,)).fetchall()}
        active_cids = get_active_coach_ids()
        return [
            (c, int(c["coach_id"]) in owned)
            for c in MARKET_COACHES
            if not active_cids or int(c["coach_id"]) in active_cids
        ]

    def is_myclub_market_coach_available(self, pid: int, coach_id: int) -> bool:
        pid, coach_id = int(pid), int(coach_id)
        if coach_id not in MARKET_COACH_BY_ID:
            return False
        row = self._conn.execute("SELECT 1 FROM myclub_coaches WHERE pid = ? AND coach_id = ?", (pid, coach_id)).fetchone()
        return row is None

    def buy_myclub_market_coach(self, pid: int, coach_id: int, use_coins: bool = False) -> tuple[bool, dict[str, Any]]:
        """Atomically purchase a Manager from Sign Managers market."""
        pid, coach_id = int(pid), int(coach_id)
        prof = self.ensure_myclub_profile(pid)
        entry = MARKET_COACH_BY_ID.get(coach_id)
        if entry is None or not self.is_myclub_market_coach_available(pid, coach_id):
            return False, {"gp": int(prof["gp"]), "pes_point": int(prof["pes_point"])}
        cost_gp = 0 if use_coins else int(entry["gp"])
        cost_coins = int(entry["pes_point"]) if use_coins else 0
        now = int(time.time())
        with self._conn:
            p = self._conn.execute("SELECT gp, pes_point FROM myclub_profiles WHERE pid = ?", (pid,)).fetchone()
            cur_gp, cur_coins = int(p["gp"]), int(p["pes_point"])
            if cur_gp < cost_gp or cur_coins < cost_coins:
                return False, {"gp": cur_gp, "pes_point": cur_coins}
            new_gp, new_coins = cur_gp - cost_gp, cur_coins - cost_coins
            self._conn.execute("UPDATE myclub_profiles SET gp = ?, pes_point = ?, updated_at = ? WHERE pid = ?", (new_gp, new_coins, now, pid))
            self._conn.execute("UPDATE players SET gp = ?, pes_point = ? WHERE pid = ?", (new_gp, new_coins, pid))
            self._conn.execute(
                "INSERT INTO myclub_economy_ledger (pid, delta_gp, delta_coins, reason, created_at) VALUES (?, ?, ?, ?, ?)",
                (pid, -cost_gp, -cost_coins, f"buy_coach:{coach_id}", now),
            )
            cur = self._conn.execute(
                """
                INSERT INTO myclub_coaches (pid, coach_id, contract_term, management, adaptability, adaptability_rate)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (pid, coach_id, DEFAULT_COACH_CONTRACT_TERM, int(entry["management"]), int(entry["adaptability"]), DEFAULT_COACH_ADAPTABILITY_RATE),
            )
            c_row = dict(self._conn.execute("SELECT * FROM myclub_coaches WHERE coach_unique_id = ?", (int(cur.lastrowid),)).fetchone())
        return True, {"gp": new_gp, "pes_point": new_coins, "coach": c_row}

    def list_myclub_loan_catalog(self, pid: int) -> list[dict[str, Any]]:
        pid = int(pid)
        self.ensure_myclub_profile(pid)
        owned_loans = {int(r["gameplayer_id"]) for r in self._conn.execute("SELECT gameplayer_id FROM myclub_rental_players WHERE pid = ?", (pid,)).fetchall()}
        return [dict(e) for e in LOAN_PLAYERS if int(e["gameplayer_id"]) not in owned_loans]

    def rent_myclub_player(self, pid: int, gameplayer_id: int, use_coins: bool = False) -> tuple[bool, dict[str, int]]:
        """Atomically rent a Loan Player for 10 matches."""
        pid, gp_id = int(pid), int(gameplayer_id)
        prof = self.ensure_myclub_profile(pid)
        entry = LOAN_PLAYER_BY_ID.get(gp_id)
        if entry is None:
            return False, {"gp": int(prof["gp"]), "pes_point": int(prof["pes_point"])}
        cost_gp = 0 if use_coins else int(entry["gp"])
        cost_coins = int(entry["pes_point"]) if use_coins else 0
        now = int(time.time())
        with self._conn:
            p = self._conn.execute("SELECT gp, pes_point FROM myclub_profiles WHERE pid = ?", (pid,)).fetchone()
            cur_gp, cur_coins = int(p["gp"]), int(p["pes_point"])
            if cur_gp < cost_gp or cur_coins < cost_coins:
                return False, {"gp": cur_gp, "pes_point": cur_coins}
            new_gp, new_coins = cur_gp - cost_gp, cur_coins - cost_coins
            self._conn.execute("UPDATE myclub_profiles SET gp = ?, pes_point = ?, updated_at = ? WHERE pid = ?", (new_gp, new_coins, now, pid))
            self._conn.execute("UPDATE players SET gp = ?, pes_point = ? WHERE pid = ?", (new_gp, new_coins, pid))
            self._conn.execute(
                "INSERT INTO myclub_economy_ledger (pid, delta_gp, delta_coins, reason, created_at) VALUES (?, ?, ?, ?, ?)",
                (pid, -cost_gp, -cost_coins, f"rent_player:{gp_id}", now),
            )
            loan_term = int(entry.get("matches") or 10) * 90
            loan_lim = max(30, min(50, int(entry.get("level_limit") or 42)))
            self._conn.execute(
                "INSERT OR REPLACE INTO myclub_rental_players (pid, gameplayer_id, contract_term, rented_at) VALUES (?, ?, ?, ?)",
                (pid, gp_id, loan_term, now),
            )
            used_nums = {int(r["uniform_number"]) for r in self._conn.execute("SELECT uniform_number FROM myclub_players WHERE pid = ?", (pid,)).fetchall()}
            uni = next((n for n in range(1, 100) if n not in used_nums), 99)
            exp30 = DEFAULT_LEVEL_NEED_EXP[29]
            self._conn.execute(
                """
                INSERT OR IGNORE INTO myclub_players
                    (pid, gameplayer_id, level, level_limit, exp_total, contract_term,
                     tiredness, uniform_number, games, goals, assists, is_protected)
                VALUES (?, ?, 30, ?, ?, ?, 0, ?, 0, 0, 0, 0)
                """,
                (pid, gp_id, loan_lim, exp30, loan_term, uni),
            )
        return True, {"gp": new_gp, "pes_point": new_coins}
