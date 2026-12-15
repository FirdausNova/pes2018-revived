"""PES LEAGUE mode TCP command handlers.

All response schemas verified directly in PES2018.exe (PC x64, Patch 1.05.00):
  - CMD_JOIN_PESLEAGUE_COMPE_MODE  req=sub_141952320 resp=sub_141952CA0
  - CMD_LEAVE_PESLEAGUE_COMPE_MODE req=sub_14195E090 resp=sub_14195E8E0
  - CMD_GET_PESLEAGUE_MAINMENU_INFO req=sub_1418FFE20 resp=sub_1419003C0
  - CMD_GET_PESLEAGUE_COMPE_LIST   req=sub_14190C140 resp=sub_14190D7B0
"""

from __future__ import annotations

import logging
from typing import Any

from .session import ClientSession

log = logging.getLogger("pes18.handlers")


class PesLeagueHandlersMixin:
    """PES LEAGUE menu and competition handlers.

    Expects on `self` (provided by CommandDispatcher / Database):
      - `self.db`: Database (with PesLeagueStoreMixin)
      - `self._resolve_session_player(session, req)` (from PlayerHandlersMixin)
    """

    def _pesleague_routes(self) -> dict[str, Any]:
        return {
            "CMD_JOIN_PESLEAGUE_COMPE_MODE": self._cmd_join_pesleague_compe_mode,
            "CMD_LEAVE_PESLEAGUE_COMPE_MODE": self._cmd_leave_pesleague_compe_mode,
            "CMD_GET_PESLEAGUE_MAINMENU_INFO": self._cmd_get_pesleague_mainmenu_info,
            "CMD_GET_PESLEAGUE_COMPE_LIST": self._cmd_get_pesleague_compe_list,
        }

    def _cmd_join_pesleague_compe_mode(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        p = self._resolve_session_player(session, req)
        compe_mode = str(req.get("compe_mode") or "PES_LEAGUE")
        session.extra["pesleague_mode"] = compe_mode
        log.info(
            "[%s] CMD_JOIN_PESLEAGUE_COMPE_MODE pid=%s compe_mode=%s",
            session.peer,
            p.pid if p else 0,
            compe_mode,
        )
        return {}

    def _cmd_leave_pesleague_compe_mode(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        p = self._resolve_session_player(session, req)
        session.extra.pop("pesleague_mode", None)
        log.info(
            "[%s] CMD_LEAVE_PESLEAGUE_COMPE_MODE pid=%s",
            session.peer,
            p.pid if p else 0,
        )
        return {}

    def _cmd_get_pesleague_mainmenu_info(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        p = self._resolve_session_player(session, req)
        mode = str(req.get("mode") or "")
        info = self.db.get_pesleague_mainmenu_info(p.pid if p else 0)
        log.info(
            "[%s] CMD_GET_PESLEAGUE_MAINMENU_INFO pid=%s mode=%s -> division=%s new_result=%s",
            session.peer,
            p.pid if p else 0,
            mode,
            info["division"],
            info["new_result"],
        )
        return {
            "division": info["division"],
            "new_result": info["new_result"],
        }

    def _cmd_get_pesleague_compe_list(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        p = self._resolve_session_player(session, req)
        mode = str(req.get("mode") or "")
        start_index = int(req.get("start_index") or 0)
        is_end = str(req.get("is_end") or "NO")
        is_join_only = str(req.get("is_join_only") or "NO")
        log.info(
            "[%s] CMD_GET_PESLEAGUE_COMPE_LIST pid=%s mode=%s start=%d is_end=%s is_join_only=%s -> 0",
            session.peer,
            p.pid if p else 0,
            mode,
            start_index,
            is_end,
            is_join_only,
        )
        return {
            "mode": mode,
            "compe_list": [],
            "list_num": 0,
            "list_max": 0,
        }
