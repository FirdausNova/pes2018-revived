"""SQLite CRUD store for custom myClub Special Agents managed via /admin."""

from __future__ import annotations

import sqlite3
import time
from typing import Any

from .recruit_pool import MARKET_AGENTS

VALID_POS_FILTERS = ("", "FW", "MF", "DF", "GK")
VALID_LEAGUE_SKILLS = (
    "LEAGUE_ENG", "LEAGUE_SPA", "LEAGUE_ITA", "LEAGUE_FRA",
    "LEAGUE_NET", "LEAGUE_POR", "LEAGUE_BRA", "LEAGUE_ARG",
    "LEAGUE_CHL", "LEAGUE_OTHER_EURO", "LEAGUE_LEGENDS",
)


def _clean_int_csv(raw: Any) -> str:
    items = raw if isinstance(raw, (list, tuple, set)) else str(raw or "").split(",")
    seen: list[str] = []
    for x in items:
        s = str(x).strip()
        if s.isdigit() and int(s) > 0 and s not in seen:
            seen.append(s)
    return ",".join(seen)


def _normalize_agent_payload(data: dict[str, Any]) -> tuple[bool, dict[str, Any] | str]:
    name = str(data.get("name") or "").strip()[:60]
    if not name:
        return False, "Special Agent name is required"
    try:
        gp = max(0, int(data.get("gp") or 10000))
        pes_point = max(0, int(data.get("pes_point") or 250))
        target_level = max(1, min(50, int(data.get("target_level") or 30)))
        limit_count = max(0, int(data.get("limit_count") or 0))
        bgm_id = max(0, min(10, int(data.get("bgm_id") or 1)))
        min_rarity = max(0, min(4, int(data.get("min_rarity") or 0)))
        max_rarity = max(min_rarity, min(4, int(data.get("max_rarity") if data.get("max_rarity") not in (None, "") else 4)))
        team_id = max(0, int(data.get("team_id") or 0))
        nation_id = max(0, int(data.get("nation_id") or 0))
    except (TypeError, ValueError):
        return False, "Numeric fields must be valid integers"
    pos_filter = str(data.get("pos_filter") or "").strip().upper()
    if pos_filter == "ALL":
        pos_filter = ""
    if pos_filter not in VALID_POS_FILTERS:
        return False, f"Invalid position filter: {pos_filter}"
    raw_leagues = data.get("league_filter") or ""
    if isinstance(raw_leagues, (list, tuple)):
        league_csv = ",".join(str(x).strip() for x in raw_leagues if str(x).strip())
    else:
        league_csv = ",".join(x.strip() for x in str(raw_leagues).split(",") if x.strip())
    team_ids_csv = _clean_int_csv(data.get("team_ids") or "")
    if team_id > 0 and str(team_id) not in team_ids_csv.split(","):
        team_ids_csv = f"{team_id},{team_ids_csv}".strip(",")
    player_ids_csv = _clean_int_csv(data.get("player_ids") or "")
    raw_en = data.get("enabled", 1)
    enabled = 1 if str(raw_en).strip().lower() in ("1", "true", "yes", "on") else 0
    return True, {
        "name": name,
        "gp": gp,
        "pes_point": pes_point,
        "target_level": target_level,
        "limit_count": limit_count,
        "bgm_id": bgm_id,
        "pos_filter": pos_filter,
        "min_rarity": min_rarity,
        "max_rarity": max_rarity,
        "league_filter": league_csv,
        "team_id": team_id,
        "team_ids": team_ids_csv,
        "nation_id": nation_id,
        "player_ids": player_ids_csv,
        "enabled": enabled,
    }


def _row_to_market_agent(row: sqlite3.Row) -> dict[str, Any]:
    leagues = tuple(x.strip() for x in str(row["league_filter"] or "").split(",") if x.strip())
    keys = row.keys()
    tids_csv = str(row["team_ids"] or "") if "team_ids" in keys else ""
    tid = int(row["team_id"] or 0)
    if tid > 0 and str(tid) not in tids_csv.split(","):
        tids_csv = f"{tid},{tids_csv}".strip(",")
    pids_csv = str(row["player_ids"] or "") if "player_ids" in keys else ""
    return {
        "agent_id": int(row["agent_id"]),
        "type": "SPECIAL",
        "skill": "SPECIAL",
        "grade": 5,
        "name": str(row["name"]),
        "gp": int(row["gp"]),
        "pes_point": int(row["pes_point"]),
        "target_level": int(row["target_level"]),
        "limit_count": int(row["limit_count"]),
        "bgm_id": int(row["bgm_id"]),
        "pos_filter": str(row["pos_filter"] or ""),
        "min_rarity": int(row["min_rarity"]),
        "max_rarity": int(row["max_rarity"]),
        "league_filter": leagues,
        "league_filter_csv": str(row["league_filter"] or ""),
        "team_id": tid,
        "team_ids": tids_csv,
        "nation_id": int(row["nation_id"] or 0),
        "player_ids": pids_csv,
        "enabled": int(row["enabled"]),
    }


