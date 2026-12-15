"""Standings, 1v1 main menu stats, results, and match recording for PES LEAGUE."""

from __future__ import annotations

import sqlite3
import time
from typing import Any


class PesLeagueStandingsMixin:
    """Computes PES LEAGUE 1v1 menu state, rankings, results, and match stats.

    Expects on `self`:
      - `self._conn`: sqlite3.Connection
      - `self.get_pesleague_competition(compe_id, round_id)` (from PesLeagueCatalogMixin)
      - `self.get_pesleague_entry(compe_id, round_id, pid)` (from PesLeagueCatalogMixin)
    """

    _conn: sqlite3.Connection

    def get_pesleague_ranking(
        self,
        compe_id: int,
        round_id: int = 1,
        viewer_pid: int = 0,
        start_index: int = 0,
        limit: int = 100,
        pid_filter: int | None = None,
    ) -> tuple[int, list[dict[str, Any]]]:
        comp = self.get_pesleague_competition(compe_id, round_id)
        need_matches = int(comp["need_match_num"]) if comp else 5
        need_pts = int(comp["need_point"]) if comp else 10
        rows = self._conn.execute(
            """
            SELECT e.*, COALESCE(p.name, '') AS player_name
            FROM pesleague_entries e
            LEFT JOIN players p ON p.pid = e.pid
            WHERE e.compe_id = ? AND e.round_id = ?
            ORDER BY e.points DESC,
                     (e.goals_for - e.goals_against) DESC,
                     e.goals_for DESC,
                     e.win_num DESC,
                     e.joined_at ASC
            """,
            (int(compe_id), int(round_id)),
        ).fetchall()
        ranked: list[dict[str, Any]] = []
        for idx, r in enumerate(rows, start=1):
            r_pid = int(r["pid"])
            if pid_filter is not None and r_pid != int(pid_filter):
                continue
            gf = int(r["goals_for"])
            ga = int(r["goals_against"])
            pts = int(r["points"])
            mnum = int(r["match_num"])
            ranked.append(
                {
                    "pid": r_pid,
                    "entry_name": str(r["player_name"] or f"Player{r_pid}"),
                    "team_id": int(r["team_id"]),
                    "point": pts,
                    "rank": idx,
                    "win_count": int(r["win_num"]),
                    "draw_count": int(r["draw_num"]),
                    "lose_count": int(r["lose_num"]),
                    "match_num": mnum,
                    "get_score": gf,
                    "lose_score": ga,
                    "diff_score": gf - ga,
                    "recode_date": int(r["updated_at"] or r["joined_at"] or int(time.time())),
                    "continuous_win": int(r["continuous_win"]),
                    "is_get_participation_right": "YES" if (mnum >= need_matches and pts >= need_pts) else "NO",
                    "is_mydata": "YES" if r_pid == int(viewer_pid) else "NO",
                }
            )
        total = len(rows)
        if pid_filter is not None:
            return total, ranked
        start = max(0, int(start_index))
        return total, ranked[start : start + max(1, int(limit))]

    def get_pesleague_result_list(self, pid: int, mode: str = "PESLEAGUE") -> list[dict[str, Any]]:
        rows = self._conn.execute(
            """
            SELECT c.*
            FROM pesleague_competitions c
            JOIN pesleague_entries e
              ON e.compe_id = c.compe_id AND e.round_id = c.round_id
            WHERE e.pid = ? AND c.is_end = 'YES' AND (? = '' OR c.mode = ?)
            ORDER BY c.compe_id DESC, c.round_id DESC
            LIMIT 20
            """,
            (int(pid), str(mode or ""), str(mode or "")),
        ).fetchall()
        now = int(time.time())
        out: list[dict[str, Any]] = []
        for r in rows:
            mat = self._materialize_pesleague_comp(r, now=now)
            _, mine = self.get_pesleague_ranking(
                mat["compe_id"], mat["round_id"], viewer_pid=pid, pid_filter=pid
            )
            my_rank = int(mine[0]["rank"]) if mine else 0
            got_right = str(mine[0]["is_get_participation_right"]) if mine else "NO"
            out.append(
                {
                    **mat,
                    "player_rank": my_rank,
                    "is_participation_get": got_right,
                }
            )
        return out

    def record_pesleague_match_result(
        self,
        compe_id: int,
        round_id: int,
        pid: int,
        goals_for: int,
        goals_against: int,
    ) -> dict[str, Any] | None:
        entry = self.get_pesleague_entry(compe_id, round_id, pid)
        if entry is None:
            return None
        win = 1 if goals_for > goals_against else 0
        draw = 1 if goals_for == goals_against else 0
        lose = 1 if goals_for < goals_against else 0
        pts_add = 3 if win else (1 if draw else 0)
        cont = (int(entry["continuous_win"]) + 1) if win else 0
        now = int(time.time())
        with self._conn:
            self._conn.execute(
                """
                UPDATE pesleague_entries
                SET points = points + ?,
                    match_num = match_num + 1,
                    win_num = win_num + ?,
                    draw_num = draw_num + ?,
                    lose_num = lose_num + ?,
                    goals_for = goals_for + ?,
                    goals_against = goals_against + ?,
                    continuous_win = ?,
                    updated_at = ?
                WHERE compe_id = ? AND round_id = ? AND pid = ?
                """,
                (
                    pts_add,
                    win,
                    draw,
                    lose,
                    int(goals_for),
                    int(goals_against),
                    cont,
                    now,
                    int(compe_id),
                    int(round_id),
                    int(pid),
                ),
            )
        return self.get_pesleague_entry(compe_id, round_id, pid)
