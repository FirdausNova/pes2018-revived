"""Query helpers for myClub players, coaches, and squads."""

from __future__ import annotations

import json
import sqlite3
import time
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
        coach_map = {
            int(c["coach_unique_id"]): int(c["coach_id"])
            for c in self._conn.execute(
                "SELECT coach_unique_id, coach_id FROM myclub_coaches WHERE pid = ?",
                (int(pid),),
            ).fetchall()
        }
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
            try:
                raw_uids = json.loads(item.get("coach_unique_ids_json") or "[]")
            except Exception:
                raw_uids = []
            main_uid = int(item.get("coach_unique_id") or 0)
            uids = ([int(x) for x in raw_uids] if raw_uids else [main_uid, 0, 0])[:3]
            while len(uids) < 3:
                uids.append(0)
            if uids[0] == 0 and main_uid > 0:
                uids[0] = main_uid
            item["coach_unique_id_list"] = uids
            item["coach_id_list"] = [coach_map.get(u, 0) for u in uids]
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

    def create_myclub_squad(self, pid: int, coach_unique_id: int, name: str) -> int:
        pid = int(pid)
        self.ensure_myclub_profile(pid)
        cleaned = str(name or "New Squad").strip()[:32] or "New Squad"
        with self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO myclub_squads (pid, name, coach_unique_id, coach_unique_ids_json, member_ids_json, gameplan_data)
                VALUES (?, ?, ?, ?, '[]', '')
                """,
                (pid, cleaned, int(coach_unique_id), json.dumps([int(coach_unique_id), 0, 0])),
            )
            return int(cur.lastrowid or 1)

    def copy_myclub_squad(self, pid: int, copy_squad_id: int, name: str) -> int:
        pid = int(pid)
        self.ensure_myclub_profile(pid)
        src = self._conn.execute(
            "SELECT * FROM myclub_squads WHERE pid = ? AND squad_id = ?",
            (pid, int(copy_squad_id)),
        ).fetchone()
        if src is None:
            return 0
        cleaned = str(name or f"{src['name']} Copy").strip()[:32] or "Squad Copy"
        with self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO myclub_squads (pid, name, coach_unique_id, coach_unique_ids_json, member_ids_json, gameplan_data)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    pid, cleaned, int(src["coach_unique_id"]),
                    str(src["coach_unique_ids_json"] or ""),
                    str(src["member_ids_json"] or "[]"),
                    str(src["gameplan_data"] or ""),
                ),
            )
            return int(cur.lastrowid or 1)

    def delete_myclub_squad(self, pid: int, squad_id: int) -> bool:
        pid, sid = int(pid), int(squad_id)
        with self._conn:
            total = int(self._conn.execute("SELECT COUNT(*) FROM myclub_squads WHERE pid = ?", (pid,)).fetchone()[0])
            if total <= 1:
                return False
            self._conn.execute("DELETE FROM myclub_squads WHERE pid = ? AND squad_id = ?", (pid, sid))
            fallback = self._conn.execute(
                "SELECT squad_id FROM myclub_squads WHERE pid = ? ORDER BY squad_id ASC LIMIT 1",
                (pid,),
            ).fetchone()
            if fallback:
                fb_id = int(fallback["squad_id"])
                self._conn.execute(
                    "UPDATE myclub_profiles SET main_squad_id = CASE WHEN main_squad_id = ? THEN ? ELSE main_squad_id END, cloud_squad_id = CASE WHEN cloud_squad_id = ? THEN ? ELSE cloud_squad_id END WHERE pid = ?",
                    (sid, fb_id, sid, fb_id, pid),
                )
        return True

    def set_myclub_squad_coach(
        self, pid: int, squad_id: int, coach_unique_id: int, tactics_kind: int, gameplan_data: str = ""
    ) -> None:
        pid, sid, cuid = int(pid), int(squad_id), int(coach_unique_id)
        slot = max(0, min(2, int(tactics_kind)))
        row = self._conn.execute(
            "SELECT coach_unique_id, coach_unique_ids_json FROM myclub_squads WHERE pid = ? AND squad_id = ?",
            (pid, sid),
        ).fetchone()
        if row is None:
            return
        try:
            uids = [int(x) for x in json.loads(row["coach_unique_ids_json"] or "[]")]
        except Exception:
            uids = []
        if not uids:
            uids = [int(row["coach_unique_id"] or 0), 0, 0]
        while len(uids) < 3:
            uids.append(0)
        uids[slot] = cuid
        with self._conn:
            self._conn.execute(
                """
                UPDATE myclub_squads
                SET coach_unique_id = ?, coach_unique_ids_json = ?,
                    gameplan_data = CASE WHEN ? != '' THEN ? ELSE gameplan_data END
                WHERE pid = ? AND squad_id = ?
                """,
                (uids[0], json.dumps(uids[:3]), gameplan_data, gameplan_data, pid, sid),
            )

    def get_myclub_profile_extras(self, pid: int) -> dict[str, Any]:
        row = self._conn.execute(
            "SELECT * FROM myclub_profile_extras WHERE pid = ?", (int(pid),)
        ).fetchone()
        if row is None:
            return {"commentary_id": 0, "hometown_nation_id": 0, "hometown_label": "", "hometown_name": ""}
        return dict(row)

    def set_myclub_team_name(self, pid: int, team_name: str, team_short: str, commentary_id: int = 0) -> None:
        pid = int(pid)
        prof = self.ensure_myclub_profile(pid)
        tname = str(team_name or "").strip()[:24] or str(prof["team_name"])
        tshort = str(team_short or "").strip().upper()[:3] or str(prof["team_name_short"])
        with self._conn:
            self._conn.execute(
                "UPDATE myclub_profiles SET team_name = ?, team_name_short = ?, updated_at = ? WHERE pid = ?",
                (tname, tshort, int(time.time()), pid),
            )
            self._conn.execute(
                """
                INSERT INTO myclub_profile_extras (pid, commentary_id) VALUES (?, ?)
                ON CONFLICT(pid) DO UPDATE SET commentary_id = excluded.commentary_id
                """,
                (pid, int(commentary_id)),
            )

    def set_myclub_team_base(self, pid: int, base_team_id: int) -> None:
        pid = int(pid)
        self.ensure_myclub_profile(pid)
        with self._conn:
            self._conn.execute(
                "UPDATE myclub_profiles SET base_team_id = ?, updated_at = ? WHERE pid = ?",
                (int(base_team_id), int(time.time()), pid),
            )

    def set_myclub_hometown(self, pid: int, nation_id: int, label: str, name: str) -> None:
        pid = int(pid)
        self.ensure_myclub_profile(pid)
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO myclub_profile_extras (pid, hometown_nation_id, hometown_label, hometown_name)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(pid) DO UPDATE SET
                    hometown_nation_id = excluded.hometown_nation_id,
                    hometown_label = excluded.hometown_label,
                    hometown_name = excluded.hometown_name
                """,
                (pid, int(nation_id), str(label or "")[:32], str(name or "")[:32]),
            )
