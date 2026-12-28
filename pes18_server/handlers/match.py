"""Match start/leave, P2P signaling/NTL endpoints, player parameters, and phase handlers."""

from __future__ import annotations

import logging
from typing import Any

from ..msgpack_codec import packb, unpackb
from .session import ClientSession

log = logging.getLogger("pes18.handlers")


class MatchHandlersMixin:
    """Match lifecycle, P2P notice relays, NTL endpoints, team selection, and phase transitions.

    Expects on `self`:
      - From CommandDispatcher: `self.db` (Database)
      - From RoomHandlersMixin:
        - `_push_to_pid(pid, msgid, body)`
        - `_pack_room_entry(rm, room_number)`
        - `_pack_room_player_entry(rm, pos, m_pid)`
        - `_broadcast_roomlist_update(lobby_id, list_type, items)`
        - `_broadcast_roomplayerlist_update(rm, list_type, items, exclude_peer=...)`
      - From ResultsHandlersMixin:
        - `_build_verdict(rm)`
    """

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
            side = str(req.get("side") or "").upper()
            if side in ("HOME", "AWAY"):
                rm.member_sides[pid] = side
        else:
            rm.entries.pop(pid, None)
            rm.member_sides.pop(pid, None)
        eg = [packb({"pid": p, "entryNum": e_no, "gameNum": rm.game_no}) for p, e_no in rm.entries.items()][:22]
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
        if rm is None:
            coop_rm = self.db.get_coop_room_for_player(pid)
            if coop_rm is not None:
                self.db.quickmatch_relay_checks.pop(-coop_rm.room_id, None)
            return {}
        if rm.is_quick_match:
            log.info("[%s] CMD_SET_GAMEMEMBER quickmatch room_id=%d members=%s", session.peer, rm.room_id, rm.members)
            return {}
        if rm.owner_pid != pid or rm.state != "WAITING":
            return {}
        min_members = 1 if rm.vs_com == "PL_VS_COM" else 2
        if len(rm.members) < min_members or len(rm.entries) == 0:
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
        self.db.quickmatch_relay_checks.pop(rm.room_id, None)
        rm.state = "SETENV"
        rm.reset_match_state()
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
            coop_rm = self.db.get_coop_room_for_player(pid)
            if coop_rm is not None:
                self.db.quickmatch_relay_checks.pop(-coop_rm.room_id, None)
            return {}
        if rm.is_quick_match:
            self.db.leave_room(pid)
            if self.db.get_room_by_id(rm.room_id) is None:
                self.db.quickmatch_relay_checks.pop(rm.room_id, None)
            log.info("[%s] CMD_LEAVE_GAME quickmatch room_id=%d pid=%d", session.peer, rm.room_id, pid)
            return {}
        rm.left_game.add(pid)
        participants = rm.active_participants()
        if rm.state != "WAITING" and rm.left_game >= set(participants):
            rm.state = "WAITING"
            rm.entries.clear()
            rm.member_sides.clear()
            rm.side_leaders.clear()
            rm.reset_match_state()
            rm.game_no += 1
            for m in rm.members:
                self._push_to_pid(m, "CMD_WATCH_ENTRY_GAME", {"entry_count": 0, "entrygame": []})
                if not rm.is_multi_lobby:
                    # Verified in PES2018.exe (OnlineModeTaskLobbyRoomMain @ 0x140e1e440):
                    # Friendly rooms only call OnlineModeMultiPlay::Reset() (0x140dd9cb0) when
                    # CMD_WATCH_ROOMSTATE transitions from RESULTWAIT (6) -> WAITING (1).
                    # Skipping RESULTWAIT leaks Match 1 player slots into Match 2 (double cursor).
                    self._push_to_pid(
                        m,
                        "CMD_WATCH_ROOMSTATE",
                        {"event": "StateChanged", "state": "RESULTWAIT", "owner_pid": rm.owner_pid, "password": ""},
                    )
                self._push_to_pid(
                    m,
                    "CMD_WATCH_ROOMSTATE",
                    {"event": "StateChanged", "state": "WAITING", "owner_pid": rm.owner_pid, "password": ""},
                )
            all_players = [self._pack_room_player_entry(rm, i, m) for i, m in enumerate(rm.members)]
            self._broadcast_roomplayerlist_update(rm, "UPDATE", all_players)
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
        if rm is not None:
            match_id = str(100000 + rm.room_id * 100 + rm.game_no)
        else:
            coop_rm = self.db.get_coop_room_for_player(pid)
            match_id = str((200000 + coop_rm.room_id * 100 + coop_rm.game_no) if coop_rm is not None else 100001)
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
        pid = session.current_pid or 0
        phase = str(req.get("phase") or "")
        gtimer = req.get("gtimer")
        log.info("[%s] CMD_CHANGE_GAMEPHASE pid=%s phase=%r gtimer=%r", session.peer, pid, phase, gtimer)
        rm = self.db.get_room_for_player(pid) if pid else None
        if rm is not None:
            rm.phases[pid] = phase
            if phase == "PK" and rm.shootout_gtimer is None:
                rm.shootout_gtimer = int(gtimer) if isinstance(gtimer, int) else 0
            participants = rm.active_participants()
            min_p = 1 if rm.vs_com == "PL_VS_COM" else 2
            if (
                phase == "END"
                and not rm.verdict_pushed
                and len(participants) >= min_p
                and all(rm.phases.get(m) == "END" for m in participants)
            ):
                mtype = str(getattr(rm, "matching_type", "") or "")
                is_coop_vscom = mtype in ("ONLINE_VSCOM_COOP", "COOP_CASUAL")
                verdict = (
                    self._build_coop_vscom_verdict(rm, is_coop_room=False)
                    if is_coop_vscom
                    else self._build_verdict(rm)
                )
                rm.verdict_body = verdict
                rm.verdict_pushed = True
                for m in participants:
                    self._push_to_pid(m, "CMD_WATCH_GAMEADDPOINT", verdict)
                log.info(
                    "[%s] Pushed CMD_WATCH_GAMEADDPOINT room_id=%d members=%s winner=%s",
                    session.peer,
                    rm.room_id,
                    rm.members,
                    verdict["winner_side"],
                )
            return {}
        coop_rm = self.db.get_coop_room_for_player(pid) if pid else None
        if coop_rm is not None:
            coop_rm.phases[pid] = phase
            if phase == "PK" and coop_rm.shootout_gtimer is None:
                coop_rm.shootout_gtimer = int(gtimer) if isinstance(gtimer, int) else 0
            if (
                phase == "END"
                and not coop_rm.verdict_pushed
                and coop_rm.members
                and all(coop_rm.phases.get(m) == "END" for m in coop_rm.members)
            ):
                verdict = self._build_coop_vscom_verdict(coop_rm, is_coop_room=True)
                coop_rm.verdict_body = verdict
                coop_rm.verdict_pushed = True
                for m in coop_rm.members:
                    self._push_to_pid(m, "CMD_WATCH_GAMEADDPOINT", verdict)
                log.info(
                    "[%s] Pushed CO-OP CMD_WATCH_GAMEADDPOINT coop_room_id=%d members=%s winner=%s",
                    session.peer,
                    coop_rm.room_id,
                    coop_rm.members,
                    verdict["winner_side"],
                )
        return {}

    def _cmd_set_gameteam(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = session.current_pid or 0
        home_tid = req.get("home_team_id")
        away_tid = req.get("away_team_id")
        rm = self.db.get_room_for_player(pid) if pid else None
        if rm is not None:
            try:
                for m in rm.members:
                    side = rm.side_for_player(m)
                    if side == "HOME" and home_tid is not None:
                        rm.teams[m] = int(home_tid)
                    elif side == "AWAY" and away_tid is not None:
                        rm.teams[m] = int(away_tid)
            except (TypeError, ValueError):
                pass
        log.info(
            "[%s] CMD_SET_GAMETEAM pid=%s home_team_id=%r away_team_id=%r",
            session.peer,
            pid,
            home_tid,
            away_tid,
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
