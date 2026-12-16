"""PES 2018 myClub command handlers (Phase 1 entry, profile, economy, and starter squad)."""

from __future__ import annotations

import logging
from typing import Any

from ..msgpack_codec import packb
from ..myclub_store import DEFAULT_LEVEL_NEED_EXP, PLAYER_LEVEL_MAX
from ..myclub_store.serializers import (
    pack_myclub_coach,
    pack_myclub_player,
    pack_myclub_squad,
)
from .session import ClientSession

log = logging.getLogger("pes18.handlers")


def _pack_pes_pname(name: str, pid: int) -> bytes:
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
            "psn_user_id": packb({"account_id": pid, "online_id": "", "is_valid_cache": "YES"}),
        }
    )


class MyClubHandlersMixin:
    """myClub Phase 1 entry handlers mixed into CommandDispatcher.

    Expects on `self` (provided by CommandDispatcher / Database):
      - `self.db`: Database (with MyClubStoreMixin)
      - `self._resolve_session_player(session, req)` (from PlayerHandlersMixin)
    """

    def _myclub_routes(self) -> dict[str, Any]:
        return {
            "CMD_GET_MYCLUB_SERVER_ENV": self._cmd_get_myclub_server_env,
            "CMD_REQWATCH_MYCLUB_AUCTION_REFUNDED_GP": self._cmd_reqwatch_myclub_auction_refunded_gp,
            "CMD_GET_MYCLUB_SPECIAL_COACH_DATA_LIST": self._cmd_get_myclub_special_coach_data_list,
            "CMD_GET_MYCLUB_PROCURABLE_GAMEPLAYERLIST": self._cmd_get_myclub_procurable_gameplayerlist,
            "CMD_GET_MYCLUB_MARKET_SCOUTLIST": self._cmd_get_myclub_market_scoutlist,
            "CMD_SET_MYCLUB_VSCOM_GAMERESULT": self._cmd_set_myclub_vscom_gameresult,
            "CMD_GET_MYCLUB_USER_INFO": self._cmd_get_myclub_user_info,
            "CMD_GET_MYCLUB_GAMEPLAYERLIST": self._cmd_get_myclub_gameplayerlist,
            "CMD_GET_MYCLUB_COACHLIST": self._cmd_get_myclub_coachlist,
            "CMD_GET_MYCLUB_SQUADLIST": self._cmd_get_myclub_squadlist,
        }

    def _cmd_get_myclub_server_env(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe sub_141945E1E..0x14194612C:
        # player_level_max (uint), player_level_need_exp/license_out_* (list[uint])
        return {
            "player_level_max": PLAYER_LEVEL_MAX,
            "player_level_need_exp": list(DEFAULT_LEVEL_NEED_EXP),
            "license_out_player_list": [],
            "license_out_coach_list": [],
        }

    def _cmd_reqwatch_myclub_auction_refunded_gp(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_1418D2A09: refunded_gp_list (array of packb)
        return {"refunded_gp_list": []}

    def _cmd_get_myclub_special_coach_data_list(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_1419A079B: special_coach_list (array of packb)
        return {"special_coach_list": []}

    def _cmd_get_myclub_procurable_gameplayerlist(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_141A82161: gameplayer_list (array of packb), gameplayer_list_num
        return {"gameplayer_list": [], "gameplayer_list_num": 0}

    def _cmd_get_myclub_market_scoutlist(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_14191B6BB: agent_list (array of packb), agent_list_num
        return {"agent_list": [], "agent_list_num": 0}

    def _cmd_set_myclub_vscom_gameresult(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_1418CE970..0x1418CFD44
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        name = p.name if p else ""
        rating = p.rating if p else 400
        reason = str(req.get("gameend_reason") or "NORMAL_END")
        return {
            "player_data": packb(
                {
                    "pid": pid,
                    "pes_pname": _pack_pes_pname(name, pid),
                    "rating_type": "RATING",
                    "rating": rating,
                    "oldrating": rating,
                    "rating_boost_type": "NONE",
                    "rating_boost_rate": 100,
                    "rating_compe": rating,
                    "team_id": 0,
                    "side": "HOME",
                    "contWin_num": p.cont_win_num if p else 0,
                    "is_first": "NO",
                }
            ),
            "gameend_reason": reason,
        }

    def _cmd_get_myclub_user_info(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_141A8F0C2..0x141A8FF7B
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        prof = self.db.ensure_myclub_profile(pid, p.name if p else "")
        extras = self.db.get_myclub_profile_extras(pid)
        return {
            "gp": int(prof["gp"]),
            "pes_point": int(prof["pes_point"]),
            "progress_status": str(prof["progress_status"]),
            "team_name": str(prof["team_name"]),
            "team_name_short": str(prof["team_name_short"]),
            "base_team_id": int(prof["base_team_id"]),
            "extend_team_player_max_gp": 10000,
            "extend_team_player_max_pes_point": 100,
            "extend_team_player_max_discount_gp": 0,
            "extend_team_player_max_discount_pes_point": 0,
            "extend_team_player_max_discount_rate": 0,
            "extend_team_scout_max_gp": 10000,
            "extend_team_scout_max_pes_point": 100,
            "extend_team_scout_max_discount_gp": 0,
            "extend_team_scout_max_discount_pes_point": 0,
            "extend_team_scout_max_discount_rate": 0,
            "total_get_player_num": int(prof["total_get_player_num"]),
            "norma_point_division": 15,
            "norma_point_sim": 15,
            "norma_point_vscom": 15,
            "scout_agent_max": int(prof["scout_slot_max"]),
            "tutorial_get_person_id": 0,
            "tutorial_job_change_player_id": 0,
            "tutorial_target_player_id": 0,
            "team_name_commentary_id": int(extras.get("commentary_id") or 0),
            "home_town": packb(
                {
                    "nation_id": int(extras.get("hometown_nation_id") or 0),
                    "label": str(extras.get("hometown_label") or ""),
                    "name": str(extras.get("hometown_name") or ""),
                }
            ),
        }

    def _cmd_get_myclub_gameplayerlist(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_1418D9AEC..0x1418DB404
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        pname = p.name if p else ""
        prof = self.db.ensure_myclub_profile(pid, pname)
        rows = self.db.list_myclub_players(pid, pname)
        packed = [pack_myclub_player(r) for r in rows]
        return {
            "gameplayer_list": packed,
            "gameplayer_list_num": len(packed),
            "gameplayer_list_max": int(prof["player_slot_max"]),
        }

    def _cmd_get_myclub_coachlist(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_14199C03B..0x14199D340
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        rows = self.db.list_myclub_coaches(pid, p.name if p else "")
        packed = [pack_myclub_coach(r) for r in rows]
        return {"coach_list": packed, "coach_list_num": len(packed)}

    def _cmd_get_myclub_squadlist(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_14193DA47..0x14193E80A
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        pname = p.name if p else ""
        prof = self.db.ensure_myclub_profile(pid, pname)
        player_by_id = {int(r["gameplayer_id"]): r for r in self.db.list_myclub_players(pid, pname)}
        squads = self.db.list_myclub_squads(pid, pname)
        packed = [pack_myclub_squad(s, player_by_id) for s in squads]
        return {
            "squad_list": packed,
            "squad_list_num": len(packed),
            "main_squad_id": int(prof["main_squad_id"]),
            "cloud_squad_id": int(prof["cloud_squad_id"]),
        }
