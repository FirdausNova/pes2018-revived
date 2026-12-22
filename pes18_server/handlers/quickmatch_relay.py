"""GameRelay (P2P vs SC) endpoint negotiation and matching-result handlers.

Verified PES 2018 protocol schemas (IDA Pro Hex-Rays):
  - CMD_GET_GAMERELAY            : Unpack sub_14196A5B0, OnResponse sub_147B2E2C0, sycom sub_1402B7E50
  - CMD_SET_GAMERELAY_CHECK_RES  : Setup  sub_140EAD050
  - CMD_WATCH_GAMERELAY_CHECK_RES: OnWatch sub_140E921B0, error_code sub_1402B8AD0
  - CMD_SEND_MATCHING_RESULT     : Ctor   sub_141901E60
"""

from __future__ import annotations

import logging
from typing import Any

from ..msgpack_codec import packb
from .session import ClientSession

log = logging.getLogger("pes18.handlers")


class QuickMatchRelayHandlersMixin:
    """GameRelay negotiation and post-check matching result handlers.

    Expects on `self`:
      - From CommandDispatcher: `self.cfg` (ServerConfig), `self.db` (Database)
      - From RoomPushMixin: `_push_to_pid(pid, msgid, body)`
    """

    def _cmd_get_gamerelay(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified schema in sub_14196A5B0 & sub_147B2E2C0 (game_sycom enum in sub_1402B7E50: "P2P" / "SC"):
        # - 1v1 QuickMatch / Divisions use "P2P" (direct UDP P2P between peers).
        # - Online Co-op (OnlineModeTaskCoopSession sub_140F0B710) and Team Play Lobby
        #   (MOMLobbyCmdGetGamerelay sub_140E939E0 -> TaskConnectMatchSession sub_140F19EE0)
        #   both hardcode MODE_CS ("SC") and connect to our UDP GameRelay endpoint.
        pid = int(req.get("pid") or session.current_pid or 0)
        coop_rm = self.db.get_coop_room_for_player(pid) if pid > 0 else None
        vrm = self.db.get_room_for_player(pid) if pid > 0 else None
        is_coop = (
            coop_rm is not None
            or (vrm is not None and "COOP" in str(vrm.matching_type or "").upper())
            or session.in_coop_mode
        )
        is_multi = (
            (vrm is not None and bool(getattr(vrm, "is_multi_lobby", False)))
            or self._is_multi_lobby_id(session.current_lobby_id)
        )
        if is_coop or is_multi:
            rid = coop_rm.room_id if coop_rm is not None else (vrm.room_id if vrm is not None else 1)
            sg_prefix = "coop" if is_coop else "mom"
            ip_addr = self.cfg.public_host
            port = int(self.cfg.gamerelay_udp_port)
            log.info(
                "[%s] CMD_GET_GAMERELAY pid=%d -> SC (%s:%d sg=%s_%d grid=%d)",
                session.peer,
                pid,
                ip_addr,
                port,
                sg_prefix,
                rid,
                rid,
            )
            return {
                "gamerelay": packb(
                    {
                        "gamerelay_index": 1,
                        "ip_addr": ip_addr,
                        "port": port,
                        "sg_identifier": f"{sg_prefix}_{rid}",
                        "grid": int(rid),
                    }
                ),
                "game_sycom": "SC",
            }
        log.info("[%s] CMD_GET_GAMERELAY pid=%d -> P2P", session.peer, pid)
        return {
            "gamerelay": packb(
                {
                    "gamerelay_index": 0,
                    "ip_addr": "",
                    "port": 0,
                    "sg_identifier": "",
                    "grid": 0,
                }
            ),
            "game_sycom": "P2P",
        }

    def _cmd_set_gamerelay_check_res(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified client flow: TaskQuickMatching case 0xF sends CMD_SET_GAMERELAY_CHECK_RES,
        # then waits in case 0x11 for server push CMD_WATCH_GAMERELAY_CHECK_RES (error_code="NOERR").
        pid = int(req.get("pid") or session.current_pid or 0)
        error_code = str(req.get("error_code") or "NOERR")
        game_sycom = str(req.get("game_sycom") or "P2P")
        vrm = self.db.get_room_for_player(pid)
        coop_rm = self.db.get_coop_room_for_player(pid) if vrm is None else None
        check_key: int | None = None
        members: list[int] = []
        if vrm is not None:
            check_key = vrm.room_id
            members = list(vrm.members)
        elif coop_rm is not None:
            check_key = -coop_rm.room_id
            members = list(coop_rm.members)
        log.info(
            "[%s] CMD_SET_GAMERELAY_CHECK_RES pid=%d sycom=%s error_code=%s room_key=%s members=%s",
            session.peer,
            pid,
            game_sycom,
            error_code,
            check_key,
            members,
        )
        if check_key is None or not members:
            self._push_to_pid(pid, "CMD_WATCH_GAMERELAY_CHECK_RES", {"error_code": error_code})
            return {}

        checks = self.db.quickmatch_relay_checks.setdefault(check_key, {})
        checks[pid] = error_code

        if error_code != "NOERR":
            self.db.quickmatch_relay_checks.pop(check_key, None)
            for m_pid in members:
                self._push_to_pid(m_pid, "CMD_WATCH_GAMERELAY_CHECK_RES", {"error_code": error_code})
            return {}

        if all(m in checks for m in members):
            final_code = "NOERR" if all(checks[m] == "NOERR" for m in members) else next(
                checks[m] for m in members if checks[m] != "NOERR"
            )
            self.db.quickmatch_relay_checks.pop(check_key, None)
            for m_pid in members:
                self._push_to_pid(m_pid, "CMD_WATCH_GAMERELAY_CHECK_RES", {"error_code": final_code})
            log.info(
                "[%s] Pushed CMD_WATCH_GAMERELAY_CHECK_RES room_key=%d members=%s error_code=%s",
                session.peer,
                check_key,
                members,
                final_code,
            )
        return {}

    def _cmd_send_matching_result(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = int(req.get("pid") or session.current_pid or 0)
        log.info(
            "[%s] CMD_SEND_MATCHING_RESULT pid=%d error_code=%r game_sycom=%r",
            session.peer,
            pid,
            req.get("error_code"),
            req.get("game_sycom"),
        )
        return {}
