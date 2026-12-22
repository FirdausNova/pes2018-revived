"""PES 2018 myClub CO-OP squad assembly handlers.

Verified PES 2018 protocol schemas (IDA Pro Hex-Rays):
  - CMD_GET_MYCLUB_ALL_COOP_MEMBER_LIST : sub_141AAB950 / sub_140EEB6C0 / sub_140F0DBE0
      resp: coop_memberlist[{pid, gameplayer_id, parameters}], coop_memberlist_num
      CRITICAL: sub_140F0DBE0 switches strictly on coop_memberlist_num in {18, 36, 54}
      (18 per human teammate, 1..3 humans). Any other count leaves max_bucket=3 and
      overflows the 54-slot stack buffer v169 -> immediate client crash!
      Cross-teammate duplicate skipping is handled client-side inside sub_140F0DBE0.
  - CMD_SET_MYCLUB_COOP_MEMBER_LIST     : sub_140EB2B70 / 0x14257BAE8
      req: member_list[{pid, gameplayer_id, parameters}], member_list_num
      Called by host AFTER sub_140F0DBE0 finishes local 18-man election (parameters="NotImplement").
  - CMD_GET_MYCLUB_CONFIRM_COOP_SQUAD   : sub_141AB0FF0 / 0x1425A9CC0
      resp: my_team, elected_myplayerlist, elected_myplayerlist_num, all_elected_playerlist
"""

from __future__ import annotations

import logging
from typing import Any

from ..msgpack_codec import packb, unpackb
from ..myclub_store.constants import STARTER_GK_IDS, STARTER_OUTFIELD_IDS
from ..myclub_store.player_params import get_player_params_csv
from ..myclub_store.recruit_catalog import get_player_default_ovr
from ..myclub_store.serializers import raw_gameplan_byte_size
from .session import ClientSession

log = logging.getLogger("pes18.handlers")

_FALLBACK_POOL: tuple[int, ...] = STARTER_GK_IDS + STARTER_OUTFIELD_IDS


def _clean_coop_params(raw: Any) -> str:
    s = str(raw or "").strip()
    return "" if not s or s.lower() == "notimplement" else s


