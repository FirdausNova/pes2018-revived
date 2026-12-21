"""PES 2018 myClub Phase 4e handlers: Achievements, Coach & Training Polish, Coin History & Wishlist."""

from __future__ import annotations

from typing import Any

from ..msgpack_codec import packb, unpackb
from ..myclub_store.serializers import pack_level_info, pack_myclub_present
from .session import ClientSession


def pack_myclub_achievement_list(rows: list[dict[str, Any]]) -> list[bytes]:
    """Serialize myclub_achievements rows matching CMD_GET_MYCLUB_ACHIEVEMENTLIST (0x14256B318)."""
    out: list[bytes] = []
    for r in rows:
        aid = int(r["achievement_id"])
        now = int(r.get("created_at") or 0)
        miles_packed = [
            packb(
                {
                    "target_value": int(target_v),
                    "present": pack_myclub_present(
                        {
                            "present_id": aid * 100 + idx,
                            "title": f"{r['title']} Lv.{idx}",
                            "item_type": "PES_POINT",
                            "amount": int(reward_coins),
                            "created_at": now,
                        }
                    ),
                }
            )
            for idx, (target_v, reward_coins) in enumerate(r["milestones"], start=1)
        ]
        out.append(
            packb(
                {
                    "achievement_category": str(r["category"]),
                    "milestone_list": miles_packed,
                    "milestone_list_num": len(miles_packed),
                    "received_all": "YES" if r["received_all"] else "NO",
                    "value": int(r["value"]),
                    "received_milestone_level": int(r["received_level"]),
                    "is_new": "YES" if r["is_new"] else "NO",
                }
            )
        )
    return out


