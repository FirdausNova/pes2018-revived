"""PES 2018 myClub Phase 2 EXP Trainers (Staff), Stamina Recovery & Boost handlers."""

from __future__ import annotations

from typing import Any

from ..msgpack_codec import unpackb
from ..myclub_store.constants import (
    DEFAULT_PLAYER_CONTRACT_COINS,
    DEFAULT_PLAYER_CONTRACT_GP,
    DEFAULT_PLAYER_SELL_GP,
)
from ..myclub_store.serializers import (
    pack_empty_training_result,
    pack_level_info,
    pack_myclub_coach,
    pack_myclub_player,
    pack_myclub_staff,
)
from .session import ClientSession


class MyClubTrainingHandlersMixin:
    """myClub Phase 2C handlers: EXP trainers, stamina recovery, and tactical/coach boosts.

    Expects on `self`: `self.db` (MyClubStoreMixin), `self._resolve_session_player`.
    """

    def _myclub_training_routes(self) -> dict[str, Any]:
        return {
            "CMD_GET_MYCLUB_STAFF_LIST": self._cmd_get_myclub_staff_list,
            "CMD_CREATE_MYCLUB_STAFF": self._cmd_create_myclub_staff,
            "CMD_USE_MYCLUB_STAFF": self._cmd_use_myclub_staff,
            "CMD_USE_MYCLUB_ITEM_RECOVERY": self._cmd_use_myclub_item_recovery,
            "CMD_USE_MYCLUB_TACTICAL_TRAINING": self._cmd_use_myclub_tactical_training,
            "CMD_USE_MYCLUB_ADAPTABILITY_RATE_ITEM": self._cmd_use_myclub_adaptability_rate_item,
            "CMD_USE_MYCLUB_MANAGEMENT_ITEM": self._cmd_use_myclub_management_item,
        }

    def _resolve_pid(self, session: ClientSession, req: dict[str, Any]) -> int:
        p = self._resolve_session_player(session, req)
        return p.pid if p else int(req.get("pid") or 0)

    def _cmd_get_myclub_staff_list(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_1418EF970
        pid = self._resolve_pid(session, req)
        rows = self.db.list_myclub_staff(pid) if pid > 0 else []
        packed = [pack_myclub_staff(r) for r in rows]
        return {"staff_list_num": len(packed), "staff_list": packed}

    def _cmd_create_myclub_staff(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_1418E7900
        pid = self._resolve_pid(session, req)
        infos: list[dict[str, Any]] = []
        for raw in req.get("player_info_list") or []:
            obj = unpackb(raw) if isinstance(raw, (bytes, bytearray)) else raw
            if isinstance(obj, dict):
                infos.append(obj)
        created = self.db.create_myclub_staff_from_players(pid, infos) if pid > 0 else []
        return {"staff_info_list": [pack_myclub_staff(r) for r in created]}

    def _cmd_use_myclub_staff(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_1418F6EB0 (note exact Konami key spelling: traning_result)
        pid = self._resolve_pid(session, req)
        raw_pi = req.get("player_info")
        pi = unpackb(raw_pi) if isinstance(raw_pi, (bytes, bytearray)) else (raw_pi if isinstance(raw_pi, dict) else {})
        gp_id = int(pi.get("gameplayer_id") or 0)
        staff_ids: list[int] = []
        for raw in req.get("staff_info_list") or []:
            obj = unpackb(raw) if isinstance(raw, (bytes, bytearray)) else raw
            if isinstance(obj, dict) and obj.get("id"):
                staff_ids.append(int(obj["id"]))
        res = self.db.use_myclub_staff_on_player(pid, gp_id, staff_ids) if pid > 0 else None
        if res is None:
            empty_li = pack_level_info(1, 30, 0, 120)
            return {
                "gameplayer_id": gp_id,
                "exp_added": 0,
                "exp_info_pre": empty_li,
                "exp_info_post": empty_li,
                "sell_gp": DEFAULT_PLAYER_SELL_GP,
                "contract_gp": DEFAULT_PLAYER_CONTRACT_GP,
                "contract_pes_point": DEFAULT_PLAYER_CONTRACT_COINS,
                "traning_result": [],
                "traning_result_num": 0,
            }
        pre_l, pre_lim, pre_exp, pre_next = res["pre"]
        post_l, post_lim, post_exp, post_next = res["post"]
        level_ups = max(0, post_l - pre_l)
        tr_list = [pack_empty_training_result() for _ in range(level_ups)]
        return {
            "gameplayer_id": gp_id,
            "exp_added": int(res["exp_added"]),
            "exp_info_pre": pack_level_info(pre_l, pre_lim, pre_exp, pre_next),
            "exp_info_post": pack_level_info(post_l, post_lim, post_exp, post_next),
            "sell_gp": DEFAULT_PLAYER_SELL_GP,
            "contract_gp": DEFAULT_PLAYER_CONTRACT_GP,
            "contract_pes_point": DEFAULT_PLAYER_CONTRACT_COINS,
            "traning_result": tr_list,
            "traning_result_num": len(tr_list),
        }

    def _cmd_use_myclub_item_recovery(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_1418DC0C0
        pid = self._resolve_pid(session, req)
        ids = [int(x) for x in (req.get("gameplayer_id_list") or [])]
        is_all = str(req.get("is_all") or "NO").upper() == "YES"
        use_coins = str(req.get("use_pes_point") or "NO").upper() == "YES"
        _ok, new_coins = self.db.recover_myclub_players(pid, ids, is_all=is_all, use_coins=use_coins)
        return {"pes_point": int(new_coins)}

    def _cmd_use_myclub_tactical_training(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_1419860A0
        pid = self._resolve_pid(session, req)
        cuid = int(req.get("coach_unique_id") or 0)
        cnt = int(req.get("use_count") or 1)
        _ok, players = self.db.apply_tactical_training(pid, cuid, use_count=cnt)
        return {"gameplayer_list": [pack_myclub_player(r) for r in players]}

    def _cmd_use_myclub_adaptability_rate_item(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_141977860
        pid = self._resolve_pid(session, req)
        cuid = int(req.get("coach_unique_id") or 0)
        cnt = int(req.get("use_count") or 1)
        updated = self.db.boost_coach_adaptability(pid, cuid, use_count=cnt)
        if updated is None:
            coaches = self.db.list_myclub_coaches(pid)
            updated = coaches[0] if coaches else {"coach_unique_id": cuid, "coach_id": 52, "contract_term": 25, "management": 420, "adaptability": 75, "adaptability_rate": 100000}
        return {"coach": pack_myclub_coach(updated)}

    def _cmd_use_myclub_management_item(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe sub_141982510
        pid = self._resolve_pid(session, req)
        cuid = int(req.get("coach_unique_id") or 0)
        cnt = int(req.get("use_count") or 1)
        updated = self.db.boost_coach_management(pid, cuid, use_count=cnt)
        if updated is None:
            coaches = self.db.list_myclub_coaches(pid)
            updated = coaches[0] if coaches else {"coach_unique_id": cuid, "coach_id": 52, "contract_term": 25, "management": 420, "adaptability": 75, "adaptability_rate": 100000}
        return {"coach": pack_myclub_coach(updated)}
