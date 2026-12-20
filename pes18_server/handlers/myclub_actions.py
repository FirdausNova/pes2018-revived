"""PES 2018 myClub Phase 2 Squad, Contract, Release & Profile Settings handlers."""

from __future__ import annotations

from typing import Any

from ..msgpack_codec import packb, unpackb
from ..myclub_store.constants import EXTEND_SLOT_COINS, EXTEND_SLOT_GP
from ..myclub_store.serializers import (
    pack_level_info,
    pack_myclub_coach,
    pack_myclub_player,
    pack_myclub_squad,
)
from .session import ClientSession


class MyClubActionsHandlersMixin:
    """myClub Phase 2A/2B handlers: contracts, releases, squads, slots & settings.

    Expects on `self`: `self.db` (MyClubStoreMixin), `self._resolve_session_player`.
    """

    def _myclub_actions_routes(self) -> dict[str, Any]:
        return {
            "CMD_GET_MYCLUB_IS_FIRST_MEMBERLIST": self._cmd_get_myclub_is_first_memberlist,
            "CMD_GET_MYCLUB_GAMEPLAYER_EXPERIENCE": self._cmd_get_myclub_gameplayer_experience,
            "CMD_EXTEND_MYCLUB_GAMEPLAYER": self._cmd_extend_myclub_gameplayer,
            "CMD_EXTEND_MYCLUB_ITEM_GAMEPLAYER": self._cmd_extend_myclub_item_gameplayer,
            "CMD_EXTEND_MYCLUB_COACH": self._cmd_extend_myclub_coach,
            "CMD_SELL_MYCLUB_GAMEPLAYER": self._cmd_sell_myclub_gameplayer,
            "CMD_SELL_MYCLUB_COACH": self._cmd_sell_myclub_coach,
            "CMD_SET_MYCLUB_PROTECTED_ENABLE": self._cmd_set_myclub_protected_enable,
            "CMD_SET_MYCLUB_PROTECTED_DISABLE": self._cmd_set_myclub_protected_disable,
            "CMD_SET_MYCLUB_PLAYER_NUMBER_FIXATION": self._cmd_set_myclub_player_number_fixation,
            "CMD_CREATE_MYCLUB_SQUAD": self._cmd_create_myclub_squad,
            "CMD_COPY_MYCLUB_SQUAD": self._cmd_copy_myclub_squad,
            "CMD_DELETE_MYCLUB_SQUAD": self._cmd_delete_myclub_squad,
            "CMD_GET_MYCLUB_MAIN_SQUAD": self._cmd_get_myclub_main_squad,
            "CMD_SET_MYCLUB_SQUAD_COACH": self._cmd_set_myclub_squad_coach,
            "CMD_EXTEND_MYCLUB_TEAM_PLAYERMAX": self._cmd_extend_myclub_team_playermax,
            "CMD_EXTEND_MYCLUB_TEAM_SCOUTMAX": self._cmd_extend_myclub_team_scoutmax,
            "CMD_SET_MYCLUB_TEAM_NAME": self._cmd_set_myclub_team_name,
            "CMD_SET_MYCLUB_TEAM_BASE": self._cmd_set_myclub_team_base,
            "CMD_SET_MYCLUB_HOMETOWN": self._cmd_set_myclub_hometown,
        }

    def _pid(self, session: ClientSession, req: dict[str, Any]) -> int:
        p = self._resolve_session_player(session, req)
        return p.pid if p else int(req.get("pid") or 0)

    def _cmd_get_myclub_is_first_memberlist(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_141A96E20
        return {"is_first": "NO"}

    def _cmd_get_myclub_gameplayer_experience(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_1419D9540 (0x14257FC38..0x14257FD98)
        pid = self._pid(session, req)
        entries = self.db.get_myclub_last_match_experience(pid) if pid > 0 else []
        packed = [
            packb(
                {
                    "gameplayer_id": int(e["gameplayer_id"]),
                    "exp_match": int(e["exp_match"]),
                    "exp_info_prematch": pack_level_info(*e["pre"]),
                    "exp_info_postmatch": pack_level_info(*e["post"]),
                }
            )
            for e in entries
        ]
        return {"exp_list": packed, "exp_list_num": len(packed)}

    def _cmd_extend_myclub_gameplayer(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_14194C0D0
        pid = self._pid(session, req)
        ids = [int(x) for x in (req.get("gameplayer_id_list") or [])]
        use_coins = str(req.get("use_pes_point") or "NO").upper() == "YES"
        _ok, res = self.db.renew_myclub_players(pid, ids, use_coins=use_coins)
        return {
            "contract_term_list": [packb(e) for e in res["updated"]],
            "gp": int(res["gp"]),
            "pes_point": int(res["pes_point"]),
        }

    def _cmd_extend_myclub_item_gameplayer(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_141954A90
        pid = self._pid(session, req)
        gp_id = int(req.get("gameplayer_id") or 0)
        _ok, res = self.db.renew_myclub_player_with_ticket(pid, gp_id)
        return {
            "contract_term": packb(
                {"gameplayer_id": int(res["gameplayer_id"]), "contract_term": int(res["contract_term"])}
            ),
            "extend_ticket": int(res["extend_ticket"]),
        }

    def _cmd_extend_myclub_coach(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_141948210
        pid = self._pid(session, req)
        cuid = int(req.get("coach_unique_id") or 0)
        use_coins = str(req.get("use_pes_point") or "NO").upper() == "YES"
        _ok, res = self.db.renew_myclub_coach(pid, cuid, use_coins=use_coins)
        return {
            "contract_term": int(res["contract_term"]),
            "gp": int(res["gp"]),
            "pes_point": int(res["pes_point"]),
        }

    def _cmd_sell_myclub_gameplayer(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_1419759F0
        pid = self._pid(session, req)
        ids = [int(x) for x in (req.get("gameplayer_id_list") or [])]
        gain, gp = self.db.sell_myclub_players(pid, ids)
        return {"gain_gp": gain, "gp": gp}

    def _cmd_sell_myclub_coach(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_141970CB0
        pid = self._pid(session, req)
        cuid = int(req.get("coach_unique_id") or 0)
        gain, gp = self.db.sell_myclub_coach(pid, cuid)
        return {"gain_gp": gain, "gp": gp}

    def _cmd_set_myclub_protected_enable(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe enc 0x1419133E9
        pid = self._pid(session, req)
        ids = [int(x) for x in (req.get("gameplayer_id_list") or [])]
        if pid > 0:
            self.db.set_myclub_players_protected(pid, ids, True)
        return {}

    def _cmd_set_myclub_protected_disable(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe enc 0x141916749
        pid = self._pid(session, req)
        ids = [int(x) for x in (req.get("gameplayer_id_list") or [])]
        if pid > 0:
            self.db.set_myclub_players_protected(pid, ids, False)
        return {}

    def _cmd_set_myclub_player_number_fixation(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe enc 0x1418E2897
        pid = self._pid(session, req)
        entries: list[tuple[int, int]] = []
        for raw in req.get("player_number_list") or []:
            obj = unpackb(raw) if isinstance(raw, (bytes, bytearray)) else raw
            if isinstance(obj, dict):
                entries.append((int(obj.get("player_id") or 0), int(obj.get("number") or 0)))
        if pid > 0:
            self.db.set_myclub_player_numbers(pid, entries)
        return {}

    def _cmd_create_myclub_squad(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_1419200A0
        pid = self._pid(session, req)
        cuid = int(req.get("coach_unique_id") or 0)
        sq_id = self.db.create_myclub_squad(pid, cuid, str(req.get("name") or "New Squad"))
        return {"squad_id": sq_id}

    def _cmd_copy_myclub_squad(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_14192EEE0
        pid = self._pid(session, req)
        src_id = int(req.get("copy_squad_id") or 0)
        sq_id = self.db.copy_myclub_squad(pid, src_id, str(req.get("name") or "Squad Copy"))
        return {"squad_id": sq_id}

    def _cmd_delete_myclub_squad(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe enc 0x14193C209
        pid = self._pid(session, req)
        if pid > 0:
            self.db.delete_myclub_squad(pid, int(req.get("squad_id") or 0))
        return {}

    def _cmd_get_myclub_main_squad(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_1419D5450
        pid = self._pid(session, req)
        prof = self.db.ensure_myclub_profile(pid)
        squads = self.db.list_myclub_squads(pid)
        players = self.db.list_myclub_players(pid)
        coaches = self.db.list_myclub_coaches(pid)
        p_by_id = {int(r["gameplayer_id"]): r for r in players}
        main_id = int(prof["main_squad_id"])
        main_sq = next((s for s in squads if int(s["squad_id"]) == main_id), squads[0] if squads else {"squad_id": 1, "name": "Squad 1", "member_ids": [], "coach_id_list": [0, 0, 0], "coach_unique_id_list": [0, 0, 0], "gameplan_data": ""})
        member_ids = [int(x) for x in (main_sq.get("member_ids") or [])]
        sq_players = [p_by_id[gid] for gid in member_ids if gid in p_by_id][:18]
        c_by_uid = {int(c["coach_unique_id"]): c for c in coaches}
        sq_coaches = [c_by_uid[u] for u in (main_sq.get("coach_unique_id_list") or []) if u in c_by_uid][:3]
        if not sq_coaches and coaches:
            sq_coaches = [coaches[0]]
        packed_p = [pack_myclub_player(r) for r in sq_players]
        packed_c = [pack_myclub_coach(r) for r in sq_coaches]
        return {
            "squad": pack_myclub_squad(main_sq, p_by_id),
            "gameplayer_list": packed_p,
            "gameplayer_list_num": len(packed_p),
            "coach_list": packed_c,
            "coach_list_num": len(packed_c),
        }

    def _cmd_set_myclub_squad_coach(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe enc 0x1419A3252
        pid = self._pid(session, req)
        if pid > 0:
            self.db.set_myclub_squad_coach(
                pid,
                int(req.get("squad_id") or 0),
                int(req.get("coach_unique_id") or 0),
                int(req.get("tacticsPlanKind") or 0),
                str(req.get("gameplan_data") or ""),
            )
        return {}

    def _cmd_extend_myclub_team_playermax(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_14195BCA0
        pid = self._pid(session, req)
        use_coins = str(req.get("use_pes_point") or "NO").upper() == "YES"
        _ok, res = self.db.extend_myclub_slots(pid, "player", use_coins=use_coins)
        return {
            "gp": int(res["gp"]),
            "pes_point": int(res["pes_point"]),
            "gameplayer_list_max": int(res["slot_max"]),
            "next_extend_gp": EXTEND_SLOT_GP,
            "next_extend_pes_point": EXTEND_SLOT_COINS,
            "next_extend_discount_gp": 0,
            "next_extend_discount_pes_point": 0,
            "next_extend_discount_rate": 0,
        }

    def _cmd_extend_myclub_team_scoutmax(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_141964310
        pid = self._pid(session, req)
        use_coins = str(req.get("use_pes_point") or "NO").upper() == "YES"
        _ok, res = self.db.extend_myclub_slots(pid, "scout", use_coins=use_coins)
        return {
            "gp": int(res["gp"]),
            "pes_point": int(res["pes_point"]),
            "scout_max": int(res["slot_max"]),
            "next_extend_gp": EXTEND_SLOT_GP,
            "next_extend_pes_point": EXTEND_SLOT_COINS,
            "next_extend_discount_gp": 0,
            "next_extend_discount_pes_point": 0,
            "next_extend_discount_rate": 0,
        }

    def _cmd_set_myclub_team_name(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe enc 0x1419C7339
        pid = self._pid(session, req)
        if pid > 0:
            self.db.set_myclub_team_name(
                pid,
                str(req.get("team_name") or ""),
                str(req.get("team_name_short") or ""),
                int(req.get("team_name_commentary_id") or 0),
            )
        return {}

    def _cmd_set_myclub_team_base(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe enc 0x1419C3B79
        pid = self._pid(session, req)
        if pid > 0:
            self.db.set_myclub_team_base(pid, int(req.get("base_team_id") or 108))
        return {}

    def _cmd_set_myclub_hometown(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe enc 0x1419724A2
        pid = self._pid(session, req)
        raw_ht = req.get("home_town")
        ht = unpackb(raw_ht) if isinstance(raw_ht, (bytes, bytearray)) else (raw_ht if isinstance(raw_ht, dict) else {})
        if pid > 0:
            self.db.set_myclub_hometown(
                pid,
                int(ht.get("nation_id") or 0),
                str(ht.get("label") or ""),
                str(ht.get("name") or ""),
            )
        return {}
