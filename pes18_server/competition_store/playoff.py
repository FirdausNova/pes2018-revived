"""Knockout / Playoff bracket engine and SQLite state for Online Competitions (COMPLG).

Verified PES 2018 protocol enums & schemas:
  - match_count: MATCH_1 (R16, 8 games), MATCH_2 (QF, 4 games), MATCH_3 (SF, 2 games), MATCH_4 (Final, 1 game)
  - game_result_1..4: is_end is "TRUE"/"FALSE" (sub_140EC3960 @ 0x140EC3A68)
  - my_result / my_last_result (sub_1402B5320): NON, SECOND_ROUND_EXIT, FINAL_ADVANCEMENT, BEST_8, BEST_4, SECOND_PLACE, VICTORY
  - competition status: STARTED (qualifier) -> MATCH_CLOSED (playoff) -> FINISHED (champion crowned)
"""

from __future__ import annotations

import json
import sqlite3
import time
from typing import Any

# Standard 16-player bracket placement (pairs: 1v16, 8v9, 4v13, 5v12, 2v15, 7v10, 3v14, 6v11).
PLAYOFF_BRACKET_SEED_ORDER: tuple[int, ...] = (0, 15, 7, 8, 3, 12, 4, 11, 1, 14, 6, 9, 2, 13, 5, 10)
ROUND_MATCH_COUNTS: dict[int, int] = {1: 8, 2: 4, 3: 2, 4: 1}
ROUND_NAMES: dict[int, str] = {1: "MATCH_1", 2: "MATCH_2", 3: "MATCH_3", 4: "MATCH_4"}
ROUND_ELIM_RESULT: dict[int, str] = {1: "FINAL_ADVANCEMENT", 2: "BEST_8", 3: "BEST_4", 4: "SECOND_PLACE"}
CHAMPION_REWARD_GP = 10000
RUNNER_UP_REWARD_GP = 5000


def _empty_slot() -> dict[str, Any]:
    return {"pid": 0, "name": "", "rating": 400, "team_id": 0, "team_name": "", "pre_rank": 0}


def _make_match(home_pid: int = 0, away_pid: int = 0) -> dict[str, Any]:
    return {
        "home_pid": int(home_pid),
        "away_pid": int(away_pid),
        "win_pid": 0,
        "is_end": "FALSE",
        "home_score": 0,
        "away_score": 0,
        "home_pk": 0,
        "away_pk": 0,
    }


