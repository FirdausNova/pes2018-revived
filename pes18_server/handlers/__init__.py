"""Command router for PES 2018 TCP (MessagePack over NclMio) protocol.

All request/response field names below were extracted directly from PES2018.exe .idata:
  - CMD_GET_SVRVERSION       @ 0x14258f328
  - CMD_GET_URLLIST          @ 0x14258f7d8
  - CMD_GET_CHALLENGECODE    @ 0x142584118
  - CMD_LOGIN                @ 0x142592128
  - CMD_GET_MAINTENANCE_INFO @ 0x1425525f8
  - CMD_GET_GLOBALINFOTITLELIST @ 0x142578b88
  - CMD_GET_PRIVATEINFOTITLELIST @ 0x14254f648
  - CMD_GET_INFOBODY         @ 0x14257c588
  - CMD_GET_PLAYERLIST       @ 0x14258d3b8
  - CMD_CREATE_PLAYER        @ 0x1425831e8
  - CMD_SET_CURRENTPLAYER    @ 0x142596ce0
  - CMD_GET_PLAYERINFO       @ 0x1425b8fc0
  - CMD_GET_LOBBYLIST        @ 0x14258c798
  - CMD_GET_LOBBYINFO        @ 0x14258c398
  - CMD_JOIN_LOBBY           @ 0x142590718
  - CMD_LEAVE_LOBBY          @ 0x142579be8
  - CMD_CREATEJOIN_ROOM      @ 0x142582d68
  - CMD_JOIN_ROOM_NTL        @ 0x142591068
  - CMD_LEAVE_ROOM           @ 0x14257d348
  - CMD_ENTRY_GAME           @ 0x142583548
  - CMD_SEND_HEARTBEAT       @ 0x1425bc028
  - CMD_DISCONNECT           @ 0x1425bc378
  - CMD_GET_SERVER_ENV       @ 0x1425bcd58
  - CMD_GET_DLC_FILELIST     @ 0x14258b630
"""

from __future__ import annotations

from collections import OrderedDict
import logging
import time
from typing import Any

from ..config import RESULT_OK, ServerConfig
from ..database import Database
from .competition import CompetitionHandlersMixin
from .competition_playoff import CompetitionPlayoffHandlersMixin
from .competition_rankings import CompetitionRankingsHandlersMixin
from .coop_clans import CoopClansHandlersMixin
from .coop_matching import CoopMatchingHandlersMixin
from .coop_rooms import CoopRoomsHandlersMixin
from .divisions import DivisionHandlersMixin
from .dmm_notifications import DmmHandlersMixin
from .gate import GateHandlersMixin
from .lobby import LobbyHandlersMixin
from .match import MatchHandlersMixin
from .myclub import MyClubHandlersMixin
from .myclub_actions import MyClubActionsHandlersMixin
from .myclub_agents import MyClubAgentsHandlersMixin
from .myclub_auctions import MyClubAuctionsHandlersMixin
from .myclub_compev import MyClubCompevHandlersMixin
from .myclub_coop import MyClubCoopHandlersMixin
from .myclub_divisions import MyClubDivisionsHandlersMixin
from .myclub_inbox import MyClubInboxHandlersMixin
from .myclub_managers import MyClubManagersHandlersMixin
from .myclub_menu import MyClubMenuHandlersMixin
from .myclub_onboarding import MyClubOnboardingHandlersMixin
from .myclub_polish import MyClubPolishHandlersMixin
from .myclub_store_shop import MyClubStoreShopMixin
from .myclub_training import MyClubTrainingHandlersMixin
from .myclub_vscom import MyClubVscomHandlersMixin
from .pesleague import PesLeagueHandlersMixin
from .pesleague_stats import PesLeagueStatsHandlersMixin
from .player import PlayerHandlersMixin
from .quickmatch import QuickMatchHandlersMixin
from .quickmatch_relay import QuickMatchRelayHandlersMixin
from .results import ResultsHandlersMixin
from .room import RoomHandlersMixin
from .room_push import RoomPushMixin
from .session import ClientSession
from .teamplay import TeamPlayHandlersMixin

log = logging.getLogger("pes18.handlers")

__all__ = ["ClientSession", "CommandDispatcher"]


