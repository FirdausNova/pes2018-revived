"""Online Co-op clan management, search, settings, and invite/entry request handlers.

Verified PES 2018 protocol schemas (PES2018.exe .idata):
  - CMD_GET_CLAN_SETTINGS/SET  : VA 0x1425AD9E0 / 0x1425AD508
  - CMD_GET_CLAN_INFO/LIST     : VA 0x1425ADE48 / 0x1425AECA8
  - CMD_GET_CLAN_SIMPLE_INFO_LIST / MEMBER_MODE: VA 0x1425AE8B8 / 0x1425B21C8
  - CMD_GET_CLAN_REQUEST/PENDING_LIST / REJECT : VA 0x1425AF8C8 / 0x1425AFD48 / 0x1425B2CD8
"""

from __future__ import annotations

import logging
import time
from typing import Any

from ..msgpack_codec import packb, unpackb
from .coop_social import CoopSocialHandlersMixin
from .session import ClientSession

log = logging.getLogger("pes18.handlers")


class CoopClansHandlersMixin(CoopSocialHandlersMixin):
    """Online Co-op clan CRUD, search, settings, and request/invite handlers.

    Expects on `self`:
      - From CommandDispatcher: `self.db` (Database), `self._active_sessions`
      - From CoopRoomsHandlersMixin:
        - `_resolve_coop_pid(session, req)`
        - `_pack_coop_user_info(pid)`
        - `_pack_coop_profile_data(pid)`
    """

    def _pack_clan_member_info(self, pid: int, *, followed_pids: set[int] | None = None) -> bytes:
        prof = self.db.get_or_create_coop_profile(pid) if pid > 0 else {}
        is_online = any(s.current_pid == pid for s in self._active_sessions.values())
        is_follow = "YES" if (followed_pids and pid in followed_pids) else "NO"
        return packb(
            {
                "user_id": self._pack_coop_user_info(pid),
                "coop_level": int(prof.get("coop_level") or 1),
                "is_coop_beginner": str(prof.get("is_coop_beginner") or "NO"),
                "is_follow": is_follow,
                "last_login": int(time.time()),
                "current_online_mode": "COOP" if is_online else "NONE",
                "is_join_online_mode": "YES" if is_online else "NO",
            }
        )

    def _pack_clan_basic_settings(self, clan: dict[str, Any], *, followed_pids: set[int] | None = None) -> bytes:
        owner_pid = int(clan["owner_pid"])
        return packb(
            {
                "clan_name": str(clan["clan_name"]),
                "owner_info": self._pack_clan_member_info(owner_pid, followed_pids=followed_pids),
                "enable_request": str(clan.get("enable_request") or "YES"),
                "clan_comment": str(clan.get("clan_comment") or ""),
                "is_banned": "NO",
            }
        )

    @staticmethod
    def _pack_clan_stats(stats: dict[str, Any] | None = None) -> bytes:
        st = stats or {}
        season_match = packb(
            {
                "match_count": int(st.get("season_match") or 0),
                "win_count": int(st.get("season_win") or 0),
                "draw_count": int(st.get("season_draw") or 0),
                "lose_count": int(st.get("season_lose") or 0),
                "win_s": int(st.get("season_win_s") or 0),
                "win_s_max": int(st.get("season_win_s_max") or 0),
                "goal": int(st.get("season_goal") or 0),
                "lost_goal": int(st.get("season_lost_goal") or 0),
            }
        )
        total_match = packb(
            {
                "match_count": int(st.get("total_match") or 0),
                "win_count": int(st.get("total_win") or 0),
                "draw_count": int(st.get("total_draw") or 0),
                "lose_count": int(st.get("total_lose") or 0),
                "win_s": int(st.get("total_win_s") or 0),
                "win_s_max": int(st.get("total_win_s_max") or 0),
                "goal": int(st.get("total_goal") or 0),
                "lost_goal": int(st.get("total_lost_goal") or 0),
            }
        )
        return packb(
            {
                "current_division": str(st.get("current_division") or "D12"),
                "current_rating": int(st.get("current_rating") or 0),
                "season_match_stats": season_match,
                "total_match_stats": total_match,
                "season_win_count": int(st.get("season_win_count") or 0),
                "residual_div_first_count": int(st.get("residual_div_first_count") or 0),
            }
        )

    def _pack_clan_info(self, clan: dict[str, Any], *, followed_pids: set[int] | None = None) -> bytes:
        owner_pid = int(clan["owner_pid"])
        clan_id = int(clan.get("clan_id") or 0)
        member_pids = clan.get("member_pids") or [owner_pid]
        st_on = self.db.get_clan_stats(clan_id, "ONLINE") if clan_id > 0 else {}
        st_mc = self.db.get_clan_stats(clan_id, "MYCLUB") if clan_id > 0 else {}
        return packb(
            {
                "basic_settings": self._pack_clan_basic_settings(clan, followed_pids=followed_pids),
                "clan_members": [self._pack_clan_member_info(mpid, followed_pids=followed_pids) for mpid in member_pids],
                "clan_member_num": len(member_pids),
                "clan_stats_online": self._pack_clan_stats(st_on),
                "clan_stats_myclub": self._pack_clan_stats(st_mc),
            }
        )

    def _cmd_get_clan_info(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        viewer = self._resolve_coop_pid(session, req)
        owner_pid = int(req.get("owner_pid") or req.get("pid") or viewer)
        clan = self.db.get_clan_by_owner(owner_pid)
        if clan is None:
            return {"result": "ERR_NOTFOUND"}
        followed = self.db.get_followed_pids(viewer) if viewer > 0 else set()
        return {"clan_info": self._pack_clan_info(clan, followed_pids=followed)}

    def _cmd_get_clan_list(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified schema in PES2018.exe 0x1425AECA8..0x1425AF3D8
        pid = self._resolve_coop_pid(session, req)
        raw_opts = req.get("search_options")
        opts: dict[str, Any] = {}
        if isinstance(raw_opts, (bytes, bytearray)):
            try:
                opts = unpackb(bytes(raw_opts))
            except Exception:
                opts = {}
        elif isinstance(raw_opts, dict):
            opts = raw_opts
        clan_name = str(opts.get("clan_name") or "")
        enable_req = str(opts.get("enable_request") or "")
        is_joined = str(opts.get("is_joined_clan") or ("YES" if not opts else "")).upper()
        start_idx = max(0, int(opts.get("start_index") or 0))
        joined_filter = pid if (is_joined == "YES" and pid > 0) else None
        clans = self.db.search_clans(clan_name=clan_name, enable_request=enable_req, joined_pid=joined_filter)
        page = clans[start_idx : start_idx + 20]
        followed = self.db.get_followed_pids(pid) if pid > 0 else set()
        packed = [self._pack_clan_info(c, followed_pids=followed) for c in page]
        return {
            "clan_list": packed,
            "clan_list_num": len(packed),
            "all_list_num": len(clans),
            "start_index": start_idx,
        }

    def _cmd_get_clan_simple_info_list(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified schema in PES2018.exe 0x1425AE748..0x1425AE918
        viewer = self._resolve_coop_pid(session, req)
        followed = self.db.get_followed_pids(viewer) if viewer > 0 else set()
        items: list[bytes] = []
        for opid in req.get("owner_pid_list") or []:
            clan = self.db.get_clan_by_owner(int(opid))
            if clan is not None:
                items.append(
                    packb(
                        {
                            "clan_name": str(clan["clan_name"]),
                            "owner_info": self._pack_clan_member_info(int(clan["owner_pid"]), followed_pids=followed),
                        }
                    )
                )
        return {"clan_simple_info_list": items, "clan_simple_info_list_num": len(items)}

    def _cmd_get_clan_member_mode(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified schema in PES2018.exe 0x1425B21C8..0x1425B2428
        viewer = self._resolve_coop_pid(session, req)
        owner_pid = int(req.get("pid") or viewer)
        clan = self.db.get_clan_by_owner(owner_pid)
        if not clan:
            return {"clan_members": [], "clan_member_num": 0}
        followed = self.db.get_followed_pids(viewer) if viewer > 0 else set()
        members = [self._pack_clan_member_info(mpid, followed_pids=followed) for mpid in clan["member_pids"]]
        return {"clan_members": members, "clan_member_num": len(members)}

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
        # Verified schema in PES2018.exe 0x1425AD9E0..0x1425ADC80 (wrapped in clan_basic_settings!)
        pid = self._resolve_coop_pid(session, req)
        clan = self.db.get_clan_by_owner(pid) if pid > 0 else None
        if clan is None:
            clan = {"owner_pid": pid, "clan_name": "", "enable_request": "YES", "clan_comment": ""}
        return {"clan_basic_settings": self._pack_clan_basic_settings(clan)}

    def _cmd_set_clan_settings(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified schema in PES2018.exe 0x1425AD508..0x1425AD710 (client sends clan_basic_settings!)
        pid = self._resolve_coop_pid(session, req)
        raw_bs = req.get("clan_basic_settings")
        bs: dict[str, Any] = {}
        if isinstance(raw_bs, (bytes, bytearray)):
            try:
                bs = unpackb(bytes(raw_bs))
            except Exception:
                bs = {}
        elif isinstance(raw_bs, dict):
            bs = raw_bs
        ok, code = self.db.update_clan_basic_settings(
            pid,
            clan_name=bs.get("clan_name") if "clan_name" in bs else req.get("clan_name"),
            enable_request=bs.get("enable_request") if "enable_request" in bs else req.get("enable_request"),
            clan_comment=bs.get("clan_comment") if "clan_comment" in bs else req.get("clan_comment"),
        )
        return {} if ok else {"result": code}

    def _pack_clan_request_entry(
        self,
        row: dict[str, Any],
        *,
        viewer_pid: int,
        followed_pids: set[int] | None = None,
        is_pending_list: bool = False,
    ) -> bytes:
        # Verified in PES2018.exe 0x140E4B3F0 & 0x142DB66F8 (2x4 UI action matrix):
        #   type   : "JOIN" (0) or "INVITE" (1) — sending "ENTRY" parses to invalid (2) and blocks Accept!
        #   status : "PENDING" (0 -> Accept/Reject dialog in REQUEST_LIST),
        #            "REQUEST" (1 -> Cancel dialog in PENDING_LIST),
        #            "ACCEPT" (2) / "REJECT" (3) -> Confirm result dialog.
        kind = str(row.get("kind") or "INVITE")
        other_pid = int(row["owner_pid"]) if int(row["target_pid"]) == viewer_pid else int(row["target_pid"])
        prof = self.db.get_or_create_coop_profile(other_pid) if other_pid > 0 else {}
        raw_status = str(row.get("status") or "PENDING")
        wire_status = "REQUEST" if (is_pending_list and raw_status == "PENDING") else raw_status
        return packb(
            {
                "type": "INVITE" if kind == "INVITE" else "JOIN",
                "status": wire_status,
                "is_new": str(row.get("is_new") or "NO"),
                "appliciant_user_id": self._pack_coop_user_info(other_pid),
                "is_coop_beginner": str(prof.get("is_coop_beginner") or "NO"),
                "is_follow": "YES" if (followed_pids and other_pid in followed_pids) else "NO",
                "date": int(row.get("created_at") or int(time.time())),
                "applicant_clan_name": str(row.get("clan_name") or ""),
            }
        )

    def _cmd_get_clan_request_list(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        rows = self.db.get_clan_requests_for_pid(pid) if pid > 0 else []
        followed = self.db.get_followed_pids(pid) if pid > 0 else set()
        items = [self._pack_clan_request_entry(r, viewer_pid=pid, followed_pids=followed) for r in rows]
        return {"request_info_list": items, "request_info_list_num": len(items)}

    def _cmd_get_clan_pending_list(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        rows = self.db.get_clan_pending_for_pid(pid) if pid > 0 else []
        followed = self.db.get_followed_pids(pid) if pid > 0 else set()
        items = [
            self._pack_clan_request_entry(r, viewer_pid=pid, followed_pids=followed, is_pending_list=True)
            for r in rows
        ]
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

    @staticmethod
    def _extract_request_target_pids(req: dict[str, Any]) -> list[int]:
        pids: list[int] = []
        for item in req.get("request_list") or []:
            obj = item
            if isinstance(obj, (bytes, bytearray)):
                try:
                    obj = unpackb(bytes(obj))
                except Exception:
                    continue
            if isinstance(obj, dict):
                uid = obj.get("appliciant_user_id")
                if isinstance(uid, (bytes, bytearray)):
                    try:
                        uid = unpackb(bytes(uid))
                    except Exception:
                        uid = {}
                if isinstance(uid, dict) and int(uid.get("pid") or 0) > 0:
                    pids.append(int(uid["pid"]))
        tpid = int(req.get("target_pid") or 0)
        if tpid > 0 and tpid not in pids:
            pids.append(tpid)
        return pids

    def _cmd_reject_clan_request(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe 0x1425B2CD8 (client sends request_list of packed request entries)
        pid = self._resolve_coop_pid(session, req)
        for target_pid in self._extract_request_target_pids(req):
            self.db.reject_clan_invite(target_pid, pid, "INVITE")
            self.db.reject_clan_invite(pid, target_pid, "ENTRY")
        return {}

    def _cmd_confirm_clan_request(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        if pid > 0:
            self.db.confirm_clan_requests(pid, self._extract_request_target_pids(req))
        return {}

    def _cmd_expel_clan_member(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        target_pid = int(req.get("target_pid") or 0)
        self.db.expel_clan_member(pid, target_pid)
        return {}
