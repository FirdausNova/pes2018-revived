"""Public read-only live match & competition feed builders plus public feed route table."""

from __future__ import annotations

from typing import Any

from ..myclub_store.recruit_catalog import get_team_name
from .web_api_feeds import (
    DEFAULT_FEED_LIMIT,
    MAX_FEED_LIMIT,
    _resolve_public_player_name,
    build_lobbies_payload,
    build_rankings_payload,
    build_results_payload,
    club_asset_url,
    mode_display_name,
)
from .web_api_public import build_changelog_payload, iso_utc
from .web_api_rankings import (
    DEFAULT_LEADERBOARD_LIMIT,
    DEFAULT_MYCLUB_LIMIT,
    MAX_RANKING_LIMIT,
    _club_info_for_pid,
    build_leaderboards_payload,
    build_myclub_pvp_payload,
    build_myclub_vscom_payload,
)

_PLAYOFF_ROUND_LABELS: dict[str, str] = {
    "1": "Round of 16",
    "2": "Quarter-finals",
    "3": "Semi-finals",
    "4": "Final",
}


def _clamp(val: int, default: int, hi: int) -> int:
    return max(1, min(hi, int(val or default)))


def _room_mode_label(rm: Any, lobby_types: dict[int, str]) -> str:
    if rm.is_quick_match and str(getattr(rm, "matching_type", "") or "").strip():
        return mode_display_name(str(rm.matching_type))
    ltype = lobby_types.get(int(rm.lobby_id), "FREE")
    if rm.is_multi_lobby or ltype == "MULTI":
        return "Team Play"
    if ltype == "MYCLUB":
        return "myClub"
    return "Friendly"


def build_live_payload(cfg: Any, db: Any, *, limit: int = DEFAULT_FEED_LIMIT) -> dict[str, Any]:
    cap = _clamp(limit, DEFAULT_FEED_LIMIT, MAX_FEED_LIMIT)
    lobby_types = {
        int(lb.lobby_id): str(lb.lobby_type or "FREE").upper()
        for lb in (getattr(cfg, "lobbies", ()) or ())
    }
    items: list[dict[str, Any]] = []
    for rm in sorted(getattr(db, "rooms", {}).values(), key=lambda r: r.room_id):
        if rm.state == "WAITING" or rm.verdict_pushed:
            continue
        parts = rm.active_participants()
        if len(parts) < 2:
            continue
        home_pid = next((m for m in parts if rm.side_for_player(m) == "HOME"), rm.owner_pid)
        away_pid = next((m for m in parts if rm.side_for_player(m) == "AWAY" and m != home_pid), 0)
        if not away_pid:
            continue
        mode = _room_mode_label(rm, lobby_types)
        is_mc = mode.startswith("myClub")
        home_name = _club_info_for_pid(db, home_pid)[0] if is_mc else _resolve_public_player_name(db, "", home_pid)
        away_name = _club_info_for_pid(db, away_pid)[0] if is_mc else _resolve_public_player_name(db, "", away_pid)
        entry: dict[str, Any] = {
            "id": f"match-{100000 + int(rm.room_id) * 100 + int(rm.game_no)}",
            "mode": mode,
            "home": home_name,
            "away": away_name,
        }
        h_tid, a_tid = int(rm.teams.get(home_pid, 0) or 0), int(rm.teams.get(away_pid, 0) or 0)
        if h_tid > 0:
            entry["homeTeamId"] = h_tid
            entry["homeLogo"] = club_asset_url(h_tid)
        if a_tid > 0:
            entry["awayTeamId"] = a_tid
            entry["awayLogo"] = club_asset_url(a_tid)
        if not is_mc and hasattr(db, "get_avatar_url_map_for_pids"):
            av_map = db.get_avatar_url_map_for_pids([home_pid, away_pid])
            if home_pid in av_map:
                entry["homeAvatarUrl"] = av_map[home_pid]
            if away_pid in av_map:
                entry["awayAvatarUrl"] = av_map[away_pid]
        if rm.goals:
            entry["score"] = [
                sum(1 for _, s in rm.goals if s == "HOME"),
                sum(1 for _, s in rm.goals if s == "AWAY"),
            ]
        items.append(entry)

    for crm in sorted(getattr(db, "coop_rooms", {}).values(), key=lambda r: r.room_id):
        if crm.is_game != "YES" or crm.verdict_pushed or not crm.members:
            continue
        enemy_tid = int(crm.enemy_team_id or 0)
        entry = {
            "id": f"coop-{200000 + int(crm.room_id) * 100 + int(crm.game_no)}",
            "mode": "myClub Co-op" if crm.is_myclub_mode else "Co-op",
            "home": str(crm.clan_name or crm.room_name or "").strip() or _resolve_public_player_name(db, "", int(crm.owner_pid or 0)),
            "away": get_team_name(enemy_tid) if enemy_tid > 0 else "Opponent",
        }
        if enemy_tid > 0:
            entry["awayTeamId"] = enemy_tid
            entry["awayLogo"] = club_asset_url(enemy_tid)
        if crm.goals:
            entry["score"] = [
                sum(1 for _, s in crm.goals if s == "HOME"),
                sum(1 for _, s in crm.goals if s == "AWAY"),
            ]
        items.append(entry)
    return {"ok": True, "items": items[:cap]}


