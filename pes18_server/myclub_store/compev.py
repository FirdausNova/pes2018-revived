"""Server-authoritative SQLite store for myClub Phase 4c VS COM Challenge Cup (COMPEV)."""

from __future__ import annotations

import json
import sqlite3
import time
from typing import Any

# All PES2018.exe VS COM Challenge Cup compe_mode wire aliases -> canonical catalog key
# Live-verified: PES2018.exe sends compe_mode="COM" for VS COM Challenge Cup!
_VSCOM_COMPE_MODES = frozenset({
    "", "NONE", "NOSET", "COM", "VSCOM", "COM_COOP",
    "EVENT_COM_COMPE", "VSCOM_COMPE", "MYCLUB_VSCOM_COMPE", "MYCLUB_COM_COMPE",
})


def _canon_compev_mode(raw: Any) -> str:
    m = str(raw or "").strip().upper()
    return "EVENT_COM_COMPE" if m in _VSCOM_COMPE_MODES else m


# Seeded VS COM Challenge Cups (EVENT_COM_COMPE)
DEFAULT_COMPEV_CUPS: tuple[dict[str, Any], ...] = (
    {
        "compe_id": 5001, "compe_mode": "EVENT_COM_COMPE", "compe_kind": "ONEMATCH",
        "compe_license": "NO_LICENSE", "compe_name": "Step-Up Trial (VS COM)",
        "cpu_level": "NORMAL", "clear_match_num": 1, "clear_win_point": 3,
        "first_reward_gp": 10000, "repeat_reward_gp": 2000,
        "opponents": [{"team_id": 101, "name": "ARSENAL FC", "short": "ARS", "cpu_level": "NORMAL"}],
    },
    {
        "compe_id": 5002, "compe_mode": "EVENT_COM_COMPE", "compe_kind": "KO",
        "compe_license": "NO_LICENSE", "compe_name": "European Champions Challenge",
        "cpu_level": "HARD", "clear_match_num": 3, "clear_win_point": 9,
        "first_reward_gp": 25000, "repeat_reward_gp": 5000,
        "opponents": [
            {"team_id": 101, "name": "ARSENAL FC", "short": "ARS", "cpu_level": "NORMAL"},
            {"team_id": 120, "name": "JUVENTUS FC", "short": "JUV", "cpu_level": "HARD"},
            {"team_id": 109, "name": "REAL MADRID", "short": "RMA", "cpu_level": "VERYHARD"},
        ],
    },
    {
        "compe_id": 5003, "compe_mode": "EVENT_COM_COMPE", "compe_kind": "LEAGUE",
        "compe_license": "NO_LICENSE", "compe_name": "Superstar Legends Cup",
        "cpu_level": "VERYHARD", "clear_match_num": 3, "clear_win_point": 6,
        "first_reward_gp": 40000, "repeat_reward_gp": 8000,
        "opponents": [
            {"team_id": 172, "name": "ATLETICO MADRID", "short": "ATM", "cpu_level": "HARD"},
            {"team_id": 114, "name": "PARIS SG", "short": "PSG", "cpu_level": "VERYHARD"},
            {"team_id": 108, "name": "FC BARCELONA", "short": "FCB", "cpu_level": "HARDEST"},
        ],
    },
)


def _eval_compev_status(
    compe_kind: str, clear_match_num: int, clear_win_point: int, history: list[dict[str, Any]]
) -> tuple[str, str]:
    """Return (compe_log.status, compe_log.result) for a Challenge Cup run."""
    kind = str(compe_kind or "KO").upper()
    played = len(history)
    wins = sum(1 for h in history if str(h.get("win_lose")) == "WIN")
    pts = sum(int(h.get("division_point") or 0) for h in history)
    if kind == "ONEMATCH":
        if played == 0:
            return "PROGRESS", "NORESULT"
        return "END", ("FINISHWIN" if wins >= 1 else "FINISHLOSE")
    if kind == "KO":
        if any(str(h.get("win_lose")) != "WIN" for h in history):
            return "END", "FINISHLOSE"
        if wins >= max(1, clear_match_num):
            return "END", "FINISHWIN"
        return "PROGRESS", "NORESULT"
    # LEAGUE / COMEVENT: reach clear_win_point within clear_match_num matches
    if pts >= max(1, clear_win_point):
        return "END", "FINISHWIN"
    if played >= max(1, clear_match_num):
        return "END", "FINISHLOSE"
    return "PROGRESS", "NORESULT"


