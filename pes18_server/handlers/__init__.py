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
from dataclasses import dataclass, field
from typing import Any

from ..config import RESULT_OK, ServerConfig
from ..database import Database, PlayerRecord
from ..msgpack_codec import packb, unpackb

log = logging.getLogger("pes18.handlers")


@dataclass
class ClientSession:
    peer: str
    challenge_code: str = ""
    account_id: int | None = None
    username: str = ""
    current_pid: int | None = None
    current_lobby_id: int | None = None
    seq_out: int = 1
    enhanced_mode: bool = False
    extra: dict[str, Any] = field(default_factory=dict)
    pending_pushes: list[dict[str, Any]] = field(default_factory=list)


class CommandDispatcher:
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

    def _cmd_get_svrlist(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in sub_141A2A270: each element of svrlist is a msgpack-packed raw byte string
        host = self.cfg.public_host
        port = self.cfg.gate_tcp_port
        svr_types = [
            "ACCOUNT",
            "MENU",
            "P2PMATCH",
            "LOBBY",
            "MATCH",
            "COMPOUND",
            "GAME",
            "MYCLUB",
            "CLAN",
            "COOP",
            "VDPCHAT",
        ]
        packed_list = [
            packb(
                {
                    "svrtype": st,
                    "svrport": port,
                    "svraddr": host,
                    "max_player_num": 1000,
                    "player_num": 0,
                    "svrgid": idx + 1,
                }
            )
            for idx, st in enumerate(svr_types)
        ]
        return {
            "server_num": len(packed_list),
            "svrlist": packed_list,
        }

    def _cmd_get_svrversion(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in sub_141A2C7D0: all 6 version fields are strings ("0.00" skips EULA fetch)
        return {
            "version": self.cfg.version,
            "patch_version": self.cfg.patch_version,
            "dlc_version": self.cfg.dlc_version,
            "eula_version": "0.00",
            "eula_myclub_version": "0.00",
            "livedata_version": self.cfg.livedata_version,
        }

    def _cmd_get_svrtime(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        return {
            "date": int(time.time()),
        }

    def _cmd_get_urllist(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in sub_141A2E1A0: each element of ulist is a msgpack-packed raw byte string
        base = f"http://{self.cfg.public_host}:{self.cfg.http_port}"
        ulist = [
            packb({"type": "AUTH_STEAM", "url": f"{base}/pes18/auth_steam"}),
            packb({"type": "AVATAR", "url": f"{base}/pes18/avatar"}),
            packb({"type": "INFO", "url": f"{base}/XME998-E1/info/"}),
            packb({"type": "GATEINFO", "url": f"{base}/ntl/api/GateInfo.php"}),
            packb({"type": "LIVE_UPDATE", "url": f"{base}/pes18/live_update"}),
            packb({"type": "LIVEDATA", "url": f"{base}/pes18/livedata"}),
            packb({"type": "FLOW", "url": f"{base}/pes18/flow"}),
        ]
        return {
            "url_num": len(ulist),
            "ulist": ulist,
        }

    def _cmd_get_server_env(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        return {
            "str": "",
        }

    def _cmd_get_challengecode(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        session.challenge_code = secrets.token_hex(16)
        return {
            "challenge_code": session.challenge_code,
        }

    def _cmd_login(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        base_username = str(req.get("username") or req.get("np_account_id") or f"player_{session.peer}")
        client_ip = session.peer.rsplit(":", 1)[0] if ":" in session.peer else session.peer
        active_account_ids = {
            s.account_id
            for peer, s in self._active_sessions.items()
            if peer != session.peer and s.account_id is not None
        }
        ip_key = (base_username, client_ip)
        is_local_host = client_ip in ("127.0.0.1", self.cfg.public_host)
        pinned_slot = self._ip_slots.get(ip_key)
        if pinned_slot is None and is_local_host:
            # Always reserve slot=1 for the local Windows host PC (192.168.18.10 / 127.0.0.1)
            pinned_slot = 1
            self._ip_slots[ip_key] = 1
        if pinned_slot is not None:
            slot = pinned_slot
            username = base_username if slot == 1 else f"{base_username}_p{slot}"
            account_id = self.db.resolve_login_account(username)
            if account_id in active_account_ids:
                while account_id in active_account_ids:
                    slot += 1
                    username = f"{base_username}_p{slot}"
                    account_id = self.db.resolve_login_account(username)
        else:
            # Non-local LAN clients (e.g., Arch Wine laptop) start from slot=2 so slot=1 stays reserved for local PC
            used_slots = {1} | {sl for (bu, _), sl in self._ip_slots.items() if bu == base_username}
            slot = 2
            while True:
                username = f"{base_username}_p{slot}"
                account_id = self.db.resolve_login_account(username)
                if slot not in used_slots and account_id not in active_account_ids:
                    break
                slot += 1
            self._ip_slots[ip_key] = slot
        session.account_id = account_id
        session.username = username
        self._active_sessions[session.peer] = session
        log.info("[%s] Logged in username=%s account_id=%d (slot=%d)", session.peer, username, account_id, slot)
        return {}

    def _cmd_get_maintenance_info(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        return {
            "maintenance_warn": self.cfg.maintenance_warn,
            "maintenance_time": self.cfg.maintenance_time,
        }

    def _cmd_get_globalinfotitlelist(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in sub_1419B3DA0 & sub_1419C6060: announce_type is string, date is Unix timestamp uint
        now_ts = int(time.time())
        items = [
            packb(
                {
                    "announce_type": "NORMAL",
                    "title": "Welcome to PES 2018 Revived Private Server",
                    "announce_id": 1,
                    "date": now_ts,
                }
            )
        ]
        # Note: PES2018.exe @ 0x142578b88 literally expects "annnounce_info_list_num" (3 n's)
        return {
            "announce_info_list": items,
            "annnounce_info_list_num": len(items),
        }

    def _cmd_get_privateinfotitlelist(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        return {
            "announce_info_list": [],
            "annnounce_info_list_num": 0,
        }

    def _cmd_get_infobody(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in sub_1419C6060: double-nested packb (announce_info -> announce_basic_info + text_1/text_2)
        now_ts = int(time.time())
        announce_id = int(req.get("announce_id") or 1)
        admin_url = f"http://{self.cfg.public_host}/admin"
        return {
            "announce_info": packb(
                {
                    "announce_basic_info": packb(
                        {
                            "announce_type": "NORMAL",
                            "title": "Welcome to PES 2018 Revived Private Server",
                            "announce_id": announce_id,
                            "date": now_ts,
                        }
                    ),
                    "text_1": (
                        "Welcome to PES 2018 Revived Private Server!\n\n"
                        "Account, Player Profile, GP, and Custom Avatar persistence are active.\n"
                        f"Account Logout / Switcher: {admin_url}"
                    ),
                    "text_2": "Target: PES 2018 PC (Patch 1.05.00).",
                    "param_1": "",
                    "param_2": "",
                    "link_url": "",
                }
            )
        }

    def _cmd_get_dlc_filelist(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        return {
            "file_num": 0,
            "file_list": [],
        }

    def _cmd_get_playerlist(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in sub_141A23050: player_data is a SINGLE msgpack-packed raw byte string (not an array)
        if session.account_id is None:
            session.account_id = self.db.get_or_create_account(f"guest_{session.peer}")
        players = self.db.get_players_for_account(session.account_id)
        if not players:
            return {
                "player_count": 0,
                "player_data": packb({}),
            }
        p = players[0]
        return {
            "player_count": 1,
            "player_data": packb(
                {
                    "pid": p.pid,
                    "date": p.created_at,
                    "point": p.point,
                    "name": p.name,
                    "match_num": p.match_num,
                    "division": p.division,
                    "rating": p.rating,
                }
            ),
        }

    def _cmd_create_player(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        if session.account_id is None:
            session.account_id = self.db.get_or_create_account(f"guest_{session.peer}")
        name = str(req.get("name", ""))
        ok, res = self.db.create_player(session.account_id, name)
        if not ok:
            return {"result": str(res)}
        assert not isinstance(res, str)
        session.current_pid = res.pid
        return {"pid": res.pid}

    def _resolve_session_player(self, session: ClientSession, req: dict[str, Any]) -> PlayerRecord | None:
        req_pid = int(req.get("pid") or 0)
        if req_pid > 0:
            p = self.db.get_player_by_pid(req_pid)
            if p:
                return p
        if session.current_pid is not None:
            p = self.db.get_player_by_pid(session.current_pid)
            if p:
                return p
        if session.account_id is not None:
            players = self.db.get_players_for_account(session.account_id)
            if players:
                session.current_pid = players[0].pid
                return players[0]
        return None

    def _cmd_set_currentplayer(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified response schema in sub_141A52010
        req_pid = int(req.get("pid") or 0)
        name = str(req.get("name", ""))
        if req_pid > 0:
            p = self.db.get_player_by_pid(req_pid)
            if p:
                session.current_pid = p.pid
        if session.current_pid is None and session.account_id is not None:
            for p in self.db.get_players_for_account(session.account_id):
                if not name or p.name == name:
                    session.current_pid = p.pid
                    break
        return {
            "useable_team_size": 0,
            "useable_team_id": [],
            "mailcount": 0,
            "newmail": "0",
            "chat_probi": "0",
            "camera_probi": "0",
            "voice_probi": "0",
            "band_probi": "0",
            "green_ping": 50,
            "green_band": 0,
            "green_loss": 0,
            "yellow_ping": 100,
            "yellow_band": 0,
            "yellow_loss": 0,
            "red_ping": 150,
            "red_band": 0,
            "red_loss": 0,
            "green_delay": 0,
            "yellow_delay": 0,
            "red_delay": 0,
            "p2ptimeout": 15,
            "lossframe_match": 0,
            "invite_num": 0,
            "check_lobbygame_ping_diff": 0,
            "check_game_ping_max": 0,
            "delay_frame_2players": 0,
            "delay_frame_4players": 0,
            "max_input_delay_frames": 0,
            "key_size": 0,
        }

    def _cmd_get_playerinfo(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified response schema in sub_141AFDDB0 (nested structs packed via msgpack)
        p = self._resolve_session_player(session, req)
        name = p.name if p else ""
        division_str = str(p.division if p else 12)
        rating = p.rating if p else 400
        manner = p.manner if p else "AAA"
        disconnect_rate = p.disconnect_rate if p else "0"
        return {
            "name": name,
            "manner": packb(
                {
                    "manner": manner,
                    "disconnect_rate": disconnect_rate,
                }
            ),
            "favoriteTeam": p.favorite_team if p else "",
            "favoritePlayer": p.favorite_player if p else "",
            "intro": p.intro if p else "",
            "rankmatch_stats": packb(
                {
                    "division": division_str,
                    "rating": rating,
                    "match_num": p.match_num if p else 0,
                    "win_num": p.win_num if p else 0,
                    "lose_num": p.lose_num if p else 0,
                    "draw_num": p.draw_num if p else 0,
                    "contWin_num": p.cont_win_num if p else 0,
                    "contWinMax_num": p.cont_win_max_num if p else 0,
                    "goal": p.goal if p else 0,
                    "lostGoal": p.lost_goal if p else 0,
                }
            ),
            "myclub_stats": packb(
                {
                    "division": division_str,
                    "rating": rating,
                    "match_num": 0,
                    "win_num": 0,
                    "lose_num": 0,
                    "lostGoal": 0,
                }
            ),
            "myclub_coach_stats": packb(
                {
                    "division": division_str,
                    "rating": rating,
                    "match_num": 0,
                    "win_num": 0,
                    "lose_num": 0,
                    "draw_num": 0,
                    "contWin_num": 0,
                    "contWinMax_num": 0,
                    "goal": 0,
                    "lostGoal": 0,
                }
            ),
            "list_num": 0,
            "compe_list": [],
            "position_rating": [],
            "total_position_rating": 0,
            "total_position_match_num": 0,
            "role_rating": [],
            "total_role_rating": 0,
            "total_role_match_num": 0,
            "coop_profile_data": packb(
                {
                    "is_coop_begginer": "1",
                    "is_follow": "0",
                    "coop_level": 1,
                    "coop_level_point": 0,
                    "follower": 0,
                    "coop_manner": manner,
                    "online_match": 0,
                    "vscom_match": 0,
                    "match_data_size": 0,
                    "match_data": "",
                }
            ),
        }

    def _cmd_set_playerprofile(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified request keys @ 0x141914470 and response schema in sub_141914D30
        p = self._resolve_session_player(session, req)
        raw_profile = req.get("profile")
        prof: dict[str, Any] = {}
        if isinstance(raw_profile, (bytes, bytearray)):
            try:
                unpacked = unpackb(bytes(raw_profile))
                if isinstance(unpacked, dict):
                    prof = unpacked
            except Exception:
                log.warning("[%s] Failed to unpack profile bytes (%dB)", session.peer, len(raw_profile))
        elif isinstance(raw_profile, dict):
            prof = raw_profile

        if p is not None and prof:
            self.db.update_player_profile(
                p.pid,
                favorite_team=prof.get("favorite_team"),
                favorite_player=prof.get("favorite_player"),
                intro=prof.get("intro"),
                is_enable_mypes=prof.get("is_enable_myPES"),
            )
            log.info(
                "[%s] Updated profile pid=%d team=%r player=%r intro=%r",
                session.peer,
                p.pid,
                prof.get("favorite_team", ""),
                prof.get("favorite_player", ""),
                prof.get("intro", ""),
            )
        return {
            "error_favorite_team": "",
            "error_favorite_player": "",
            "error_intro": "",
        }

    def _cmd_set_avatar(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified response ctor sub_141958C20 (expects only msgid, rqid, result)
        # Verified HTTP decoder sub_1418D08F0 + sub_1415DCDC0: avatar_data is base64 of raw bytes,
        # and avatar_data_size MUST be the binary size (e.g. 12288), NOT len(base64_str).
        p = self._resolve_session_player(session, req)
        raw_data = req.get("avatar_data", "")
        if isinstance(raw_data, (bytes, bytearray)):
            raw_bytes = bytes(raw_data)
            avatar_str = base64.b64encode(raw_bytes).decode("ascii")
            binary_len = len(raw_bytes)
        else:
            avatar_str = str(raw_data or "")
            binary_len = len(avatar_str)
        req_size = int(req.get("avatar_data_size") or 0)
        avatar_data_size = req_size if req_size > 0 else binary_len
        avatar_md5 = str(req.get("avatar_md5") or "")
        if avatar_str and not avatar_md5:
            avatar_md5 = hashlib.md5(avatar_str.encode("utf-8")).hexdigest()
        if p is not None:
            self.db.update_player_avatar(p.pid, avatar_str, avatar_md5, avatar_data_size)
            log.info(
                "[%s] Saved avatar pid=%d b64_len=%d avatar_data_size=%d md5=%s",
                session.peer,
                p.pid,
                len(avatar_str),
                avatar_data_size,
                avatar_md5,
            )
        return {}

    def _cmd_check_string(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified response schema in sub_141B10C10: expects only msgid, rqid, result
        return {}

    def _cmd_get_matchrejectlist(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified response schema in sub_1418FE550
        return {
            "reject_list_num": 0,
            "reject_list": [],
        }

    def _cmd_set_language(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified request key 'lang' @ 0x141a595e0
        lang = str(req.get("lang", "en"))
        if session.account_id is not None:
            self.db.set_account_language(session.account_id, lang)
            log.info("[%s] Set language=%s account_id=%d", session.peer, lang, session.account_id)
        return {}

    def _cmd_get_gp_achievement(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified response schema in sub_1419BD060
        p = self._resolve_session_player(session, req)
        return {
            "all_gp": p.gp if p else 10000,
            "all_achievement_bit_array": list(p.achievement_bits) if p else [0] * 16,
            "pes_point": p.pes_point if p else 0,
        }

    def _cmd_set_gp_achievement(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified response schema in sub_1418D1570
        p = self._resolve_session_player(session, req)
        if p is not None:
            gp_delta = int(req.get("gp") or req.get("add_gp") or 0)
            all_gp = req.get("all_gp")
            bits = req.get("achievement_bit_array") or req.get("all_achievement_bit_array")
            bit_list = [int(x) for x in bits] if isinstance(bits, list) else None
            updated = self.db.update_player_gp_achievement(
                p.pid,
                gp_delta=gp_delta,
                all_gp=int(all_gp) if all_gp is not None else None,
                achievement_bits=bit_list,
            )
            if updated is not None:
                p = updated
        return {
            "all_gp": p.gp if p else 10000,
            "all_achievement_bit_array": list(p.achievement_bits) if p else [0] * 16,
        }

    def _cmd_get_lobbylist(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        req_type = str(req.get("lobby_type", ""))
        entries = []
        for lb in self.cfg.lobbies:
            if req_type and lb.lobby_type and req_type != lb.lobby_type:
                continue
            entries.append(
                packb(
                    {
                        "lobby_id": lb.lobby_id,
                        "name": lb.name,
                        "player_num": self.db.lobby_player_count(lb.lobby_id),
                        "player_num_max": lb.player_num_max,
                        "gamerelay_index": lb.gamerelay_index,
                    }
                )
            )
        if not entries:
            for lb in self.cfg.lobbies:
                entries.append(
                    packb(
                        {
                            "lobby_id": lb.lobby_id,
                            "name": lb.name,
                            "player_num": self.db.lobby_player_count(lb.lobby_id),
                            "player_num_max": lb.player_num_max,
                            "gamerelay_index": lb.gamerelay_index,
                        }
                    )
                )
        return {
            "lobby_list_num": len(entries),
            "lobby_list": entries,
        }

    def _cmd_get_lobbyinfo(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in sub_141A1EB70: has_info is a string
        lobby_id = int(req.get("lobby_id", 1))
        name = next((lb.name for lb in self.cfg.lobbies if lb.lobby_id == lobby_id), f"Lobby {lobby_id}")
        return {
            "has_info": "1",
            "title": name,
            "sentence_info": "PES 2018 Revived Match Lobby",
            "sentence_intro": "Create or join a match room to play.",
        }

    def _cmd_join_lobby(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        lobby_id = int(req.get("lobby_id", 1))
        pid = session.current_pid or 0
        self.db.join_lobby(lobby_id, pid)
        session.current_lobby_id = lobby_id
        log.info("[%s] Joined lobby_id=%d pid=%d", session.peer, lobby_id, pid)
        return {
            "gamerelay_web_url": "",
        }

    def _cmd_leave_lobby(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        if session.current_pid is not None:
            self.db.leave_all_lobbies(session.current_pid)
        session.current_lobby_id = None
        session.extra.pop("block_id", None)
        return {}

    def _cmd_get_blocklist(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified response schema @ 0x1419ed690: count + bklist of packb({block_id, name, player_num, max_player_num})
        lobby_id = session.current_lobby_id or 1

        def _block_count(bid: int) -> int:
            return sum(
                1
                for s in list(self._active_sessions.values())
                if s.current_lobby_id == lobby_id and s.extra.get("block_id") == bid
            )

        blocks = [
            packb(
                {
                    "block_id": 1,
                    "name": "PES 18 Revived - Block 01",
                    "player_num": _block_count(1),
                    "max_player_num": 100,
                }
            ),
            packb(
                {
                    "block_id": 2,
                    "name": "PES 18 Revived - Block 02",
                    "player_num": _block_count(2),
                    "max_player_num": 100,
                }
            ),
        ]
        return {
            "count": len(blocks),
            "bklist": blocks,
        }

    def _cmd_join_block(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        block_id = int(req.get("block_id") or 1)
        session.extra["block_id"] = block_id
        log.info("[%s] Joined block_id=%d", session.peer, block_id)
        return {}

    def _cmd_leave_block(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        session.extra.pop("block_id", None)
        session.extra.pop("roomlist_watch_lobby", None)
        session.extra.pop("roomlist_watch_rqid", None)
        return {}

    def _pack_room_entry(self, rm: Any, room_number: int) -> bytes:
        owner = self.db.get_player_by_pid(rm.owner_pid)
        owner_name = owner.name if owner else f"Player{rm.owner_pid}"
        gamers = [
            packb(
                {
                    "pid": m_pid,
                    "is_room_owner": "YES" if m_pid == rm.owner_pid else "NO",
                    "side": "HOME" if m_pid == rm.owner_pid else "AWAY",
                    "enter_no": pos + 1,
                    "game_no": rm.game_no,
                }
            )
            for pos, m_pid in enumerate(rm.members)
        ]
        # Verified from real PES2018.exe CMD_SET_GAMEENV capture & sub_1419AC6E0
        default_gameenv = {
            "cpuLevel": "HARDEST",
            "gametime": 10,
            "injury": "YES",
            "ball_type": 19,
            "exGame": "NO",
            "pkOnOff": "NO",
            "substitution": 3,
            "limitTime": "MIDDLE",
        }
        gameenv_bytes = getattr(rm, "gameenv_bytes", None)
        if not isinstance(gameenv_bytes, (bytes, bytearray)) or not gameenv_bytes:
            gameenv_bytes = packb(default_gameenv)
        owner_pname = packb(
            {
                "name": owner_name,
                "xuid_one": "",
                "psn_user_id": packb({"account_id": rm.owner_pid, "online_id": "", "is_valid_cache": "YES"}),
            }
        )
        return packb(
            {
                "room_id": rm.room_id,
                "status": rm.state,
                "game_phase": "",
                "name": rm.name,
                "gameenv": bytes(gameenv_bytes),
                "gamer_num": len(gamers),
                "gamer": gamers,
                "is_passwd": "YES" if rm.password else "NO",
                "max_players": rm.max_players,
                "is_invite_limit": "NO",
                "dlcontent": "NO",
                "is_original_player": "NO",
                "vs_com": "PL_VS_PL",
                "owner_pname": owner_pname,
                "owner_lang": "US",
                "room_user_count": len(rm.members),
                "is_anyplayers": "NO",
                "is_select_gk": "NO",
                "auto_start_num": 0,
                "room_number": room_number,
                "game_rating_limit": "NONE",
            }
        )

    def _pack_room_player_entry(self, rm: Any, pos: int, m_pid: int) -> bytes:
        p = self.db.get_player_by_pid(m_pid)
        ntl = self.db.player_ntl_endpoints.get(m_pid, {})
        entry: dict[str, Any] = {
            "pid": m_pid,
            "room_player_id": pos + 1,
            "room_entry_no": pos + 1,
            "game_entry_no": rm.entries.get(m_pid, 0),
            "name": p.name if p else f"Player{m_pid}",
            "lang": "US",
            "is_owner": "YES" if m_pid == rm.owner_pid else "NO",
            "side": "HOME" if m_pid == rm.owner_pid else "AWAY",
            "ntl_nat_type": int(ntl.get("ntl_nat_type") or 0),
            "is_quality_bad": "NO",
            "has_guest": "NO",
        }
        for k in ("host_addr", "reflexive_addr", "relayed_addr"):
            if ntl.get(k) is not None:
                entry[k] = ntl[k]
        return packb(entry)

    def _push_to_pid(self, pid: int, msgid: str, body: dict[str, Any]) -> None:
        for s in list(self._active_sessions.values()):
            if s.current_pid == pid:
                s.pending_pushes.append({"msgid": msgid, "rqid": 0, "result": RESULT_OK, **body})

    def _broadcast_roomlist_update(self, lobby_id: int, list_type: str, items: list[bytes]) -> None:
        for s in list(self._active_sessions.values()):
            if s.extra.get("roomlist_watch_lobby") != lobby_id:
                continue
            s.pending_pushes.append(
                {
                    "msgid": "CMD_REQWATCHL_ROOMLIST",
                    "rqid": 0,
                    "result": RESULT_OK,
                    "list_type": list_type,
                    "list_num": len(items),
                    "list_key_name": "room_id",
                    "list_data": items,
                }
            )

    def _broadcast_roomplayerlist_update(self, rm: Any, list_type: str, items: list[bytes], exclude_peer: str | None = None) -> None:
        for peer, s in list(self._active_sessions.items()):
            if peer == exclude_peer:
                continue
            if s.current_pid not in rm.listening:
                continue
            s.pending_pushes.append(
                {
                    "msgid": "CMD_REQWATCHL_ROOMPLAYERLIST_NTL",
                    "rqid": 0,
                    "result": RESULT_OK,
                    "list_type": list_type,
                    "list_num": len(items),
                    "list_key_name": "pid",
                    "list_data": items,
                }
            )

    def _cmd_reqwatchl_roomlist(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified response schema in sub_1419AC6E0
        lobby_id = int(req.get("lobby_id") or session.current_lobby_id or 1)
        session.extra["roomlist_watch_lobby"] = lobby_id
        session.extra["roomlist_watch_rqid"] = int(req.get("rqid") or 0)
        rooms = self.db.get_rooms_in_lobby(lobby_id)
        list_data = [self._pack_room_entry(rm, idx) for idx, rm in enumerate(rooms, 1)]
        log.info("[%s] CMD_REQWATCHL_ROOMLIST lobby_id=%d req_keys=%s -> %d room(s)", session.peer, lobby_id, list(req.keys()), len(list_data))
        return {
            "list_type": "ADD",
            "list_num": len(list_data),
            "list_key_name": "room_id",
            "list_data": list_data,
        }

    def _cmd_createjoin_room(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        lobby_id = session.current_lobby_id or 1
        pid = session.current_pid or 0
        room = self.db.create_room(
            lobby_id=lobby_id,
            owner_pid=pid,
            name=str(req.get("name", "Match Room")),
            match_type=str(req.get("match_type", "PL_VS_PL")),
            max_players=int(req.get("max_players", 2)),
            password=str(req.get("password", "")),
        )
        safe_req = {k: ("***" if k == "password" and v else v) for k, v in req.items() if k not in ("msgid", "rqid", "svrtype", "client")}
        log.info("[%s] Created room_id=%d name=%r lobby_id=%d owner_pid=%d params=%s", session.peer, room.room_id, room.name, lobby_id, pid, safe_req)
        rooms = self.db.get_rooms_in_lobby(lobby_id)
        self._broadcast_roomlist_update(lobby_id, "ADD", [self._pack_room_entry(room, len(rooms))])
        return {"room_id": room.room_id}

    def _cmd_set_gameenv(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        gameenv = req.get("game_env") or req.get("gameenv")
        rm = self.db.get_room_for_player(session.current_pid) if session.current_pid is not None else None
        if isinstance(gameenv, (bytes, bytearray)):
            try:
                decoded = unpackb(bytes(gameenv))
                log.info("[%s] CMD_SET_GAMEENV room_id=%s decoded=%s", session.peer, rm.room_id if rm else 0, decoded)
            except Exception:
                log.info("[%s] CMD_SET_GAMEENV room_id=%s raw_len=%d", session.peer, rm.room_id if rm else 0, len(gameenv))
            if rm is not None:
                rm.gameenv_bytes = bytes(gameenv)
                rooms = self.db.get_rooms_in_lobby(rm.lobby_id)
                idx = next((i for i, r in enumerate(rooms, 1) if r.room_id == rm.room_id), 1)
                self._broadcast_roomlist_update(rm.lobby_id, "UPDATE", [self._pack_room_entry(rm, idx)])
        else:
            log.info("[%s] CMD_SET_GAMEENV room_id=%s keys=%s", session.peer, rm.room_id if rm else 0, list(req.keys()))
        return {}

    def _cmd_join_room_ntl(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified response schema in sub_141A34020
        room_id = int(req.get("room_id", 0))
        password = str(req.get("password", ""))
        pid = session.current_pid or 0
        ok, code = self.db.join_room(room_id, pid, password)
        if not ok:
            return {"result": code}
        rm = self.db.get_room_by_id(room_id)
        if rm is not None:
            rooms = self.db.get_rooms_in_lobby(rm.lobby_id)
            idx = next((i for i, r in enumerate(rooms, 1) if r.room_id == rm.room_id), 1)
            self._broadcast_roomlist_update(rm.lobby_id, "UPDATE", [self._pack_room_entry(rm, idx)])
            all_players = [self._pack_room_player_entry(rm, i, m) for i, m in enumerate(rm.members)]
            self._broadcast_roomplayerlist_update(rm, "UPDATE", all_players, exclude_peer=session.peer)
        owner = self.db.get_player_by_pid(rm.owner_pid) if rm else None
        owner_ntl = self.db.player_ntl_endpoints.get(rm.owner_pid, {}) if rm else {}
        owner_obj: dict[str, Any] = {
            "pid": rm.owner_pid if rm else 0,
            "name": owner.name if owner else "",
            "ntl_nat_type": int(owner_ntl.get("ntl_nat_type") or 0),
        }
        for k in ("host_addr", "reflexive_addr", "relayed_addr"):
            if owner_ntl.get(k) is not None:
                owner_obj[k] = owner_ntl[k]
        return {
            "result": code,
            "room_owner": packb(owner_obj),
            "room_stat": rm.state if rm else "WAITING",
        }

    def _cmd_leave_room(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        session.extra.pop("playerlist_watch_room", None)
        session.extra.pop("playerlist_watch_rqid", None)
        if session.current_pid is not None:
            pid = session.current_pid
            rm_before = self.db.get_room_for_player(pid)
            if rm_before is not None:
                rm_before.entries.pop(pid, None)
                rm_before.listening.discard(pid)
                rm_before.left_game.discard(pid)
            self.db.leave_room(pid)
            if rm_before is not None:
                rm_after = self.db.get_room_by_id(rm_before.room_id)
                if rm_after is None:
                    self._broadcast_roomlist_update(rm_before.lobby_id, "DEL", [packb({"room_id": rm_before.room_id})])
                else:
                    rooms = self.db.get_rooms_in_lobby(rm_after.lobby_id)
                    idx = next((i for i, r in enumerate(rooms, 1) if r.room_id == rm_after.room_id), 1)
                    self._broadcast_roomlist_update(rm_after.lobby_id, "UPDATE", [self._pack_room_entry(rm_after, idx)])
                    self._broadcast_roomplayerlist_update(rm_after, "DEL", [packb({"pid": pid})], exclude_peer=session.peer)
        return {}

    def _cmd_reqwatchl_roomplayerlist_ntl(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified response schema in sub_1419BED00: pid & ntl_nat_type are ints
        room_id = int(req.get("room_id") or 0)
        rm = self.db.get_room_by_id(room_id) if room_id > 0 else None
        if rm is None and session.current_pid is not None:
            rm = self.db.get_room_for_player(session.current_pid)
        if rm is not None:
            session.extra["playerlist_watch_room"] = rm.room_id
            session.extra["playerlist_watch_rqid"] = int(req.get("rqid") or 0)
        list_data = [self._pack_room_player_entry(rm, pos, m_pid) for pos, m_pid in enumerate(rm.members)] if rm is not None else []
        log.info(
            "[%s] CMD_REQWATCHL_ROOMPLAYERLIST_NTL room_id=%s req_keys=%s -> %d player(s)",
            session.peer,
            rm.room_id if rm else 0,
            list(req.keys()),
            len(list_data),
        )
        return {
            "list_type": "ADD",
            "list_num": len(list_data),
            "list_key_name": "pid",
            "list_data": list_data,
        }

    def _cmd_watch_roomstate(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified response schema in sub_141988760
        rm = self.db.get_room_for_player(session.current_pid) if session.current_pid is not None else None
        return {
            "event": "NONE",
            "owner_pid": rm.owner_pid if rm else (session.current_pid or 0),
            "state": rm.state if rm else "WAITING",
            "password": rm.password if rm else "",
        }

    def _cmd_set_room_option(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified response schema in sub_1419494E0 (expects only msgid, rqid, result)
        return {}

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

    def _cmd_send_log(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        log.info(
            "[%s] Client LOG title=%r log=%r",
            session.peer,
            req.get("title", ""),
            str(req.get("log", ""))[:300],
        )
        return {}

    def _cmd_send_heartbeat(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        return {}

    def _cmd_send_psid(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified request keys @ 0x141a4b690: psid_high, psid_low, xb1_device_id
        if session.account_id is not None:
            self.db.set_account_psid(
                session.account_id,
                psid_high=int(req.get("psid_high") or 0),
                psid_low=int(req.get("psid_low") or 0),
                xb1_device_id=str(req.get("xb1_device_id") or ""),
            )
        return {}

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

    def _cmd_noop_ok(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        return {}

    def _cmd_disconnect(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        self.cleanup_session(session)
        return {}