def _format_comp_match(db: Any, m: dict[str, Any], ts: int | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "home": _resolve_public_player_name(db, m.get("home_name"), int(m.get("home_pid") or 0)),
        "away": _resolve_public_player_name(db, m.get("away_name"), int(m.get("away_pid") or 0)),
    }
    ts_iso = iso_utc(ts) if ts else None
    if ts_iso:
        out["startsAt"] = ts_iso
    if m.get("is_end") == "TRUE" or "played_at" in m:
        hs, as_ = int(m.get("home_score") or 0), int(m.get("away_score") or 0)
        hpk, apk = int(m.get("home_pk") or 0), int(m.get("away_pk") or 0)
        out["score"] = [hs, as_]
        if hpk > 0 or apk > 0:
            out["penalties"] = [hpk, apk]
    return out


def build_competitions_payload(db: Any, *, limit: int = DEFAULT_FEED_LIMIT) -> dict[str, Any]:
    cap = _clamp(limit, DEFAULT_FEED_LIMIT, MAX_FEED_LIMIT)
    comps = db.list_competitions(compe_mode="")[:cap]
    items: list[dict[str, Any]] = []
    for c in comps:
        cid = int(c["compe_id"])
        playoff = db.get_playoff_state(cid)
        pphase = str(playoff.get("phase") or "QUALIFIER").upper()
        if pphase == "FINISHED":
            st, phase_obj = "completed", {"id": "Selesai", "en": "Finished"}
        elif pphase == "PLAYOFF":
            st, phase_obj = "in_progress", {"id": "Babak Gugur", "en": "Playoffs"}
        else:
            st, phase_obj = "open", {"id": "Kualifikasi", "en": "Qualifiers"}
        entry: dict[str, Any] = {
            "id": f"cup-{cid}",
            "name": str(c["compe_name"]),
            "status": st,
            "phase": phase_obj,
        }
        starts = iso_utc(int(c.get("entry_start_time") or 0))
        if starts:
            entry["startsAt"] = starts
        round_ts = int(playoff.get("round_start_time") or 0)
        if pphase == "PLAYOFF" and round_ts > 0:
            next_iso = iso_utc(round_ts)
            if next_iso:
                entry["nextMatch"] = next_iso
        qrows = db._conn.execute(
            """
            SELECT m.*, hp.name AS home_name, ap.name AS away_name
              FROM comp_matches m
              LEFT JOIN players hp ON hp.pid = m.home_pid
              LEFT JOIN players ap ON ap.pid = m.away_pid
             WHERE m.compe_id = ?
             ORDER BY m.id DESC
             LIMIT 20
            """,
            (cid,),
        ).fetchall()
        results_list = [_format_comp_match(db, dict(r), int(r["played_at"] or 0)) for r in qrows]
        rounds_out: list[dict[str, Any]] = []
        bracket = playoff.get("bracket") or {}
        for rkey in ("1", "2", "3", "4"):
            rmatches = [
                _format_comp_match(db, m, round_ts or None)
                for m in (bracket.get("rounds", {}).get(rkey) or [])
                if int(m.get("home_pid") or 0) > 0 and int(m.get("away_pid") or 0) > 0
            ]
            if rmatches:
                rounds_out.append({"round": _PLAYOFF_ROUND_LABELS[rkey], "matches": rmatches})
        if rounds_out:
            entry["playoffs"] = rounds_out
        if results_list:
            entry["results"] = results_list
        items.append(entry)
    return {"ok": True, "items": items}


def get_public_feed_spec(path: str, cfg: Any, db: Any, dlc_store: Any) -> tuple[int, int, Any] | None:
    """Return `(default_limit, max_limit, builder_fn)` for public paginated `/api/web/v1/*` feeds."""
    specs: dict[str, tuple[int, int, Any]] = {
        "/api/web/v1/changelog": (20, 50, lambda n: build_changelog_payload(cfg, db, dlc_store, limit=n)),
        "/api/web/v1/rankings": (DEFAULT_FEED_LIMIT, MAX_FEED_LIMIT, lambda n: build_rankings_payload(db, limit=n)),
        "/api/web/v1/results": (DEFAULT_FEED_LIMIT, MAX_FEED_LIMIT, lambda n: build_results_payload(db, limit=n)),
        "/api/web/v1/lobbies": (DEFAULT_FEED_LIMIT, MAX_FEED_LIMIT, lambda n: build_lobbies_payload(cfg, db, limit=n)),
        "/api/web/v1/live": (DEFAULT_FEED_LIMIT, MAX_FEED_LIMIT, lambda n: build_live_payload(cfg, db, limit=n)),
        "/api/web/v1/competitions": (DEFAULT_FEED_LIMIT, MAX_FEED_LIMIT, lambda n: build_competitions_payload(db, limit=n)),
        "/api/web/v1/leaderboards": (DEFAULT_LEADERBOARD_LIMIT, MAX_RANKING_LIMIT, lambda n: build_leaderboards_payload(db, limit=n)),
        "/api/web/v1/myclub/pvp": (DEFAULT_MYCLUB_LIMIT, MAX_RANKING_LIMIT, lambda n: build_myclub_pvp_payload(db, limit=n)),
        "/api/web/v1/myclub/vscom": (DEFAULT_MYCLUB_LIMIT, MAX_RANKING_LIMIT, lambda n: build_myclub_vscom_payload(db, limit=n)),
    }
    return specs.get(path)
