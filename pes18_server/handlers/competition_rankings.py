"""Online Competition (COMPLG) qualifier standings, match history, and ranking handlers.

Verified PES 2018 protocol schemas (IDA Pro Hex-Rays):
  - CMD_GET_COMPLG_PRE_RESULTS   : Pack 0x141A07240, Unpack 0x141A078B0
  - CMD_GET_COMPLG_MYRESULTS     : Unpack 0x1419B0650
  - CMD_GET_COMPLG_TEAMRANKING   : Unpack 0x141A0BE80
  - CMD_GET_COMPLG_GOALRANKING   : Unpack 0x1419F40A0
  - CMD_GET_COMPLG_ASSISTRANKING : Unpack 0x1419EFBB0
"""

from __future__ import annotations

import time
from typing import Any

from ..msgpack_codec import packb
from .competition import _pack_npid, _pack_psn_user_id, _pack_score_struct
from .session import ClientSession


class CompetitionRankingsHandlersMixin:
    """Qualifier standings, player results, and team/goal/assist rankings for COMPLG.

    Expects on `self`:
      - From CommandDispatcher: `self.db` (Database)
      - From CompetitionHandlersMixin:
        - `_resolve_complg_pid(session)`
        - `_resolve_complg_id(session, req)`
    """

    def _cmd_get_complg_pre_results(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        compe_id = self._resolve_complg_id(session, req) or 1  # type: ignore[attr-defined]
        comp = self.db.get_competition(compe_id)
        compe_name = str(comp["compe_name"]) if comp else f"Competition {compe_id}"
        start_rank = int(req.get("start_rank") or 1)
        get_count = int(req.get("get_count") or 50)
        get_pid = int(req.get("get_pid") or 0)
        total, eff_start, rows = self.db.get_competition_pre_results(
            compe_id,
            start_rank=start_rank,
            get_count=get_count,
            get_pid=get_pid,
        )
        rank_list: list[bytes] = []
        for r in rows:
            p_id = int(r["pid"])
            rank_list.append(
                packb(
                    {
                        "rank": int(r["rank"]),
                        "rank_by_team": int(r["rank_by_team"]),
                        "team_id": int(r["team_id"] or 0),
                        "team_name": str(r["team_name"] or ""),
                        "pid": p_id,
                        "npid": _pack_npid(),
                        "xuid": 0,
                        "xuid_one": "",
                        "psn_user_id": _pack_psn_user_id(p_id),
                        "name": str(r["player_name"] or f"Player{p_id}"),
                        "win_count": int(r["win_count"]),
                        "lose_count": int(r["lose_count"]),
                        "draw_count": int(r["draw_count"]),
                        "point": int(r["point"]),
                        "ml_point": 0,
                        "score": int(r["score"]),
                        "loss": int(r["loss"]),
                        "scorediff": int(r["scorediff"]),
                        "update_date": int(r["updated_at"] or r["joined_at"]),
                        "rating": int(r["player_rating"] or 400),
                        "continuous_win": int(r["continuous_win"]),
                        "is_qualifier": str(r["is_qualifier"]),
                    }
                )
            )
        return {
            "compe_name": compe_name,
            "date": int(time.time()),
            "rank_count": total,
            "start_rank": eff_start,
            "rank_num": len(rank_list),
            "rank_list": rank_list,
        }

    def _cmd_get_complg_myresults(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_complg_pid(session)  # type: ignore[attr-defined]
        compe_id = self._resolve_complg_id(session, req) or 1  # type: ignore[attr-defined]
        my_rank, entry, matches = self.db.get_competition_my_results(compe_id, pid)
        packed_matches: list[bytes] = []
        for m in matches:
            h_pid = int(m["home_pid"])
            a_pid = int(m["away_pid"])
            home_blob = packb(
                {
                    "name": str(m["home_name"] or f"Player{h_pid}"),
                    "pid": h_pid,
                    "npid": _pack_npid(),
                    "xuid": 0,
                    "xuid_one": "",
                    "psn_user_id": _pack_psn_user_id(h_pid),
                    "rating": int(m["home_rating"] or 400),
                    "is_guest_player": "NO",
                    "team_id": int(m["home_team_id"] or 0),
                    "team_name": str(m["home_team_name"] or ""),
                    "score": _pack_score_struct(int(m["home_score"]), int(m["home_pk"])),
                }
            )
            away_blob = packb(
                {
                    "name": str(m["away_name"] or f"Player{a_pid}"),
                    "pid": a_pid,
                    "npid": _pack_npid(),
                    "xuid": 0,
                    "xuid_one": "",
                    "psn_user_id": _pack_psn_user_id(a_pid),
                    "rating": int(m["away_rating"] or 400),
                    "is_guest_player": "NO",
                    "team_id": int(m["away_team_id"] or 0),
                    "team_name": str(m["away_team_name"] or ""),
                    "score": _pack_score_struct(int(m["away_score"]), int(m["away_pk"])),
                }
            )
            packed_matches.append(
                packb(
                    {
                        "home": home_blob,
                        "away": away_blob,
                        "date": int(m["played_at"]),
                        "gameend_reason": str(m["gameend_reason"] or "NORMAL_END"),
                    }
                )
            )
        return {
            "my_rank": my_rank,
            "team_id": int(entry["team_id"]) if entry else 0,
            "team_name": str(entry["team_name"]) if entry else "",
            "match_result_num": len(packed_matches),
            "match_result_list": packed_matches,
        }

    def _cmd_get_complg_teamranking(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        compe_id = self._resolve_complg_id(session, req) or 1  # type: ignore[attr-defined]
        rows = self.db.get_competition_team_ranking(compe_id)
        packed = [packb({"team_id": r["team_id"], "user_num": r["user_num"]}) for r in rows]
        return {
            "rank_list_num": len(packed),
            "rank_list": packed,
        }

    def _cmd_get_complg_goalranking(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        compe_id = self._resolve_complg_id(session, req) or 1  # type: ignore[attr-defined]
        start_rank = int(req.get("start_rank") or 1)
        get_count = int(req.get("get_count") or 50)
        total, eff_start, rows = self.db.get_competition_goal_ranking(
            compe_id, start_rank=start_rank, get_count=get_count
        )
        rank_list = [
            packb(
                {
                    "rank": int(r["rank"]),
                    "team_id": int(r["team_id"] or 0),
                    "team_name": str(r["team_name"] or ""),
                    "pid": int(r["pid"]),
                    "npid": _pack_npid(),
                    "xuid": 0,
                    "xuid_one": "",
                    "psn_user_id": _pack_psn_user_id(int(r["pid"])),
                    "name": str(r["player_name"] or f"Player{r['pid']}"),
                    "score": int(r["score"]),
                }
            )
            for r in rows
        ]
        return {
            "date": int(time.time()),
            "rank_count": total,
            "start_rank": eff_start,
            "rank_num": len(rank_list),
            "rank_list": rank_list,
        }

    def _cmd_get_complg_assistranking(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        compe_id = self._resolve_complg_id(session, req) or 1  # type: ignore[attr-defined]
        start_rank = int(req.get("start_rank") or 1)
        get_count = int(req.get("get_count") or 50)
        total, eff_start, rows = self.db.get_competition_goal_ranking(
            compe_id, start_rank=start_rank, get_count=get_count
        )
        rank_list = [
            packb(
                {
                    "rank": int(r["rank"]),
                    "team_id": int(r["team_id"] or 0),
                    "team_name": str(r["team_name"] or ""),
                    "pid": int(r["pid"]),
                    "npid": _pack_npid(),
                    "xuid": 0,
                    "xuid_one": "",
                    "psn_user_id": _pack_psn_user_id(int(r["pid"])),
                    "name": str(r["player_name"] or f"Player{r['pid']}"),
                    "assist": 0,
                }
            )
            for r in rows
        ]
        return {
            "date": int(time.time()),
            "rank_count": total,
            "start_rank": eff_start,
            "rank_num": len(rank_list),
            "rank_list": rank_list,
        }