class MyClubPolishHandlersMixin:
    """myClub Phase 4e polish handlers (Achievements, Coach Update, Training Item, Coins & Wishlist)."""

    def _myclub_polish_routes(self) -> dict[str, Any]:
        return {
            "CMD_RECV_MYCLUB_ACHIEVEMENT_BONUS": self._cmd_recv_myclub_achievement_bonus,
            "CMD_SEND_MYCLUB_READ_ACHIEVEMENTLIST": self._cmd_send_myclub_read_achievementlist,
            "CMD_SET_MYCLUB_ACHIEVEMENT": self._cmd_set_myclub_achievement,
            "CMD_SET_MYCLUB_WISHLIST_AT_TOP": self._cmd_set_myclub_wishlist_at_top,
            "CMD_UPDATE_MYCLUB_COACH_CONTRACT": self._cmd_update_myclub_coach_contract,
            "CMD_USE_MYCLUB_SPECIAL_TRAINING_COACH_ITEM": self._cmd_use_myclub_special_training_coach_item,
            "CMD_GET_MYCLUB_INCREASED_COINLIST": self._cmd_get_myclub_increased_coinlist,
        }

    def _polish_pid(self, session: ClientSession, req: dict[str, Any]) -> int:
        p = self._resolve_session_player(session, req)
        return p.pid if p else int(req.get("pid") or 0)

    def _cmd_recv_myclub_achievement_bonus(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe 0x14256E348: req achievement_category, is_all; resp recv_achievement_list
        pid = self._polish_pid(session, req)
        cat = str(req.get("achievement_category") or "")
        is_all = str(req.get("is_all") or "NO").strip().upper() in ("YES", "1", "TRUE")
        claimed = self.db.claim_myclub_achievements(pid, category=cat, claim_all=is_all) if pid > 0 else []
        packed = [
            packb(
                {
                    "achievement_category": str(c["category"]),
                    "achievement_bonus": packb(
                        {
                            "present": pack_myclub_present(
                                {
                                    "present_id": int(c["achievement_id"]) * 100 + int(c["received_level"]),
                                    "title": str(c["title"]),
                                    "item_type": str(c.get("item_type") or "PES_POINT"),
                                    "amount": int(c["amount"]),
                                    "created_at": int(c["created_at"]),
                                }
                            )
                        }
                    ),
                    "achievement_id": int(c["achievement_id"]),
                    "received_all": "YES" if c["received_all"] else "NO",
                    "received_milestone_level": int(c["received_level"]),
                }
            )
            for c in claimed
        ]
        return {"recv_achievement_list": packed}

    def _cmd_send_myclub_read_achievementlist(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe: req achievement_category_list; resp {}
        pid = self._polish_pid(session, req)
        cats = [str(c) for c in (req.get("achievement_category_list") or [])]
        if pid > 0:
            self.db.mark_myclub_achievements_read(pid, cats)
        return {}

    def _cmd_set_myclub_achievement(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe: req achievement_category; resp {}
        pid = self._polish_pid(session, req)
        cat = str(req.get("achievement_category") or "")
        if pid > 0 and cat:
            self.db.set_myclub_achievement(pid, cat, increment=1)
        return {}

    def _cmd_set_myclub_wishlist_at_top(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe: req wishlist_id; resp {}
        pid = self._polish_pid(session, req)
        wid = int(req.get("wishlist_id") or 0)
        if pid > 0 and wid > 0:
            self.db.set_myclub_auction_wish_top(pid, wid)
        return {}

    def _cmd_update_myclub_coach_contract(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe 0x142550CF8: req coach_unique_id; resp next_norma, contract_term
        pid = self._polish_pid(session, req)
        cid = int(req.get("coach_unique_id") or 0)
        if pid <= 0 or cid <= 0:
            return {"next_norma": 15, "contract_term": 25}
        return self.db.update_myclub_coach_contract(pid, cid)

    def _cmd_use_myclub_special_training_coach_item(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe 0x1425731B8: req gameplayer_id, use_item_list
        pid = self._polish_pid(session, req)
        gpid = int(req.get("gameplayer_id") or 0)
        use_items: list[tuple[str, int]] = []
        for entry in req.get("use_item_list") or []:
            obj = unpackb(entry) if isinstance(entry, (bytes, bytearray)) else entry
            if isinstance(obj, dict):
                use_items.append((str(obj.get("item_variation") or ""), int(obj.get("count") or 1)))
        res = self.db.use_myclub_special_training_item(pid, gpid, use_items) if (pid > 0 and gpid > 0) else {"ok": False}
        if not res.get("ok"):
            empty_lv = pack_level_info(1, 30, 0, 120)
            return {
                "exp_added": 0, "exp_info_pre": empty_lv, "exp_info_post": empty_lv,
                "sell_gp": 200, "contract_gp": 400, "contract_pes_point": 10,
                "traning_result": [], "traning_result_num": 0,
            }
        pre, post = res["pre"], res["post"]
        return {
            "exp_added": int(res["exp_added"]),
            "exp_info_pre": pack_level_info(*pre),
            "exp_info_post": pack_level_info(*post),
            "sell_gp": int(res["sell_gp"]),
            "contract_gp": int(res["contract_gp"]),
            "contract_pes_point": int(res["contract_pes_point"]),
            "traning_result": [],
            "traning_result_num": 0,
        }

    def _cmd_get_myclub_increased_coinlist(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe 0x142568648: req start_index; resp increased_pes_point_list, ...
        pid = self._polish_pid(session, req)
        start_index = max(0, int(req.get("start_index") or 0))
        data = (
            self.db.list_myclub_increased_coins(pid, start_index=start_index, limit=20)
            if pid > 0
            else {"entries": [], "total": 0, "pes_point_buy": 0, "pes_point_free": 0}
        )
        packed = [packb(e) for e in data["entries"]]
        return {
            "increased_pes_point_list": packed,
            "increased_pes_point_list_num": len(packed),
            "index": start_index,
            "pes_point_buy": int(data["pes_point_buy"]),
            "pes_point_free": int(data["pes_point_free"]),
            "increased_coin_list_total": int(data["total"]),
            "use_expiration_date": "NO",
        }
