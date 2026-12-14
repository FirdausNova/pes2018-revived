"""Quick Match settings, automatic matchmaking queue, and GameRelay check handlers.

All command schemas and enum values were reverse-engineered directly from PES2018.exe:
  - CMD_GET_GAME_TEAM_LIST       : Unpack sub_1419A2620, OnResponse sub_140EA46B0
  - CMD_GET_OFTEN_USED_TEAM_LIST : Unpack sub_141A220E0
  - CMD_GET_QUICKMATCHOPTION     : Unpack sub_141A24520, OnResponse sub_140EC8710
  - CMD_SET_QUICKMATCHOPTION     : Ctor   sub_141A59F50
  - CMD_START_MATCHING           : Pack   sub_141A60C60, matching_type sub_1402BD700
  - CMD_CANCEL_MATCHING          : Ctor   sub_1419E59C0
  - CMD_WATCH_MATCHING           : Unpack sub_141A6E810, OnWatch sub_140EDC6F0, state sub_1402B9F80
  - CMD_WATCH_MATCHING_CONDITION : Unpack sub_141A72A10
  - CMD_GET_GAMERELAY            : Unpack sub_14196A5B0, OnResponse sub_147B2E2C0, sycom sub_1402B7E50
  - CMD_SET_GAMERELAY_CHECK_RES  : Setup  sub_140EAD050
  - CMD_WATCH_GAMERELAY_CHECK_RES: OnWatch sub_140E921B0, error_code sub_1402B8AD0
  - CMD_SEND_MATCHING_RESULT     : Ctor   sub_141901E60
  - TaskQuickMatching::Update    : sub_140F048A0 (cases 0..0x1F)
"""

from __future__ import annotations

import logging
import time
from typing import Any

from ..models import QuickMatchEntry, QuickMatchOption
from ..msgpack_codec import packb
from ..team_data import list_packed_game_teams
from .session import ClientSession

log = logging.getLogger("pes18.handlers")

DEFAULT_LAST_USED_TEAM_ID = 0x3FFFF  # Verified default in sub_141A21900


