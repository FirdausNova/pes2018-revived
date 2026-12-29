"""Authenticated player payload builders for /api/web/v1/me/{profile,stats}."""

from __future__ import annotations

import sqlite3
from typing import Any

from ..player_name import is_player_name_taken
from .web_api_public import iso_utc

VALID_MATCH_CATEGORIES: frozenset[str] = frozenset(
    {"ALL", "RANK", "MYCLUB", "MYCLUB_COM", "MYCLUB_SIM", "MYCLUB_RANK"}
)


def build_profile_payload(db: Any, tcp_server: Any | None, account_id: int, pid: int) -> dict[str, Any] | None:
    acc = db.get_account_by_id(account_id)
    player = db.get_player_by_pid(pid)
    if acc is None or player is None or player.account_id != acc.id:
        return None
    mc_row = db._conn.execute(
        """
        SELECT m.team_name, m.team_name_short, m.base_team_id, m.progress_status, m.gp, m.pes_point,
               COALESCE(e.hometown_nation_id, 0) AS hometown_nation_id,
               COALESCE(e.hometown_label, '') AS hometown_label,
               COALESCE(e.hometown_name, '') AS hometown_name
          FROM myclub_profiles m
          LEFT JOIN myclub_profile_extras e ON e.pid = m.pid
         WHERE m.pid = ?
        """,
        (int(pid),),
    ).fetchone()
    myclub = (
        {
            "team_name": str(mc_row["team_name"] or ""),
            "team_name_short": str(mc_row["team_name_short"] or ""),
            "base_team_id": int(mc_row["base_team_id"] or 0),
            "progress_status": str(mc_row["progress_status"] or ""),
            "gp": int(mc_row["gp"] or 0),
            "pes_point": int(mc_row["pes_point"] or 0),
            "hometown_nation_id": int(mc_row["hometown_nation_id"] or 0),
            "hometown_label": str(mc_row["hometown_label"] or ""),
            "hometown_name": str(mc_row["hometown_name"] or ""),
        }
        if mc_row is not None
        else None
    )
    sessions = tcp_server.list_active_sessions() if tcp_server is not None else []
    is_online = any(s.get("current_pid") == pid for s in sessions)
    pp = db.get_profile_avatar_for_account(acc.id) if hasattr(db, "get_profile_avatar_for_account") else None
    return {
        "ok": True,
        "profile": {
            "pid": player.pid,
            "account_id": acc.id,
            "steam_id": acc.steam_id,
            "name": player.name,
            "role": acc.role,
            "has_password": acc.has_password,
            "avatar_url": pp["url"] if pp else None,
            "language": acc.language,
            "rating": player.rating,
            "division": player.division,
            "point": player.point,
            "manner": player.manner,
            "disconnect_rate": player.disconnect_rate,
            "favorite_team": player.favorite_team,
            "favorite_player": player.favorite_player,
            "intro": player.intro,
            "gp": player.gp,
            "pes_point": player.pes_point,
            "has_avatar": bool(player.avatar_data),
            "avatar_md5": player.avatar_md5,
            "is_online": is_online,
            "created_at": iso_utc(player.created_at),
            "last_login_at": iso_utc(acc.last_login_at),
            "myclub": myclub,
        },
    }


def _format_online_div_row(row: Any) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "season_no": int(row["season_no"]),
        "division": int(row["division"]),
        "season_points": int(row["season_points"]),
        "matches_played": int(row["matches_played"]),
        "win_count": int(row["win_count"]),
        "draw_count": int(row["draw_count"]),
        "lose_count": int(row["lose_count"]),
        "updated_at": iso_utc(int(row["updated_at"])),
    }


def _format_myclub_div_row(row: Any) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "season_no": int(row["season_no"]),
        "division": int(row["division"]),
        "season_points": int(row["season_points"]),
        "matches_played": int(row["matches_played"]),
        "win_num": int(row["win_num"]),
        "draw_num": int(row["draw_num"]),
        "lose_num": int(row["lose_num"]),
        "cont_win": int(row["cont_win"]),
        "cont_win_max": int(row["cont_win_max"]),
        "rating": int(row["rating"]),
        "updated_at": iso_utc(int(row["updated_at"])),
    }


def _format_vscom_row(row: Any) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "cpu_level": str(row["cpu_level"]),
        "match_num": int(row["match_num"]),
        "win_num": int(row["win_num"]),
        "draw_num": int(row["draw_num"]),
        "lose_num": int(row["lose_num"]),
        "cont_win_num": int(row["cont_win_num"]),
        "cont_win_max_num": int(row["cont_win_max"]),
        "goal": int(row["goal"]),
        "lost_goal": int(row["lost_goal"]),
    }


