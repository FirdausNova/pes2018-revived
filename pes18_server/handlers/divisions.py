"""Online Divisions TCP command handlers.

All response schemas were reverse-engineered directly from PES2018.exe:
  - CMD_GET_DIVISION_INFO       : Unpack sub_141A124E0, OnResponse sub_140EC3E90
  - CMD_GET_DIVISION_POINT_INFO : Unpack sub_141A14DD0, OnResponse sub_140EC4530
  - CMD_FINISH_SEASON           : Ctor   sub_1419EBE80
"""

from __future__ import annotations

import logging
from typing import Any

from ..store.division_store import DIVISION_RULES, SEASON_MATCH_LIMIT, division_rules_for
from ..msgpack_codec import packb
from .session import ClientSession

log = logging.getLogger("pes18.handlers")


class DivisionHandlersMixin:
    """Online Divisions info, division thresholds, and season completion handlers.

    Expects on `self`:
      - From CommandDispatcher: `self.db` (Database)
    """

    def _resolve_division_pid(self, session: ClientSession, req: dict[str, Any]) -> int:
        pid = int(req.get("pid") or session.current_pid or 0)
        if pid <= 0 and session.account_id is not None:
            players = self.db.get_players_for_account(session.account_id)
            if players:
                pid = players[0].pid
                session.current_pid = pid
        return pid

    @staticmethod
    def _pack_division_info_blob(
        p: Any,
        cur_div: int,
        other_match_num: int,
        season_matches: list[dict[str, Any]],
    ) -> bytes:
        demotion_pts, promo_pts, double_promo_pts = division_rules_for(cur_div)
        match_history_list = [
            packb(
                {
                    "division_point": int(m["division_point"]),
                    "enemy_team_id": int(m["enemy_team_id"]),
                    "home_score": int(m["home_score"]),
                    "away_score": int(m["away_score"]),
                    "enemy_side": str(m["enemy_side"] or "AWAY"),
                    "enemy_name": str(m["enemy_name"] or ""),
                    "is_finished_match": "YES",
                    "win_lose": str(m["win_lose"] or "DRAW"),
                    "enemy_cpu_level": "NONE",
                }
            )
            for m in season_matches
        ]
        match_record = packb(
            {
                "win_count": int(p.win_num) if p else 0,
                "draw_count": int(p.draw_num) if p else 0,
                "lose_count": int(p.lose_num) if p else 0,
                "win_s_max": int(p.cont_win_max_num) if p else 0,
                "rating": int(p.rating) if p else 400,
            }
        )
        return packb(
            {
                "division": f"D{cur_div}",
                "demotion_point": demotion_pts,
                "promotion_point": promo_pts,
                "doublerank_promotion_point": double_promo_pts,
                "other_match_num": other_match_num,
                "match_record": match_record,
                "match_history_list": match_history_list,
            }
        )

    def _cmd_get_division_info(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified schema in PES2018.exe sub_141A124E0 & sub_140EC3E90
        pid = self._resolve_division_pid(session, req)
        p = self.db.get_player_by_pid(pid) if pid > 0 else None
        season = self.db.get_or_create_division_season(pid) if pid > 0 else {
            "season_no": 1,
            "division": 12,
            "season_points": 0,
            "matches_played": 0,
        }
        cur_div = min(12, max(1, int(season["division"])))
        other_match_num = max(0, SEASON_MATCH_LIMIT - int(season["matches_played"]))
        season_matches = (
            self.db.get_division_season_matches(pid, int(season["season_no"]))
            if pid > 0
            else []
        )
        division_info = self._pack_division_info_blob(p, cur_div, other_match_num, season_matches)
        log.info(
            "[%s] CMD_GET_DIVISION_INFO pid=%d div=D%d pts=%d remaining=%d matches=%d",
            session.peer,
            pid,
            cur_div,
            int(season["season_points"]),
            other_match_num,
            len(season_matches),
        )
        return {
            "name": p.name if p else f"Player{pid}",
            "xuid": 0,
            "xuid_one": "",
            "psn_user_id": packb({"account_id": pid, "online_id": "", "is_valid_cache": "YES"}),
            "npid": packb(
                {
                    "handler": packb({"data": "", "term": 0, "dummy": []}),
                    "opt": [],
                    "reserved": [],
                }
            ),
            "division_info": division_info,
        }

    def _cmd_get_division_point_info(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified schema in PES2018.exe sub_141A14DD0 & sub_140EC4530
        counts = self.db.get_division_player_counts()
        total_players = max(1, sum(counts.values()))
        division_list = [
            packb(
                {
                    "division_type": f"D{div}",
                    "point": DIVISION_RULES[div][1],
                    "rank": int(counts.get(div, 0)),
                }
            )
            for div in range(1, 13)
        ]
        return {
            "server_num": total_players,
            "division_list": division_list,
        }

    def _cmd_finish_season(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe sub_1419EBE80
        pid = self._resolve_division_pid(session, req)
        if pid > 0:
            res = self.db.finish_division_season(pid)
            log.info(
                "[%s] CMD_FINISH_SEASON pid=%d D%d -> D%d (%s) season=%d",
                session.peer,
                pid,
                int(res["old_division"]),
                int(res["new_division"]),
                res["outcome"],
                int(res["season_no"]),
            )
        return {}
