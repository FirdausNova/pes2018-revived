"""PES 2018 myClub Onboarding, Tutorial, Default Coach List & Reset Team TCP handlers.

Schemas verified directly against PES2018.exe .rdata:
  - CMD_RESET_MYCLUB_TEAM            (0x14256AD18, sub_14196AF20)
  - CMD_GET_MYCLUB_DEFAULT_COACHLIST (0x14259F750..0x14259FBE0, sub_141A7AC80)
  - CMD_CREATE_MYCLUB_TEAM           (0x14259EBF8, sub_141A77380)
  - CMD_SEND_MYCLUB_PROGRESS_STATUS  (0x1425A45C8, sub_141A947A0 / sub_141A951C0)
"""

from __future__ import annotations

import logging
from typing import Any

from ..msgpack_codec import packb, unpackb
from ..myclub_store.serializers import _default_coach_concept
from .session import ClientSession

log = logging.getLogger("pes18.myclub.onboarding")


def _pack_default_coach(entry: dict[str, Any]) -> bytes:
    """Serialize one default_coach_list entry matching PES2018.exe 0x14259F750."""
    off_c = entry.get("off_concept") or _default_coach_concept()
    def_c = entry.get("def_concept") or off_c
    return packb(
        {
            "coach_id": int(entry["coach_id"]),
            "pes_point": 0,
            "overall": int(entry.get("overall") or 68),
            "offensive_main_concept": off_c,
            "defensive_main_concept": def_c,
            "formation_data": str(entry.get("formation_data") or ""),
            "is_locked": "NO",
            "management": int(entry.get("management") or 280),
            "adaptability": int(entry.get("adaptability") or 65),
            "adaptability_rate": 100000,
            "is_use_variable_formation": "NO",
        }
    )


class MyClubOnboardingHandlersMixin:
    """Reset Team, First-Time Team Creation, Default Managers & Tutorial Progress handlers."""

    def _myclub_onboarding_routes(self) -> dict[str, Any]:
        return {
            "CMD_RESET_MYCLUB_TEAM": self._cmd_reset_myclub_team,
            "CMD_GET_MYCLUB_DEFAULT_COACHLIST": self._cmd_get_myclub_default_coachlist,
            "CMD_CREATE_MYCLUB_TEAM": self._cmd_create_myclub_team,
            "CMD_SEND_MYCLUB_PROGRESS_STATUS": self._cmd_send_myclub_progress_status,
        }

    def _cmd_reset_myclub_team(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe 0x14256AD18 (sub_14196AF20): req pid; resp {}
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        if pid > 0:
            res = self.db.reset_myclub_team(pid)
            log.info("[%s] CMD_RESET_MYCLUB_TEAM pid=%d -> reset to %s (coins=%d)", session.peer, pid, res["progress_status"], res["pes_point"])
        return {}

    def _cmd_get_myclub_default_coachlist(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe 0x14259F750..0x14259FBE0: resp default_coach_list, default_coach_list_num
        coaches = self.db.list_myclub_default_coaches()
        packed = [_pack_default_coach(c) for c in coaches]
        return {"default_coach_list": packed, "default_coach_list_num": len(packed)}

    def _cmd_create_myclub_team(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe 0x14259EBF8 (sub_141A77380): resp {}
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        if pid <= 0:
            return {}
        raw_ht = req.get("home_town")
        ht = unpackb(raw_ht) if isinstance(raw_ht, (bytes, bytearray)) else (raw_ht if isinstance(raw_ht, dict) else {})
        if not isinstance(ht, dict):
            ht = {}
        res = self.db.create_myclub_team(
            pid,
            team_name=str(req.get("team_name") or ""),
            team_name_short=str(req.get("team_name_short") or ""),
            base_team_id=int(req.get("base_team_id") or 0),
            coach_id=int(req.get("coach_id") or 0),
            rental_gameplayer_id=int(req.get("rental_gameplayer_id") or 0),
            commentary_id=int(req.get("team_name_commentary_id") or 0),
            hometown_nation_id=int(ht.get("nation_id") or req.get("nation_id") or 0),
            hometown_label=str(ht.get("label") or req.get("label") or ""),
            hometown_name=str(ht.get("name") or req.get("name") or ""),
        )
        log.info(
            "[%s] CMD_CREATE_MYCLUB_TEAM pid=%d team=%r (%s) base=%d coach=%d rental=%d -> %s",
            session.peer, pid, res["team_name"], res["team_name_short"], res["base_team_id"],
            res["coach_id"], int(req.get("rental_gameplayer_id") or 0), res["progress_status"],
        )
        return {}

    def _cmd_send_myclub_progress_status(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe 0x1425A45C8 (sub_141A951C0): req status; resp next_status
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        cur_status = str(req.get("status") or "")
        nxt = self.db.advance_myclub_progress_status(pid, cur_status) if pid > 0 else "PROGRESS_CONTINUE_MYCLUB"
        log.info("[%s] CMD_SEND_MYCLUB_PROGRESS_STATUS pid=%d %s -> %s", session.peer, pid, cur_status, nxt)
        return {"next_status": nxt}
