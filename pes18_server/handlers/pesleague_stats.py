"""PES LEAGUE 1v1 main menu, rankings, results, rewards, and ad-file handlers.

All response schemas verified directly in PES2018.exe (PC x64, Patch 1.05.00):
  - CMD_GET_PESLEAGUE_1VS1_MAINMENU_INFO  req=sub_141946390 resp=sub_141946DF0 (sub_140E86BC0, sub_140DF4BB0)
  - CMD_GET_PESLEAGUE_COMPE_RANKING       req=sub_141931020 resp=sub_1419320E0 (sub_140E7FD70)
  - CMD_GET_PESLEAGUE_COMPE_RANKING_BYID  req=sub_14193E910 resp=sub_14193F350 (sub_140E84930)
  - CMD_GET_PESLEAGUE_COMPE_RESULT_LIST   req=sub_141927020 resp=sub_141928730 (sub_140E7C710)
  - CMD_GET_PESLEAGUE_COMPE_REWARD_INFO   req=sub_1419170C0 resp=sub_141917A70
  - CMD_GET_PESLEAGUE_COMPE_REWARD_LIST   req=sub_1419234E0 resp=sub_141923E80
  - CMD_GET_ONLINE_AD_FILE                req=sub_141AB6E80 resp=sub_141AB78B0
"""

from __future__ import annotations

import logging
import time
from typing import Any

from ..msgpack_codec import packb
from .pesleague import _empty_user_name
from .session import ClientSession

log = logging.getLogger("pes18.handlers")


