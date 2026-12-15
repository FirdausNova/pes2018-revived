"""PES LEAGUE mode TCP command handlers.

All response schemas verified directly in PES2018.exe (PC x64, Patch 1.05.00):
  - CMD_JOIN_PESLEAGUE_COMPE_MODE  req=sub_141952320 resp=sub_141952CA0
  - CMD_LEAVE_PESLEAGUE_COMPE_MODE req=sub_14195E090 resp=sub_14195E8E0
  - CMD_GET_PESLEAGUE_MAINMENU_INFO req=sub_1418FFE20 resp=sub_1419003C0
  - CMD_GET_PESLEAGUE_COMPE_LIST   req=sub_14190C140 resp=sub_14190D7B0 (sub_140E752C0)
  - CMD_GET_PESLEAGUE_COMPE_INFO   req=sub_1419040E0 resp=sub_1419057B0 (sub_140E73B80)
  - CMD_GET_PESLEAGUE_COMPE_OVERVIEW_INFO req=sub_141915410 resp=sub_141915DC0
  - CMD_GET_PESLEAGUE_COMPE_PARTICIPATION_RIGHT req=sub_14191D1B0 resp=sub_14191DD70
  - CMD_GET_PESLEAGUE_COMPE_TEAM_LIST req=sub_141912030 resp=sub_1419129D0
  - CMD_JOIN_PESLEAGUE_COMPE       req=sub_14194A740 resp=sub_14194B0D0
  - CMD_LEAVE_PESLEAGUE_COMPE      req=sub_141957E50 resp=sub_1419586A0
"""

from __future__ import annotations

import logging
from typing import Any

from ..msgpack_codec import packb
from ..team_data import GAME_TEAMS
from .session import ClientSession

log = logging.getLogger("pes18.handlers")

_OFFICIAL_TEAM_IDS: tuple[int, ...] = tuple(tid for tid, _, _ in GAME_TEAMS)


def _empty_match_stats() -> bytes:
    return packb(
        {
            "match_count": 0,
            "win_count": 0,
            "draw_count": 0,
            "lose_count": 0,
            "win_s": 0,
            "win_s_max": 0,
            "goal": 0,
            "lost_goal": 0,
        }
    )


def _empty_clan_stats() -> bytes:
    return packb(
        {
            "current_division": "NONE",
            "current_rating": 400,
            "season_match_stats": _empty_match_stats(),
            "total_match_stats": _empty_match_stats(),
            "season_win_count": 0,
            "residual_div_first_count": 0,
        }
    )


def _empty_clan_info() -> bytes:
    psn_user_id = packb({"account_id": 0, "online_id": "", "is_valid_cache": "NO"})
    user_id = packb({"pid": 0, "xuid_one": "", "psn_user_id": psn_user_id, "pname": ""})
    owner_info = packb(
        {
            "user_id": user_id,
            "coop_level": 1,
            "is_coop_beginner": "NO",
            "is_follow": "NO",
            "last_login": 0,
            "current_online_mode": "NONE",
            "is_join_online_mode": "NO",
        }
    )
    return packb(
        {
            "basic_settings": packb(
                {
                    "clan_name": "",
                    "owner_info": owner_info,
                    "enable_request": "NO",
                    "clan_comment": "",
                    "is_banned": "NO",
                }
            ),
            "clan_members": [],
            "clan_member_num": 0,
            "clan_stats_online": _empty_clan_stats(),
            "clan_stats_myclub": _empty_clan_stats(),
        }
    )


def _empty_user_name(name: str = "", pid: int = 0) -> bytes:
    return packb(
        {
            "name": name,
            "npid": packb(
                {
                    "handler": packb({"data": "", "term": 0, "dummy": []}),
                    "opt": [],
                    "reserved": [],
                }
            ),
            "xuid": 0,
            "xuid_one": "",
            "psn_user_id": packb(
                {"account_id": pid, "online_id": "", "is_valid_cache": "NO"}
            ),
        }
    )


