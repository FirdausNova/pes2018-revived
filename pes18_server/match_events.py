"""In-match goal & phase telemetry tracking, deduplication, and minute estimation.

Verified against PES2018.exe (Patch 1.05.00):
- CMD_ADD_SCORE (sub_141DC7850 / sub_147D97570 / sub_1419E2C00):
  goal_side = scoring/benefiting team ("HOME"/"AWAY"),
  goal_gameplayer_id = footballer DB ID (int, matches recruit_catalog),
  goal_player_side = team of footballer who touched the ball in,
  goal_player_pid = online user server PID (0 if COM; never exposed in public API),
  own goal iff goal_side != goal_player_side (sub_14095CF60 @ 0x14095d105),
  assist_* = default enum 0 ("HOME") when no assist; assist exists iff assist_gameplayer_id > 0,
  gtimer = monotonic 60 Hz simulation frame counter ([match_state+0x1184], sub_140973EB0).
- CMD_CHANGE_GAMEPHASE (sub_1402B8760 / sub_141DC7850):
  emits exact 15-minute checkpoints (1ST, 1ST_15MIN, 1ST_30MIN, BREAK1, 2ND, 2ND_15MIN,
  2ND_30MIN, BREAK2, EX1ST, BREAK3, EX2ND, BREAK4, PK, END) with gtimer.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .msgpack_codec import unpackb
from .myclub_store.recruit_catalog import get_player_summary

GOAL_DEDUPE_TICK_TOLERANCE = 2
DEFAULT_GAMETIME_MINUTES = 10

TRACKED_PHASES: frozenset[str] = frozenset(
    {
        "1ST",
        "1ST_15MIN",
        "1ST_30MIN",
        "BREAK1",
        "2ND",
        "2ND_15MIN",
        "2ND_30MIN",
        "BREAK2",
        "EX1ST",
        "BREAK3",
        "EX2ND",
        "BREAK4",
        "PK",
        "END",
    }
)

_PERIOD_SPECS: tuple[tuple[str, int, int, tuple[tuple[str, int], ...], str], ...] = (
    ("1ST", 1, 45, (("1ST", 0), ("1ST_15MIN", 15), ("1ST_30MIN", 30)), "BREAK1"),
    ("2ND", 46, 90, (("2ND", 45), ("2ND_15MIN", 60), ("2ND_30MIN", 75)), "BREAK2"),
    ("EX1ST", 91, 105, (("EX1ST", 90),), "BREAK3"),
    ("EX2ND", 106, 120, (("EX2ND", 105),), "BREAK4"),
)

_PHASE_TO_PERIOD: dict[str, str] = {
    "1ST": "1ST",
    "1ST_15MIN": "1ST",
    "1ST_30MIN": "1ST",
    "BREAK1": "1ST",
    "2ND": "2ND",
    "2ND_15MIN": "2ND",
    "2ND_30MIN": "2ND",
    "BREAK2": "2ND",
    "EX1ST": "EX1ST",
    "BREAK3": "EX1ST",
    "EX2ND": "EX2ND",
    "BREAK4": "EX2ND",
}


@dataclass
class GoalTelemetry:
    """Deduplicated in-match goal event captured from CMD_ADD_SCORE."""

    gtimer: int
    side: str
    goal_gameplayer_id: int = 0
    goal_player_side: str = ""
    assist_gameplayer_id: int = 0
    assist_player_side: str = ""
    phase: str = ""


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _norm_side(value: Any) -> str:
    s = str(value or "").strip().upper()
    return s if s in ("HOME", "AWAY") else ""


def _latest_room_phase(rm: Any) -> str:
    timers: dict[str, int] = getattr(rm, "phase_timers", {}) or {}
    if timers:
        return max(timers.items(), key=lambda kv: kv[1])[0]
    for p in getattr(rm, "phases", {}).values():
        up = str(p or "").upper()
        if up in _PHASE_TO_PERIOD:
            return up
    return ""


def record_room_phase(rm: Any, phase: str, gtimer: Any) -> None:
    """Record a CMD_CHANGE_GAMEPHASE checkpoint and shootout boundary on a room."""
    p = str(phase or "").strip().upper()
    t = _safe_int(gtimer, -1)
    if p == "PK":
        pk_t = max(0, t) if t >= 0 else 0
        if rm.shootout_gtimer is None or pk_t < rm.shootout_gtimer:
            rm.shootout_gtimer = pk_t
    if p not in TRACKED_PHASES or t < 0:
        return
    timers = getattr(rm, "phase_timers", None)
    if timers is None:
        return
    prev = timers.get(p)
    if prev is None or t < prev:
        timers[p] = t


def _has_near_goal(bucket: set[tuple[int, str]], gtimer: int, side: str) -> bool:
    return any(s == side and abs(t - gtimer) <= GOAL_DEDUPE_TICK_TOLERANCE for t, s in bucket)


def record_room_goal(rm: Any, req: dict[str, Any]) -> bool:
    """Record a CMD_ADD_SCORE packet with 1-2 tick peer deduplication.

    Returns True if a new goal (regular or PK) was recorded, False if deduplicated/ignored.
    """
    side = _norm_side(req.get("goal_side"))
    if not side:
        return False
    gtimer = max(0, _safe_int(req.get("gtimer"), 0))
    is_pk = rm.shootout_gtimer is not None and gtimer >= rm.shootout_gtimer
    if is_pk:
        if _has_near_goal(rm.pk_goals, gtimer, side):
            return False
        rm.pk_goals.add((gtimer, side))
        return True

    goal_gpid = max(0, _safe_int(req.get("goal_gameplayer_id"), 0))
    goal_player_side = _norm_side(req.get("goal_player_side"))
    assist_gpid = max(0, _safe_int(req.get("assist_gameplayer_id"), 0))
    # PES2018.exe leaves assist_player_side='HOME' (enum 0) when assist_gameplayer_id == 0.
    assist_player_side = _norm_side(req.get("assist_player_side")) if assist_gpid > 0 else ""
    active_phase = _latest_room_phase(rm)

    events: list[GoalTelemetry] | None = getattr(rm, "goal_events", None)
    if events is not None:
        for ev in events:
            if ev.side == side and abs(ev.gtimer - gtimer) <= GOAL_DEDUPE_TICK_TOLERANCE:
                if ev.goal_gameplayer_id <= 0 and goal_gpid > 0:
                    ev.goal_gameplayer_id = goal_gpid
                if not ev.goal_player_side and goal_player_side:
                    ev.goal_player_side = goal_player_side
                if ev.assist_gameplayer_id <= 0 and assist_gpid > 0:
                    ev.assist_gameplayer_id = assist_gpid
                    ev.assist_player_side = assist_player_side
                if not ev.phase and active_phase:
                    ev.phase = active_phase
                return False

    if _has_near_goal(rm.goals, gtimer, side):
        return False
    rm.goals.add((gtimer, side))
    if events is not None:
        events.append(
            GoalTelemetry(
                gtimer=gtimer,
                side=side,
                goal_gameplayer_id=goal_gpid,
                goal_player_side=goal_player_side or side,
                assist_gameplayer_id=assist_gpid,
                assist_player_side=assist_player_side,
                phase=active_phase,
            )
        )
    return True


def resolve_footballer_name(gameplayer_id: int, *, is_own_goal: bool = False) -> str:
    """Resolve a real footballer name from the active CPK/DP4 catalog, or '' if unknown."""
    gpid = int(gameplayer_id or 0)
    if gpid <= 0:
        return ""
    summary = get_player_summary(gpid)
    name = str(summary.get("name") or "").strip()
    if not name or name == f"Player #{gpid}":
        return ""
    return f"{name} (OG)" if is_own_goal else name


def extract_room_gametime(rm: Any) -> int:
    """Extract configured match length (minutes) from room gameenv_bytes, defaulting to 10."""
    raw = getattr(rm, "gameenv_bytes", b"")
    if isinstance(raw, (bytes, bytearray)) and raw:
        try:
            env = unpackb(bytes(raw))
            if isinstance(env, dict):
                gt = _safe_int(env.get("gametime"), DEFAULT_GAMETIME_MINUTES)
                if 1 <= gt <= 60:
                    return gt
        except Exception:
            pass
    return DEFAULT_GAMETIME_MINUTES


def _observed_ticks_per_minute(phase_timers: dict[str, int]) -> float | None:
    """Estimate gtimer ticks per match-minute from exact 15-minute checkpoint spans."""
    spans: list[tuple[str, str, float]] = [
        ("1ST", "1ST_30MIN", 30.0),
        ("1ST", "1ST_15MIN", 15.0),
        ("1ST_15MIN", "1ST_30MIN", 15.0),
        ("2ND", "2ND_30MIN", 30.0),
        ("2ND", "2ND_15MIN", 15.0),
        ("2ND_15MIN", "2ND_30MIN", 15.0),
    ]
    total_ticks = 0.0
    total_mins = 0.0
    for a, b, mins in spans:
        if a in phase_timers and b in phase_timers and phase_timers[b] > phase_timers[a]:
            if (a, b) in (("1ST", "1ST_15MIN"), ("1ST_15MIN", "1ST_30MIN")) and (
                "1ST" in phase_timers and "1ST_30MIN" in phase_timers
            ):
                continue
            if (a, b) in (("2ND", "2ND_15MIN"), ("2ND_15MIN", "2ND_30MIN")) and (
                "2ND" in phase_timers and "2ND_30MIN" in phase_timers
            ):
                continue
            total_ticks += float(phase_timers[b] - phase_timers[a])
            total_mins += mins
    return (total_ticks / total_mins) if total_mins > 0 else None


def _select_period(gtimer: int, phase_timers: dict[str, int], goal_phase: str) -> str:
    """Determine which match period (1ST/2ND/EX1ST/EX2ND) a goal gtimer belongs to."""
    boundaries = (
        ("EX2ND", ("EX2ND",), "BREAK3"),
        ("EX1ST", ("EX1ST",), "BREAK2"),
        ("2ND", ("2ND", "2ND_15MIN", "2ND_30MIN"), "BREAK1"),
    )
    for period, starts, prev_break in boundaries:
        start_ts = [phase_timers[k] for k in starts if k in phase_timers]
        if start_ts and gtimer >= min(start_ts):
            return period
        if prev_break in phase_timers and gtimer > phase_timers[prev_break]:
            return period
    mapped = _PHASE_TO_PERIOD.get(str(goal_phase or "").upper())
    return mapped or "1ST"


def estimate_goal_minute(
    gtimer: int,
    phase_timers: dict[str, int],
    *,
    goal_phase: str = "",
    gametime: int = DEFAULT_GAMETIME_MINUTES,
) -> int:
    """Estimate match minute from gtimer + CMD_CHANGE_GAMEPHASE anchors.

    Never emits stoppage 'added'; clamps estimates to 45 / 90 / 105 / 120.
    """
    period = _select_period(gtimer, phase_timers, goal_phase)
    spec = next(s for s in _PERIOD_SPECS if s[0] == period)
    _, p_min, p_max, checkpoints, break_key = spec
    fallback_rate = max(1.0, float(max(1, gametime)) * 40.0)
    obs_rate = _observed_ticks_per_minute(phase_timers)

    anchors = [(phase_timers[k], m) for k, m in checkpoints if k in phase_timers]
    anchors.sort(key=lambda item: item[0])

    if not anchors:
        if break_key in phase_timers and phase_timers[break_key] > 0:
            est = p_max - (phase_timers[break_key] - gtimer) / (obs_rate or fallback_rate)
            return max(p_min, min(p_max, int(round(est))))
        est = (gtimer / (obs_rate or fallback_rate)) if gtimer > 0 else float(p_min)
        return max(p_min, min(p_max, int(round(est))))

    if gtimer <= anchors[0][0]:
        return max(p_min, min(p_max, anchors[0][1] or p_min))

    for (t0, m0), (t1, m1) in zip(anchors, anchors[1:]):
        if gtimer <= t1 and t1 > t0:
            est = m0 + ((gtimer - t0) / float(t1 - t0)) * float(m1 - m0)
            return max(p_min, min(m1, int(round(est))))

    last_t, last_m = anchors[-1]
    remaining_mins = float(max(1, p_max - last_m))
    break_t = phase_timers.get(break_key)
    if break_t is not None and break_t > last_t:
        span_rate = float(break_t - last_t) / remaining_mins
        rate = min(obs_rate, span_rate) if obs_rate is not None else span_rate
    else:
        rate = obs_rate if obs_rate is not None else fallback_rate
    est = last_m + ((gtimer - last_t) / max(1.0, rate))
    return max(p_min, min(p_max, int(round(est))))


def build_persisted_goal_events(rm: Any) -> list[dict[str, Any]]:
    """Build normalized, ordered non-PK goal records ready for SQLite persistence."""
    raw_events: list[GoalTelemetry] = list(getattr(rm, "goal_events", ()) or ())
    if not raw_events:
        return []
    phase_timers: dict[str, int] = dict(getattr(rm, "phase_timers", {}) or {})
    shootout_t: int | None = getattr(rm, "shootout_gtimer", None)
    if shootout_t is None and "PK" in phase_timers:
        shootout_t = phase_timers["PK"]
    gametime = extract_room_gametime(rm)

    indexed = [
        (idx, ev)
        for idx, ev in enumerate(raw_events)
        if ev.side in ("HOME", "AWAY") and (shootout_t is None or ev.gtimer < shootout_t)
    ]
    indexed.sort(key=lambda item: (item[1].gtimer, item[0]))

    out: list[dict[str, Any]] = []
    for seq, (_, ev) in enumerate(indexed):
        is_og = bool(ev.goal_player_side in ("HOME", "AWAY") and ev.goal_player_side != ev.side)
        minute = estimate_goal_minute(
            ev.gtimer,
            phase_timers,
            goal_phase=ev.phase,
            gametime=gametime,
        )
        assist_gpid = int(ev.assist_gameplayer_id or 0)
        out.append(
            {
                "seq": seq,
                "side": ev.side,
                "minute": minute,
                "gtimer": int(ev.gtimer),
                "goal_gameplayer_id": int(ev.goal_gameplayer_id or 0),
                "goal_player_side": ev.goal_player_side or ev.side,
                "is_own_goal": 1 if is_og else 0,
                "player_name": resolve_footballer_name(ev.goal_gameplayer_id, is_own_goal=is_og),
                "assist_gameplayer_id": assist_gpid,
                "assist_player_side": ev.assist_player_side if assist_gpid > 0 else "",
                "assist_name": resolve_footballer_name(assist_gpid) if assist_gpid > 0 else "",
            }
        )
    out.sort(key=lambda e: (int(e["minute"]), int(e["seq"])))
    for new_seq, e in enumerate(out):
        e["seq"] = new_seq
    return out
