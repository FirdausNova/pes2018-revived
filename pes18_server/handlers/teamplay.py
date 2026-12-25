"""Team Play Lobby (11v11 / MOMLobby) command handlers.

Binary-verified against PES2018.exe (PC x64, Patch 1.05.00, IDA Pro Hex-Rays):
  - CMD_GET_ENTRY_GAME      : Result sub_1419606C0 / Unpack sub_141960E90 / OnResponse sub_140E90ED0
                              (entry_count + entrygame[<=22] of {pid, entryNum, gameNum})
  - CMD_SET_GAMEMEMBERENV   : Request sub_141A54130 (list_num + envlist[<=22] of {pid, side, sideLeader})
  - CMD_GET_ROOM_BESTPLAYER : Result sub_14190AC80 / OnResponse sub_140E74B90
                              (position_best_player[13], role_best_player[6])
  - CMD_SET_POSITION_RATING : Request sub_14191C380 (position: str, rating: int)
  - CMD_GET_POSITION_RATING : Result sub_1418D3060 / Unpack sub_1418D3BD0
  - CMD_SEND_KICK_REQUEST   : Error ERR_JOINKICKEDROOM @ 0x1422FA6C0
"""

from __future__ import annotations

import logging
from typing import Any

from ..msgpack_codec import packb, unpackb
from .session import ClientSession

log = logging.getLogger("pes18.handlers")


