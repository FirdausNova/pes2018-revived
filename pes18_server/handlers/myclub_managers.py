"""PES 2018 myClub Phase 3B handlers: Sign Managers, Coach Norma & Loan Players."""

from __future__ import annotations

import time
from typing import Any

from ..myclub_store.constants import CONTRACT_MINUTES_PER_MATCH, DEFAULT_LEVEL_NEED_EXP, DEFAULT_PLAYER_CONTRACT_TERM
from ..myclub_store.recruit_serializers import pack_market_coach, pack_rental_player_entry
from ..myclub_store.serializers import pack_myclub_coach
from .session import ClientSession


def _make_loan_player_row(entry: dict[str, Any]) -> dict[str, Any]:
    matches = int(entry.get("matches") or 0)
    term = matches * CONTRACT_MINUTES_PER_MATCH if matches > 0 else DEFAULT_PLAYER_CONTRACT_TERM
    lvl_lim = max(30, min(50, int(entry.get("level_limit") or 42)))
    return {
        "gameplayer_id": int(entry["gameplayer_id"]),
        "level": 30,
        "level_limit": lvl_lim,
        "exp_total": DEFAULT_LEVEL_NEED_EXP[29],
        "contract_term": term,
        "tiredness": 0,
        "uniform_number": 10,
        "games": 0,
        "goals": 0,
        "assists": 0,
        "is_protected": 0,
    }


class MyClubManagersHandlersMixin:
    """myClub Sign Managers market, Manager Contract Norma, and Loan Player handlers."""

    def _myclub_managers_routes(self) -> dict[str, Any]:
        return {
            "CMD_GET_MYCLUB_MARKET_COACHLIST": self._cmd_get_myclub_market_coachlist,
            "CMD_GET_MYCLUB_IS_MARKET_COACH_AVAILABLE": self._cmd_get_myclub_is_market_coach_available,
            "CMD_BUY_MYCLUB_MARKET_COACH": self._cmd_buy_myclub_market_coach,
            "CMD_GET_MYCLUB_COACH_CONTRACT_NORMA": self._cmd_get_myclub_coach_contract_norma,
            "CMD_GET_MYCLUB_DEFAULT_RENTAL_GAMEPLAYERLIST": self._cmd_get_myclub_default_rental_gameplayerlist,
            "CMD_GET_MYCLUB_RENTAL_GAMEPLAYERLIST": self._cmd_get_myclub_rental_gameplayerlist,
            "CMD_RENT_MYCLUB_GAMEPLAYER": self._cmd_rent_myclub_gameplayer,
        }

    def _cmd_get_myclub_market_coachlist(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe dec sub_141A7FC30 / OnResponse 0x140EE1A00 / converter sub_140DF0450
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        now = int(time.time())
        end_ts = ((now // 28800) + 1) * 28800  # 8-hour market refresh cycle
        entries = self.db.list_myclub_market_coaches(pid)
        packed = [pack_market_coach(entry, is_locked=owned) for entry, owned in entries]
        return {
            "market_coach_list": packed,
            "market_coach_list_num": len(packed),
            "now_time": now,
            "end_time": end_ts,
        }

    def _cmd_get_myclub_is_market_coach_available(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe enc sub_1418FCE50 / dec sub_1418FD390 / OnResponse 0x147906EE0
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        coach_id = int(req.get("coach_id") or 0)
        avail = self.db.is_myclub_market_coach_available(pid, coach_id)
        return {"is_get": "YES" if avail else "NO"}

    def _cmd_buy_myclub_market_coach(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe dec sub_141A75B40 / OnResponse 0x140EDF1B0
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        coach_id = int(req.get("coach_id") or 0)
        use_coins = str(req.get("use_pes_point") or "NO").upper() == "YES"
        ok, res = self.db.buy_myclub_market_coach(pid, coach_id, use_coins=use_coins)
        return {
            "gp": int(res["gp"]),
            "pes_point": int(res["pes_point"]),
            "coach": pack_myclub_coach(res["coach"]) if ok and res.get("coach") else b"",
            "is_first": "NO",
        }

    def _cmd_get_myclub_coach_contract_norma(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe enc sub_1419A6050 / dec sub_1419A6590
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        cuid = int(req.get("coach_unique_id") or 0)
        return self.db.get_myclub_coach_contract_norma(pid, cuid)

    def _build_rental_list_response(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        now = int(time.time())
        open_ts = now - 3600
        close_ts = now + 7 * 86400
        catalog = self.db.list_myclub_loan_catalog(pid)
        packed = [
            pack_rental_player_entry(
                _make_loan_player_row(e),
                gp=int(e["gp"]),
                pes_point=int(e["pes_point"]),
                open_date=open_ts,
                close_date=close_ts,
            )
            for e in catalog
        ]
        return {"rental_gameplayer_list": packed, "rental_gameplayer_list_num": len(packed)}

    def _cmd_get_myclub_default_rental_gameplayerlist(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe dec sub_141A89950 / OnResponse 0x140EE4110
        return self._build_rental_list_response(session, req)

    def _cmd_get_myclub_rental_gameplayerlist(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe dec sub_141A8C190 (identical item schema to default rental list)
        return self._build_rental_list_response(session, req)

    def _cmd_rent_myclub_gameplayer(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe enc sub_141A93CA0 / dec sub_141A942A0
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        gp_id = int(req.get("gameplayer_id") or 0)
        use_coins = str(req.get("use_pes_point") or "NO").upper() == "YES"
        _ok, res = self.db.rent_myclub_player(pid, gp_id, use_coins=use_coins)
        return {"gp": int(res["gp"]), "pes_point": int(res["pes_point"])}
