"""SQLite store operations for Web/REST API: Custom Inbox, Custom myClub News & Club Profile Editor."""

from __future__ import annotations

import json
import sqlite3
import time
from typing import Any

from ..player_name import is_player_name_taken, validate_player_name
from .recruit_catalog import get_team_name

VALID_INBOX_TYPES = ("GP", "PES_POINT", "SPECIAL_AGENT", "TOP_AGENT", "SCOUT", "ITEM")
VALID_NEWS_KINDS = ("EVENT", "URGENT")


class MyClubWebOpsMixin:
    """Server-authoritative Web API operations for Inbox gifts, myClub News/Popups & Club switching."""

    _conn: sqlite3.Connection

    def _build_inbox_payload(self, itype: str, extra: dict[str, Any]) -> dict[str, Any]:
        if itype in ("SPECIAL_AGENT", "TOP_AGENT"):
            aid = int(extra.get("agent_id") or extra.get("entity_id") or (1001 if itype == "TOP_AGENT" else 9001))
            ag = self.get_effective_market_agent_by_id(aid) if hasattr(self, "get_effective_market_agent_by_id") else None
            default_nm = "Welcome Special Agent" if aid == 9001 else (str(ag["name"]) if ag else f"Special Agent #{aid}")
            return {
                "entity_id": aid,
                "name": str(extra.get("name") or default_nm)[:80],
                "skill": str(extra.get("skill") or (ag["skill"] if ag else ("TOP_POSITION_LARGE_FW" if itype == "TOP_AGENT" else "SPECIAL"))),
                "grade": max(1, min(5, int(extra.get("grade") or (ag["grade"] if ag else 5)))),
                "target_level": max(1, min(50, int(extra.get("target_level") or (ag["target_level"] if ag else 30)))),
                "bgm_id": int(extra.get("bgm_id") or (ag["bgm_id"] if ag else 1)),
            }
        if itype == "SCOUT":
            grade = max(1, min(5, int(extra.get("grade") or 3)))
            skill = str(extra.get("skill") or "LEAGUE_ENG").strip().upper() or "LEAGUE_ENG"
            return {
                "entity_id": int(extra.get("entity_id") or extra.get("agent_id") or 5099),
                "name": str(extra.get("name") or f"{grade}★ Scout ({skill})")[:80],
                "skill": skill, "grade": grade,
                "team_id": max(0, int(extra.get("team_id") or 0)),
                "nation_id": max(0, int(extra.get("nation_id") or 0)),
                "target_level": 1, "sell_gp": grade * 100, "bgm_id": 0,
            }
        if itype == "ITEM":
            sub = str(extra.get("item_sub_type") or "EXTEND_PLAYER").strip().upper() or "EXTEND_PLAYER"
            return {
                "item_sub_type": sub,
                "item_variation": str(extra.get("item_variation") or "NONE").strip().upper() or "NONE",
                "item_effect_arg": int(extra.get("item_effect_arg") or (5 if "ADAPT" in sub else (10 if "MANAGE" in sub else 0))),
                "name": str(extra.get("name") or sub)[:80],
            }
        return {}

    def send_myclub_inbox_gift(
        self,
        pid: int | str,
        *,
        title: str,
        item_type: str = "GP",
        amount: int = 1000,
        extra: dict[str, Any] | None = None,
    ) -> tuple[bool, list[dict[str, int]] | str]:
        """Atomically deliver a custom Inbox gift (GP, Coins, Agent, Scout, or Item) to 1 or all clubs."""
        clean_title = str(title or "").strip()[:120]
        if not clean_title:
            return False, "title is required"
        itype = str(item_type or "GP").strip().upper()
        itype = {"COINS": "PES_POINT", "COIN": "PES_POINT", "MYCLUB_COINS": "PES_POINT", "AGENT": "SPECIAL_AGENT"}.get(itype, itype)
        if itype not in VALID_INBOX_TYPES:
            return False, f"item_type must be one of {VALID_INBOX_TYPES}"
        amt = int(amount or (1 if itype not in ("GP", "PES_POINT") else 0))
        if amt <= 0:
            return False, "amount must be > 0"
        payload_s = json.dumps(self._build_inbox_payload(itype, extra or {}))
        now = int(time.time())
        target_pids: list[int] = []
        if str(pid).strip().lower() in ("all", "*", "0"):
            rows = self._conn.execute("SELECT pid FROM myclub_profiles ORDER BY pid ASC").fetchall()
            target_pids = [int(r["pid"]) for r in rows]
        else:
            p_int = int(pid)
            if p_int <= 0:
                return False, "Invalid pid"
            self.ensure_myclub_profile(p_int)
            target_pids = [p_int]
        if not target_pids:
            return False, "No myClub profiles found"
        delivered: list[dict[str, int]] = []
        with self._conn:
            for tpid in target_pids:
                cur = self._conn.execute(
                    "INSERT INTO myclub_inbox (pid, title, item_type, amount, claimed, created_at, payload_json) VALUES (?, ?, ?, ?, 0, ?, ?)",
                    (tpid, clean_title, itype, amt, now, payload_s),
                )
                delivered.append({"pid": tpid, "present_id": int(cur.lastrowid or 0)})
        return True, delivered

    def delete_myclub_inbox_item(self, present_id: int) -> bool:
        with self._conn:
            cur = self._conn.execute("DELETE FROM myclub_inbox WHERE present_id = ?", (int(present_id),))
            return cur.rowcount > 0

    def list_myclub_custom_news(self, kind: str | None = None, include_disabled: bool = False) -> list[dict[str, Any]]:
        clauses, params = [], []
        if kind:
            clauses.append("kind = ?")
            params.append(str(kind).strip().upper())
        if not include_disabled:
            clauses.append("enabled = 1")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn.execute(f"SELECT * FROM myclub_custom_news {where} ORDER BY announce_id DESC", params).fetchall()
        return [dict(r) for r in rows]

    def get_active_myclub_urgent_announcement(
        self, pid: int = 0, mark_read: bool = False
    ) -> dict[str, Any] | None:
        now, pid = int(time.time()), int(pid or 0)
        row = self._conn.execute(
            """
            SELECT n.* FROM myclub_custom_news n
            WHERE n.kind = 'URGENT' AND n.enabled = 1
              AND (n.begin_date <= 0 OR n.begin_date <= ?)
              AND (n.end_date <= 0 OR n.end_date >= ?)
              AND (? <= 0 OR NOT EXISTS (
                  SELECT 1 FROM myclub_news_reads r WHERE r.pid = ? AND r.announce_id = n.announce_id
              ))
            ORDER BY n.announce_id DESC LIMIT 1
            """,
            (now, now, pid, pid),
        ).fetchone()
        if row is None:
            return None
        out = dict(row)
        if mark_read and pid > 0:
            with self._conn:
                self._conn.execute(
                    "INSERT OR IGNORE INTO myclub_news_reads (pid, announce_id, read_at) VALUES (?, ?, ?)",
                    (pid, int(out["announce_id"]), now),
                )
        return out

    def create_myclub_custom_news(self, data: dict[str, Any]) -> tuple[bool, int | str]:
        kind = str(data.get("kind") or "EVENT").strip().upper()
        if kind not in VALID_NEWS_KINDS:
            return False, f"kind must be one of {VALID_NEWS_KINDS}"
        title = str(data.get("title") or "").strip()[:120]
        body = str(data.get("body") or data.get("text") or "").replace("\r\n", "\n").strip()[:2000]
        if not title and not body:
            return False, "title or body is required"
        cat = str(data.get("category") or "CAMPAIGN").strip().upper()[:32] or "CAMPAIGN"
        now = int(time.time())
        begin_ts = int(data.get("begin_date") or (now - 3600))
        end_ts = int(data.get("end_date") or (now + 7 * 86400))
        en = 0 if str(data.get("enabled", "1")).strip().lower() in ("0", "false", "no", "off") else 1
        with self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO myclub_custom_news (kind, category, title, body, begin_date, end_date, enabled, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (kind, cat, title, body, begin_ts, end_ts, en, now),
            )
            return True, int(cur.lastrowid or 0)

    def update_myclub_custom_news(self, announce_id: int, data: dict[str, Any]) -> tuple[bool, str]:
        aid = int(announce_id)
        row = self._conn.execute("SELECT * FROM myclub_custom_news WHERE announce_id = ?", (aid,)).fetchone()
        if row is None:
            return False, "News item not found"
        cur = dict(row)
        kind = str(data.get("kind") or cur["kind"]).strip().upper()
        if kind not in VALID_NEWS_KINDS:
            return False, f"kind must be one of {VALID_NEWS_KINDS}"
        title = str(data["title"]).strip()[:120] if "title" in data else str(cur["title"])
        body = str(data.get("body", data.get("text", cur["body"]))).replace("\r\n", "\n").strip()[:2000]
        cat = str(data.get("category") or cur["category"]).strip().upper()[:32]
        begin_ts = int(data["begin_date"]) if "begin_date" in data and str(data["begin_date"]).strip() else int(cur["begin_date"])
        end_ts = int(data["end_date"]) if "end_date" in data and str(data["end_date"]).strip() else int(cur["end_date"])
        en = int(cur["enabled"])
        if "enabled" in data:
            en = 0 if str(data["enabled"]).strip().lower() in ("0", "false", "no", "off") else 1
        with self._conn:
            self._conn.execute(
                """
                UPDATE myclub_custom_news
                SET kind = ?, category = ?, title = ?, body = ?, begin_date = ?, end_date = ?, enabled = ?
                WHERE announce_id = ?
                """,
                (kind, cat, title, body, begin_ts, end_ts, en, aid),
            )
        return True, f"Updated news #{aid}"

    def delete_myclub_custom_news(self, announce_id: int) -> bool:
        aid = int(announce_id)
        with self._conn:
            self._conn.execute("DELETE FROM myclub_news_reads WHERE announce_id = ?", (aid,))
            return self._conn.execute("DELETE FROM myclub_custom_news WHERE announce_id = ?", (aid,)).rowcount > 0

    def update_myclub_club_profile(
        self,
        pid: int,
        *,
        team_name: str | None = None,
        team_name_short: str | None = None,
        base_team_id: int | None = None,
        hometown_nation_id: int | None = None,
        hometown_label: str | None = None,
        hometown_name: str | None = None,
    ) -> tuple[bool, dict[str, Any] | str]:
        """Atomically update a user's myClub club name, short tag, base club logo/kits, or hometown."""
        pid = int(pid)
        if pid <= 0:
            return False, "Invalid pid"
        prof = self.ensure_myclub_profile(pid)
        new_name = str(prof["team_name"]) if team_name is None else str(team_name).strip()[:24]
        if not new_name:
            return False, "team_name cannot be empty"
        new_short = (
            str(prof["team_name_short"])
            if team_name_short is None
            else "".join(c for c in str(team_name_short).strip().upper() if c.isalnum())[:3]
        )
        if not new_short:
            new_short = "".join(c for c in new_name.upper() if c.isalnum())[:3] or "REV"
        new_tid = int(prof["base_team_id"]) if base_team_id is None else int(base_team_id)
        if new_tid <= 0:
            return False, "base_team_id must be > 0"
        ex_row = self._conn.execute(
            "SELECT hometown_nation_id, hometown_label, hometown_name FROM myclub_profile_extras WHERE pid = ?",
            (pid,),
        ).fetchone()
        ex = dict(ex_row) if ex_row is not None else {}
        ht_nat = int(ex.get("hometown_nation_id") or 0) if hometown_nation_id is None else max(0, int(hometown_nation_id))
        ht_lbl = str(ex.get("hometown_label") or "") if hometown_label is None else str(hometown_label).strip()[:8]
        ht_nm = str(ex.get("hometown_name") or "") if hometown_name is None else str(hometown_name).strip()[:32]
        now = int(time.time())
        with self._conn:
            self._conn.execute(
                """
                UPDATE myclub_profiles
                SET team_name = ?, team_name_short = ?, base_team_id = ?, updated_at = ?
                WHERE pid = ?
                """,
                (new_name, new_short, new_tid, now, pid),
            )
            self._conn.execute(
                """
                INSERT INTO myclub_profile_extras (pid, commentary_id, hometown_nation_id, hometown_label, hometown_name)
                VALUES (?, 0, ?, ?, ?)
                ON CONFLICT(pid) DO UPDATE SET
                    hometown_nation_id = excluded.hometown_nation_id,
                    hometown_label = excluded.hometown_label,
                    hometown_name = excluded.hometown_name
                """,
                (pid, ht_nat, ht_lbl, ht_nm),
            )
        return True, {
            "pid": pid, "team_name": new_name, "team_name_short": new_short,
            "base_team_id": new_tid, "base_team_name": get_team_name(new_tid),
            "hometown_nation_id": ht_nat, "hometown_label": ht_lbl, "hometown_name": ht_nm,
        }

    def update_account_player_profile(
        self,
        pid: int,
        *,
        name: str | None = None,
        favorite_team: int | None = None,
        intro: str | None = None,
    ) -> tuple[bool, dict[str, Any] | str]:
        """Update base PES player profile fields (display name, favorite club, intro) from web."""
        pid = int(pid)
        row = self._conn.execute("SELECT pid, name, favorite_team, intro FROM players WHERE pid = ?", (pid,)).fetchone()
        if row is None:
            return False, "Player not found"
        if name is None:
            new_name = str(row["name"])
        else:
            ok_name, clean_or_err = validate_player_name(name)
            if not ok_name:
                return False, clean_or_err
            new_name = clean_or_err
            if is_player_name_taken(self._conn, new_name, exclude_pid=pid):
                return False, "Player name is already taken."
        raw_fav = row["favorite_team"] if favorite_team is None else max(0, int(favorite_team))
        fav_int = int(raw_fav) if str(raw_fav or "").isdigit() else 0
        new_intro = str(row["intro"] or "") if intro is None else str(intro).strip()[:120]
        try:
            with self._conn:
                self._conn.execute(
                    "UPDATE players SET name = ?, favorite_team = ?, intro = ? WHERE pid = ?",
                    (new_name, raw_fav, new_intro, pid),
                )
        except sqlite3.IntegrityError:
            return False, "Player name is already taken."
        return True, {
            "pid": pid,
            "name": new_name,
            "favorite_team": fav_int,
            "favorite_team_name": get_team_name(fav_int) if fav_int > 0 else "",
            "intro": new_intro,
        }

    def get_account_overview(self, pid: int) -> dict[str, Any] | None:
        pid = int(pid)
        row = self._conn.execute(
            """
            SELECT p.pid, p.account_id, a.username, a.steam_id, p.name AS player_name,
                   p.favorite_team, p.intro, p.gp, p.pes_point, p.rating,
                   m.team_name, m.team_name_short, m.base_team_id, m.progress_status,
                   COALESCE(e.hometown_nation_id, 0) AS hometown_nation_id,
                   COALESCE(e.hometown_label, '') AS hometown_label,
                   COALESCE(e.hometown_name, '') AS hometown_name
            FROM players p
            JOIN accounts a ON a.id = p.account_id
            LEFT JOIN myclub_profiles m ON m.pid = p.pid
            LEFT JOIN myclub_profile_extras e ON e.pid = p.pid
            WHERE p.pid = ?
            """,
            (pid,),
        ).fetchone()
        if row is None:
            return None
        d = dict(row)
        p_cnt = int(self._conn.execute("SELECT COUNT(*) FROM myclub_players WHERE pid = ?", (pid,)).fetchone()[0])
        in_cnt = int(self._conn.execute("SELECT COUNT(*) FROM myclub_inbox WHERE pid = ? AND claimed = 0", (pid,)).fetchone()[0])
        base_tid = int(d.get("base_team_id") or 0)
        d["base_team_name"] = get_team_name(base_tid) if base_tid > 0 else ""
        d["myclub_player_count"] = p_cnt
        d["unclaimed_inbox_count"] = in_cnt
        return d

    def list_accounts_overview(self) -> list[dict[str, Any]]:
        rows = self._conn.execute("SELECT pid FROM players ORDER BY pid ASC").fetchall()
        out = [self.get_account_overview(int(r["pid"])) for r in rows]
        return [x for x in out if x is not None]

    def record_myclub_cloud_match(
        self,
        pid: int,
        *,
        opponent_name: str = "Cloud Rival FC",
        opponent_team_id: int = 101,
        home_score: int = 1,
        away_score: int = 0,
    ) -> int:
        """Record an away/simulated Cloud Squad match result for `pid`."""
        pid = int(pid)
        hs, as_ = max(0, int(home_score)), max(0, int(away_score))
        outcome = "WIN" if hs > as_ else ("LOSE" if hs < as_ else "DRAW")
        now = int(time.time())
        with self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO myclub_cloud_matches
                    (pid, opponent_name, opponent_team_id, home_score, away_score, outcome, claimed, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (pid, str(opponent_name)[:24], int(opponent_team_id), hs, as_, outcome, now),
            )
            return int(cur.lastrowid or 0)

    def claim_myclub_cloudmatch_bonus(self, pid: int, min_matches: int = 10) -> dict[str, Any]:
        """Atomically settle pending Cloud Squad matches and grant GP bonus to Inbox when threshold met."""
        pid = int(pid)
        now = int(time.time())
        with self._conn:
            rows = self._conn.execute(
                "SELECT * FROM myclub_cloud_matches WHERE pid = ? AND claimed = 0 ORDER BY id ASC",
                (pid,),
            ).fetchall()
            if len(rows) < max(1, int(min_matches)):
                return {"match_num": 0, "win_num": 0, "lose_num": 0, "draw_num": 0, "bonus_present": None}
            wins = sum(1 for r in rows if str(r["outcome"]).upper() == "WIN")
            draws = sum(1 for r in rows if str(r["outcome"]).upper() == "DRAW")
            losses = len(rows) - wins - draws
            reward_gp = 1000 + wins * 300 + draws * 150
            ids = [int(r["id"]) for r in rows]
            marks = ",".join("?" for _ in ids)
            self._conn.execute(f"UPDATE myclub_cloud_matches SET claimed = 1 WHERE id IN ({marks})", ids)
            cur = self._conn.execute(
                "INSERT INTO myclub_inbox (pid, title, item_type, amount, claimed, created_at) VALUES (?, ?, 'GP', ?, 0, ?)",
                (pid, f"Cloud Match Bonus ({wins}W-{draws}D-{losses}L)", reward_gp, now),
            )
            pres = {
                "present_id": int(cur.lastrowid or 0), "title": f"Cloud Match Bonus ({wins}W-{draws}D-{losses}L)",
                "item_type": "GP", "amount": reward_gp, "created_at": now,
            }
            return {"match_num": len(rows), "win_num": wins, "lose_num": losses, "draw_num": draws, "bonus_present": pres}
