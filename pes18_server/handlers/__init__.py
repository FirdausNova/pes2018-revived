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

import base64
import hashlib
import logging
import secrets
import time
from typing import Any

from ..config import RESULT_OK, ServerConfig
from ..database import Database, PlayerRecord
from ..msgpack_codec import packb, unpackb
from .gate import GateHandlersMixin
from .lobby import LobbyHandlersMixin
from .player import PlayerHandlersMixin
from .room import RoomHandlersMixin
from .session import ClientSession

log = logging.getLogger("pes18.handlers")

__all__ = ["ClientSession", "CommandDispatcher"]


class CommandDispatcher(GateHandlersMixin, PlayerHandlersMixin, LobbyHandlersMixin, RoomHandlersMixin):
    def __init__(self, cfg: ServerConfig, db: Database) -> None:
        self.cfg = cfg
        self.db = db
        self._active_sessions: dict[str, ClientSession] = {}
        self._ip_slots: dict[tuple[str, str], int] = {}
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
            "CMD_REQWATCHL_BLOCK_MATCH_LIST": self._cmd_noop_ok,
            "CMD_CHECK_CHEAT": self._cmd_noop_ok,
            "CMD_REQWATCHL_ROOMLIST": self._cmd_reqwatchl_roomlist,
            "CMD_CREATEJOIN_ROOM": self._cmd_createjoin_room,
            "CMD_JOIN_ROOM_NTL": self._cmd_join_room_ntl,
            "CMD_LEAVE_ROOM": self._cmd_leave_room,
            "CMD_REQWATCHL_ROOMPLAYERLIST_NTL": self._cmd_reqwatchl_roomplayerlist_ntl,
            "CMD_WATCH_ROOMSTATE": self._cmd_watch_roomstate,
            "CMD_SET_ROOM_OPTION": self._cmd_set_room_option,
            "CMD_SET_GAMEENV": self._cmd_set_gameenv,
            "CMD_SEND_TEXTCHAT": self._cmd_noop_ok,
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
            "CMD_GET_ENTRY_GAME": self._cmd_entry_game,
            "CMD_SET_GAMEMEMBER": self._cmd_set_gamemember,
            "CMD_SET_GAMEMEMBERENV": self._cmd_noop_ok,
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
            "CMD_SET_GAMETEAM": self._cmd_set_gameteam,
            "CMD_SEND_ABNORMALEND": self._cmd_send_abnormalend,
            "CMD_SEND_MATCH_TEAM_INFO": self._cmd_noop_ok,
            "CMD_SEND_STATS_DATA": self._cmd_send_stats_data,
            "CMD_SEND_GAME_RESULT": self._cmd_send_game_result,
            "CMD_REQ_GAMEADDPOINT": self._cmd_noop_ok,
            "CMD_GET_GAME_TEAM_LIST": self._cmd_noop_ok,
            "CMD_GET_MATCH_ANALYZE_ENV": self._cmd_noop_ok,
            "CMD_GET_MANNER_WARN": self._cmd_noop_ok,
            "CMD_GET_DMM_NOTIFICATION": self._cmd_noop_ok,
            "CMD_GET_DMM_ONLINE_NEWS": self._cmd_noop_ok,
            "CMD_DISCONNECT": self._cmd_disconnect,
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
        if session.current_pid is not None:
            self.db.leave_room(session.current_pid)
            self.db.leave_all_lobbies(session.current_pid)

    # --- Handlers ---

    def _cmd_entry_game(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified response schema in sub_1419EB8C0: entryflag is string, gameNum is int
        pid = session.current_pid or 0
        rm = self.db.get_room_for_player(pid)
        entry_val = str(req.get("entry") or "TRUE")
        if rm is None:
            return {"entryflag": entry_val, "gameNum": 1}
        rm.listening.add(pid)
        if entry_val.upper() in ("TRUE", "1", "YES"):
            if pid not in rm.entries:
                taken = set(rm.entries.values())
                rm.entries[pid] = next(n for n in range(1, len(taken) + 2) if n not in taken)
        else:
            rm.entries.pop(pid, None)
        eg = [packb({"pid": p, "entryNum": e_no, "gameNum": rm.game_no}) for p, e_no in rm.entries.items()]
        for m in rm.members:
            self._push_to_pid(m, "CMD_WATCH_ENTRY_GAME", {"entry_count": len(eg), "entrygame": eg})
        all_players = [self._pack_room_player_entry(rm, i, m) for i, m in enumerate(rm.members)]
        self._broadcast_roomplayerlist_update(rm, "UPDATE", all_players)
        log.info("[%s] CMD_ENTRY_GAME room_id=%d pid=%d entry=%s entries=%s", session.peer, rm.room_id, pid, entry_val, rm.entries)
        return {
            "entryflag": entry_val,
            "gameNum": rm.game_no,
        }

    def _cmd_set_gamemember(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = session.current_pid or 0
        rm = self.db.get_room_for_player(pid)
        if rm is None or rm.owner_pid != pid or rm.state != "WAITING":
            return {}
        if len(rm.members) < 2 or len(rm.entries) == 0:
            log.info(
                "[%s] CMD_SET_GAMEMEMBER room_id=%d waiting (members=%s entries=%s)",
                session.peer,
                rm.room_id,
                rm.members,
                rm.entries,
            )
            return {}
        # Ensure owner is also marked entered if owner triggered Start Match via CMD_SET_GAMEMEMBER
        if rm.owner_pid not in rm.entries:
            taken = set(rm.entries.values())
            rm.entries[rm.owner_pid] = next(n for n in range(1, len(taken) + 2) if n not in taken)
        rm.state = "SETENV"
        rm.left_game.clear()
        gameenv_bytes = rm.gameenv_bytes or packb(
            {
                "cpuLevel": "HARDEST",
                "gametime": 10,
                "injury": "YES",
                "ball_type": 19,
                "exGame": "NO",
                "pkOnOff": "NO",
                "substitution": 3,
                "limitTime": "MIDDLE",
            }
        )
        for m in rm.members:
            self._push_to_pid(m, "CMD_WATCH_DECIDE_GAMEENV", {"game_env": gameenv_bytes})
            self._push_to_pid(
                m,
                "CMD_WATCH_ROOMSTATE",
                {"event": "StateChanged", "state": "SETENV", "owner_pid": rm.owner_pid, "password": ""},
            )
        rooms = self.db.get_rooms_in_lobby(rm.lobby_id)
        idx = next((i for i, r in enumerate(rooms, 1) if r.room_id == rm.room_id), 1)
        self._broadcast_roomlist_update(rm.lobby_id, "UPDATE", [self._pack_room_entry(rm, idx)])
        log.info("[%s] CMD_SET_GAMEMEMBER room_id=%d -> Match SETENV started for members=%s", session.peer, rm.room_id, rm.members)
        return {}

    def _cmd_leave_game(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = session.current_pid or 0
        rm = self.db.get_room_for_player(pid)
        if rm is None:
            return {}
        rm.left_game.add(pid)
        if rm.state != "WAITING" and rm.left_game >= set(rm.members):
            rm.state = "WAITING"
            rm.entries.clear()
            rm.left_game.clear()
            rm.game_no += 1
            for m in rm.members:
                self._push_to_pid(
                    m,
                    "CMD_WATCH_ROOMSTATE",
                    {"event": "StateChanged", "state": "WAITING", "owner_pid": rm.owner_pid, "password": ""},
                )
            rooms = self.db.get_rooms_in_lobby(rm.lobby_id)
            idx = next((i for i, r in enumerate(rooms, 1) if r.room_id == rm.room_id), 1)
            self._broadcast_roomlist_update(rm.lobby_id, "UPDATE", [self._pack_room_entry(rm, idx)])
        return {}

    def _cmd_send_system_notice(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified schema: pid_list_num, pid_list, data -> forward as CMD_WATCH_SYSTEM_NOTICE (rqid=0)
        pid_list = req.get("pid_list") or []
        data = req.get("data", b"")
        targets = [int(p) for p in pid_list] if isinstance(pid_list, (list, tuple)) else []
        for target_pid in targets:
            self._push_to_pid(target_pid, "CMD_WATCH_SYSTEM_NOTICE", {"data": data})
        log.info(
            "[%s] CMD_SEND_SYSTEM_NOTICE from pid=%s -> targets=%s data_len=%d",
            session.peer,
            session.current_pid,
            targets,
            len(data) if isinstance(data, (bytes, bytearray, str)) else 0,
        )
        return {}

    def _cmd_send_notice(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid_list = req.get("pid_list") or []
        data = req.get("data", b"")
        targets = [int(p) for p in pid_list] if isinstance(pid_list, (list, tuple)) else []
        for target_pid in targets:
            self._push_to_pid(target_pid, "CMD_WATCH_NOTICE", {"data": data})
        log.info("[%s] CMD_SEND_NOTICE from pid=%s -> targets=%s", session.peer, session.current_pid, targets)
        return {}

    def _cmd_send_sync_notice(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid_list = req.get("pid_list") or []
        data = req.get("data", b"")
        targets = [int(p) for p in pid_list] if isinstance(pid_list, (list, tuple)) else []
        for target_pid in targets:
            self._push_to_pid(target_pid, "CMD_WATCH_SYNC_NOTICE", {"data": data})
        log.info("[%s] CMD_SEND_SYNC_NOTICE from pid=%s -> targets=%s", session.peer, session.current_pid, targets)
        return {}

    def _cmd_get_matchid(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = session.current_pid or 0
        rm = self.db.get_room_for_player(pid)
        match_id = str((100000 + rm.room_id * 100 + rm.game_no) if rm is not None else 100001)
        log.info("[%s] CMD_GET_MATCHID pid=%d -> match_id=%r", session.peer, pid, match_id)
        return {"match_id": match_id}

    def _cmd_get_ipandport_ntl(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        target_pid = int(req.get("pid") or session.current_pid or 0)
        ep = self.db.player_ntl_endpoints.get(target_pid, {})
        resp: dict[str, Any] = {
            "ntl_nat_type": int(ep.get("ntl_nat_type") or 0),
        }
        for k in ("host_addr", "reflexive_addr", "relayed_addr"):
            if ep.get(k) is not None:
                resp[k] = ep[k]
        return resp

    def _cmd_get_player_parameterlist(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in CommandObjectCmdGetPlayerParameterList::OnResponse (0x140edeaa0):
        # Empty param_playerlist skips the loop and overwrites the squad with zeros (40 OVR / GK / skinny).
        # Returning [""] * len(player_list) hits 0x140edeb20 (size==0) per player, copying all 0x5e real stats from local DB.
        plist = req.get("player_list")
        pcount = len(plist) if isinstance(plist, (list, tuple)) else 0
        sample = plist[:3] if isinstance(plist, (list, tuple)) else plist
        log.info(
            "[%s] CMD_GET_PLAYER_PARAMETERLIST pid=%s is_equalization=%r count=%d sample=%r",
            session.peer,
            req.get("pid"),
            req.get("is_equalization"),
            pcount,
            sample,
        )
        return {"param_playerlist": [""] * pcount}

    def _cmd_change_gamephase(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        log.info(
            "[%s] CMD_CHANGE_GAMEPHASE pid=%s phase=%r gtimer=%r",
            session.peer,
            session.current_pid,
            req.get("phase"),
            req.get("gtimer"),
        )
        return {}

    def _cmd_set_gameteam(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        log.info(
            "[%s] CMD_SET_GAMETEAM pid=%s home_team_id=%r away_team_id=%r",
            session.peer,
            session.current_pid,
            req.get("home_team_id"),
            req.get("away_team_id"),
        )
        return {}

    def _cmd_send_abnormalend(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        log.info(
            "[%s] CMD_SEND_ABNORMALEND pid=%s reason=%r error_code=%r",
            session.peer,
            session.current_pid,
            req.get("reason"),
            req.get("error_code"),
        )
        return {}

    def _cmd_send_stats_data(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        log.info("[%s] CMD_SEND_STATS_DATA pid=%s match_id=%r", session.peer, session.current_pid, req.get("match_id"))
        return {}

    def _cmd_send_game_result(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        log.info(
            "[%s] CMD_SEND_GAME_RESULT pid=%s reason=%r score=%r-%r phase=%r",
            session.peer,
            session.current_pid,
            req.get("gameend_reason"),
            req.get("home_score"),
            req.get("away_score"),
            req.get("game_phase"),
        )
        return {}

    def _cmd_send_ipandport_ntl(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        ep = {
            "host_addr": req.get("host_addr"),
            "reflexive_addr": req.get("reflexive_addr"),
            "relayed_addr": req.get("relayed_addr"),
            "ntl_nat_type": req.get("ntl_nat_type"),
        }
        decoded_addrs = {}
        for k in ("host_addr", "reflexive_addr", "relayed_addr"):
            v = ep[k]
            if isinstance(v, (bytes, bytearray)):
                try:
                    decoded_addrs[k] = unpackb(bytes(v))
                except Exception:
                    decoded_addrs[k] = f"raw({len(v)}B)"
            else:
                decoded_addrs[k] = v
        log.info(
            "[%s] CMD_SEND_IPANDPORT_NTL pid=%s ntl_nat_type=%r addrs=%s",
            session.peer,
            session.current_pid,
            ep["ntl_nat_type"],
            decoded_addrs,
        )
        session.extra["ntl_endpoints"] = ep
        if session.current_pid is not None:
            self.db.player_ntl_endpoints[session.current_pid] = ep
        return {}
