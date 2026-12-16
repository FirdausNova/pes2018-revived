"""Server-authoritative Scout Auction House persistence for PES 2018 myClub Phase 3."""

from __future__ import annotations

import sqlite3
import time
from typing import Any

from .recruit_pool import AUCTION_SCOUT_TEMPLATES

AUCTION_DURATION_SEC = 7200  # 2 hours First Round
AUCTION_FINAL_ROUND_SEC = 300  # 5 minutes Final Round


class MyClubAuctionsMixin:
    """Rolling Scout Auctions, atomic GP escrow/outbid refunds, watch/wish lists & rankings."""

    _conn: sqlite3.Connection

    def _settle_and_refill_auctions(self, now: int | None = None) -> None:
        """Settle expired auctions (award Scout to winner, log refunds) & keep active listings full."""
        now = int(now if now is not None else time.time())
        with self._conn:
            expired = self._conn.execute(
                "SELECT * FROM myclub_auctions WHERE status = 'OPEN' AND finalround_end_time <= ?",
                (now,),
            ).fetchall()
            for r in expired:
                prod_id = int(r["product_id"])
                win_pid = int(r["highest_bidder_pid"])
                self._conn.execute(
                    "UPDATE myclub_auctions SET status = 'FINISHED', updated_at = ? WHERE product_id = ?",
                    (now, prod_id),
                )
                if win_pid > 0:
                    sell_gp = max(100, int(r["grade"]) * 100)
                    self._conn.execute(
                        """
                        INSERT INTO myclub_owned_agents
                            (pid, agent_id, agent_type, skill, grade, team_id, nation_id,
                             count, target_level, name, sell_gp, bgm_id)
                        VALUES (?, ?, 'SCOUT', ?, ?, ?, ?, 1, 1, '', ?, 0)
                        ON CONFLICT(pid, agent_id, agent_type, skill, grade, team_id, nation_id)
                        DO UPDATE SET count = count + 1
                        """,
                        (win_pid, int(r["scout_id"]), str(r["skill"]), int(r["grade"]), int(r["team_id"]), int(r["nation_id"]), sell_gp),
                    )
            active_cnt = int(
                self._conn.execute("SELECT COUNT(*) AS c FROM myclub_auctions WHERE status = 'OPEN'").fetchone()["c"]
            )
            if active_cnt < len(AUCTION_SCOUT_TEMPLATES):
                existing_skills = {
                    (str(r["skill"]), int(r["grade"]), int(r["team_id"]), int(r["nation_id"]))
                    for r in self._conn.execute(
                        "SELECT skill, grade, team_id, nation_id FROM myclub_auctions WHERE status = 'OPEN'"
                    ).fetchall()
                }
                for idx, (skill, grade, tid, nid, start_price) in enumerate(AUCTION_SCOUT_TEMPLATES):
                    if (skill, grade, tid, nid) in existing_skills:
                        continue
                    end_ts = now + AUCTION_DURATION_SEC + idx * 600
                    final_ts = end_ts + AUCTION_FINAL_ROUND_SEC
                    self._conn.execute(
                        """
                        INSERT INTO myclub_auctions
                            (scout_id, skill, grade, team_id, nation_id, price_start, price_now,
                             second_price, third_price, bid_num, highest_bidder_pid,
                             start_time, end_time, finalround_end_time, status, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, 0, 0, 0, 0, ?, ?, ?, 'OPEN', ?)
                        """,
                        (6000 + idx + 1, skill, grade, tid, nid, start_price, start_price, now, end_ts, final_ts, now),
                    )

    def _compute_auction_view(self, pid: int, row: sqlite3.Row, now: int) -> dict[str, Any]:
        prod_id = int(row["product_id"])
        bid_row = self._conn.execute(
            "SELECT bid_gp, reservation_gp FROM myclub_auction_bids WHERE product_id = ? AND pid = ?",
            (prod_id, pid),
        ).fetchone()
        watch_row = self._conn.execute(
            "SELECT 1 FROM myclub_auction_watch WHERE pid = ? AND product_id = ?",
            (pid, prod_id),
        ).fetchone()
        my_price = int(bid_row["bid_gp"]) if bid_row else 0
        res_price = int(bid_row["reservation_gp"]) if bid_row else 0
        is_bid = my_price > 0 or res_price > 0
        is_highest = int(row["highest_bidder_pid"]) == pid and pid > 0
        end_ts = int(row["end_time"])
        final_ts = int(row["finalround_end_time"])
        in_final = now >= end_ts and row["status"] == "OPEN"
        if row["status"] != "OPEN" or now >= final_ts:
            state = "AUCTION_USER_STATE_HIGHEST_BIDER" if is_highest else ("AUCTION_USER_STATE_REJECTED" if is_bid else "AUCTION_USER_STATE_NONE")
        elif in_final:
            state = "AUCTION_USER_STATE_FINAL_ROUND" if is_bid else "AUCTION_USER_STATE_NOT_BE_FINAL_ROUND_BID"
        elif is_highest:
            state = "AUCTION_USER_STATE_HIGHEST_BIDER"
        elif is_bid:
            state = "AUCTION_USER_STATE_BID_PARTICIPATION"
        else:
            state = "AUCTION_USER_STATE_NONE"
        return {
            "product_id": prod_id,
            "scout_id": int(row["scout_id"]),
            "grade": int(row["grade"]),
            "agent_skill": str(row["skill"]),
            "agent_skill_team": int(row["team_id"]),
            "agent_skill_nation": int(row["nation_id"]),
            "price_now": int(row["price_now"]),
            "price_start": int(row["price_start"]),
            "bid_num": int(row["bid_num"]),
            "time_limit": max(0, end_ts - now) if not in_final else max(0, final_ts - now),
            "auction_start_time": int(row["start_time"]),
            "auction_end_time": end_ts,
            "finalround_end_time": final_ts,
            "update_time": int(row["updated_at"]),
            "auction_state": state,
            "is_bid": is_bid,
            "is_highest_bidder": is_highest,
            "is_bid_user_max": False,
            "is_register_watchlist": watch_row is not None,
            "is_reservation": res_price > 0,
            "is_finished": row["status"] != "OPEN" or now >= final_ts,
            "successful_bid_pid": int(row["highest_bidder_pid"]) if row["status"] != "OPEN" else 0,
            "second_price": int(row["second_price"]),
            "third_price": int(row["third_price"]),
            "my_price": my_price,
            "reservation_price": res_price,
        }

    def search_myclub_auctions(
        self, pid: int, filters: dict[str, Any] | None = None, start_index: int = 0, limit: int = 20
    ) -> tuple[list[dict[str, Any]], int]:
        pid = int(pid)
        now = int(time.time())
        self._settle_and_refill_auctions(now)
        f = filters or {}
        rows = self._conn.execute(
            "SELECT * FROM myclub_auctions WHERE status = 'OPEN' ORDER BY end_time ASC, product_id ASC"
        ).fetchall()
        matched: list[dict[str, Any]] = []
        grades = {int(g) for g in (f.get("grade_list") or []) if int(g) > 0}
        use_rarity = str(f.get("is_settings_rarity") or "NO").upper() == "YES" and bool(grades)
        use_price = str(f.get("is_settings_price") or "NO").upper() == "YES"
        p_min, p_max = int(f.get("price_min") or 0), int(f.get("price_max") or 0)
        use_skill = str(f.get("is_settings_agent_skill") or "NO").upper() == "YES"
        skills = [str(s) for s in (f.get("agent_skill_list") or []) if str(s)]
        f_team = int(f.get("agent_skill_team") or 0)
        f_nation = int(f.get("agent_skill_nation") or 0)
        for r in rows:
            if use_rarity and int(r["grade"]) not in grades:
                continue
            if use_price and (int(r["price_now"]) < p_min or (p_max > 0 and int(r["price_now"]) > p_max)):
                continue
            if use_skill and skills and str(r["skill"]) not in skills:
                continue
            if use_skill and f_team > 0 and int(r["team_id"]) != f_team:
                continue
            if use_skill and f_nation > 0 and int(r["nation_id"]) != f_nation:
                continue
            matched.append(self._compute_auction_view(pid, r, now))
        total = len(matched)
        idx = max(0, int(start_index))
        return matched[idx : idx + limit], total

    def get_myclub_auction_detail(self, pid: int, product_id: int) -> dict[str, Any] | None:
        now = int(time.time())
        self._settle_and_refill_auctions(now)
        row = self._conn.execute("SELECT * FROM myclub_auctions WHERE product_id = ?", (int(product_id),)).fetchone()
        return self._compute_auction_view(int(pid), row, now) if row else None

    def tender_myclub_auction(self, pid: int, product_id: int, tender_gp: int) -> tuple[bool, dict[str, Any]]:
        """Atomically place a GP bid, refunding any outbid previous bidder's escrow."""
        pid, prod_id, bid = int(pid), int(product_id), int(tender_gp)
        prof = self.ensure_myclub_profile(pid)
        now = int(time.time())
        self._settle_and_refill_auctions(now)
        with self._conn:
            row = self._conn.execute("SELECT * FROM myclub_auctions WHERE product_id = ?", (prod_id,)).fetchone()
            if row is None or row["status"] != "OPEN":
                return False, {"gp": int(prof["gp"])}
            prev_bid_row = self._conn.execute(
                "SELECT bid_gp FROM myclub_auction_bids WHERE product_id = ? AND pid = ?",
                (prod_id, pid),
            ).fetchone()
            prev_my = int(prev_bid_row["bid_gp"]) if prev_bid_row else 0
            min_required = int(row["price_now"]) + (1000 if int(row["bid_num"]) > 0 else 0)
            if bid < min_required or bid <= prev_my:
                return False, {"gp": int(prof["gp"]), "detail": self._compute_auction_view(pid, row, now)}
            delta = bid - prev_my
            cur_gp = int(self._conn.execute("SELECT gp FROM myclub_profiles WHERE pid = ?", (pid,)).fetchone()["gp"])
            if cur_gp < delta:
                return False, {"gp": cur_gp, "detail": self._compute_auction_view(pid, row, now)}
            new_gp = cur_gp - delta
            self._conn.execute("UPDATE myclub_profiles SET gp = ?, updated_at = ? WHERE pid = ?", (new_gp, now, pid))
            self._conn.execute("UPDATE players SET gp = ? WHERE pid = ?", (new_gp, pid))
            self._conn.execute(
                "INSERT INTO myclub_economy_ledger (pid, delta_gp, delta_coins, reason, created_at) VALUES (?, ?, 0, ?, ?)",
                (pid, -delta, f"auction_bid:{prod_id}", now),
            )
            prev_high_pid = int(row["highest_bidder_pid"])
            prev_high_price = int(row["price_now"]) if int(row["bid_num"]) > 0 else 0
            if prev_high_pid > 0 and prev_high_pid != pid and prev_high_price > 0:
                self._conn.execute("UPDATE myclub_profiles SET gp = gp + ?, updated_at = ? WHERE pid = ?", (prev_high_price, now, prev_high_pid))
                self._conn.execute("UPDATE players SET gp = gp + ? WHERE pid = ?", (prev_high_price, prev_high_pid))
                self._conn.execute(
                    "INSERT INTO myclub_auction_refunds (pid, product_id, amount_gp, claimed, created_at) VALUES (?, ?, ?, 0, ?)",
                    (prev_high_pid, prod_id, prev_high_price, now),
                )
            self._conn.execute(
                """
                INSERT INTO myclub_auction_bids (product_id, pid, bid_gp, reservation_gp, updated_at)
                VALUES (?, ?, ?, 0, ?)
                ON CONFLICT(product_id, pid) DO UPDATE SET bid_gp = excluded.bid_gp, updated_at = excluded.updated_at
                """,
                (prod_id, pid, bid, now),
            )
            self._conn.execute(
                """
                UPDATE myclub_auctions
                SET third_price = CASE WHEN bid_num > 0 THEN second_price ELSE third_price END,
                    second_price = CASE WHEN bid_num > 0 THEN price_now ELSE second_price END,
                    price_now = ?, bid_num = bid_num + 1, highest_bidder_pid = ?, updated_at = ?
                WHERE product_id = ?
                """,
                (bid, pid, now, prod_id),
            )
            updated = self._conn.execute("SELECT * FROM myclub_auctions WHERE product_id = ?", (prod_id,)).fetchone()
            detail = self._compute_auction_view(pid, updated, now)
        return True, {"gp": new_gp, "detail": detail}

    def reserve_myclub_auction_finalround(self, pid: int, product_id: int, tender_gp: int) -> tuple[bool, dict[str, Any]]:
        pid, prod_id, res_gp = int(pid), int(product_id), int(tender_gp)
        prof = self.ensure_myclub_profile(pid)
        now = int(time.time())
        with self._conn:
            row = self._conn.execute("SELECT * FROM myclub_auctions WHERE product_id = ?", (prod_id,)).fetchone()
            if row is None or row["status"] != "OPEN":
                return False, {"gp": int(prof["gp"])}
            prev = self._conn.execute(
                "SELECT bid_gp, reservation_gp FROM myclub_auction_bids WHERE product_id = ? AND pid = ?",
                (prod_id, pid),
            ).fetchone()
            old_res = int(prev["reservation_gp"]) if prev else 0
            delta = res_gp - old_res
            cur_gp = int(self._conn.execute("SELECT gp FROM myclub_profiles WHERE pid = ?", (pid,)).fetchone()["gp"])
            if res_gp <= 0 or cur_gp < delta:
                return False, {"gp": cur_gp, "detail": self._compute_auction_view(pid, row, now)}
            new_gp = cur_gp - delta
            self._conn.execute("UPDATE myclub_profiles SET gp = ?, updated_at = ? WHERE pid = ?", (new_gp, now, pid))
            self._conn.execute("UPDATE players SET gp = ? WHERE pid = ?", (new_gp, pid))
            self._conn.execute(
                """
                INSERT INTO myclub_auction_bids (product_id, pid, bid_gp, reservation_gp, updated_at)
                VALUES (?, ?, 0, ?, ?)
                ON CONFLICT(product_id, pid) DO UPDATE SET reservation_gp = excluded.reservation_gp, updated_at = excluded.updated_at
                """,
                (prod_id, pid, res_gp, now),
            )
            detail = self._compute_auction_view(pid, row, now)
        return True, {"gp": new_gp, "detail": detail}

    def cancel_myclub_auction_finalround(self, pid: int, product_id: int) -> tuple[bool, dict[str, Any]]:
        pid, prod_id = int(pid), int(product_id)
        prof = self.ensure_myclub_profile(pid)
        now = int(time.time())
        with self._conn:
            row = self._conn.execute("SELECT * FROM myclub_auctions WHERE product_id = ?", (prod_id,)).fetchone()
            prev = self._conn.execute(
                "SELECT reservation_gp FROM myclub_auction_bids WHERE product_id = ? AND pid = ?",
                (prod_id, pid),
            ).fetchone()
            refund = int(prev["reservation_gp"]) if prev else 0
            cur_gp = int(self._conn.execute("SELECT gp FROM myclub_profiles WHERE pid = ?", (pid,)).fetchone()["gp"])
            new_gp = cur_gp + refund
            if refund > 0:
                self._conn.execute("UPDATE myclub_profiles SET gp = ?, updated_at = ? WHERE pid = ?", (new_gp, now, pid))
                self._conn.execute("UPDATE players SET gp = ? WHERE pid = ?", (new_gp, pid))
                self._conn.execute(
                    "UPDATE myclub_auction_bids SET reservation_gp = 0, updated_at = ? WHERE product_id = ? AND pid = ?",
                    (now, prod_id, pid),
                )
            detail = self._compute_auction_view(pid, row, now) if row else None
        return True, {"gp": new_gp, "gain_gp": refund, "detail": detail}
