"""SQLite persistence for Team Play Lobby (11v11 / MOMLobby) position ratings.

Binary-verified schemas from PES2018.exe (Patch 1.05.00, IDA Pro Hex-Rays):
  - CMD_SET_POSITION_RATING : sub_14191C380 (position: str, rating: int)
  - CMD_GET_POSITION_RATING : sub_1418D3060 / sub_1418D3BD0 (13-slot pos_rating_list,
                              total_position_rating, total_position_match_num)
  - CMD_GET_ROOM_BESTPLAYER : sub_14190AC80 / sub_140E74B90 (13 position_best_player,
                              6 role_best_player; each {pid, rating, game_count})
"""

from __future__ import annotations

import sqlite3
from typing import Any

TEAMPLAY_POSITIONS: tuple[str, ...] = (
    "position_GK",
    "position_CB",
    "position_LSB",
    "position_RSB",
    "position_DMF",
    "position_CMF",
    "position_LMF",
    "position_RMF",
    "position_OMF",
    "position_LWG",
    "position_RWG",
    "position_ST",
    "position_CF",
)

# 6 role buckets matching CMD_GET_ROOM_BESTPLAYER role_best_player[6]
TEAMPLAY_ROLE_BUCKETS: tuple[tuple[str, ...], ...] = (
    ("position_GK",),
    ("position_CB", "position_DF"),
    ("position_LSB", "position_RSB", "position_LWB", "position_RWB", "position_SB", "position_WB"),
    ("position_DMF", "position_CMF", "position_MF"),
    ("position_LMF", "position_RMF", "position_OMF", "position_SMF", "position_LWG", "position_RWG", "position_WG"),
    ("position_ST", "position_CF", "position_FW"),
)

_POS_ALIAS_TO_INDEX: dict[str, int] = {
    "GK": 0, "POSITION_GK": 0,
    "CB": 1, "POSITION_CB": 1,
    "LB": 2, "LSB": 2, "POSITION_LSB": 2, "LWB": 2, "POSITION_LWB": 2,
    "RB": 3, "RSB": 3, "POSITION_RSB": 3, "RWB": 3, "POSITION_RWB": 3,
    "DMF": 4, "POSITION_DMF": 4,
    "CMF": 5, "POSITION_CMF": 5,
    "LMF": 6, "POSITION_LMF": 6,
    "RMF": 7, "POSITION_RMF": 7,
    "AMF": 8, "OMF": 8, "POSITION_OMF": 8,
    "LWF": 9, "LWG": 9, "POSITION_LWG": 9,
    "RWF": 10, "RWG": 10, "POSITION_RWG": 10,
    "SS": 11, "ST": 11, "POSITION_ST": 11,
    "CF": 12, "POSITION_CF": 12,
}

_TEAMPLAY_SCHEMA_DDL = """
CREATE TABLE IF NOT EXISTS player_position_ratings (
    pid INTEGER NOT NULL,
    position TEXT NOT NULL,
    rating_sum INTEGER NOT NULL DEFAULT 0,
    game_count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (pid, position)
);
"""


def _pos_to_index(position: str) -> int | None:
    return _POS_ALIAS_TO_INDEX.get(position.strip().upper())


def _canonical_pos(position: str) -> str:
    idx = _pos_to_index(position)
    if idx is not None:
        return TEAMPLAY_POSITIONS[idx]
    return position.strip()


class TeamPlayStoreMixin:
    """SQLite mixin for Team Play Lobby per-position match ratings."""

    _conn: sqlite3.Connection

    def _init_teamplay_schema(self) -> None:
        self._conn.executescript(_TEAMPLAY_SCHEMA_DDL)
        self._conn.commit()

    def record_position_rating(self, pid: int, position: str, rating: int) -> None:
        if pid <= 0 or not position.strip():
            return
        pos_key = position.strip()
        clamped = max(0, min(int(rating), 1000))
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO player_position_ratings (pid, position, rating_sum, game_count)
                VALUES (?, ?, ?, 1)
                ON CONFLICT(pid, position) DO UPDATE SET
                    rating_sum = rating_sum + excluded.rating_sum,
                    game_count = game_count + 1
                """,
                (pid, pos_key, clamped),
            )

    def get_position_ratings(self, pid: int) -> tuple[list[dict[str, Any]], int, int]:
        if pid <= 0:
            return [], 0, 0
        rows = self._conn.execute(
            "SELECT position, rating_sum, game_count FROM player_position_ratings WHERE pid = ? ORDER BY position",
            (pid,),
        ).fetchall()
        items: list[dict[str, Any]] = []
        total_sum = 0
        total_games = 0
        for row in rows:
            gc = max(1, int(row["game_count"]))
            rsum = int(row["rating_sum"])
            items.append(
                {
                    "position": str(row["position"]),
                    "rating": rsum // gc,
                    "game_count": gc,
                }
            )
            total_sum += rsum
            total_games += gc
        avg_total = (total_sum // total_games) if total_games > 0 else 0
        return items[:13], avg_total, total_games

    def get_room_best_players(
        self, member_pids: list[int]
    ) -> tuple[list[dict[str, int]], list[dict[str, int]]]:
        pos_best: list[dict[str, int]] = [{"pid": 0, "rating": 0, "game_count": 0} for _ in range(13)]
        role_best: list[dict[str, int]] = [{"pid": 0, "rating": 0, "game_count": 0} for _ in range(6)]
        clean_pids = [int(p) for p in member_pids if int(p) > 0]
        if not clean_pids:
            return pos_best, role_best
        placeholders = ",".join("?" for _ in clean_pids)
        rows = self._conn.execute(
            f"SELECT pid, position, rating_sum, game_count FROM player_position_ratings WHERE pid IN ({placeholders})",
            clean_pids,
        ).fetchall()
        role_agg: dict[tuple[int, int], list[int]] = {}
        for row in rows:
            pid = int(row["pid"])
            pos_str = str(row["position"])
            rsum = int(row["rating_sum"])
            gc = max(1, int(row["game_count"]))
            avg = rsum // gc
            idx = _pos_to_index(pos_str)
            if idx is not None:
                cur = pos_best[idx]
                if (avg, gc) > (cur["rating"], cur["game_count"]):
                    pos_best[idx] = {"pid": pid, "rating": avg, "game_count": gc}
            canon = _canonical_pos(pos_str)
            for r_idx, bucket in enumerate(TEAMPLAY_ROLE_BUCKETS):
                if canon in bucket or pos_str in bucket:
                    acc = role_agg.setdefault((r_idx, pid), [0, 0])
                    acc[0] += rsum
                    acc[1] += gc
                    break
        for (r_idx, pid), (rsum, gc) in role_agg.items():
            avg = rsum // max(1, gc)
            cur = role_best[r_idx]
            if (avg, gc) > (cur["rating"], cur["game_count"]):
                role_best[r_idx] = {"pid": pid, "rating": avg, "game_count": gc}
        return pos_best, role_best
