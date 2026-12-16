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

    def get_myclub_squad_gameplan(self, pid: int, squad_id: int) -> str:
        row = self._conn.execute(
            "SELECT gameplan_data FROM myclub_squads WHERE pid = ? AND squad_id = ?",
            (int(pid), int(squad_id)),
        ).fetchone()
        return str(row["gameplan_data"]) if row is not None else ""

    def set_myclub_main_squad(self, pid: int, squad_id: int) -> None:
        self.ensure_myclub_profile(int(pid))
        with self._conn:
            self._conn.execute(
                "UPDATE myclub_profiles SET main_squad_id = ? WHERE pid = ?",
                (int(squad_id), int(pid)),
            )

    def set_myclub_cloud_squad(self, pid: int, squad_id: int) -> None:
        self.ensure_myclub_profile(int(pid))
        with self._conn:
            self._conn.execute(
                "UPDATE myclub_profiles SET cloud_squad_id = ? WHERE pid = ?",
                (int(squad_id), int(pid)),
            )

    def set_myclub_squad_gameplan(self, pid: int, squad_id: int, gameplan_data: str) -> None:
        with self._conn:
            self._conn.execute(
                "UPDATE myclub_squads SET gameplan_data = ? WHERE pid = ? AND squad_id = ?",
                (str(gameplan_data or ""), int(pid), int(squad_id)),
            )

    def set_myclub_squad_members(self, pid: int, squad_id: int, member_ids: list[int]) -> None:
        cleaned = [int(x) for x in member_ids if int(x) > 0]
        with self._conn:
            self._conn.execute(
                "UPDATE myclub_squads SET member_ids_json = ? WHERE pid = ? AND squad_id = ?",
                (json.dumps(cleaned), int(pid), int(squad_id)),
            )

    def set_myclub_squad_name(self, pid: int, squad_id: int, name: str) -> None:
        cleaned = str(name or "Squad 1").strip()[:32] or "Squad 1"
        with self._conn:
            self._conn.execute(
                "UPDATE myclub_squads SET name = ? WHERE pid = ? AND squad_id = ?",
                (cleaned, int(pid), int(squad_id)),
            )
