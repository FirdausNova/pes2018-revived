"""Catalog and player entry persistence for PES LEAGUE competitions."""

from __future__ import annotations

import sqlite3
import time
from typing import Any


class PesLeagueCatalogMixin:
    """Manages PES LEAGUE competition catalog, materialization, and entries.

    Expects on `self`:
      - `self._conn`: sqlite3.Connection
    """

    _conn: sqlite3.Connection

    def _materialize_pesleague_comp(
        self, row: sqlite3.Row, now: int | None = None
    ) -> dict[str, Any]:
        ts = int(time.time()) if now is None else int(now)
        dur = max(3600, int(row["duration_sec"] or 604800))
        start_date = ts - 3600
        end_date = ts + dur
        entry_num = int(
            self._conn.execute(
                "SELECT COUNT(*) FROM pesleague_entries WHERE compe_id = ? AND round_id = ?",
                (int(row["compe_id"]), int(row["round_id"])),
            ).fetchone()[0]
        )
        return {
            "compe_id": int(row["compe_id"]),
            "round_id": int(row["round_id"]),
            "mode": str(row["mode"]),
            "compe_name": str(row["compe_name"]),
            "compe_type": str(row["compe_type"]),
            "match_type": str(row["match_type"]),
            "start_date": start_date,
            "end_date": end_date,
            "entry_limit_date": end_date,
            "match_end_date": end_date,
            "entry_user_num": entry_num,
            "entry_user_max": int(row["entry_user_max"]),
            "banner_file_name": str(row["banner_file_name"] or "pesLeagueMainBannerDL"),
            "compe_license": str(row["compe_license"] or "NO_LICENSE"),
            "match_time": int(row["match_time"]),
            "condition": str(row["condition"] or "NORMAL"),
            "ranking_match_num": int(row["ranking_match_num"]),
            "trade_num": int(row["trade_num"]),
            "is_equalization": str(row["is_equalization"] or "YES"),
            "overview_info": str(row["overview_info"] or ""),
            "reward_info": str(row["reward_info"] or ""),
            "need_match_num": int(row["need_match_num"]),
            "need_point": int(row["need_point"]),
            "is_end": str(row["is_end"] or "NO"),
        }

    def get_pesleague_mainmenu_info(self, pid: int) -> dict[str, str]:
        row = self._conn.execute(
            "SELECT division, new_result FROM pesleague_profiles WHERE pid = ?",
            (int(pid),),
        ).fetchone()
        if row is None:
            return {"division": "NONE", "new_result": "NO"}
        return {
            "division": str(row["division"] or "NONE"),
            "new_result": str(row["new_result"] or "NO"),
        }

    def list_pesleague_competitions(
        self,
        pid: int,
        mode: str = "PESLEAGUE",
        start_index: int = 0,
        is_end: str = "NO",
        is_join_only: str = "NO",
        limit: int = 20,
    ) -> tuple[int, list[dict[str, Any]]]:
        want_end = "YES" if str(is_end).upper() == "YES" else "NO"
        join_only = str(is_join_only).upper() == "YES"
        joined = {
            (int(r["compe_id"]), int(r["round_id"]))
            for r in self._conn.execute(
                "SELECT compe_id, round_id FROM pesleague_entries WHERE pid = ?",
                (int(pid),),
            ).fetchall()
        }
        rows = self._conn.execute(
            """
            SELECT * FROM pesleague_competitions
            WHERE enabled = 1 AND is_end = ? AND (? = '' OR mode = ?)
            ORDER BY compe_id ASC, round_id ASC
            """,
            (want_end, str(mode or ""), str(mode or "")),
        ).fetchall()
        now = int(time.time())
        items: list[dict[str, Any]] = []
        for r in rows:
            is_entry = (int(r["compe_id"]), int(r["round_id"])) in joined
            if join_only and not is_entry:
                continue
            mat = self._materialize_pesleague_comp(r, now=now)
            mat["is_entry"] = "YES" if is_entry else "NO"
            items.append(mat)
        total = len(items)
        start = max(0, int(start_index))
        return total, items[start : start + max(1, int(limit))]

    def get_pesleague_competition(
        self, compe_id: int, round_id: int = 1
    ) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM pesleague_competitions WHERE compe_id = ? AND round_id = ?",
            (int(compe_id), int(round_id)),
        ).fetchone()
        if row is None:
            row = self._conn.execute(
                "SELECT * FROM pesleague_competitions WHERE compe_id = ? ORDER BY round_id ASC LIMIT 1",
                (int(compe_id),),
            ).fetchone()
        return self._materialize_pesleague_comp(row) if row is not None else None

    def get_pesleague_entry(
        self, compe_id: int, round_id: int, pid: int
    ) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM pesleague_entries WHERE compe_id = ? AND round_id = ? AND pid = ?",
            (int(compe_id), int(round_id), int(pid)),
        ).fetchone()
        return dict(row) if row is not None else None

    def get_active_pesleague_entry(self, pid: int) -> dict[str, Any] | None:
        row = self._conn.execute(
            """
            SELECT e.*
            FROM pesleague_entries e
            JOIN pesleague_competitions c
              ON c.compe_id = e.compe_id AND c.round_id = e.round_id
            WHERE e.pid = ? AND c.is_end = 'NO'
            ORDER BY e.updated_at DESC, e.compe_id ASC, e.round_id ASC
            LIMIT 1
            """,
            (int(pid),),
        ).fetchone()
        return dict(row) if row is not None else None

    def join_pesleague_competition(
        self, compe_id: int, round_id: int, pid: int, team_id: int = 0
    ) -> dict[str, Any]:
        now = int(time.time())
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO pesleague_entries (
                    compe_id, round_id, pid, team_id, joined_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(compe_id, round_id, pid) DO UPDATE SET
                    team_id = CASE WHEN excluded.team_id > 0 THEN excluded.team_id ELSE pesleague_entries.team_id END,
                    updated_at = excluded.updated_at
                """,
                (int(compe_id), int(round_id), int(pid), int(team_id), now, now),
            )
            self._conn.execute(
                """
                INSERT INTO pesleague_profiles (pid, division, new_result, updated_at)
                VALUES (?, 'NONE', 'NO', ?)
                ON CONFLICT(pid) DO UPDATE SET updated_at = excluded.updated_at
                """,
                (int(pid), now),
            )
        return self.get_pesleague_entry(compe_id, round_id, pid) or {}

    def leave_pesleague_competition(
        self, pid: int, compe_id: int | None = None, round_id: int | None = None
    ) -> int:
        with self._conn:
            if compe_id is not None and int(compe_id) > 0:
                if round_id is not None and int(round_id) > 0:
                    cur = self._conn.execute(
                        "DELETE FROM pesleague_entries WHERE pid = ? AND compe_id = ? AND round_id = ?",
                        (int(pid), int(compe_id), int(round_id)),
                    )
                else:
                    cur = self._conn.execute(
                        "DELETE FROM pesleague_entries WHERE pid = ? AND compe_id = ?",
                        (int(pid), int(compe_id)),
                    )
            else:
                cur = self._conn.execute(
                    "DELETE FROM pesleague_entries WHERE pid = ?",
                    (int(pid),),
                )
        return int(cur.rowcount)
