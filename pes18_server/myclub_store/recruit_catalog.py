"""Runtime recruitment catalog state bridging optional local CPK scanner and DP4 fallback."""

from __future__ import annotations

from typing import Any

from .player_params import clear_player_params_map, get_player_params_csv
from .recruit_pool import (
    MARKET_COACHES,
    PLAYER_COST_BY_ID,
    PLAYER_DEFAULT_OVR_BY_ID,
    RARITY_DEFAULT_OVR,
    RARITY_PLAYER_COST,
    RECRUIT_PLAYERS,
    RecruitPlayer,
)

_ACTIVE_PLAYERS: tuple[RecruitPlayer, ...] = RECRUIT_PLAYERS
_ACTIVE_BY_ID: dict[int, RecruitPlayer] = {p.gameplayer_id: p for p in RECRUIT_PLAYERS}
_ACTIVE_OVR_BY_ID: dict[int, int] = dict(PLAYER_DEFAULT_OVR_BY_ID)
_ACTIVE_COST_BY_ID: dict[int, int] = dict(PLAYER_COST_BY_ID)
_ACTIVE_TEAMS: dict[int, str] = {}
_ACTIVE_NATIONS: dict[int, str] = {}
_ACTIVE_SOURCE: str = "Built-in DP4 Curated Pool (87 players)"
_ACTIVE_COACH_COUNT: int = len(MARKET_COACHES)
_ACTIVE_COACH_IDS: frozenset[int] = frozenset()


def get_active_recruit_players() -> tuple[RecruitPlayer, ...]:
    return _ACTIVE_PLAYERS


def get_active_coach_ids() -> frozenset[int]:
    return _ACTIVE_COACH_IDS


def get_player_default_ovr(gameplayer_id: int) -> int:
    return _ACTIVE_OVR_BY_ID.get(int(gameplayer_id), 65)


def get_player_cost(gameplayer_id: int) -> int:
    return _ACTIVE_COST_BY_ID.get(int(gameplayer_id), 10)


def get_team_name(team_id: int) -> str:
    tid = int(team_id)
    if tid <= 0:
        return "Free Agent"
    return _ACTIVE_TEAMS.get(tid, f"Club #{tid}")


def get_nation_name(nation_id: int) -> str:
    nid = int(nation_id)
    if nid <= 0:
        return ""
    return _ACTIVE_NATIONS.get(nid, f"Nation #{nid}")


def get_player_summary(gameplayer_id: int) -> dict[str, Any]:
    pid = int(gameplayer_id)
    p = _ACTIVE_BY_ID.get(pid)
    if p is None:
        return {"id": pid, "name": f"Player #{pid}", "ovr": 65, "rarity": 0, "pos": "?", "team_id": 0, "team_name": ""}
    ovr = p.ovr if p.ovr > 0 else RARITY_DEFAULT_OVR[max(0, min(4, p.rarity))]
    return {
        "id": p.gameplayer_id,
        "name": p.name or f"Player #{p.gameplayer_id}",
        "ovr": ovr,
        "rarity": p.rarity,
        "pos": p.pos_group,
        "team_id": p.team_id,
        "team_name": get_team_name(p.team_id) if p.team_id > 0 else "",
        "nation_name": get_nation_name(p.nation_id),
        "is_legend": p.is_legend,
    }


def list_catalog_teams(query: str = "", limit: int = 40) -> list[dict[str, Any]]:
    """Search active clubs (with player counts) sorted by count desc then name."""
    counts: dict[int, int] = {}
    for p in _ACTIVE_PLAYERS:
        if p.team_id > 0:
            counts[p.team_id] = counts.get(p.team_id, 0) + 1
    q = query.strip().lower()
    items: list[dict[str, Any]] = []
    for tid, cnt in counts.items():
        name = get_team_name(tid)
        if q and q not in name.lower() and q != str(tid):
            continue
        items.append({"id": tid, "name": name, "count": cnt})
    items.sort(key=lambda x: (-x["count"], x["name"]))
    return items[: max(1, min(200, limit))]


def list_catalog_nations(query: str = "", limit: int = 250) -> list[dict[str, Any]]:
    """Return active nations sorted alphabetically with player counts."""
    counts: dict[int, int] = {}
    for p in _ACTIVE_PLAYERS:
        if p.nation_id > 0:
            counts[p.nation_id] = counts.get(p.nation_id, 0) + 1
    q = query.strip().lower()
    items: list[dict[str, Any]] = []
    for nid, cnt in counts.items():
        name = get_nation_name(nid)
        if q and q not in name.lower() and q != str(nid):
            continue
        items.append({"id": nid, "name": name, "count": cnt})
    items.sort(key=lambda x: x["name"])
    return items[: max(1, min(300, limit))]