class CommandDispatcher(
    GateHandlersMixin,
    DmmHandlersMixin,
    PlayerHandlersMixin,
    LobbyHandlersMixin,
    RoomPushMixin,
    RoomHandlersMixin,
    TeamPlayHandlersMixin,
    MatchHandlersMixin,
    QuickMatchHandlersMixin,
    QuickMatchRelayHandlersMixin,
    DivisionHandlersMixin,
    CoopRoomsHandlersMixin,
    CoopClansHandlersMixin,
    CoopMatchingHandlersMixin,
    CompetitionHandlersMixin,
    CompetitionRankingsHandlersMixin,
    CompetitionPlayoffHandlersMixin,
    PesLeagueHandlersMixin,
    PesLeagueStatsHandlersMixin,
    MyClubHandlersMixin,
    MyClubMenuHandlersMixin,
    MyClubInboxHandlersMixin,
    MyClubActionsHandlersMixin,
    MyClubTrainingHandlersMixin,
    MyClubAgentsHandlersMixin,
    MyClubManagersHandlersMixin,
    MyClubAuctionsHandlersMixin,
    MyClubVscomHandlersMixin,
    MyClubCompevHandlersMixin,
    MyClubCoopHandlersMixin,
    MyClubDivisionsHandlersMixin,
    MyClubPolishHandlersMixin,
    MyClubOnboardingHandlersMixin,
    MyClubStoreShopMixin,
    ResultsHandlersMixin,
):
    def __init__(self, cfg: ServerConfig, db: Database, dlc_store: Any | None = None) -> None:
        self.cfg, self.db, self.dlc_store = cfg, db, dlc_store
        self._active_sessions: dict[str, ClientSession] = {}
        self._ip_slots: OrderedDict[tuple[str, str], int] = OrderedDict()
        self._pending_menu_leases: dict[tuple[str, str], list[tuple[int, int, str, float]]] = {}
        self._routes = {
            "CMD_GET_SVRLIST": self._cmd_get_svrlist,
            "CMD_GET_SVRVERSION": self._cmd_get_svrversion,
            "CMD_GET_SVRTIME": self._cmd_get_svrtime,
            "CMD_GET_URLLIST": self._cmd_get_urllist,
            "CMD_GET_SERVER_ENV": self._cmd_get_server_env,
            "CMD_GET_CHALLENGECODE": self._cmd_get_challengecode,
            "CMD_LOGIN": self._cmd_login,
            "CMD_GET_MAINTENANCE_INFO": self._cmd_get_maintenance_info,
            "CMD_GET_GLOBALINFOTITLELIST": self._cmd_get_globalinfotitlelist,
            "CMD_GET_PRIVATEINFOTITLELIST": self._cmd_get_privateinfotitlelist,
            "CMD_GET_INFOBODY": self._cmd_get_infobody,
            "CMD_GET_DLC_FILELIST": self._cmd_get_dlc_filelist,
            "CMD_GET_PLAYERLIST": self._cmd_get_playerlist,
            "CMD_CREATE_PLAYER": self._cmd_create_player,
            "CMD_SET_CURRENTPLAYER": self._cmd_set_currentplayer,
            "CMD_GET_PLAYERINFO": self._cmd_get_playerinfo,
            "CMD_SET_PLAYERPROFILE": self._cmd_set_playerprofile,
            "CMD_SET_AVATAR": self._cmd_set_avatar,
            "CMD_SET_GAMEPLAN": self._cmd_set_gameplan,
            "CMD_GET_GAMEPLAN": self._cmd_get_gameplan,
            "CMD_CHECK_STRING": self._cmd_check_string,
            "CMD_GET_MATCHREJECTLIST": self._cmd_get_matchrejectlist,
            "CMD_GET_LOBBYLIST": self._cmd_get_lobbylist,
            "CMD_GET_LOBBYINFO": self._cmd_get_lobbyinfo,
            "CMD_JOIN_LOBBY": self._cmd_join_lobby,
            "CMD_LEAVE_LOBBY": self._cmd_leave_lobby,
            "CMD_GET_BLOCKLIST": self._cmd_get_blocklist,
            "CMD_JOIN_BLOCK": self._cmd_join_block,
            "CMD_LEAVE_BLOCK": self._cmd_leave_block,
            "CMD_REQWATCH_BLOCK": self._cmd_noop_ok,
            "CMD_REQWATCHL_BLOCK_MATCH_LIST": self._cmd_reqwatchl_block_match_list,
            "CMD_CHECK_CHEAT": self._cmd_noop_ok,
            "CMD_REQWATCHL_ROOMLIST": self._cmd_reqwatchl_roomlist,
            "CMD_CREATEJOIN_ROOM": self._cmd_createjoin_room,
            "CMD_JOIN_ROOM_NTL": self._cmd_join_room_ntl,
            "CMD_LEAVE_ROOM": self._cmd_leave_room,
            "CMD_REQWATCHL_ROOMPLAYERLIST_NTL": self._cmd_reqwatchl_roomplayerlist_ntl,
            "CMD_WATCH_ROOMSTATE": self._cmd_watch_roomstate,
            "CMD_SET_ROOM_OPTION": self._cmd_set_room_option,
            "CMD_SET_GAMEENV": self._cmd_set_gameenv,
            "CMD_SEND_TEXTCHAT": self._cmd_send_textchat,
            "CMD_WATCH_TEXTCHAT": self._cmd_noop_ok,
            "CMD_SEND_SYSTEM_NOTICE": self._cmd_send_system_notice,
            "CMD_WATCH_SYSTEM_NOTICE": self._cmd_noop_ok,
            "CMD_SEND_NOTICE": self._cmd_send_notice,
            "CMD_WATCH_NOTICE": self._cmd_noop_ok,
            "CMD_SEND_SYNC_NOTICE": self._cmd_send_sync_notice,
            "CMD_WATCH_SYNC_NOTICE": self._cmd_noop_ok,
            "CMD_GET_MATCHID": self._cmd_get_matchid,
            "CMD_WATCHEND_LOBBY_MATCH_LIST": self._cmd_noop_ok,
            "CMD_REQWATCH_ROOM_XUIDONE_LIST": self._cmd_noop_ok,
            "CMD_ENTRY_GAME": self._cmd_entry_game,
            "CMD_SET_GAMEMEMBER": self._cmd_set_gamemember,
            "CMD_LEAVE_GAME": self._cmd_leave_game,
            "CMD_WATCH_ENTRY_GAME": self._cmd_noop_ok,
            "CMD_WATCH_DECIDE_GAMEENV": self._cmd_noop_ok,
            "CMD_JOIN_ONLINE_MODE": self._cmd_noop_ok,
            "CMD_LEAVE_ONLINE_MODE": self._cmd_noop_ok,
            "CMD_SEND_LOG": self._cmd_send_log,
            "CMD_SEND_HEARTBEAT": self._cmd_send_heartbeat,
            "CMD_SEND_PSID": self._cmd_send_psid,
            "CMD_SET_LANGUAGE": self._cmd_set_language,
            "CMD_GET_GP_ACHIEVEMENT": self._cmd_get_gp_achievement,
            "CMD_SET_GP_ACHIEVEMENT": self._cmd_set_gp_achievement,
            "CMD_SEND_IPANDPORT_NTL": self._cmd_send_ipandport_ntl,
            "CMD_GET_IPANDPORT_NTL": self._cmd_get_ipandport_ntl,
            "CMD_GET_PLAYER_PARAMETERLIST": self._cmd_get_player_parameterlist,
            "CMD_CHANGE_GAMEPHASE": self._cmd_change_gamephase,
            "CMD_ADD_SCORE": self._cmd_add_score,
            "CMD_ADD_FOUL": self._cmd_add_foul,
            "CMD_SET_GAMETEAM": self._cmd_set_gameteam,
            "CMD_SEND_ABNORMALEND": self._cmd_send_abnormalend,
            "CMD_SEND_MATCH_TEAM_INFO": self._cmd_noop_ok,
            "CMD_SEND_STATS_DATA": self._cmd_send_stats_data,
            "CMD_SEND_GAME_RESULT": self._cmd_send_game_result,
            "CMD_GET_GAMERESULTS": self._cmd_get_gameresults,
            "CMD_REQ_GAMEADDPOINT": self._cmd_req_gameaddpoint,
            "CMD_GET_GAME_TEAM_LIST": self._cmd_get_game_team_list,
            "CMD_GET_OFTEN_USED_TEAM_LIST": self._cmd_get_often_used_team_list,
            "CMD_GET_QUICKMATCHOPTION": self._cmd_get_quickmatchoption,
            "CMD_SET_QUICKMATCHOPTION": self._cmd_set_quickmatchoption,
            "CMD_START_MATCHING": self._cmd_start_matching,
            "CMD_CANCEL_MATCHING": self._cmd_cancel_matching,
            "CMD_WATCH_MATCHING": self._cmd_noop_ok,
            "CMD_WATCH_MATCHING_CONDITION": self._cmd_noop_ok,
            "CMD_GET_GAMERELAY": self._cmd_get_gamerelay,
            "CMD_SET_GAMERELAY_CHECK_RES": self._cmd_set_gamerelay_check_res,
            "CMD_WATCH_GAMERELAY_CHECK_RES": self._cmd_noop_ok,
            "CMD_SEND_MATCHING_RESULT": self._cmd_send_matching_result,
            "CMD_GET_DIVISION_INFO": self._cmd_get_division_info,
            "CMD_GET_DIVISION_POINT_INFO": self._cmd_get_division_point_info,
            "CMD_FINISH_SEASON": self._cmd_finish_season,
            "CMD_GET_COMPLG_LIST": self._cmd_get_complg_list,
            "CMD_GET_COMPLG_INFO": self._cmd_get_complg_info,
            "CMD_GET_COMPLG_MYENTRY_COMPEID": self._cmd_get_complg_myentry_compeid,
            "CMD_JOIN_COMPLG_MODE": self._cmd_join_complg_mode,
            "CMD_JOIN_COMPLG": self._cmd_join_complg,
            "CMD_LEAVE_COMPLG": self._cmd_leave_complg,
            "CMD_LEAVE_COMPLG_MODE": self._cmd_leave_complg_mode,
            "CMD_SET_COMPLG_TEAM": self._cmd_set_complg_team,
            "CMD_GET_COMPLG_TEAM_DATA": self._cmd_get_complg_team_data,
            "CMD_REQWATCH_COMPLG_PLAYERNUM": self._cmd_reqwatch_complg_playernum,
            "CMD_REQWATCHL_COMPLG_MATCHLIST": self._cmd_reqwatchl_complg_matchlist,
            "CMD_GET_COMPLG_PRE_RESULTS": self._cmd_get_complg_pre_results,
            "CMD_GET_COMPLG_PLAYOFF_RESULTS": self._cmd_get_complg_playoff_results,
            "CMD_GET_COMPLG_TOURNAMENT": self._cmd_get_complg_tournament,
            "CMD_GET_COMPLG_MYRESULTS": self._cmd_get_complg_myresults,
            "CMD_GET_COMPLG_TEAMRANKING": self._cmd_get_complg_teamranking,
            "CMD_GET_COMPLG_GOALRANKING": self._cmd_get_complg_goalranking,
            "CMD_GET_COMPLG_ASSISTRANKING": self._cmd_get_complg_assistranking,
            "CMD_GET_COMPLG_COMMENDATION_DATA": self._cmd_get_complg_commendation_data,
            "CMD_GET_COMPLG_PLAYOFF_MATCH_NTL": self._cmd_get_complg_playoff_match_ntl,
            "CMD_GET_COMPLG_PLAYOFF_PLAY_OK": self._cmd_get_complg_playoff_play_ok,
            "CMD_ABSTAIN_COMPLG": self._cmd_abstain_complg,
            **self._extra_routes(),
            "CMD_GET_COOP_MAINMENU_INFO": self._cmd_get_coop_mainmenu_info,
            "CMD_GET_COOP_PROFILE": self._cmd_get_coop_profile,
            "CMD_GET_COOP_REJECT_LIST": self._cmd_get_coop_reject_list,
            "CMD_SET_COOP_REJECT": self._cmd_set_coop_reject,
            "CMD_GET_COOP_ROOMLIST": self._cmd_get_coop_roomlist,
            "CMD_CREATEJOIN_COOP_ROOM": self._cmd_createjoin_coop_room,
            "CMD_JOIN_COOP_ROOM": self._cmd_join_coop_room,
            "CMD_LEAVE_COOP_ROOM": self._cmd_leave_coop_room,
            "CMD_RETURN_COOP_ROOM": self._cmd_return_coop_room,
            "CMD_GET_COOP_ROOM_OPTION": self._cmd_get_coop_room_option,
            "CMD_SET_COOP_ROOM_OPTION": self._cmd_set_coop_room_option,
            "CMD_WATCH_COOP_ROOM_OPTION": self._cmd_noop_ok,
            "CMD_GET_COOP_ROOM_MEMBER": self._cmd_get_coop_room_member,
            "CMD_REQWATCHL_COOP_ROOM_MEMBER": self._cmd_reqwatchl_coop_room_member,
            "CMD_SET_COOP_ROOM_GUEST": self._cmd_noop_ok,
            "CMD_SET_COOP_MATCH_READY": self._cmd_set_coop_match_ready,
            "CMD_WATCH_BREAKUP_COOP_ROOM": self._cmd_noop_ok,
            "CMD_SET_COOP_ROOM_TO_MATCHING": self._cmd_set_coop_room_to_matching,
            "CMD_WATCH_COOP_ROOM_TO_MATCHING_MEMBER": self._cmd_noop_ok,
            "CMD_REQWATCH_ERROR_COOP_ROOM_TO_MATCHING": self._cmd_noop_ok,
            "CMD_WATCH_ERROR_COOP_ROOM_TO_MATCHING": self._cmd_noop_ok,
            "CMD_GET_COOP_ROOM_PLATFORM_SESSION": self._cmd_noop_ok,
            "CMD_SET_COOP_ROOM_PLATFORM_SESSION": self._cmd_noop_ok,
            "CMD_GET_COOP_QUICKMATCHOPTION": self._cmd_get_coop_quickmatchoption,
            "CMD_SET_COOP_QUICKMATCHOPTION": self._cmd_set_coop_quickmatchoption,
            "CMD_START_COOP_MATCHING": self._cmd_start_coop_matching,
            "CMD_CANCEL_COOP_MATCHING": self._cmd_cancel_coop_matching,
            "CMD_WATCH_COOP_MATCHING": self._cmd_noop_ok,
            "CMD_WATCH_COOP_MATCHING_CONDITION": self._cmd_noop_ok,
            "CMD_START_COOP_GROUP_MATCHING": self._cmd_start_coop_group_matching,
            "CMD_CANCEL_COOP_GROUP_MATCHING": self._cmd_cancel_coop_group_matching,
            "CMD_WATCH_COOP_GROUP_MATCHING": self._cmd_noop_ok,
            "CMD_START_COOP_VSCOM_OPPONENT": self._cmd_start_coop_vscom_opponent,
            "CMD_WATCH_COOP_VSCOM_OPPONENT": self._cmd_noop_ok,
            "CMD_GET_COOP_MATCH_DATA": self._cmd_get_coop_match_data,
            "CMD_SET_COOP_MATCH_DATA": self._cmd_set_coop_match_data,
            "CMD_GET_COOP_LEVEL_RESULT": self._cmd_get_coop_level_result,
            "CMD_GET_COOP_ASSIST_BEGINNER_BONUS": self._cmd_get_coop_assist_beginner_bonus,
            "CMD_SET_COOP_PLAYER_GRADE": self._cmd_noop_ok,
            "CMD_SEND_COOP_ALIVE": self._cmd_noop_ok,
            "CMD_GET_CLAN_INFO": self._cmd_get_clan_info,
            "CMD_GET_CLAN_LIST": self._cmd_get_clan_list,
            "CMD_CREATE_CLAN": self._cmd_create_clan,
            "CMD_LEAVE_CLAN": self._cmd_leave_clan,
            "CMD_GET_CLAN_SETTINGS": self._cmd_get_clan_settings,
            "CMD_SET_CLAN_SETTINGS": self._cmd_set_clan_settings,
            "CMD_GET_CLAN_SIMPLE_INFO_LIST": self._cmd_get_clan_simple_info_list,
            "CMD_GET_CLAN_REQUEST_LIST": self._cmd_get_clan_request_list,
            "CMD_GET_CLAN_PENDING_LIST": self._cmd_get_clan_pending_list,
            "CMD_GET_CLAN_MEMBER_MODE": self._cmd_get_clan_member_mode,
            "CMD_ENTRY_CLAN": self._cmd_entry_clan,
            "CMD_CANCEL_CLAN_ENTRY": self._cmd_cancel_clan_entry,
            "CMD_ACCEPT_CLAN_ENTRY": self._cmd_accept_clan_entry,
            "CMD_INVITE_CLAN": self._cmd_invite_clan,
            "CMD_CANCEL_CLAN_INVITE": self._cmd_cancel_clan_invite,
            "CMD_ACCEPT_CLAN_INVITE": self._cmd_accept_clan_invite,
            "CMD_CONFIRM_CLAN_REQUEST": self._cmd_confirm_clan_request,
            "CMD_REJECT_CLAN_REQUEST": self._cmd_reject_clan_request,
            "CMD_EXPEL_CLAN_MEMBER": self._cmd_expel_clan_member,
            "CMD_SET_GAMERELAY_ERROR": self._cmd_noop_ok,
            "CMD_SET_GAMERELAY_QUALITY": self._cmd_noop_ok,
            "CMD_SET_GAMERELAY_MATCH_QUALITY": self._cmd_noop_ok,
            "CMD_GET_MATCH_ANALYZE_ENV": self._cmd_get_match_analyze_env,
            "CMD_GET_MATCH_ANALYZE": self._cmd_get_match_analyze,
            "CMD_SEND_MATCH_ANALYZE": self._cmd_send_match_analyze,
            "CMD_GET_MANNER_WARN": self._cmd_get_manner_warn,
            "CMD_GET_DMM_NOTIFICATION": self._cmd_get_dmm_notification,
            "CMD_GET_DMM_ONLINE_NEWS": self._cmd_get_dmm_online_news,
            "CMD_SET_GAMEPLAYER_PLAYTIME": self._cmd_noop_ok,
            "CMD_GET_GAMERELAY_QUALITYCHECKLIST": self._cmd_get_gamerelay_qualitychecklist,
            "CMD_DISCONNECT": self._cmd_disconnect,
        }

    def _extra_routes(self) -> dict[str, Any]:
        return {
            **self._teamplay_routes(),
            "CMD_SET_DMM_NOTIFICATION_READ": self._cmd_set_dmm_notification_read,
            "CMD_WATCH_COMPLG_ABORT": self._cmd_noop_ok,
            "CMD_WATCH_COMPLG_END": self._cmd_noop_ok,
            "CMD_WATCH_COMPLG_END_MATCH": self._cmd_noop_ok,
            "CMD_WATCH_COMPLG_END_PRE": self._cmd_noop_ok,
            "CMD_WATCH_COMPLG_MATCH_START": self._cmd_noop_ok,
            "CMD_WATCH_COMPLG_MATCH_START_TIME": self._cmd_noop_ok,
            **self._pesleague_routes(),
            **self._pesleague_stats_routes(),
            **self._myclub_routes(),
            **self._myclub_menu_routes(),
            **self._myclub_inbox_routes(),
            **self._myclub_actions_routes(),
            **self._myclub_training_routes(),
            **self._myclub_agents_routes(),
            **self._myclub_managers_routes(),
            **self._myclub_auctions_routes(),
            **self._myclub_vscom_routes(),
            **self._myclub_compev_routes(),
            **self._myclub_coop_routes(),
            **self._myclub_divisions_routes(),
            **self._myclub_polish_routes(),
            **self._myclub_onboarding_routes(),
            **self._myclub_store_shop_routes(),
            **self._coop_social_routes(),
        }

    def dispatch(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        msgid = str(req.get("msgid", ""))
        rqid = int(req.get("rqid", 0))
        handler = self._routes.get(msgid)
        if handler is None:
            log.warning("[%s] Unhandled command %s (rqid=%d) keys=%s", session.peer, msgid, rqid, list(req.keys()))
            return {"msgid": msgid, "rqid": rqid, "result": RESULT_OK}
        log.info("[%s] -> %s (rqid=%d)", session.peer, msgid, rqid)
        resp = handler(session, req)
        resp.setdefault("msgid", msgid)
        resp.setdefault("rqid", rqid)
        resp.setdefault("result", RESULT_OK)
        return resp

    def cleanup_session(self, session: ClientSession) -> None:
        self._active_sessions.pop(session.peer, None)
        pid = session.current_pid
        if pid is not None:
            self._cleanup_quickmatch_player(pid)
            self._cleanup_coop_session_player(pid)
            self._cleanup_competition_session_player(pid)
            self._leave_room_and_broadcast(pid, exclude_peer=session.peer)
            self.db.leave_all_lobbies(pid)
            if not any(s.current_pid == pid for s in self._active_sessions.values()):
                self.db.cleanup_player_state(pid)
        self._prune_login_leases(time.monotonic())
        session.pending_pushes.clear()
        session.extra.clear()

    def close(self) -> None:
        """Break bound-method reference cycles and release in-memory session caches."""
        self._active_sessions.clear()
        self._ip_slots.clear()
        self.clear_login_leases()
        self._routes.clear()
