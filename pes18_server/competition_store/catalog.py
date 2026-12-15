"""Catalog CRUD, rolling countdown windows, and materialization for Online Competitions."""

from __future__ import annotations

import sqlite3
import time
from typing import Any

from .constants import (
    COMPETITION_CYCLE_SECONDS,
    COMPETITION_MIN_REMAIN_IDLE_SECONDS,
    MAX_DURATION_MINUTES,
    MIN_DURATION_MINUTES,
    _validate_competition_payload,
)


class CompetitionCatalogMixin:
    """Manages `competitions` rows, rolling countdown windows, and catalog queries.

    Expects on `self`:
      - `self._conn`: sqlite3.Connection
      - `self.comp_windows`, `self.comp_watchers`, `self.comp_active_matches` (CompetitionSchemaMixin)
      - `self.get_competition_player_count(compe_id)` (CompetitionStandingsMixin)
      - `self.get_competition_assets(compe_id)` (CompetitionAssetsMixin)
    """

    _conn: sqlite3.Connection
    comp_windows: dict[int, tuple[int, int]]
    comp_watchers: dict[int, set[int]]
    comp_active_matches: dict[int, dict[int, dict[str, Any]]]

    def _row_to_competition_template(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "compe_id": int(row["compe_id"]),
            "compe_mode": str(row["compe_mode"]),
            "compe_kind": str(row["compe_kind"]),
            "compe_license": str(row["compe_license"]),
            "compe_name": str(row["compe_name"]),
            "category": str(row["category"] or ""),
            "use_national": str(row["use_national"]),
            "use_club": str(row["use_club"]),
            "gametime": [
                str(row["gametime_pre"]),
                str(row["gametime_playoff"]),
                str(row["gametime_final"]),
            ],
            "gametime_pre": str(row["gametime_pre"]),
            "gametime_playoff": str(row["gametime_playoff"]),
            "gametime_final": str(row["gametime_final"]),
            "condition": str(row["condition"]),
            "player_capacity": int(row["player_capacity"]),
            "duration_minutes": max(
                MIN_DURATION_MINUTES, min(MAX_DURATION_MINUTES, int(row["duration_minutes"] or 60))
            ),
            "guest_count": 0,
            "is_coach_mode": str(row["is_coach_mode"]),
            "is_random_selection": str(row["is_random_selection"]),
            "is_e_sports": str(row["is_e_sports"]),
            "is_equalization": str(row["is_equalization"]),
            "enabled": int(row["enabled"]),
        }

    def _get_competition_window(
        self, compe_id: int, ts: int, player_num: int, duration_seconds: int = COMPETITION_CYCLE_SECONDS
    ) -> tuple[int, int]:
        """Return a stable (start_ts, end_ts) window for `compe_id`.

        Rolls to a fresh cycle when uninitialized, expired, or when the
        competition is empty and less than 25% (capped at 15 min) remains.
        While active, the window stays fixed so every client sees a live countdown.
        """
        cid = int(compe_id)
        dur = max(MIN_DURATION_MINUTES * 60, min(MAX_DURATION_MINUTES * 60, int(duration_seconds)))
        min_idle = min(COMPETITION_MIN_REMAIN_IDLE_SECONDS, dur // 4)
        start, end = self.comp_windows.get(cid, (0, 0))
        if end <= ts or (player_num == 0 and (end - ts) < min_idle):
            start = ts - (ts % 60)
            end = start + dur
            self.comp_windows[cid] = (start, end)
        return start, end

    def _materialize_competition(self, tpl: dict[str, Any], now: int | None = None) -> dict[str, Any]:
        ts = int(now) if now is not None else int(time.time())
        compe_id = int(tpl["compe_id"])
        player_num = self.get_competition_player_count(compe_id)
        dur_secs = int(tpl.get("duration_minutes", 60)) * 60
        start_ts, end_ts = self._get_competition_window(compe_id, ts, player_num, duration_seconds=dur_secs)
        assets = self.get_competition_assets(compe_id)
        item = dict(tpl)
        item["gametime"] = list(tpl["gametime"])
        item["status"] = "STARTED"
        item["entry_start_time"] = start_ts
        item["entry_end_time"] = end_ts
        item["match_start_time"] = start_ts
        item["match_end_time"] = end_ts
        item["compe_end_time"] = end_ts
        playoff = self.get_playoff_state(compe_id)
        item["playoff_phase"] = playoff["phase"]
        item["playoff_round"] = int(playoff["current_round"])
        if playoff["phase"] == "PLAYOFF":
            item["status"] = "MATCH_CLOSED"
            item["match_end_time"] = start_ts
            item["compe_end_time"] = max(ts + 300, int(playoff["round_start_time"]) + 900)
        elif playoff["phase"] == "FINISHED":
            item["status"] = "FINISHED"
            item["match_end_time"] = start_ts
            item["compe_end_time"] = start_ts
        item["player_num"] = player_num
        item["banner_file_name"] = assets.get("banner", "")
        item["logo_file_name"] = assets.get("logo", "")
        item["ad_file_name"] = assets.get("adfile", "")
        # Verified in PES2018.exe sub_140DE44C0 + sub_140C36EA0 + sub_140C360A0:
        # Licensed themes (notably UEFA_CHAMPIONS_LEAGUE / UEFA_Champions_League)
        # load sub_140D11860 which has a static licensed emblem baked permanently
        # behind the custom logo slot, causing text/emblem overlap. Whenever a
        # custom logo is uploaded, serve the clean NO_LICENSE menu scene
        # (sub_140D15E80) so the custom logo displays cleanly with no overlap.
        if item["logo_file_name"]:
            if item["compe_license"] != "NO_LICENSE":
                item["compe_license"] = "NO_LICENSE"
            if item["compe_kind"] == "UEFA_Champions_League":
                item["compe_kind"] = (
                    "WEPES_NATIONAL_OPEN"
                    if item.get("use_club") == "NO" and item.get("use_national") == "YES"
                    else "WEPES_CLUB_OPEN"
                )
        return item

    def competition_exists(self, compe_id: int) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM competitions WHERE compe_id = ?", (int(compe_id),)
        ).fetchone()
        return row is not None

    def create_competition(self, data: dict[str, Any]) -> tuple[bool, int | str]:
        ok, cleaned = _validate_competition_payload(data)
        if not ok:
            return False, str(cleaned)
        assert isinstance(cleaned, dict)
        now = int(time.time())
        with self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO competitions (
                    compe_mode, compe_kind, compe_license, compe_name,
                    category, use_national, use_club,
                    gametime_pre, gametime_playoff, gametime_final,
                    condition, player_capacity, duration_minutes,
                    is_coach_mode, is_random_selection, is_e_sports, is_equalization,
                    enabled, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cleaned["compe_mode"],
                    cleaned["compe_kind"],
                    cleaned["compe_license"],
                    cleaned["compe_name"],
                    cleaned["category"],
                    cleaned["use_national"],
                    cleaned["use_club"],
                    cleaned["gametime_pre"],
                    cleaned["gametime_playoff"],
                    cleaned["gametime_final"],
                    cleaned["condition"],
                    cleaned["player_capacity"],
                    cleaned["duration_minutes"],
                    cleaned["is_coach_mode"],
                    cleaned["is_random_selection"],
                    cleaned["is_e_sports"],
                    cleaned["is_equalization"],
                    cleaned["enabled"],
                    now,
                ),
            )
            cid = int(cur.lastrowid)
        self.comp_windows.pop(cid, None)
        return True, cid

    def update_competition(self, compe_id: int, data: dict[str, Any]) -> tuple[bool, str]:
        cid = int(compe_id)
        old = self._conn.execute(
            "SELECT duration_minutes FROM competitions WHERE compe_id = ?", (cid,)
        ).fetchone()
        if old is None:
            return False, "Competition not found"
        ok, cleaned = _validate_competition_payload(data)
        if not ok:
            return False, str(cleaned)
        assert isinstance(cleaned, dict)
        now = int(time.time())
        with self._conn:
            self._conn.execute(
                """
                UPDATE competitions
                   SET compe_mode = ?,
                       compe_kind = ?,
                       compe_license = ?,
                       compe_name = ?,
                       category = ?,
                       use_national = ?,
                       use_club = ?,
                       gametime_pre = ?,
                       gametime_playoff = ?,
                       gametime_final = ?,
                       condition = ?,
                       player_capacity = ?,
                       duration_minutes = ?,
                       is_coach_mode = ?,
                       is_random_selection = ?,
                       is_e_sports = ?,
                       is_equalization = ?,
                       enabled = ?,
                       updated_at = ?
                 WHERE compe_id = ?
                """,
                (
                    cleaned["compe_mode"],
                    cleaned["compe_kind"],
                    cleaned["compe_license"],
                    cleaned["compe_name"],
                    cleaned["category"],
                    cleaned["use_national"],
                    cleaned["use_club"],
                    cleaned["gametime_pre"],
                    cleaned["gametime_playoff"],
                    cleaned["gametime_final"],
                    cleaned["condition"],
                    cleaned["player_capacity"],
                    cleaned["duration_minutes"],
                    cleaned["is_coach_mode"],
                    cleaned["is_random_selection"],
                    cleaned["is_e_sports"],
                    cleaned["is_equalization"],
                    cleaned["enabled"],
                    now,
                    cid,
                ),
            )
        if int(old["duration_minutes"]) != int(cleaned["duration_minutes"]):
            self.comp_windows.pop(cid, None)
        return True, f"Updated cup #{cid} ({cleaned['compe_name']})"

    def delete_competition(self, compe_id: int) -> bool:
        cid = int(compe_id)
        with self._conn:
            cur = self._conn.execute("DELETE FROM competitions WHERE compe_id = ?", (cid,))
            if cur.rowcount == 0:
                return False
            self._conn.execute("DELETE FROM comp_assets WHERE compe_id = ?", (cid,))
            self._conn.execute("DELETE FROM comp_entries WHERE compe_id = ?", (cid,))
            self._conn.execute("DELETE FROM comp_playoffs WHERE compe_id = ?", (cid,))
        self.comp_windows.pop(cid, None)
        self.comp_watchers.pop(cid, None)
        self.comp_active_matches.pop(cid, None)
        return True

    def reset_competition_timer(self, compe_id: int, now: int | None = None) -> bool:
        cid = int(compe_id)
        row = self._conn.execute(
            "SELECT duration_minutes FROM competitions WHERE compe_id = ?", (cid,)
        ).fetchone()
        if row is None:
            return False
        ts = int(now) if now is not None else int(time.time())
        dur = max(
            MIN_DURATION_MINUTES * 60,
            min(MAX_DURATION_MINUTES * 60, int(row["duration_minutes"] or 60) * 60),
        )
        start = ts - (ts % 60)
        self.comp_windows[cid] = (start, start + dur)
        return True

    def list_competitions(
        self,
        compe_list_kind: str = "NOW_PLAY",
        compe_mode: str = "NORMAL",
    ) -> list[dict[str, Any]]:
        list_kind = (compe_list_kind or "NOW_PLAY").strip().upper()
        mode = (compe_mode or "NORMAL").strip().upper()
        if list_kind in ("OLD_ALL", "OLD_MY", "SCHEDULE"):
            return []
        now = int(time.time())
        if mode:
            rows = self._conn.execute(
                "SELECT * FROM competitions WHERE enabled = 1 AND UPPER(compe_mode) = ? ORDER BY compe_id ASC",
                (mode,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM competitions WHERE enabled = 1 ORDER BY compe_id ASC"
            ).fetchall()
        return [self._materialize_competition(self._row_to_competition_template(r), now) for r in rows]

    def get_competition(self, compe_id: int, now: int | None = None) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM competitions WHERE compe_id = ?",
            (int(compe_id),),
        ).fetchone()
        if row is None:
            return None
        return self._materialize_competition(self._row_to_competition_template(row), now=now)

    def get_first_competition(self, now: int | None = None) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM competitions WHERE enabled = 1 ORDER BY compe_id ASC LIMIT 1"
        ).fetchone()
        if row is None:
            row = self._conn.execute(
                "SELECT * FROM competitions ORDER BY compe_id ASC LIMIT 1"
            ).fetchone()
        if row is None:
            return None
        return self._materialize_competition(self._row_to_competition_template(row), now=now)
