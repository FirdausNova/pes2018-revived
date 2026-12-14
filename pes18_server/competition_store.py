"""SQLite Online Competition (COMPLG) catalog, entry, and standings store mixin.

All competition enum values and field semantics were reverse-engineered directly
from PES2018.exe (sub_1402B5190..sub_1402B9ED0, CMD_GET_COMPLG_LIST @ 0x1419FB040,
CMD_GET_COMPLG_INFO @ 0x1419F6E10, CMD_GET_COMPLG_PRE_RESULTS @ 0x141A078B0).
"""

from __future__ import annotations

import base64
import json
import sqlite3
import time
from typing import Any

# Always-available competition templates whose timestamps float relative to now()
# so players on a private server can enter and immediately play qualifier matches.
COMPETITION_TEMPLATES: tuple[dict[str, Any], ...] = (
    {
        "compe_id": 1,
        "compe_mode": "NORMAL",
        "compe_kind": "WEPES_CLUB_OPEN",
        "compe_license": "NO_LICENSE",
        "compe_name": "PES 18 Revived Open Cup",
        "category": "",
        "use_national": "YES",
        "use_club": "YES",
        "gametime": "TIME_10",
        "condition": "NORMAL",
        "player_capacity": 100,
        "guest_count": "GUEST_NONE",
        "is_coach_mode": "NO",
        "is_random_selection": "NO",
        "is_e_sports": "NO",
        "is_equalization": "NO",
    },
    {
        "compe_id": 2,
        "compe_mode": "NORMAL",
        "compe_kind": "UEFA_Champions_League",
        "compe_license": "UEFA_CHAMPIONS_LEAGUE",
        "compe_name": "Champions Challenge",
        "category": "",
        "use_national": "NO",
        "use_club": "YES",
        "gametime": "TIME_10",
        "condition": "NORMAL",
        "player_capacity": 100,
        "guest_count": "GUEST_NONE",
        "is_coach_mode": "NO",
        "is_random_selection": "NO",
        "is_e_sports": "NO",
        "is_equalization": "NO",
    },
    {
        "compe_id": 3,
        "compe_mode": "NORMAL",
        "compe_kind": "International_Cup_Online",
        "compe_license": "NO_LICENSE",
        "compe_name": "International Cup",
        "category": "",
        "use_national": "YES",
        "use_club": "NO",
        "gametime": "TIME_10",
        "condition": "NORMAL",
        "player_capacity": 100,
        "guest_count": "GUEST_NONE",
        "is_coach_mode": "NO",
        "is_random_selection": "NO",
        "is_e_sports": "NO",
        "is_equalization": "NO",
    },
    {
        "compe_id": 4,
        "compe_mode": "PESLEAGUE",
        "compe_kind": "PES_LEAGUE",
        "compe_license": "NO_LICENSE",
        "compe_name": "PES League Open",
        "category": "",
        "use_national": "YES",
        "use_club": "YES",
        "gametime": "TIME_10",
        "condition": "NORMAL",
        "player_capacity": 100,
        "guest_count": "GUEST_NONE",
        "is_coach_mode": "NO",
        "is_random_selection": "NO",
        "is_e_sports": "YES",
        "is_equalization": "YES",
    },
)

_TEMPLATES_BY_ID: dict[int, dict[str, Any]] = {
    int(t["compe_id"]): t for t in COMPETITION_TEMPLATES
}


def _encode_blobs(blobs: list[bytes]) -> str:
    return json.dumps([base64.b64encode(bytes(b)).decode("ascii") for b in blobs])


def _decode_blobs(raw: str | None) -> list[bytes]:
    if not raw:
        return []
    try:
        items = json.loads(raw)
        if isinstance(items, list):
            return [base64.b64decode(s) for s in items if isinstance(s, str)]
    except Exception:
        pass
    return []


