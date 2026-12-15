"""Online Competition (COMPLG) command handlers for PES 2018 Revived.

All 28 command schemas and enum values were reverse-engineered directly from
PES2018.exe (IDA Pro Hex-Rays):
  - CMD_GET_COMPLG_LIST              : Pack 0x1419FA970, Unpack 0x1419FB040
  - CMD_GET_COMPLG_INFO              : Pack 0x1419F6860, Unpack 0x1419F6E10
  - CMD_GET_COMPLG_MYENTRY_COMPEID   : Unpack 0x14198F370
  - CMD_JOIN_COMPLG_MODE             : Unpack 0x141A30F30
  - CMD_JOIN_COMPLG                  : Pack 0x141A2FB30, Unpack 0x141A300D0
  - CMD_LEAVE_COMPLG                 : Unpack 0x141A36F30
  - CMD_LEAVE_COMPLG_MODE            : Unpack 0x141A37B50
  - CMD_SET_COMPLG_TEAM              : Pack 0x141A4E8B0, Unpack 0x141A4F780
  - CMD_GET_COMPLG_TEAM_DATA         : Unpack 0x141A09EF0
  - CMD_REQWATCH_COMPLG_PLAYERNUM    : Unpack 0x141A3C2A0
  - CMD_REQWATCHL_COMPLG_MATCHLIST   : Unpack 0x141A40FD0
  - CMD_GET_COMPLG_PRE_RESULTS       : Pack 0x141A07240, Unpack 0x141A078B0
  - CMD_GET_COMPLG_PLAYOFF_RESULTS   : Unpack 0x141A02EA0
  - CMD_GET_COMPLG_TOURNAMENT        : Unpack 0x141A0E4C0
  - CMD_GET_COMPLG_MYRESULTS         : Unpack 0x1419B0650
  - CMD_GET_COMPLG_TEAMRANKING       : Unpack 0x141A0BE80
  - CMD_GET_COMPLG_GOALRANKING       : Unpack 0x1419F40A0
  - CMD_GET_COMPLG_ASSISTRANKING     : Unpack 0x1419EFBB0
  - CMD_GET_COMPLG_COMMENDATION_DATA : Unpack 0x1419F1CF0
  - CMD_GET_COMPLG_PLAYOFF_MATCH_NTL : Unpack 0x1419FDB90
  - CMD_GET_COMPLG_PLAYOFF_PLAY_OK   : Unpack 0x141A013E0
  - CMD_ABSTAIN_COMPLG               : Unpack 0x1419E0CC0
  - CMD_WATCH_COMPLG_*               : Unpack 0x141A63E30..0x141A68990
"""

from __future__ import annotations

import logging
import time
from typing import Any

from ..msgpack_codec import packb
from .session import ClientSession

log = logging.getLogger("pes18.handlers")


def _pack_psn_user_id(pid: int) -> bytes:
    return packb({"account_id": int(pid), "online_id": "", "is_valid_cache": "YES"})


def _pack_npid() -> bytes:
    return packb(
        {
            "handler": packb({"data": "", "term": 0, "dummy": []}),
            "opt": [],
            "reserved": [],
        }
    )


def _pack_score_struct(total: int, pk: int = 0) -> bytes:
    return packb(
        {
            "score_1st": int(total),
            "score_2nd": 0,
            "score_ex1st": 0,
            "score_ex2nd": 0,
            "score_pk": int(pk),
        }
    )


