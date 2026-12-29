"""HTTP endpoints for PES 2018 Steam Store MicroTxn & Store Link.

Verified directly against PES2018.exe .rdata & URL table (sub_1402BEB20):
  - STEAM_ITEM_LIST    (0x142548B98) -> /pes18/steam_item_list
  - STEAM_STORE_START  (CMD_START_STEAM_STORE, 0x1425BAFE0) -> /pes18/steam_store_start
  - STEAM_STORE_END    (CMD_END_STEAM_STORE,   0x1425BB460) -> /pes18/steam_store_end
  - STEAM_STORE_STATE  (CMD_GET_STEAM_STORE_STATE, 0x1425BB8D0) -> /pes18/steam_store_state
  - STORELINK          (CMD_GET_STORELINK,     0x1425AB290) -> /pes18/storelink
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from ..config import RESULT_OK, RESULT_SERVICE_UNAVAILABLE
from ..handlers.myclub_store_shop import STORE_COIN_PRODUCTS, credit_store_product_coins

log = logging.getLogger("pes18.http.store")


def _safe_int(raw: Any, default: int = 0) -> int:
    try:
        return int(raw or default)
    except (TypeError, ValueError):
        return default


class StoreHttpHandlersMixin:
    """Steam MicroTxn & StoreLink HTTP handlers mixed into Pes18HttpServer."""

    def _store_msgid_routes(self) -> dict[str, Any]:
        return {
            "CMD_START_STEAM_STORE": self._handle_steam_store_start,
            "CMD_END_STEAM_STORE": self._handle_steam_store_end,
            "CMD_GET_STEAM_STORE_STATE": self._handle_steam_store_state,
            "CMD_GET_STORELINK": self._handle_storelink,
        }

    def _store_suffix_routes(self) -> tuple[tuple[str, Any], ...]:
        return (
            ("/steam_item_list", self._handle_steam_item_list),
            ("/steam_store_start", self._handle_steam_store_start),
            ("/steam_store_end", self._handle_steam_store_end),
            ("/steam_store_state", self._handle_steam_store_state),
            ("/storelink", self._handle_storelink),
        )

    def _store_purchase_enabled(self) -> bool:
        return bool(getattr(getattr(self, "cfg", None), "store_purchase_enabled", False))

    def _steam_order_map(self) -> dict[int, dict[str, Any]]:
        orders = getattr(self, "_steam_orders", None)
        if orders is None:
            orders = {}
            self._steam_orders = orders
        return orders

    def _handle_steam_item_list(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        rqid = _safe_int(params.get("rqid"))
        items = (
            [
                {
                    "itemid": int(p["steam_item_id"]),
                    "product_id": int(p["product_id"]),
                    "total_point": int(p["total_point"]),
                    "base_point": int(p["base_point"]),
                    "bonus_point": int(p["bonus_point"]),
                    "price": int(p["price_cents"]),
                    "currency": "USD",
                    "name": f"{int(p['total_point'])} myClub Coins",
                }
                for p in STORE_COIN_PRODUCTS
            ]
            if self._store_purchase_enabled()
            else []
        )
        resp = {
            "msgid": str(params.get("msgid") or "STEAM_ITEM_LIST"),
            "rqid": rqid,
            "result": RESULT_OK,
            "item_list": items,
        }
        return 200, "application/json", json.dumps(resp).encode("utf-8")

    def _handle_steam_store_start(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        # Verified in PES2018.exe 0x1425BAFE0 (decoder 0x141b093d0):
        # req pid, itemid, steamid, language; resp {msgid, rqid, result, orderid}
        rqid = _safe_int(params.get("rqid"))
        pid = _safe_int(params.get("pid"))
        itemid = _safe_int(params.get("itemid"))
        if not self._store_purchase_enabled():
            log.warning("HTTP CMD_START_STEAM_STORE rejected (store_purchase_enabled=False) pid=%d itemid=%d", pid, itemid)
            resp = {
                "msgid": "CMD_START_STEAM_STORE",
                "rqid": rqid,
                "result": RESULT_SERVICE_UNAVAILABLE,
                "orderid": 0,
            }
            return 200, "application/json", json.dumps(resp).encode("utf-8")
        orders = self._steam_order_map()
        order_id = int(time.time() * 1000) & 0x7FFFFFFF
        while order_id in orders:
            order_id += 1
        orders[order_id] = {"pid": pid, "itemid": itemid, "state": "IN_PROGRESS", "created_at": int(time.time())}
        log.info("HTTP CMD_START_STEAM_STORE pid=%d itemid=%d -> orderid=%d", pid, itemid, order_id)
        resp = {
            "msgid": "CMD_START_STEAM_STORE",
            "rqid": rqid,
            "result": RESULT_OK,
            "orderid": order_id,
        }
        return 200, "application/json", json.dumps(resp).encode("utf-8")

    def _handle_steam_store_end(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        # Verified in PES2018.exe 0x1425BB460: req orderid, itemid, pid; resp {msgid, rqid, result}
        rqid = _safe_int(params.get("rqid"))
        order_id = _safe_int(params.get("orderid"))
        orders = self._steam_order_map()
        rec = orders.get(order_id) or {}
        pid = _safe_int(params.get("pid"), _safe_int(rec.get("pid")))
        itemid = _safe_int(params.get("itemid"), _safe_int(rec.get("itemid")))
        if not self._store_purchase_enabled():
            log.warning(
                "HTTP CMD_END_STEAM_STORE rejected (store_purchase_enabled=False) pid=%d orderid=%d itemid=%d",
                pid,
                order_id,
                itemid,
            )
            resp = {"msgid": "CMD_END_STEAM_STORE", "rqid": rqid, "result": RESULT_SERVICE_UNAVAILABLE}
            return 200, "application/json", json.dumps(resp).encode("utf-8")
        db = getattr(self, "db", None)
        added = credit_store_product_coins(db, pid, itemid, f"steam_{order_id}") if db is not None else 0
        if order_id > 0:
            orders[order_id] = {"pid": pid, "itemid": itemid, "state": "COMPLETED", "updated_at": int(time.time())}
        log.info("HTTP CMD_END_STEAM_STORE pid=%d orderid=%d itemid=%d +%d Coins", pid, order_id, itemid, added)
        resp = {"msgid": "CMD_END_STEAM_STORE", "rqid": rqid, "result": RESULT_OK}
        return 200, "application/json", json.dumps(resp).encode("utf-8")

    def _handle_steam_store_state(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        # Verified in PES2018.exe 0x1425BB8D0: req orderid, pid; resp {msgid, rqid, result, state}
        rqid = _safe_int(params.get("rqid"))
        order_id = _safe_int(params.get("orderid"))
        rec = self._steam_order_map().get(order_id) if self._store_purchase_enabled() else None
        state = str(rec["state"]) if rec else "NONE"
        resp = {
            "msgid": "CMD_GET_STEAM_STORE_STATE",
            "rqid": rqid,
            "result": RESULT_OK,
            "state": state,
        }
        return 200, "application/json", json.dumps(resp).encode("utf-8")

    def _handle_storelink(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        # Verified in PES2018.exe 0x1425AB290: req region; resp {msgid, rqid, result, storelinkinfo}
        rqid = _safe_int(params.get("rqid"))
        resp = {
            "msgid": "CMD_GET_STORELINK",
            "rqid": rqid,
            "result": RESULT_OK,
            "storelinkinfo": "",
        }
        return 200, "application/json", json.dumps(resp).encode("utf-8")
