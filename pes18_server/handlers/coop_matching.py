"""Online Co-op matchmaking (group, match, vsCOM) and post-match XP/grade handlers.

All response/push schemas were reverse-engineered directly from PES2018.exe:
  - CMD_GET_COOP_QUICKMATCHOPTION   : VA 0x1425A54F8
  - CMD_WATCH_COOP_MATCHING         : Unpack sub_141AA4860
  - CMD_WATCH_COOP_GROUP_MATCHING   : Unpack sub_141AA0160
  - CMD_WATCH_COOP_VSCOM_OPPONENT   : Unpack sub_1418E97D0
  - CMD_GET_COOP_LEVEL_RESULT       : Unpack sub_1418CA120
  - CMD_GET_COOP_ASSIST_BEGINNER_BONUS : VA 0x1425A9FA8
"""

from __future__ import annotations

import logging
import random
import time
from typing import Any

from ..msgpack_codec import packb, unpackb
from ..team_data import GAME_TEAMS
from .session import ClientSession

log = logging.getLogger("pes18.handlers")

# Top DP 4.00 European clubs (TEAM_A clubs 100..1999 + partner club Liverpool 103;
# excludes national teams <100 and Classic teams >=2000).
_COOP_TOP_CLUBS: tuple[int, ...] = tuple(
    sorted({tid for tid, cls, _ in GAME_TEAMS if cls == "TEAM_A" and 100 <= tid < 2000} | {103})
)


def _pick_coop_vscom_teams(raw_my_team: int, raw_vs_team: int) -> tuple[int, int]:
    """Resolve Casual/Clan Match VS COM club IDs, randomizing unset 0x3FFFF sentinels."""
    my_valid = 0 < raw_my_team < 0x3FFFF
    vs_valid = 0 < raw_vs_team < 0x3FFFF
    if my_valid and vs_valid:
        return raw_my_team, raw_vs_team
    if my_valid:
        choices = [t for t in _COOP_TOP_CLUBS if t != raw_my_team] or [108]
        return raw_my_team, random.choice(choices)
    if vs_valid:
        choices = [t for t in _COOP_TOP_CLUBS if t != raw_vs_team] or [101]
        return random.choice(choices), raw_vs_team
    if len(_COOP_TOP_CLUBS) >= 2:
        t1, t2 = random.sample(_COOP_TOP_CLUBS, 2)
        return t1, t2
    return 101, 108


