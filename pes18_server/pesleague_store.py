"""SQLite persistence, seeded catalog, and default banner assets for PES LEAGUE."""

from __future__ import annotations

import sqlite3
import struct
import time
import zlib
from typing import Any

_DEFAULT_BANNER_NAMES = frozenset(
    {
        "pesLeagueMainBannerDL",
        "pesLeagueMyCulbMainBannerDL",
    }
)
_CACHED_BANNER_PNG: bytes | None = None

DEFAULT_PESLEAGUE_COMPETITIONS: tuple[dict[str, Any], ...] = (
    {
        "compe_id": 101,
        "round_id": 1,
        "mode": "PESLEAGUE",
        "compe_name": "PES LEAGUE Weekly Finals 1v1",
        "compe_type": "MATCHING",
        "match_type": "PES_LEAGUE_MATCH_1VS1",
        "duration_sec": 7 * 86400,
        "entry_user_max": 1000,
        "banner_file_name": "pesLeagueMainBannerDL",
        "compe_license": "NO_LICENSE",
        "match_time": 10,
        "condition": "NORMAL",
        "ranking_match_num": 5,
        "trade_num": 3,
        "is_equalization": "YES",
        "overview_info": (
            "PES LEAGUE Weekly Finals (1v1).\n"
            "Your best 5 consecutive match results determine your ranking points.\n"
            "All teams are equalized for competitive fair play."
        ),
        "need_match_num": 5,
        "need_point": 10,
    },
    {
        "compe_id": 102,
        "round_id": 1,
        "mode": "PESLEAGUE",
        "compe_name": "PES LEAGUE Season 1 Championship",
        "compe_type": "MATCHING",
        "match_type": "PES_LEAGUE_MATCH_1VS1",
        "duration_sec": 14 * 86400,
        "entry_user_max": 1000,
        "banner_file_name": "pesLeagueMainBannerDL",
        "compe_license": "NO_LICENSE",
        "match_time": 10,
        "condition": "NORMAL",
        "ranking_match_num": 10,
        "trade_num": 3,
        "is_equalization": "YES",
        "overview_info": (
            "PES LEAGUE Season 1 Championship (1v1).\n"
            "Compete across 10 consecutive matches to climb the seasonal leaderboard."
        ),
        "need_match_num": 10,
        "need_point": 18,
    },
)


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def _build_default_pesleague_banner_png(width: int = 512, height: int = 128) -> bytes:
    """Generate a lightweight valid RGB PNG banner for PES LEAGUE UtilDlImg."""
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    rows = bytearray()
    for y in range(height):
        rows.append(0)
        if y < 6 or y >= height - 6:
            r, g, b = (0, 210, 235) if y < 6 else (240, 195, 45)
            rows.extend(bytes((r, g, b)) * width)
            continue
        t = y / max(1, height - 1)
        r, g, b = int(10 + 18 * t), int(26 + 44 * t), int(68 + 72 * t)
        rows.extend(bytes((r, g, b)) * width)
    idat = zlib.compress(bytes(rows), level=9)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )


