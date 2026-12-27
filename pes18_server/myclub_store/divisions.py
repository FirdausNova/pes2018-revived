"""Server-authoritative SQLite store for myClub Phase 4d Divisions (1v1 & SIM), History & Rankings."""

from __future__ import annotations

import sqlite3
import time
from typing import Any

from ..store.match_store import compute_elo

MYCLUB_SEASON_MATCH_LIMIT = 10

# (demotion_point, promotion_point, doublerank_promotion_point) for D12..D1
MYCLUB_DIVISION_RULES: dict[int, tuple[int, int, int]] = {
    12: (0, 3, 9),
    11: (3, 6, 12),
    10: (4, 8, 14),
    9: (6, 10, 16),
    8: (7, 12, 18),
    7: (9, 13, 19),
    6: (10, 15, 21),
    5: (11, 16, 22),
    4: (12, 18, 24),
    3: (13, 19, 25),
    2: (14, 21, 99),
    1: (15, 99, 99),
}


def myclub_division_rules_for(div: int) -> tuple[int, int, int]:
    return MYCLUB_DIVISION_RULES.get(min(12, max(1, int(div))), (0, 3, 9))


def _classify_ledger_row(row: dict[str, Any]) -> dict[str, Any]:
    """Map a myclub_economy_ledger row into CMD_GET_MYCLUB_HISTORYLIST item fields."""
    reason = str(row.get("reason") or "")
    d_gp = int(row.get("delta_gp") or 0)
    d_coins = int(row.get("delta_coins") or 0)
    kind = "REWARD"
    if "auction_bid" in reason:
        kind = "ADD_BID"
    elif "auction_reserve" in reason:
        kind = "BID_RESERVATION"
    elif "auction_refund" in reason:
        kind = "RETURN_GP"
    elif "agent" in reason or "scout" in reason or "coach" in reason or "loan" in reason:
        kind = "SIGN" if (d_gp < 0 or d_coins < 0) else "REWARD"
    elif "sell" in reason or "release" in reason:
        kind = "DISMISS"
    elif d_gp < 0 or d_coins < 0:
        kind = "CONSUMPTION"

    in_type, in_cnt = "NO_TYPE", 0
    out_type, out_cnt = "NO_TYPE", 0
    if d_gp > 0:
        in_type, in_cnt = "GP", d_gp
    elif d_gp < 0:
        out_type, out_cnt = "GP", -d_gp
    elif d_coins > 0:
        in_type, in_cnt = "PES_POINT", d_coins
    elif d_coins < 0:
        out_type, out_cnt = "PES_POINT", -d_coins

    return {
        "date": int(row.get("created_at") or 0),
        "history_data_kind": kind,
        "in_type": in_type,
        "in_count": in_cnt,
        "out_type": out_type,
        "out_count": out_cnt,
        "name": reason[:48],
    }


