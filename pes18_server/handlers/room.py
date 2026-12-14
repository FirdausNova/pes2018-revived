"""Match room lifecycle, WatchList serialization, and real-time push helpers."""

from __future__ import annotations

import logging
from typing import Any

from ..config import RESULT_OK
from ..msgpack_codec import packb, unpackb
from .session import ClientSession

log = logging.getLogger("pes18.handlers")

MAX_PENDING_PUSHES = 256


class RoomHandlersMixin:
    """Room creation/join/leave, gameenv, WatchList replies, and real-time pushes.

    Expects on `self` (provided by CommandDispatcher):
      - `self.db`: Database
      - `self._active_sessions`: dict[str, ClientSession]
    Cross-mixin method dependencies: none.
    Helpers consumed by MatchHandlersMixin:
      - `_pack_room_entry`, `_pack_room_player_entry`
      - `_push_to_pid`, `_broadcast_roomlist_update`, `_broadcast_roomplayerlist_update`
    """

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
                "is_anyplayers": rm.is_anyplayers,
                "is_select_gk": "NO",
                "auto_start_num": rm.auto_start_num,
                "room_number": room_number,
                "game_rating_limit": rm.game_rating_limit,
            }
        )

    def _pack_room_player_entry(self, rm: Any, pos: int, m_pid: int) -> bytes:
        p = self.db.get_player_by_pid(m_pid)
        ntl = self.db.player_ntl_endpoints.get(m_pid, {})
        # Verified in sub_1419BED00 + sub_140EAFE80: PES2018.exe evaluates
        # `is_entered = (game_entry_no >= 0)` (signed), so -1 means not entered.
        entry: dict[str, Any] = {
            "pid": m_pid,
            "room_player_id": pos + 1,
            "room_entry_no": pos + 1,
            "game_entry_no": rm.entries.get(m_pid, -1),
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

    @staticmethod
    def _enqueue_push(session: ClientSession, msg: dict[str, Any]) -> None:
        if len(session.pending_pushes) >= MAX_PENDING_PUSHES:
            del session.pending_pushes[: len(session.pending_pushes) - MAX_PENDING_PUSHES + 1]
        session.pending_pushes.append(msg)

    def _push_to_pid(self, pid: int, msgid: str, body: dict[str, Any]) -> None:
        msg = {"msgid": msgid, "rqid": 0, "result": RESULT_OK, **body}
        for s in list(self._active_sessions.values()):
            if s.current_pid == pid:
                self._enqueue_push(s, msg)

    def _broadcast_roomlist_update(self, lobby_id: int, list_type: str, items: list[bytes]) -> None:
        msg = {
            "msgid": "CMD_REQWATCHL_ROOMLIST",
            "rqid": 0,
            "result": RESULT_OK,
            "list_type": list_type,
            "list_num": len(items),
            "list_key_name": "room_id",
            "list_data": items,
        }
        for s in list(self._active_sessions.values()):
            if s.extra.get("roomlist_watch_lobby") != lobby_id:
                continue
            self._enqueue_push(s, msg)

    def _broadcast_roomplayerlist_update(self, rm: Any, list_type: str, items: list[bytes], exclude_peer: str | None = None) -> None:
        msg = {
            "msgid": "CMD_REQWATCHL_ROOMPLAYERLIST_NTL",
            "rqid": 0,
            "result": RESULT_OK,
            "list_type": list_type,
            "list_num": len(items),
            "list_key_name": "pid",
            "list_data": items,
        }
        for peer, s in list(self._active_sessions.items()):
            if peer == exclude_peer:
                continue
            if s.current_pid not in rm.listening:
                continue
            self._enqueue_push(s, msg)

    def _cmd_reqwatchl_roomlist(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified response schema in sub_1419AC6E0 & WatchList merger sub_140F67CE0:
        # PES2018.exe ONLY accepts list_type in ("ADD", "UPDATE", "DEL"); "RELOAD" does not exist in PES 2018.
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
        if session.current_pid is None and session.account_id is not None:
            players = self.db.get_players_for_account(session.account_id)
            if players:
                session.current_pid = players[0].pid
        pid = session.current_pid or 0
        room = self.db.create_room(
            lobby_id=lobby_id,
            owner_pid=pid,
            name=str(req.get("name", "Match Room")),
            match_type=str(req.get("match_type", "PL_VS_PL")),
            max_players=int(req.get("max_players", 2)),
            password=str(req.get("password", "")),
        )
        if "is_anyplayers" in req:
            room.is_anyplayers = str(req["is_anyplayers"])
        if "auto_start_num" in req:
            room.auto_start_num = int(req["auto_start_num"])
        if "game_rating_limit" in req:
            room.game_rating_limit = str(req["game_rating_limit"])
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

    def _leave_room_and_broadcast(self, pid: int, exclude_peer: str | None = None) -> None:
        rm_before = self.db.get_room_for_player(pid)
        if rm_before is None:
            return
        if rm_before.is_quick_match:
            self.db.leave_room(pid)
            return
        prev_owner = rm_before.owner_pid
        rm_before.entries.pop(pid, None)
        rm_before.listening.discard(pid)
        rm_before.left_game.discard(pid)
        self.db.leave_room(pid)
        rm_after = self.db.get_room_by_id(rm_before.room_id)
        if rm_after is None:
            self._broadcast_roomlist_update(rm_before.lobby_id, "DEL", [packb({"room_id": rm_before.room_id})])
            return
        self._broadcast_roomplayerlist_update(rm_after, "DEL", [packb({"pid": pid})], exclude_peer=exclude_peer)
        rooms = self.db.get_rooms_in_lobby(rm_after.lobby_id)
        idx = next((i for i, r in enumerate(rooms, 1) if r.room_id == rm_after.room_id), 1)
        # Broadcast updated roomlist (with new owner's is_room_owner="YES") BEFORE AppointOwner
        # so OnlineModeTaskLobbyRoomMain's sub_140E1D240 case 3 sees is_room_owner == True immediately.
        self._broadcast_roomlist_update(rm_after.lobby_id, "UPDATE", [self._pack_room_entry(rm_after, idx)])
        if rm_after.owner_pid != prev_owner:
            new_owner = rm_after.owner_pid
            all_players = [self._pack_room_player_entry(rm_after, i, m) for i, m in enumerate(rm_after.members)]
            self._broadcast_roomplayerlist_update(rm_after, "UPDATE", all_players, exclude_peer=exclude_peer)
            self._push_to_pid(
                new_owner,
                "CMD_WATCH_ROOMSTATE",
                {"event": "AppointOwner", "state": rm_after.state, "owner_pid": new_owner, "password": rm_after.password},
            )
            for m in rm_after.members:
                if m != new_owner:
                    self._push_to_pid(
                        m,
                        "CMD_WATCH_ROOMSTATE",
                        {"event": "OwnerChanged", "state": rm_after.state, "owner_pid": new_owner, "password": ""},
                    )

    def _cmd_leave_room(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        session.extra.pop("playerlist_watch_room", None)
        session.extra.pop("playerlist_watch_rqid", None)
        if session.current_pid is not None:
            self._leave_room_and_broadcast(session.current_pid, exclude_peer=session.peer)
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
        # Verified request fields in sub_141948C90 (pid, name, password, is_anyplayers, auto_start_num, game_rating_limit)
        # Verified response schema in sub_1419494E0 (expects only msgid, rqid, result)
        pid = session.current_pid or 0
        rm = self.db.get_room_for_player(pid)
        if rm is not None and rm.owner_pid == pid:
            if "name" in req and str(req["name"]):
                rm.name = str(req["name"])
            if "password" in req:
                rm.password = str(req["password"])
            if "is_anyplayers" in req:
                rm.is_anyplayers = str(req["is_anyplayers"])
            if "auto_start_num" in req:
                rm.auto_start_num = int(req["auto_start_num"])
            if "game_rating_limit" in req:
                rm.game_rating_limit = str(req["game_rating_limit"])
            rooms = self.db.get_rooms_in_lobby(rm.lobby_id)
            idx = next((i for i, r in enumerate(rooms, 1) if r.room_id == rm.room_id), 1)
            self._broadcast_roomlist_update(rm.lobby_id, "UPDATE", [self._pack_room_entry(rm, idx)])
            log.info(
                "[%s] CMD_SET_ROOM_OPTION room_id=%d owner_pid=%d name=%r passwd=%s anyplayers=%s auto_start=%d rating_limit=%s",
                session.peer,
                rm.room_id,
                pid,
                rm.name,
                "***" if rm.password else "",
                rm.is_anyplayers,
                rm.auto_start_num,
                rm.game_rating_limit,
            )
        return {}

    def _cmd_send_textchat(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified request encoder in sub_141953600 (channel, statement, list_flg, list_pid)
        # Verified push decoder in sub_141999A00 (channel, from_pid, name, statement)
        # Verified list_flg enum in sub_1402B4D70 (NOTHING, CHAT_SEND, CHAT_BAN)
        pid = session.current_pid or 0
        channel = str(req.get("channel") or "ROOM")
        statement = str(req.get("statement") or "")[:200]
        if not statement.strip() or pid <= 0:
            return {}

        if channel == "BLOCK":
            lobby_id = session.current_lobby_id
            block_id = session.extra.get("block_id")
            targets = {
                s.current_pid
                for s in self._active_sessions.values()
                if s.current_pid is not None
                and s.current_lobby_id == lobby_id
                and (block_id is None or s.extra.get("block_id") == block_id)
            }
            targets.add(pid)
        else:
            rm = self.db.get_room_for_player(pid)
            if rm is None:
                targets = {pid}
            elif channel == "TEAM":
                sender_is_owner = pid == rm.owner_pid
                targets = {m for m in rm.members if (m == rm.owner_pid) == sender_is_owner}
                targets.add(pid)
            else:
                targets = set(rm.members) | {pid}

        list_flg = str(req.get("list_flg") or "NOTHING").upper()
        raw_list = req.get("list_pid")
        listed: set[int] = set()
        if isinstance(raw_list, (list, tuple)):
            for item in raw_list:
                if isinstance(item, int):
                    listed.add(item)
                elif isinstance(item, str) and item.isdigit():
                    listed.add(int(item))
        if list_flg == "CHAT_SEND" and listed:
            targets = (targets & listed) | {pid}
        elif list_flg == "CHAT_BAN" and listed:
            targets = (targets - listed) | {pid}

        sender = self.db.get_player_by_pid(pid)
        sender_name = sender.name if sender else f"Player{pid}"
        body = {
            "channel": channel,
            "from_pid": pid,
            "name": sender_name,
            "statement": statement,
        }
        for target_pid in sorted(targets):
            self._push_to_pid(target_pid, "CMD_WATCH_TEXTCHAT", body)
        log.info(
            "[%s] CMD_SEND_TEXTCHAT channel=%s from_pid=%d (%s) list_flg=%s -> targets=%s msg=%r",
            session.peer,
            channel,
            pid,
            sender_name,
            list_flg,
            sorted(targets),
            statement,
        )
        return {}
