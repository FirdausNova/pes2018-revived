"""PES 2018 myClub Store (Coins Shop & Transaction lifecycle) TCP handlers.

Schemas verified directly against PES2018.exe .rdata & decoders:
  - CMD_CHECK_MYCLUB_STORE                (0x14255ABF8, sub_1419180B0)
  - CMD_GET_STORE_PRODUCT_LIST            (0x1425B9E48, sub_141B04040)
  - CMD_GET_STORE_TRANSACTION_STATE       (0x1425BA3A4, sub_141B05950)
  - CMD_START_STORE_TRANSACTION           (0x1425BA6B8, sub_141B0627E)
  - CMD_END_STORE_TRANSACTION             (0x1425B9968, sub_141B022DE)
  - CMD_ROLLBACK_STORE_TRANSACTION        (0x1425BBCC8, sub_141B0B02E)
  - CMD_SEND_STORE_TRANSACTION_ERROR_INFO (0x1425BAAC8, sub_141B073DE)
"""

from __future__ import annotations

import logging
import time
from typing import Any

from ..config import RESULT_SERVICE_UNAVAILABLE
from ..msgpack_codec import packb
from .session import ClientSession

log = logging.getLogger("pes18.myclub.store")

# Classic PES 2018 myClub Coin packs (base + bonus = total_point)
STORE_COIN_PRODUCTS: tuple[dict[str, Any], ...] = (
    {"product_id": 101, "base_point": 100, "bonus_point": 0, "total_point": 100, "steam_item_id": 101, "price_cents": 99},
    {"product_id": 102, "base_point": 250, "bonus_point": 0, "total_point": 250, "steam_item_id": 102, "price_cents": 249},
    {"product_id": 103, "base_point": 500, "bonus_point": 0, "total_point": 500, "steam_item_id": 103, "price_cents": 499},
    {"product_id": 104, "base_point": 1000, "bonus_point": 50, "total_point": 1050, "steam_item_id": 104, "price_cents": 999},
    {"product_id": 105, "base_point": 2000, "bonus_point": 150, "total_point": 2150, "steam_item_id": 105, "price_cents": 1999},
    {"product_id": 106, "base_point": 5000, "bonus_point": 800, "total_point": 5800, "steam_item_id": 106, "price_cents": 4999},
)
STORE_PRODUCTS_BY_ID: dict[int, dict[str, Any]] = {int(p["product_id"]): p for p in STORE_COIN_PRODUCTS}
STORE_PRODUCTS_BY_STEAM_ID: dict[int, dict[str, Any]] = {int(p["steam_item_id"]): p for p in STORE_COIN_PRODUCTS}


def pack_store_product(prod: dict[str, Any], *, purchasable: bool = True) -> bytes:
    pid = int(prod["product_id"])
    return packb(
        {
            "product_id": pid,
            "psn_product_id": f"PES18_MYCLUB_COIN_{pid}",
            "psn_entitlement_id": f"PES18_ENT_{pid}",
            "live_offer_id": f"offer_{pid}",
            "live_asset_id": f"asset_{pid}",
            "live_product_id": f"live_{pid}",
            "total_point": int(prod["total_point"]),
            "base_point": int(prod["base_point"]),
            "bonus_point": int(prod["bonus_point"]),
            "is_purchasable": "YES" if purchasable else "NO",
            "steam_item_id": int(prod["steam_item_id"]),
            "steam_dlc_id": 0,
            "is_consumable": "YES",
        }
    )


def credit_store_product_coins(db: Any, pid: int, product_id: int, tx_ref: str) -> int:
    """Atomically & idempotently credit myClub Coins for a completed store purchase."""
    pid = int(pid)
    prod = STORE_PRODUCTS_BY_ID.get(int(product_id)) or STORE_PRODUCTS_BY_STEAM_ID.get(int(product_id))
    if pid <= 0 or prod is None:
        return 0
    coins = int(prod["total_point"])
    reason = f"store_purchase:p{int(prod['product_id'])}:{tx_ref}"
    now = int(time.time())
    db.ensure_myclub_profile(pid)
    with db._conn:
        dup = db._conn.execute(
            "SELECT 1 FROM myclub_economy_ledger WHERE pid = ? AND reason = ?",
            (pid, reason),
        ).fetchone()
        if dup is not None:
            return 0
        row = db._conn.execute("SELECT pes_point FROM myclub_profiles WHERE pid = ?", (pid,)).fetchone()
        new_coins = int(row["pes_point"]) + coins
        db._conn.execute(
            "UPDATE myclub_profiles SET pes_point = ?, updated_at = ? WHERE pid = ?",
            (new_coins, now, pid),
        )
        db._conn.execute(
            "INSERT INTO myclub_economy_ledger (pid, delta_gp, delta_coins, reason, created_at) VALUES (?, 0, ?, ?, ?)",
            (pid, coins, reason, now),
        )
    return coins