class MyClubCustomAgentsMixin:
    """SQLite CRUD for custom Special Agents + combined Top+Special market list."""

    _conn: sqlite3.Connection

    def list_myclub_custom_agents(self, include_disabled: bool = False) -> list[dict[str, Any]]:
        clause = "" if include_disabled else "WHERE enabled = 1"
        rows = self._conn.execute(
            f"SELECT * FROM myclub_custom_agents {clause} ORDER BY agent_id ASC"
        ).fetchall()
        return [_row_to_market_agent(r) for r in rows]

    def get_myclub_custom_agent(self, agent_id: int) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM myclub_custom_agents WHERE agent_id = ?",
            (int(agent_id),),
        ).fetchone()
        return _row_to_market_agent(row) if row else None

    def get_effective_market_agents(self) -> list[dict[str, Any]]:
        """Return built-in 4 Top Agents (1001..1004) + enabled SQLite custom Special Agents."""
        top_agents = [dict(a) for a in MARKET_AGENTS if a.get("type") == "TOP"]
        specials = self.list_myclub_custom_agents(include_disabled=False)
        return top_agents + specials

    def get_effective_market_agent_by_id(self, agent_id: int) -> dict[str, Any] | None:
        aid = int(agent_id)
        for a in MARKET_AGENTS:
            if int(a["agent_id"]) == aid and a.get("type") == "TOP":
                return dict(a)
        custom = self.get_myclub_custom_agent(aid)
        if custom is not None:
            return custom
        for a in MARKET_AGENTS:
            if int(a["agent_id"]) == aid:
                return dict(a)
        return None

    def create_myclub_custom_agent(self, data: dict[str, Any]) -> tuple[bool, int | str]:
        ok, norm = _normalize_agent_payload(data)
        if not ok or isinstance(norm, str):
            return False, str(norm)
        now = int(time.time())
        with self._conn:
            max_row = self._conn.execute("SELECT MAX(agent_id) AS m FROM myclub_custom_agents").fetchone()
            next_id = max(2001, (int(max_row["m"]) + 1) if (max_row and max_row["m"] is not None) else 2001)
            self._conn.execute(
                """
                INSERT INTO myclub_custom_agents
                    (agent_id, name, gp, pes_point, target_level, limit_count, bgm_id,
                     pos_filter, min_rarity, max_rarity, league_filter, team_id, team_ids,
                     nation_id, player_ids, enabled, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    next_id, norm["name"], norm["gp"], norm["pes_point"], norm["target_level"],
                    norm["limit_count"], norm["bgm_id"], norm["pos_filter"], norm["min_rarity"],
                    norm["max_rarity"], norm["league_filter"], norm["team_id"], norm["team_ids"],
                    norm["nation_id"], norm["player_ids"], norm["enabled"], now, now,
                ),
            )
        return True, next_id

    def update_myclub_custom_agent(self, agent_id: int, data: dict[str, Any]) -> tuple[bool, str]:
        ok, norm = _normalize_agent_payload(data)
        if not ok or isinstance(norm, str):
            return False, str(norm)
        now = int(time.time())
        with self._conn:
            cur = self._conn.execute(
                """
                UPDATE myclub_custom_agents
                SET name = ?, gp = ?, pes_point = ?, target_level = ?, limit_count = ?, bgm_id = ?,
                    pos_filter = ?, min_rarity = ?, max_rarity = ?, league_filter = ?,
                    team_id = ?, team_ids = ?, nation_id = ?, player_ids = ?, enabled = ?, updated_at = ?
                WHERE agent_id = ?
                """,
                (
                    norm["name"], norm["gp"], norm["pes_point"], norm["target_level"],
                    norm["limit_count"], norm["bgm_id"], norm["pos_filter"], norm["min_rarity"],
                    norm["max_rarity"], norm["league_filter"], norm["team_id"], norm["team_ids"],
                    norm["nation_id"], norm["player_ids"], norm["enabled"], now, int(agent_id),
                ),
            )
        if cur.rowcount == 0:
            return False, f"Special Agent #{agent_id} not found"
        return True, f"Updated Special Agent #{agent_id}"

    def delete_myclub_custom_agent(self, agent_id: int) -> bool:
        with self._conn:
            cur = self._conn.execute("DELETE FROM myclub_custom_agents WHERE agent_id = ?", (int(agent_id),))
        return cur.rowcount > 0
