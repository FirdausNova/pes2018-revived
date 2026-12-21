"""Auction Watch List, Wish List, Reports, Price Rankings & Bid Stats for myClub Phase 3."""

from __future__ import annotations

import sqlite3
import time
from typing import Any


class MyClubAuctionListsMixin:
    """Watch/Wish lists, reports, price rankings, successful bid stats, and tender users."""

    _conn: sqlite3.Connection

    def list_myclub_auction_watch(self, pid: int) -> list[dict[str, Any]]:
        pid, now = int(pid), int(time.time())
        self._settle_and_refill_auctions(now)
        rows = self._conn.execute(
            """
            SELECT a.* FROM myclub_auctions a
            INNER JOIN myclub_auction_watch w ON w.product_id = a.product_id
            WHERE w.pid = ? ORDER BY a.end_time ASC
            """,
            (pid,),
        ).fetchall()
        return [self._compute_auction_view(pid, r, now) for r in rows]

    def add_myclub_auction_watch(self, pid: int, product_id: int) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT OR IGNORE INTO myclub_auction_watch (pid, product_id, created_at) VALUES (?, ?, ?)",
                (int(pid), int(product_id), int(time.time())),
            )

    def delete_myclub_auction_watch(self, pid: int, product_id: int = 0, delete_all: bool = False) -> None:
        with self._conn:
            if delete_all:
                self._conn.execute("DELETE FROM myclub_auction_watch WHERE pid = ?", (int(pid),))
            else:
                self._conn.execute(
                    "DELETE FROM myclub_auction_watch WHERE pid = ? AND product_id = ?",
                    (int(pid), int(product_id)),
                )

    def list_myclub_auction_wish(self, pid: int, start_index: int = 0, limit: int = 20) -> tuple[list[dict[str, Any]], int]:
        pid = int(pid)
        self._settle_and_refill_auctions()
        rows = self._conn.execute(
            "SELECT * FROM myclub_auction_wish WHERE pid = ? ORDER BY priority DESC, wishlist_id ASC",
            (pid,),
        ).fetchall()
        open_set = {
            (str(r["skill"]), int(r["grade"]), int(r["team_id"]), int(r["nation_id"]))
            for r in self._conn.execute(
                "SELECT skill, grade, team_id, nation_id FROM myclub_auctions WHERE status = 'OPEN'"
            ).fetchall()
        }
        items = [
            {
                "wishlist_id": int(r["wishlist_id"]),
                "skill": str(r["skill"]),
                "grade": int(r["grade"]),
                "team_id": int(r["team_id"]),
                "nation_id": int(r["nation_id"]),
                "is_exhibited": (str(r["skill"]), int(r["grade"]), int(r["team_id"]), int(r["nation_id"])) in open_set,
            }
            for r in rows
        ]
        idx = max(0, int(start_index))
        return items[idx : idx + limit], len(items)

    def add_myclub_auction_wish(self, pid: int, skill: str, grade: int, team_id: int = 0, nation_id: int = 0) -> int:
        with self._conn:
            cur = self._conn.execute(
                "INSERT INTO myclub_auction_wish (pid, skill, grade, team_id, nation_id, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (int(pid), str(skill), int(grade), int(team_id), int(nation_id), int(time.time())),
            )
            return int(cur.lastrowid or 0)

    def delete_myclub_auction_wish(self, pid: int, wishlist_id: int) -> None:
        with self._conn:
            self._conn.execute(
                "DELETE FROM myclub_auction_wish WHERE pid = ? AND wishlist_id = ?",
                (int(pid), int(wishlist_id)),
            )

    def set_myclub_auction_wish_top(self, pid: int, wishlist_id: int) -> None:
        pid, wid = int(pid), int(wishlist_id)
        with self._conn:
            row = self._conn.execute(
                "SELECT COALESCE(MAX(priority), 0) FROM myclub_auction_wish WHERE pid = ?", (pid,)
            ).fetchone()
            top_p = int(row[0] if row else 0) + 1
            self._conn.execute(
                "UPDATE myclub_auction_wish SET priority = ? WHERE pid = ? AND wishlist_id = ?",
                (top_p, pid, wid),
            )

    def list_myclub_auction_reports(self, pid: int) -> list[dict[str, Any]]:
        pid, now = int(pid), int(time.time())
        self._settle_and_refill_auctions(now)
        rows = self._conn.execute(
            """
            SELECT a.* FROM myclub_auctions a
            INNER JOIN myclub_auction_bids b ON b.product_id = a.product_id
            WHERE b.pid = ? ORDER BY a.updated_at DESC LIMIT 50
            """,
            (pid,),
        ).fetchall()
        return [self._compute_auction_view(pid, r, now) for r in rows]

    def list_myclub_auction_price_ranking(self, limit: int = 20) -> list[dict[str, Any]]:
        self._settle_and_refill_auctions()
        rows = self._conn.execute(
            "SELECT * FROM myclub_auctions ORDER BY price_now DESC, product_id ASC LIMIT ?",
            (int(limit),),
        ).fetchall()
        return [
            {
                "product_id": int(r["product_id"]),
                "rank": idx,
                "scout_id": int(r["scout_id"]),
                "grade": int(r["grade"]),
                "skill": str(r["skill"]),
                "team_id": int(r["team_id"]),
                "nation_id": int(r["nation_id"]),
                "price": int(r["price_now"]),
                "end_time": int(r["end_time"]),
            }
            for idx, r in enumerate(rows, start=1)
        ]

    def get_myclub_auction_successful_bid_info(
        self, skill: str, grade: int, team_id: int = 0, nation_id: int = 0
    ) -> dict[str, Any]:
        rows = self._conn.execute(
            """
            SELECT price_now, end_time FROM myclub_auctions
            WHERE skill = ? AND grade = ? AND team_id = ? AND nation_id = ?
            ORDER BY price_now DESC LIMIT 5
            """,
            (str(skill), int(grade), int(team_id), int(nation_id)),
        ).fetchall()
        prices = [int(r["price_now"]) for r in rows] or [max(1000, int(grade) * 1500)]
        best_day = int(rows[0]["end_time"]) if rows else int(time.time())
        return {
            "prices": prices,
            "best_price": max(prices),
            "best_day": best_day,
            "avg_price": int(sum(prices) / len(prices)),
        }

    def list_myclub_auction_tender_users(self, product_id: int) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            """
            SELECT b.pid, COALESCE(p.name, '') AS name
            FROM myclub_auction_bids b
            LEFT JOIN players p ON p.pid = b.pid
            WHERE b.product_id = ? AND b.bid_gp > 0
            ORDER BY b.bid_gp DESC LIMIT 20
            """,
            (int(product_id),),
        ).fetchall()
        return [{"pid": int(r["pid"]), "name": str(r["name"] or f"Player {r['pid']}")} for r in rows]
