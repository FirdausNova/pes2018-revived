"""PES 2018 myClub Inbox (Present Box), Achievements, and Squad Save handlers."""

from __future__ import annotations

from typing import Any

from ..msgpack_codec import packb, unpackb
from ..myclub_store.constants import PRESENT_RESULT_SUCCESS_ADDED
from ..myclub_store.serializers import pack_myclub_present
from .myclub_polish import pack_myclub_achievement_list
from .session import ClientSession


class MyClubInboxHandlersMixin:
    """myClub Present Box, Achievements, and Squad mutation handlers.

    Expects on `self` (provided by CommandDispatcher / Database):
      - `self.db`: Database (with MyClubStoreMixin)
      - `self._resolve_session_player(session, req)` (from PlayerHandlersMixin)
    """

    def _myclub_inbox_routes(self) -> dict[str, Any]:
        return {
            "CMD_GET_MYCLUB_PRESENTLIST": self._cmd_get_myclub_presentlist,
            "CMD_RECV_MYCLUB_PRESENT": self._cmd_recv_myclub_present,
            "CMD_GET_MYCLUB_ACHIEVEMENTLIST": self._cmd_get_myclub_achievementlist,
            "CMD_SET_MYCLUB_SQUAD_GAMEPLAN": self._cmd_set_myclub_squad_gameplan,
            "CMD_SET_MYCLUB_SQUAD_GAMEPLAYER": self._cmd_set_myclub_squad_gameplayer,
            "CMD_SET_MYCLUB_SQUAD_NAME": self._cmd_set_myclub_squad_name,
            "CMD_GET_URGENT_ANNOUNCEMENT": self._cmd_get_urgent_announcement,
            "CMD_GET_MYCLUB_PLAYER_NUMBER_FIXATION": self._cmd_get_myclub_player_number_fixation,
            "CMD_GET_MYCLUB_CLOUD_SQUADID": self._cmd_get_myclub_cloud_squadid,
        }

    def _cmd_get_myclub_presentlist(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_1418F1F5B..0x1418F2EA4
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        rows = self.db.list_myclub_inbox(pid, unclaimed_only=True) if pid > 0 else []
        packed = [pack_myclub_present(r) for r in rows]
        return {"present_list": packed, "present_list_num": len(packed)}

    def _cmd_recv_myclub_present(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_1419627BC..0x141963884 (req: present_id, is_all)
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        is_all = str(req.get("is_all") or "NO").upper() == "YES"
        req_id = int(req.get("present_id") or 0)
        unclaimed = self.db.list_myclub_inbox(pid, unclaimed_only=True) if pid > 0 else []
        targets = unclaimed if is_all else [r for r in unclaimed if int(r["present_id"]) == req_id]

        results: list[bytes] = []
        for row in targets:
            ok, _msg = self.db.claim_myclub_inbox_item(pid, int(row["present_id"]))
            if ok:
                results.append(
                    packb({"item": pack_myclub_present(row), "result": PRESENT_RESULT_SUCCESS_ADDED})
                )
        return {"receive_result_list": results, "receive_result_list_num": len(results)}

    def _cmd_get_myclub_achievementlist(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_14196CF6C..0x14196E441 (0x14256B318)
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        rows = self.db.list_myclub_achievements(pid) if pid > 0 else []
        packed = pack_myclub_achievement_list(rows)
        return {"achievement_list": packed, "achievement_list_num": len(packed)}

    def _cmd_set_myclub_squad_gameplan(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe ctor 0x1419A9AB9
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        squad_id = int(req.get("squad_id") or 0)
        if pid > 0 and squad_id > 0:
            self.db.set_myclub_squad_gameplan(pid, squad_id, str(req.get("gameplan_data") or ""))
        return {}

    def _cmd_set_myclub_squad_gameplayer(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe ctor 0x1419B6C69
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        squad_id = int(req.get("squad_id") or 0)
        raw_members = req.get("member_list") or []
        member_ids: list[int] = []
        for entry in raw_members:
            obj = unpackb(entry) if isinstance(entry, (bytes, bytearray)) else entry
            if isinstance(obj, dict) and obj.get("gameplayer_id"):
                member_ids.append(int(obj["gameplayer_id"]))
        if pid > 0 and squad_id > 0 and member_ids:
            self.db.set_myclub_squad_members(pid, squad_id, member_ids)
        return {}

    def _cmd_set_myclub_squad_name(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe ctor 0x1419BBAB9
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        squad_id = int(req.get("squad_id") or 0)
        if pid > 0 and squad_id > 0:
            self.db.set_myclub_squad_name(pid, squad_id, str(req.get("name") or ""))
        return {}

    def _cmd_get_urgent_announcement(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_141919019..0x14191973A (only 1 command exists; mark read server-side)
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        ann = self.db.get_active_myclub_urgent_announcement(pid=pid, mark_read=True)
        if ann is not None:
            return {
                "is_announcement": "YES",
                "announcement_data": packb(
                    {
                        "online_mode": str(req.get("online_mode") or "MYCLUB"),
                        "announcement_type": str(req.get("announcement_type") or "URGENT"),
                        "announcement_id": int(ann["announce_id"]),
                        "read_check": "YES",
                        "title": str(ann["title"] or ""),
                        "body": str(ann["body"] or ""),
                    }
                ),
            }
        return {
            "is_announcement": "NO",
            "announcement_data": packb(
                {
                    "online_mode": str(req.get("online_mode") or ""),
                    "announcement_type": str(req.get("announcement_type") or ""),
                    "announcement_id": 0,
                    "read_check": "NO",
                    "title": "",
                    "body": "",
                }
            ),
        }

    def _cmd_get_myclub_player_number_fixation(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_1418D72CE..0x1418D7A72
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        rows = self.db.list_myclub_player_numbers(pid) if pid > 0 else []
        packed = [packb(r) for r in rows]
        return {"player_number_list": packed, "player_number_list_num": len(packed)}

    def _cmd_get_myclub_cloud_squadid(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_1418D5F51
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        prof = self.db.ensure_myclub_profile(pid, p.name if p else "") if pid > 0 else {}
        return {"squad_id": int(prof.get("cloud_squad_id") or 1)}
