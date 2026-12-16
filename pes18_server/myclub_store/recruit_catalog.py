"""Runtime recruitment catalog state bridging optional local CPK scanner and DP4 fallback."""

from __future__ import annotations

from typing import Any

from .recruit_pool import (
    MARKET_COACHES,
    PLAYER_COST_BY_ID,
    PLAYER_DEFAULT_OVR_BY_ID,
    RARITY_PLAYER_COST,
    RECRUIT_PLAYERS,
    RecruitPlayer,
)

_ACTIVE_PLAYERS: tuple[RecruitPlayer, ...] = RECRUIT_PLAYERS
_ACTIVE_OVR_BY_ID: dict[int, int] = dict(PLAYER_DEFAULT_OVR_BY_ID)
_ACTIVE_COST_BY_ID: dict[int, int] = dict(PLAYER_COST_BY_ID)
_ACTIVE_SOURCE: str = "Built-in DP4 Curated Pool (87 players)"
_ACTIVE_COACH_COUNT: int = len(MARKET_COACHES)


def get_active_recruit_players() -> tuple[RecruitPlayer, ...]:
    return _ACTIVE_PLAYERS


def get_player_default_ovr(gameplayer_id: int) -> int:
    return _ACTIVE_OVR_BY_ID.get(int(gameplayer_id), 65)


def get_player_cost(gameplayer_id: int) -> int:
    return _ACTIVE_COST_BY_ID.get(int(gameplayer_id), 10)


def get_catalog_status() -> dict[str, Any]:
    counts = [0, 0, 0, 0, 0]
    for p in _ACTIVE_PLAYERS:
        counts[max(0, min(4, p.rarity))] += 1
    return {
        "source": _ACTIVE_SOURCE,
        "player_count": len(_ACTIVE_PLAYERS),
        "coach_count": _ACTIVE_COACH_COUNT,
        "rarity_counts": counts,
    }


def activate_local_cpk_catalog(pes_game_dir: str | None = None) -> dict[str, Any]:
    """Scan local SmokePatch/DP4 CPK if available and activate full player pool; else keep fallback."""
    global _ACTIVE_PLAYERS, _ACTIVE_OVR_BY_ID, _ACTIVE_COST_BY_ID, _ACTIVE_SOURCE, _ACTIVE_COACH_COUNT
    from .cpk_scanner import resolve_local_cpk_path, scan_local_cpk_players

    cpk_path = resolve_local_cpk_path(pes_game_dir)
    if cpk_path is None:
        return get_catalog_status()
    rows, coach_ids = scan_local_cpk_players(cpk_path)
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
        )
        for r in rows
    )
    _ACTIVE_PLAYERS = loaded
    _ACTIVE_OVR_BY_ID = {p.gameplayer_id: p.ovr for p in loaded}
    _ACTIVE_COST_BY_ID = {p.gameplayer_id: RARITY_PLAYER_COST[max(0, min(4, p.rarity))] for p in loaded}
    label = "SmokePatch X20" if "smkdb" in cpk_path.name.lower() else "PES 2018 DP4"
    _ACTIVE_SOURCE = f"{label} ({cpk_path.name})"
    _ACTIVE_COACH_COUNT = len(coach_ids) or len(MARKET_COACHES)
    return get_catalog_status()


def reset_recruit_catalog_to_builtin() -> None:
    """Restore deterministic built-in 87-player fallback pool (used in tests)."""
    global _ACTIVE_PLAYERS, _ACTIVE_OVR_BY_ID, _ACTIVE_COST_BY_ID, _ACTIVE_SOURCE, _ACTIVE_COACH_COUNT
    _ACTIVE_PLAYERS = RECRUIT_PLAYERS
    _ACTIVE_OVR_BY_ID = dict(PLAYER_DEFAULT_OVR_BY_ID)
    _ACTIVE_COST_BY_ID = dict(PLAYER_COST_BY_ID)
    _ACTIVE_SOURCE = "Built-in DP4 Curated Pool (87 players)"
    _ACTIVE_COACH_COUNT = len(MARKET_COACHES)
