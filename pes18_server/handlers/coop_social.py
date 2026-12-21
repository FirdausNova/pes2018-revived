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
        # Verified schema in PES2018.exe sub_1418CA120
        pid = self._resolve_coop_pid(session, req)
        rm = self.db.get_coop_room_for_player(pid)
        members = list(rm.members) if rm is not None else ([pid] if pid > 0 else [])
        followed = self.db.get_followed_pids(pid) if pid > 0 else set()
        results: list[bytes] = []
        for m_pid in members:
            before_pts, after_pts, before_lvl, after_lvl = self.db.add_coop_level_points(m_pid, 250)
            prof = self.db.get_or_create_coop_profile(m_pid)
            results.append(
                packb(
                    {
                        "status": "NORMAL",
                        "user_id": self._pack_coop_user_info(m_pid),
                        "is_clan_owner": "YES" if (rm and m_pid == rm.owner_pid) else "NO",
                        "is_coop_beginner": str(prof.get("is_coop_beginner") or "NO"),
                        "is_follow": "YES" if m_pid in followed else "NO",
                        "evalution": 1000,
                        "reference": 1000,
                        "point": 250,
                        "before_point": before_pts,
                        "after_point": after_pts,
                        "before_level": before_lvl,
                        "after_level": after_lvl,
                    }
                )
            )
        return {"coop_level_user_list": results}

    def _cmd_get_coop_assist_beginner_bonus(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        return {"is_bonus": "NO", "gain_gp": 0}