class QuickMatchHandlersMixin:
    """Quick Match option, matchmaking queue, and GameRelay P2P negotiation handlers.

    Expects on `self`:
      - From CommandDispatcher: `self.db` (Database), `self._active_sessions`
      - From RoomHandlersMixin:
        - `_push_to_pid(pid, msgid, body)`
    """

    def _get_or_create_qm_option(self, pid: int) -> QuickMatchOption:
        opt = self.db.quickmatch_options.get(pid)
        if opt is None:
            opt = QuickMatchOption()
            self.db.quickmatch_options[pid] = opt
        return opt

    def _remove_from_matching_queues(self, pid: int) -> bool:
        removed = False
        empty_keys: list[str] = []
        for mtype, queue in self.db.matching_queues.items():
            before = len(queue)
            queue[:] = [e for e in queue if e.pid != pid]
            if len(queue) != before:
                removed = True
            if not queue:
                empty_keys.append(mtype)
        for mtype in empty_keys:
            self.db.matching_queues.pop(mtype, None)
        return removed

    def _build_recent_wdl(self, pid: int, limit: int = 5) -> list[bytes]:
        history = self.db.get_match_history(pid, limit=limit)
        out: list[bytes] = []
        for rec in history:
            is_home = rec.home_pid == pid
            team_id = rec.home_team_id if is_home else rec.away_team_id
            if rec.winner_side == "WINNER_NONE":
                res = "DRAW"
            elif (is_home and rec.winner_side == "WINNER_HOME") or (
                not is_home and rec.winner_side == "WINNER_AWAY"
            ):
                res = "WIN"
            else:
                res = "LOSE"
            out.append(packb({"team_id": int(team_id), "game_result": res}))
        return out

    def _pack_matching_member(
        self,
        pid: int,
        *,
        matching_order: int,
        is_owner: bool,
        side: str,
        has_guestplayer: str = "NO",
        compe_id: int = 0,
    ) -> bytes:
        p = self.db.get_player_by_pid(pid)
        ntl = self.db.player_ntl_endpoints.get(pid, {})
        comp_entry = self.db.get_competition_entry(compe_id, pid) if compe_id > 0 else None
        base_team_id = int(comp_entry["team_id"]) if comp_entry else 0
        team_name = str(comp_entry["team_name"]) if comp_entry else ""
        empty_addr = packb({"address_family": 0, "sa_data": ""})
        division = f"D{p.division}" if (p and 1 <= p.division <= 12) else "NONE"
        entry: dict[str, Any] = {
            "matching_order": int(matching_order),
            "is_owner": "YES" if is_owner else "NO",
            "pid": int(pid),
            "pname": p.name if p else f"Player{pid}",
            "host_addr": ntl.get("host_addr") if ntl.get("host_addr") is not None else empty_addr,
            "reflexive_addr": ntl.get("reflexive_addr") if ntl.get("reflexive_addr") is not None else empty_addr,
            "relayed_addr": ntl.get("relayed_addr") if ntl.get("relayed_addr") is not None else empty_addr,
            "ntl_nat_type": int(ntl.get("ntl_nat_type") or 0),
            "has_guestplayer": has_guestplayer or "NO",
            "xuid": 0,
            "xuid_one": "",
            "psn_user_id": packb({"account_id": int(pid), "online_id": "", "is_valid_cache": "YES"}),
            "npid": packb(
                {
                    "handler": packb({"data": "", "term": 0, "dummy": []}),
                    "opt": [],
                    "reserved": [],
                }
            ),
            "rating": int(p.rating) if p else 400,
            "ml_team_name": "",
            "ml_base_team_id": 0,
            "manner": p.manner if p else "AAA",
            "region": "US",
            "team_power_lv": "TEAM_POWER_NONE",
            "league": "",
            "team_power": 0,
            "division": division,
            "side": side,
            "retry_num": 0,
            "base_team_id": base_team_id,
            "team_name": team_name,
            "hometown_info": packb({"nation_id": 0, "label": "", "name": ""}),
            "game_result_wdl": self._build_recent_wdl(pid),
            "is_pes_league_mode": "NO",
        }
        return packb(entry)

    def _build_watch_matching_payload(
        self,
        matching_state: str,
        members_packed: list[bytes],
        *,
        ping: int = 30,
    ) -> dict[str, Any]:
        return {
            "player_num": len(members_packed),
            "member": members_packed,
            "matching_state": matching_state,
            "is_special_match": "NO",
            "special_match_rate": 100,
            "ping": int(ping),
            "is_first_rookie_match": "NO",
        }

    def _cleanup_quickmatch_player(self, pid: int) -> None:
        """Remove disconnected player from matchmaking queue and abort pending relay check."""
        self._remove_from_matching_queues(pid)
        rm = self.db.get_room_for_player(pid)
        if rm is not None and rm.is_quick_match:
            others = [m for m in rm.members if m != pid]
            if rm.room_id in self.db.quickmatch_relay_checks:
                self.db.quickmatch_relay_checks.pop(rm.room_id, None)
                for other_pid in others:
                    self._push_to_pid(other_pid, "CMD_WATCH_GAMERELAY_CHECK_RES", {"error_code": "ER_CONNECT"})
            self.db.leave_room(pid)

    # --- Command Handlers ---

    def _cmd_get_game_team_list(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified schema in sub_1419A2620 & sub_140EA46B0:
        # team_list_num (int), team_list (list of packb({team_id, team_class, division_point}))
        team_class = str(req.get("team_class") or "TEAM_NONE")
        packed = list_packed_game_teams(team_class)
        log.info(
            "[%s] CMD_GET_GAME_TEAM_LIST team_class=%s is_pesleague=%r -> %d teams",
            session.peer,
            team_class,
            req.get("is_pesleague"),
            len(packed),
        )
        return {
            "team_list_num": len(packed),
            "team_list": packed,
        }

    def _cmd_get_often_used_team_list(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified schema in sub_141A220E0: used_team_id_list (list[int]), used_team_id_list_num, last_used_team_id
        pid = int(req.get("pid") or session.current_pid or 0)
        history = self.db.get_match_history(pid, limit=20) if pid else []
        seen: list[int] = []
        last_tid = DEFAULT_LAST_USED_TEAM_ID
        for rec in history:
            tid = rec.home_team_id if rec.home_pid == pid else rec.away_team_id
            if tid > 0:
                if last_tid == DEFAULT_LAST_USED_TEAM_ID:
                    last_tid = tid
                if tid not in seen:
                    seen.append(tid)
                if len(seen) >= 6:
                    break
        return {
            "used_team_id_list": seen,
            "used_team_id_list_num": len(seen),
            "last_used_team_id": last_tid,
        }

    def _cmd_get_quickmatchoption(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified schema in sub_141A24520 & sub_140EC8710
        pid = int(req.get("pid") or session.current_pid or 0)
        opt = self._get_or_create_qm_option(pid)
        return {
            "is_pass_level": opt.is_pass_level,
            "rating_level": opt.rating_level,
            "ping_level": opt.ping_level,
            "team_class": opt.team_class,
            "is_league": opt.is_league,
            "is_team_power_lv": opt.is_team_power_lv,
        }

    def _cmd_set_quickmatchoption(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = int(req.get("pid") or session.current_pid or 0)
        opt = self._get_or_create_qm_option(pid)
        for field_name in (
            "is_pass_level",
            "rating_level",
            "ping_level",
            "team_class",
            "is_league",
            "is_team_power_lv",
        ):
            val = req.get(field_name)
            if val is not None and str(val):
                setattr(opt, field_name, str(val))
        log.info(
            "[%s] CMD_SET_QUICKMATCHOPTION pid=%d rating=%s ping=%s team_class=%s pass=%s",
            session.peer,
            pid,
            opt.rating_level,
            opt.ping_level,
            opt.team_class,
            opt.is_pass_level,
        )
        return {}

    def _cmd_start_matching(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        if session.current_pid is None and session.account_id is not None:
            players = self.db.get_players_for_account(session.account_id)
            if players:
                session.current_pid = players[0].pid
        pid = int(req.get("pid") or session.current_pid or 0)
        session.in_coop_mode = False
        matching_type = str(req.get("matching_type") or "OC_QUICK")
        has_guest = str(req.get("has_guestplayer") or "NO")

        # Clean any stale quick-match room or queue membership for this player
        self._remove_from_matching_queues(pid)
        old_rm = self.db.get_room_for_player(pid)
        if old_rm is not None and old_rm.is_quick_match:
            self.db.quickmatch_relay_checks.pop(old_rm.room_id, None)
            self.db.leave_room(pid)

        is_compe_match = matching_type in ("COMPE", "MYCLUB_COMPE", "PES_LEAGUE")
        compe_id = self.db.get_player_competition_id(pid) if (is_compe_match and pid > 0) else 0
        queue_key = f"{matching_type}:{compe_id}" if compe_id > 0 else matching_type
        queue = self.db.matching_queues.setdefault(queue_key, [])
        # Drop any queued entries whose session is no longer connected
        active_pids = {s.current_pid for s in self._active_sessions.values() if s.current_pid is not None}
        queue[:] = [e for e in queue if e.pid != pid and (not active_pids or e.pid in active_pids)]

        if queue:
            peer_entry = queue.pop(0)
            home_pid = peer_entry.pid
            away_pid = pid
            rm = self.db.create_quickmatch_room(home_pid, away_pid, matching_type)
            self.db.quickmatch_relay_checks[rm.room_id] = {}
            members_packed = [
                self._pack_matching_member(
                    home_pid,
                    matching_order=0,
                    is_owner=True,
                    side="HOME",
                    has_guestplayer=peer_entry.has_guestplayer,
                    compe_id=compe_id,
                ),
                self._pack_matching_member(
                    away_pid,
                    matching_order=1,
                    is_owner=False,
                    side="AWAY",
                    has_guestplayer=has_guest,
                    compe_id=compe_id,
                ),
            ]
            finish_payload = self._build_watch_matching_payload("FINISH", members_packed)
            self._push_to_pid(home_pid, "CMD_WATCH_MATCHING", finish_payload)
            self._push_to_pid(away_pid, "CMD_WATCH_MATCHING", finish_payload)
            log.info(
                "[%s] CMD_START_MATCHING (%s) MATCHED room_id=%d home_pid=%d away_pid=%d",
                session.peer,
                matching_type,
                rm.room_id,
                home_pid,
                away_pid,
            )
            return {}

        entry = QuickMatchEntry(
            pid=pid,
            matching_type=matching_type,
            has_guestplayer=has_guest,
            pass_level=int(req.get("pass_level") or 0),
            is_pass_level=str(req.get("is_pass_level") or "NO"),
            is_coach_mode=str(req.get("is_coach_mode") or "NO"),
            rating_level=str(req.get("rating_level") or "RATING_LEVEL_NONE"),
            ping_level=str(req.get("ping_level") or "PING_LEVEL_NONE"),
            class_type=str(req.get("class_type") or "TEAM_NONE"),
            use_team_class_type=str(req.get("use_team_class_type") or "TEAM_NONE"),
            is_team_power_lv=str(req.get("is_team_power_lv") or "NO"),
            enqueued_at=time.monotonic(),
        )
        queue.append(entry)
        self._push_to_pid(
            pid,
            "CMD_WATCH_MATCHING_CONDITION",
            {"rating_min": 0, "rating_max": 9999, "manner_min": "C", "manner_max": "AAA"},
        )
        self_member = [
            self._pack_matching_member(
                pid,
                matching_order=0,
                is_owner=True,
                side="HOME",
                has_guestplayer=has_guest,
            )
        ]
        self._push_to_pid(pid, "CMD_WATCH_MATCHING", self._build_watch_matching_payload("SEARCHING", self_member))
        log.info(
            "[%s] CMD_START_MATCHING (%s) queued pid=%d (queue_len=%d)",
            session.peer,
            matching_type,
            pid,
            len(queue),
        )
        return {}

    def _cmd_cancel_matching(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe sub_140EDC6F0 + sub_140F02A20 (TaskQuickMatching case 6):
        # Client waits for CMD_WATCH_MATCHING with matching_state="CANCEL" (enum 4 -> state 6)
        # before calling sub_140F05260 to exit the matchmaking screen.
        pid = int(req.get("pid") or session.current_pid or 0)
        removed = self._remove_from_matching_queues(pid)
        if pid > 0:
            self._push_to_pid(pid, "CMD_WATCH_MATCHING", self._build_watch_matching_payload("CANCEL", []))
        log.info("[%s] CMD_CANCEL_MATCHING pid=%d removed=%s -> pushed CANCEL", session.peer, pid, removed)
        return {}

    def _cmd_get_gamerelay(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified schema in sub_14196A5B0 & sub_147B2E2C0 (game_sycom enum in sub_1402B7E50: "P2P" / "SC"):
        # - 1v1 QuickMatch / Divisions use "P2P" (direct UDP P2P between peers).
        # - Online Co-op (OnlineModeTaskCoopSession sub_140F0B710) hardcodes MODE_CS ("SC") and refuses "P2P",
        #   so Co-op sessions receive our UDP GameRelay endpoint (<public_host>:<gamerelay_udp_port>).
        pid = int(req.get("pid") or session.current_pid or 0)
        coop_rm = self.db.get_coop_room_for_player(pid) if pid > 0 else None
        vrm = self.db.get_room_for_player(pid) if pid > 0 else None
        is_coop = (
            coop_rm is not None
            or (vrm is not None and "COOP" in str(vrm.matching_type or "").upper())
            or session.in_coop_mode
        )
        if is_coop:
            rid = coop_rm.room_id if coop_rm is not None else (vrm.room_id if vrm is not None else 1)
            ip_addr = self.cfg.public_host
            port = int(self.cfg.gamerelay_udp_port)
            log.info("[%s] CMD_GET_GAMERELAY pid=%d -> SC (%s:%d grid=%d)", session.peer, pid, ip_addr, port, rid)
            return {
                "gamerelay": packb(
                    {
                        "gamerelay_index": 1,
                        "ip_addr": ip_addr,
                        "port": port,
                        "sg_identifier": f"coop_{rid}",
                        "grid": int(rid),
                    }
                ),
                "game_sycom": "SC",
            }
        log.info("[%s] CMD_GET_GAMERELAY pid=%d -> P2P", session.peer, pid)
        return {
            "gamerelay": packb(
                {
                    "gamerelay_index": 0,
                    "ip_addr": "",
                    "port": 0,
                    "sg_identifier": "",
                    "grid": 0,
                }
            ),
            "game_sycom": "P2P",
        }

    def _cmd_set_gamerelay_check_res(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified client flow: TaskQuickMatching case 0xF sends CMD_SET_GAMERELAY_CHECK_RES,
        # then waits in case 0x11 for server push CMD_WATCH_GAMERELAY_CHECK_RES (error_code="NOERR").
        pid = int(req.get("pid") or session.current_pid or 0)
        error_code = str(req.get("error_code") or "NOERR")
        game_sycom = str(req.get("game_sycom") or "P2P")
        rm = self.db.get_room_for_player(pid)
        log.info(
            "[%s] CMD_SET_GAMERELAY_CHECK_RES pid=%d sycom=%s error_code=%s room_id=%s",
            session.peer,
            pid,
            game_sycom,
            error_code,
            rm.room_id if rm else None,
        )
        if rm is None:
            self._push_to_pid(pid, "CMD_WATCH_GAMERELAY_CHECK_RES", {"error_code": error_code})
            return {}

        checks = self.db.quickmatch_relay_checks.setdefault(rm.room_id, {})
        checks[pid] = error_code

        if error_code != "NOERR":
            self.db.quickmatch_relay_checks.pop(rm.room_id, None)
            for m_pid in rm.members:
                self._push_to_pid(m_pid, "CMD_WATCH_GAMERELAY_CHECK_RES", {"error_code": error_code})
            return {}

        if len(rm.members) >= 2 and all(m in checks for m in rm.members):
            final_code = "NOERR" if all(checks[m] == "NOERR" for m in rm.members) else next(
                checks[m] for m in rm.members if checks[m] != "NOERR"
            )
            self.db.quickmatch_relay_checks.pop(rm.room_id, None)
            for m_pid in rm.members:
                self._push_to_pid(m_pid, "CMD_WATCH_GAMERELAY_CHECK_RES", {"error_code": final_code})
            log.info(
                "[%s] Pushed CMD_WATCH_GAMERELAY_CHECK_RES room_id=%d members=%s error_code=%s",
                session.peer,
                rm.room_id,
                rm.members,
                final_code,
            )
        return {}

    def _cmd_send_matching_result(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = int(req.get("pid") or session.current_pid or 0)
        log.info(
            "[%s] CMD_SEND_MATCHING_RESULT pid=%d error_code=%r game_sycom=%r",
            session.peer,
            pid,
            req.get("error_code"),
            req.get("game_sycom"),
        )
        return {}
