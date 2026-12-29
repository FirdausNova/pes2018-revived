"""Tests for server.store_purchase_enabled guard across HTTP and TCP store endpoints."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from pes18_server.config import RESULT_OK, RESULT_SERVICE_UNAVAILABLE, ServerConfig
from pes18_server.database import Database
from pes18_server.handlers import CommandDispatcher
from pes18_server.handlers.session import ClientSession
from pes18_server.httpd.http_server import Pes18HttpServer
from pes18_server.msgpack_codec import unpackb


class StorePurchaseGuardTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test.db"
        self.cfg = ServerConfig(db_path=str(self.db_path), dlc_dir=str(Path(self._tmp.name) / "dlc"))
        self.db = Database(self.db_path)
        self.dispatcher = CommandDispatcher(self.cfg, self.db)
        self.http = Pes18HttpServer(self.cfg, self.db)
        self.session = ClientSession(peer="127.0.0.1:41001")
        acct = self.db.get_or_create_account("store_user")
        _, player = self.db.create_player(acct, "StoreTester")
        assert not isinstance(player, str)
        self.session.account_id = acct
        self.pid = player.pid
        self.session.current_pid = self.pid
        self.db.ensure_myclub_profile(self.pid)

    def tearDown(self) -> None:
        self.dispatcher.close()
        self.db.close()
        self._tmp.cleanup()

    def _coins(self) -> int:
        return int(self.db.ensure_myclub_profile(self.pid)["pes_point"])

    def _ledger_store_count(self) -> int:
        row = self.db._conn.execute(
            "SELECT COUNT(*) AS c FROM myclub_economy_ledger WHERE pid = ? AND reason LIKE 'store_purchase:%'",
            (self.pid,),
        ).fetchone()
        return int(row["c"])

    def test_config_default_and_load(self) -> None:
        self.assertFalse(ServerConfig().store_purchase_enabled)

        cfg_omitted = Path(self._tmp.name) / "omitted.json"
        cfg_omitted.write_text(json.dumps({"server": {}, "game": {}}), encoding="utf-8")
        self.assertFalse(ServerConfig.load(cfg_omitted).store_purchase_enabled)

        cfg_enabled = Path(self._tmp.name) / "enabled.json"
        cfg_enabled.write_text(json.dumps({"server": {"store_purchase_enabled": True}, "game": {}}), encoding="utf-8")
        self.assertTrue(ServerConfig.load(cfg_enabled).store_purchase_enabled)

        example_path = Path(__file__).resolve().parents[1] / "config.example.json"
        self.assertFalse(ServerConfig.load(example_path).store_purchase_enabled)

    def test_http_steam_store_disabled_by_default_adds_zero_coins(self) -> None:
        coins_before = self._coins()

        # Direct call to /pes18/steam_store_end without prior start (exploit attempt)
        code, ctype, body = self.http._route(
            "POST",
            "/pes18/steam_store_end",
            f"msgid=CMD_END_STEAM_STORE&rqid=1&pid={self.pid}&itemid=106&orderid=99999".encode(),
        )
        self.assertEqual(code, 200)
        self.assertEqual(ctype, "application/json")
        data = json.loads(body)
        self.assertEqual(data["msgid"], "CMD_END_STEAM_STORE")
        self.assertEqual(data["rqid"], 1)
        self.assertEqual(data["result"], RESULT_SERVICE_UNAVAILABLE)
        self.assertEqual(self._coins(), coins_before)
        self.assertEqual(self._ledger_store_count(), 0)

        # Dispatch via msgid routing must also refuse without crediting coins
        code2, _, body2 = self.http._route(
            "POST",
            "/pes18/flow",
            f"msgid=CMD_END_STEAM_STORE&rqid=2&pid={self.pid}&itemid=106&orderid=99998".encode(),
        )
        self.assertEqual(code2, 200)
        self.assertEqual(json.loads(body2)["result"], RESULT_SERVICE_UNAVAILABLE)
        self.assertEqual(self._coins(), coins_before)
        self.assertEqual(self._ledger_store_count(), 0)

        # Start returns valid schema with orderid=0 and verified error code (no crash/hang)
        code3, _, body3 = self.http._route(
            "POST",
            "/pes18/steam_store_start",
            f"msgid=CMD_START_STEAM_STORE&rqid=3&pid={self.pid}&itemid=101".encode(),
        )
        self.assertEqual(code3, 200)
        start_data = json.loads(body3)
        self.assertEqual(start_data["msgid"], "CMD_START_STEAM_STORE")
        self.assertEqual(start_data["result"], RESULT_SERVICE_UNAVAILABLE)
        self.assertEqual(start_data["orderid"], 0)

        # Startup/recovery & catalog HTTP queries stay clean (RESULT_OK, no hang)
        code4, _, body4 = self.http._route(
            "POST",
            "/pes18/steam_store_state",
            f"msgid=CMD_GET_STEAM_STORE_STATE&rqid=4&pid={self.pid}&orderid=99999".encode(),
        )
        self.assertEqual(code4, 200)
        state_data = json.loads(body4)
        self.assertEqual(state_data["result"], RESULT_OK)
        self.assertEqual(state_data["state"], "NONE")

        code5, _, body5 = self.http._route("POST", "/pes18/steam_item_list", b"msgid=STEAM_ITEM_LIST&rqid=5")
        self.assertEqual(code5, 200)
        items_data = json.loads(body5)
        self.assertEqual(items_data["result"], RESULT_OK)
        self.assertEqual(items_data["item_list"], [])

        code6, _, body6 = self.http._route("POST", "/pes18/storelink", b"msgid=CMD_GET_STORELINK&rqid=6&region=EU")
        self.assertEqual(code6, 200)
        self.assertEqual(json.loads(body6)["result"], RESULT_OK)

        # Malformed numeric params must not raise or crash HTTP handler
        code7, _, body7 = self.http._route(
            "POST",
            "/pes18/steam_store_end",
            b"msgid=CMD_END_STEAM_STORE&rqid=bad&pid=bad&itemid=bad&orderid=bad",
        )
        self.assertEqual(code7, 200)
        self.assertEqual(json.loads(body7)["result"], RESULT_SERVICE_UNAVAILABLE)

    def test_tcp_store_disabled_by_default_adds_zero_coins_and_keeps_client_safe(self) -> None:
        coins_before = self._coins()

        chk = self.dispatcher.dispatch(self.session, {"msgid": "CMD_CHECK_MYCLUB_STORE", "rqid": 1})
        self.assertEqual(chk["result"], RESULT_OK)
        self.assertEqual(chk["is_enable"], "NO")

        prods = self.dispatcher.dispatch(self.session, {"msgid": "CMD_GET_STORE_PRODUCT_LIST", "rqid": 2})
        self.assertEqual(prods["result"], RESULT_OK)
        self.assertEqual(prods["product_list_num"], 6)
        self.assertTrue(all(unpackb(item)["is_purchasable"] == "NO" for item in prods["product_list"]))

        tx_state = self.dispatcher.dispatch(self.session, {"msgid": "CMD_GET_STORE_TRANSACTION_STATE", "rqid": 3})
        self.assertEqual(tx_state["result"], RESULT_OK)
        self.assertEqual(tx_state["state"], "NONE")

        start = self.dispatcher.dispatch(
            self.session, {"msgid": "CMD_START_STORE_TRANSACTION", "rqid": 4, "product_id": 106, "use_num": 1}
        )
        self.assertEqual(start["result"], RESULT_SERVICE_UNAVAILABLE)
        self.assertEqual(start["transaction_id"], 0)

        end = self.dispatcher.dispatch(
            self.session, {"msgid": "CMD_END_STORE_TRANSACTION", "rqid": 5, "product_id": 106, "transaction_id": 12345}
        )
        self.assertEqual(end["result"], RESULT_SERVICE_UNAVAILABLE)
        self.assertEqual(self._coins(), coins_before)
        self.assertEqual(self._ledger_store_count(), 0)

        rb = self.dispatcher.dispatch(
            self.session, {"msgid": "CMD_ROLLBACK_STORE_TRANSACTION", "rqid": 6, "transaction_id": 12345}
        )
        self.assertEqual(rb["result"], RESULT_OK)

        err_info = self.dispatcher.dispatch(
            self.session,
            {"msgid": "CMD_SEND_STORE_TRANSACTION_ERROR_INFO", "rqid": 7, "error_code": 1, "product_id": 106, "transaction_id": 12345},
        )
        self.assertEqual(err_info["result"], RESULT_OK)

    def test_store_purchase_enabled_opt_in_credits_coins_idempotently(self) -> None:
        self.cfg.store_purchase_enabled = True
        coins_before = self._coins()

        self.assertEqual(
            self.dispatcher.dispatch(self.session, {"msgid": "CMD_CHECK_MYCLUB_STORE", "rqid": 1})["is_enable"],
            "YES",
        )
        prods = self.dispatcher.dispatch(self.session, {"msgid": "CMD_GET_STORE_PRODUCT_LIST", "rqid": 2})
        self.assertTrue(all(unpackb(item)["is_purchasable"] == "YES" for item in prods["product_list"]))

        st_code, _, st_body = self.http._route(
            "POST",
            "/pes18/steam_store_start",
            f"msgid=CMD_START_STEAM_STORE&rqid=3&pid={self.pid}&itemid=101".encode(),
        )
        self.assertEqual(st_code, 200)
        order_id = json.loads(st_body)["orderid"]
        self.assertGreater(order_id, 0)

        end_code, _, end_body = self.http._route(
            "POST",
            "/pes18/steam_store_end",
            f"msgid=CMD_END_STEAM_STORE&rqid=4&pid={self.pid}&itemid=101&orderid={order_id}".encode(),
        )
        self.assertEqual(end_code, 200)
        self.assertEqual(json.loads(end_body)["result"], RESULT_OK)
        self.assertEqual(self._coins(), coins_before + 100)

        # Duplicate order replay remains idempotent
        self.http._route(
            "POST",
            "/pes18/steam_store_end",
            f"msgid=CMD_END_STEAM_STORE&rqid=5&pid={self.pid}&itemid=101&orderid={order_id}".encode(),
        )
        self.assertEqual(self._coins(), coins_before + 100)

        tx = self.dispatcher.dispatch(
            self.session, {"msgid": "CMD_START_STORE_TRANSACTION", "rqid": 6, "product_id": 102, "use_num": 1}
        )
        self.assertEqual(tx["result"], RESULT_OK)
        self.assertGreater(tx["transaction_id"], 0)
        tx_end = self.dispatcher.dispatch(
            self.session,
            {"msgid": "CMD_END_STORE_TRANSACTION", "rqid": 7, "product_id": 102, "transaction_id": tx["transaction_id"]},
        )
        self.assertEqual(tx_end["result"], RESULT_OK)
        self.assertEqual(self._coins(), coins_before + 350)


if __name__ == "__main__":
    unittest.main()
