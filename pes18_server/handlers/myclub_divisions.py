"""PES 2018 myClub Phase 4d handlers: Divisions (Online 1v1 & SIM), History & Match Ratings."""

from __future__ import annotations

import logging
from typing import Any

from ..msgpack_codec import packb, unpackb
from ..myclub_store.divisions import MYCLUB_SEASON_MATCH_LIMIT, myclub_division_rules_for
from .session import ClientSession

log = logging.getLogger("pes18.myclub.divisions")


def _pack_empty_item_data() -> bytes:
    return packb(
        {
            "item_type": "",
            "item_variation": "",
            "item_effect_arg": 0,
            "count": 0,
            "pes_point_price": 0,
        }
    )


def pack_myclub_division_state(state: dict[str, Any], matches: list[dict[str, Any]]) -> bytes:
    """Serialize one [Divisions / Divisions SIM] blob matching PES2018.exe sub_141A7E1FB."""
    cur_div = min(12, max(1, int(state.get("division") or 12)))
    dem_pts, pro_pts, dbl_pts = myclub_division_rules_for(cur_div)
    remaining = max(0, MYCLUB_SEASON_MATCH_LIMIT - int(state.get("matches_played") or 0))
    history = [
        packb(
            {
                "division_point": int(m.get("division_point") or 0),
                "enemy_team_id": int(m.get("enemy_team_id") or 0),
                "home_score": int(m.get("home_score") or 0),
                "away_score": int(m.get("away_score") or 0),
                "enemy_side": str(m.get("enemy_side") or "AWAY"),
                "enemy_name": str(m.get("enemy_name") or ""),
                "is_finished_match": "YES",
                "win_lose": str(m.get("win_lose") or "DRAW"),
                "enemy_cpu_level": "NONE",
            }
        )
        for m in matches
    ]
    return packb(
        {
            "division": f"D{cur_div}",
            "demotion_point": dem_pts,
            "promotion_point": pro_pts,
            "doublerank_promotion_point": dbl_pts,
            "other_match_num": remaining,
            "match_record": packb(
                {
                    "win_count": int(state.get("win_num") or 0),
                    "draw_count": int(state.get("draw_num") or 0),
                    "lose_count": int(state.get("lose_num") or 0),
                    "win_s_max": int(state.get("cont_win_max") or 0),
                    "rating": int(state.get("rating") or 400),
                }
            ),
            "match_history_list": history,
        }
    )


class MyClubDivisionsHandlersMixin:
    """myClub Phase 4d handlers (History, Match Ratings & Division Verdict hooks)."""

    def _myclub_divisions_routes(self) -> dict[str, Any]:
        return {
            "CMD_GET_MYCLUB_HISTORYLIST": self._cmd_get_myclub_historylist,
            "CMD_SEND_MYCLUB_MATCH_RATING": self._cmd_send_myclub_match_rating,
        }

    def _cmd_get_myclub_historylist(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe 0x142560580..0x142560980: req start_index;
        # resp myclub_history_list, myclub_history_list_num, index, myclub_history_list_total
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        start_index = max(0, int(req.get("start_index") or 0))
        total, rows = self.db.list_myclub_history(pid, start_index=start_index, limit=20) if pid > 0 else (0, [])
        empty_item = _pack_empty_item_data()
        packed = [
            packb(
                {
                    "date": int(r["date"]),
                    "history_data_kind": str(r["history_data_kind"]),
                    "history_data_in": packb(
                        {
                            "data_type": str(r["in_type"]),
                            "entity_id": 0,
                            "count": int(r["in_count"]),
                            "name": str(r["name"]),
                            "item_data": empty_item,
                        }
                    ),
                    "history_data_out": packb(
                        {
                            "data_type": str(r["out_type"]),
                            "entity_id": 0,
                            "count": int(r["out_count"]),
                            "name": str(r["name"]),
                            "item_data": empty_item,
                        }
                    ),
                }
            )
            for r in rows
        ]
        return {
            "myclub_history_list": packed,
            "myclub_history_list_num": len(packed),
            "index": start_index,
            "myclub_history_list_total": total,
        }

    def _cmd_send_myclub_match_rating(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe 0x14256D8F8: req rating_list, opponent_rating_list, rating_num, opponent_rating_num
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        raw_list = req.get("rating_list") or []
        parsed: list[tuple[int, int]] = []
        if isinstance(raw_list, (list, tuple)):
            for item in raw_list:
                obj = unpackb(item) if isinstance(item, (bytes, bytearray)) else item
                if isinstance(obj, dict):
                    gpid = int(obj.get("gameplayer_id") or 0)
                    val = int(obj.get("rating") or 60)
                    if gpid > 0:
                        parsed.append((gpid, val))
        if pid > 0 and parsed:
            self.db.record_myclub_match_ratings(pid, parsed)
        return {}

    def _record_myclub_division_outcome(
        self,
        *,
        home_pid: int,
        away_pid: int,
        is_coach: bool,
        home_goals: int,
        away_goals: int,
        winner_side: str,
        home_team_id: int,
        away_team_id: int,
    ) -> None:
        res = self.db.record_myclub_division_match(
            home_pid=home_pid,
            away_pid=away_pid,
            is_coach=is_coach,
            home_goals=home_goals,
            away_goals=away_goals,
            winner_side=winner_side,
            home_team_id=home_team_id,
            away_team_id=away_team_id,
        )
        log.info(
            "myClub %s match recorded: home=%d (%s %d->%d) away=%d (%s %d->%d) score=%d-%d",
            "SIM" if is_coach else "DIV",
            home_pid, res[home_pid]["win_lose"], res[home_pid]["old_rating"], res[home_pid]["new_rating"],
            away_pid, res[away_pid]["win_lose"], res[away_pid]["old_rating"], res[away_pid]["new_rating"],
            home_goals, away_goals,
        )
