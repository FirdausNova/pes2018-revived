"""PES 2018 myClub Phase 3A handlers: Top/Special Agents, Scouts, Ball-Spin & Simulator."""

from __future__ import annotations

from typing import Any

from ..msgpack_codec import unpackb
from ..myclub_store.recruit_serializers import (
    pack_agent_rate,
    pack_market_agent,
    pack_owned_agent,
    pack_procurable_player,
)
from ..myclub_store.serializers import pack_myclub_player
from .session import ClientSession


def _unpack_agent_specs(raw_list: Any) -> list[dict[str, Any]]:
    specs: list[dict[str, Any]] = []
    for raw in raw_list or []:
        obj = unpackb(raw) if isinstance(raw, (bytes, bytearray)) else raw
        if isinstance(obj, dict):
            specs.append(obj)
    return specs


class MyClubAgentsHandlersMixin:
    """myClub Top Agents, Special Agents, Scouts, Ball-Spin & Scout Simulator handlers."""

    def _myclub_agents_routes(self) -> dict[str, Any]:
        return {
            "CMD_GET_MYCLUB_MARKET_AGENTLIST": self._cmd_get_myclub_market_agentlist,
            "CMD_GET_MYCLUB_AGENTLIST": self._cmd_get_myclub_agentlist,
            "CMD_GET_MYCLUB_MARKET_SCOUTLIST": self._cmd_get_myclub_market_scoutlist,
            "CMD_BUY_MYCLUB_MARKET_AGENT": self._cmd_buy_myclub_market_agent,
            "CMD_USE_MYCLUB_AGENT": self._cmd_use_myclub_agent,
            "CMD_SELL_MYCLUB_SCOUT": self._cmd_sell_myclub_scout,
            "CMD_GET_MYCLUB_PROCURABLE_GAMEPLAYERLIST": self._cmd_get_myclub_procurable_gameplayerlist,
            "CMD_GET_MYCLUB_PROCURABLE_GAMEPLAYERLIST_SCOUT": self._cmd_get_myclub_procurable_gameplayerlist_scout,
            "CMD_GET_MYCLUB_PROCURABLE_SCOUTLIST_GAMEPLAYER": self._cmd_get_myclub_procurable_scoutlist_gameplayer,
            "CMD_GET_MYCLUB_IS_FIRST_AGENT_MULTIPLE": self._cmd_get_myclub_is_first_agent_multiple,
            "CMD_SEND_MYCLUB_LOTTERY_SKIP": self._cmd_send_myclub_lottery_skip,
        }

    def _cmd_get_myclub_market_agentlist(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe sub_1418E13C0 / OnResponse 0x140E6BBD0
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        entries = self.db.list_myclub_market_agents(pid)
        packed = [pack_market_agent(ag, rt, cnts, used) for ag, rt, cnts, used in entries]
        return {"market_agent_list": packed, "market_agent_list_num": len(packed)}

    def _cmd_get_myclub_agentlist(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe sub_1419844F0 / OnResponse 0x140E9C3F0
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        entries = self.db.list_myclub_owned_agents(pid)
        packed = [pack_owned_agent(row, rt, cnts) for row, rt, cnts in entries]
        return {"agent_list": packed, "agent_list_num": len(packed)}

    def _cmd_get_myclub_market_scoutlist(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe sub_14191B300: same owned-agent schema filtered to SCOUTs
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        entries = [x for x in self.db.list_myclub_owned_agents(pid) if x[0].get("agent_type") == "SCOUT"]
        packed = [pack_owned_agent(row, rt, cnts) for row, rt, cnts in entries]
        return {"agent_list": packed, "agent_list_num": len(packed)}

    def _cmd_buy_myclub_market_agent(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe enc sub_1419A7090 / dec sub_1419A7690 / OnResponse 0x140EA6530
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        agent_id = int(req.get("agent_id") or 0)
        use_coins = str(req.get("use_pes_point") or "NO").upper() == "YES"
        _ok, res = self.db.buy_myclub_market_agent(pid, agent_id, use_coins=use_coins)
        return {
            "lose_pes_point": int(res["lose_pes_point"]),
            "pes_point": int(res["pes_point"]),
            "gp": int(res["gp"]),
        }

    def _cmd_use_myclub_agent(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe enc sub_1419DCBC0 / dec sub_1419DDC40 / OnResponse 0x140EB8360
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        specs = _unpack_agent_specs(req.get("agent_list"))
        ok, res = self.db.use_myclub_agents(pid, specs)
        if not ok or not res.get("player"):
            return {
                "gameplayer": b"",
                "lottery_ball_cnt_list": [0, 0, 0, 0, 0],
                "lottery_effect": 0,
                "agent_bonus_item_list": [],
            }
        return {
            "gameplayer": pack_myclub_player(res["player"]),
            "lottery_ball_cnt_list": [int(x) for x in res["lottery_ball_cnt_list"]],
            "lottery_effect": int(res["lottery_effect"]),
            "agent_bonus_item_list": [],
        }

    def _cmd_sell_myclub_scout(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe enc sub_14198D5B0 / dec sub_14198E560 / OnResponse 0x140E9E320
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        specs = _unpack_agent_specs(req.get("agent_list"))
        gain_gp, new_gp = self.db.sell_myclub_scouts(pid, specs)
        return {"gain_gp": int(gain_gp), "gp": int(new_gp)}

    def _cmd_get_myclub_procurable_gameplayerlist(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe enc sub_141A817F0 / dec 0x141A82161
        agent_id = int(req.get("agent_id") or 0)
        rows = self.db.list_procurable_for_agent(agent_id)
        packed = [pack_procurable_player(gp_id, lvl_lim) for gp_id, lvl_lim in rows]
        return {"gameplayer_list": packed, "gameplayer_list_num": len(packed)}

    def _cmd_get_myclub_procurable_gameplayerlist_scout(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe dec sub_141A83A70 / OnResponse 0x140EE2770
        specs = _unpack_agent_specs(req.get("agent_list"))
        rows, rt, cnts = self.db.list_procurable_for_scouts(specs)
        packed = [pack_procurable_player(gp_id, lvl_lim) for gp_id, lvl_lim in rows]
        return {
            "gameplayer_list": packed,
            "gameplayer_list_num": len(packed),
            "rate": pack_agent_rate(rt, cnts),
        }

    def _cmd_get_myclub_procurable_scoutlist_gameplayer(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe dec sub_141A97CB0 / OnResponse 0x140EE7C40
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        gp_id = int(req.get("gameplayer") or 0)
        entries = self.db.list_procurable_scouts_for_player(pid, gp_id)
        packed = [pack_owned_agent(row, rt, cnts) for row, rt, cnts in entries]
        return {"agent_list": packed, "agent_list_num": len(packed)}

    def _cmd_get_myclub_is_first_agent_multiple(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe dec sub_141A95FF0
        return {"is_first": "NO"}

    def _cmd_send_myclub_lottery_skip(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe 0x142558CD8 (empty OK response)
        return {}
