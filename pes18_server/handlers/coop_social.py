"""Online Co-op main menu, profile, follow/reject social lists, and post-match progression handlers.

Verified PES 2018 protocol schemas (PES2018.exe):
  - CMD_GET_COOP_MAINMENU_INFO : Unpack sub_141AB8CB0
  - CMD_GET_COOP_PROFILE       : Unpack sub_14194F0B0
  - CMD_FOLLOW_USER / GET / LOCK: VA 0x1425B0D78 / 0x1425B11F0 / 0x1425B1608
  - CMD_SET_COOP_REJECT        : VA 0x1425B1990
  - CMD_GET_COOP_LEVEL_RESULT  : Unpack sub_1418CA120
"""

from __future__ import annotations

from typing import Any

from ..msgpack_codec import packb
from .session import ClientSession


class CoopSocialHandlersMixin:
    """Online Co-op menu/profile, follow/reject lists, and post-match XP handlers.

    Inherited by CoopClansHandlersMixin; expects on `self`:
      - From CommandDispatcher: `self.db` (Database)
      - From CoopRoomsHandlersMixin:
        - `_resolve_coop_pid(session, req)`
        - `_pack_coop_user_info(pid)`
        - `_pack_coop_profile_data(pid)`
    """

    def _coop_social_routes(self) -> dict[str, Any]:
        return {
            "CMD_FOLLOW_USER": self._cmd_follow_user,
            "CMD_GET_FOLLOW_LIST": self._cmd_get_follow_list,
            "CMD_LOCK_FOLLOW_USER": self._cmd_lock_follow_user,
        }

    def _cmd_get_coop_mainmenu_info(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        has_clan = self.db.get_clan_by_owner(pid) is not None if pid > 0 else False
        reqs = self.db.get_clan_requests_for_pid(pid) if pid > 0 else []
        pends = self.db.get_clan_pending_for_pid(pid) if pid > 0 else []
        return {
            "is_coop_banned": "NO",
            "is_season_end": "NO",
            "division": "D12",
            "pre_season_rank": 0,
            "pre_season_rank_all_clan_num": 0,
            "division_change_type": "NONE",
            "is_exist_owner_clan": "YES" if has_clan else "NO",
            "is_exist_new_request": "YES" if any(r.get("is_new") == "YES" for r in reqs) else "NO",
            "is_exist_new_pending": "YES" if any(p.get("is_new") == "YES" for p in pends) else "NO",
        }

    def _cmd_get_coop_profile(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        return {
            "user_info": self._pack_coop_user_info(pid),
            "coop_profile_data": self._pack_coop_profile_data(pid),
        }

    def _cmd_get_coop_reject_list(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        rpids = self.db.get_coop_reject_pids(pid) if pid > 0 else []
        items = [self._pack_coop_user_info(rpid) for rpid in rpids]
        return {"reject_list": items, "reject_list_num": len(items)}

    def _cmd_set_coop_reject(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        add_pids = [int(x) for x in (req.get("set_reject_pid_list") or []) if int(x) > 0]
        rem_pids = [int(x) for x in (req.get("unset_reject_pid_list") or []) if int(x) > 0]
        rpids = self.db.update_coop_rejects(pid, add_pids, rem_pids) if pid > 0 else []
        items = [self._pack_coop_user_info(rpid) for rpid in rpids]
        return {"reject_list": items, "reject_list_num": len(items)}

    def _cmd_follow_user(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        if pid > 0:
            fpids = [int(x) for x in (req.get("follow_pid_list") or []) if int(x) > 0]
            upids = [int(x) for x in (req.get("unfollow_pid_list") or []) if int(x) > 0]
            self.db.follow_users(pid, fpids, upids)
        return {}

    def _cmd_lock_follow_user(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        tpid = int(req.get("target_pid") or 0)
        if pid > 0 and tpid > 0:
            self.db.lock_follow_user(pid, tpid, str(req.get("is_lock") or "NO"))
        return {}

    def _cmd_get_follow_list(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified schema in PES2018.exe 0x1425B10F8..0x1425B11C0
        pid = self._resolve_coop_pid(session, req)
        rows = self.db.get_follow_list(pid) if pid > 0 else []
        owned = self.db.get_clan_by_owner(pid) if pid > 0 else None
        owned_members = set(owned["member_pids"]) if owned else set()
        items: list[bytes] = []
        for r in rows:
            tpid = int(r["target_pid"])
            prof = self.db.get_or_create_coop_profile(tpid)
            items.append(
                packb(
                    {
                        "user_id": self._pack_coop_user_info(tpid),
                        "is_locked": str(r.get("is_locked") or "NO"),
                        "is_coop_beginner": str(prof.get("is_coop_beginner") or "NO"),
                        "is_clan_member": "YES" if tpid in owned_members else "NO",
                    }
                )
            )
        return {"follow_list": items, "follow_list_num": len(items)}

    def _cmd_get_coop_match_data(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        prof = self.db.get_or_create_coop_profile(pid) if pid > 0 else {}
        return {
            "match_data_size": int(prof.get("match_data_size") or 0),
            "match_data": str(prof.get("match_data") or ""),
        }

    def _cmd_set_coop_match_data(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        if pid > 0:
            self.db.update_coop_match_data(
                pid,
                str(req.get("match_data") or ""),
                int(req.get("match_data_size") or 0),
            )
        return {}

    def _cmd_get_coop_level_result(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified schema in PES2018.exe sub_1418CA120 & status enum 0x14254B9B0 ("FINISHED")
        pid = self._resolve_coop_pid(session, req)
        match_id = str(req.get("match_id") or "")
        rm = self.db.get_coop_room_for_player(pid)
        vrm = self.db.get_room_for_player(pid)
        members = list(rm.members) if rm is not None else (list(vrm.members) if vrm is not None else ([pid] if pid > 0 else []))
        is_vscom = bool((rm is not None and rm.is_com_match == "YES") or (vrm is not None and "VSCOM" in str(vrm.matching_type)))
        settled = self.db.settle_coop_level_result(match_id, members, vscom=is_vscom, points=250)
        followed = self.db.get_followed_pids(pid) if pid > 0 else set()
        owner_pid = rm.owner_pid if rm is not None else (vrm.owner_pid if vrm is not None else pid)
        results: list[bytes] = []
        for entry in settled:
            m_pid = int(entry["pid"])
            prof = self.db.get_or_create_coop_profile(m_pid)
            results.append(
                packb(
                    {
                        "status": "FINISHED",
                        "user_id": self._pack_coop_user_info(m_pid),
                        "is_clan_owner": "YES" if m_pid == owner_pid else "NO",
                        "is_coop_beginner": str(prof.get("is_coop_beginner") or "NO"),
                        "is_follow": "YES" if m_pid in followed else "NO",
                        "evalution": 1000,
                        "reference": 1000,
                        "point": int(entry["point"]),
                        "before_point": int(entry["before_point"]),
                        "after_point": int(entry["after_point"]),
                        "before_level": int(entry["before_level"]),
                        "after_level": int(entry["after_level"]),
                    }
                )
            )
        return {"coop_level_user_list": results}

    def _build_coop_vscom_verdict(self, rm: Any, *, is_coop_room: bool) -> dict[str, Any]:
        """Build CMD_WATCH_GAMEADDPOINT for Co-op VS COM (all humans on HOME) and update Clan stats."""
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
        match_id = str((200000 if is_coop_room else 100000) + int(rm.room_id) * 100 + int(getattr(rm, "game_no", 0)))
        is_myclub = bool(getattr(rm, "is_myclub_mode", False) or str(getattr(rm, "kind", "")).upper() == "MYCLUB_COOP")
        if is_coop_room and rm.owner_pid > 0:
            self.db.record_clan_match_result(
                match_id,
                int(rm.owner_pid),
                goals_for=home_goals,
                goals_against=away_goals,
                is_myclub=is_myclub,
                pk_for=pk_home,
                pk_against=pk_away,
            )
        player_list: list[bytes] = []
        team_id = int(getattr(rm, "user_team_id", 0) or (getattr(rm, "teams", {}).get(rm.owner_pid, 0)))
        for m_pid in rm.members:
            p = self.db.get_player_by_pid(m_pid)
            rating = int(p.rating) if p else 400
            pes_pname = packb(
                {
                    "name": p.name if p else f"Player{m_pid}",
                    "npid": packb({"handler": packb({"data": "", "term": 0, "dummy": []}), "opt": [], "reserved": []}),
                    "xuid": 0,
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
                        "rating": rating,
                        "oldrating": rating,
                        "rating_boost_type": "NONE",
                        "rating_boost_rate": 0,
                        "rating_compe": 0,
                        "team_id": team_id,
                        "side": "HOME",
                        "contWin_num": 0,
                    }
                )
            )
        return {
            "player_count": len(player_list),
            "player_list": player_list,
            "winner_side": winner_side,
            "gameend_reason": "NORMAL_END",
        }

    def _cmd_get_coop_assist_beginner_bonus(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        return {"is_bonus": "NO", "gain_gp": 0}