def _format_recent_match(m: Any, pid: int) -> dict[str, Any]:
    is_home = m.home_pid == pid
    old_rat = m.home_old_rating if is_home else m.away_old_rating
    new_rat = m.home_new_rating if is_home else m.away_new_rating
    return {
        "id": m.id,
        "match_id": m.match_id,
        "played_at": iso_utc(m.played_at),
        "match_category": m.match_category,
        "side": "HOME" if is_home else "AWAY",
        "opponent_name": m.away_name if is_home else m.home_name,
        "home_team_id": m.home_team_id,
        "away_team_id": m.away_team_id,
        "home_score": m.home_score,
        "away_score": m.away_score,
        "home_pk": m.home_pk,
        "away_pk": m.away_pk,
        "winner_side": m.winner_side,
        "gameend_reason": m.gameend_reason,
        "old_rating": old_rat,
        "new_rating": new_rat,
        "rating_delta": new_rat - old_rat,
    }


def build_stats_payload(db: Any, pid: int, *, limit: int = 20, category: str = "ALL") -> dict[str, Any] | None:
    player = db.get_player_by_pid(pid)
    if player is None:
        return None
    div_row = db._conn.execute("SELECT * FROM division_seasons WHERE pid = ?", (int(pid),)).fetchone()
    mc_pvp = db._conn.execute(
        "SELECT * FROM myclub_division_seasons WHERE pid = ? AND is_coach = 0", (int(pid),)
    ).fetchone()
    mc_sim = db._conn.execute(
        "SELECT * FROM myclub_division_seasons WHERE pid = ? AND is_coach = 1", (int(pid),)
    ).fetchone()
    vs_row = db._conn.execute("SELECT * FROM myclub_vscom_state WHERE pid = ?", (int(pid),)).fetchone()
    pos_items, avg_total, total_games = db.get_position_ratings(pid)
    matches = db.get_match_history(pid, game_res_type=category, limit=limit)
    return {
        "ok": True,
        "pid": player.pid,
        "overall": {
            "match_num": player.match_num,
            "win_num": player.win_num,
            "draw_num": player.draw_num,
            "lose_num": player.lose_num,
            "cont_win_num": player.cont_win_num,
            "cont_win_max_num": player.cont_win_max_num,
            "goal": player.goal,
            "lost_goal": player.lost_goal,
            "rating": player.rating,
            "division": player.division,
            "point": player.point,
            "manner": player.manner,
            "disconnect_rate": player.disconnect_rate,
        },
        "online_divisions": _format_online_div_row(div_row),
        "myclub_divisions": {
            "pvp": _format_myclub_div_row(mc_pvp),
            "sim": _format_myclub_div_row(mc_sim),
        },
        "myclub_vscom": _format_vscom_row(vs_row),
        "teamplay_positions": {
            "total_average_rating": avg_total,
            "total_games": total_games,
            "positions": [
                {"position": p["position"], "average_rating": p["rating"], "game_count": p["game_count"]}
                for p in pos_items
            ],
        },
        "recent_matches": [_format_recent_match(m, pid) for m in matches],
    }


def rename_web_player(
    db: Any, account_id: int, pid: int, clean_name: str
) -> tuple[int, dict[str, Any]]:
    """Atomically update `players.name` for the authenticated player (never rewrites match history)."""
    pid_i = int(pid)
    acc_i = int(account_id)
    try:
        with db._conn:
            row = db._conn.execute(
                "SELECT pid, account_id, name FROM players WHERE pid = ?", (pid_i,)
            ).fetchone()
            if row is None or int(row["account_id"]) != acc_i:
                return 404, {"ok": False, "error": {"code": "PLAYER_NOT_FOUND", "message": "Player record not found."}}
            previous_name = str(row["name"])
            if clean_name == previous_name:
                return 200, {
                    "ok": True,
                    "pid": pid_i,
                    "previous_name": previous_name,
                    "name": previous_name,
                    "changed": False,
                }
            if is_player_name_taken(db._conn, clean_name, exclude_pid=pid_i):
                return 409, {"ok": False, "error": {"code": "NAME_TAKEN", "message": "Player name is already taken."}}
            db._conn.execute("UPDATE players SET name = ? WHERE pid = ?", (clean_name, pid_i))
    except sqlite3.IntegrityError:
        return 409, {"ok": False, "error": {"code": "NAME_TAKEN", "message": "Player name is already taken."}}
    return 200, {
        "ok": True,
        "pid": pid_i,
        "previous_name": previous_name,
        "name": clean_name,
        "changed": True,
    }
