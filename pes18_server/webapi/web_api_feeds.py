"""Public read-only feed payload builders for /api/web/v1/{rankings,results,lobbies}."""

from __future__ import annotations

from typing import Any

from .web_api_public import iso_utc

DEFAULT_FEED_LIMIT = 50
MAX_FEED_LIMIT = 100

_MATCH_CATEGORY_DISPLAY: dict[str, str] = {
    "RANK_MATCH": "Online Divisions",
    "OC_RANK": "Online Divisions",
    "FREE_MATCH_1VS1": "Friendly",
    "MYCLUB_RANK": "myClub",
    "MYCLUB_FREE": "myClub",
    "MYCLUB_RANK_SIM": "myClub SIM",
    "MYCLUB_COMPE": "myClub Competition",
    "MYCLUB_COOP": "myClub Co-op",
    "VSCOM": "myClub VS COM",
    "COMPE": "Competition",
    "PES_LEAGUE": "PES LEAGUE",
    "QUICK_MATCH": "Quick Match",
    "OC_QUICK": "Quick Match",
    "TEAM_FREE_MATCH": "Team Play",
    "COOP": "Co-op",
    "ONLINE_COOP": "Co-op",
    "ONLINE_VSCOM_COOP": "Co-op",
    "COOP_CASUAL": "Co-op",
}


def _clamp_limit(limit: int) -> int:
    return max(1, min(MAX_FEED_LIMIT, int(limit or DEFAULT_FEED_LIMIT)))


def club_asset_url(team_id: int) -> str:
    tid = int(team_id or 0)
    return f"/api/web/v1/assets/club/{tid}.png" if tid > 0 else ""


def player_asset_url(gameplayer_id: int) -> str:
    gpid = int(gameplayer_id or 0)
    return f"/api/web/v1/assets/player/{gpid}.png" if gpid > 0 else ""


def mode_display_name(match_category: str) -> str:
    """Map an internal matches.match_category value to a public display label."""
    key = str(match_category or "").strip().upper()
    return _MATCH_CATEGORY_DISPLAY.get(key, "Friendly")


def _resolve_public_player_name(db: Any, stored_name: Any, pid: int) -> str:
    """Resolve a safe public display name without ever exposing numeric PIDs."""
    clean = str(stored_name or "").strip()
    if clean and not (pid > 0 and clean == f"Player{pid}"):
        return clean
    if pid > 0:
        player = db.get_player_by_pid(pid)
        if player is not None and str(player.name or "").strip():
            return str(player.name).strip()
        return "Unknown"
    return "COM"


def build_rankings_payload(db: Any, *, limit: int = DEFAULT_FEED_LIMIT) -> dict[str, Any]:
    cap = _clamp_limit(limit)
    _, ranked = db.get_ranked_players(is_division_ranking=True, limit=cap)
    av_map = (
        db.get_avatar_url_map_for_pids([p.pid for _, p in ranked[:cap]])
        if hasattr(db, "get_avatar_url_map_for_pids") and ranked
        else {}
    )
    items: list[dict[str, Any]] = []
    for rank_no, p in ranked[:cap]:
        item: dict[str, Any] = {
            "rank": int(rank_no),
            "player": str(p.name or "").strip() or "Unknown",
            "division": min(12, max(1, int(p.division))),
            "points": int(p.point),
            "rating": int(p.rating),
        }
        fav = str(getattr(p, "favorite_team", "") or "").strip()
        if fav.isdigit() and int(fav) > 0:
            tid = int(fav)
            item["teamId"] = tid
            item["clubImage"] = club_asset_url(tid)
        if p.pid in av_map:
            item["avatarUrl"] = av_map[p.pid]
        items.append(item)
    return {"ok": True, "items": items}


