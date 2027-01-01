"""Persistent DMM notifications and per-player receipts."""

import json
import sqlite3
import time
from pathlib import Path

from ..dmm import EditorError

_STATIC = Path(__file__).resolve().parents[1] / "static"


class DmmStoreMixin:
    _conn: sqlite3.Connection

    def _init_dmm_schema(self) -> None:
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS dmm_notification (
                slot INTEGER PRIMARY KEY CHECK (slot=1),
                id INTEGER NOT NULL,
                date INTEGER NOT NULL,
                revision INTEGER NOT NULL DEFAULT 1,
                title TEXT NOT NULL,
                panel_body TEXT NOT NULL,
                body TEXT NOT NULL,
                active INTEGER NOT NULL,
                top BLOB NOT NULL,
                body_image BLOB NOT NULL
            );
            CREATE TABLE IF NOT EXISTS dmm_reads (
                pid INTEGER NOT NULL,
                notification_id INTEGER NOT NULL,
                read_at INTEGER NOT NULL DEFAULT (strftime('%s','now')),
                PRIMARY KEY (pid, notification_id)
            );
        """)

        if self.get_dmm() is None:
            defaults = json.loads((_STATIC / "dmm-default.json").read_text(encoding="utf-8"))
            with self._conn:
                self._conn.execute("""
                    INSERT OR IGNORE INTO dmm_notification
                    (slot,id,date,title,panel_body,body,active,top,body_image)
                    VALUES (1,18001,?,?,?,?,?,?,?)
                """, (int(time.time()), defaults["title"], defaults["panel_body"], defaults["body"],
                      defaults["active"], (_STATIC / "dmm-top.png").read_bytes(),
                      (_STATIC / "dmm-body.png").read_bytes()))

    def get_dmm(self, *, images: bool = False) -> dict | None:
        fields = "*" if images else "id,date,revision,title,panel_body,body,active"
        row = self._conn.execute(f"SELECT {fields} FROM dmm_notification WHERE slot=1").fetchone()
        return dict(row) if row else None

    def save_dmm(self, revision: int, values: dict) -> int:
        """Replace one edition atomically. Toggling visibility preserves receipts."""
        old = self.get_dmm(images=True)
        updated = {**old, **values}
        changed = any(old[k] != updated[k] for k in ("title", "panel_body", "body", "top", "body_image"))
        if changed:
            updated["id"] += 1
            updated["date"] = int(time.time())
        with self._conn:
            cursor = self._conn.execute("""
                UPDATE dmm_notification SET id=:id, date=:date, revision=revision+1,
                title=:title, panel_body=:panel_body, body=:body, active=:active,
                top=:top, body_image=:body_image WHERE slot=1 AND revision=:expected
            """, {**updated, "expected": revision})
            if not cursor.rowcount:
                raise EditorError("stale", "Konten sudah berubah. Muat ulang halaman sebelum menyimpan.")
        return updated["id"]

    def has_read_dmm(self, pid: int, notification_id: int) -> bool:
        return self._conn.execute(
            "SELECT 1 FROM dmm_reads WHERE pid=? AND notification_id=?", (pid, notification_id)
        ).fetchone() is not None

    def mark_dmm_read(self, pid: int, notification_id: int) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT OR IGNORE INTO dmm_reads(pid,notification_id) VALUES (?,?)", (pid, notification_id)
            )