class MyClubDivisionsMixin:
    """SQLite persistence for myClub Online Divisions, SIM Divisions, History, Ratings & Rankings."""

    _conn: sqlite3.Connection

    def get_or_create_myclub_division(self, pid: int, is_coach: bool = False) -> dict[str, Any]:
        pid, coach_flag = int(pid), (1 if is_coach else 0)
        row = self._conn.execute(
            "SELECT * FROM myclub_division_seasons WHERE pid = ? AND is_coach = ?",
            (pid, coach_flag),
        ).fetchone()
        if row is not None:
            return dict(row)
        now = int(time.time())
        with self._conn:
            self._conn.execute(
                """
                INSERT OR IGNORE INTO myclub_division_seasons
                    (pid, is_coach, season_no, division, season_points, matches_played,
                     win_num, draw_num, lose_num, cont_win, cont_win_max, rating, updated_at)
                VALUES (?, ?, 1, 12, 0, 0, 0, 0, 0, 0, 0, 400, ?)
                """,
                (pid, coach_flag, now),
            )
        row = self._conn.execute(
            "SELECT * FROM myclub_division_seasons WHERE pid = ? AND is_coach = ?",
            (pid, coach_flag),
        ).fetchone()
        return dict(row)

    def get_myclub_division_matches(self, pid: int, is_coach: bool, season_no: int) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            """
            SELECT * FROM myclub_division_matches
            WHERE pid = ? AND is_coach = ? AND season_no = ?
            ORDER BY match_row_id ASC
            LIMIT ?
            """,
            (int(pid), (1 if is_coach else 0), int(season_no), MYCLUB_SEASON_MATCH_LIMIT),
        ).fetchall()
        return [dict(r) for r in rows]

    def _apply_myclub_div_player_tx(
        self,
        *,
        pid: int, is_coach: bool, st: dict[str, Any], opp_name: str, opp_tid: int, opp_side: str,
        home_goals: int, away_goals: int, wl: str, pts: int, new_rat: int, now: int,
    ) -> dict[str, Any]:
        coach_flag = 1 if is_coach else 0
        cw = (int(st["cont_win"]) + 1) if wl == "WIN" else 0
        cw_max = max(int(st["cont_win_max"]), cw)
        played = min(MYCLUB_SEASON_MATCH_LIMIT, int(st["matches_played"]) + 1)
        self._conn.execute(
            """
            UPDATE myclub_division_seasons
            SET season_points = season_points + ?, matches_played = ?,
                win_num = win_num + ?, draw_num = draw_num + ?, lose_num = lose_num + ?,
                cont_win = ?, cont_win_max = ?, rating = ?, updated_at = ?
            WHERE pid = ? AND is_coach = ?
            """,
            (
                pts, played, 1 if wl == "WIN" else 0, 1 if wl == "DRAW" else 0, 1 if wl == "LOSE" else 0,
                cw, cw_max, new_rat, now, pid, coach_flag,
            ),
        )
        self._conn.execute(
            """
            INSERT INTO myclub_division_matches
                (pid, is_coach, season_no, enemy_name, enemy_team_id, enemy_side,
                 home_score, away_score, win_lose, division_point, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (pid, coach_flag, int(st["season_no"]), opp_name, int(opp_tid), opp_side, home_goals, away_goals, wl, pts, now),
        )
        gp_reward = 1100 if wl == "WIN" else (650 if wl == "DRAW" else 400)
        cur_gp = int(self._conn.execute("SELECT gp FROM myclub_profiles WHERE pid = ?", (pid,)).fetchone()["gp"])
        new_gp = cur_gp + gp_reward
        self._conn.execute("UPDATE myclub_profiles SET gp = ?, updated_at = ? WHERE pid = ?", (new_gp, now, pid))
        self._conn.execute("UPDATE players SET gp = ? WHERE pid = ?", (new_gp, pid))
        tag = "myclub_sim_match" if is_coach else "myclub_div_match"
        self._conn.execute(
            "INSERT INTO myclub_economy_ledger (pid, delta_gp, delta_coins, reason, created_at) VALUES (?, ?, 0, ?, ?)",
            (pid, gp_reward, f"{tag}:{wl}", now),
        )
        return {"old_rating": int(st["rating"]), "new_rating": new_rat, "win_lose": wl, "division_point": pts, "gp_reward": gp_reward}

    def record_myclub_division_match(
        self,
        *,
        home_pid: int, away_pid: int, is_coach: bool,
        home_goals: int, away_goals: int, winner_side: str,
        home_team_id: int, away_team_id: int,
    ) -> dict[int, dict[str, Any]]:
        """Atomically record a completed myClub Division (1v1 or SIM) match for both players."""
        home_pid, away_pid = int(home_pid), int(away_pid)
        h_prof, a_prof = self.ensure_myclub_profile(home_pid), self.ensure_myclub_profile(away_pid)
        h_st, a_st = self.get_or_create_myclub_division(home_pid, is_coach), self.get_or_create_myclub_division(away_pid, is_coach)
        new_h_rat, new_a_rat = compute_elo(int(h_st["rating"]), int(a_st["rating"]), winner_side)
        h_wl = "WIN" if winner_side == "WINNER_HOME" else ("LOSE" if winner_side == "WINNER_AWAY" else "DRAW")
        a_wl = "WIN" if winner_side == "WINNER_AWAY" else ("LOSE" if winner_side == "WINNER_HOME" else "DRAW")
        h_pts, a_pts, now = (3 if h_wl == "WIN" else (1 if h_wl == "DRAW" else 0)), (3 if a_wl == "WIN" else (1 if a_wl == "DRAW" else 0)), int(time.time())
        with self._conn:
            return {
                home_pid: self._apply_myclub_div_player_tx(
                    pid=home_pid, is_coach=is_coach, st=h_st, opp_name=str(a_prof["team_name"]),
                    opp_tid=away_team_id or int(a_prof["base_team_id"]), opp_side="AWAY",
                    home_goals=int(home_goals), away_goals=int(away_goals), wl=h_wl, pts=h_pts, new_rat=new_h_rat, now=now,
                ),
                away_pid: self._apply_myclub_div_player_tx(
                    pid=away_pid, is_coach=is_coach, st=a_st, opp_name=str(h_prof["team_name"]),
                    opp_tid=home_team_id or int(h_prof["base_team_id"]), opp_side="HOME",
                    home_goals=int(home_goals), away_goals=int(away_goals), wl=a_wl, pts=a_pts, new_rat=new_a_rat, now=now,
                ),
            }

    def finish_myclub_division_season(self, pid: int, is_coach: bool = False) -> dict[str, Any]:
        """Atomically evaluate promotion/relegation, award Contract Renewal Tickets, and start next season."""
        pid, coach_flag = int(pid), (1 if is_coach else 0)
        self.ensure_myclub_profile(pid)
        st = self.get_or_create_myclub_division(pid, is_coach)
        old_div = min(12, max(1, int(st["division"])))
        pts = int(st["season_points"])
        dem_pts, pro_pts, dbl_pts = myclub_division_rules_for(old_div)

        tickets = 0
        if old_div == 1 and pts >= 22:
            new_div, outcome, tickets = 1, "TITLE", 3
        elif old_div > 2 and pts >= dbl_pts:
            new_div, outcome, tickets = max(1, old_div - 2), "DOUBLE_PROMOTION", 2
        elif old_div > 1 and pts >= pro_pts:
            new_div, outcome, tickets = max(1, old_div - 1), "PROMOTION", 1
        elif old_div < 12 and pts < dem_pts:
            new_div, outcome = min(12, old_div + 1), "DEMOTION"
        else:
            new_div, outcome = old_div, "STAY"

        next_season = int(st["season_no"]) + 1
        now = int(time.time())
        with self._conn:
            self._conn.execute(
                """
                UPDATE myclub_division_seasons
                SET season_no = ?, division = ?, season_points = 0, matches_played = 0, updated_at = ?
                WHERE pid = ? AND is_coach = ?
                """,
                (next_season, new_div, now, pid, coach_flag),
            )
            if tickets > 0:
                self._conn.execute(
                    """
                    INSERT INTO myclub_items
                        (pid, item_type, item_variation, item_effect_arg, count, pes_point_price)
                    VALUES (?, 'CONTRACT_RENEWAL_TICKET', 'PLAYER', 10, ?, 0)
                    ON CONFLICT(pid, item_type, item_variation)
                    DO UPDATE SET count = count + excluded.count
                    """,
                    (pid, tickets),
                )
        return {
            "old_division": old_div,
            "new_division": new_div,
            "outcome": outcome,
            "season_no": next_season,
            "player_extend_ticket_num": tickets,
        }

    def list_myclub_history(self, pid: int, start_index: int = 0, limit: int = 20) -> tuple[int, list[dict[str, Any]]]:
        pid = int(pid)
        offset = max(0, int(start_index))
        total = int(
            self._conn.execute("SELECT COUNT(*) FROM myclub_economy_ledger WHERE pid = ?", (pid,)).fetchone()[0]
        )
        rows = self._conn.execute(
            """
            SELECT id, delta_gp, delta_coins, reason, created_at
            FROM myclub_economy_ledger
            WHERE pid = ?
            ORDER BY id DESC
            LIMIT ? OFFSET ?
            """,
            (pid, max(1, min(50, int(limit))), offset),
        ).fetchall()
        return total, [_classify_ledger_row(dict(r)) for r in rows]

    def record_myclub_match_ratings(self, pid: int, ratings: list[tuple[int, int]]) -> int:
        pid = int(pid)
        if pid <= 0 or not ratings:
            return 0
        now = int(time.time())
        with self._conn:
            for gpid, val in ratings:
                if int(gpid) > 0:
                    self._conn.execute(
                        "INSERT INTO myclub_match_ratings (pid, gameplayer_id, rating, created_at) VALUES (?, ?, ?, ?)",
                        (pid, int(gpid), int(val), now),
                    )
        return len(ratings)

    def get_myclub_ranking(
        self,
        *,
        is_coach: bool = False,
        start_index: int = 0,
        limit: int = 20,
        sort: str = "RATING",
        order: str = "DESC",
        target_pid: int | None = None,
    ) -> tuple[int, list[dict[str, Any]]]:
        coach_flag = 1 if is_coach else 0
        sort_u = str(sort or "RATING").upper()
        dir_sql = "ASC" if str(order or "DESC").upper() == "ASC" else "DESC"
        order_expr = {
            "DIVISION": f"COALESCE(s.division, 12) {'DESC' if dir_sql == 'ASC' else 'ASC'}, COALESCE(s.rating, 400) DESC",
            "WIN": f"COALESCE(s.win_num, 0) {dir_sql}, COALESCE(s.rating, 400) DESC",
        }.get(sort_u, f"COALESCE(s.rating, 400) {dir_sql}, COALESCE(s.division, 12) ASC")

        rows = self._conn.execute(
            f"""
            SELECT p.pid, p.name, p.favorite_team, p.favorite_player, p.intro, p.manner,
                   m.team_name, m.base_team_id,
                   COALESCE(s.division, 12) AS division,
                   COALESCE(s.win_num, 0) AS win_num,
                   COALESCE(s.draw_num, 0) AS draw_num,
                   COALESCE(s.lose_num, 0) AS lose_num,
                   COALESCE(s.cont_win_max, 0) AS cont_win_max,
                   COALESCE(s.rating, 400) AS rating
            FROM myclub_profiles m
            JOIN players p ON p.pid = m.pid
            LEFT JOIN myclub_division_seasons s ON s.pid = m.pid AND s.is_coach = ?
            ORDER BY {order_expr}, p.pid ASC
            """,
            (coach_flag,),
        ).fetchall()
        ranked = [dict(r, rank=idx + 1) for idx, r in enumerate(rows)]
        total = len(ranked)
        if target_pid is not None and int(target_pid) > 0:
            found = [r for r in ranked if int(r["pid"]) == int(target_pid)]
            return total, found
        off = max(0, int(start_index))
        return total, ranked[off : off + max(1, min(100, int(limit)))]

    def get_myclub_rank_summary(self, pid: int) -> tuple[int, int, int, int]:
        """Return (rank, total, rank_coach, total_coach) for CMD_GET_MYCLUB_MAINMENU_INFO."""
        pid = int(pid)
        tot_on, rows_on = self.get_myclub_ranking(is_coach=False, target_pid=pid)
        tot_sim, rows_sim = self.get_myclub_ranking(is_coach=True, target_pid=pid)
        r_on = int(rows_on[0]["rank"]) if rows_on else max(1, tot_on)
        r_sim = int(rows_sim[0]["rank"]) if rows_sim else max(1, tot_sim)
        return r_on, max(1, tot_on), r_sim, max(1, tot_sim)

    def get_myclub_recent_wdl(self, pid: int, limit: int = 5) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Return (game_result_wdl entries, com_result_list entries) newest first."""
        import json as _json

        pid = int(pid)
        wdl: list[dict[str, Any]] = []
        com_res: list[dict[str, Any]] = []
        rows = self._conn.execute(
            """
            SELECT home_pid, away_pid, home_team_id, away_team_id, winner_side, match_category
            FROM matches
            WHERE (home_pid = ? OR away_pid = ?)
              AND (match_category = 'VSCOM' OR match_category LIKE 'MYCLUB%')
            ORDER BY id DESC LIMIT ?
            """,
            (pid, pid, max(1, int(limit) * 2)),
        ).fetchall()
        for r in rows:
            is_home = int(r["home_pid"]) == pid
            opp_tid = int(r["away_team_id"] if is_home else r["home_team_id"]) or 101
            ws = str(r["winner_side"] or "WINNER_NONE")
            win_tag = "WINNER_HOME" if is_home else "WINNER_AWAY"
            lose_tag = "WINNER_AWAY" if is_home else "WINNER_HOME"
            res = "WIN" if ws == win_tag else ("LOSE" if ws == lose_tag else "DRAW")
            if len(wdl) < limit:
                wdl.append({"team_id": opp_tid, "game_result": res})
            if str(r["match_category"] or "").upper() == "VSCOM" and len(com_res) < limit:
                com_res.append({"team_id": opp_tid, "com_level": "NORMAL", "oppo_level": 1, "game_result": res})
        if not wdl:
            ent_rows = self._conn.execute(
                "SELECT match_history_json FROM myclub_compev_entries WHERE pid = ? ORDER BY updated_at DESC",
                (pid,),
            ).fetchall()
            for er in ent_rows:
                try:
                    hist = _json.loads(er["match_history_json"] or "[]")
                except _json.JSONDecodeError:
                    hist = []
                for h in reversed(hist):
                    if len(wdl) >= limit:
                        break
                    tid = int(h.get("enemy_team_id") or 101)
                    wl = str(h.get("win_lose") or "WIN").upper()
                    if wl not in ("WIN", "DRAW", "LOSE"):
                        wl = "DRAW"
                    lvl = str(h.get("enemy_cpu_level") or "NORMAL").upper()
                    wdl.append({"team_id": tid, "game_result": wl})
                    if len(com_res) < limit:
                        com_res.append({"team_id": tid, "com_level": lvl, "oppo_level": 1, "game_result": wl})
        return wdl[:limit], com_res[:limit]
