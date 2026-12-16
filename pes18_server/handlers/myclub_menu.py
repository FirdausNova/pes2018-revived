"""PES 2018 myClub main menu, divisions, squad selection, bonuses, and feed handlers."""

from __future__ import annotations

from typing import Any

from ..msgpack_codec import packb
from ..myclub_store.serializers import pack_myclub_item
from .session import ClientSession


def _pack_myclub_division_entry(rating: int) -> bytes:
    return packb(
        {
            "division": "D12",
            "demotion_point": 0,
            "promotion_point": 3,
            "doublerank_promotion_point": 9,
            "other_match_num": 10,
            "match_record": packb(
                {
                    "win_count": 0,
                    "draw_count": 0,
                    "lose_count": 0,
                    "win_s_max": 0,
                    "rating": rating,
                }
            ),
            "match_history_list": [],
        }
    )


def _pack_empty_present() -> bytes:
    return packb(
        {
            "present_id": 0,
            "name": "",
            "title": "",
            "body": "",
            "entity_id": 0,
            "grade": 0,
            "skill": "",
            "player_level": 0,
            "contract_term": 0,
            "present_type": "NONE",
            "item": packb(
                {
                    "item_type": "",
                    "item_variation": "",
                    "item_effect_arg": 0,
                    "count": 0,
                    "pes_point_price": 0,
                }
            ),
            "date": 0,
            "count": 0,
            "team_id": 0,
            "nation_id": 0,
        }
    )


class MyClubMenuHandlersMixin:
    """myClub Main Menu, Division Info, Squad Gameplan, and Bonus handlers.

    Expects on `self` (provided by CommandDispatcher / Database):
      - `self.db`: Database (with MyClubStoreMixin)
      - `self._resolve_session_player(session, req)` (from PlayerHandlersMixin)
    """

    def _myclub_menu_routes(self) -> dict[str, Any]:
        return {
            "CMD_GET_MYCLUB_SQUAD_GAMEPLAN": self._cmd_get_myclub_squad_gameplan,
            "CMD_SET_MYCLUB_MAIN_SQUAD": self._cmd_set_myclub_main_squad,
            "CMD_SET_MYCLUB_CLOUD_SQUAD": self._cmd_set_myclub_cloud_squad,
            "CMD_GET_MYCLUB_ITEMLIST": self._cmd_get_myclub_itemlist,
            "CMD_GET_MYCLUB_DIVISION_INFO": self._cmd_get_myclub_division_info,
            "CMD_FINISH_MYCLUB_SEASON": self._cmd_finish_myclub_season,
            "CMD_GET_MYCLUB_LOGIN_BONUS": self._cmd_get_myclub_login_bonus,
            "CMD_GET_MYCLUB_CLOUDMATCH_BONUS": self._cmd_get_myclub_cloudmatch_bonus,
            "CMD_GET_MYCLUB_MAINMENU_INFO": self._cmd_get_myclub_mainmenu_info,
            "CMD_GET_MYCLUB_AGENTLIST": self._cmd_get_myclub_agentlist,
            "CMD_GET_MYCLUB_MARKET_AGENTLIST": self._cmd_get_myclub_market_agentlist,
            "CMD_GET_MYCLUB_EVENT_FEED": self._cmd_get_myclub_event_feed,
        }

    def _cmd_get_myclub_squad_gameplan(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_14192FFAC..0x141930010
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        squad_id = int(req.get("squad_id") or 0)
        gp_data = self.db.get_myclub_squad_gameplan(pid, squad_id)
        return {"gameplan_data_size": len(gp_data), "gameplan_data": gp_data}

    def _cmd_set_myclub_main_squad(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe ctor 0x14199A239 (empty response)
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        squad_id = int(req.get("squad_id") or 0)
        if pid > 0 and squad_id > 0:
            self.db.set_myclub_main_squad(pid, squad_id)
        return {}

    def _cmd_set_myclub_cloud_squad(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe ctor 0x141990809 (empty response)
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        squad_id = int(req.get("cloud_squad_id") or 0)
        if pid > 0 and squad_id > 0:
            self.db.set_myclub_cloud_squad(pid, squad_id)
        return {}

    def _cmd_get_myclub_itemlist(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_1419695AB..0x141969B36
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        rows = self.db.list_myclub_items(pid) if pid > 0 else []
        packed = [pack_myclub_item(r) for r in rows]
        return {"item_list": packed, "item_list_num": len(packed)}

    def _cmd_get_myclub_division_info(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_141A7E1FB..0x141A7F089:
        # division_info is a 2-element array [Divisions, Divisions SIM] of packb structs
        p = self._resolve_session_player(session, req)
        rating = p.rating if p else 400
        entry = _pack_myclub_division_entry(rating)
        return {"division_info": [entry, entry]}

    def _cmd_finish_myclub_season(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_141A797F1
        return {"player_extend_ticket_num": 0}

    def _cmd_get_myclub_login_bonus(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_14196F2AB..0x141970283
        return {
            "login_bonus_list": [],
            "login_bonus_list_num": 0,
            "today_bonus_number": 0,
            "is_bonus": "NO",
        }

    def _cmd_get_myclub_cloudmatch_bonus(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_141989BA1..0x14198C30C
        return {
            "cloud_bonus": _pack_empty_present(),
            "match_num": 0,
            "win_num": 0,
            "lose_num": 0,
            "draw_num": 0,
            "match_list": [],
            "match_list_num": 0,
        }

    def _cmd_get_myclub_mainmenu_info(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_1419CC251..0x1419CD95E
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        inbox = self.db.list_myclub_inbox(pid, unclaimed_only=True) if pid > 0 else []
        return {
            "com_countWin_num": 0,
            "com_match_num": 0,
            "cpu_level": "NORMAL",
            "oppo_level": 0,
            "com_result_list_num": 0,
            "com_result_list": [],
            "rank": 1,
            "rank_total_num": 1,
            "rank_coach": 1,
            "rank_coach_total_num": 1,
            "present_num": len(inbox),
            "scount_num": 0,
            "resume_match": "NO",
            "exist_compe": "NO",
            "exist_compe_joinnable": "NO",
            "exist_vscom_challenge": "NO",
            "exist_vscom_challenge_not_cleared": "NO",
            "exist_online_challenge": "NO",
            "exist_online_challenge_not_cleared": "NO",
            "is_free_enable": "YES",
            "is_coop_enable": "NO",
            "is_pesleague_enable": "NO",
            "game_result_wdl": [],
            "is_auction_state_changed": "NO",
            "achievement_info": packb(
                {
                    "achievement_num": 0,
                    "achievement_total_num": 0,
                    "achievement_notice_kind": "NONE",
                }
            ),
        }

    def _cmd_get_myclub_agentlist(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_1419848AB..0x141985476
        return {"agent_list": [], "agent_list_num": 0}

    def _cmd_get_myclub_market_agentlist(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_1418E177B..0x1418E2343
        return {"market_agent_list": [], "market_agent_list_num": 0}

    def _cmd_get_myclub_event_feed(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_141956C8E..0x141957C13
        return {"news_info": [], "news_user": []}
