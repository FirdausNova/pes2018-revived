"""SQLite Online Divisions season & ranking repository mixin for PES 2018 Revived."""

from __future__ import annotations

import sqlite3
import time
from typing import Any

SEASON_MATCH_LIMIT = 10

# Authentic PES 2018 division thresholds:
# division (12 = lowest .. 1 = highest) -> (demotion_point, promotion_point, doublerank_promotion_point)
DIVISION_RULES: dict[int, tuple[int, int, int]] = {
    12: (0, 1000, 2000),
    11: (900, 1400, 2400),
    10: (1300, 1800, 2800),
    9: (1700, 2200, 3200),
    8: (2100, 2600, 3600),
    7: (2500, 3000, 4000),
    6: (2900, 3400, 4400),
    5: (3300, 3800, 4800),
    4: (3700, 4200, 5200),
    3: (4100, 4600, 5600),
    2: (4500, 5000, 6000),
    1: (4900, 99999, 99999),
}


def division_rules_for(division: int) -> tuple[int, int, int]:
    """Return (demotion_point, promotion_point, doublerank_promotion_point) for division 1..12."""
    div = min(12, max(1, int(division)))
    return DIVISION_RULES[div]


def parse_division_code(value: str | None) -> int | None:
    """Parse 'D1'..'D12' into int 1..12, or None for ALL/empty/invalid."""
    s = (value or "").strip().upper()
    if s.startswith("D") and s[1:].isdigit():
        num = int(s[1:])
        if 1 <= num <= 12:
            return num
    return None


