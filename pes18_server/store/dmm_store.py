"""Persistent DMM notifications and per-player receipts."""

import sqlite3


class DmmStoreMixin:
    _conn: sqlite3.Connection

    def _init_dmm_schema(self) -> None:
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS dmm_reads (
                pid INTEGER NOT NULL,
                notification_id INTEGER NOT NULL,
                read_at INTEGER NOT NULL DEFAULT (strftime('%s','now')),
                PRIMARY KEY (pid, notification_id)
            );
        """)

    def has_read_dmm(self, pid: int, notification_id: int) -> bool:
        return self._conn.execute(
            "SELECT 1 FROM dmm_reads WHERE pid=? AND notification_id=?", (pid, notification_id)
        ).fetchone() is not None

    def mark_dmm_read(self, pid: int, notification_id: int) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT OR IGNORE INTO dmm_reads(pid,notification_id) VALUES (?,?)", (pid, notification_id)
            )