class CompetitionStoreMixin:
    """SQLite persistence + in-memory watcher state for Online Competitions (COMPLG).

    Expects on `self` (provided by Database):
      - `self._conn`: sqlite3.Connection
      - `self.get_player_by_pid(pid)`
    """

    _conn: sqlite3.Connection
    comp_watchers: dict[int, set[int]]
    comp_active_matches: dict[int, dict[int, dict[str, Any]]]

    def _init_competition_schema(self) -> None:
        self.comp_watchers = {}
        self.comp_active_matches = {}
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS comp_entries (
                compe_id INTEGER NOT NULL,
                pid INTEGER NOT NULL,
                team_id INTEGER NOT NULL DEFAULT 0,
                team_name TEXT NOT NULL DEFAULT '',
                member_json TEXT NOT NULL DEFAULT '[]',
                joined_at INTEGER NOT NULL,
                win_count INTEGER NOT NULL DEFAULT 0,
                lose_count INTEGER NOT NULL DEFAULT 0,
                draw_count INTEGER NOT NULL DEFAULT 0,
                point INTEGER NOT NULL DEFAULT 0,
                score INTEGER NOT NULL DEFAULT 0,
                loss INTEGER NOT NULL DEFAULT 0,
                continuous_win INTEGER NOT NULL DEFAULT 0,
                updated_at INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (compe_id, pid)
            );

            CREATE TABLE IF NOT EXISTS comp_matches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                compe_id INTEGER NOT NULL,
                played_at INTEGER NOT NULL,
                home_pid INTEGER NOT NULL,
                away_pid INTEGER NOT NULL,
                home_team_id INTEGER NOT NULL DEFAULT 0,
                home_team_name TEXT NOT NULL DEFAULT '',
                away_team_id INTEGER NOT NULL DEFAULT 0,
                away_team_name TEXT NOT NULL DEFAULT '',
                home_score INTEGER NOT NULL DEFAULT 0,
                away_score INTEGER NOT NULL DEFAULT 0,
                home_pk INTEGER NOT NULL DEFAULT 0,
                away_pk INTEGER NOT NULL DEFAULT 0,
                winner_side TEXT NOT NULL DEFAULT 'WINNER_NONE',
                gameend_reason TEXT NOT NULL DEFAULT 'NORMAL_END'
            );

            CREATE INDEX IF NOT EXISTS idx_comp_entries_pid
                ON comp_entries(pid);
            CREATE INDEX IF NOT EXISTS idx_comp_matches_compe
                ON comp_matches(compe_id, id DESC);
            """
        )
        self._conn.commit()

    def clear_competition_store(self) -> None:
        if hasattr(self, "comp_watchers"):
            self.comp_watchers.clear()
        if hasattr(self, "comp_active_matches"):
            self.comp_active_matches.clear()

    def _materialize_competition(self, tpl: dict[str, Any], now: int | None = None) -> dict[str, Any]:
        ts = int(now) if now is not None else int(time.time())
        compe_id = int(tpl["compe_id"])
        player_num = self.get_competition_player_count(compe_id)
        item = dict(tpl)
        item["status"] = "STARTED"
        item["entry_start_time"] = ts - 600
        item["entry_end_time"] = ts + 7200
        item["match_start_time"] = ts - 300
        item["match_end_time"] = ts + 7200
        item["compe_end_time"] = ts + 10800
        item["player_num"] = player_num
        return item

    def list_competitions(
        self,
        compe_list_kind: str = "NOW_PLAY",
        compe_mode: str = "NORMAL",
    ) -> list[dict[str, Any]]:
        list_kind = (compe_list_kind or "NOW_PLAY").strip().upper()
        mode = (compe_mode or "NORMAL").strip().upper()
        if list_kind in ("OLD_ALL", "OLD_MY", "SCHEDULE"):
            return []
        now = int(time.time())
        out: list[dict[str, Any]] = []
        for tpl in COMPETITION_TEMPLATES:
            if mode and str(tpl["compe_mode"]).upper() != mode:
                continue
            out.append(self._materialize_competition(tpl, now))
        return out

    def get_competition(self, compe_id: int) -> dict[str, Any] | None:
        tpl = _TEMPLATES_BY_ID.get(int(compe_id))
        if tpl is None:
            return None
        return self._materialize_competition(tpl)

    def get_competition_player_count(self, compe_id: int) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) AS cnt FROM comp_entries WHERE compe_id = ?",
            (int(compe_id),),
        ).fetchone()
        return int(row["cnt"]) if row else 0

    def get_player_competition_id(self, pid: int) -> int:
        row = self._conn.execute(
            "SELECT compe_id FROM comp_entries WHERE pid = ? ORDER BY joined_at DESC LIMIT 1",
            (int(pid),),
        ).fetchone()
        return int(row["compe_id"]) if row else 0

    def get_competition_entry(self, compe_id: int, pid: int) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM comp_entries WHERE compe_id = ? AND pid = ?",
            (int(compe_id), int(pid)),
        ).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["members"] = _decode_blobs(d.get("member_json"))
        return d

    def join_competition(self, compe_id: int, pid: int) -> dict[str, Any]:
        """Enter `pid` into `compe_id` (leaving any other competition first)."""
        cid = int(compe_id)
        p = int(pid)
        existing = self.get_competition_entry(cid, p)
        if existing is not None:
            return existing
        now = int(time.time())
        with self._conn:
            # A player can be actively entered in one competition at a time.
            self._conn.execute(
                "DELETE FROM comp_entries WHERE pid = ? AND compe_id != ?",
                (p, cid),
            )
            self._conn.execute(
                """
                INSERT INTO comp_entries (
                    compe_id, pid, team_id, team_name, member_json,
                    joined_at, updated_at
                ) VALUES (?, ?, 0, '', '[]', ?, ?)
                """,
                (cid, p, now, now),
            )
        entry = self.get_competition_entry(cid, p)
        assert entry is not None
        return entry

    def leave_competition(self, pid: int, compe_id: int | None = None) -> int:
        """Remove `pid` from `compe_id` (or their active competition). Returns removed compe_id."""
        p = int(pid)
        target_cid = int(compe_id) if compe_id else self.get_player_competition_id(p)
        if target_cid <= 0:
            return 0
        with self._conn:
            self._conn.execute(
                "DELETE FROM comp_entries WHERE compe_id = ? AND pid = ?",
                (target_cid, p),
            )
        watchers = self.comp_watchers.get(target_cid)
        if watchers is not None:
            watchers.discard(p)
        return target_cid

    def set_competition_team(
        self,
        pid: int,
        compe_id: int,
        team_id: int,
        team_name: str,
        member_blobs: list[bytes] | None = None,
    ) -> dict[str, Any]:
        cid = int(compe_id)
        p = int(pid)
        if self.get_competition_entry(cid, p) is None:
            self.join_competition(cid, p)
        now = int(time.time())
        encoded = _encode_blobs(list(member_blobs or []))
        with self._conn:
            self._conn.execute(
                """
                UPDATE comp_entries
                   SET team_id = ?,
                       team_name = ?,
                       member_json = ?,
                       updated_at = ?
                 WHERE compe_id = ? AND pid = ?
                """,
                (int(team_id), str(team_name or "")[:64], encoded, now, cid, p),
            )
        entry = self.get_competition_entry(cid, p)
        assert entry is not None
        return entry

    def record_competition_match(
        self,
        *,
        compe_id: int,
        home_pid: int,
        away_pid: int,
        home_score: int,
        away_score: int,
        home_pk: int = 0,
        away_pk: int = 0,
        winner_side: str = "WINNER_NONE",
        gameend_reason: str = "NORMAL_END",
        home_team_id: int = 0,
        away_team_id: int = 0,
        played_at: int | None = None,
    ) -> int:
        """Record a completed competition match and update both players' qualifier standings."""
        cid = int(compe_id)
        ts = int(played_at) if played_at is not None else int(time.time())
        h_entry = self.get_competition_entry(cid, home_pid)
        a_entry = self.get_competition_entry(cid, away_pid)
        h_tid = int(home_team_id or (h_entry["team_id"] if h_entry else 0))
        a_tid = int(away_team_id or (a_entry["team_id"] if a_entry else 0))
        h_tname = str(h_entry["team_name"] if h_entry else "")
        a_tname = str(a_entry["team_name"] if a_entry else "")

        if winner_side == "WINNER_HOME":
            h_res = (1, 0, 0, 3, True)
            a_res = (0, 1, 0, 0, False)
        elif winner_side == "WINNER_AWAY":
            h_res = (0, 1, 0, 0, False)
            a_res = (1, 0, 0, 3, True)
        else:
            h_res = (0, 0, 1, 1, False)
            a_res = (0, 0, 1, 1, False)

        with self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO comp_matches (
                    compe_id, played_at, home_pid, away_pid,
                    home_team_id, home_team_name, away_team_id, away_team_name,
                    home_score, away_score, home_pk, away_pk,
                    winner_side, gameend_reason
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cid,
                    ts,
                    int(home_pid),
                    int(away_pid),
                    h_tid,
                    h_tname,
                    a_tid,
                    a_tname,
                    int(home_score),
                    int(away_score),
                    int(home_pk),
                    int(away_pk),
                    str(winner_side or "WINNER_NONE"),
                    str(gameend_reason or "NORMAL_END"),
                ),
            )
            match_row_id = int(cur.lastrowid)
            for p_id, (w, l, d, pts, won), gf, ga in (
                (int(home_pid), h_res, int(home_score), int(away_score)),
                (int(away_pid), a_res, int(away_score), int(home_score)),
            ):
                self._conn.execute(
                    """
                    UPDATE comp_entries
                       SET win_count = win_count + ?,
                           lose_count = lose_count + ?,
                           draw_count = draw_count + ?,
                           point = point + ?,
                           score = score + ?,
                           loss = loss + ?,
                           continuous_win = CASE WHEN ? THEN continuous_win + 1 ELSE 0 END,
                           updated_at = ?
                     WHERE compe_id = ? AND pid = ?
                    """,
                    (w, l, d, pts, gf, ga, 1 if won else 0, ts, cid, p_id),
                )
        return match_row_id

    def get_competition_pre_results(
        self,
        compe_id: int,
        *,
        start_rank: int = 1,
        get_count: int = 50,
        get_pid: int = 0,
    ) -> tuple[int, int, list[dict[str, Any]]]:
        """Return (total_count, effective_start_rank, ranked_rows) for qualifier standings."""
        rows = self._conn.execute(
            """
            SELECT e.*, p.name AS player_name, p.rating AS player_rating
              FROM comp_entries e
              LEFT JOIN players p ON p.pid = e.pid
             WHERE e.compe_id = ?
             ORDER BY e.point DESC,
                      (e.score - e.loss) DESC,
                      e.score DESC,
                      e.win_count DESC,
                      e.joined_at ASC,
                      e.pid ASC
            """,
            (int(compe_id),),
        ).fetchall()

        team_ranks: dict[int, int] = {}
        ranked: list[dict[str, Any]] = []
        for idx, r in enumerate(rows, 1):
            tid = int(r["team_id"] or 0)
            team_ranks[tid] = team_ranks.get(tid, 0) + 1
            d = dict(r)
            d["rank"] = idx
            d["rank_by_team"] = team_ranks[tid]
            d["scorediff"] = int(r["score"]) - int(r["loss"])
            d["is_qualifier"] = "YES" if idx <= 16 else "NO"
            ranked.append(d)

        total = len(ranked)
        if get_pid > 0:
            matched = [item for item in ranked if int(item["pid"]) == int(get_pid)]
            if matched:
                return total, int(matched[0]["rank"]), matched

        eff_start = max(1, int(start_rank or 1))
        limit = max(1, min(100, int(get_count or 50)))
        offset = eff_start - 1
        return total, eff_start, ranked[offset : offset + limit]

    def get_competition_my_results(
        self, compe_id: int, pid: int, limit: int = 30
    ) -> tuple[int, dict[str, Any] | None, list[dict[str, Any]]]:
        """Return (my_rank, entry_or_none, chronological_matches) for `pid` in `compe_id`."""
        cid = int(compe_id)
        p = int(pid)
        entry = self.get_competition_entry(cid, p)
        _, _, matched = self.get_competition_pre_results(cid, get_pid=p)
        my_rank = int(matched[0]["rank"]) if matched and int(matched[0]["pid"]) == p else 0
        rows = self._conn.execute(
            """
            SELECT m.*,
                   hp.name AS home_name, hp.rating AS home_rating,
                   ap.name AS away_name, ap.rating AS away_rating
              FROM comp_matches m
              LEFT JOIN players hp ON hp.pid = m.home_pid
              LEFT JOIN players ap ON ap.pid = m.away_pid
             WHERE m.compe_id = ? AND (m.home_pid = ? OR m.away_pid = ?)
             ORDER BY m.id DESC
             LIMIT ?
            """,
            (cid, p, p, int(limit)),
        ).fetchall()
        return my_rank, entry, [dict(r) for r in rows]

    def get_competition_team_ranking(self, compe_id: int) -> list[dict[str, int]]:
        rows = self._conn.execute(
            """
            SELECT team_id, COUNT(*) AS user_num
              FROM comp_entries
             WHERE compe_id = ? AND team_id > 0
             GROUP BY team_id
             ORDER BY user_num DESC, team_id ASC
            """,
            (int(compe_id),),
        ).fetchall()
        return [{"team_id": int(r["team_id"]), "user_num": int(r["user_num"])} for r in rows]

    def get_competition_goal_ranking(
        self,
        compe_id: int,
        *,
        start_rank: int = 1,
        get_count: int = 50,
    ) -> tuple[int, int, list[dict[str, Any]]]:
        rows = self._conn.execute(
            """
            SELECT e.*, p.name AS player_name
              FROM comp_entries e
              LEFT JOIN players p ON p.pid = e.pid
             WHERE e.compe_id = ?
             ORDER BY e.score DESC, e.win_count DESC, e.pid ASC
            """,
            (int(compe_id),),
        ).fetchall()
        ranked = []
        for idx, r in enumerate(rows, 1):
            d = dict(r)
            d["rank"] = idx
            ranked.append(d)
        eff_start = max(1, int(start_rank or 1))
        limit = max(1, min(100, int(get_count or 50)))
        return len(ranked), eff_start, ranked[eff_start - 1 : eff_start - 1 + limit]
