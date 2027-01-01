"""Main menu notifications and read receipts."""

from typing import Any

from .. import dmm
from .session import ClientSession


class DmmHandlersMixin:
    def _cmd_get_dmm_notification(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._dmm_pid(session, req)
        item = self.db.get_dmm()
        if not item["active"] or (pid and self.db.has_read_dmm(pid, item["id"])):
            return {"info_list": [], "info_list_num": 0}
        items = [dmm.pack_notification(item)]
        return {"info_list": items, "info_list_num": len(items)}

    def _dmm_pid(self, session: ClientSession, req: dict[str, Any]) -> int | None:
        pid = req.get("pid", session.current_pid)
        if type(pid) is not int or not 0 < pid <= 0xFFFFFFFF or session.account_id is None:
            return None
        if session.current_pid is not None and pid != session.current_pid:
            return None
        player = self.db.get_player_by_pid(pid)
        return pid if player and player.account_id == session.account_id else None

    def _cmd_set_dmm_notification_read(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Encoder 0x14194CCA0 writes an array of integers. Decoder 0x14194D280
        # expects just the standard envelope provided by dispatch().
        pid = self._dmm_pid(session, req)
        ids, size = req.get("id_list"), req.get("id_list_size")
        if (not pid or not isinstance(ids, list) or type(size) is not int or size != len(ids)
                or any(type(n) is not int or not 0 < n <= 0x7FFFFFFF for n in ids)):
            return {"result": "ERR_INVALID_PARAM"}
        item = self.db.get_dmm()
        if item["active"] and item["id"] in ids:
            self.db.mark_dmm_read(pid, item["id"])
        return {}

    def _cmd_get_dmm_online_news(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe sub_14195A9B0 (ctor sub_141959BD0)
        return {"news_info": []}
