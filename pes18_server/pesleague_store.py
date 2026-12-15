"""SQLite persistence and default banner assets for PES LEAGUE mode."""

from __future__ import annotations

import sqlite3
import struct
import zlib

_DEFAULT_BANNER_NAMES = frozenset(
    {
        "pesLeagueMainBannerDL",
        "pesLeagueMyCulbMainBannerDL",
    }
)
_CACHED_BANNER_PNG: bytes | None = None


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def _build_default_pesleague_banner_png(width: int = 512, height: int = 128) -> bytes:
    """Generate a lightweight valid RGB PNG banner for PES LEAGUE UtilDlImg."""
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    rows = bytearray()
    for y in range(height):
        rows.append(0)  # Filter type 0 (None)
        if y < 6 or y >= height - 6:
            # Cyan/gold accent border
            r, g, b = (0, 210, 235) if y < 6 else (240, 195, 45)
            rows.extend(bytes((r, g, b)) * width)
            continue
        # Deep navy-to-blue vertical gradient
        t = y / max(1, height - 1)
        r = int(10 + 18 * t)
        g = int(26 + 44 * t)
        b = int(68 + 72 * t)
        rows.extend(bytes((r, g, b)) * width)
    idat = zlib.compress(bytes(rows), level=9)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )


class PesLeagueStoreMixin:
    """SQLite state and default UtilDlImg banner support for PES LEAGUE.

    Expects on `self`:
      - `self._conn`: sqlite3.Connection
    """

    _conn: sqlite3.Connection

    def _init_pesleague_schema(self) -> None:
        with self._conn:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS pesleague_profiles (
                    pid INTEGER PRIMARY KEY,
                    division TEXT NOT NULL DEFAULT 'NONE',
                    new_result TEXT NOT NULL DEFAULT 'NO',
                    updated_at INTEGER NOT NULL DEFAULT 0
                )
                """
            )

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

    def get_pesleague_default_banner(self, filename: str) -> bytes | None:
        global _CACHED_BANNER_PNG
        clean = (filename or "").strip()
        if clean not in _DEFAULT_BANNER_NAMES:
            return None
        if _CACHED_BANNER_PNG is None:
            _CACHED_BANNER_PNG = _build_default_pesleague_banner_png()
        return _CACHED_BANNER_PNG