class MyClubCompevMixin:
    """SQLite persistence and tournament state machine for VS COM Challenge Cups (COMPEV)."""

    _conn: sqlite3.Connection

    def _seed_compev_catalog_in_tx(self, now: int) -> None:
        for c in DEFAULT_COMPEV_CUPS:
            self._conn.execute(
                """
                INSERT OR IGNORE INTO myclub_compev_catalog
                    (compe_id, compe_mode, compe_kind, compe_license, compe_name, cpu_level,
                     clear_match_num, clear_win_point, first_reward_gp, repeat_reward_gp,
                     opponents_json, enabled, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    int(c["compe_id"]), str(c["compe_mode"]), str(c["compe_kind"]),
                    str(c["compe_license"]), str(c["compe_name"]), str(c["cpu_level"]),
                    int(c["clear_match_num"]), int(c["clear_win_point"]),
                    int(c["first_reward_gp"]), int(c["repeat_reward_gp"]),
                    json.dumps(c["opponents"]), now,
                ),
            )

    def _load_compev_row(self, compe_id: int) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM myclub_compev_catalog WHERE compe_id = ?", (int(compe_id),)
        ).fetchone()
        if row is None:
            return None
        d = dict(row)
        try:
            d["opponents"] = json.loads(d.get("opponents_json") or "[]")
        except json.JSONDecodeError:
            d["opponents"] = []
        return d

    def list_myclub_compev_cups(self, pid: int, compe_mode: str = "EVENT_COM_COMPE") -> list[dict[str, Any]]:
        pid = int(pid)
        mode = _canon_compev_mode(compe_mode)
        rows = self._conn.execute(
            "SELECT * FROM myclub_compev_catalog WHERE enabled = 1 AND compe_mode = ? ORDER BY compe_id ASC",
            (mode,),
        ).fetchall()
        entries = {
            int(r["compe_id"]): dict(r)
            for r in self._conn.execute("SELECT * FROM myclub_compev_entries WHERE pid = ?", (pid,)).fetchall()
        }
        out: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            ent = entries.get(int(d["compe_id"]))
            d["cleared_count"] = int(ent["cleared_count"]) if ent else 0
            d["is_cleared"] = "YES" if d["cleared_count"] > 0 else "NO"
            d["player_num"] = int(
                self._conn.execute(
                    "SELECT COUNT(*) FROM myclub_compev_entries WHERE compe_id = ? AND is_active = 1",
                    (int(d["compe_id"]),),
                ).fetchone()[0]
            )
            try:
                d["opponents"] = json.loads(d.get("opponents_json") or "[]")
            except json.JSONDecodeError:
                d["opponents"] = []
            out.append(d)
        return out

    def get_myclub_compev_info(self, pid: int, compe_id: int) -> dict[str, Any] | None:
        d = self._load_compev_row(int(compe_id))
        if d is None:
            return None
        ent = self._conn.execute(
            "SELECT cleared_count FROM myclub_compev_entries WHERE pid = ? AND compe_id = ?",
            (int(pid), int(compe_id)),
        ).fetchone()
        d["cleared_count"] = int(ent["cleared_count"]) if ent else 0
        d["is_cleared"] = "YES" if d["cleared_count"] > 0 else "NO"
        d["player_num"] = int(
            self._conn.execute(
                "SELECT COUNT(*) FROM myclub_compev_entries WHERE compe_id = ? AND is_active = 1",
                (int(compe_id),),
            ).fetchone()[0]
        )
        return d

    def get_myclub_compev_myentry(self, pid: int, compe_mode: str = "EVENT_COM_COMPE") -> dict[str, Any]:
        raw_mode = str(compe_mode or "EVENT_COM_COMPE").strip().upper() or "EVENT_COM_COMPE"
        mode = _canon_compev_mode(raw_mode)
        row = self._conn.execute(
            """
            SELECT e.compe_id, e.cpu_level, c.compe_mode
            FROM myclub_compev_entries e
            JOIN myclub_compev_catalog c ON c.compe_id = e.compe_id
            WHERE e.pid = ? AND e.is_active = 1 AND c.compe_mode = ?
            ORDER BY e.updated_at DESC LIMIT 1
            """,
            (int(pid), mode),
        ).fetchone()
        if row is None:
            return {"compe_mode": raw_mode, "compe_id": 0, "compe_cpu_level": "NORMAL"}
        return {
            "compe_mode": raw_mode,
            "compe_id": int(row["compe_id"]),
            "compe_cpu_level": str(row["cpu_level"] or "NORMAL"),
        }

    def join_myclub_compev(self, pid: int, compe_id: int, cpu_level: str = "") -> bool:
        pid, cid = int(pid), int(compe_id)
        cup = self._load_compev_row(cid)
        if cup is None:
            return False
        lvl = str(cpu_level or cup["cpu_level"] or "NORMAL").strip().upper()
        now = int(time.time())
        with self._conn:
            self._conn.execute("UPDATE myclub_compev_entries SET is_active = 0 WHERE pid = ?", (pid,))
            existing = self._conn.execute(
                "SELECT cleared_count, status FROM myclub_compev_entries WHERE pid = ? AND compe_id = ?",
                (pid, cid),
            ).fetchone()
            if existing is None:
                self._conn.execute(
                    """
                    INSERT INTO myclub_compev_entries
                        (pid, compe_id, status, result, is_active, cpu_level, cleared_count, match_history_json, updated_at)
                    VALUES (?, ?, 'PROGRESS', 'NORESULT', 1, ?, 0, '[]', ?)
                    """,
                    (pid, cid, lvl, now),
                )
            elif str(existing["status"]) == "END":
                self._conn.execute(
                    """
                    UPDATE myclub_compev_entries
                    SET status = 'PROGRESS', result = 'NORESULT', is_active = 1,
                        cpu_level = ?, match_history_json = '[]', updated_at = ?
                    WHERE pid = ? AND compe_id = ?
                    """,
                    (lvl, now, pid, cid),
                )
            else:
                self._conn.execute(
                    "UPDATE myclub_compev_entries SET is_active = 1, cpu_level = ?, updated_at = ? WHERE pid = ? AND compe_id = ?",
                    (lvl, now, pid, cid),
                )
        return True

    def reentry_myclub_compev(self, pid: int, compe_id: int) -> bool:
        pid, cid = int(pid), int(compe_id)
        cup = self._load_compev_row(cid)
        if cup is None:
            return False
        now = int(time.time())
        with self._conn:
            self._conn.execute("UPDATE myclub_compev_entries SET is_active = 0 WHERE pid = ?", (pid,))
            existing = self._conn.execute(
                "SELECT 1 FROM myclub_compev_entries WHERE pid = ? AND compe_id = ?", (pid, cid)
            ).fetchone()
            if existing is None:
                self._conn.execute(
                    """
                    INSERT INTO myclub_compev_entries
                        (pid, compe_id, status, result, is_active, cpu_level, cleared_count, match_history_json, updated_at)
                    VALUES (?, ?, 'PROGRESS', 'NORESULT', 1, ?, 0, '[]', ?)
                    """,
                    (pid, cid, str(cup["cpu_level"]), now),
                )
            else:
                self._conn.execute(
                    """
                    UPDATE myclub_compev_entries
                    SET status = 'PROGRESS', result = 'NORESULT', is_active = 1,
                        match_history_json = '[]', updated_at = ?
                    WHERE pid = ? AND compe_id = ?
                    """,
                    (now, pid, cid),
                )
        return True

    def leave_myclub_compev(self, pid: int, compe_mode: str = "EVENT_COM_COMPE") -> None:
        pid = int(pid)
        mode = _canon_compev_mode(compe_mode) if str(compe_mode or "").strip() else ""
        with self._conn:
            if mode:
                self._conn.execute(
                    """
                    UPDATE myclub_compev_entries SET is_active = 0
                    WHERE pid = ? AND compe_id IN (SELECT compe_id FROM myclub_compev_catalog WHERE compe_mode = ?)
                    """,
                    (pid, mode),
                )
            else:
                self._conn.execute("UPDATE myclub_compev_entries SET is_active = 0 WHERE pid = ?", (pid,))

    def get_myclub_compev_mainmenu_log(self, pid: int, compe_id: int) -> dict[str, Any]:
        pid, cid = int(pid), int(compe_id)
        row = self._conn.execute(
            "SELECT * FROM myclub_compev_entries WHERE pid = ? AND compe_id = ?", (pid, cid)
        ).fetchone()
        if row is None:
            return {"status": "PROGRESS", "result": "NORESULT", "match_history": [], "cleared_count": 0}
        try:
            hist = json.loads(row["match_history_json"] or "[]")
        except json.JSONDecodeError:
            hist = []
        return {
            "status": str(row["status"] or "PROGRESS"),
            "result": str(row["result"] or "NORESULT"),
            "match_history": hist if isinstance(hist, list) else [],
            "cleared_count": int(row["cleared_count"] or 0),
        }

    def get_active_compev_opponent(self, pid: int) -> dict[str, Any] | None:
        """If pid is in an active PROGRESS Challenge Cup, return next scheduled COM opponent."""
        row = self._conn.execute(
            """
            SELECT e.compe_id, e.match_history_json, e.cpu_level, c.opponents_json
            FROM myclub_compev_entries e
            JOIN myclub_compev_catalog c ON c.compe_id = e.compe_id
            WHERE e.pid = ? AND e.is_active = 1 AND e.status = 'PROGRESS' AND c.compe_mode = 'EVENT_COM_COMPE'
            ORDER BY e.updated_at DESC LIMIT 1
            """,
            (int(pid),),
        ).fetchone()
        if row is None:
            return None
        try:
            hist = json.loads(row["match_history_json"] or "[]")
            opps = json.loads(row["opponents_json"] or "[]")
        except json.JSONDecodeError:
            return None
        if not opps:
            return None
        opp = opps[min(len(hist), len(opps) - 1)]
        return {
            "compe_id": int(row["compe_id"]),
            "team_id": int(opp["team_id"]),
            "name": str(opp["name"]),
            "short": str(opp.get("short") or str(opp["name"])[:3].upper()),
            "cpu_level": str(opp.get("cpu_level") or row["cpu_level"] or "NORMAL"),
        }

    def _advance_active_compev_in_tx(
        self, pid: int, game_res: str, user_goals: int, opp_goals: int, now: int
    ) -> None:
        """Atomically record match into active VS COM Challenge Cup & award Inbox GP on clear."""
        row = self._conn.execute(
            """
            SELECT e.compe_id, e.match_history_json, e.cleared_count, e.cpu_level,
                   c.compe_kind, c.compe_name, c.clear_match_num, c.clear_win_point,
                   c.first_reward_gp, c.repeat_reward_gp, c.opponents_json
            FROM myclub_compev_entries e
            JOIN myclub_compev_catalog c ON c.compe_id = e.compe_id
            WHERE e.pid = ? AND e.is_active = 1 AND e.status = 'PROGRESS' AND c.compe_mode = 'EVENT_COM_COMPE'
            ORDER BY e.updated_at DESC LIMIT 1
            """,
            (int(pid),),
        ).fetchone()
        if row is None:
            return
        try:
            hist = json.loads(row["match_history_json"] or "[]")
            opps = json.loads(row["opponents_json"] or "[]")
        except json.JSONDecodeError:
            hist, opps = [], []
        opp = opps[min(len(hist), len(opps) - 1)] if opps else {"team_id": 101, "name": "ARSENAL FC", "cpu_level": "NORMAL"}
        pts = 3 if game_res == "WIN" else (1 if game_res == "DRAW" else 0)
        hist.append(
            {
                "division_point": pts,
                "enemy_team_id": int(opp["team_id"]),
                "home_score": int(user_goals),
                "away_score": int(opp_goals),
                "enemy_side": "AWAY",
                "enemy_name": str(opp["name"]),
                "is_finished_match": "YES",
                "win_lose": str(game_res),
                "enemy_cpu_level": str(opp.get("cpu_level") or row["cpu_level"] or "NORMAL"),
            }
        )
        new_status, new_result = _eval_compev_status(
            str(row["compe_kind"]), int(row["clear_match_num"]), int(row["clear_win_point"]), hist
        )
        cleared_cnt = int(row["cleared_count"] or 0)
        if new_result == "FINISHWIN":
            cleared_cnt += 1
            reward_gp = int(row["first_reward_gp"]) if cleared_cnt == 1 else int(row["repeat_reward_gp"])
            if reward_gp > 0:
                title = f"{row['compe_name']} Reward"
                self._conn.execute(
                    "INSERT INTO myclub_inbox (pid, title, item_type, amount, claimed, created_at) VALUES (?, ?, 'GP', ?, 0, ?)",
                    (int(pid), title, reward_gp, now),
                )
        self._conn.execute(
            """
            UPDATE myclub_compev_entries
            SET status = ?, result = ?, cleared_count = ?, match_history_json = ?, updated_at = ?
            WHERE pid = ? AND compe_id = ?
            """,
            (new_status, new_result, cleared_cnt, json.dumps(hist), now, int(pid), int(row["compe_id"])),
        )

    def get_myclub_compev_menu_flags(self, pid: int) -> tuple[str, str]:
        """Return (exist_vscom_challenge, exist_vscom_challenge_not_cleared) for Main Menu."""
        cups = self.list_myclub_compev_cups(int(pid), "EVENT_COM_COMPE")
        if not cups:
            return "NO", "NO"
        any_uncleared = any(c["is_cleared"] != "YES" for c in cups)
        return "YES", ("YES" if any_uncleared else "NO")
