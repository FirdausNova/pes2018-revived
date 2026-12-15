"""SQLite store for custom Online Information announcements and EULA/Privacy Policy texts."""

from __future__ import annotations

import sqlite3
import time
from typing import Any

# Verified in PES2018.exe sub_1418C7CF0 (0x142FE3198, init 0x1402B49B4..0x1402B4A3E).
# NO_BANNER_INFO is standard text news; BANNER_INFO requires a TOPINFO PNG asset.
VALID_ANNOUNCE_TYPES = ("NO_BANNER_INFO", "COMPE_INFO", "PERSONAL_INFO")
VALID_EULA_TYPES = ("pes", "myclub", "pes_league", "store", "konamiid")
MAX_EULA_BYTES = 120 * 1024  # ProcessOnlineInformationGetEura buffer is 0x20000 (128 KB)

_INFO_SCHEMA_DDL = """
CREATE TABLE IF NOT EXISTS online_announcements (
    announce_id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    body_text TEXT NOT NULL,
    footer_text TEXT NOT NULL DEFAULT '',
    announce_type TEXT NOT NULL DEFAULT 'NO_BANNER_INFO',
    link_url TEXT NOT NULL DEFAULT '',
    published_at INTEGER NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS eula_documents (
    doc_type TEXT PRIMARY KEY,
    content TEXT NOT NULL,
    updated_at INTEGER NOT NULL
);
"""


def default_eula_text(doc_type: str, public_host: str = "127.0.0.1") -> str:
    kind = str(doc_type or "pes").strip().lower()
    title_map = {
        "myclub": "myClub Terms of Use",
        "pes_league": "PES LEAGUE Regulations & User Agreement",
        "store": "Store Terms",
        "konamiid": "Account & Privacy Notice",
    }
    heading = title_map.get(kind, "PES 2018 Revived — User Agreement & Privacy Policy")
    return (
        f"{heading}\n"
        "==================================================\n\n"
        "PES 2018 Revived is a community-hosted private server emulator for\n"
        "Pro Evolution Soccer 2018 (PC x64, Patch 1.05.00 / Data Pack 4.00).\n"
        "It is not affiliated with or endorsed by Konami Digital Entertainment.\n\n"
        "1. Local Data & Privacy\n"
        "- Only your in-game player profile, match records, division/competition\n"
        "  standings, saved game plans, and custom avatar are stored locally in\n"
        "  the host server's SQLite database (pes18_revived.db).\n"
        "- No personal telemetry is sent to external third-party servers.\n\n"
        "2. Fair Play\n"
        "- Respect opponents during P2P and tournament matches.\n"
        "- Do not intentionally disconnect or tamper with match results.\n\n"
        f"Player Portal: http://{public_host}/\n"
    )


def _normalize_announcement_form(data: dict[str, Any]) -> tuple[bool, dict[str, Any] | str]:
    title = str(data.get("title") or "").strip()[:120]
    body_text = str(data.get("body_text") or "").replace("\r\n", "\n").strip()[:4000]
    footer_text = str(data.get("footer_text") or "").replace("\r\n", "\n").strip()[:500]
    link_url = str(data.get("link_url") or "").strip()[:256]
    ann_type = str(data.get("announce_type") or "NO_BANNER_INFO").strip().upper()
    if ann_type not in VALID_ANNOUNCE_TYPES:
        ann_type = "NO_BANNER_INFO"
    if not title:
        return False, "Title is required."
    if not body_text:
        return False, "Body text is required."
    enabled_raw = str(data.get("enabled", "1")).strip().lower()
    enabled = 0 if enabled_raw in ("0", "false", "no", "off", "") else 1
    return True, {
        "title": title,
        "body_text": body_text,
        "footer_text": footer_text,
        "announce_type": ann_type,
        "link_url": link_url,
        "enabled": enabled,
    }