def search_catalog_players(
    query: str = "",
    rarity: int | None = None,
    team_id: int = 0,
    pos_group: str = "",
    limit: int = 30,
) -> list[dict[str, Any]]:
    """Fast substring search across active players sorted by OVR descending."""
    q = query.strip().lower()
    pos_f = pos_group.strip().upper()
    hits: list[RecruitPlayer] = []
    for p in _ACTIVE_PLAYERS:
        if rarity is not None and p.rarity != rarity:
            continue
        if team_id > 0 and p.team_id != team_id:
            continue
        if pos_f and pos_f != "ALL" and p.pos_group != pos_f:
            continue
        if q:
            pname = (p.name or f"player #{p.gameplayer_id}").lower()
            tname = _ACTIVE_TEAMS.get(p.team_id, "").lower()
            if q not in pname and q not in tname and q != str(p.gameplayer_id):
                continue
        hits.append(p)
    hits.sort(key=lambda x: (x.rarity, x.ovr, -x.gameplayer_id), reverse=True)
    return [get_player_summary(p.gameplayer_id) for p in hits[: max(1, min(100, limit))]]


def get_catalog_status() -> dict[str, Any]:
    counts = [0, 0, 0, 0, 0]
    legend_cnt = 0
    for p in _ACTIVE_PLAYERS:
        counts[max(0, min(4, p.rarity))] += 1
        if p.is_legend:
            legend_cnt += 1
    return {
        "source": _ACTIVE_SOURCE,
        "player_count": len(_ACTIVE_PLAYERS),
        "regular_count": len(_ACTIVE_PLAYERS) - legend_cnt,
        "legend_count": legend_cnt,
        "coach_count": _ACTIVE_COACH_COUNT,
        "club_count": len(_ACTIVE_TEAMS),
        "nation_count": len(_ACTIVE_NATIONS),
        "rarity_counts": counts,
    }


def activate_local_cpk_catalog(pes_game_dir: str | None = None) -> dict[str, Any]:
    """Scan local SmokePatch/DP4 CPK if available and activate full player/club/nation pool."""
    global _ACTIVE_PLAYERS, _ACTIVE_BY_ID, _ACTIVE_OVR_BY_ID, _ACTIVE_COST_BY_ID
    global _ACTIVE_TEAMS, _ACTIVE_NATIONS, _ACTIVE_SOURCE, _ACTIVE_COACH_COUNT, _ACTIVE_COACH_IDS
    from .cpk_scanner import resolve_local_cpk_path, scan_local_cpk_players

    cpk_path = resolve_local_cpk_path(pes_game_dir)
    if cpk_path is None:
        return get_catalog_status()
    rows, coach_ids, teams_by_id, nations_by_id = scan_local_cpk_players(cpk_path)
    if not rows:
        return get_catalog_status()
    loaded = tuple(
        RecruitPlayer(
            gameplayer_id=int(r["gameplayer_id"]),
            rarity=int(r["rarity"]),
            pos_group=str(r["pos_group"]),
            pos_skill=str(r["pos_skill"]),
            league_skill=str(r["league_skill"]),
            region_skill=str(r["region_skill"]),
            team_id=int(r["team_id"]),
            nation_id=int(r["nation_id"]),
            ovr=int(r["ovr"]),
            name=str(r.get("name") or ""),
            is_legend=bool(r.get("is_legend")),
        )
        for r in rows
    )
    _ACTIVE_PLAYERS = loaded
    _ACTIVE_BY_ID = {p.gameplayer_id: p for p in loaded}
    _ACTIVE_OVR_BY_ID = {p.gameplayer_id: p.ovr for p in loaded}
    _ACTIVE_COST_BY_ID = {p.gameplayer_id: RARITY_PLAYER_COST[max(0, min(4, p.rarity))] for p in loaded}
    _ACTIVE_TEAMS = dict(teams_by_id)
    _ACTIVE_NATIONS = dict(nations_by_id)
    label = "Official PES 2018 CPK" if cpk_path.name.lower().startswith(("dt80_", "dt10_")) else "Custom Patch CPK"
    _ACTIVE_SOURCE = f"{label} ({cpk_path.name})"
    _ACTIVE_COACH_IDS = frozenset(int(c) for c in coach_ids)
    _ACTIVE_COACH_COUNT = len(coach_ids) or len(MARKET_COACHES)
    return get_catalog_status()


def reset_recruit_catalog_to_builtin() -> None:
    """Restore deterministic built-in 87-player fallback pool (used in tests)."""
    global _ACTIVE_PLAYERS, _ACTIVE_BY_ID, _ACTIVE_OVR_BY_ID, _ACTIVE_COST_BY_ID
    global _ACTIVE_TEAMS, _ACTIVE_NATIONS, _ACTIVE_SOURCE, _ACTIVE_COACH_COUNT, _ACTIVE_COACH_IDS
    _ACTIVE_PLAYERS = RECRUIT_PLAYERS
    _ACTIVE_BY_ID = {p.gameplayer_id: p for p in RECRUIT_PLAYERS}
    _ACTIVE_OVR_BY_ID = dict(PLAYER_DEFAULT_OVR_BY_ID)
    _ACTIVE_COST_BY_ID = dict(PLAYER_COST_BY_ID)
    _ACTIVE_TEAMS = {}
    _ACTIVE_NATIONS = {}
    _ACTIVE_SOURCE = "Built-in DP4 Curated Pool (87 players)"
    _ACTIVE_COACH_COUNT = len(MARKET_COACHES)
    _ACTIVE_COACH_IDS = frozenset()
    clear_player_params_map()
