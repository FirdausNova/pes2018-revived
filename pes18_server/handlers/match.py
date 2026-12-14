"""Match start/leave, P2P signaling/NTL endpoints, player parameters, and telemetry handlers."""

from __future__ import annotations

import logging
from typing import Any

from ..msgpack_codec import packb, unpackb
from .session import ClientSession

log = logging.getLogger("pes18.handlers")


class MatchHandlersMixin:
    """Match lifecycle, P2P notice relays, NTL endpoints, and post-match handlers.

    Expects on `self`:
      - From CommandDispatcher: `self.db` (Database)
      - From RoomHandlersMixin:
        - `_push_to_pid(pid, msgid, body)`
        - `_pack_room_entry(rm, room_number)`
        - `_pack_room_player_entry(rm, pos, m_pid)`
        - `_broadcast_roomlist_update(lobby_id, list_type, items)`
        - `_broadcast_roomplayerlist_update(rm, list_type, items, exclude_peer=...)`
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
            return {}
        rm.left_game.add(pid)
        if rm.state != "WAITING" and rm.left_game >= set(rm.members):
            rm.state = "WAITING"
            rm.entries.clear()
            rm.reset_match_state()
            rm.game_no += 1
            for m in rm.members:
                self._push_to_pid(m, "CMD_WATCH_ENTRY_GAME", {"entry_count": 0, "entrygame": []})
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
        match_id = str((100000 + rm.room_id * 100 + rm.game_no) if rm is not None else 100001)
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

    def _build_verdict(self, rm: Any) -> dict[str, Any]:
        # Verified push schema in PES2018.exe sub_141A6B050 (CMD_WATCH_GAMEADDPOINT)
        home_goals = sum(1 for _, s in rm.goals if s == "HOME")
        away_goals = sum(1 for _, s in rm.goals if s == "AWAY")
        pk_home = sum(1 for _, s in rm.pk_goals if s == "HOME")
        pk_away = sum(1 for _, s in rm.pk_goals if s == "AWAY")
        if home_goals == away_goals and rm.pk_goals:
            winner_side = "WINNER_HOME" if pk_home > pk_away else ("WINNER_AWAY" if pk_away > pk_home else "WINNER_NONE")
        else:
            winner_side = (
                "WINNER_HOME" if home_goals > away_goals else ("WINNER_AWAY" if away_goals > home_goals else "WINNER_NONE")
            )
        home_pid = rm.owner_pid
        away_pid = next((m for m in rm.members if m != rm.owner_pid), 0)
        elo_stats: dict[int, dict[str, Any]] = {}
        if home_pid and away_pid:
            match_id = str(100000 + rm.room_id * 100 + rm.game_no)
            elo_stats = self.db.record_match_result(
                match_id=match_id,
                room_id=rm.room_id,
                home_pid=home_pid,
                away_pid=away_pid,
                home_team_id=int(rm.teams.get(home_pid, 0)),
                away_team_id=int(rm.teams.get(away_pid, 0)),
                home_score=home_goals,
                away_score=away_goals,
                home_pk=pk_home,
                away_pk=pk_away,
                winner_side=winner_side,
                gameend_reason="NORMAL_END",
                match_category="FREE_MATCH_1VS1",
            )
        player_list: list[bytes] = []
        for m_pid in rm.members:
            st = elo_stats.get(m_pid)
            if st is not None:
                name = str(st["name"])
                old_rating = int(st["old_rating"])
                new_rating = int(st["new_rating"])
                cont_win = int(st["cont_win_num"])
            else:
                p = self.db.get_player_by_pid(m_pid)
                name = p.name if p else f"Player{m_pid}"
                old_rating = int(p.rating) if p else 400
                new_rating = old_rating
                cont_win = int(p.cont_win_num) if p else 0
            side = "HOME" if m_pid == rm.owner_pid else "AWAY"
            pes_pname = packb(
                {
                    "name": name,
                    "xuid_one": "",
                    "psn_user_id": packb({"account_id": m_pid, "online_id": "", "is_valid_cache": "YES"}),
                }
            )
            player_list.append(
                packb(
                    {
                        "pid": m_pid,
                        "pes_pname": pes_pname,
                        "rating_type": "RANKMATCH",
                        "rating": new_rating,
                        "oldrating": old_rating,
                        "rating_boost_type": "NONE",
                        "rating_boost_rate": 0,
                        "rating_compe": 0,
                        "team_id": int(rm.teams.get(m_pid, 0)),
                        "side": side,
                        "contWin_num": cont_win,
                    }
                )
            )
        return {
            "player_count": len(player_list),
            "player_list": player_list,
            "winner_side": winner_side,
            "gameend_reason": "NORMAL_END",
        }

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
            if (
                phase == "END"
                and not rm.verdict_pushed
                and len(rm.members) >= 2
                and all(rm.phases.get(m) == "END" for m in rm.members)
            ):
                verdict = self._build_verdict(rm)
                rm.verdict_body = verdict
                rm.verdict_pushed = True
                for m in rm.members:
                    self._push_to_pid(m, "CMD_WATCH_GAMEADDPOINT", verdict)
                log.info(
                    "[%s] Pushed CMD_WATCH_GAMEADDPOINT room_id=%d members=%s winner=%s",
                    session.peer,
                    rm.room_id,
                    rm.members,
                    verdict["winner_side"],
                )
        return {}

    def _cmd_add_score(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = session.current_pid or 0
        side = str(req.get("goal_side") or "").upper()
        gtimer = int(req.get("gtimer") or 0)
        rm = self.db.get_room_for_player(pid) if pid else None
        score_str = ""
        if rm is not None and side in ("HOME", "AWAY"):
            is_pk = rm.shootout_gtimer is not None and gtimer >= rm.shootout_gtimer
            bucket = rm.pk_goals if is_pk else rm.goals
            bucket.add((gtimer, side))
            h = sum(1 for _, s in rm.goals if s == "HOME")
            a = sum(1 for _, s in rm.goals if s == "AWAY")
            score_str = f" score={h}-{a}" + (f" pk={len(rm.pk_goals)}" if rm.pk_goals else "")
        log.info(
            "[%s] CMD_ADD_SCORE pid=%s side=%r scorer_pid=%r gtimer=%d%s",
            session.peer,
            pid,
            side,
            req.get("goal_player_pid"),
            gtimer,
            score_str,
        )
        return {}

    def _cmd_add_foul(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        log.info(
            "[%s] CMD_ADD_FOUL pid=%s card_side=%r card_kind=%r injury_side=%r gtimer=%r",
            session.peer,
            session.current_pid,
            req.get("card_side"),
            req.get("card_kind"),
            req.get("injury_side"),
            req.get("gtimer"),
        )
        return {}

    def _cmd_req_gameaddpoint(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = session.current_pid or 0
        rm = self.db.get_room_for_player(pid) if pid else None
        if rm is not None and rm.verdict_body is not None:
            self._push_to_pid(pid, "CMD_WATCH_GAMEADDPOINT", rm.verdict_body)
            log.info("[%s] CMD_REQ_GAMEADDPOINT pid=%d -> re-pushed verdict", session.peer, pid)
        else:
            log.info("[%s] CMD_REQ_GAMEADDPOINT pid=%d (no finished-match verdict)", session.peer, pid)
        return {}

    def _cmd_set_gameteam(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = session.current_pid or 0
        home_tid = req.get("home_team_id")
        away_tid = req.get("away_team_id")
        rm = self.db.get_room_for_player(pid) if pid else None
        if rm is not None:
            try:
                if home_tid is not None:
                    rm.teams[rm.owner_pid] = int(home_tid)
                if away_tid is not None:
                    for m in rm.members:
                        if m != rm.owner_pid:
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

    def _cmd_get_gameresults(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified response schema in PES2018.exe sub_14197E810 (flat player fields, not nested pname)
        target_pid = int(req.get("pid") or session.current_pid or 0)
        res_type = str(req.get("game_res_type") or "ALL")
        if target_pid <= 0:
            return {"rlist_num": 0, "rlist": []}
        records = self.db.get_match_history(target_pid, game_res_type=res_type, limit=30)
        rlist: list[bytes] = []
        for m in records:
            has_pk = m.home_score == m.away_score and (m.home_pk > 0 or m.away_pk > 0)
            players = [
                packb(
                    {
                        "pid": pid,
                        "xuid": 0,
                        "xuid_one": "",
                        "psn_user_id": packb(
                            {"account_id": pid, "online_id": "", "is_valid_cache": "YES"}
                        ),
                        "name": pname,
                        "side": side,
                        "is_com": "NO",
                        "cpu_level": "NORMAL",
                        "is_beginner": "NO",
                        "is_follow": "NO",
                        "is_guest": "NO",
                    }
                )
                for pid, pname, side in (
                    (m.home_pid, m.home_name, "HOME"),
                    (m.away_pid, m.away_name, "AWAY"),
                )
            ]
            scores = [
                packb(
                    {
                        "score_1st": m.home_score,
                        "score_2nd": 0,
                        "score_ex1st": 0,
                        "score_ex2nd": 0,
                        "score_pk": m.home_pk if has_pk else 0,
                    }
                ),
                packb(
                    {
                        "score_1st": m.away_score,
                        "score_2nd": 0,
                        "score_ex1st": 0,
                        "score_ex2nd": 0,
                        "score_pk": m.away_pk if has_pk else 0,
                    }
                ),
            ]
            rlist.append(
                packb(
                    {
                        "date": m.played_at,
                        "ex_type": "",
                        "pk_flag": "YES" if has_pk else "NO",
                        "no_match": "NO",
                        "player": players,
                        "team": [m.home_team_id, m.away_team_id],
                        "score": scores,
                        "match_category": m.match_category,
                        "gameend_reason": m.gameend_reason,
                    }
                )
            )
        return {
            "rlist_num": len(rlist),
            "rlist": rlist,
        }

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