class TeamPlayHandlersMixin:
    """Handlers specific to Team Play Lobby (MULTI / MOMLobby) rooms.

    Expects on `self`:
      - `self.cfg`: ServerConfig
      - `self.db`: Database (with TeamPlayStoreMixin & RoomStoreMixin)
      - `_pack_room_entry`, `_pack_room_player_entry`
      - `_push_to_pid`, `_broadcast_roomlist_update`, `_broadcast_roomplayerlist_update`
      - `_leave_room_and_broadcast`
    """

    def _teamplay_routes(self) -> dict[str, Any]:
        return {
            "CMD_GET_ENTRY_GAME": self._cmd_get_entry_game,
            "CMD_SET_GAMEMEMBERENV": self._cmd_set_gamememberenv,
            "CMD_GET_ROOM_BESTPLAYER": self._cmd_get_room_bestplayer,
            "CMD_SET_POSITION_RATING": self._cmd_set_position_rating,
            "CMD_GET_POSITION_RATING": self._cmd_get_position_rating,
            "CMD_SEND_KICK_REQUEST": self._cmd_send_kick_request,
        }

    def _is_multi_lobby_id(self, lobby_id: int | None) -> bool:
        if not lobby_id:
            return False
        return any(
            lb.lobby_id == lobby_id and str(lb.lobby_type or "").upper() == "MULTI"
            for lb in self.cfg.lobbies
        )

    def _lobby_type_for_id(self, lobby_id: int | None) -> str:
        if not lobby_id:
            return "FREE"
        for lb in self.cfg.lobbies:
            if lb.lobby_id == lobby_id:
                return str(lb.lobby_type or "FREE").upper()
        return "FREE"

    def _cmd_get_entry_game(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = int(req.get("pid") or session.current_pid or 0)
        rm = self.db.get_room_for_player(pid) if pid > 0 else None
        if rm is None:
            return {"entry_count": 0, "entrygame": []}
        rm.listening.add(pid)
        eg = [
            packb({"pid": p, "entryNum": e_no, "gameNum": rm.game_no})
            for p, e_no in rm.entries.items()
        ][:22]
        log.info(
            "[%s] CMD_GET_ENTRY_GAME room_id=%d pid=%d -> %d entered",
            session.peer,
            rm.room_id,
            pid,
            len(eg),
        )
        return {"entry_count": len(eg), "entrygame": eg}

    def _cmd_set_gamememberenv(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = session.current_pid or 0
        rm = self.db.get_room_for_player(pid) if pid > 0 else None
        if rm is None:
            return {}
        raw_list = req.get("envlist")
        updated: list[tuple[int, str, str]] = []
        if isinstance(raw_list, (list, tuple)):
            for item in raw_list[:22]:
                obj = item
                if isinstance(item, (bytes, bytearray)):
                    try:
                        obj = unpackb(bytes(item))
                    except Exception:
                        continue
                if not isinstance(obj, dict):
                    continue
                m_pid = int(obj.get("pid") or 0)
                side = str(obj.get("side") or "").upper()
                leader = str(obj.get("sideLeader") or obj.get("side_leader") or "NO").upper()
                if m_pid > 0 and side in ("HOME", "AWAY"):
                    rm.member_sides[m_pid] = side
                    if leader in ("YES", "TRUE", "1"):
                        rm.side_leaders[side] = m_pid
                    updated.append((m_pid, side, leader))
        if updated:
            all_players = [self._pack_room_player_entry(rm, i, m) for i, m in enumerate(rm.members)]
            self._broadcast_roomplayerlist_update(rm, "UPDATE", all_players)
            rooms = self.db.get_rooms_in_lobby(rm.lobby_id)
            idx = next((i for i, r in enumerate(rooms, 1) if r.room_id == rm.room_id), 1)
            self._broadcast_roomlist_update(rm.lobby_id, "UPDATE", [self._pack_room_entry(rm, idx)])
        log.info(
            "[%s] CMD_SET_GAMEMEMBERENV room_id=%d pid=%d updated=%s",
            session.peer,
            rm.room_id,
            pid,
            updated,
        )
        return {}

    def _cmd_get_room_bestplayer(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        room_id = int(req.get("room_id") or 0)
        pid = int(req.get("pid") or session.current_pid or 0)
        rm = self.db.get_room_by_id(room_id) if room_id > 0 else None
        if rm is None and pid > 0:
            rm = self.db.get_room_for_player(pid)
        members = list(rm.members) if rm is not None else ([pid] if pid > 0 else [])
        pos_best, role_best = self.db.get_room_best_players(members)
        return {
            "position_best_player": [packb(item) for item in pos_best],
            "role_best_player": [packb(item) for item in role_best],
        }

    def _cmd_set_position_rating(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = session.current_pid or 0
        position = str(req.get("position") or "").strip()
        rating = int(req.get("rating") or 0)
        if pid > 0 and position:
            self.db.record_position_rating(pid, position, rating)
            log.info(
                "[%s] CMD_SET_POSITION_RATING pid=%d position=%s rating=%d",
                session.peer,
                pid,
                position,
                rating,
            )
        return {}

    def _cmd_get_position_rating(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        target_pid = int(req.get("target_pid") or session.current_pid or 0)
        items, total_rating, total_matches = self.db.get_position_ratings(target_pid)
        return {
            "pos_rating_list": [packb(item) for item in items],
            "total_position_rating": total_rating,
            "total_position_match_num": total_matches,
        }

    def _cmd_send_kick_request(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        owner_pid = session.current_pid or 0
        target_pid = int(req.get("target_pid") or req.get("pid") or 0)
        rm = self.db.get_room_for_player(owner_pid) if owner_pid > 0 else None
        if rm is None or rm.owner_pid != owner_pid or target_pid <= 0 or target_pid == owner_pid:
            return {}
        if target_pid not in rm.members:
            return {"result": "ERR_DIFFROOMUSER"}
        rm.kicked_pids.add(target_pid)
        self._leave_room_and_broadcast(target_pid)
        self._push_to_pid(
            target_pid,
            "CMD_WATCH_ROOMSTATE",
            {"event": "Kicked", "state": "WAITING", "owner_pid": rm.owner_pid, "password": ""},
        )
        log.info(
            "[%s] CMD_SEND_KICK_REQUEST room_id=%d owner=%d kicked target=%d",
            session.peer,
            rm.room_id,
            owner_pid,
            target_pid,
        )
        return {}

    def _handle_teamplay_abnormalend(self, rm: Any, pid: int, reason: str) -> None:
        if not getattr(rm, "is_multi_lobby", False) or pid <= 0:
            return
        side = rm.side_for_player(pid)
        team_id = int(rm.teams.get(pid, 0))
        p = self.db.get_player_by_pid(pid)
        name = p.name if p else f"Player{pid}"
        rating = int(p.rating) if p else 400
        cont_win = int(p.cont_win_num) if p else 0
        pes_pname = packb(
            {
                "name": name,
                "xuid_one": "",
                "psn_user_id": packb({"account_id": pid, "online_id": "", "is_valid_cache": "YES"}),
            }
        )
        player_entry = packb(
            {
                "pid": pid,
                "pes_pname": pes_pname,
                "rating_type": "RANKMATCH",
                "rating": rating,
                "oldrating": rating,
                "rating_boost_type": "NONE",
                "rating_boost_rate": 0,
                "rating_compe": 0,
                "team_id": team_id,
                "side": side,
                "contWin_num": cont_win,
            }
        )
        verdict = {
            "player_count": 1,
            "player_list": [player_entry],
            "winner_side": "WINNER_NONE",
            "gameend_reason": reason or "DISCONN",
        }
        rm.abnormal_verdicts[pid] = verdict
        rm.entries.pop(pid, None)
        rm.member_sides.pop(pid, None)
        rm.phases.pop(pid, None)
        rm.left_game.add(pid)
        self._push_to_pid(pid, "CMD_WATCH_GAMEADDPOINT", verdict)
        eg = [packb({"pid": m, "entryNum": e_no, "gameNum": rm.game_no}) for m, e_no in rm.entries.items()][:22]
        for m in rm.members:
            self._push_to_pid(m, "CMD_WATCH_ENTRY_GAME", {"entry_count": len(eg), "entrygame": eg})
        if rm.state != "WAITING" and not rm.entries:
            rm.state = "WAITING"
            rm.member_sides.clear()
            rm.side_leaders.clear()
            rm.reset_match_state()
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
        all_players = [self._pack_room_player_entry(rm, i, m) for i, m in enumerate(rm.members)]
        self._broadcast_roomplayerlist_update(rm, "UPDATE", all_players)