class InfoStoreMixin:
    """SQLite persistence mixin for Online Information news and Privacy Policy / EULA text.

    Expects on `self` (provided by Database):
      - `self._conn`: sqlite3.Connection
    """

    _conn: sqlite3.Connection

    def _init_info_schema(self) -> None:
        self._conn.cursor().executescript(_INFO_SCHEMA_DDL)
        row = self._conn.execute("SELECT COUNT(*) AS cnt FROM online_announcements").fetchone()
        if row and int(row["cnt"]) == 0:
            self._conn.execute(
                """
                INSERT INTO online_announcements
                    (title, body_text, footer_text, announce_type, link_url, published_at, enabled)
                VALUES (?, ?, ?, 'NO_BANNER_INFO', '', ?, 1)
                """,
                (
                    "Welcome to PES 2018 Revived Private Server",
                    (
                        "Welcome to PES 2018 Revived Private Server!\n\n"
                        "Friendly Match, Quick Match, Online Divisions, Online Competition "
                        "(Qualifier & Playoff), PES LEAGUE, and LiveUpdate are active.\n\n"
                        "Edit this announcement or add new news from /admin."
                    ),
                    "Target: PES 2018 PC (Patch 1.05.00 / Data Pack 4.00).",
                    int(time.time()),
                ),
            )
        self._conn.commit()

    def list_announcements(self, enabled_only: bool = False) -> list[dict[str, Any]]:
        where = "WHERE enabled = 1" if enabled_only else ""
        rows = self._conn.execute(
            f"""
            SELECT announce_id, title, body_text, footer_text, announce_type,
                   link_url, published_at, enabled
            FROM online_announcements
            {where}
            ORDER BY announce_id DESC
            """
        ).fetchall()
        return [dict(r) for r in rows]

    def get_announcement(self, announce_id: int) -> dict[str, Any] | None:
        row = self._conn.execute(
            """
            SELECT announce_id, title, body_text, footer_text, announce_type,
                   link_url, published_at, enabled
            FROM online_announcements
            WHERE announce_id = ?
            """,
            (int(announce_id),),
        ).fetchone()
        return dict(row) if row is not None else None

    def create_announcement(self, data: dict[str, Any]) -> tuple[bool, int | str]:
        ok, norm = _normalize_announcement_form(data)
        if not ok:
            return False, str(norm)
        assert isinstance(norm, dict)
        cur = self._conn.execute(
            """
            INSERT INTO online_announcements
                (title, body_text, footer_text, announce_type, link_url, published_at, enabled)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                norm["title"],
                norm["body_text"],
                norm["footer_text"],
                norm["announce_type"],
                norm["link_url"],
                int(time.time()),
                norm["enabled"],
            ),
        )
        self._conn.commit()
        return True, int(cur.lastrowid or 0)

    def update_announcement(self, announce_id: int, data: dict[str, Any]) -> tuple[bool, str]:
        if self.get_announcement(announce_id) is None:
            return False, "Announcement not found."
        ok, norm = _normalize_announcement_form(data)
        if not ok:
            return False, str(norm)
        assert isinstance(norm, dict)
        self._conn.execute(
            """
            UPDATE online_announcements
            SET title = ?, body_text = ?, footer_text = ?, announce_type = ?,
                link_url = ?, enabled = ?, published_at = ?
            WHERE announce_id = ?
            """,
            (
                norm["title"],
                norm["body_text"],
                norm["footer_text"],
                norm["announce_type"],
                norm["link_url"],
                norm["enabled"],
                int(time.time()),
                int(announce_id),
            ),
        )
        self._conn.commit()
        return True, f"Updated announcement #{announce_id}"

    def delete_announcement(self, announce_id: int) -> bool:
        cur = self._conn.execute(
            "DELETE FROM online_announcements WHERE announce_id = ?",
            (int(announce_id),),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def get_eula_document(self, doc_type: str = "pes") -> str | None:
        key = str(doc_type or "pes").strip().lower()
        row = self._conn.execute(
            "SELECT content FROM eula_documents WHERE doc_type = ?",
            (key,),
        ).fetchone()
        return str(row["content"]) if row is not None else None

    def set_eula_document(self, doc_type: str, content: str) -> tuple[bool, str]:
        key = str(doc_type or "pes").strip().lower()
        if key not in VALID_EULA_TYPES:
            return False, f"Unsupported document type: {key}"
        cleaned = str(content or "").replace("\r\n", "\n").strip()
        if not cleaned:
            self._conn.execute("DELETE FROM eula_documents WHERE doc_type = ?", (key,))
            self._conn.commit()
            return True, f"Reset {key.upper()} Privacy Policy / EULA to default."
        raw_len = len(cleaned.encode("utf-8"))
        if raw_len > MAX_EULA_BYTES:
            return False, f"Text too large ({raw_len} bytes, max {MAX_EULA_BYTES} bytes)."
        self._conn.execute(
            """
            INSERT INTO eula_documents (doc_type, content, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(doc_type) DO UPDATE SET content = excluded.content, updated_at = excluded.updated_at
            """,
            (key, cleaned + "\n", int(time.time())),
        )
        self._conn.commit()
        return True, f"Saved custom {key.upper()} Privacy Policy / EULA ({raw_len} bytes)."
