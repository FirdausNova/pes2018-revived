"""SQLite and filesystem persistence mixin for Web/Launcher profile pictures (PP)."""

from __future__ import annotations

import os
import re
import secrets
import sqlite3
import time
from pathlib import Path
from typing import Any

from ..avatar_image import AVATAR_EXT_TO_MIME, SanitizedAvatar

AVATAR_FILENAME_RE = re.compile(r"^[0-9a-f]{32}\.(png|jpg|gif)$")
WEB_AVATAR_ASSET_RE = re.compile(r"^/api/web/v1/assets/avatar/([0-9a-f]{32}\.(?:png|jpg|gif))$")

_AVATAR_SCHEMA_DDL = """
CREATE TABLE IF NOT EXISTS player_profile_avatars (
    account_id INTEGER PRIMARY KEY,
    filename TEXT UNIQUE NOT NULL,
    mime_type TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    width INTEGER NOT NULL,
    height INTEGER NOT NULL,
    frame_count INTEGER NOT NULL DEFAULT 1,
    updated_at INTEGER NOT NULL
);
"""


def avatar_asset_url(filename: str) -> str:
    clean = str(filename or "").strip()
    return f"/api/web/v1/assets/avatar/{clean}" if AVATAR_FILENAME_RE.match(clean) else ""


def _unlink_if_safe(avatars_dir: Path, filename: str) -> None:
    if not AVATAR_FILENAME_RE.match(str(filename or "")):
        return
    try:
        base = avatars_dir.resolve()
        target = base / filename
        if target.is_symlink() or target.parent.resolve() != base:
            return
        if target.is_file():
            target.unlink()
    except OSError:
        pass


def read_profile_avatar_file(avatars_dir: str | Path, filename: str) -> tuple[str, bytes] | None:
    """Safely read a server-generated avatar file from outside the code directory."""
    clean = str(filename or "").strip()
    m = AVATAR_FILENAME_RE.match(clean)
    if not m:
        return None
    ext = m.group(1)
    mime = AVATAR_EXT_TO_MIME.get(ext)
    if not mime:
        return None
    try:
        base = Path(avatars_dir).resolve()
        target = base / clean
        if target.is_symlink() or target.parent.resolve() != base or not target.is_file():
            return None
        return mime, target.read_bytes()
    except OSError:
        return None


class AvatarStoreMixin:
    """Separate storage for Web/Launcher profile pictures (leaves PES in-game avatar_data untouched).

    Expects on `self`:
      - `self._conn`: sqlite3.Connection
    """

    _conn: sqlite3.Connection

    def _init_avatar_schema(self) -> None:
        self._conn.executescript(_AVATAR_SCHEMA_DDL)
        self._conn.commit()

    def get_profile_avatar_for_account(self, account_id: int) -> dict[str, Any] | None:
        row = self._conn.execute(
            """
            SELECT account_id, filename, mime_type, size_bytes, width, height, frame_count, updated_at
              FROM player_profile_avatars
             WHERE account_id = ?
            """,
            (int(account_id),),
        ).fetchone()
        if row is None:
            return None
        fname = str(row["filename"] or "")
        url = avatar_asset_url(fname)
        if not url:
            return None
        return {
            "account_id": int(row["account_id"]),
            "filename": fname,
            "url": url,
            "mime_type": str(row["mime_type"]),
            "size_bytes": int(row["size_bytes"]),
            "width": int(row["width"]),
            "height": int(row["height"]),
            "frame_count": int(row["frame_count"] or 1),
            "updated_at": int(row["updated_at"]),
        }

    def get_avatar_url_map_for_pids(self, pids: list[int] | set[int]) -> dict[int, str]:
        clean_pids = sorted({int(p) for p in pids if int(p or 0) > 0})
        if not clean_pids:
            return {}
        placeholders = ",".join("?" for _ in clean_pids)
        rows = self._conn.execute(
            f"""
            SELECT p.pid, pa.filename
              FROM players p
              JOIN player_profile_avatars pa ON pa.account_id = p.account_id
             WHERE p.pid IN ({placeholders})
            """,
            clean_pids,
        ).fetchall()
        out: dict[int, str] = {}
        for r in rows:
            url = avatar_asset_url(str(r["filename"] or ""))
            if url:
                out[int(r["pid"])] = url
        return out

    def save_profile_avatar(
        self,
        account_id: int,
        avatars_dir: str | Path,
        sanitized: SanitizedAvatar,
        *,
        now: int | None = None,
    ) -> dict[str, Any]:
        acc_id = int(account_id)
        ts = int(time.time()) if now is None else int(now)
        base = Path(avatars_dir)
        base.mkdir(parents=True, exist_ok=True)
        filename = f"{secrets.token_hex(16)}.{sanitized.ext}"
        tmp_path = base / f".tmp.{secrets.token_hex(8)}"
        dst_path = base / filename
        tmp_path.write_bytes(sanitized.data)
        os.replace(tmp_path, dst_path)

        old_filename = ""
        try:
            with self._conn:
                prev = self._conn.execute(
                    "SELECT filename FROM player_profile_avatars WHERE account_id = ?",
                    (acc_id,),
                ).fetchone()
                if prev is not None:
                    old_filename = str(prev["filename"] or "")
                self._conn.execute(
                    """
                    INSERT INTO player_profile_avatars (
                        account_id, filename, mime_type, size_bytes, width, height, frame_count, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(account_id) DO UPDATE SET
                        filename = excluded.filename,
                        mime_type = excluded.mime_type,
                        size_bytes = excluded.size_bytes,
                        width = excluded.width,
                        height = excluded.height,
                        frame_count = excluded.frame_count,
                        updated_at = excluded.updated_at
                    """,
                    (
                        acc_id,
                        filename,
                        sanitized.mime_type,
                        len(sanitized.data),
                        sanitized.width,
                        sanitized.height,
                        sanitized.frame_count,
                        ts,
                    ),
                )
        except Exception:
            _unlink_if_safe(base, filename)
            raise

        if old_filename and old_filename != filename:
            _unlink_if_safe(base, old_filename)

        return {
            "url": avatar_asset_url(filename),
            "filename": filename,
            "mime_type": sanitized.mime_type,
            "size_bytes": len(sanitized.data),
            "width": sanitized.width,
            "height": sanitized.height,
            "frame_count": sanitized.frame_count,
            "updated_at": ts,
        }

    def delete_profile_avatar(self, account_id: int, avatars_dir: str | Path) -> tuple[bool, str]:
        acc_id = int(account_id)
        old_filename = ""
        with self._conn:
            row = self._conn.execute(
                "SELECT filename FROM player_profile_avatars WHERE account_id = ?",
                (acc_id,),
            ).fetchone()
            if row is None:
                return False, f"Account #{acc_id} has no profile picture"
            old_filename = str(row["filename"] or "")
            self._conn.execute("DELETE FROM player_profile_avatars WHERE account_id = ?", (acc_id,))
        if old_filename:
            _unlink_if_safe(Path(avatars_dir), old_filename)
        return True, f"Deleted profile picture for account #{acc_id}"
