"""Online Co-op main menu, profile, clan management, and Co-op room lifecycle handlers.

All response schemas were reverse-engineered directly from PES2018.exe:
  - CMD_GET_COOP_MAINMENU_INFO      : Unpack sub_141AB8CB0
  - CMD_GET_COOP_PROFILE            : Unpack sub_14194F0B0
  - CMD_GET_COOP_ROOMLIST           : Unpack sub_141AE4400
  - CMD_CREATEJOIN_COOP_ROOM        : Unpack sub_141AE7F50
  - CMD_GET_COOP_ROOM_OPTION        : Unpack sub_141AED990
  - CMD_REQWATCHL_COOP_ROOM_MEMBER  : Unpack sub_141AF7780
  - CMD_GET_COOP_ROOM_MEMBER        : Unpack sub_141AFAC90
  - CMD_GET_CLAN_INFO / CLAN_LIST   : VA 0x1425ADE48 / 0x1425AECA8
"""

from __future__ import annotations

import logging
import time
from typing import Any

from ..coop_store import CoopRoomRecord
from ..msgpack_codec import packb, unpackb
from .session import ClientSession

log = logging.getLogger("pes18.handlers")


class CoopRoomsHandlersMixin:
    """Online Co-op main menu, profile, clans, and Co-op room lifecycle handlers.

    Expects on `self`:
      - From CommandDispatcher: `self.db` (Database), `self._active_sessions`
      - From RoomHandlersMixin: `_push_to_pid(pid, msgid, body)`
    """

    def _resolve_coop_pid(self, session: ClientSession, req: dict[str, Any]) -> int:
        pid = int(req.get("pid") or session.current_pid or 0)
        if pid <= 0 and session.account_id is not None:
            players = self.db.get_players_for_account(session.account_id)
            if players:
                pid = players[0].pid
                session.current_pid = pid
        return pid

    def _pack_coop_user_info(self, pid: int) -> bytes:
        p = self.db.get_player_by_pid(pid) if pid > 0 else None
        return packb(
            {
                "pid": int(pid),
                "xuid_one": "",
                "psn_user_id": packb({"account_id": int(pid), "online_id": "", "is_valid_cache": "YES"}),
                "pname": p.name if p else f"Player{pid}",
            }
        )

    def _pack_coop_profile_data(self, pid: int) -> bytes:
        prof = self.db.get_or_create_coop_profile(pid) if pid > 0 else {}
        return packb(
            {
                "is_coop_begginer": str(prof.get("is_coop_beginner") or "NO"),
                "is_follow": "NO",
                "coop_level": int(prof.get("coop_level") or 1),
                "coop_level_point": int(prof.get("coop_level_point") or 0),
                "follower": 0,
                "coop_manner": str(prof.get("coop_manner") or "AAA"),
                "online_match": int(prof.get("online_match") or 0),
                "vscom_match": int(prof.get("vscom_match") or 0),
                "match_data_size": int(prof.get("match_data_size") or 0),
                "match_data": str(prof.get("match_data") or ""),
            }
        )

    def _pack_coop_basic_settings(self, rm: CoopRoomRecord) -> bytes:
        prof = self.db.get_or_create_coop_profile(rm.owner_pid) if rm.owner_pid > 0 else {}
        return packb(
            {
                "room_id": rm.room_id,
                "room_name": rm.room_name,
                "clan_name": rm.clan_name,
                "clan_owner_info": self._pack_coop_user_info(rm.owner_pid),
                "is_coop_beginner": str(prof.get("is_coop_beginner") or "NO"),
                "is_follow": "NO",
                "is_com_match": rm.is_com_match,
                "is_use_chat": rm.is_use_chat,
                "is_same_level": rm.is_same_level,
                "team_level": rm.team_level,
                "coop_level": rm.coop_level,
                "is_same_manner": rm.is_same_manner,
                "coop_manner": rm.coop_manner,
                "room_entry_restriction": rm.room_entry_restriction,
                "password": rm.password,
                "lang": rm.lang,
            }
        )

    def _pack_coop_match_settings(self, rm: CoopRoomRecord) -> bytes:
        return packb(
            {
                "user_team_id": rm.user_team_id,
                "enemy_team_id": rm.enemy_team_id,
                "cpu_level": rm.cpu_level,
            }
        )

    def _pack_coop_room_option_payload(self, rm: CoopRoomRecord) -> dict[str, Any]:
        return {
            "basic_settings": self._pack_coop_basic_settings(rm),
            "match_settings": self._pack_coop_match_settings(rm),
            "is_game": rm.is_game,
            "room_phase": rm.room_phase,
            "is_start_count_down": rm.is_start_count_down,
            "countdown_end_time": rm.countdown_end_time,
            "is_stop_countdown": rm.is_stop_countdown,
            "is_start_matching": rm.is_start_matching,
        }

    def _pack_coop_member_entry(self, rm: CoopRoomRecord, idx: int, m_pid: int) -> bytes:
        prof = self.db.get_or_create_coop_profile(m_pid) if m_pid > 0 else {}
        empty_guest = packb(
            {
                "name": "",
                "is_platform_guest": "NO",
                "guest_xuid": 0,
                "guest_xuid_one": "",
                "guest_psn_user_id": packb({"account_id": 0, "online_id": "", "is_valid_cache": "NO"}),
            }
        )
        return packb(
            {
                "player_index": idx,
                "user_info": self._pack_coop_user_info(m_pid),
                "is_owner": "YES" if m_pid == rm.owner_pid else "NO",
                "is_coop_beginner": str(prof.get("is_coop_beginner") or "NO"),
                "coop_level": int(prof.get("coop_level") or 1),
                "is_clan_member": "YES" if rm.clan_name else "NO",
                "is_follow": "NO",
                "is_guest": "NO",
                "guest_info": empty_guest,
                "is_ready": "YES" if (m_pid == rm.owner_pid or m_pid in rm.ready) else "NO",
            }
        )

    def _broadcast_coop_member_list(self, rm: CoopRoomRecord, list_type: str, items: list[bytes], exclude_pid: int | None = None) -> None:
        body = {
            "list_type": list_type,
            "list_num": len(items),
            "list_key_name": "player_index",
            "list_data": items,
        }
        for m_pid in list(rm.members):
            if exclude_pid is not None and m_pid == exclude_pid:
                continue
            self._push_to_pid(m_pid, "CMD_REQWATCHL_COOP_ROOM_MEMBER", body)

    def _pack_clan_member_info(self, pid: int) -> bytes:
        prof = self.db.get_or_create_coop_profile(pid) if pid > 0 else {}
        is_online = any(s.current_pid == pid for s in self._active_sessions.values())
        return packb(
            {
                "user_id": self._pack_coop_user_info(pid),
                "coop_level": int(prof.get("coop_level") or 1),
                "is_coop_beginner": str(prof.get("is_coop_beginner") or "NO"),
                "is_follow": "NO",
                "last_login": int(time.time()),
                "current_online_mode": "COOP" if is_online else "NONE",
                "is_join_online_mode": "YES" if is_online else "NO",
            }
        )

    def _pack_clan_info(self, clan: dict[str, Any]) -> bytes:
        owner_pid = int(clan["owner_pid"])
        member_pids = clan.get("member_pids") or [owner_pid]
        return packb(
            {
                "basic_settings": packb(
                    {
                        "clan_name": str(clan["clan_name"]),
                        "owner_info": self._pack_clan_member_info(owner_pid),
                        "enable_request": str(clan.get("enable_request") or "YES"),
                        "clan_comment": str(clan.get("clan_comment") or ""),
                        "is_banned": "NO",
                    }
                ),
                "clan_members": [self._pack_clan_member_info(mpid) for mpid in member_pids],
                "clan_member_num": len(member_pids),
                "division": "D12",
                "point": 0,
            }
        )

    def _apply_coop_settings_from_req(self, rm: CoopRoomRecord, req: dict[str, Any]) -> None:
        raw_basic = req.get("basic_settings")
        if isinstance(raw_basic, (bytes, bytearray)):
            try:
                raw_basic = unpackb(bytes(raw_basic))
            except Exception:
                raw_basic = {}
        if isinstance(raw_basic, dict):
            for key in (
                "room_name", "clan_name", "is_com_match", "is_use_chat", "is_same_level",
                "team_level", "coop_level", "is_same_manner", "coop_manner",
                "room_entry_restriction", "password", "lang",
            ):
                if key in raw_basic and raw_basic[key] is not None:
                    setattr(rm, key, str(raw_basic[key]))
        raw_match = req.get("match_settings")
        if isinstance(raw_match, (bytes, bytearray)):
            try:
                raw_match = unpackb(bytes(raw_match))
            except Exception:
                raw_match = {}
        if isinstance(raw_match, dict):
            if "user_team_id" in raw_match:
                rm.user_team_id = int(raw_match["user_team_id"] or 0)
            if "enemy_team_id" in raw_match:
                rm.enemy_team_id = int(raw_match["enemy_team_id"] or 0)
            if "cpu_level" in raw_match and raw_match["cpu_level"]:
                rm.cpu_level = str(raw_match["cpu_level"])
        if "kind" in req and req["kind"]:
            rm.kind = str(req["kind"])

    def _cleanup_coop_session_player(self, pid: int) -> None:
        """Leave any Co-op room and notify teammates if player disconnects."""
        rm, broke_up = self.db.leave_coop_room(pid)
        if rm is not None:
            if broke_up:
                for m_pid in rm.members:
                    if m_pid != pid:
                        self._push_to_pid(m_pid, "CMD_WATCH_BREAKUP_COOP_ROOM", {})
            else:
                items = [self._pack_coop_member_entry(rm, i, m) for i, m in enumerate(rm.members)]
                self._broadcast_coop_member_list(rm, "UPDATE", items, exclude_pid=pid)
        self.db.cleanup_coop_player(pid)

    # --- Menu, Profile & Clans ---

    def _cmd_get_coop_mainmenu_info(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        has_clan = self.db.get_clan_by_owner(pid) is not None if pid > 0 else False
        return {
            "is_coop_banned": "NO",
            "is_season_end": "NO",
            "division": "D12",
            "pre_season_rank": 0,
            "pre_season_rank_all_clan_num": 0,
            "division_change_type": "NONE",
            "is_exist_owner_clan": "YES" if has_clan else "NO",
            "is_exist_new_request": "NO",
            "is_exist_new_pending": "NO",
        }

    def _cmd_get_coop_profile(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        return {
            "user_info": self._pack_coop_user_info(pid),
            "coop_profile_data": self._pack_coop_profile_data(pid),
        }

    def _cmd_get_coop_reject_list(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        return {"reject_list": [], "reject_list_num": 0}

    def _cmd_get_clan_info(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        owner_pid = int(req.get("owner_pid") or req.get("pid") or self._resolve_coop_pid(session, req))
        clan = self.db.get_clan_by_owner(owner_pid)
        if clan is None:
            return {"result": "ERR_NOTFOUND"}
        return {"clan_info": self._pack_clan_info(clan)}

    def _cmd_get_clan_list(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        clans = self.db.get_clans_for_player(pid) if pid > 0 else []
        packed = [self._pack_clan_info(c) for c in clans]
        return {"clan_list": packed, "clan_list_num": len(packed)}

    def _cmd_create_clan(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        ok, res = self.db.create_clan(pid, str(req.get("clan_name") or ""))
        if not ok:
            return {"result": str(res)}
        log.info("[%s] CMD_CREATE_CLAN pid=%d name=%r", session.peer, pid, req.get("clan_name"))
        return {}

    def _cmd_leave_clan(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        owner_pid = int(req.get("owner_pid") or 0)
        self.db.leave_clan(pid, owner_pid=owner_pid)
        return {}

    def _cmd_get_clan_settings(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        clan = self.db.get_clan_by_owner(pid) if pid > 0 else None
        return {
            "enable_request": str(clan["enable_request"]) if clan else "YES",
            "clan_comment": str(clan["clan_comment"]) if clan else "",
        }

    def _cmd_set_clan_settings(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        self.db.update_clan_settings(
            pid,
            enable_request=req.get("enable_request"),
            clan_comment=req.get("clan_comment"),
        )
        return {}

    def _cmd_get_clan_empty_list(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        return {
            "clan_list": [],
            "clan_list_num": 0,
            "request_list": [],
            "request_list_num": 0,
            "pending_list": [],
            "pending_list_num": 0,
            "member_list": [],
            "member_list_num": 0,
        }

    # --- Co-op Room List & Room Lifecycle ---

    def _cmd_get_coop_roomlist(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        rooms = list(self.db.coop_rooms.values())
        packed = [
            packb(
                {
                    "basic_settings": self._pack_coop_basic_settings(rm),
                    "match_settings": self._pack_coop_match_settings(rm),
                    "user_num": len(rm.members),
                    "kind": rm.kind,
                    "compe_id": rm.compe_id,
                    "round_id": rm.round_id,
                    "is_game": rm.is_game,
                }
            )
            for rm in rooms
        ]
        return {
            "room_list": packed,
            "room_list_num": len(packed),
            "all_room_num": len(packed),
        }

    def _cmd_createjoin_coop_room(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        p = self.db.get_player_by_pid(pid) if pid > 0 else None
        clan = self.db.get_clan_by_owner(pid) if pid > 0 else None
        rm = self.db.create_coop_room(
            pid,
            room_name=f"{p.name}'s Co-op" if p else "Co-op Room",
            clan_name=str(clan["clan_name"]) if clan else "",
        )
        self._apply_coop_settings_from_req(rm, req)
        rm.ready.add(pid)
        log.info("[%s] CMD_CREATEJOIN_COOP_ROOM room_id=%d owner_pid=%d name=%r", session.peer, rm.room_id, pid, rm.room_name)
        return {"room_id": rm.room_id}

    def _cmd_join_coop_room(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        room_id = int(req.get("room_id") or 0)
        ok, code = self.db.join_coop_room(room_id, pid, str(req.get("password") or ""))
        if not ok:
            return {"result": code}
        rm = self.db.get_coop_room_by_id(room_id)
        if rm is not None:
            items = [self._pack_coop_member_entry(rm, i, m) for i, m in enumerate(rm.members)]
            self._broadcast_coop_member_list(rm, "UPDATE", items, exclude_pid=pid)
        log.info("[%s] CMD_JOIN_COOP_ROOM room_id=%d pid=%d", session.peer, room_id, pid)
        return {}

    def _cmd_leave_coop_room(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        rm, broke_up = self.db.leave_coop_room(pid)
        if rm is not None:
            if broke_up:
                for m_pid in rm.members:
                    if m_pid != pid:
                        self._push_to_pid(m_pid, "CMD_WATCH_BREAKUP_COOP_ROOM", {})
            else:
                items = [self._pack_coop_member_entry(rm, i, m) for i, m in enumerate(rm.members)]
                self._broadcast_coop_member_list(rm, "UPDATE", items, exclude_pid=pid)
        log.info("[%s] CMD_LEAVE_COOP_ROOM pid=%d broke_up=%s", session.peer, pid, broke_up)
        return {}

    def _cmd_return_coop_room(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        rm = self.db.get_coop_room_for_player(pid)
        if rm is not None:
            rm.is_game = "NO"
            rm.room_phase = "WAITING"
            rm.is_start_matching = "NO"
        return {}

    def _cmd_get_coop_room_option(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        room_id = int(req.get("room_id") or 0)
        rm = self.db.get_coop_room_by_id(room_id) if room_id > 0 else self.db.get_coop_room_for_player(pid)
        if rm is None:
            rm = CoopRoomRecord(room_id=room_id, owner_pid=pid, members=[pid] if pid else [])
        return self._pack_coop_room_option_payload(rm)

    def _cmd_set_coop_room_option(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        room_id = int(req.get("room_id") or 0)
        rm = self.db.get_coop_room_by_id(room_id) if room_id > 0 else self.db.get_coop_room_for_player(pid)
        if rm is not None and rm.owner_pid == pid:
            self._apply_coop_settings_from_req(rm, req)
            opt_payload = self._pack_coop_room_option_payload(rm)
            for m_pid in rm.members:
                self._push_to_pid(m_pid, "CMD_WATCH_COOP_ROOM_OPTION", opt_payload)
        return {}

    def _cmd_get_coop_room_member(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        room_id = int(req.get("room_id") or 0)
        rm = self.db.get_coop_room_by_id(room_id) if room_id > 0 else self.db.get_coop_room_for_player(pid)
        items = [self._pack_coop_member_entry(rm, i, m) for i, m in enumerate(rm.members)] if rm else []
        return {"list_num": len(items), "list_data": items}

    def _cmd_reqwatchl_coop_room_member(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        room_id = int(req.get("room_id") or 0)
        rm = self.db.get_coop_room_by_id(room_id) if room_id > 0 else self.db.get_coop_room_for_player(pid)
        if rm is not None and pid > 0:
            rm.listening.add(pid)
        items = [self._pack_coop_member_entry(rm, i, m) for i, m in enumerate(rm.members)] if rm else []
        return {
            "list_type": "ADD",
            "list_num": len(items),
            "list_key_name": "player_index",
            "list_data": items,
        }

    def _cmd_set_coop_match_ready(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        room_id = int(req.get("room_id") or 0)
        rm = self.db.get_coop_room_by_id(room_id) if room_id > 0 else self.db.get_coop_room_for_player(pid)
        if rm is not None and pid in rm.members:
            if str(req.get("is_ready") or "YES").upper() in ("YES", "TRUE", "1"):
                rm.ready.add(pid)
            else:
                rm.ready.discard(pid)
            items = [self._pack_coop_member_entry(rm, i, m) for i, m in enumerate(rm.members)]
            self._broadcast_coop_member_list(rm, "UPDATE", items)
        return {}

    def _cmd_set_coop_room_to_matching(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        room_id = int(req.get("room_id") or 0)
        rm = self.db.get_coop_room_by_id(room_id) if room_id > 0 else self.db.get_coop_room_for_player(pid)
        if rm is not None:
            rm.is_start_matching = "YES"
            rm.room_phase = "MATCHING"
            indices = list(range(len(rm.members)))
            for m_pid in rm.members:
                self._push_to_pid(m_pid, "CMD_WATCH_COOP_ROOM_TO_MATCHING_MEMBER", {"player_index_list": indices})
            log.info("[%s] CMD_SET_COOP_ROOM_TO_MATCHING room_id=%d members=%s", session.peer, rm.room_id, rm.members)
        return {}