class MyClubStoreShopMixin:
    """myClub Store catalog & transaction lifecycle TCP handlers."""

    def _myclub_store_shop_routes(self) -> dict[str, Any]:
        return {
            "CMD_CHECK_MYCLUB_STORE": self._cmd_check_myclub_store,
            "CMD_GET_STORE_PRODUCT_LIST": self._cmd_get_store_product_list,
            "CMD_GET_STORE_TRANSACTION_STATE": self._cmd_get_store_transaction_state,
            "CMD_START_STORE_TRANSACTION": self._cmd_start_store_transaction,
            "CMD_END_STORE_TRANSACTION": self._cmd_end_store_transaction,
            "CMD_ROLLBACK_STORE_TRANSACTION": self._cmd_rollback_store_transaction,
            "CMD_SEND_STORE_TRANSACTION_ERROR_INFO": self._cmd_send_store_transaction_error_info,
        }

    def _store_purchase_enabled(self) -> bool:
        return bool(getattr(getattr(self, "cfg", None), "store_purchase_enabled", False))

    def _cmd_check_myclub_store(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe 0x14255ABF8: resp is_enable ("YES"/"NO")
        return {"is_enable": "YES" if self._store_purchase_enabled() else "NO"}

    def _cmd_get_store_product_list(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe sub_141B04040 (0x1425B9CD0..0x1425B9E48)
        enabled = self._store_purchase_enabled()
        packed = [pack_store_product(p, purchasable=enabled) for p in STORE_COIN_PRODUCTS]
        return {"product_list_num": len(packed), "product_list": packed}

    def _cmd_get_store_transaction_state(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe sub_141B05950 (0x1425BA3A4..0x1425BA460)
        tx = session.extra.get("store_tx") if self._store_purchase_enabled() else None
        if not isinstance(tx, dict):
            return {
                "state": "NONE",
                "product_id": 0,
                "use_num": 0,
                "possession_num": 0,
                "live_transaction_id": "",
                "transaction_id": 0,
                "used_present_product_id_list_num": 0,
                "used_present_product_id_list": [],
                "steam_order_id": 0,
            }
        return {
            "state": str(tx.get("state") or "PROGRESS"),
            "product_id": int(tx.get("product_id") or 0),
            "use_num": int(tx.get("use_num") or 0),
            "possession_num": int(tx.get("possession_num") or 0),
            "live_transaction_id": str(tx.get("live_transaction_id") or ""),
            "transaction_id": int(tx.get("transaction_id") or 0),
            "used_present_product_id_list_num": 0,
            "used_present_product_id_list": [],
            "steam_order_id": int(tx.get("steam_order_id") or 0),
        }

    def _cmd_start_store_transaction(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe 0x1425BA6B8..0x1425BA880: resp transaction_id
        if not self._store_purchase_enabled():
            log.warning("[%s] CMD_START_STORE_TRANSACTION rejected (store_purchase_enabled=False)", session.peer)
            return {"result": RESULT_SERVICE_UNAVAILABLE, "transaction_id": 0}
        tx_id = int(time.time() * 1000) & 0x7FFFFFFF
        tx = {
            "state": "PROGRESS",
            "transaction_id": tx_id,
            "product_id": int(req.get("product_id") or 0),
            "use_num": int(req.get("use_num") or 1),
            "possession_num": int(req.get("possession_num") or 0),
            "live_transaction_id": str(req.get("live_transaction_id") or ""),
            "steam_order_id": int(req.get("steam_order_id") or 0),
        }
        session.extra["store_tx"] = tx
        log.info("[%s] CMD_START_STORE_TRANSACTION product_id=%d tx_id=%d", session.peer, tx["product_id"], tx_id)
        return {"transaction_id": tx_id}

    def _cmd_end_store_transaction(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe 0x1425B9968: req product_id, transaction_id; resp {}
        tx = session.extra.pop("store_tx", None)
        if not self._store_purchase_enabled():
            log.warning("[%s] CMD_END_STORE_TRANSACTION rejected (store_purchase_enabled=False)", session.peer)
            return {"result": RESULT_SERVICE_UNAVAILABLE}
        p = self._resolve_session_player(session, req)
        pid = p.pid if p else int(req.get("pid") or 0)
        product_id = int(req.get("product_id") or (tx["product_id"] if isinstance(tx, dict) else 0))
        tx_id = int(req.get("transaction_id") or (tx["transaction_id"] if isinstance(tx, dict) else int(time.time())))
        added = credit_store_product_coins(self.db, pid, product_id, f"tcp_{tx_id}")
        log.info("[%s] CMD_END_STORE_TRANSACTION pid=%d product_id=%d tx_id=%d +%d Coins", session.peer, pid, product_id, tx_id, added)
        return {}

    def _cmd_rollback_store_transaction(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe 0x1425BBCC8: req transaction_id; resp {}
        tx_id = int(req.get("transaction_id") or 0)
        session.extra.pop("store_tx", None)
        log.info("[%s] CMD_ROLLBACK_STORE_TRANSACTION tx_id=%d", session.peer, tx_id)
        return {}

    def _cmd_send_store_transaction_error_info(self, session: ClientSession, req: dict[str, Any]) -> dict[str, Any]:
        # Verified in PES2018.exe 0x1425BAAC8: req error_code, transaction_id, product_id; resp {}
        log.info(
            "[%s] CMD_SEND_STORE_TRANSACTION_ERROR_INFO err=%r product_id=%r tx_id=%r",
            session.peer, req.get("error_code"), req.get("product_id"), req.get("transaction_id"),
        )
        return {}
