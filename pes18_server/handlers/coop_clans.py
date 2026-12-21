"""Online Co-op main menu, profile, clan management, and post-match progression handlers.

Verified PES 2018 protocol schemas (IDA Pro Hex-Rays):
  - CMD_GET_COOP_MAINMENU_INFO : Unpack sub_141AB8CB0
  - CMD_GET_COOP_PROFILE       : Unpack sub_14194F0B0
  - CMD_GET_CLAN_INFO/LIST     : VA 0x1425ADE48 / 0x1425AECA8
  - CMD_GET_COOP_LEVEL_RESULT  : Unpack sub_1418CA120
"""

from __future__ import annotations

import logging
import time
from typing import Any

from ..msgpack_codec import packb
from .session import ClientSession

log = logging.getLogger("pes18.handlers")


class CoopClansHandlersMixin:
    """Online Co-op profile, clan CRUD, and post-match Co-op level progression handlers.

    Expects on `self`:
      - From CommandDispatcher: `self.db` (Database), `self._active_sessions`
      - From CoopRoomsHandlersMixin:
        - `_resolve_coop_pid(session, req)`
        - `_pack_coop_user_info(pid)`
        - `_pack_coop_profile_data(pid)`
    """

    def _pack_clan_member_info(self, pid: int) -> bytes:
        prof = self.db.get_or_create_coop_profile(pid) if pid > 0 else {}
        is_online = any(s.current_pid == pid for s in self._active_sessions.values())
        return packb(
            {
                "user_id": self._pack_coop_user_info(pid),
                "coop_level": int(prof.get("coop_level") or 1),
                "is_coop_beginner": str(prof.get("is_coop_beginner") or "NO"),
                "is_follow": "NO",
                "last_login": int(time.time()),
                "current_online_mode": "COOP" if is_online else "NONE",
                "is_join_online_mode": "YES" if is_online else "NO",
            }
        )

    def _pack_clan_info(self, clan: dict[str, Any]) -> bytes:
        owner_pid = int(clan["owner_pid"])
        member_pids = clan.get("member_pids") or [owner_pid]
        return packb(
            {
                "basic_settings": packb(
                    {
                        "clan_name": str(clan["clan_name"]),
                        "owner_info": self._pack_clan_member_info(owner_pid),
                        "enable_request": str(clan.get("enable_request") or "YES"),
                        "clan_comment": str(clan.get("clan_comment") or ""),
                        "is_banned": "NO",
                    }
                ),
                "clan_members": [self._pack_clan_member_info(mpid) for mpid in member_pids],
                "clan_member_num": len(member_pids),
                "division": "D12",
                "point": 0,
            }
        )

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
        return {"reject_list": [], "reject_list_num": 0}

    def _cmd_get_clan_info(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        owner_pid = int(req.get("owner_pid") or req.get("pid") or self._resolve_coop_pid(session, req))
        clan = self.db.get_clan_by_owner(owner_pid)
        if clan is None:
            return {"result": "ERR_NOTFOUND"}
        return {"clan_info": self._pack_clan_info(clan)}

    def _cmd_get_clan_list(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        clans = self.db.get_clans_for_player(pid) if pid > 0 else []
        packed = [self._pack_clan_info(c) for c in clans]
        return {"clan_list": packed, "clan_list_num": len(packed)}

    def _cmd_create_clan(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        ok, res = self.db.create_clan(pid, str(req.get("clan_name") or ""))
        if not ok:
            return {"result": str(res)}
        log.info("[%s] CMD_CREATE_CLAN pid=%d name=%r", session.peer, pid, req.get("clan_name"))
        return {}

    def _cmd_leave_clan(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        owner_pid = int(req.get("owner_pid") or 0)
        self.db.leave_clan(pid, owner_pid=owner_pid)
        return {}

    def _cmd_get_clan_settings(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        clan = self.db.get_clan_by_owner(pid) if pid > 0 else None
        return {
            "enable_request": str(clan["enable_request"]) if clan else "YES",
            "clan_comment": str(clan["clan_comment"]) if clan else "",
        }

    def _cmd_set_clan_settings(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        self.db.update_clan_settings(
            pid,
            enable_request=req.get("enable_request"),
            clan_comment=req.get("clan_comment"),
        )
        return {}

    def _pack_clan_request_entry(self, row: dict[str, Any], *, viewer_pid: int) -> bytes:
        # Verified in PES2018.exe 0x1425AF750 / 0x1425AFBD0 (note Konami spelling "appliciant_user_id")
        kind = str(row.get("kind") or "INVITE")
        other_pid = int(row["owner_pid"]) if int(row["target_pid"]) == viewer_pid else int(row["target_pid"])
        prof = self.db.get_or_create_coop_profile(other_pid) if other_pid > 0 else {}
        return packb(
            {
                "type": "INVITE" if kind == "INVITE" else "REQUEST",
                "status": str(row.get("status") or "PENDING"),
                "is_new": str(row.get("is_new") or "NO"),
                "appliciant_user_id": self._pack_coop_user_info(other_pid),
                "is_coop_beginner": str(prof.get("is_coop_beginner") or "NO"),
                "is_follow": "NO",
                "date": int(row.get("created_at") or int(time.time())),
                "applicant_clan_name": str(row.get("clan_name") or ""),
            }
        )

    def _cmd_get_clan_request_list(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        rows = self.db.get_clan_requests_for_pid(pid) if pid > 0 else []
        items = [self._pack_clan_request_entry(r, viewer_pid=pid) for r in rows]
        return {"request_info_list": items, "request_info_list_num": len(items)}

    def _cmd_get_clan_pending_list(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        rows = self.db.get_clan_pending_for_pid(pid) if pid > 0 else []
        items = [self._pack_clan_request_entry(r, viewer_pid=pid) for r in rows]
        return {"pending_info_list": items, "pending_info_list_num": len(items)}

    def _cmd_invite_clan(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        target_pid = int(req.get("target_pid") or 0)
        ok, code = self.db.add_clan_invite(pid, target_pid, "INVITE")
        return {} if ok else {"result": code}

    def _cmd_cancel_clan_invite(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        target_pid = int(req.get("target_pid") or 0)
        self.db.remove_clan_invite(pid, target_pid, "INVITE")
        return {}

    def _cmd_accept_clan_invite(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        owner_pid = int(req.get("target_pid") or req.get("owner_pid") or 0)
        ok, code = self.db.accept_clan_invite(owner_pid, pid, "INVITE")
        return {} if ok else {"result": code}

    def _cmd_entry_clan(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        owner_pid = int(req.get("target_pid") or req.get("owner_pid") or 0)
        ok, code = self.db.add_clan_invite(owner_pid, pid, "ENTRY")
        return {} if ok else {"result": code}

    def _cmd_cancel_clan_entry(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        owner_pid = int(req.get("target_pid") or req.get("owner_pid") or 0)
        self.db.remove_clan_invite(owner_pid, pid, "ENTRY")
        return {}

    def _cmd_accept_clan_entry(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        target_pid = int(req.get("target_pid") or 0)
        ok, code = self.db.accept_clan_invite(pid, target_pid, "ENTRY")
        return {} if ok else {"result": code}

    def _cmd_reject_clan_request(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        target_pid = int(req.get("target_pid") or 0)
        self.db.remove_clan_invite(target_pid, pid, "INVITE")
        self.db.remove_clan_invite(pid, target_pid, "ENTRY")
        return {}

    def _cmd_confirm_clan_request(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        if pid > 0:
            self.db.mark_clan_requests_seen(pid)
        return {}

    def _cmd_expel_clan_member(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        target_pid = int(req.get("target_pid") or 0)
        self.db.expel_clan_member(pid, target_pid)
        return {}

    def _cmd_get_clan_empty_list(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        return {
            "clan_list": [],
            "clan_list_num": 0,
            "request_list": [],
            "request_list_num": 0,
            "pending_list": [],
            "pending_list_num": 0,
            "member_list": [],
            "member_list_num": 0,
        }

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
                        "is_follow": "NO",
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
