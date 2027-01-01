"""Public read-only leaderboard & myClub ranking builders for /api/web/v1/{leaderboards,myclub/*}."""

from __future__ import annotations

from typing import Any

from ..myclub_store.recruit_catalog import get_player_summary, get_team_name
from .web_api_feeds import (
    _resolve_public_player_name,
    club_asset_url,
    player_asset_url,
)

DEFAULT_LEADERBOARD_LIMIT = 10
DEFAULT_MYCLUB_LIMIT = 20
MAX_RANKING_LIMIT = 50


def _clamp(val: int, default: int, hi: int) -> int:
    return max(1, min(hi, int(val or default)))


def _club_info_for_pid(db: Any, pid: int) -> tuple[str, int]:
    if pid > 0:
        row = db._conn.execute(
            "SELECT team_name, base_team_id FROM myclub_profiles WHERE pid = ?",
            (int(pid),),
        ).fetchone()
        if row:
            cname = str(row["team_name"] or "").strip()
            return (cname or _resolve_public_player_name(db, "", pid)), int(row["base_team_id"] or 0)
    return _resolve_public_player_name(db, "", pid), 0


def _resolve_leaderboard_footballer(gpid: int) -> tuple[str, str] | None:
    """Return (name, team_detail) for a catalog footballer, or None if unknown."""
    if gpid <= 0:
        return None
    summary = get_player_summary(gpid)
    name = str(summary.get("name") or "").strip()
    if not name or name == f"Player #{gpid}":
        return None
    team_id = int(summary.get("team_id") or 0)
    raw_team = str(summary.get("team_name") or "").strip()
    if not raw_team or raw_team == f"Club #{team_id}" or raw_team == "Free Agent":
        detail = ""
    else:
        detail = raw_team
    return name, detail