def _pack_compe_summary(c: dict[str, Any]) -> dict[str, Any]:
    return {
        "compe_kind": str(c["compe_kind"]),
        "compe_license": str(c["compe_license"]),
        "compe_id": int(c["compe_id"]),
        "entry_start_time": int(c["entry_start_time"]),
        "entry_end_time": int(c["entry_end_time"]),
        "match_start_time": int(c["match_start_time"]),
        "match_end_time": int(c["match_end_time"]),
        "compe_end_time": int(c["compe_end_time"]),
        "compe_name": str(c["compe_name"]),
        "status": str(c["status"]),
        "category": str(c["category"]),
        "entry_limit": [],
        "entry_limit_division": [],
        "entry_limit_rating_min": 0,
        # Verified in PES2018.exe sub_140C45860: Competition Details prints
        # "OFF" (33816652) only when min == 0 and max >= 9999 (0x270F); sending
        # max == 0 makes it print "0 or lower" (33358037).
        "entry_limit_rating_max": 9999,
        "entry_limit_team_level_min": 0,
        "entry_limit_team_level_max": 0,
        "player_capacity": int(c["player_capacity"]),
        "player_num": int(c["player_num"]),
        "guest_count": int(c["guest_count"]),
        "is_coach_mode": str(c["is_coach_mode"]),
        "is_random_selection": str(c["is_random_selection"]),
        "condition": str(c["condition"]),
        "banner_file_name": str(c.get("banner_file_name") or ""),
    }


def _pack_compe_detail(c: dict[str, Any]) -> bytes:
    d = _pack_compe_summary(c)
    raw_gt = c.get("gametime")
    gametime_list = (
        [str(x) for x in raw_gt]
        if isinstance(raw_gt, (list, tuple))
        else [str(raw_gt or "TIME_10")] * 3
    )
    d.update(
        {
            "use_national": str(c["use_national"]),
            "use_club": str(c["use_club"]),
            "useable_team_size": 0,
            "useable_team_id": [],
            "ad_file_name": str(c.get("ad_file_name") or ""),
            "logo_file_name": str(c.get("logo_file_name") or ""),
            "usable_ball_pre_num": 0,
            "usable_ball_pre_list": [],
            "usable_ball_playoff_num": 0,
            "usable_ball_playoff_list": [],
            "usable_ball_final_num": 0,
            "usable_ball_final_list": [],
            "gametime": gametime_list,
            "reward_list": [],
            "is_e_sports": str(c["is_e_sports"]),
            "is_equalization": str(c["is_equalization"]),
        }
    )
    return packb(d)