class PesLeagueStoreMixin:
    """SQLite state, catalog, entries, and default banner support for PES LEAGUE.

    Expects on `self`:
      - `self._conn`: sqlite3.Connection
    """

    _conn: sqlite3.Connection

    def _init_pesleague_schema(self) -> None:
        with self._conn:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS pesleague_profiles (
                    pid INTEGER PRIMARY KEY,
                    division TEXT NOT NULL DEFAULT 'NONE',
                    new_result TEXT NOT NULL DEFAULT 'NO',
                    updated_at INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS pesleague_competitions (
                    compe_id INTEGER NOT NULL,
                    round_id INTEGER NOT NULL DEFAULT 1,
                    mode TEXT NOT NULL DEFAULT 'PESLEAGUE',
                    compe_name TEXT NOT NULL,
                    compe_type TEXT NOT NULL DEFAULT 'MATCHING',
                    match_type TEXT NOT NULL DEFAULT 'PES_LEAGUE_MATCH_1VS1',
                    duration_sec INTEGER NOT NULL DEFAULT 604800,
                    entry_user_max INTEGER NOT NULL DEFAULT 1000,
                    banner_file_name TEXT NOT NULL DEFAULT 'pesLeagueMainBannerDL',
                    compe_license TEXT NOT NULL DEFAULT 'NO_LICENSE',
                    match_time INTEGER NOT NULL DEFAULT 10,
                    condition TEXT NOT NULL DEFAULT 'NORMAL',
                    ranking_match_num INTEGER NOT NULL DEFAULT 5,
                    trade_num INTEGER NOT NULL DEFAULT 3,
                    is_equalization TEXT NOT NULL DEFAULT 'YES',
                    overview_info TEXT NOT NULL DEFAULT '',
                    need_match_num INTEGER NOT NULL DEFAULT 5,
                    need_point INTEGER NOT NULL DEFAULT 10,
                    is_end TEXT NOT NULL DEFAULT 'NO',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    PRIMARY KEY (compe_id, round_id)
                );

                CREATE TABLE IF NOT EXISTS pesleague_entries (
                    compe_id INTEGER NOT NULL,
                    round_id INTEGER NOT NULL DEFAULT 1,
                    pid INTEGER NOT NULL,
                    team_id INTEGER NOT NULL DEFAULT 0,
                    points INTEGER NOT NULL DEFAULT 0,
                    match_num INTEGER NOT NULL DEFAULT 0,
                    win_num INTEGER NOT NULL DEFAULT 0,
                    draw_num INTEGER NOT NULL DEFAULT 0,
                    lose_num INTEGER NOT NULL DEFAULT 0,
                    goals_for INTEGER NOT NULL DEFAULT 0,
                    goals_against INTEGER NOT NULL DEFAULT 0,
                    joined_at INTEGER NOT NULL DEFAULT 0,
                    updated_at INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (compe_id, round_id, pid)
                );
                """
            )
            self._seed_pesleague_competitions()

    def _seed_pesleague_competitions(self) -> None:
        count = int(
            self._conn.execute("SELECT COUNT(*) FROM pesleague_competitions").fetchone()[0]
        )
        if count > 0:
            return
        for tpl in DEFAULT_PESLEAGUE_COMPETITIONS:
            self._conn.execute(
                """
                INSERT INTO pesleague_competitions (
                    compe_id, round_id, mode, compe_name, compe_type, match_type,
                    duration_sec, entry_user_max, banner_file_name, compe_license,
                    match_time, condition, ranking_match_num, trade_num,
                    is_equalization, overview_info, need_match_num, need_point
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tpl["compe_id"],
                    tpl["round_id"],
                    tpl["mode"],
                    tpl["compe_name"],
                    tpl["compe_type"],
                    tpl["match_type"],
                    tpl["duration_sec"],
                    tpl["entry_user_max"],
                    tpl["banner_file_name"],
                    tpl["compe_license"],
                    tpl["match_time"],
                    tpl["condition"],
                    tpl["ranking_match_num"],
                    tpl["trade_num"],
                    tpl["is_equalization"],
                    tpl["overview_info"],
                    tpl["need_match_num"],
                    tpl["need_point"],
                ),
            )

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
            """
            SELECT * FROM pesleague_entries
            WHERE compe_id = ? AND round_id = ? AND pid = ?
            """,
            (int(compe_id), int(round_id), int(pid)),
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

    def get_pesleague_default_banner(self, filename: str) -> bytes | None:
        global _CACHED_BANNER_PNG
        clean = (filename or "").strip()
        if clean not in _DEFAULT_BANNER_NAMES:
            return None
        if _CACHED_BANNER_PNG is None:
            _CACHED_BANNER_PNG = _build_default_pesleague_banner_png()
        return _CACHED_BANNER_PNG
