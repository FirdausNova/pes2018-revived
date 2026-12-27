"""SQLite match history & Elo rating repository mixin for PES 2018 Revived."""

from __future__ import annotations

import sqlite3
import time
from typing import Any

from ..models import MatchRecord

ELO_K = 32
ELO_MIN_RATING = 100


def compute_elo(home_rating: int, away_rating: int, winner_side: str) -> tuple[int, int]:
    """Compute updated (home_rating, away_rating) using standard Elo (K=32)."""
    expected_home = 1.0 / (1.0 + 10.0 ** ((away_rating - home_rating) / 400.0))
    if winner_side == "WINNER_HOME":
        actual_home = 1.0
    elif winner_side == "WINNER_AWAY":
        actual_home = 0.0
    else:
        actual_home = 0.5
    delta = int(round(ELO_K * (actual_home - expected_home)))
    if actual_home == 1.0 and delta == 0:
        delta = 1
    elif actual_home == 0.0 and delta == 0:
        delta = -1
    new_home = max(ELO_MIN_RATING, int(home_rating) + delta)
    new_away = max(ELO_MIN_RATING, int(away_rating) - delta)
    return new_home, new_away


class MatchStoreMixin:
    """SQLite persistence for completed matches and player Elo/stats updates.

    Expects on `self` (provided by Database):
      - `self._conn`: sqlite3.Connection
      - `self.get_player_by_pid(pid)`
    """

    _conn: sqlite3.Connection

    def _init_match_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS matches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                match_id TEXT NOT NULL DEFAULT '',
                room_id INTEGER NOT NULL DEFAULT 0,
                played_at INTEGER NOT NULL,
                home_pid INTEGER NOT NULL,
                away_pid INTEGER NOT NULL,
                home_name TEXT NOT NULL DEFAULT '',
                away_name TEXT NOT NULL DEFAULT '',
                home_team_id INTEGER NOT NULL DEFAULT 0,
                away_team_id INTEGER NOT NULL DEFAULT 0,
                home_score INTEGER NOT NULL DEFAULT 0,
                away_score INTEGER NOT NULL DEFAULT 0,
                home_pk INTEGER NOT NULL DEFAULT 0,
                away_pk INTEGER NOT NULL DEFAULT 0,
                winner_side TEXT NOT NULL DEFAULT 'WINNER_NONE',
                gameend_reason TEXT NOT NULL DEFAULT 'NORMAL_END',
                match_category TEXT NOT NULL DEFAULT 'FREE_MATCH_1VS1',
                home_old_rating INTEGER NOT NULL DEFAULT 400,
                home_new_rating INTEGER NOT NULL DEFAULT 400,
                away_old_rating INTEGER NOT NULL DEFAULT 400,
                away_new_rating INTEGER NOT NULL DEFAULT 400
            );

            CREATE INDEX IF NOT EXISTS idx_matches_home_pid ON matches(home_pid, id DESC);
            CREATE INDEX IF NOT EXISTS idx_matches_away_pid ON matches(away_pid, id DESC);

            CREATE TABLE IF NOT EXISTS match_goal_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                match_row_id INTEGER NOT NULL,
                seq INTEGER NOT NULL DEFAULT 0,
                side TEXT NOT NULL,
                minute INTEGER NOT NULL,
                gtimer INTEGER NOT NULL DEFAULT 0,
                goal_gameplayer_id INTEGER NOT NULL DEFAULT 0,
                goal_player_side TEXT NOT NULL DEFAULT '',
                is_own_goal INTEGER NOT NULL DEFAULT 0,
                player_name TEXT NOT NULL DEFAULT '',
                assist_gameplayer_id INTEGER NOT NULL DEFAULT 0,
                assist_player_side TEXT NOT NULL DEFAULT '',
                assist_name TEXT NOT NULL DEFAULT '',
                FOREIGN KEY (match_row_id) REFERENCES matches(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_match_goal_events_match
                ON match_goal_events(match_row_id, minute ASC, seq ASC, id ASC);
            """
        )
        self._conn.commit()

    def _row_to_match(self, r: sqlite3.Row) -> MatchRecord:
        return MatchRecord(
            id=int(r["id"]),
            match_id=str(r["match_id"] or ""),
            room_id=int(r["room_id"] or 0),
            played_at=int(r["played_at"] or 0),
            home_pid=int(r["home_pid"] or 0),
            away_pid=int(r["away_pid"] or 0),
            home_name=str(r["home_name"] or ""),
            away_name=str(r["away_name"] or ""),
            home_team_id=int(r["home_team_id"] or 0),
            away_team_id=int(r["away_team_id"] or 0),
            home_score=int(r["home_score"] or 0),
            away_score=int(r["away_score"] or 0),
            home_pk=int(r["home_pk"] or 0),
            away_pk=int(r["away_pk"] or 0),
            winner_side=str(r["winner_side"] or "WINNER_NONE"),
            gameend_reason=str(r["gameend_reason"] or "NORMAL_END"),
            match_category=str(r["match_category"] or "FREE_MATCH_1VS1"),
            home_old_rating=int(r["home_old_rating"] or 400),
            home_new_rating=int(r["home_new_rating"] or 400),
            away_old_rating=int(r["away_old_rating"] or 400),
            away_new_rating=int(r["away_new_rating"] or 400),
        )

    def _load_match_participant(self, pid: int) -> tuple[Any, str, int]:
        player = self.get_player_by_pid(pid)  # type: ignore[attr-defined]
        name = player.name if player else f"Player{pid}"
        rating = int(player.rating) if player else 400
        return player, name, rating

    def _update_player_match_stats(
        self,
        player: Any,
        pid: int,
        new_rating: int,
        *,
        won: bool,
        lost: bool,
        draw: bool,
        scored: int,
        conceded: int,
    ) -> int:
        if player is None:
            return 1 if won else 0
        new_cont = (int(player.cont_win_num) + 1) if won else 0
        new_cont_max = max(int(player.cont_win_max_num), new_cont)
        self._conn.execute(
            """
            UPDATE players
               SET rating = ?,
                   match_num = match_num + 1,
                   win_num = win_num + ?,
                   lose_num = lose_num + ?,
                   draw_num = draw_num + ?,
                   cont_win_num = ?,
                   cont_win_max_num = ?,
                   goal = goal + ?,
                   lost_goal = lost_goal + ?
             WHERE pid = ?
            """,
            (
                new_rating,
                1 if won else 0,
                1 if lost else 0,
                1 if draw else 0,
                new_cont,
                new_cont_max,
                int(scored),
                int(conceded),
                pid,
            ),
        )
        return new_cont

    def _insert_match_row(self, params: tuple[Any, ...]) -> int:
        cur = self._conn.execute(
            """
            INSERT INTO matches (
                match_id, room_id, played_at,
                home_pid, away_pid, home_name, away_name,
                home_team_id, away_team_id,
                home_score, away_score, home_pk, away_pk,
                winner_side, gameend_reason, match_category,
                home_old_rating, home_new_rating,
                away_old_rating, away_new_rating
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            params,
        )
        return int(cur.lastrowid or 0)

    def _insert_match_goal_events(
        self,
        match_row_id: int,
        goal_events: list[dict[str, Any]],
    ) -> None:
        if match_row_id <= 0 or not goal_events:
            return
        rows = [
            (
                int(match_row_id),
                int(e.get("seq", idx)),
                str(e.get("side") or "").upper(),
                int(e.get("minute") or 0),
                int(e.get("gtimer") or 0),
                int(e.get("goal_gameplayer_id") or 0),
                str(e.get("goal_player_side") or "").upper(),
                1 if e.get("is_own_goal") else 0,
                str(e.get("player_name") or "").strip(),
                int(e.get("assist_gameplayer_id") or 0),
                str(e.get("assist_player_side") or "").upper(),
                str(e.get("assist_name") or "").strip(),
            )
            for idx, e in enumerate(goal_events)
            if str(e.get("side") or "").upper() in ("HOME", "AWAY")
        ]
        if not rows:
            return
        self._conn.executemany(
            """
            INSERT INTO match_goal_events (
                match_row_id, seq, side, minute, gtimer,
                goal_gameplayer_id, goal_player_side, is_own_goal, player_name,
                assist_gameplayer_id, assist_player_side, assist_name
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )

    def get_match_goal_events(self, match_row_ids: list[int]) -> dict[int, list[dict[str, Any]]]:
        """Batch-load ordered goal events keyed by matches.id."""
        ids = sorted({int(mid) for mid in match_row_ids if int(mid) > 0})
        if not ids:
            return {}
        placeholders = ",".join("?" for _ in ids)
        rows = self._conn.execute(
            f"""
            SELECT match_row_id, seq, side, minute, gtimer,
                   goal_gameplayer_id, goal_player_side, is_own_goal, player_name,
                   assist_gameplayer_id, assist_player_side, assist_name
              FROM match_goal_events
             WHERE match_row_id IN ({placeholders})
             ORDER BY match_row_id ASC, minute ASC, seq ASC, id ASC
            """,
            tuple(ids),
        ).fetchall()
        grouped: dict[int, list[dict[str, Any]]] = {}
        for r in rows:
            mid = int(r["match_row_id"])
            grouped.setdefault(mid, []).append(
                {
                    "seq": int(r["seq"] or 0),
                    "side": str(r["side"] or "").upper(),
                    "minute": int(r["minute"] or 0),
                    "gtimer": int(r["gtimer"] or 0),
                    "goal_gameplayer_id": int(r["goal_gameplayer_id"] or 0),
                    "goal_player_side": str(r["goal_player_side"] or "").upper(),
                    "is_own_goal": bool(r["is_own_goal"]),
                    "player_name": str(r["player_name"] or "").strip(),
                    "assist_gameplayer_id": int(r["assist_gameplayer_id"] or 0),
                    "assist_player_side": str(r["assist_player_side"] or "").upper(),
                    "assist_name": str(r["assist_name"] or "").strip(),
                }
            )
        return grouped

    def record_match_result(
        self,
        *,
        match_id: str,
        room_id: int,
        home_pid: int,
        away_pid: int,
        home_team_id: int,
        away_team_id: int,
        home_score: int,
        away_score: int,
        home_pk: int = 0,
        away_pk: int = 0,
        winner_side: str = "WINNER_NONE",
        gameend_reason: str = "NORMAL_END",
        match_category: str = "FREE_MATCH_1VS1",
        played_at: int | None = None,
        goal_events: list[dict[str, Any]] | None = None,
    ) -> dict[int, dict[str, Any]]:
        """Persist a finished match, update Elo and W/L/D/goal stats atomically."""
        ts = int(played_at) if played_at is not None else int(time.time())
        home_p, home_name, home_old = self._load_match_participant(home_pid)
        away_p, away_name, away_old = self._load_match_participant(away_pid)
        home_new, away_new = compute_elo(home_old, away_old, winner_side)

        home_won = winner_side == "WINNER_HOME"
        away_won = winner_side == "WINNER_AWAY"
        is_draw = not home_won and not away_won

        match_row = (
            str(match_id or ""), int(room_id), ts,
            int(home_pid), int(away_pid), home_name, away_name,
            int(home_team_id), int(away_team_id),
            int(home_score), int(away_score), int(home_pk), int(away_pk),
            winner_side, gameend_reason, match_category,
            home_old, home_new, away_old, away_new,
        )
        with self._conn:
            home_cont = self._update_player_match_stats(
                home_p, home_pid, home_new,
                won=home_won, lost=away_won, draw=is_draw,
                scored=home_score, conceded=away_score,
            )
            away_cont = self._update_player_match_stats(
                away_p, away_pid, away_new,
                won=away_won, lost=home_won, draw=is_draw,
                scored=away_score, conceded=home_score,
            )
            match_row_id = self._insert_match_row(match_row)
            if goal_events:
                self._insert_match_goal_events(match_row_id, goal_events)

        return {
            home_pid: {
                "name": home_name,
                "old_rating": home_old,
                "new_rating": home_new,
                "cont_win_num": home_cont,
            },
            away_pid: {
                "name": away_name,
                "old_rating": away_old,
                "new_rating": away_new,
                "cont_win_num": away_cont,
            },
        }

    def get_match_history(
        self,
        pid: int,
        *,
        game_res_type: str = "ALL",
        limit: int = 30,
    ) -> list[MatchRecord]:
        """Return most recent matches involving `pid`."""
        kind = (game_res_type or "ALL").upper()
        where_extra = ""
        if kind == "RANK":
            where_extra = "AND match_category = 'RANK_MATCH'"
        elif kind.startswith("MYCLUB"):
            if "COM" in kind:
                where_extra = "AND match_category = 'VSCOM'"
            elif "COACH" in kind or "SIM" in kind:
                where_extra = "AND match_category = 'MYCLUB_RANK_SIM'"
            elif "RANK" in kind:
                where_extra = "AND match_category = 'MYCLUB_RANK'"
            else:
                where_extra = "AND (match_category = 'VSCOM' OR match_category LIKE 'MYCLUB%')"
        rows = self._conn.execute(
            f"""
            SELECT * FROM matches
             WHERE (home_pid = ? OR away_pid = ?)
               {where_extra}
             ORDER BY id DESC
             LIMIT ?
            """,
            (int(pid), int(pid), int(limit)),
        ).fetchall()
        return [self._row_to_match(r) for r in rows]