class PesLeagueStatsHandlersMixin:
    """PES LEAGUE 1v1 main menu, rankings, results, rewards, and ad-file handlers.

    Expects on `self` (provided by CommandDispatcher / Database):
      - `self.db`: Database (with PesLeagueStoreMixin)
      - `self._active_sessions`: dict[Any, ClientSession]
      - `self._resolve_session_player(session, req)` (from PlayerHandlersMixin)
    Helpers consumed by QuickMatchHandlersMixin / ResultsHandlersMixin:
      - `_resolve_matching_queue_key(matching_type, pid)`
      - `_record_pesleague_outcome(...)`
    """

    def _resolve_pesleague_session_compe(self, pid: int) -> tuple[int, int]:
        if pid <= 0:
            return 0, 0
        for sess in self._active_sessions.values():
            if sess.current_pid == pid and sess.extra.get("pesleague_compe_id"):
                return (
                    int(sess.extra["pesleague_compe_id"]),
                    int(sess.extra.get("pesleague_round_id") or 1),
                )
        entry = self.db.get_active_pesleague_entry(pid)
        if entry is not None:
            return int(entry["compe_id"]), int(entry["round_id"])
        return 0, 0

    def _resolve_matching_queue_key(self, matching_type: str, pid: int) -> tuple[int, str]:
        if matching_type == "PES_LEAGUE" and pid > 0:
            cid, rid = self._resolve_pesleague_session_compe(pid)
            return 0, (f"PES_LEAGUE:{cid}:{rid}" if cid > 0 else "PES_LEAGUE")
        if matching_type in ("COMPE", "MYCLUB_COMPE") and pid > 0:
            cid = self.db.get_player_competition_id(pid)
            return cid, (f"{matching_type}:{cid}" if cid > 0 else matching_type)
        return 0, matching_type

    def _record_pesleague_outcome(
        self, *, home_pid: int, away_pid: int, home_goals: int, away_goals: int
    ) -> None:
        h_cid, h_rid = self._resolve_pesleague_session_compe(home_pid)
        a_cid, a_rid = self._resolve_pesleague_session_compe(away_pid)
        cid, rid = (h_cid, h_rid) if h_cid > 0 else (a_cid, a_rid)
        if cid <= 0:
            return
        self.db.record_pesleague_match_result(cid, rid, home_pid, home_goals, away_goals)
        self.db.record_pesleague_match_result(cid, rid, away_pid, away_goals, home_goals)
        log.info(
            "PES LEAGUE match recorded compe_id=%d round_id=%d home=%d(%d) away=%d(%d)",
            cid,
            rid,
            home_pid,
            home_goals,
            away_pid,
            away_goals,
        )

    def _pesleague_stats_routes(self) -> dict[str, Any]:
        return {
            "CMD_GET_PESLEAGUE_1VS1_MAINMENU_INFO": self._cmd_get_pesleague_1vs1_mainmenu_info,
            "CMD_GET_PESLEAGUE_COMPE_RANKING": self._cmd_get_pesleague_compe_ranking,
            "CMD_GET_PESLEAGUE_COMPE_RANKING_BYID": self._cmd_get_pesleague_compe_ranking_byid,
            "CMD_GET_PESLEAGUE_COMPE_RESULT_LIST": self._cmd_get_pesleague_compe_result_list,
            "CMD_GET_PESLEAGUE_COMPE_REWARD_INFO": self._cmd_get_pesleague_compe_reward_info,
            "CMD_GET_PESLEAGUE_COMPE_REWARD_LIST": self._cmd_get_pesleague_compe_reward_list,
            "CMD_GET_ONLINE_AD_FILE": self._cmd_get_online_ad_file,
        }

    def _cmd_get_pesleague_1vs1_mainmenu_info(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else 0
        compe_id = int(req.get("compe_id") or session.extra.get("pesleague_compe_id") or 101)
        round_id = int(req.get("round_id") or session.extra.get("pesleague_round_id") or 1)
        comp = self.db.get_pesleague_competition(compe_id, round_id)
        if comp is None:
            return {"result": "ERR_COMPE_NOTFOUND"}
        entry = self.db.get_pesleague_entry(comp["compe_id"], comp["round_id"], pid)
        session.extra["pesleague_compe_id"] = comp["compe_id"]
        session.extra["pesleague_round_id"] = comp["round_id"]
        log.info(
            "[%s] CMD_GET_PESLEAGUE_1VS1_MAINMENU_INFO pid=%d compe_id=%d round_id=%d team=%d pts=%d matches=%d/%d",
            session.peer,
            pid,
            comp["compe_id"],
            comp["round_id"],
            int(entry["team_id"]) if entry else 0,
            int(entry["points"]) if entry else 0,
            int(entry["match_num"]) if entry else 0,
            comp["ranking_match_num"],
        )
        # sub_140DF4BB0: matching_time=86400 & matching_interval=0 keeps matching window active
        return {
            "matching_first_date": comp["start_date"],
            "matching_time": 86400,
            "matching_interval": 0,
            "compe_end_time": comp["end_date"],
            "team_id": int(entry["team_id"]) if entry else 0,
            "team_name": "",
            "point": int(entry["points"]) if entry else 0,
            "win_count": int(entry["win_num"]) if entry else 0,
            "lose_count": int(entry["lose_num"]) if entry else 0,
            "draw_count": int(entry["draw_num"]) if entry else 0,
            "match_num": int(entry["match_num"]) if entry else 0,
            "regulation_match_num": comp["ranking_match_num"],
            "rank_type": "POINT",
        }

    def _build_pesleague_ranking_response(
        self,
        session: ClientSession,
        req: dict[str, Any],
        by_id: bool,
    ) -> dict[str, Any]:
        p = self._resolve_session_player(session, req)
        viewer_pid = p.pid if p else 0
        compe_id = int(req.get("compe_id") or session.extra.get("pesleague_compe_id") or 101)
        round_id = int(req.get("round_id") or session.extra.get("pesleague_round_id") or 1)
        start_index = int(req.get("start_index") or 0)
        pid_filter = int(req.get("target_pid") or viewer_pid) if by_id else None
        total, rows = self.db.get_pesleague_ranking(
            compe_id=compe_id,
            round_id=round_id,
            viewer_pid=viewer_pid,
            start_index=start_index,
            pid_filter=pid_filter,
        )
        packed = [
            packb(
                {
                    "pid": r["pid"],
                    "entry_name": r["entry_name"],
                    "team_id": r["team_id"],
                    "clan_owner_name": _empty_user_name(r["entry_name"], r["pid"]),
                    "point": r["point"],
                    "rank": r["rank"],
                    "win_count": r["win_count"],
                    "draw_count": r["draw_count"],
                    "lose_count": r["lose_count"],
                    "match_num": r["match_num"],
                    "get_score": r["get_score"],
                    "lose_score": r["lose_score"],
                    "diff_score": r["diff_score"],
                    "recode_date": r["recode_date"],
                    "continuous_win": r["continuous_win"],
                    "is_get_participation_right": r["is_get_participation_right"],
                    "is_mydata": r["is_mydata"],
                }
            )
            for r in rows
        ]
        return {
            "rank_list": packed,
            "rank_type": "POINT",
            "list_num": len(packed),
            "list_max": total,
            "update_date": int(time.time()),
        }

    def _cmd_get_pesleague_compe_ranking(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        return self._build_pesleague_ranking_response(session, req, by_id=False)

    def _cmd_get_pesleague_compe_ranking_byid(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        return self._build_pesleague_ranking_response(session, req, by_id=True)

    def _cmd_get_pesleague_compe_result_list(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else 0
        mode = str(req.get("mode") or "PESLEAGUE")
        results = self.db.get_pesleague_result_list(pid, mode=mode)
        packed = [
            packb(
                {
                    "compe_id": r["compe_id"],
                    "round_id": r["round_id"],
                    "compe_name": r["compe_name"],
                    "banner_file_name": r["banner_file_name"],
                    "compe_type": r["compe_type"],
                    "start_date": r["start_date"],
                    "end_date": r["end_date"],
                    "player_rank": r["player_rank"],
                    "entry_user_num": r["entry_user_num"],
                    "clan_name": "",
                    "clan_owner_pid": 0,
                    "clan_owner_name": _empty_user_name(),
                    "is_participation_get": r["is_participation_get"],
                    "update_division": "NONE",
                    "before_division": "NONE",
                    "is_confirm": "YES",
                    "is_get_reward": "NO",
                    "compe_license": r["compe_license"],
                }
            )
            for r in results
        ]
        return {"result_list": packed, "result_list_num": len(packed)}

    def _cmd_get_pesleague_compe_reward_info(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        compe_id = int(req.get("compe_id") or session.extra.get("pesleague_compe_id") or 101)
        round_id = int(req.get("round_id") or session.extra.get("pesleague_round_id") or 1)
        comp = self.db.get_pesleague_competition(compe_id, round_id)
        return {"reward_info": comp["reward_info"] if comp else ""}

    def _cmd_get_pesleague_compe_reward_list(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        return {"reward_list": [], "reward_list_num": 0}

    def _cmd_get_online_ad_file(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        return {"ad_banner_file_name": "", "ad_signage_file_name": ""}