def _build_seeded_slots(qualifiers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    top = qualifiers[:16]
    slots: list[dict[str, Any]] = []
    for seed_idx in PLAYOFF_BRACKET_SEED_ORDER:
        if seed_idx < len(top):
            r = top[seed_idx]
            slots.append(
                {
                    "pid": int(r["pid"]),
                    "name": str(r.get("player_name") or f"Player{r['pid']}"),
                    "rating": int(r.get("player_rating") or 400),
                    "team_id": int(r.get("team_id") or 0),
                    "team_name": str(r.get("team_name") or ""),
                    "pre_rank": int(r.get("rank") or (seed_idx + 1)),
                }
            )
        else:
            slots.append(_empty_slot())
    return slots


def _build_initial_bracket(qualifiers: list[dict[str, Any]]) -> dict[str, Any]:
    slots = _build_seeded_slots(qualifiers)
    rounds: dict[str, list[dict[str, Any]]] = {
        "1": [_make_match(slots[i * 2]["pid"], slots[i * 2 + 1]["pid"]) for i in range(8)],
        "2": [_make_match() for _ in range(4)],
        "3": [_make_match() for _ in range(2)],
        "4": [_make_match()],
    }
    return {
        "slots": slots,
        "rounds": rounds,
        "champion_pid": 0,
        "runner_up_pid": 0,
        "results": {},
        "qualified_pids": [s["pid"] for s in slots if s["pid"] > 0],
    }


def _resolve_byes_and_advance(bracket: dict[str, Any], current_round: int) -> tuple[str, int]:
    """Resolve BYE pairings and propagate completed rounds forward. Returns (phase, round)."""
    rounds: dict[str, list[dict[str, Any]]] = bracket["rounds"]
    r = max(1, min(4, int(current_round or 1)))
    while r <= 4:
        matches = rounds[str(r)]
        for m in matches:
            if m["is_end"] == "TRUE":
                continue
            hp, ap = int(m["home_pid"]), int(m["away_pid"])
            if hp > 0 and ap == 0:
                m["win_pid"] = hp
                m["is_end"] = "TRUE"
            elif ap > 0 and hp == 0:
                m["win_pid"] = ap
                m["is_end"] = "TRUE"
            elif hp == 0 and ap == 0:
                m["win_pid"] = 0
                m["is_end"] = "TRUE"
        if not all(m["is_end"] == "TRUE" for m in matches):
            return "PLAYOFF", r
        if r == 4:
            final = matches[0]
            win_pid = int(final["win_pid"])
            loser_pid = int(final["away_pid"]) if win_pid == int(final["home_pid"]) else int(final["home_pid"])
            bracket["champion_pid"] = win_pid
            bracket["runner_up_pid"] = loser_pid
            bracket["results"] = _compute_player_results(bracket)
            return "FINISHED", 4
        next_matches = rounds[str(r + 1)]
        for idx, nm in enumerate(next_matches):
            nm["home_pid"] = int(matches[idx * 2]["win_pid"])
            nm["away_pid"] = int(matches[idx * 2 + 1]["win_pid"])
        r += 1
    return "FINISHED", 4


def _compute_player_results(bracket: dict[str, Any]) -> dict[str, str]:
    results: dict[str, str] = {}
    rounds: dict[str, list[dict[str, Any]]] = bracket["rounds"]
    for r in (1, 2, 3, 4):
        for m in rounds.get(str(r), []):
            hp, ap, wp = int(m["home_pid"]), int(m["away_pid"]), int(m["win_pid"])
            if m["is_end"] == "TRUE" and hp > 0 and ap > 0 and wp > 0:
                loser = ap if wp == hp else hp
                results[str(loser)] = ROUND_ELIM_RESULT[r]
    champ = int(bracket.get("champion_pid") or 0)
    if champ > 0:
        results[str(champ)] = "VICTORY"
    return results


class CompetitionPlayoffMixin:
    """Manages `comp_playoffs` knockout brackets, seeding, BYEs, and round advancement.

    Expects on `self`:
      - `self._conn`: sqlite3.Connection
      - `self.comp_playoff_ready`: dict[tuple[int, int], set[int]] (CompetitionSchemaMixin)
      - `self.competition_exists(compe_id)` / `self.reset_competition_timer(compe_id)` (CompetitionCatalogMixin)
      - `self.get_competition_pre_results(compe_id, ...)` / `self.get_competition_entry(compe_id, pid)` (CompetitionStandingsMixin)
    """

    _conn: sqlite3.Connection
    comp_playoff_ready: dict[tuple[int, int], set[int]]

    def _save_playoff_row(
        self, compe_id: int, phase: str, current_round: int, round_start_time: int, bracket: dict[str, Any]
    ) -> None:
        now = int(time.time())
        blob = json.dumps(bracket)
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO comp_playoffs (compe_id, phase, current_round, round_start_time, bracket_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(compe_id) DO UPDATE SET
                    phase = excluded.phase,
                    current_round = excluded.current_round,
                    round_start_time = excluded.round_start_time,
                    bracket_json = excluded.bracket_json,
                    updated_at = excluded.updated_at
                """,
                (int(compe_id), str(phase), int(current_round), int(round_start_time), blob, now),
            )

    def get_playoff_state(self, compe_id: int) -> dict[str, Any]:
        row = self._conn.execute(
            "SELECT * FROM comp_playoffs WHERE compe_id = ?", (int(compe_id),)
        ).fetchone()
        if row is None:
            return {
                "compe_id": int(compe_id),
                "phase": "QUALIFIER",
                "current_round": 0,
                "match_count": "MATCH_1",
                "round_start_time": 0,
                "bracket": {},
            }
        try:
            bracket = json.loads(str(row["bracket_json"] or "{}"))
        except Exception:
            bracket = {}
        cur_round = int(row["current_round"] or 0)
        return {
            "compe_id": int(compe_id),
            "phase": str(row["phase"] or "QUALIFIER"),
            "current_round": cur_round,
            "match_count": ROUND_NAMES.get(cur_round, "MATCH_1"),
            "round_start_time": int(row["round_start_time"] or 0),
            "bracket": bracket,
        }

    def is_competition_in_playoff(self, compe_id: int) -> bool:
        return self.get_playoff_state(compe_id)["phase"] == "PLAYOFF"

    def start_competition_playoff(
        self, compe_id: int, *, now: int | None = None, countdown_sec: int = 15
    ) -> tuple[bool, str | dict[str, Any]]:
        """Seed Top-16 qualifiers into knockout rounds and transition phase to PLAYOFF."""
        cid = int(compe_id)
        if not self.competition_exists(cid):
            return False, "Competition not found"
        _, _, qualifiers = self.get_competition_pre_results(cid, start_rank=1, get_count=16)
        if len(qualifiers) < 2:
            return False, f"Need at least 2 entered players to start Playoff (currently {len(qualifiers)})"
        ts = int(now) if now is not None else int(time.time())
        bracket = _build_initial_bracket(qualifiers)
        phase, cur_round = _resolve_byes_and_advance(bracket, 1)
        bracket["results"] = _compute_player_results(bracket)
        round_start = ts + max(0, int(countdown_sec))
        self._save_playoff_row(cid, phase, cur_round, round_start, bracket)
        self._clear_playoff_ready(cid)
        return True, self.get_playoff_state(cid)

    def reset_competition_playoff(self, compe_id: int) -> bool:
        """Return a competition to QUALIFIER phase without modifying catalog or assets."""
        cid = int(compe_id)
        if not self.competition_exists(cid):
            return False
        with self._conn:
            self._conn.execute("DELETE FROM comp_playoffs WHERE compe_id = ?", (cid,))
        self._clear_playoff_ready(cid)
        self.reset_competition_timer(cid)
        return True

    def _clear_playoff_ready(self, compe_id: int) -> None:
        cid = int(compe_id)
        if hasattr(self, "comp_playoff_ready"):
            for key in [k for k in self.comp_playoff_ready if k[0] == cid]:
                self.comp_playoff_ready.pop(key, None)

    def get_active_playoff_matches(self, compe_id: int) -> list[dict[str, Any]]:
        state = self.get_playoff_state(compe_id)
        if state["phase"] != "PLAYOFF":
            return []
        cur_round = int(state["current_round"])
        matches = state["bracket"].get("rounds", {}).get(str(cur_round), [])
        return [m for m in matches if int(m["home_pid"]) > 0 and int(m["away_pid"]) > 0]

    def get_playoff_match_for_player(self, compe_id: int, pid: int) -> dict[str, Any] | None:
        p = int(pid)
        for m in self.get_active_playoff_matches(compe_id):
            if m["is_end"] != "TRUE" and p in (int(m["home_pid"]), int(m["away_pid"])):
                return m
        return None

    def mark_playoff_player_ready(self, compe_id: int, pid: int) -> tuple[bool, dict[str, Any] | None]:
        cid = int(compe_id)
        state = self.get_playoff_state(cid)
        if state["phase"] != "PLAYOFF":
            return False, None
        m = self.get_playoff_match_for_player(cid, pid)
        if m is None:
            return False, None
        key = (cid, int(state["current_round"]))
        ready = self.comp_playoff_ready.setdefault(key, set())
        ready.add(int(pid))
        both = int(m["home_pid"]) in ready and int(m["away_pid"]) in ready
        return both, m

    def record_playoff_match_result(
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
        now: int | None = None,
    ) -> dict[str, Any]:
        """Record a finished knockout match and advance bracket rounds or crown Champion."""
        cid = int(compe_id)
        state = self.get_playoff_state(cid)
        if state["phase"] != "PLAYOFF":
            return {"matched": False, "phase": state["phase"]}
        cur_round = int(state["current_round"])
        bracket = state["bracket"]
        matches = bracket.get("rounds", {}).get(str(cur_round), [])
        target = next(
            (m for m in matches if {int(m["home_pid"]), int(m["away_pid"])} == {int(home_pid), int(away_pid)}),
            None,
        )
        if target is None:
            return {"matched": False, "phase": state["phase"]}

        swapped = int(target["home_pid"]) == int(away_pid)
        t_h_score, t_a_score = (away_score, home_score) if swapped else (home_score, away_score)
        t_h_pk, t_a_pk = (away_pk, home_pk) if swapped else (home_pk, away_pk)
        if winner_side == "WINNER_HOME":
            win_pid = int(home_pid)
        elif winner_side == "WINNER_AWAY":
            win_pid = int(away_pid)
        else:
            # Knockout draw fallback: higher bracket seed (`target["home_pid"]`) advances.
            win_pid = int(target["home_pid"])

        target["home_score"] = int(t_h_score)
        target["away_score"] = int(t_a_score)
        target["home_pk"] = int(t_h_pk)
        target["away_pk"] = int(t_a_pk)
        target["win_pid"] = win_pid
        target["is_end"] = "TRUE"

        ts = int(now) if now is not None else int(time.time())
        new_phase, new_round = _resolve_byes_and_advance(bracket, cur_round)
        bracket["results"] = _compute_player_results(bracket)
        round_advanced = new_round != cur_round
        new_start = ts + 15 if round_advanced and new_phase == "PLAYOFF" else int(state["round_start_time"])
        self._save_playoff_row(cid, new_phase, new_round, new_start, bracket)
        if round_advanced or new_phase == "FINISHED":
            self._clear_playoff_ready(cid)
        return {
            "matched": True,
            "win_pid": win_pid,
            "round_advanced": round_advanced,
            "old_round": cur_round,
            "new_round": new_round,
            "phase": new_phase,
            "champion_pid": int(bracket.get("champion_pid") or 0),
            "runner_up_pid": int(bracket.get("runner_up_pid") or 0),
            "round_start_time": new_start,
        }

    def get_player_playoff_result(self, compe_id: int, pid: int) -> str:
        state = self.get_playoff_state(compe_id)
        if state["phase"] == "QUALIFIER":
            return "NON"
        bracket = state["bracket"]
        res = bracket.get("results", {}).get(str(int(pid)))
        if res:
            return str(res)
        if int(pid) in bracket.get("qualified_pids", []):
            return "FINAL_ADVANCEMENT"
        if self.get_competition_entry(compe_id, pid) is not None:
            return "SECOND_ROUND_EXIT"
        return "NON"
