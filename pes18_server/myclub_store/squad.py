"""Query helpers for myClub players, coaches, and squads."""

from __future__ import annotations

import json
import sqlite3
from typing import Any


class MyClubSquadMixin:
    """Read/write helpers for owned myClub players, coaches, and squads.

    Expects on `self` (provided by Database / MyClubEconomyMixin):
      - `self._conn`: sqlite3.Connection
      - `self.ensure_myclub_profile(pid, player_name='')`
    """

    _conn: sqlite3.Connection

    def list_myclub_players(self, pid: int, player_name: str = "") -> list[dict[str, Any]]:
        self.ensure_myclub_profile(int(pid), player_name)
        rows = self._conn.execute(
            """
            SELECT * FROM myclub_players
            WHERE pid = ?
            ORDER BY uniform_number ASC, gameplayer_id ASC
            """,
            (int(pid),),
        ).fetchall()
        return [dict(r) for r in rows]

    def list_myclub_coaches(self, pid: int, player_name: str = "") -> list[dict[str, Any]]:
        self.ensure_myclub_profile(int(pid), player_name)
        rows = self._conn.execute(
            """
            SELECT * FROM myclub_coaches
            WHERE pid = ?
            ORDER BY coach_unique_id ASC
            """,
            (int(pid),),
        ).fetchall()
        return [dict(r) for r in rows]

    def list_myclub_squads(self, pid: int, player_name: str = "") -> list[dict[str, Any]]:
        self.ensure_myclub_profile(int(pid), player_name)
        rows = self._conn.execute(
            """
            SELECT s.*, c.coach_id
            FROM myclub_squads s
            LEFT JOIN myclub_coaches c ON c.coach_unique_id = s.coach_unique_id
            WHERE s.pid = ?
            ORDER BY s.squad_id ASC
            """,
            (int(pid),),
        ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            try:
                item["member_ids"] = [int(x) for x in json.loads(item.get("member_ids_json") or "[]")]
            except Exception:
                item["member_ids"] = []
            out.append(item)
        return out