def _leaderboard_event_metrics(db: Any, metric: str, id_col: str, top_n: int) -> list[dict[str, Any]]:
    """Aggregate scorers or assists from match_events on NORMAL_END non-VSCOM matches."""
    rows = db._conn.execute(
        f"""
        SELECT e.{id_col} AS gpid, COUNT(*) AS cnt
          FROM match_events e
          JOIN matches m ON m.id = e.match_row_id
         WHERE m.gameend_reason = 'NORMAL_END'
           AND UPPER(m.match_category) != 'VSCOM'
           AND e.is_own_goal = 0
           AND e.{id_col} > 0
         GROUP BY e.{id_col}
         ORDER BY cnt DESC, e.{id_col} ASC
        """
    ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        gpid = int(r["gpid"] or 0)
        resolved = _resolve_leaderboard_footballer(gpid)
        if resolved is None:
            continue
        name, detail = resolved
        out.append({
            "metric": metric,
            "name": name,
            "detail": detail,
            "value": int(r["cnt"]),
            "playerId": gpid,
            "image": player_asset_url(gpid),
        })
        if len(out) >= top_n:
            break
    return out


def build_leaderboards_payload(db: Any, *, limit: int = DEFAULT_LEADERBOARD_LIMIT) -> dict[str, Any]:
    top_n = _clamp(limit, DEFAULT_LEADERBOARD_LIMIT, MAX_RANKING_LIMIT)
    active_rows = db._conn.execute(
        "SELECT pid, name, match_num, win_num FROM players WHERE match_num > 0 "
        "ORDER BY match_num DESC, win_num DESC, rating DESC, pid ASC LIMIT ?",
        (top_n,),
    ).fetchall()
    goal_rows = db._conn.execute(
        "SELECT pid, name, goal, match_num FROM players WHERE goal > 0 "
        "ORDER BY goal DESC, match_num ASC, pid ASC LIMIT ?",
        (top_n,),
    ).fetchall()
    def_rows = db._conn.execute(
        "SELECT pid, name, lost_goal, match_num FROM players WHERE match_num >= 5 "
        "ORDER BY (CAST(lost_goal AS REAL) / match_num) ASC, match_num DESC, pid ASC LIMIT ?",
        (top_n,),
    ).fetchall()
    pids = {int(r["pid"]) for r in (*active_rows, *goal_rows, *def_rows)}
    av_map = db.get_avatar_url_map_for_pids(pids) if hasattr(db, "get_avatar_url_map_for_pids") and pids else {}
    items: list[dict[str, Any]] = []
    for r in active_rows:
        row_out: dict[str, Any] = {
            "metric": "active",
            "name": str(r["name"] or "").strip() or "Unknown",
            "detail": f"{int(r['win_num'])} menang",
            "value": int(r["match_num"]),
        }
        if int(r["pid"]) in av_map:
            row_out["avatarUrl"] = av_map[int(r["pid"])]
        items.append(row_out)
    for r in goal_rows:
        row_out = {
            "metric": "goals",
            "name": str(r["name"] or "").strip() or "Unknown",
            "detail": f"{int(r['match_num'])} laga",
            "value": int(r["goal"]),
        }
        if int(r["pid"]) in av_map:
            row_out["avatarUrl"] = av_map[int(r["pid"])]
        items.append(row_out)
    for r in def_rows:
        avg = round(float(r["lost_goal"]) / float(r["match_num"]), 2)
        row_out = {
            "metric": "defence",
            "name": str(r["name"] or "").strip() or "Unknown",
            "detail": f"{int(r['match_num'])} laga",
            "value": avg,
        }
        if int(r["pid"]) in av_map:
            row_out["avatarUrl"] = av_map[int(r["pid"])]
        items.append(row_out)
    for r in db._conn.execute(
        """
        SELECT team_id, COUNT(*) AS cnt FROM (
            SELECT home_team_id AS team_id FROM matches
             WHERE gameend_reason = 'NORMAL_END' AND UPPER(match_category) != 'VSCOM' AND home_team_id > 0
            UNION ALL
            SELECT away_team_id AS team_id FROM matches
             WHERE gameend_reason = 'NORMAL_END' AND UPPER(match_category) != 'VSCOM' AND away_team_id > 0
        ) GROUP BY team_id ORDER BY cnt DESC, team_id ASC LIMIT ?
        """,
        (top_n,),
    ).fetchall():
        tid = int(r["team_id"])
        items.append({
            "metric": "teams",
            "name": get_team_name(tid),
            "detail": f"ID {tid}",
            "value": int(r["cnt"]),
            "teamId": tid,
            "image": club_asset_url(tid),
        })
    items.extend(_leaderboard_event_metrics(db, "scorers", "goal_gameplayer_id", top_n))
    items.extend(_leaderboard_event_metrics(db, "assists", "assist_gameplayer_id", top_n))
    return {"ok": True, "items": items}


def build_myclub_pvp_payload(db: Any, *, limit: int = DEFAULT_MYCLUB_LIMIT) -> dict[str, Any]:
    top_n = _clamp(limit, DEFAULT_MYCLUB_LIMIT, MAX_RANKING_LIMIT)
    rows = db._conn.execute(
        """
        SELECT pid, SUM(gf) AS goals, SUM(won) AS wins FROM (
            SELECT home_pid AS pid, home_score AS gf,
                   CASE WHEN winner_side = 'WINNER_HOME' THEN 1 ELSE 0 END AS won
              FROM matches
             WHERE gameend_reason = 'NORMAL_END' AND home_pid > 0 AND UPPER(match_category) LIKE 'MYCLUB%'
            UNION ALL
            SELECT away_pid AS pid, away_score AS gf,
                   CASE WHEN winner_side = 'WINNER_AWAY' THEN 1 ELSE 0 END AS won
              FROM matches
             WHERE gameend_reason = 'NORMAL_END' AND away_pid > 0 AND UPPER(match_category) LIKE 'MYCLUB%'
        ) GROUP BY pid
        """
    ).fetchall()
    club_rows: list[tuple[int, str, str, int, int, int]] = []
    for r in rows:
        pid = int(r["pid"])
        mgr = _resolve_public_player_name(db, "", pid)
        club, base_tid = _club_info_for_pid(db, pid)
        club_rows.append((pid, club, mgr, base_tid, int(r["goals"] or 0), int(r["wins"] or 0)))

    items: list[dict[str, Any]] = []
    for _, club, mgr, base_tid, goals, _ in sorted(club_rows, key=lambda x: (-x[4], x[0]))[:top_n]:
        if goals > 0:
            row_out: dict[str, Any] = {"metric": "teamGoals", "name": club, "detail": mgr, "value": goals}
            if base_tid > 0:
                row_out["teamId"] = base_tid
                row_out["image"] = club_asset_url(base_tid)
            items.append(row_out)
    for _, club, mgr, base_tid, _, wins in sorted(club_rows, key=lambda x: (-x[5], x[0]))[:top_n]:
        if wins > 0:
            row_out = {"metric": "wins", "name": mgr, "detail": club, "value": wins}
            if base_tid > 0:
                row_out["teamId"] = base_tid
                row_out["clubImage"] = club_asset_url(base_tid)
            items.append(row_out)
    return {"ok": True, "items": items}


def _vscom_player_metrics(db: Any, metric: str, col: str, top_n: int) -> list[dict[str, Any]]:
    rows = db._conn.execute(
        f"""
        SELECT mp.gameplayer_id, mp.{col} AS cnt,
               COALESCE(NULLIF(TRIM(m.team_name), ''), p.name) AS club_name,
               COALESCE(m.base_team_id, 0) AS base_team_id
          FROM myclub_players mp
          JOIN players p ON p.pid = mp.pid
          LEFT JOIN myclub_profiles m ON m.pid = mp.pid
         WHERE mp.{col} > 0
         ORDER BY mp.{col} DESC, mp.pid ASC, mp.gameplayer_id ASC
         LIMIT ?
        """,
        (top_n,),
    ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        gpid = int(r["gameplayer_id"])
        tid = int(r["base_team_id"] or 0)
        item: dict[str, Any] = {
            "metric": metric,
            "name": str(get_player_summary(gpid)["name"]),
            "detail": str(r["club_name"] or "").strip() or "Unknown",
            "value": int(r["cnt"]),
            "playerId": gpid,
            "image": player_asset_url(gpid),
        }
        if tid > 0:
            item["teamId"] = tid
            item["clubImage"] = club_asset_url(tid)
        out.append(item)
    return out


def build_myclub_vscom_payload(db: Any, *, limit: int = DEFAULT_MYCLUB_LIMIT) -> dict[str, Any]:
    top_n = _clamp(limit, DEFAULT_MYCLUB_LIMIT, MAX_RANKING_LIMIT)
    items: list[dict[str, Any]] = []
    for r in db._conn.execute(
        """
        SELECT s.goal, COALESCE(NULLIF(TRIM(m.team_name), ''), p.name) AS club_name,
               COALESCE(m.base_team_id, 0) AS base_team_id, p.name AS mgr_name
          FROM myclub_vscom_state s
          JOIN players p ON p.pid = s.pid
          LEFT JOIN myclub_profiles m ON m.pid = s.pid
         WHERE s.goal > 0
         ORDER BY s.goal DESC, s.pid ASC
         LIMIT ?
        """,
        (top_n,),
    ).fetchall():
        tid = int(r["base_team_id"] or 0)
        row_out: dict[str, Any] = {
            "metric": "teamGoals",
            "name": str(r["club_name"] or "").strip() or "Unknown",
            "detail": str(r["mgr_name"] or "").strip() or "Unknown",
            "value": int(r["goal"]),
        }
        if tid > 0:
            row_out["teamId"] = tid
            row_out["image"] = club_asset_url(tid)
        items.append(row_out)
    items.extend(_vscom_player_metrics(db, "scorers", "goals", top_n))
    items.extend(_vscom_player_metrics(db, "assists", "assists", top_n))
    for r in db._conn.execute(
        """
        SELECT s.win_num, COALESCE(NULLIF(TRIM(m.team_name), ''), p.name) AS club_name,
               COALESCE(m.base_team_id, 0) AS base_team_id, p.name AS mgr_name
          FROM myclub_vscom_state s
          JOIN players p ON p.pid = s.pid
          LEFT JOIN myclub_profiles m ON m.pid = s.pid
         WHERE s.win_num > 0
         ORDER BY s.win_num DESC, s.pid ASC
         LIMIT ?
        """,
        (top_n,),
    ).fetchall():
        tid = int(r["base_team_id"] or 0)
        row_out = {
            "metric": "wins",
            "name": str(r["mgr_name"] or "").strip() or "Unknown",
            "detail": str(r["club_name"] or "").strip() or "Unknown",
            "value": int(r["win_num"]),
        }
        if tid > 0:
            row_out["teamId"] = tid
            row_out["clubImage"] = club_asset_url(tid)
        items.append(row_out)
    return {"ok": True, "items": items}