class DivisionStoreMixin:
    """SQLite persistence for Online Divisions 10-match seasons and leaderboard queries.

    Expects on `self` (provided by Database):
      - `self._conn`: sqlite3.Connection
      - `self.get_player_by_pid(pid)`
    """

    _conn: sqlite3.Connection

    def _init_division_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS division_seasons (
                pid INTEGER PRIMARY KEY,
                season_no INTEGER NOT NULL DEFAULT 1,
                division INTEGER NOT NULL DEFAULT 12,
                season_points INTEGER NOT NULL DEFAULT 0,
                matches_played INTEGER NOT NULL DEFAULT 0,
                win_count INTEGER NOT NULL DEFAULT 0,
                draw_count INTEGER NOT NULL DEFAULT 0,
                lose_count INTEGER NOT NULL DEFAULT 0,
                updated_at INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS division_season_matches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pid INTEGER NOT NULL,
                season_no INTEGER NOT NULL,
                played_at INTEGER NOT NULL,
                division_point INTEGER NOT NULL DEFAULT 0,
                enemy_team_id INTEGER NOT NULL DEFAULT 0,
                home_score INTEGER NOT NULL DEFAULT 0,
                away_score INTEGER NOT NULL DEFAULT 0,
                enemy_side TEXT NOT NULL DEFAULT 'AWAY',
                enemy_name TEXT NOT NULL DEFAULT '',
                win_lose TEXT NOT NULL DEFAULT 'DRAW'
            );

            CREATE INDEX IF NOT EXISTS idx_div_matches_pid_season
                ON division_season_matches(pid, season_no, id ASC);
            """
        )
        self._conn.commit()

    def get_or_create_division_season(self, pid: int) -> dict[str, Any]:
        """Return active Online Divisions season state for `pid`, creating D12 season 1 if needed."""
        row = self._conn.execute(
            "SELECT * FROM division_seasons WHERE pid = ?",
            (int(pid),),
        ).fetchone()
        if row is not None:
            return dict(row)
        p = self.get_player_by_pid(int(pid))  # type: ignore[attr-defined]
        div = min(12, max(1, int(p.division))) if p else 12
        pts = max(0, int(p.point)) if p else 0
        now = int(time.time())
        with self._conn:
            self._conn.execute(
                """
                INSERT OR IGNORE INTO division_seasons (
                    pid, season_no, division, season_points,
                    matches_played, win_count, draw_count, lose_count, updated_at
                ) VALUES (?, 1, ?, ?, 0, 0, 0, 0, ?)
                """,
                (int(pid), div, pts, now),
            )
        row = self._conn.execute(
            "SELECT * FROM division_seasons WHERE pid = ?",
            (int(pid),),
        ).fetchone()
        assert row is not None
        return dict(row)

    def get_division_season_matches(self, pid: int, season_no: int) -> list[dict[str, Any]]:
        """Return chronological matches played in `season_no` for `pid` (up to 10)."""
        rows = self._conn.execute(
            """
            SELECT * FROM division_season_matches
             WHERE pid = ? AND season_no = ?
             ORDER BY id ASC
             LIMIT ?
            """,
            (int(pid), int(season_no), SEASON_MATCH_LIMIT),
        ).fetchall()
        return [dict(r) for r in rows]

    def record_division_match(
        self,
        *,
        pid: int,
        enemy_name: str,
        enemy_team_id: int,
        enemy_side: str,
        home_score: int,
        away_score: int,
        win_lose: str,
        division_point: int,
        played_at: int | None = None,
    ) -> dict[str, Any]:
        """Record one Online Divisions match for `pid` and update season/player points atomically."""
        season = self.get_or_create_division_season(pid)
        season_no = int(season["season_no"])
        new_points = int(season["season_points"]) + max(0, int(division_point))
        new_played = int(season["matches_played"]) + 1
        wl = (win_lose or "DRAW").upper()
        win_inc = 1 if wl == "WIN" else 0
        draw_inc = 1 if wl == "DRAW" else 0
        lose_inc = 1 if wl == "LOSE" else 0
        ts = int(played_at) if played_at is not None else int(time.time())

        with self._conn:
            self._conn.execute(
                """
                UPDATE division_seasons
                   SET season_points = ?,
                       matches_played = ?,
                       win_count = win_count + ?,
                       draw_count = draw_count + ?,
                       lose_count = lose_count + ?,
                       updated_at = ?
                 WHERE pid = ?
                """,
                (new_points, new_played, win_inc, draw_inc, lose_inc, ts, int(pid)),
            )
            self._conn.execute(
                """
                INSERT INTO division_season_matches (
                    pid, season_no, played_at, division_point,
                    enemy_team_id, home_score, away_score,
                    enemy_side, enemy_name, win_lose
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(pid),
                    season_no,
                    ts,
                    max(0, int(division_point)),
                    int(enemy_team_id),
                    int(home_score),
                    int(away_score),
                    str(enemy_side or "AWAY").upper(),
                    str(enemy_name or ""),
                    wl,
                ),
            )
            self._conn.execute(
                "UPDATE players SET point = ?, division = ? WHERE pid = ?",
                (new_points, int(season["division"]), int(pid)),
            )
        return self.get_or_create_division_season(pid)

    def finish_division_season(self, pid: int) -> dict[str, Any]:
        """Evaluate promotion/retention/relegation for `pid` and start the next season."""
        season = self.get_or_create_division_season(pid)
        cur_div = min(12, max(1, int(season["division"])))
        pts = int(season["season_points"])
        demotion_pts, promo_pts, double_promo_pts = division_rules_for(cur_div)

        if cur_div > 1 and pts >= double_promo_pts:
            new_div = max(1, cur_div - 2)
            outcome = "DOUBLE_PROMOTION"
        elif cur_div > 1 and pts >= promo_pts:
            new_div = cur_div - 1
            outcome = "PROMOTION"
        elif cur_div < 12 and pts < demotion_pts:
            new_div = cur_div + 1
            outcome = "DEMOTION"
        else:
            new_div = cur_div
            outcome = "STAY"

        next_season_no = int(season["season_no"]) + 1
        now = int(time.time())
        with self._conn:
            self._conn.execute(
                """
                UPDATE division_seasons
                   SET season_no = ?,
                       division = ?,
                       season_points = 0,
                       matches_played = 0,
                       win_count = 0,
                       draw_count = 0,
                       lose_count = 0,
                       updated_at = ?
                 WHERE pid = ?
                """,
                (next_season_no, new_div, now, int(pid)),
            )
            self._conn.execute(
                "UPDATE players SET division = ?, point = 0 WHERE pid = ?",
                (new_div, int(pid)),
            )

        updated = self.get_or_create_division_season(pid)
        updated["old_division"] = cur_div
        updated["new_division"] = new_div
        updated["outcome"] = outcome
        return updated

    def get_division_player_counts(self) -> dict[int, int]:
        """Return player counts per division (1..12)."""
        rows = self._conn.execute(
            "SELECT division, COUNT(*) AS cnt FROM players GROUP BY division"
        ).fetchall()
        counts = {d: 0 for d in range(1, 13)}
        for r in rows:
            div = min(12, max(1, int(r["division"] or 12)))
            counts[div] = counts.get(div, 0) + int(r["cnt"] or 0)
        return counts

    def get_ranked_players(
        self,
        *,
        division: str | None = None,
        sort: str = "",
        order: str = "DESC",
        start_index: int = 0,
        limit: int = 100,
        pid_filter: int | None = None,
        is_division_ranking: bool = False,
    ) -> tuple[int, list[tuple[int, Any]]]:
        """Return (total_count, [(1_based_rank, PlayerRecord), ...]) for HTTP ranking queries."""
        div_num = parse_division_code(division)
        direction = "ASC" if (order or "").strip().upper() == "ASC" else "DESC"
        sort_key = (sort or "").strip().upper()

        if sort_key in ("POINT", "DIVISION_POINT"):
            order_sql = f"point {direction}, rating DESC, pid ASC"
        elif sort_key in ("WIN", "WIN_NUM", "WINS"):
            order_sql = f"win_num {direction}, rating DESC, pid ASC"
        elif sort_key in ("DIVISION",):
            order_sql = f"division {'DESC' if direction == 'DESC' else 'ASC'}, point DESC, rating DESC, pid ASC"
        elif sort_key in ("RATING", "RATE"):
            order_sql = f"rating {direction}, win_num DESC, pid ASC"
        elif is_division_ranking:
            order_sql = "division ASC, point DESC, rating DESC, pid ASC"
        else:
            order_sql = f"rating {direction}, win_num DESC, pid ASC"

        if div_num is not None:
            rows = self._conn.execute(
                f"SELECT * FROM players WHERE division = ? ORDER BY {order_sql}",
                (div_num,),
            ).fetchall()
        else:
            rows = self._conn.execute(f"SELECT * FROM players ORDER BY {order_sql}").fetchall()

        ranked = [(idx + 1, self._row_to_player(r)) for idx, r in enumerate(rows)]  # type: ignore[attr-defined]
        total = len(ranked)

        if pid_filter is not None and pid_filter > 0:
            matched = [item for item in ranked if item[1].pid == pid_filter]
            if matched:
                return total, matched

        # PES 2018 clients may send 0 or 1 for the first page; treat both as offset 0.
        raw_start = int(start_index or 0)
        offset = 0 if raw_start <= 1 else raw_start - 1
        page_limit = max(1, min(200, int(limit or 100)))
        return total, ranked[offset : offset + page_limit]