class CoopMatchingHandlersMixin:
    """Co-op QuickMatch options, group/match matchmaking, vsCOM opponent, and level XP handlers.

    Expects on `self`:
      - From CommandDispatcher: `self.db` (Database), `self._active_sessions`
      - From RoomHandlersMixin: `_push_to_pid(pid, msgid, body)`
      - From QuickMatchHandlersMixin: `_pack_matching_member(...)`
      - From CoopRoomsHandlersMixin: `_resolve_coop_pid`, `_pack_coop_user_info`
    """

    def _get_or_create_coop_qm_opt(self, pid: int) -> dict[str, str]:
        opt = self.db.coop_qm_options.get(pid)
        if opt is None:
            opt = {
                "is_vscom": "NO",
                "force_alone": "NO",
                "cpu_level_min": "NORMAL",
                "cpu_level_max": "NORMAL",
            }
            self.db.coop_qm_options[pid] = opt
        return opt

    def _pack_coop_matching_member(
        self,
        pid: int,
        *,
        matching_order: int,
        is_owner: bool,
        side: str,
        guest_kind: str = "GUEST_NONE",
    ) -> bytes:
        # Verified in PES2018.exe sub_1402B8F40 & sub_141A9F4D0:
        # guest_kind enum is ("GUEST_NONE", "GUEST", "PLATFORM_GUEST").
        prof = self.db.get_or_create_coop_profile(pid) if pid > 0 else {}
        base_member = self._pack_matching_member(
            pid,
            matching_order=matching_order,
            is_owner=is_owner,
            side=side,
            has_guestplayer="NO",
        )
        return packb(
            {
                "member": base_member,
                "guest_kind": guest_kind,
                "is_coop_beginner": str(prof.get("is_coop_beginner") or "NO"),
                "is_follow": "NO",
                "coop_level": int(prof.get("coop_level") or 1),
                "coop_manner": str(prof.get("coop_manner") or "AAA"),
            }
        )

    def _pack_coop_group(
        self,
        pids: list[int],
        *,
        owner_pid: int,
        group_id: int,
        side: str,
        order_offset: int,
        use_team_id: int = 0,
    ) -> bytes:
        packed_members = [
            self._pack_coop_matching_member(
                m_pid,
                matching_order=order_offset + idx,
                is_owner=(m_pid == owner_pid),
                side=side,
            )
            for idx, m_pid in enumerate(pids)
        ]
        return packb(
            {
                "member_list": packed_members,
                "member_list_num": len(packed_members),
                "use_team_id": int(use_team_id),
                "owner_pid": int(owner_pid),
                "group_id": int(group_id),
            }
        )

    def _cmd_get_coop_quickmatchoption(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        return dict(self._get_or_create_coop_qm_opt(pid))

    def _cmd_set_coop_quickmatchoption(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        opt = self._get_or_create_coop_qm_opt(pid)
        for key in ("is_vscom", "force_alone", "cpu_level_min", "cpu_level_max"):
            if req.get(key) is not None and str(req[key]):
                opt[key] = str(req[key])
        return {}

    def _mark_coop_mode(self, pids: list[int], enabled: bool = True) -> None:
        pid_set = {int(p) for p in pids if p}
        for s in self._active_sessions.values():
            if s.current_pid in pid_set:
                s.in_coop_mode = enabled

    def _cmd_start_coop_group_matching(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        session.in_coop_mode = True
        mtype = str(req.get("matching_type") or "COOP_CASUAL")
        com_min = str(req.get("com_level_min") or "NORMAL")
        com_max = str(req.get("com_level_max") or "NORMAL")
        active_pids = {s.current_pid for s in self._active_sessions.values() if s.current_pid is not None}
        queue = self.db.coop_group_queues.setdefault(mtype, [])
        queue[:] = [e for e in queue if pid not in e["pids"] and (not active_pids or any(p in active_pids for p in e["pids"]))]

        if queue:
            peer = queue.pop(0)
            if not queue:
                self.db.coop_group_queues.pop(mtype, None)
            owner_pid = int(peer["pids"][0])
            group_pids = [owner_pid, pid]
            vroom = self.db.create_quickmatch_room(owner_pid, pid, matching_type=mtype)
            self.db.quickmatch_relay_checks[vroom.room_id] = {}
            members = [
                self._pack_coop_matching_member(m, matching_order=i, is_owner=(m == owner_pid), side="HOME")
                for i, m in enumerate(group_pids)
            ]
            payload = {
                "member_list": members,
                "member_list_num": len(members),
                "matching_state": "FINISH",
                "com_level_min": com_min,
                "com_level_max": com_max,
            }
            self._mark_coop_mode(group_pids, True)
            for m in group_pids:
                self._push_to_pid(m, "CMD_WATCH_COOP_GROUP_MATCHING", payload)
            log.info("[%s] CMD_START_COOP_GROUP_MATCHING (%s) MATCHED group=%s", session.peer, mtype, group_pids)
            return {}

        queue.append({"pids": [pid], "enqueued_at": time.monotonic(), "com_min": com_min, "com_max": com_max})
        self_members = [self._pack_coop_matching_member(pid, matching_order=0, is_owner=True, side="HOME")]
        self._push_to_pid(
            pid,
            "CMD_WATCH_COOP_GROUP_MATCHING",
            {
                "member_list": self_members,
                "member_list_num": 1,
                "matching_state": "SEARCHING",
                "com_level_min": com_min,
                "com_level_max": com_max,
            },
        )
        return {}

    def _cmd_cancel_coop_group_matching(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        self.db.cleanup_coop_player(pid)
        if pid > 0:
            self._push_to_pid(
                pid,
                "CMD_WATCH_COOP_GROUP_MATCHING",
                {
                    "member_list": [],
                    "member_list_num": 0,
                    "matching_state": "CANCEL",
                    "com_level_min": "NORMAL",
                    "com_level_max": "NORMAL",
                },
            )
        return {}

    def _extract_coop_group_pids(self, pid: int, req: dict[str, Any]) -> list[int]:
        pids: list[int] = []
        raw_list = req.get("coop_player_info_list")
        if isinstance(raw_list, (list, tuple)):
            for item in raw_list:
                obj = item
                if isinstance(obj, (bytes, bytearray)):
                    try:
                        obj = unpackb(bytes(obj))
                    except Exception:
                        continue
                if isinstance(obj, dict):
                    uid = obj.get("user_id")
                    if isinstance(uid, (bytes, bytearray)):
                        try:
                            uid = unpackb(bytes(uid))
                        except Exception:
                            uid = {}
                    mpid = int(uid.get("pid") or 0) if isinstance(uid, dict) else int(obj.get("pid") or 0)
                    if mpid > 0 and mpid not in pids:
                        pids.append(mpid)
        if not pids:
            rm = self.db.get_coop_room_for_player(pid)
            pids = list(rm.members) if rm is not None else ([pid] if pid > 0 else [])
        elif pid > 0 and pid not in pids:
            pids.insert(0, pid)
        return pids

    def _cmd_start_coop_matching(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        session.in_coop_mode = True
        mtype = str(req.get("matching_type") or "COOP_MATCH")
        use_team_id = int(req.get("use_team_id") or 0)
        owner_pid = int(req.get("owner_pid") or pid)
        group_pids = self._extract_coop_group_pids(pid, req)

        active_pids = {s.current_pid for s in self._active_sessions.values() if s.current_pid is not None}
        queue = self.db.coop_match_queues.setdefault(mtype, [])
        queue[:] = [e for e in queue if owner_pid not in e["pids"] and (not active_pids or any(p in active_pids for p in e["pids"]))]

        if queue:
            peer_grp = queue.pop(0)
            if not queue:
                self.db.coop_match_queues.pop(mtype, None)
            home_pids: list[int] = list(peer_grp["pids"])
            away_pids: list[int] = list(group_pids)
            home_owner = int(peer_grp["owner_pid"])
            away_owner = owner_pid
            gid1 = self.db._next_coop_group_id
            gid2 = gid1 + 1
            self.db._next_coop_group_id += 2

            # Create virtual match room so CMD_GET_GAMERELAY / CMD_SET_GAMERELAY_CHECK_RES / match flow work seamlessly
            vroom = self.db.create_quickmatch_room(home_owner, away_owner, matching_type=mtype)
            for extra_pid in home_pids + away_pids:
                if extra_pid not in vroom.members:
                    vroom.members.append(extra_pid)
            self.db.quickmatch_relay_checks[vroom.room_id] = {}

            g1 = self._pack_coop_group(
                home_pids, owner_pid=home_owner, group_id=gid1, side="HOME", order_offset=0, use_team_id=int(peer_grp["use_team_id"])
            )
            g2 = self._pack_coop_group(
                away_pids, owner_pid=away_owner, group_id=gid2, side="AWAY", order_offset=len(home_pids), use_team_id=use_team_id
            )
            payload = {"group_list": [g1, g2], "group_list_num": 2, "matching_state": "FINISH"}
            self._mark_coop_mode(vroom.members, True)
            for m_pid in vroom.members:
                self._push_to_pid(m_pid, "CMD_WATCH_COOP_MATCHING", payload)
            log.info("[%s] CMD_START_COOP_MATCHING (%s) MATCHED room_id=%d home=%s away=%s", session.peer, mtype, vroom.room_id, home_pids, away_pids)
            return {}

        queue.append({"pids": group_pids, "owner_pid": owner_pid, "use_team_id": use_team_id, "enqueued_at": time.monotonic()})
        cond = {
            "manner_min": "C",
            "manner_max": "AAA",
            "coop_play_level_min": 1,
            "coop_play_level_max": 99,
            "team_power_level_min": 1,
            "team_power_level_max": 5,
        }
        g_self = self._pack_coop_group(group_pids, owner_pid=owner_pid, group_id=1, side="HOME", order_offset=0, use_team_id=use_team_id)
        for m_pid in group_pids:
            self._push_to_pid(m_pid, "CMD_WATCH_COOP_MATCHING_CONDITION", cond)
            self._push_to_pid(m_pid, "CMD_WATCH_COOP_MATCHING", {"group_list": [g_self], "group_list_num": 1, "matching_state": "SEARCHING"})
        return {}

    def _cmd_cancel_coop_matching(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        self.db.cleanup_coop_player(pid)
        if pid > 0:
            self._push_to_pid(pid, "CMD_WATCH_COOP_MATCHING", {"group_list": [], "group_list_num": 0, "matching_state": "CANCEL"})
        return {}

    @staticmethod
    def _pack_coop_vscom_teams(my_team_id: int, vs_team_id: int, com_level: str) -> tuple[bytes, bytes]:
        empty_team_data = packb(
            {
                "squad_id": 0,
                "name": "",
                "member_list": [],
                "member_num": 0,
                "is_entry_compe": "NO",
                "coach_id_list": [],
                "coach_unique_id_list": [],
                "gameplan_data_size": 0,
                "gameplan_data": "",
            }
        )
        my_team = packb(
            {
                "team_name": "",
                "team_name_short": "",
                "base_team_id": my_team_id,
                "team_data": empty_team_data,
                "team_name_commentary_id": 0xFFFF,
            }
        )
        com_team = packb(
            {
                "side": "AWAY",
                "com_level": com_level,
                "team_name": "COM Co-op",
                "team_name_short": "COM",
                "base_team_id": vs_team_id,
                "team_data": empty_team_data,
                "pes_pname": packb(
                    {
                        "name": "COM",
                        "npid": packb({"handler": packb({"data": "", "term": 0, "dummy": []}), "opt": [], "reserved": []}),
                        "xuid": 0,
                        "xuid_one": "",
                        "psn_user_id": packb({"account_id": 0, "online_id": "", "is_valid_cache": "NO"}),
                    }
                ),
                "pid": 0xFFFFFFFF,
                "team_name_commentary_id": 0xFFFF,
            }
        )
        return my_team, com_team

    def _cmd_start_coop_vscom_opponent(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified push schema in PES2018.exe sub_1418E97D0 + handler sub_140E6E180 / sub_140E6E320.
        # - Client sends 0x3FFFF (262143) when team IDs are unset; replace with valid DP 4.00 clubs.
        # - com_team.pid MUST be 0xFFFFFFFF (MSGPACK_OBJECT_POSITIVE_INTEGER -> int32 -1 at a2+2552):
        #   sub_1418E8A50 defaults it to 0, which makes sub_140E6E320 take the MyClub squad path and
        #   dereference coach_id_list[0] (**(uint**)(a2+240) == NULL) -> immediate client crash.
        pid = self._resolve_coop_pid(session, req)
        session.in_coop_mode = True
        owner_pid = int(req.get("owner_pid") or pid)
        raw_my_team = int(req.get("my_team_id") or 0)
        raw_vs_team = int(req.get("vs_team_id") or 0)
        my_team_id, vs_team_id = _pick_coop_vscom_teams(raw_my_team, raw_vs_team)
        com_level = str(req.get("com_level_min") or "NORMAL")
        is_myclub = str(req.get("is_myclub_mode") or "NO").upper() == "YES"
        my_team, com_team = self._pack_coop_vscom_teams(my_team_id, vs_team_id, com_level)

        rm = self.db.get_coop_room_for_player(pid)
        vrm = self.db.get_room_for_player(pid)
        if rm is not None:
            rm.is_game, rm.room_phase, rm.is_myclub_mode = "YES", "GAME", is_myclub
            rm.goals.clear(); rm.pk_goals.clear(); rm.goal_events.clear(); rm.phase_timers.clear(); rm.phases.clear(); rm.shootout_gtimer = None; rm.verdict_pushed = False; rm.verdict_body = None
            self.db.quickmatch_relay_checks.pop(-rm.room_id, None)
            self.db.myclub_coop_elected.pop(rm.room_id, None)
        if vrm is not None:
            self.db.quickmatch_relay_checks.pop(vrm.room_id, None)
            self.db.myclub_coop_elected.pop(-vrm.room_id, None)
        targets = list(rm.members) if rm is not None else (list(vrm.members) if vrm is not None else [pid])
        if is_myclub and hasattr(self, "_build_myclub_coop_squad"):
            my_team = self._build_myclub_coop_squad(owner_pid, targets)["my_team"]
        payload = {"my_team": my_team, "com_team": com_team, "owner_pid": owner_pid}
        log.info(
            "[%s] CMD_START_COOP_VSCOM_OPPONENT pid=%d owner=%d my_team=%d vs_team=%d com_level=%s is_myclub=%s -> targets=%s",
            session.peer, pid, owner_pid, my_team_id, vs_team_id, com_level, is_myclub, targets,
        )
        self._mark_coop_mode(targets, True)
        for m_pid in targets:
            self._push_to_pid(m_pid, "CMD_WATCH_COOP_VSCOM_OPPONENT", payload)
        return {}
