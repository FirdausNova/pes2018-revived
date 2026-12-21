"""PES 2018 myClub CO-OP squad assembly handlers.

Verified PES 2018 protocol schemas (IDA Pro Hex-Rays):
  - CMD_SET_MYCLUB_COOP_MEMBER_LIST     : 0x14257BAD8 (req: member_list[{gameplayer_id, parameters}], member_list_num)
  - CMD_GET_MYCLUB_ALL_COOP_MEMBER_LIST : 0x1425A86D8 (resp: coop_memberlist[{gameplayer_id, parameters}], coop_memberlist_num)
  - CMD_GET_MYCLUB_CONFIRM_COOP_SQUAD   : 0x1425A9CB0 (resp: my_team, elected_myplayerlist, elected_myplayerlist_num, all_elected_playerlist)
"""

from __future__ import annotations

import logging
from typing import Any

from ..msgpack_codec import packb, unpackb
from ..myclub_store.serializers import raw_gameplan_byte_size
from .session import ClientSession

log = logging.getLogger("pes18.handlers")


class MyClubCoopHandlersMixin:
    """myClub CO-OP 18-man squad election & confirmation handlers."""

    def _myclub_coop_routes(self) -> dict[str, Any]:
        return {
            "CMD_SET_MYCLUB_COOP_MEMBER_LIST": self._cmd_set_myclub_coop_member_list,
            "CMD_GET_MYCLUB_ALL_COOP_MEMBER_LIST": self._cmd_get_myclub_all_coop_member_list,
            "CMD_GET_MYCLUB_CONFIRM_COOP_SQUAD": self._cmd_get_myclub_confirm_coop_squad,
        }

    def _coop_myclub_member_pids(self, pid: int, req: dict[str, Any]) -> list[int]:
        pids: list[int] = []
        raw = req.get("coop_player_list")
        if isinstance(raw, (list, tuple)):
            for item in raw:
                obj = unpackb(bytes(item)) if isinstance(item, (bytes, bytearray)) else item
                if isinstance(obj, dict):
                    mpid = int(obj.get("pid") or 0)
                else:
                    try:
                        mpid = int(obj)
                    except (TypeError, ValueError):
                        mpid = 0
                if mpid > 0 and mpid not in pids:
                    pids.append(mpid)
        if not pids:
            coop_rm = self.db.get_coop_room_for_player(pid)
            vrm = self.db.get_room_for_player(pid)
            if coop_rm is not None:
                pids = list(coop_rm.members)
            elif vrm is not None:
                pids = list(vrm.members)
            elif pid > 0:
                pids = [pid]
        return pids

    def _get_player_coop_candidates(self, pid: int) -> list[dict[str, Any]]:
        saved = self.db.myclub_coop_members.get(pid)
        if saved:
            return list(saved)
        players = self.db.list_myclub_players(pid)
        squads = self.db.list_myclub_squads(pid)
        by_id = {int(p["gameplayer_id"]): p for p in players}
        ordered: list[dict[str, Any]] = []
        if squads:
            for gpid in squads[0].get("member_ids") or []:
                if gpid in by_id:
                    ordered.append(by_id[gpid])
        for p in players:
            if p not in ordered:
                ordered.append(p)
        return [
            {
                "gameplayer_id": int(p["gameplayer_id"]),
                "player_level": int(p.get("level") or 30),
                "uniform_number": int(p.get("uniform_number") or (idx + 1)),
                "parameters": "",
            }
            for idx, p in enumerate(ordered[:18])
        ]

    def _cmd_set_myclub_coop_member_list(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        items: list[dict[str, Any]] = []
        for raw in req.get("member_list") or []:
            obj = unpackb(bytes(raw)) if isinstance(raw, (bytes, bytearray)) else raw
            if isinstance(obj, dict) and int(obj.get("gameplayer_id") or 0) > 0:
                items.append(
                    {
                        "gameplayer_id": int(obj["gameplayer_id"]),
                        "player_level": int(obj.get("player_level") or 30),
                        "uniform_number": len(items) + 1,
                        "parameters": str(obj.get("parameters") or ""),
                    }
                )
        if pid > 0:
            self.db.myclub_coop_members[pid] = items[:18]
        log.info("[%s] CMD_SET_MYCLUB_COOP_MEMBER_LIST pid=%d count=%d", session.peer, pid, len(items[:18]))
        return {}

    def _cmd_get_myclub_all_coop_member_list(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        member_pids = self._coop_myclub_member_pids(pid, req)
        seen: set[int] = set()
        packed: list[bytes] = []
        for m_pid in member_pids:
            for cand in self._get_player_coop_candidates(m_pid):
                gpid = int(cand["gameplayer_id"])
                if gpid <= 0 or gpid in seen:
                    continue
                seen.add(gpid)
                packed.append(packb({"gameplayer_id": gpid, "parameters": str(cand.get("parameters") or "")}))
                if len(packed) >= 54:
                    break
        return {"coop_memberlist": packed, "coop_memberlist_num": len(packed)}

    def _build_myclub_coop_squad(self, viewer_pid: int, member_pids: list[int]) -> dict[str, Any]:
        owner_pid = member_pids[0] if member_pids else viewer_pid
        prof = self.db.ensure_myclub_profile(owner_pid) if owner_pid > 0 else {}
        squads = self.db.list_myclub_squads(owner_pid) if owner_pid > 0 else []
        sq = squads[0] if squads else {}

        pools = {m_pid: self._get_player_coop_candidates(m_pid) for m_pid in member_pids}
        chosen: list[tuple[int, dict[str, Any]]] = []
        seen: set[int] = set()
        idx = 0
        while len(chosen) < 18 and idx < 18:
            added_any = False
            for m_pid in member_pids:
                pool = pools.get(m_pid) or []
                if idx < len(pool):
                    cand = pool[idx]
                    gpid = int(cand["gameplayer_id"])
                    if gpid > 0 and gpid not in seen:
                        seen.add(gpid)
                        chosen.append((m_pid, cand))
                        added_any = True
                        if len(chosen) >= 18:
                            break
            if not added_any:
                break
            idx += 1

        def _ovr(gpid: int) -> int:
            cat = self.db.get_catalog_player(gpid) if hasattr(self.db, "get_catalog_player") else None
            return int(cat.get("ovr") or 75) if isinstance(cat, dict) else 75

        team_members = [
            packb(
                {
                    "gameplayer_id": int(c["gameplayer_id"]),
                    "uniform_number": pos,
                    "player_level": int(c.get("player_level") or 30),
                    "parameters": str(c.get("parameters") or ""),
                }
            )
            for pos, (_, c) in enumerate(chosen, start=1)
        ]
        all_elected = [packb({"gameplayer_id": int(c["gameplayer_id"]), "overall": _ovr(int(c["gameplayer_id"]))}) for _, c in chosen]
        my_elected = [
            packb({"gameplayer_id": int(c["gameplayer_id"]), "overall": _ovr(int(c["gameplayer_id"]))})
            for m_pid, c in chosen
            if m_pid == viewer_pid
        ]
        gp_data = str(sq.get("gameplan_data") or "")
        team_data = packb(
            {
                "squad_id": int(sq.get("squad_id") or 1),
                "name": str(sq.get("name") or "myClub CO-OP"),
                "member_list": team_members,
                "member_num": len(team_members),
                "is_entry_compe": "NO",
                "coach_id_list": list(sq.get("coach_id_list") or [0, 0, 0]),
                "coach_unique_id_list": list(sq.get("coach_unique_id_list") or [0, 0, 0]),
                "gameplan_data_size": raw_gameplan_byte_size(gp_data),
                "gameplan_data": gp_data,
            }
        )
        my_team = packb(
            {
                "team_name": str(prof.get("team_name") or "myClub CO-OP"),
                "team_name_short": str(prof.get("team_name_short") or "COP"),
                "base_team_id": int(prof.get("base_team_id") or 101),
                "team_data": team_data,
                "team_name_commentary_id": 0xFFFF,
            }
        )
        return {
            "my_team": my_team,
            "elected_myplayerlist": my_elected,
            "elected_myplayerlist_num": len(my_elected),
            "all_elected_playerlist": all_elected,
        }

    def _cmd_get_myclub_confirm_coop_squad(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        member_pids = self._coop_myclub_member_pids(pid, req)
        return self._build_myclub_coop_squad(pid, member_pids)
