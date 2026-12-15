"""SQLite schema, seeded catalog, and default PNG banners for PES LEAGUE."""

from __future__ import annotations

import sqlite3
import struct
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
        "reward_info": (
            "1st Place: 30,000 GP\n"
            "2nd - 3rd Place: 15,000 GP\n"
            "4th - 10th Place: 5,000 GP\n"
            "Participation Bonus: 2,000 GP"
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
        "reward_info": (
            "1st Place: 50,000 GP\n"
            "2nd - 3rd Place: 25,000 GP\n"
            "4th - 10th Place: 10,000 GP\n"
            "Participation Bonus: 3,000 GP"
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


class PesLeagueSchemaMixin:
    """Initializes PES LEAGUE SQLite tables, default events, and fallback PNGs.

    Expects on `self`:
      - `self._conn`: sqlite3.Connection
      - `self._ensure_columns(table, columns)` (from Database)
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
                    reward_info TEXT NOT NULL DEFAULT '',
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
                    continuous_win INTEGER NOT NULL DEFAULT 0,
                    joined_at INTEGER NOT NULL DEFAULT 0,
                    updated_at INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (compe_id, round_id, pid)
                );
                """
            )
            self._ensure_columns(
                "pesleague_competitions",
                {"reward_info": "TEXT NOT NULL DEFAULT ''"},
            )
            self._ensure_columns(
                "pesleague_entries",
                {"continuous_win": "INTEGER NOT NULL DEFAULT 0"},
            )
            self._seed_pesleague_competitions()

    def _seed_pesleague_competitions(self) -> None:
        count = int(
            self._conn.execute("SELECT COUNT(*) FROM pesleague_competitions").fetchone()[0]
        )
        if count > 0:
            for tpl in DEFAULT_PESLEAGUE_COMPETITIONS:
                self._conn.execute(
                    """
                    UPDATE pesleague_competitions
                    SET reward_info = ?
                    WHERE compe_id = ? AND round_id = ? AND reward_info = ''
                    """,
                    (tpl["reward_info"], tpl["compe_id"], tpl["round_id"]),
                )
            return
        for tpl in DEFAULT_PESLEAGUE_COMPETITIONS:
            self._conn.execute(
                """
                INSERT INTO pesleague_competitions (
                    compe_id, round_id, mode, compe_name, compe_type, match_type,
                    duration_sec, entry_user_max, banner_file_name, compe_license,
                    match_time, condition, ranking_match_num, trade_num,
                    is_equalization, overview_info, reward_info, need_match_num, need_point
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                    tpl["reward_info"],
                    tpl["need_match_num"],
                    tpl["need_point"],
                ),
            )

    def get_pesleague_default_banner(self, filename: str) -> bytes | None:
        global _CACHED_BANNER_PNG
        clean = (filename or "").strip()
        if clean not in _DEFAULT_BANNER_NAMES:
            return None
        if _CACHED_BANNER_PNG is None:
            _CACHED_BANNER_PNG = _build_default_pesleague_banner_png()
        return _CACHED_BANNER_PNG
