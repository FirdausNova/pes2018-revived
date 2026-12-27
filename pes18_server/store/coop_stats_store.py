"""SQLite persistence mixin for Online Co-op Clan match stats, rankings, and idempotent XP."""

from __future__ import annotations

import json
import sqlite3
import time
from typing import Any


def _clan_division_for_rating(rating: int) -> str:
    """Map Clan rating points (0..1100+) to PES 2018 division string D12..D1."""
    tier = max(0, min(11, int(rating) // 100))
    return f"D{12 - tier}"


def _empty_clan_stats(clan_id: int, mode: str) -> dict[str, Any]:
    return {
        "clan_id": int(clan_id),
        "mode": str(mode),
        "current_division": "D12",
        "current_rating": 0,
        "season_match": 0,
        "season_win": 0,
        "season_draw": 0,
        "season_lose": 0,
        "season_win_s": 0,
        "season_win_s_max": 0,
        "season_goal": 0,
        "season_lost_goal": 0,
        "total_match": 0,
        "total_win": 0,
        "total_draw": 0,
        "total_lose": 0,
        "total_win_s": 0,
        "total_win_s_max": 0,
        "total_goal": 0,
        "total_lost_goal": 0,
        "season_win_count": 0,
        "residual_div_first_count": 0,
    }


_UPSERT_CLAN_STATS_SQL = """
INSERT INTO clan_stats (
    clan_id, mode, current_division, current_rating,
    season_match, season_win, season_draw, season_lose,
    season_win_s, season_win_s_max, season_goal, season_lost_goal,
    total_match, total_win, total_draw, total_lose,
    total_win_s, total_win_s_max, total_goal, total_lost_goal,
    season_win_count, residual_div_first_count
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(clan_id, mode) DO UPDATE SET
    current_division = excluded.current_division, current_rating = excluded.current_rating,
    season_match = excluded.season_match, season_win = excluded.season_win,
    season_draw = excluded.season_draw, season_lose = excluded.season_lose,
    season_win_s = excluded.season_win_s, season_win_s_max = excluded.season_win_s_max,
    season_goal = excluded.season_goal, season_lost_goal = excluded.season_lost_goal,
    total_match = excluded.total_match, total_win = excluded.total_win,
    total_draw = excluded.total_draw, total_lose = excluded.total_lose,
    total_win_s = excluded.total_win_s, total_win_s_max = excluded.total_win_s_max,
    total_goal = excluded.total_goal, total_lost_goal = excluded.total_lost_goal,
    season_win_count = excluded.season_win_count
"""


class CoopStatsStoreMixin:
    """Extends CoopSocialStoreMixin with Clan stats, Clan rankings, and match dedup."""

    _conn: sqlite3.Connection

    def _init_coop_stats_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS clan_stats (
                clan_id INTEGER NOT NULL,
                mode TEXT NOT NULL DEFAULT 'ONLINE',
                current_division TEXT NOT NULL DEFAULT 'D12',
                current_rating INTEGER NOT NULL DEFAULT 0,
                season_match INTEGER NOT NULL DEFAULT 0,
                season_win INTEGER NOT NULL DEFAULT 0,
                season_draw INTEGER NOT NULL DEFAULT 0,
                season_lose INTEGER NOT NULL DEFAULT 0,
                season_win_s INTEGER NOT NULL DEFAULT 0,
                season_win_s_max INTEGER NOT NULL DEFAULT 0,
                season_goal INTEGER NOT NULL DEFAULT 0,
                season_lost_goal INTEGER NOT NULL DEFAULT 0,
                total_match INTEGER NOT NULL DEFAULT 0,
                total_win INTEGER NOT NULL DEFAULT 0,
                total_draw INTEGER NOT NULL DEFAULT 0,
                total_lose INTEGER NOT NULL DEFAULT 0,
                total_win_s INTEGER NOT NULL DEFAULT 0,
                total_win_s_max INTEGER NOT NULL DEFAULT 0,
                total_goal INTEGER NOT NULL DEFAULT 0,
                total_lost_goal INTEGER NOT NULL DEFAULT 0,
                season_win_count INTEGER NOT NULL DEFAULT 0,
                residual_div_first_count INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (clan_id, mode)
            );

            CREATE TABLE IF NOT EXISTS coop_match_dedup (
                dedup_key TEXT PRIMARY KEY,
                payload_json TEXT NOT NULL,
                created_at INTEGER NOT NULL
            );
            """
        )
        self._conn.commit()

    def get_clan_stats(self, clan_id: int, mode: str = "ONLINE") -> dict[str, Any]:
        norm_mode = "MYCLUB" if str(mode).upper() == "MYCLUB" else "ONLINE"
        row = self._conn.execute(
            "SELECT * FROM clan_stats WHERE clan_id = ? AND mode = ?",
            (int(clan_id), norm_mode),
        ).fetchone()
        return dict(row) if row is not None else _empty_clan_stats(clan_id, norm_mode)

    def record_clan_match_result(
        self,
        match_id: str,
        owner_pid: int,
        *,
        goals_for: int,
        goals_against: int,
        is_myclub: bool = False,
        pk_for: int = 0,
        pk_against: int = 0,
    ) -> dict[str, Any] | None:
        """Atomically record a completed Clan Match outcome once per (match_id, clan_id)."""
        clan = self.get_clan_by_owner(owner_pid)  # type: ignore[attr-defined]
        if clan is None:
            return None
        clan_id = int(clan["clan_id"])
        mode = "MYCLUB" if is_myclub else "ONLINE"
        dedup_key = f"clan:{match_id}:{clan_id}:{mode}"
        prev = self._conn.execute(
            "SELECT payload_json FROM coop_match_dedup WHERE dedup_key = ?", (dedup_key,)
        ).fetchone()
        if prev is not None:
            return self.get_clan_stats(clan_id, mode)

        st = self.get_clan_stats(clan_id, mode)
        gf, ga = max(0, int(goals_for)), max(0, int(goals_against))
        won = gf > ga or (gf == ga and pk_for > pk_against)
        lost = gf < ga or (gf == ga and pk_for < pk_against)
        draw = not won and not lost

        rating_delta = 25 if won else (5 if draw else -15)
        new_rating = max(0, int(st["current_rating"]) + rating_delta)
        new_div = _clan_division_for_rating(new_rating)
        s_ws = (int(st["season_win_s"]) + 1) if won else 0
        s_wsm = max(int(st["season_win_s_max"]), s_ws)
        t_ws = (int(st["total_win_s"]) + 1) if won else 0
        t_wsm = max(int(st["total_win_s_max"]), t_ws)
        now = int(time.time())

        with self._conn:
            self._conn.execute(
                _UPSERT_CLAN_STATS_SQL,
                (
                    clan_id, mode, new_div, new_rating,
                    int(st["season_match"]) + 1, int(st["season_win"]) + int(won),
                    int(st["season_draw"]) + int(draw), int(st["season_lose"]) + int(lost),
                    s_ws, s_wsm, int(st["season_goal"]) + gf, int(st["season_lost_goal"]) + ga,
                    int(st["total_match"]) + 1, int(st["total_win"]) + int(won),
                    int(st["total_draw"]) + int(draw), int(st["total_lose"]) + int(lost),
                    t_ws, t_wsm, int(st["total_goal"]) + gf, int(st["total_lost_goal"]) + ga,
                    int(st["season_win_count"]) + int(won), int(st["residual_div_first_count"]),
                ),
            )
            self._conn.execute(
                "INSERT INTO coop_match_dedup (dedup_key, payload_json, created_at) VALUES (?, ?, ?)",
                (dedup_key, json.dumps({"gf": gf, "ga": ga, "rating": new_rating}), now),
            )
        return self.get_clan_stats(clan_id, mode)

    def get_clan_ranking(
        self,
        *,
        is_myclub: bool = False,
        division: str = "",
        start_index: int = 0,
        limit: int = 100,
        owner_pid_filter: int | None = None,
    ) -> tuple[int, list[tuple[int, dict[str, Any], dict[str, Any]]]]:
        """Return (total_count, [(rank_no, clan_dict, stats_dict)]) for HTTP CLAN_RANKING."""
        mode = "MYCLUB" if is_myclub else "ONLINE"
        div_clean = str(division or "").strip().upper()
        all_clans = self.search_clans()  # type: ignore[attr-defined]
        paired: list[tuple[dict[str, Any], dict[str, Any]]] = []
        for clan in all_clans:
            st = self.get_clan_stats(int(clan["clan_id"]), mode)
            if div_clean and div_clean != "NONE" and st["current_division"] != div_clean:
                continue
            paired.append((clan, st))
        paired.sort(
            key=lambda pair: (
                -int(pair[1]["current_rating"]),
                -int(pair[1]["season_win"]),
                -(int(pair[1]["season_goal"]) - int(pair[1]["season_lost_goal"])),
                int(pair[0]["clan_id"]),
            )
        )
        total = len(paired)
        ranked = [(idx, c, s) for idx, (c, s) in enumerate(paired, start=1)]
        if owner_pid_filter is not None and owner_pid_filter > 0:
            ranked = [r for r in ranked if int(r[1]["owner_pid"]) == int(owner_pid_filter)]
            return total, ranked
        s_idx = max(0, int(start_index))
        return total, ranked[s_idx : s_idx + max(1, int(limit))]

    def settle_coop_level_result(
        self,
        match_id: str,
        member_pids: list[int],
        *,
        vscom: bool = False,
        points: int = 250,
    ) -> list[dict[str, int]]:
        """Idempotently award Co-op XP once per match_id across all teammates."""
        clean_pids = [int(p) for p in member_pids if int(p) > 0]
        dedup_key = f"coop_xp:{match_id}" if match_id else ""
        if dedup_key:
            prev = self._conn.execute(
                "SELECT payload_json FROM coop_match_dedup WHERE dedup_key = ?", (dedup_key,)
            ).fetchone()
            if prev is not None:
                try:
                    return list(json.loads(str(prev["payload_json"])))
                except Exception:
                    pass
        entries: list[dict[str, int]] = []
        for m_pid in clean_pids:
            bp, ap, bl, al = self.add_coop_level_points(m_pid, points, vscom=vscom)  # type: ignore[attr-defined]
            entries.append(
                {
                    "pid": m_pid,
                    "point": int(points),
                    "before_point": bp,
                    "after_point": ap,
                    "before_level": bl,
                    "after_level": al,
                }
            )
        if dedup_key:
            with self._conn:
                self._conn.execute(
                    "INSERT OR REPLACE INTO coop_match_dedup (dedup_key, payload_json, created_at) VALUES (?, ?, ?)",
                    (dedup_key, json.dumps(entries), int(time.time())),
                )
        return entries