class MyClubCoopHandlersMixin:
    """myClub CO-OP 18-man squad election & confirmation handlers."""

    def _myclub_coop_routes(self) -> dict[str, Any]:
        return {
            "CMD_SET_MYCLUB_COOP_MEMBER_LIST": self._cmd_set_myclub_coop_member_list,
            "CMD_GET_MYCLUB_ALL_COOP_MEMBER_LIST": self._cmd_get_myclub_all_coop_member_list,
            "CMD_GET_MYCLUB_CONFIRM_COOP_SQUAD": self._cmd_get_myclub_confirm_coop_squad,
        }

    def _coop_myclub_room_key(self, pid: int, member_pids: list[int] | None = None) -> int:
        coop_rm = self.db.get_coop_room_for_player(pid)
        if coop_rm is not None:
            return int(coop_rm.room_id)
        vrm = self.db.get_room_for_player(pid)
        if vrm is not None:
            return -int(vrm.room_id)
        if member_pids:
            return int(member_pids[0])
        return int(pid)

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
        return pids[:3]

    def _select_active_squad(self, pid: int) -> dict[str, Any]:
        if pid <= 0:
            return {}
        prof = self.db.ensure_myclub_profile(pid)
        squads = self.db.list_myclub_squads(pid)
        if not squads:
            return {}
        main_id = int(prof.get("main_squad_id") or 0)
        for sq in squads:
            if int(sq.get("squad_id") or 0) == main_id:
                return sq
        return squads[0]

    def _get_player_coop_candidates(self, pid: int) -> list[dict[str, Any]]:
        """Return EXACTLY 18 distinct valid candidates for a single teammate (sub_140F0DBE0 requirement)."""
        players = self.db.list_myclub_players(pid) if pid > 0 else []
        by_id = {int(p["gameplayer_id"]): p for p in players if int(p.get("gameplayer_id") or 0) > 0}
        sq = self._select_active_squad(pid)

        ordered: list[dict[str, Any]] = []
        seen_ids: set[int] = set()

        def _append_player(gpid: int, p_row: dict[str, Any] | None = None, params: str = "") -> None:
            if gpid <= 0 or gpid in seen_ids or len(ordered) >= 18:
                return
            seen_ids.add(gpid)
            ordered.append(
                {
                    "pid": int(pid),
                    "gameplayer_id": int(gpid),
                    "player_level": int((p_row or {}).get("level") or 30),
                    "uniform_number": int((p_row or {}).get("uniform_number") or (len(ordered) + 1)),
                    "parameters": _clean_coop_params(params),
                }
            )

        for gpid in sq.get("member_ids") or []:
            igpid = int(gpid or 0)
            if igpid in by_id:
                _append_player(igpid, by_id[igpid])
        for p in players:
            _append_player(int(p.get("gameplayer_id") or 0), p)
        for gpid in _FALLBACK_POOL:
            if len(ordered) >= 18:
                break
            _append_player(int(gpid))
        return ordered[:18]

    def _cmd_set_myclub_coop_member_list(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        member_pids = self._coop_myclub_member_pids(pid, req)
        level_by_key: dict[tuple[int, int], int] = {}
        for m_pid in member_pids or ([pid] if pid > 0 else []):
            for p in self.db.list_myclub_players(m_pid):
                level_by_key[(int(m_pid), int(p["gameplayer_id"]))] = int(p.get("level") or 30)

        items: list[dict[str, Any]] = []
        for raw in req.get("member_list") or []:
            obj = unpackb(bytes(raw)) if isinstance(raw, (bytes, bytearray)) else raw
            if not isinstance(obj, dict):
                continue
            gpid = int(obj.get("gameplayer_id") or 0)
            if gpid <= 0:
                continue
            owner_pid = int(obj.get("pid") or pid or 0)
            lvl = int(obj.get("player_level") or level_by_key.get((owner_pid, gpid), 30))
            items.append(
                {
                    "pid": owner_pid,
                    "gameplayer_id": gpid,
                    "player_level": lvl,
                    "uniform_number": len(items) + 1,
                    "parameters": _clean_coop_params(obj.get("parameters")),
                }
            )
        if items:
            room_key = self._coop_myclub_room_key(pid, member_pids)
            self.db.myclub_coop_elected[room_key] = items[:18]
        log.info(
            "[%s] CMD_SET_MYCLUB_COOP_MEMBER_LIST pid=%d room_key=%d count=%d",
            session.peer,
            pid,
            self._coop_myclub_room_key(pid, member_pids),
            len(items[:18]),
        )
        return {}

    def _cmd_get_myclub_all_coop_member_list(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        pid = self._resolve_coop_pid(session, req)
        member_pids = self._coop_myclub_member_pids(pid, req)
        # sub_140F0DBE0 requires EXACTLY 18 entries per human player (18 / 36 / 54 total)
        # with each item carrying {pid, gameplayer_id, parameters}. Do NOT deduplicate across teammates!
        packed: list[bytes] = []
        for m_pid in member_pids[:3]:
            for cand in self._get_player_coop_candidates(m_pid):
                packed.append(
                    packb(
                        {
                            "pid": int(m_pid),
                            "gameplayer_id": int(cand["gameplayer_id"]),
                            "parameters": _clean_coop_params(cand.get("parameters")),
                        }
                    )
                )
        log.info(
            "[%s] CMD_GET_MYCLUB_ALL_COOP_MEMBER_LIST pid=%d members=%s count=%d",
            session.peer,
            pid,
            member_pids[:3],
            len(packed),
        )
        return {"coop_memberlist": packed, "coop_memberlist_num": len(packed)}

    def _elect_coop_squad_entries(self, member_pids: list[int], room_key: int) -> list[tuple[int, dict[str, Any]]]:
        elected = self.db.myclub_coop_elected.get(room_key)
        if elected and len(elected) == 18:
            return [(int(c.get("pid") or (member_pids[0] if member_pids else 0)), c) for c in elected]

        pools = {m_pid: self._get_player_coop_candidates(m_pid) for m_pid in member_pids}
        chosen: list[tuple[int, dict[str, Any]]] = []
        seen: set[int] = set()
        for idx in range(18):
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
                            return chosen
            if not added_any:
                break
        return chosen

    def _build_myclub_coop_squad(self, viewer_pid: int, member_pids: list[int]) -> dict[str, Any]:
        owner_pid = member_pids[0] if member_pids else viewer_pid
        prof = self.db.ensure_myclub_profile(owner_pid) if owner_pid > 0 else {}
        sq = self._select_active_squad(owner_pid)
        room_key = self._coop_myclub_room_key(viewer_pid or owner_pid, member_pids)
        chosen = self._elect_coop_squad_entries(member_pids, room_key)

        def _ovr(gpid: int) -> int:
            return int(get_player_default_ovr(gpid) or 75)

        team_members = [
            packb(
                {
                    "gameplayer_id": int(c["gameplayer_id"]),
                    "uniform_number": pos,
                    "player_level": int(c.get("player_level") or 30),
                    "parameters": _clean_coop_params(c.get("parameters"))
                    or get_player_params_csv(
                        int(c["gameplayer_id"]),
                        fallback_pos=0 if int(c["gameplayer_id"]) in STARTER_GK_IDS else 5,
                        fallback_ovr=_ovr(int(c["gameplayer_id"])),
                    ),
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
