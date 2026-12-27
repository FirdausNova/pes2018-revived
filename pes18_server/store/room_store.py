"""In-memory transient state for active lobbies, match rooms, and NTL endpoints.

Note: Currently mixed into `Database` via `RoomStoreMixin` to keep existing
`self.db.*` callers unchanged during mechanical modularization. Future cleanup
can migrate this to composition (`self.rooms = RoomStore()`).
"""

from __future__ import annotations

from ..models import QuickMatchEntry, QuickMatchOption, RoomRecord


class RoomStoreMixin:
    """In-memory lobby/room/NTL/matchmaking store. Has zero dependencies on SQLite."""

    def _init_room_store(self) -> None:
        self.lobby_members: dict[int, set[int]] = {}
        self.rooms: dict[int, RoomRecord] = {}
        self.player_ntl_endpoints: dict[int, dict[str, object]] = {}
        self.quickmatch_options: dict[int, QuickMatchOption] = {}
        self.matching_queues: dict[str, list[QuickMatchEntry]] = {}
        self.quickmatch_relay_checks: dict[int, dict[int, str]] = {}
        self._next_room_id = 1

    # --- Lobbies & Rooms ---

    def join_lobby(self, lobby_id: int, pid: int, capacity: int | None = None) -> bool:
        members = self.lobby_members.get(lobby_id, set())
        if pid in members:
            return True
        if capacity is not None and len(members) >= capacity:
            return False
        self.leave_all_lobbies(pid)
        self.lobby_members.setdefault(lobby_id, set()).add(pid)
        return True

    def leave_all_lobbies(self, pid: int) -> None:
        empty: list[int] = []
        for lid, members in self.lobby_members.items():
            members.discard(pid)
            if not members:
                empty.append(lid)
        for lid in empty:
            self.lobby_members.pop(lid, None)

    def lobby_player_count(self, lobby_id: int) -> int:
        return len(self.lobby_members.get(lobby_id, set()))

    def create_room(
        self,
        lobby_id: int,
        owner_pid: int,
        name: str,
        match_type: str = "PL_VS_PL",
        max_players: int = 2,
        password: str = "",
    ) -> RoomRecord:
        self.leave_room(owner_pid)
        rid = self._next_room_id
        self._next_room_id += 1
        room = RoomRecord(
            room_id=rid,
            lobby_id=lobby_id,
            owner_pid=owner_pid,
            name=name or f"Room {rid}",
            match_type=match_type,
            max_players=max(2, min(max_players, 22)),
            password=password,
            members=[owner_pid],
        )
        self.rooms[rid] = room
        return room

    def join_room(self, room_id: int, pid: int, password: str = "") -> tuple[bool, str]:
        room = self.rooms.get(room_id)
        if not room:
            return False, "ERR_ROOMNOTEXIST"
        if room.password and room.password != password:
            return False, "ERR_INVALID_PASSWORD"
        if pid in room.kicked_pids:
            return False, "ERR_JOINKICKEDROOM"
        if pid in room.members:
            return True, "NOERR"
        if len(room.members) >= room.max_players:
            return False, "ERR_ROOMISFULL"
        self.leave_room(pid)
        room.members.append(pid)
        return True, "NOERR"

    def leave_room(self, pid: int) -> None:
        empty: list[int] = []
        for rid, room in self.rooms.items():
            if pid in room.members:
                room.members.remove(pid)
                room.member_sides.pop(pid, None)
                for s_key in [k for k, v in room.side_leaders.items() if v == pid]:
                    room.side_leaders.pop(s_key, None)
                if not room.members:
                    empty.append(rid)
                elif room.owner_pid == pid:
                    room.owner_pid = room.members[0]
        for rid in empty:
            self.rooms.pop(rid, None)
            self.quickmatch_relay_checks.pop(rid, None)

    def get_room_for_player(self, pid: int) -> RoomRecord | None:
        for room in self.rooms.values():
            if pid in room.members:
                return room
        return None

    def get_rooms_in_lobby(self, lobby_id: int) -> list[RoomRecord]:
        return [r for r in self.rooms.values() if r.lobby_id == lobby_id]

    def create_quickmatch_room(
        self,
        home_pid: int,
        away_pid: int,
        matching_type: str = "OC_QUICK",
    ) -> RoomRecord:
        self.leave_room(home_pid)
        self.leave_room(away_pid)
        rid = self._next_room_id
        self._next_room_id += 1
        room = RoomRecord(
            room_id=rid,
            lobby_id=0,
            owner_pid=home_pid,
            name=f"QuickMatch-{rid}",
            match_type="PL_VS_PL",
            max_players=2,
            password="",
            members=[home_pid, away_pid],
            state="SETENV",
            game_no=1,
            is_quick_match=True,
            matching_type=matching_type,
        )
        self.rooms[rid] = room
        return room

    def get_room_by_id(self, room_id: int) -> RoomRecord | None:
        return self.rooms.get(room_id)

    def cleanup_player_state(self, pid: int) -> None:
        """Release transient per-player in-memory state when a player has no active sessions."""
        self.player_ntl_endpoints.pop(pid, None)
        self.quickmatch_options.pop(pid, None)
        self.leave_all_lobbies(pid)

    def clear_room_store(self) -> None:
        """Release all transient in-memory collections on database shutdown."""
        self.lobby_members.clear()
        self.rooms.clear()
        self.player_ntl_endpoints.clear()
        self.quickmatch_options.clear()
        self.matching_queues.clear()
        self.quickmatch_relay_checks.clear()
