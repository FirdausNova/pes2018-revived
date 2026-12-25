"""Tests for accounts.steam_id linkage, auth_steam orphan prevention, admin relink, and backfill."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import tempfile
import unittest
import urllib.parse
from pathlib import Path

from pes18_server.config import RESULT_OK
from pes18_server.database import Database
from pes18_server.steam_id import (
    extract_base_login_username,
    parse_decimal_steam_id64,
    parse_steam_id64,
)
from tests.helpers import ServerTestCase
from tools.backfill_steam_ids import main as backfill_main


async def _http_req(
    port: int, method: str, path: str, body: bytes = b"", headers: dict[str, str] | None = None
) -> tuple[int, dict[str, str], bytes]:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    hdrs = {"Host": "127.0.0.1", "Content-Length": str(len(body)), **(headers or {})}
    req = f"{method} {path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in hdrs.items()) + "\r\n"
    writer.write(req.encode("latin1") + body)
    await writer.drain()
    raw = await asyncio.wait_for(reader.read(), timeout=5.0)
    writer.close()
    await writer.wait_closed()
    head, _, payload = raw.partition(b"\r\n\r\n")
    lines = head.decode("latin1").split("\r\n")
    status = int(lines[0].split(" ")[1])
    resp_hdrs = {k.strip().lower(): v.strip() for ln in lines[1:] if ":" in ln for k, v in [ln.split(":", 1)]}
    return status, resp_hdrs, payload


class TestSteamIdParserUnit(unittest.TestCase):
    def test_parse_hex_and_decimal_steam_ids(self) -> None:
        self.assertEqual(parse_steam_id64("110000100000666"), "76561197960267366")
        self.assertEqual(parse_steam_id64("0x110000100000666"), "76561197960267366")
        self.assertEqual(parse_steam_id64("110000100000ABC"), str(0x110000100000ABC))
        self.assertEqual(parse_steam_id64("76561197960267366"), "76561197960267366")
        self.assertEqual(parse_steam_id64("76561198012345678"), "76561198012345678")
        self.assertEqual(parse_decimal_steam_id64("76561198012345678"), "76561198012345678")
        self.assertEqual(parse_decimal_steam_id64("110000100000666"), "")

        # Reject invalid / out-of-range / non-Steam usernames
        for bad in ("", "bot_sim_host_01", "12345", "11000010000066", "1100001000006666", "99999999999999999", "000000000000000"):
            self.assertEqual(parse_steam_id64(bad), "", f"Expected {bad!r} to be rejected")

    def test_extract_base_login_username(self) -> None:
        self.assertEqual(extract_base_login_username("110000100000666#slot2"), "110000100000666")
        self.assertEqual(extract_base_login_username("110000100000666_p2"), "110000100000666")
        self.assertEqual(extract_base_login_username("110000100000666_p2#slot3"), "110000100000666")


class TestSteamLinkIntegration(ServerTestCase):
    async def test_auth_steam_no_orphan_rows_and_existing_untouched(self) -> None:
        # Pre-existing legacy orphan row stays untouched
        legacy_id = self.db.get_or_create_account("steam_76561197960267366", steam_id="76561197960267366")
        form = urllib.parse.urlencode(
            {"msgid": "CMD_AUTH_STEAM", "rqid": 42, "steamid": "76561198099999999"}
        ).encode("utf-8")
        st, _, body = await _http_req(
            self.http.bound_port,
            "POST",
            "/pes18/auth_steam",
            form,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(body), {"msgid": "CMD_AUTH_STEAM", "rqid": 42, "result": RESULT_OK})

        # No new orphan row created
        row = self.db._conn.execute(
            "SELECT * FROM accounts WHERE username = 'steam_76561198099999999'"
        ).fetchone()
        self.assertIsNone(row)

        # Existing legacy orphan row untouched and ignored by get_account_by_steam_id
        self.assertIsNotNone(self.db.get_account_by_id(legacy_id))
        self.assertIsNone(self.db.get_account_by_steam_id("76561197960267366"))

    async def test_cmd_login_links_hex_and_decimal_without_overwriting_or_stealing(self) -> None:
        # 1) Hex CMD_LOGIN username links account_id
        r1, w1 = await asyncio.open_connection("127.0.0.1", self.tcp.bound_port)
        r2, w2 = await asyncio.open_connection("127.0.0.1", self.tcp.bound_port)
        r3, w3 = await asyncio.open_connection("127.0.0.1", self.tcp.bound_port)
        try:
            resp, _ = await self._rpc(
                r1, w1, 1,
                {"msgid": "CMD_LOGIN", "rqid": 1, "svrtype": "ACCOUNT", "username": "110000100000666"},
            )
            self.assertEqual(resp["result"], RESULT_OK)
            acc1 = self.db.get_account_by_steam_id("76561197960267366")
            self.assertIsNotNone(acc1)
            assert acc1 is not None
            self.assertEqual(acc1.username, "110000100000666")

            # 2) Second simultaneous client (slot 2 -> _p2) with same hex username MUST NOT steal steam_id
            resp2, _ = await self._rpc(
                r2, w2, 1,
                {"msgid": "CMD_LOGIN", "rqid": 1, "svrtype": "ACCOUNT", "username": "110000100000666"},
            )
            self.assertEqual(resp2["result"], RESULT_OK)
            acc_p2_row = self.db._conn.execute(
                "SELECT id, steam_id FROM accounts WHERE username = '110000100000666_p2'"
            ).fetchone()
            self.assertIsNotNone(acc_p2_row)
            assert acc_p2_row is not None
            self.assertEqual(acc_p2_row["steam_id"], "")
            self.assertEqual(self.db.get_account_by_steam_id("76561197960267366").id, acc1.id)  # type: ignore[union-attr]

            # 3) 17-digit decimal username also links cleanly
            resp3, _ = await self._rpc(
                r3, w3, 1,
                {"msgid": "CMD_LOGIN", "rqid": 1, "svrtype": "MENU", "username": "76561198012345678"},
            )
            self.assertEqual(resp3["result"], RESULT_OK)
            acc3 = self.db.get_account_by_steam_id("76561198012345678")
            self.assertIsNotNone(acc3)

            # 4) Existing steam_id is NEVER overwritten by automatic linkage
            self.assertFalse(self.db.link_account_steam_id_if_unclaimed(acc1.id, "76561198055555555"))
            self.assertEqual(self.db.get_account_by_id(acc1.id).steam_id, "76561197960267366")  # type: ignore[union-attr]
        finally:
            for w in (w1, w2, w3):
                w.close()
                await w.wait_closed()

    async def test_admin_only_unlink_and_relink_api_and_form(self) -> None:
        self.cfg.admin_token = "adm-secret"
        a1 = self.db.get_or_create_account("110000100000666", steam_id="76561197960267366")
        a2 = self.db.get_or_create_account("110000100000666#slot2")
        orphan = self.db.get_or_create_account("steam_76561197960267366", steam_id="76561197960267366")
        port = self.http.bound_port

        # Unauthenticated call rejected with 401
        st, _, _ = await _http_req(
            port,
            "POST",
            "/api/account/steam_link",
            json.dumps({"account_id": a2, "steam_id": "76561197960267366"}).encode(),
        )
        self.assertEqual(st, 401)

        auth_hdr = {"Authorization": "Bearer adm-secret", "Content-Type": "application/json"}
        # Cannot steal without force_relink -> 409
        st, hdrs, body = await _http_req(
            port,
            "POST",
            "/api/account/steam_link",
            json.dumps({"account_id": a2, "steam_id": "110000100000666"}).encode(),
            headers=auth_hdr,
        )
        self.assertEqual(st, 409)
        self.assertNotIn("access-control-allow-origin", hdrs)

        # Force relink transfers atomically from a1 -> a2 (hex accepted)
        st, _, body = await _http_req(
            port,
            "POST",
            "/api/account/steam_link",
            json.dumps({"account_id": a2, "steam_id": "110000100000666", "force_relink": True}).encode(),
            headers=auth_hdr,
        )
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(body)["steam_id"], "76561197960267366")
        self.assertEqual(self.db.get_account_by_id(a1).steam_id, "")  # type: ignore[union-attr]
        self.assertEqual(self.db.get_account_by_id(a2).steam_id, "76561197960267366")  # type: ignore[union-attr]

        # Admin form unlink clears steam_id
        form = urllib.parse.urlencode({"account_id": a2, "steam_id": ""}).encode()
        st, hdrs, _ = await _http_req(
            port,
            "POST",
            "/admin/account/steam_link",
            form,
            headers={"Authorization": "Bearer adm-secret", "Content-Type": "application/x-www-form-urlencoded"},
        )
        self.assertEqual(st, 303)
        self.assertIn("msg=", hdrs.get("location", ""))
        self.assertEqual(self.db.get_account_by_id(a2).steam_id, "")  # type: ignore[union-attr]

        # Cannot modify legacy orphan steam_* row
        st, _, _ = await _http_req(
            port,
            "POST",
            "/api/account/steam_link",
            json.dumps({"account_id": orphan, "steam_id": ""}).encode(),
            headers=auth_hdr,
        )
        self.assertEqual(st, 400)

    def test_backfill_only_unambiguous_and_creates_backup(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "sample.db"
            db = Database(db_path)
            try:
                # Legacy orphan row (must remain untouched & not block unambiguous backfill)
                db.get_or_create_account("steam_76561197960267367", steam_id="76561197960267367")
                # Unambiguous single-account hex SteamID
                u_hex = db.get_or_create_account("110000100000667")
                # Unambiguous single-account decimal SteamID
                u_dec = db.get_or_create_account("76561198012345678")
                # Ambiguous multi-account SteamID (3 accounts share base 110000100000666)
                amb1 = db.get_or_create_account("110000100000666")
                amb2 = db.get_or_create_account("110000100000666#slot2")
                amb3 = db.get_or_create_account("110000100000666_p2")
                # Already claimed SteamID on another account
                claimed = db.get_or_create_account("manual_user", steam_id="76561197960267368")
                rival = db.get_or_create_account("110000100000668")
                # Non-Steam bot account
                bot = db.get_or_create_account("bot_sim_host_01")
            finally:
                db.close()

            rc = backfill_main(["--db", str(db_path)])
            self.assertEqual(rc, 0)
            backups = list(Path(td).glob("sample.backup_*.db"))
            self.assertEqual(len(backups), 1)
            # Backup preserves pre-backfill empty steam_id
            bak_conn = sqlite3.connect(str(backups[0]))
            try:
                self.assertEqual(
                    bak_conn.execute("SELECT steam_id FROM accounts WHERE id = ?", (u_hex,)).fetchone()[0], ""
                )
            finally:
                bak_conn.close()

            db2 = Database(db_path)
            try:
                self.assertEqual(db2.get_account_by_id(u_hex).steam_id, "76561197960267367")  # type: ignore[union-attr]
                self.assertEqual(db2.get_account_by_id(u_dec).steam_id, "76561198012345678")  # type: ignore[union-attr]
                self.assertEqual(db2.get_account_by_id(amb1).steam_id, "")  # type: ignore[union-attr]
                self.assertEqual(db2.get_account_by_id(amb2).steam_id, "")  # type: ignore[union-attr]
                self.assertEqual(db2.get_account_by_id(amb3).steam_id, "")  # type: ignore[union-attr]
                self.assertEqual(db2.get_account_by_id(claimed).steam_id, "76561197960267368")  # type: ignore[union-attr]
                self.assertEqual(db2.get_account_by_id(rival).steam_id, "")  # type: ignore[union-attr]
                self.assertEqual(db2.get_account_by_id(bot).steam_id, "")  # type: ignore[union-attr]
            finally:
                db2.close()


if __name__ == "__main__":
    unittest.main()