class PesLeagueHandlersMixin:
    """PES LEAGUE menu, catalog, details, and entry handlers.

    Expects on `self` (provided by CommandDispatcher / Database):
      - `self.db`: Database (with PesLeagueStoreMixin)
      - `self._resolve_session_player(session, req)` (from PlayerHandlersMixin)
    """

    def _pesleague_routes(self) -> dict[str, Any]:
        return {
            "CMD_JOIN_PESLEAGUE_COMPE_MODE": self._cmd_join_pesleague_compe_mode,
            "CMD_LEAVE_PESLEAGUE_COMPE_MODE": self._cmd_leave_pesleague_compe_mode,
            "CMD_GET_PESLEAGUE_MAINMENU_INFO": self._cmd_get_pesleague_mainmenu_info,
            "CMD_GET_PESLEAGUE_COMPE_LIST": self._cmd_get_pesleague_compe_list,
            "CMD_GET_PESLEAGUE_COMPE_INFO": self._cmd_get_pesleague_compe_info,
            "CMD_GET_PESLEAGUE_COMPE_OVERVIEW_INFO": self._cmd_get_pesleague_compe_overview_info,
            "CMD_GET_PESLEAGUE_COMPE_PARTICIPATION_RIGHT": self._cmd_get_pesleague_compe_participation_right,
            "CMD_GET_PESLEAGUE_COMPE_TEAM_LIST": self._cmd_get_pesleague_compe_team_list,
            "CMD_JOIN_PESLEAGUE_COMPE": self._cmd_join_pesleague_compe,
            "CMD_LEAVE_PESLEAGUE_COMPE": self._cmd_leave_pesleague_compe,
        }

    def _cmd_join_pesleague_compe_mode(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        p = self._resolve_session_player(session, req)
        compe_mode = str(req.get("compe_mode") or "PESLEAGUE")
        session.extra["pesleague_mode"] = compe_mode
        log.info(
            "[%s] CMD_JOIN_PESLEAGUE_COMPE_MODE pid=%s compe_mode=%s",
            session.peer,
            p.pid if p else 0,
            compe_mode,
        )
        return {}

    def _cmd_leave_pesleague_compe_mode(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        p = self._resolve_session_player(session, req)
        session.extra.pop("pesleague_mode", None)
        session.extra.pop("pesleague_compe_id", None)
        session.extra.pop("pesleague_round_id", None)
        log.info("[%s] CMD_LEAVE_PESLEAGUE_COMPE_MODE pid=%s", session.peer, p.pid if p else 0)
        return {}

    def _cmd_get_pesleague_mainmenu_info(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        p = self._resolve_session_player(session, req)
        mode = str(req.get("mode") or "")
        info = self.db.get_pesleague_mainmenu_info(p.pid if p else 0)
        log.info(
            "[%s] CMD_GET_PESLEAGUE_MAINMENU_INFO pid=%s mode=%s -> division=%s new_result=%s",
            session.peer,
            p.pid if p else 0,
            mode,
            info["division"],
            info["new_result"],
        )
        return {"division": info["division"], "new_result": info["new_result"]}

    def _cmd_get_pesleague_compe_list(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else 0
        mode = str(req.get("mode") or "PESLEAGUE")
        start_index = int(req.get("start_index") or 0)
        is_end = str(req.get("is_end") or "NO")
        is_join_only = str(req.get("is_join_only") or "NO")
        total, items = self.db.list_pesleague_competitions(
            pid=pid,
            mode=mode,
            start_index=start_index,
            is_end=is_end,
            is_join_only=is_join_only,
        )
        packed = [
            packb(
                {
                    "compe_id": c["compe_id"],
                    "round_id": c["round_id"],
                    "compe_name": c["compe_name"],
                    "type": c["compe_type"],
                    "start_date": c["start_date"],
                    "end_date": c["end_date"],
                    "entry_limit_division": "NO",
                    "entry_limit_division_min": "NONE",
                    "entry_limit_division_max": "NONE",
                    "is_end": c["is_end"],
                    "banner_file_name": c["banner_file_name"],
                    "is_entry": c["is_entry"],
                    "compe_license": c["compe_license"],
                }
            )
            for c in items
        ]
        log.info(
            "[%s] CMD_GET_PESLEAGUE_COMPE_LIST pid=%d mode=%s start=%d is_end=%s join_only=%s -> %d/%d",
            session.peer,
            pid,
            mode,
            start_index,
            is_end,
            is_join_only,
            len(packed),
            total,
        )
        return {
            "mode": mode,
            "compe_list": packed,
            "list_num": len(packed),
            "list_max": total,
        }

    def _cmd_get_pesleague_compe_info(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else 0
        compe_id = int(req.get("compe_id") or 101)
        round_id = int(req.get("round_id") or 1)
        comp = self.db.get_pesleague_competition(compe_id, round_id)
        if comp is None:
            return {"result": "ERR_COMPE_NOTFOUND"}
        entry = self.db.get_pesleague_entry(comp["compe_id"], comp["round_id"], pid)
        session.extra["pesleague_compe_id"] = comp["compe_id"]
        session.extra["pesleague_round_id"] = comp["round_id"]
        compe_data = packb(
            {
                "compe_id": comp["compe_id"],
                "round_id": comp["round_id"],
                "compe_name": comp["compe_name"],
                "compe_type": comp["compe_type"],
                "match_type": comp["match_type"],
                "start_date": comp["start_date"],
                "end_date": comp["end_date"],
                "entry_limit_date": comp["entry_limit_date"],
                "match_end_date": comp["match_end_date"],
                "entry_user_limit": "NO",
                "entry_user_num": comp["entry_user_num"],
                "entry_user_max": comp["entry_user_max"],
                "entry_limit_division": "NO",
                "entry_limit_division_min": "NONE",
                "entry_limit_division_max": "NONE",
                "banner_file_name": comp["banner_file_name"],
                "is_exist_overview_info": "YES" if comp["overview_info"] else "NO",
                "is_exist_participation_right": "YES",
                "is_exist_rewardInfo": "YES",
                "compe_license": comp["compe_license"],
                "is_e_sports": "YES",
                "is_pesleague_stadium": "YES",
            }
        )
        compe_regulation = packb(
            {
                "match_time": comp["match_time"],
                "condition": comp["condition"],
                "ranking_match_num": comp["ranking_match_num"],
                "trade_num": comp["trade_num"],
                "extra_time": "NO",
                "pk": "NO",
                "guest": "NO",
                "is_equalization": comp["is_equalization"],
                "is_3member_coop": "NO",
            }
        )
        log.info(
            "[%s] CMD_GET_PESLEAGUE_COMPE_INFO pid=%d compe_id=%d round_id=%d entry=%s team=%d",
            session.peer,
            pid,
            comp["compe_id"],
            comp["round_id"],
            "YES" if entry else "NO",
            int(entry["team_id"]) if entry else 0,
        )
        return {
            "compe_data": compe_data,
            "entry_compe": "YES" if entry else "NO",
            "team_id": int(entry["team_id"]) if entry else 0,
            "clan_info": _empty_clan_info(),
            "compe_regulation": compe_regulation,
            "eula_url": "",
        }

    def _cmd_get_pesleague_compe_overview_info(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        compe_id = int(req.get("compe_id") or session.extra.get("pesleague_compe_id") or 101)
        round_id = int(req.get("round_id") or session.extra.get("pesleague_round_id") or 1)
        comp = self.db.get_pesleague_competition(compe_id, round_id)
        text = comp["overview_info"] if comp else ""
        return {"overview_info": text}

    def _cmd_get_pesleague_compe_participation_right(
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
        pts = int(entry["points"]) if entry else 0
        matches = int(entry["match_num"]) if entry else 0
        qualified = matches >= comp["need_match_num"] and pts >= comp["need_point"]
        return {
            "participation_right": packb(
                {
                    "compe_id": comp["compe_id"],
                    "round_id": comp["round_id"],
                    "compe_name": comp["compe_name"],
                    "banner_file_name": comp["banner_file_name"],
                    "compe_type": comp["compe_type"],
                    "start_date": comp["start_date"],
                    "end_date": comp["end_date"],
                    "need_match_num": comp["need_match_num"],
                    "need_point": comp["need_point"],
                    "player_point": pts,
                    "clan_name": "",
                    "clan_owner_pid": 0,
                    "clan_owner_name": _empty_user_name(),
                    "is_get": "YES" if qualified else "NO",
                }
            )
        }

    def _cmd_get_pesleague_compe_team_list(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        return {
            "team_list": list(_OFFICIAL_TEAM_IDS),
            "team_list_num": len(_OFFICIAL_TEAM_IDS),
        }

    def _cmd_join_pesleague_compe(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else 0
        compe_id = int(req.get("compe_id") or session.extra.get("pesleague_compe_id") or 101)
        round_id = int(req.get("round_id") or session.extra.get("pesleague_round_id") or 1)
        team_id = int(req.get("team_id") or 0)
        comp = self.db.get_pesleague_competition(compe_id, round_id)
        if comp is None:
            return {"result": "ERR_COMPE_NOTFOUND"}
        self.db.join_pesleague_competition(comp["compe_id"], comp["round_id"], pid, team_id)
        session.extra["pesleague_compe_id"] = comp["compe_id"]
        session.extra["pesleague_round_id"] = comp["round_id"]
        log.info(
            "[%s] CMD_JOIN_PESLEAGUE_COMPE pid=%d compe_id=%d round_id=%d team_id=%d",
            session.peer,
            pid,
            comp["compe_id"],
            comp["round_id"],
            team_id,
        )
        return {}

    def _cmd_leave_pesleague_compe(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else 0
        compe_id = req.get("compe_id") or session.extra.get("pesleague_compe_id")
        round_id = req.get("round_id") or session.extra.get("pesleague_round_id")
        removed = self.db.leave_pesleague_competition(
            pid,
            compe_id=int(compe_id) if compe_id else None,
            round_id=int(round_id) if round_id else None,
        )
        session.extra.pop("pesleague_compe_id", None)
        session.extra.pop("pesleague_round_id", None)
        log.info(
            "[%s] CMD_LEAVE_PESLEAGUE_COMPE pid=%d compe_id=%s removed=%d",
            session.peer,
            pid,
            compe_id,
            removed,
        )
        return {}
