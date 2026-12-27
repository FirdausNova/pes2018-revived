"""Server/lobby selection and block navigation handlers."""

from __future__ import annotations

import logging
from typing import Any

from ..msgpack_codec import packb
from .session import ClientSession

log = logging.getLogger("pes18.handlers")
BLOCK_CAPACITY = 100


class LobbyHandlersMixin:
    """Lobby list, lobby join/leave, and block list/join/leave handlers.

    Expects on `self` (provided by CommandDispatcher):
      - `self.cfg`: ServerConfig
      - `self.db`: Database
      - `self._active_sessions`: dict[str, ClientSession]
    Cross-mixin method dependencies: none.
    """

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
        # Verified in sub_141A1EB70: has_info is a string ("NO" / "YES")
        lobby_id = int(req.get("lobby_id", 1))
        lb = next((x for x in self.cfg.lobbies if x.lobby_id == lobby_id), None)
        name = lb.name if lb else f"Lobby {lobby_id}"
        is_multi = lb is not None and str(lb.lobby_type or "").upper() == "MULTI"
        return {
            "has_info": "NO",
            "title": name,
            "sentence_info": "PES 2018 Revived Team Play Lobby (Up to 11v11)" if is_multi else "PES 2018 Revived Match Lobby",
            "sentence_intro": "Create or join a Team Play room to play." if is_multi else "Create or join a match room to play.",
        }

    def _cmd_join_lobby(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        lobby_id = int(req.get("lobby_id", 1))
        pid = session.current_pid or 0
        capacity = next((lb.player_num_max for lb in self.cfg.lobbies if lb.lobby_id == lobby_id), None)
        if pid > 0 and not self.db.join_lobby(lobby_id, pid, capacity):
            return {"result": "ERR_LOBBYUSERMAX"}
        if session.current_lobby_id != lobby_id:
            self._clear_block(session)
        session.in_coop_mode = False
        session.current_lobby_id = lobby_id
        log.info("[%s] Joined lobby_id=%d pid=%d", session.peer, lobby_id, pid)
        return {
            "gamerelay_web_url": "",
        }

    def _cmd_leave_lobby(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        if session.current_pid is not None:
            self.db.leave_all_lobbies(session.current_pid)
        session.current_lobby_id = None
        self._clear_block(session)
        return {}

    def _block_count(self, lobby_id: int, block_id: int) -> int:
        return sum(
            1 for s in self._active_sessions.values()
            if s.current_lobby_id == lobby_id and s.extra.get("block_id") == block_id
        )

    def _cmd_get_blocklist(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified response schema @ 0x1419ed690: count + bklist of packb({block_id, name, player_num, max_player_num})
        lobby_id = session.current_lobby_id or 1

        ltype = self._lobby_type_for_id(lobby_id)
        block_name = {
            "MULTI": "Team Play Rooms",
            "MYCLUB": "myClub Friendly Rooms",
        }.get(ltype, "Friendly Match Rooms")
        blocks = [
            packb(
                {
                    "block_id": 1,
                    "name": block_name,
                    "player_num": self._block_count(lobby_id, 1),
                    "max_player_num": BLOCK_CAPACITY,
                }
            ),
        ]
        return {
            "count": len(blocks),
            "bklist": blocks,
        }

    def _cmd_join_block(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        block_id = int(req.get("block_id") or 1)
        if session.extra.get("block_id") != block_id:
            if self._block_count(session.current_lobby_id or 1, block_id) >= BLOCK_CAPACITY:
                return {"result": "ERR_BLOCKISFULL"}
        session.extra["block_id"] = block_id
        log.info("[%s] Joined block_id=%d", session.peer, block_id)
        return {}

    @staticmethod
    def _clear_block(session: ClientSession) -> None:
        session.extra.pop("block_id", None)
        session.extra.pop("roomlist_watch_lobby", None)
        session.extra.pop("roomlist_watch_rqid", None)

    def _cmd_leave_block(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        self._clear_block(session)
        return {}

    def _cmd_reqwatchl_block_match_list(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe sub_141A3DA50 (ctor sub_141A3C830)
        return {
            "list_type": "ADD",
            "list_num": 0,
            "list_key_name": "room_id",
            "list_data": [],
        }
