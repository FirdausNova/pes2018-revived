"""PES 2018 myClub Phase 3C handlers: Scout Auction House (search, bid, watch/wish, reports)."""

from __future__ import annotations

from typing import Any

from ..msgpack_codec import packb, unpackb
from ..myclub_store.recruit_serializers import (
    pack_auction_info,
    pack_auction_price_rank_item,
    pack_auction_scout_detail,
    pack_auction_watch_update,
    pack_auction_wish_item,
)
from .session import ClientSession


def _pack_tender_user(pid: int, name: str) -> bytes:
    """Serialize one auction_tender_userlist entry (verified PES2018.exe sub_1419DB2E0)."""
    return packb(
        {
            "pid": int(pid),
            "npid": packb(
                {
                    "handler": packb({"data": "", "term": 0, "dummy": []}),
                    "opt": [],
                    "reserved": [],
                }
            ),
            "xuid": 0,
            "xuid_one": "",
            "psn_user_id": packb({"account_id": int(pid), "online_id": "", "is_valid_cache": "YES"}),
            "name": str(name),
        }
    )


class MyClubAuctionsHandlersMixin:
    """myClub Scout Auction House handlers (17 IDA-verified commands)."""

    def _myclub_auctions_routes(self) -> dict[str, Any]:
        return {
            "CMD_GET_MYCLUB_REFINE_SEARCH_AUCTION_LIST": self._cmd_get_myclub_refine_search_auction_list,
            "CMD_GET_MYCLUB_AUCTION_SCOUT_DETAIL": self._cmd_get_myclub_auction_scout_detail,
            "CMD_LEAVE_MYCLUB_AUCTION_SCOUT_DETAIL": self._cmd_leave_myclub_auction_scout_detail,
            "CMD_WATCH_MYCLUB_AUCTION_SCOUT_DETAIL": self._cmd_watch_myclub_auction_scout_detail,
            "CMD_TENDER_MYCLUB_AUCTION_SCOUT": self._cmd_tender_myclub_auction_scout,
            "CMD_TENDER_MYCLUB_AUCTION_SCOUT_FINALROUND_RESERVATION": self._cmd_tender_myclub_auction_finalround_res,
            "CMD_TENDER_MYCLUB_AUCTION_SCOUT_FINALROUND_RESERVATION_CANCEL": self._cmd_tender_myclub_auction_finalround_cancel,
            "CMD_GET_MYCLUB_AUCTION_WATCH_LIST": self._cmd_get_myclub_auction_watch_list,
            "CMD_ADD_MYCLUB_AUCTION_WATCH_LIST": self._cmd_add_myclub_auction_watch_list,
            "CMD_DELETE_MYCLUB_AUCTION_WATCH_LIST": self._cmd_delete_myclub_auction_watch_list,
            "CMD_GET_MYCLUB_AUCTION_WISH_LIST": self._cmd_get_myclub_auction_wish_list,
            "CMD_ADD_MYCLUB_AUCTION_WISH_LIST": self._cmd_add_myclub_auction_wish_list,
            "CMD_DELETE_MYCLUB_AUCTION_WISH_LIST": self._cmd_delete_myclub_auction_wish_list,
            "CMD_GET_MYCLUB_AUCTION_PRICE_RANKING": self._cmd_get_myclub_auction_price_ranking,
            "CMD_GET_MYCLUB_AUCTION_SCOUT_TENDER_USERINFOLIST": self._cmd_get_myclub_auction_tender_userinfolist,
            "CMD_GET_MYCLUB_AUCTION_SUCCESSFUL_BID_INFO": self._cmd_get_myclub_auction_successful_bid_info,
            "CMD_GET_MYCLUB_AUCTION_REPORT_LIST": self._cmd_get_myclub_auction_report_list,
        }

    def _auction_pid(self, session: ClientSession, req: dict[str, Any]) -> int:
        p = self._resolve_session_player(session, req)
        return p.pid if p else int(req.get("pid") or 0)

    def _cmd_get_myclub_refine_search_auction_list(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe enc sub_141921460 / dec sub_141922460
        pid = self._auction_pid(session, req)
        raw_f = req.get("refine_search_auction")
        filters = unpackb(raw_f) if isinstance(raw_f, (bytes, bytearray)) else (raw_f if isinstance(raw_f, dict) else {})
        start_index = int(req.get("start_index") or 0)
        items, total = self.db.search_myclub_auctions(pid, filters, start_index=start_index)
        return {
            "auction_info_list": [pack_auction_info(it) for it in items],
            "total_auction_info_list_num": int(total),
        }

    def _cmd_get_myclub_auction_scout_detail(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe dec sub_141925E70 / converter sub_140DE8FF0
        pid = self._auction_pid(session, req)
        prod_id = int(req.get("product_id") or 0)
        session.extra["auction_watch_product_id"] = prod_id
        detail = self.db.get_myclub_auction_detail(pid, prod_id)
        return {"auction_scout_detail": pack_auction_scout_detail(detail) if detail else b""}

    def _cmd_leave_myclub_auction_scout_detail(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe 0x142565348 (empty OK response)
        session.extra.pop("auction_watch_product_id", None)
        return {}

    def _cmd_watch_myclub_auction_scout_detail(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe dec sub_141937CB0
        pid = self._auction_pid(session, req)
        prod_id = int(req.get("product_id") or session.extra.get("auction_watch_product_id") or 0)
        detail = self.db.get_myclub_auction_detail(pid, prod_id) if prod_id > 0 else None
        return {"update_auction_scout_detail": pack_auction_watch_update(detail) if detail else b""}

    def _cmd_tender_myclub_auction_scout(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe enc sub_14195C800 / dec sub_14195CE60
        pid = self._auction_pid(session, req)
        prod_id = int(req.get("product_id") or 0)
        tender_gp = int(req.get("tender_gp") or 0)
        _ok, res = self.db.tender_myclub_auction(pid, prod_id, tender_gp)
        detail = res.get("detail")
        return {
            "auction_scout_detail": pack_auction_scout_detail(detail) if detail else b"",
            "gp": int(res["gp"]),
        }

    def _cmd_tender_myclub_auction_finalround_res(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe enc sub_1419C8340 / dec sub_1419C88E0
        pid = self._auction_pid(session, req)
        prod_id = int(req.get("product_id") or 0)
        tender_gp = int(req.get("tender_gp") or 0)
        _ok, res = self.db.reserve_myclub_auction_finalround(pid, prod_id, tender_gp)
        detail = res.get("detail")
        return {
            "auction_scout_detail": pack_auction_scout_detail(detail) if detail else b"",
            "gp": int(res["gp"]),
        }

    def _cmd_tender_myclub_auction_finalround_cancel(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe dec sub_1419CE3F0
        pid = self._auction_pid(session, req)
        prod_id = int(req.get("product_id") or 0)
        _ok, res = self.db.cancel_myclub_auction_finalround(pid, prod_id)
        detail = res.get("detail")
        return {
            "auction_scout_detail": pack_auction_scout_detail(detail) if detail else b"",
            "gp": int(res["gp"]),
            "gain_gp": int(res["gain_gp"]),
        }

    def _cmd_get_myclub_auction_watch_list(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe dec sub_14192AEB0
        pid = self._auction_pid(session, req)
        items = self.db.list_myclub_auction_watch(pid)
        return {
            "auction_info_list": [pack_auction_info(it) for it in items],
            "total_auction_info_list_num": len(items),
        }

    def _cmd_add_myclub_auction_watch_list(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe 0x142562598
        pid = self._auction_pid(session, req)
        prod_id = int(req.get("product_id") or 0)
        if pid > 0 and prod_id > 0:
            self.db.add_myclub_auction_watch(pid, prod_id)
        return {}

    def _cmd_delete_myclub_auction_watch_list(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe 0x142563C48
        pid = self._auction_pid(session, req)
        prod_id = int(req.get("product_id") or 0)
        del_all = str(req.get("is_all") or "NO").upper() == "YES"
        if pid > 0:
            self.db.delete_myclub_auction_watch(pid, prod_id, delete_all=del_all)
        return {}

    def _cmd_get_myclub_auction_wish_list(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe dec sub_1419B52F0
        pid = self._auction_pid(session, req)
        start_index = int(req.get("start_index") or 0)
        items, total = self.db.list_myclub_auction_wish(pid, start_index=start_index)
        return {
            "wish_info_list": [pack_auction_wish_item(it) for it in items],
            "total_wish_info_list_num": int(total),
        }

    def _cmd_add_myclub_auction_wish_list(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe 0x142575F98
        pid = self._auction_pid(session, req)
        raw_ag = req.get("agent")
        ag = unpackb(raw_ag) if isinstance(raw_ag, (bytes, bytearray)) else (raw_ag if isinstance(raw_ag, dict) else {})
        if pid > 0 and ag:
            self.db.add_myclub_auction_wish(
                pid,
                str(ag.get("skill") or "SPECIAL"),
                int(ag.get("grade") or 5),
                int(ag.get("team_id") or 0),
                int(ag.get("nation_id") or 0),
            )
        return {}

    def _cmd_delete_myclub_auction_wish_list(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe 0x142577238
        pid = self._auction_pid(session, req)
        raw_ag = req.get("agent")
        ag = unpackb(raw_ag) if isinstance(raw_ag, (bytes, bytearray)) else (raw_ag if isinstance(raw_ag, dict) else {})
        wl_id = int(ag.get("wishlist_id") or 0)
        if pid > 0 and wl_id > 0:
            self.db.delete_myclub_auction_wish(pid, wl_id)
        return {}

    def _cmd_get_myclub_auction_price_ranking(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe dec sub_1418EDEA0
        rows = self.db.list_myclub_auction_price_ranking()
        packed = [pack_auction_price_rank_item(r) for r in rows]
        return {
            "auction_price_ranking": packed,
            "auction_price_ranking_num": len(packed),
        }

    def _cmd_get_myclub_auction_tender_userinfolist(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe dec sub_1419DB2E0
        prod_id = int(req.get("product_id") or 0)
        users = self.db.list_myclub_auction_tender_users(prod_id)
        packed = [_pack_tender_user(u["pid"], u["name"]) for u in users]
        return {
            "auction_tender_userlist": packed,
            "auction_tender_userlist_num": len(packed),
        }

    def _cmd_get_myclub_auction_successful_bid_info(
        self, session: ClientSession, req: dict[str, Any]
    ) -> dict[str, Any]:
        # Verified in PES2018.exe dec sub_1418E4E30
        info = self.db.get_myclub_auction_successful_bid_info(
            str(req.get("agent_skill") or "SPECIAL"),
            int(req.get("grade") or 5),
            int(req.get("agent_skill_team") or 0),
            int(req.get("agent_skill_nation") or 0),
        )
        prices = [int(x) for x in info["prices"]]
        return {
            "auction_successful_bid_list": prices,
            "auction_successful_bid_list_num": len(prices),
            "best_bid_amount_price": int(info["best_price"]),
            "best_bid_amount_day": int(info["best_day"]),
            "average_bid_price": int(info["avg_price"]),
        }

    def _cmd_get_myclub_auction_report_list(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe dec sub_1419B9340
        pid = self._auction_pid(session, req)
        items = self.db.list_myclub_auction_reports(pid)
        return {
            "auction_report_list": [pack_auction_info(it) for it in items],
            "total_auction_report_list_num": len(items),
        }