def _format_public_goal_events(raw_events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Format persisted non-PK goal events for /api/web/v1/results without internal IDs."""
    events: list[dict[str, Any]] = []
    for e in raw_events:
        side = str(e.get("side") or "").upper()
        if side not in ("HOME", "AWAY"):
            continue
        ev: dict[str, Any] = {
            "type": "goal",
            "side": "home" if side == "HOME" else "away",
            "minute": max(0, int(e.get("minute") or 0)),
        }
        pname = str(e.get("player_name") or "").strip()
        if pname:
            ev["player_name"] = pname
        events.append(ev)
    return events


def build_results_payload(db: Any, *, limit: int = DEFAULT_FEED_LIMIT) -> dict[str, Any]:
    cap = _clamp_limit(limit)
    rows = db._conn.execute(
        """
        SELECT id, match_id, played_at, home_pid, away_pid, home_name, away_name,
               home_team_id, away_team_id, home_score, away_score,
               home_pk, away_pk, gameend_reason, match_category
          FROM matches
         ORDER BY played_at DESC, id DESC
         LIMIT ?
        """,
        (cap,),
    ).fetchall()
    events_by_match = (
        db.get_match_goal_events([int(r["id"]) for r in rows])
        if hasattr(db, "get_match_goal_events") and rows
        else {}
    )
    av_map = (
        db.get_avatar_url_map_for_pids(
            {int(r["home_pid"] or 0) for r in rows} | {int(r["away_pid"] or 0) for r in rows}
        )
        if hasattr(db, "get_avatar_url_map_for_pids") and rows
        else {}
    )
    items: list[dict[str, Any]] = []
    for r in rows:
        home_pid = int(r["home_pid"] or 0)
        away_pid = int(r["away_pid"] or 0)
        home_score = int(r["home_score"] or 0)
        away_score = int(r["away_score"] or 0)
        home_pk = int(r["home_pk"] or 0)
        away_pk = int(r["away_pk"] or 0)
        reason = str(r["gameend_reason"] or "NORMAL_END").strip().upper()
        raw_mid = str(r["match_id"] or "").strip()
        public_id = f"m{int(r['id'])}" if (not raw_mid or raw_mid.lower().startswith("vscom_")) else raw_mid
        item: dict[str, Any] = {
            "id": public_id,
            "mode": mode_display_name(str(r["match_category"] or "")),
            "playedAt": iso_utc(int(r["played_at"] or 0)),
            "home": _resolve_public_player_name(db, r["home_name"], home_pid),
            "away": _resolve_public_player_name(db, r["away_name"], away_pid),
            "score": [home_score, away_score],
            "status": "final" if reason == "NORMAL_END" else "interrupted",
        }
        h_tid, a_tid = int(r["home_team_id"] or 0), int(r["away_team_id"] or 0)
        if h_tid > 0:
            item["homeTeamId"] = h_tid
            item["homeLogo"] = club_asset_url(h_tid)
        if a_tid > 0:
            item["awayTeamId"] = a_tid
            item["awayLogo"] = club_asset_url(a_tid)
        if home_pid in av_map:
            item["homeAvatarUrl"] = av_map[home_pid]
        if away_pid in av_map:
            item["awayAvatarUrl"] = av_map[away_pid]
        # Include penalties whenever a shootout took place, even if the match score itself
        # was not a draw (e.g. second leg of a two-legged competition tie).
        if home_pk > 0 or away_pk > 0:
            item["penalties"] = [home_pk, away_pk]
        public_events = _format_public_goal_events(events_by_match.get(int(r["id"]), []))
        if public_events:
            item["events"] = public_events
        items.append(item)
    return {"ok": True, "items": items}


def build_lobbies_payload(cfg: Any, db: Any, *, limit: int = DEFAULT_FEED_LIMIT) -> dict[str, Any]:
    cap = _clamp_limit(limit)
    lobby_types = {
        int(lb.lobby_id): str(lb.lobby_type or "FREE").upper()
        for lb in (getattr(cfg, "lobbies", ()) or ())
    }
    items: list[dict[str, Any]] = []
    for rm in sorted(getattr(db, "rooms", {}).values(), key=lambda r: r.room_id):
        if rm.is_quick_match:
            continue
        ltype = lobby_types.get(int(rm.lobby_id), "FREE")
        if rm.is_multi_lobby or ltype == "MULTI":
            mode = "Team Play"
        elif ltype == "MYCLUB":
            mode = "myClub"
        else:
            mode = "Friendly"
        items.append(
            {
                "id": f"room-{int(rm.room_id)}",
                "name": str(rm.name or "").strip() or f"Room {int(rm.room_id)}",
                "mode": mode,
                "players": len(rm.members),
                "capacity": max(2, int(rm.max_players)),
                "locked": bool(rm.password),
            }
        )
    for crm in sorted(getattr(db, "coop_rooms", {}).values(), key=lambda r: r.room_id):
        items.append(
            {
                "id": f"coop-{int(crm.room_id)}",
                "name": str(crm.room_name or crm.clan_name or "").strip() or f"Co-op {int(crm.room_id)}",
                "mode": "myClub Co-op" if crm.is_myclub_mode else "Co-op",
                "players": len(crm.members),
                "capacity": 3,
                "locked": bool(crm.password),
            }
        )
    return {"ok": True, "items": items[:cap]}