class CompetitionHandlersMixin:
    """Online Competition (COMPLG) lobby, team registration, standings, and bracket handlers.

    Expects on `self`:
      - From CommandDispatcher: `self.db` (Database), `self._active_sessions`
      - From RoomHandlersMixin:
        - `_push_to_pid(pid, msgid, body)`
      - From PlayerHandlersMixin:
        - `_resolve_session_player(session)`
    """

    def _resolve_complg_pid(self, session: ClientSession) -> int:
        if session.current_pid is None:
            p = self._resolve_session_player(session)  # type: ignore[attr-defined]
            if p is not None:
                session.current_pid = p.pid
        return int(session.current_pid or 0)

    def _resolve_complg_id(self, session: ClientSession, req: dict[str, Any]) -> int:
        raw = int(req.get("compe_id") or 0)
        if raw > 0:
            return raw
        extra_cid = int(session.extra.get("compe_id") or 0)
        if extra_cid > 0:
            return extra_cid
        pid = self._resolve_complg_pid(session)
        return self.db.get_player_competition_id(pid) if pid > 0 else 0

    def _broadcast_complg_playernum(self, compe_id: int) -> None:
        cid = int(compe_id)
        if cid <= 0:
            return
        watchers = list(self.db.comp_watchers.get(cid, ()))
        if not watchers:
            return
        count = self.db.get_competition_player_count(cid)
        for watcher_pid in watchers:
            self._push_to_pid(  # type: ignore[attr-defined]
                watcher_pid,
                "CMD_REQWATCH_COMPLG_PLAYERNUM",
                {"player_num": count},
            )

    def _cleanup_competition_session_player(self, pid: int) -> None:
        """Stop pushing competition watch updates to a disconnected player."""
        for watchers in self.db.comp_watchers.values():
            watchers.discard(int(pid))

    def _cmd_get_complg_list(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe sub_140EBF390: client sends compe_kind="KONAMI_CHAMPIONSHIP"
        # as a placeholder and selects the mode via compe_mode ("NORMAL" | "MYCLUB" | "PESLEAGUE" | ...).
        list_kind = str(req.get("compe_list_kind") or "NOW_PLAY")
        compe_kind = str(req.get("compe_kind") or "KONAMI_CHAMPIONSHIP")
        compe_mode = str(req.get("compe_mode") or "NORMAL")
        comps = self.db.list_competitions(list_kind, compe_mode=compe_mode)
        packed = [packb(_pack_compe_summary(c)) for c in comps]
        log.info(
            "[%s] CMD_GET_COMPLG_LIST list_kind=%s compe_kind=%s compe_mode=%s -> %d competitions",
            session.peer,
            list_kind,
            compe_kind,
            compe_mode,
            len(packed),
        )
        return {
            "compe_list_kind": list_kind,
            "compe_kind": compe_kind,
            "compe_num": len(packed),
            "compe_list": packed,
        }

    def _cmd_get_complg_info(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        compe_id = self._resolve_complg_id(session, req)
        comp = self.db.get_competition(compe_id)
        if comp is None:
            comp = self.db.get_first_competition()
        if comp is None:
            return {"compe_data": b""}
        log.info(
            "[%s] CMD_GET_COMPLG_INFO compe_id=%d (%s, players=%d)",
            session.peer,
            comp["compe_id"],
            comp["compe_name"],
            comp["player_num"],
        )
        return {
            "compe_data": _pack_compe_detail(comp),
        }

    def _cmd_get_complg_myentry_compeid(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_complg_pid(session)
        cid = self.db.get_player_competition_id(pid) if pid > 0 else 0
        if cid > 0:
            session.extra["compe_id"] = cid
        log.info("[%s] CMD_GET_COMPLG_MYENTRY_COMPEID pid=%d -> compe_id=%d", session.peer, pid, cid)
        return {"compe_id": cid}

    def _cmd_join_complg_mode(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        session.in_coop_mode = False
        session.extra["in_complg_mode"] = True
        log.info("[%s] CMD_JOIN_COMPLG_MODE pid=%s", session.peer, session.current_pid)
        return {}

    def _cmd_leave_complg_mode(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_complg_pid(session)
        session.extra.pop("in_complg_mode", None)
        if pid > 0:
            self._cleanup_competition_session_player(pid)
        log.info("[%s] CMD_LEAVE_COMPLG_MODE pid=%d", session.peer, pid)
        return {}

    def _cmd_join_complg(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_complg_pid(session)
        compe_id = int(req.get("compe_id") or 1)
        is_entry = str(req.get("is_entry") or "YES").upper()
        if self.db.get_competition(compe_id) is None:
            fallback = self.db.get_first_competition()
            if fallback is not None:
                compe_id = int(fallback["compe_id"])
        session.extra["compe_id"] = compe_id
        session.in_coop_mode = False

        entry = self.db.get_competition_entry(compe_id, pid) if pid > 0 else None
        if pid > 0 and (is_entry != "NO" or entry is None):
            entry = self.db.join_competition(compe_id, pid)
            self._broadcast_complg_playernum(compe_id)

        has_team = bool(entry and int(entry.get("team_id") or 0) > 0)
        log.info(
            "[%s] CMD_JOIN_COMPLG pid=%d compe_id=%d is_entry=%s -> is_select_team=%s",
            session.peer,
            pid,
            compe_id,
            is_entry,
            "YES" if has_team else "NO",
        )
        return {"is_select_team": "YES" if has_team else "NO"}

    def _cmd_leave_complg(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_complg_pid(session)
        req_cid = int(req.get("compe_id") or 0)
        left_cid = self.db.leave_competition(pid, req_cid or None) if pid > 0 else 0
        session.extra.pop("compe_id", None)
        if left_cid > 0:
            self._broadcast_complg_playernum(left_cid)
        log.info("[%s] CMD_LEAVE_COMPLG pid=%d left_compe_id=%d", session.peer, pid, left_cid)
        return {}

    def _cmd_abstain_complg(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_complg_pid(session)
        left_cid = self.db.leave_competition(pid) if pid > 0 else 0
        session.extra.pop("compe_id", None)
        if left_cid > 0:
            self._broadcast_complg_playernum(left_cid)
        log.info("[%s] CMD_ABSTAIN_COMPLG pid=%d compe_id=%d", session.peer, pid, left_cid)
        return {}

    def _cmd_set_complg_team(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_complg_pid(session)
        compe_id = self._resolve_complg_id(session, req) or 1
        team_id = int(req.get("team_id") or 0)
        team_name = str(req.get("team_name") or "")
        raw_members = req.get("member")
        member_blobs = [bytes(m) for m in raw_members if isinstance(m, (bytes, bytearray))] if isinstance(raw_members, list) else []
        if pid > 0:
            self.db.set_competition_team(pid, compe_id, team_id, team_name, member_blobs)
            session.extra["compe_id"] = compe_id
        log.info(
            "[%s] CMD_SET_COMPLG_TEAM pid=%d compe_id=%d team_id=%d team_name=%r members=%d",
            session.peer,
            pid,
            compe_id,
            team_id,
            team_name,
            len(member_blobs),
        )
        return {}

    def _cmd_get_complg_team_data(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        self_pid = self._resolve_complg_pid(session)
        target_pid = int(req.get("pid") or self_pid or 0)
        compe_id = self._resolve_complg_id(session, req)
        entry = self.db.get_competition_entry(compe_id, target_pid) if (compe_id > 0 and target_pid > 0) else None
        player = self.db.get_player_by_pid(target_pid) if target_pid > 0 else None
        members: list[bytes] = list(entry.get("members") or []) if entry else []
        return {
            "pid": target_pid,
            "team_id": int(entry["team_id"]) if entry else 0,
            "team_name": str(entry["team_name"]) if entry else "",
            "name": player.name if player else f"Player{target_pid}",
            "xuid": 0,
            "xuid_one": "",
            "psn_user_id": _pack_psn_user_id(target_pid),
            "member_num": len(members),
            "member": members,
        }

    def _cmd_reqwatch_complg_playernum(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_complg_pid(session)
        compe_id = self._resolve_complg_id(session, req) or 1
        if pid > 0:
            self.db.comp_watchers.setdefault(compe_id, set()).add(pid)
        count = self.db.get_competition_player_count(compe_id)
        return {"player_num": count}

    def _cmd_reqwatchl_complg_matchlist(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        compe_id = self._resolve_complg_id(session, req)
        matches = self.db.comp_active_matches.get(compe_id, {})
        list_data = [packb(m) for m in matches.values()]
        return {
            "list_type": "ADD",
            "list_num": len(list_data),
            "list_key_name": "match_id",
            "list_data": list_data,
        }

    def _cmd_get_complg_pre_results(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        compe_id = self._resolve_complg_id(session, req) or 1
        comp = self.db.get_competition(compe_id)
        compe_name = str(comp["compe_name"]) if comp else f"Competition {compe_id}"
        start_rank = int(req.get("start_rank") or 1)
        get_count = int(req.get("get_count") or 50)
        get_pid = int(req.get("get_pid") or 0)
        total, eff_start, rows = self.db.get_competition_pre_results(
            compe_id,
            start_rank=start_rank,
            get_count=get_count,
            get_pid=get_pid,
        )
        rank_list: list[bytes] = []
        for r in rows:
            p_id = int(r["pid"])
            rank_list.append(
                packb(
                    {
                        "rank": int(r["rank"]),
                        "rank_by_team": int(r["rank_by_team"]),
                        "team_id": int(r["team_id"] or 0),
                        "team_name": str(r["team_name"] or ""),
                        "pid": p_id,
                        "npid": _pack_npid(),
                        "xuid": 0,
                        "xuid_one": "",
                        "psn_user_id": _pack_psn_user_id(p_id),
                        "name": str(r["player_name"] or f"Player{p_id}"),
                        "win_count": int(r["win_count"]),
                        "lose_count": int(r["lose_count"]),
                        "draw_count": int(r["draw_count"]),
                        "point": int(r["point"]),
                        "ml_point": 0,
                        "score": int(r["score"]),
                        "loss": int(r["loss"]),
                        "scorediff": int(r["scorediff"]),
                        "update_date": int(r["updated_at"] or r["joined_at"]),
                        "rating": int(r["player_rating"] or 400),
                        "continuous_win": int(r["continuous_win"]),
                        "is_qualifier": str(r["is_qualifier"]),
                    }
                )
            )
        return {
            "compe_name": compe_name,
            "date": int(time.time()),
            "rank_count": total,
            "start_rank": eff_start,
            "rank_num": len(rank_list),
            "rank_list": rank_list,
        }

    def _cmd_get_complg_myresults(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_complg_pid(session)
        compe_id = self._resolve_complg_id(session, req) or 1
        my_rank, entry, matches = self.db.get_competition_my_results(compe_id, pid)
        packed_matches: list[bytes] = []
        for m in matches:
            h_pid = int(m["home_pid"])
            a_pid = int(m["away_pid"])
            home_blob = packb(
                {
                    "name": str(m["home_name"] or f"Player{h_pid}"),
                    "pid": h_pid,
                    "npid": _pack_npid(),
                    "xuid": 0,
                    "xuid_one": "",
                    "psn_user_id": _pack_psn_user_id(h_pid),
                    "rating": int(m["home_rating"] or 400),
                    "is_guest_player": "NO",
                    "team_id": int(m["home_team_id"] or 0),
                    "team_name": str(m["home_team_name"] or ""),
                    "score": _pack_score_struct(int(m["home_score"]), int(m["home_pk"])),
                }
            )
            away_blob = packb(
                {
                    "name": str(m["away_name"] or f"Player{a_pid}"),
                    "pid": a_pid,
                    "npid": _pack_npid(),
                    "xuid": 0,
                    "xuid_one": "",
                    "psn_user_id": _pack_psn_user_id(a_pid),
                    "rating": int(m["away_rating"] or 400),
                    "is_guest_player": "NO",
                    "team_id": int(m["away_team_id"] or 0),
                    "team_name": str(m["away_team_name"] or ""),
                    "score": _pack_score_struct(int(m["away_score"]), int(m["away_pk"])),
                }
            )
            packed_matches.append(
                packb(
                    {
                        "home": home_blob,
                        "away": away_blob,
                        "date": int(m["played_at"]),
                        "gameend_reason": str(m["gameend_reason"] or "NORMAL_END"),
                    }
                )
            )
        return {
            "my_rank": my_rank,
            "team_id": int(entry["team_id"]) if entry else 0,
            "team_name": str(entry["team_name"]) if entry else "",
            "match_result_num": len(packed_matches),
            "match_result_list": packed_matches,
        }

    def _cmd_get_complg_teamranking(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        compe_id = self._resolve_complg_id(session, req) or 1
        rows = self.db.get_competition_team_ranking(compe_id)
        packed = [packb({"team_id": r["team_id"], "user_num": r["user_num"]}) for r in rows]
        return {
            "rank_list_num": len(packed),
            "rank_list": packed,
        }

    def _cmd_get_complg_goalranking(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        compe_id = self._resolve_complg_id(session, req) or 1
        start_rank = int(req.get("start_rank") or 1)
        get_count = int(req.get("get_count") or 50)
        total, eff_start, rows = self.db.get_competition_goal_ranking(
            compe_id, start_rank=start_rank, get_count=get_count
        )
        rank_list = [
            packb(
                {
                    "rank": int(r["rank"]),
                    "team_id": int(r["team_id"] or 0),
                    "team_name": str(r["team_name"] or ""),
                    "pid": int(r["pid"]),
                    "npid": _pack_npid(),
                    "xuid": 0,
                    "xuid_one": "",
                    "psn_user_id": _pack_psn_user_id(int(r["pid"])),
                    "name": str(r["player_name"] or f"Player{r['pid']}"),
                    "score": int(r["score"]),
                }
            )
            for r in rows
        ]
        return {
            "date": int(time.time()),
            "rank_count": total,
            "start_rank": eff_start,
            "rank_num": len(rank_list),
            "rank_list": rank_list,
        }

    def _cmd_get_complg_assistranking(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        compe_id = self._resolve_complg_id(session, req) or 1
        start_rank = int(req.get("start_rank") or 1)
        get_count = int(req.get("get_count") or 50)
        total, eff_start, rows = self.db.get_competition_goal_ranking(
            compe_id, start_rank=start_rank, get_count=get_count
        )
        rank_list = [
            packb(
                {
                    "rank": int(r["rank"]),
                    "team_id": int(r["team_id"] or 0),
                    "team_name": str(r["team_name"] or ""),
                    "pid": int(r["pid"]),
                    "npid": _pack_npid(),
                    "xuid": 0,
                    "xuid_one": "",
                    "psn_user_id": _pack_psn_user_id(int(r["pid"])),
                    "name": str(r["player_name"] or f"Player{r['pid']}"),
                    "assist": 0,
                }
            )
            for r in rows
        ]
        return {
            "date": int(time.time()),
            "rank_count": total,
            "start_rank": eff_start,
            "rank_num": len(rank_list),
            "rank_list": rank_list,
        }

    def _cmd_get_complg_tournament(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        compe_id = self._resolve_complg_id(session, req) or 1
        _, _, rows = self.db.get_competition_pre_results(compe_id, start_rank=1, get_count=16)
        player_list = [
            packb(
                {
                    "name": str(r["player_name"] or f"Player{r['pid']}"),
                    "pid": int(r["pid"]),
                    "npid": _pack_npid(),
                    "xuid": 0,
                    "xuid_one": "",
                    "psn_user_id": _pack_psn_user_id(int(r["pid"])),
                    "rating": int(r["player_rating"] or 400),
                    "team_id": int(r["team_id"] or 0),
                    "team_name": str(r["team_name"] or ""),
                    "last_result": "NON",
                    "nickname_id": 0,
                }
            )
            for r in rows
        ]
        return {
            "match_count": "MATCH_1",
            "player_list_num": len(player_list),
            "player_list": player_list,
            "game_result_1": [],
            "game_result_2": [],
            "game_result_3": [],
            "game_result_4": [],
        }

    def _cmd_get_complg_playoff_results(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        compe_id = self._resolve_complg_id(session, req) or 1
        comp = self.db.get_competition(compe_id)
        t = self._cmd_get_complg_tournament(session, req)
        return {
            "compe_name": str(comp["compe_name"]) if comp else f"Competition {compe_id}",
            "banner_file_name": "",
            "entry_count": self.db.get_competition_player_count(compe_id),
            "player_list_num": t["player_list_num"],
            "player_list": t["player_list"],
            "game_result_1": [],
            "game_result_2": [],
            "game_result_3": [],
            "game_result_4": [],
        }

    def _cmd_get_complg_commendation_data(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        compe_id = self._resolve_complg_id(session, req) or 1
        comp = self.db.get_competition(compe_id)
        _, _, rows = self.db.get_competition_pre_results(compe_id, start_rank=1, get_count=1)
        top = rows[0] if rows else None
        top_pid = int(top["pid"]) if top else 0
        return {
            "compe_name": str(comp["compe_name"]) if comp else f"Competition {compe_id}",
            "name": str(top["player_name"]) if top else "",
            "pid": top_pid,
            "npid": _pack_npid(),
            "xuid": 0,
            "xuid_one": "",
            "psn_user_id": _pack_psn_user_id(top_pid),
            "team_id": int(top["team_id"]) if top else 0,
            "team_name": str(top["team_name"]) if top else "",
        }

    def _cmd_get_complg_playoff_match_ntl(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        return {
            "match_count": "MATCH_1",
            "match_table_num": 0,
            "match_table": [],
        }
