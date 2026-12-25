"""WatchList packing and bounded real-time push helpers for match rooms and sessions."""

from __future__ import annotations

from typing import Any

from ..config import RESULT_OK
from ..msgpack_codec import packb
from .session import ClientSession

MAX_PENDING_PUSHES = 256


class RoomPushMixin:
    """Room/player WatchList serializers and bounded per-session push helpers.

    Expects on `self` (provided by CommandDispatcher):
      - `self.db`: Database
      - `self._active_sessions`: dict[str, ClientSession]
    Helpers consumed across handler mixins:
      - `_pack_room_entry`, `_pack_room_player_entry`
      - `_enqueue_push`, `_push_to_pid`
      - `_broadcast_roomlist_update`, `_broadcast_roomplayerlist_update`
    """

    def _pack_room_entry(self, rm: Any, room_number: int) -> bytes:
        owner = self.db.get_player_by_pid(rm.owner_pid)
        owner_name = owner.name if owner else f"Player{rm.owner_pid}"
        gamers = [
            packb(
                {
                    "pid": m_pid,
                    "is_room_owner": "YES" if m_pid == rm.owner_pid else "NO",
                    "side": rm.side_for_player(m_pid),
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
                "is_invite_limit": rm.is_invite_limit,
                "dlcontent": "NO",
                "is_original_player": rm.is_original_player,
                "vs_com": rm.vs_com,
                "owner_pname": owner_pname,
                "owner_lang": "US",
                "room_user_count": len(rm.members),
                "is_anyplayers": rm.is_anyplayers,
                "is_select_gk": rm.is_select_gk,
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
            "side": rm.side_for_player(m_pid),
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

    def _broadcast_roomplayerlist_update(
        self, rm: Any, list_type: str, items: list[bytes], exclude_peer: str | None = None
    ) -> None:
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
