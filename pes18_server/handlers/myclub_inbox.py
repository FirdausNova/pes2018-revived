"""PES 2018 myClub Inbox (Present Box), Achievements, and Squad Save handlers."""

from __future__ import annotations

from typing import Any

from ..config import RESULT_OK
from ..msgpack_codec import packb, unpackb
from ..myclub_store.serializers import pack_myclub_present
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
                results.append(packb({"item": pack_myclub_present(row), "result": RESULT_OK}))
        return {"receive_result_list": results, "receive_result_list_num": len(results)}

    def _cmd_get_myclub_achievementlist(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_14196CF6C..0x14196E441
        return {"achievement_list": [], "achievement_list_num": 0}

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
