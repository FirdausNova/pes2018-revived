"""Integration tests for account/profile persistence and multi-instance auto-slot login."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import sys
import unittest
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import ServerTestCase
from pes18_server.config import RESULT_OK
from pes18_server.msgpack_codec import packb, unpackb


class TestAccounts(ServerTestCase):
    async def test_account_profile_persistence_across_sessions(self) -> None:
        # Session 1: login, psid, language, create player, edit profile, update GP/achievements
        reader, writer = await asyncio.open_connection("127.0.0.1", self.tcp.bound_port)
        seq = 1
        try:
            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_LOGIN", "rqid": 1, "svrtype": "ACCOUNT", "client": "WIN", "username": "110000100000666"})
            self.assertEqual(resp["result"], RESULT_OK)

            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_SEND_PSID", "rqid": 2, "svrtype": "ACCOUNT", "client": "WIN", "psid_high": 1234, "psid_low": 5678, "xb1_device_id": "PC01"})
            self.assertEqual(resp["result"], RESULT_OK)

            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_SET_LANGUAGE", "rqid": 3, "svrtype": "ACCOUNT", "client": "WIN", "lang": "id"})
            self.assertEqual(resp["result"], RESULT_OK)

            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_CREATE_PLAYER", "rqid": 4, "svrtype": "ACCOUNT", "client": "WIN", "name": "RitmadaPro"})
            self.assertEqual(resp["result"], RESULT_OK)
            pid = resp["pid"]

            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_SET_CURRENTPLAYER", "rqid": 5, "svrtype": "MENU", "client": "WIN", "name": "RitmadaPro"})
            self.assertEqual(resp["result"], RESULT_OK)
            self.assertEqual(resp["green_ping"], 50)
            self.assertEqual(resp["mailcount"], 0)

            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_CHECK_STRING", "rqid": 6, "svrtype": "MENU", "client": "WIN", "str": "AC Milan"})
            self.assertEqual(resp["result"], RESULT_OK)

            profile_blob = packb({
                "date": 1700000000,
                "favorite_team": "AC Milan",
                "favorite_player": "Kaka",
                "intro": "PES 2018 Revived!",
                "is_enable_myPES": 1,
            })
            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_SET_PLAYERPROFILE", "rqid": 7, "svrtype": "MENU", "client": "WIN", "profile": profile_blob})
            self.assertEqual(resp["result"], RESULT_OK)
            self.assertEqual(resp["error_favorite_team"], "")
            self.assertEqual(resp["error_favorite_player"], "")
            self.assertEqual(resp["error_intro"], "")

            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_SET_GP_ACHIEVEMENT", "rqid": 8, "svrtype": "MENU", "client": "WIN", "gp": 2500, "achievement_bit_array": [3, 0, 1]})
            self.assertEqual(resp["result"], RESULT_OK)
            self.assertEqual(resp["all_gp"], 12500)
            self.assertEqual(resp["all_achievement_bit_array"][0], 3)
            self.assertEqual(resp["all_achievement_bit_array"][2], 1)

            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_GET_MATCHREJECTLIST", "rqid": 9, "svrtype": "MENU", "client": "WIN", "pid": pid})
            self.assertEqual(resp["result"], RESULT_OK)
            self.assertEqual(resp["reject_list_num"], 0)
            self.assertEqual(resp["reject_list"], [])

            # Large multi-chunk CMD_SET_AVATAR with raw binary bytes (matches PES2018.exe 12288B / 32768B buffer)
            raw_avatar = os.urandom(12288) + (b"\x00" * (32768 - 12288))
            avatar_md5 = "0123456789abcdef0123456789abcdef"
            resp, seq = await self._rpc(
                reader,
                writer,
                seq,
                {
                    "msgid": "CMD_SET_AVATAR",
                    "rqid": 10,
                    "svrtype": "MENU",
                    "client": "WIN",
                    "pid": pid,
                    "avatar_data_size": 12288,
                    "avatar_data": raw_avatar,
                    "avatar_md5": avatar_md5,
                },
            )
            self.assertEqual(resp["result"], RESULT_OK)

            # Verify CMD_GET_INFOBODY double-nested announce_info schema (sub_1419C6060)
            resp, seq = await self._rpc(
                reader,
                writer,
                seq,
                {"msgid": "CMD_GET_INFOBODY", "rqid": 11, "svrtype": "MENU", "client": "WIN", "announce_id": 1},
            )
            self.assertEqual(resp["result"], RESULT_OK)
            ann = unpackb(resp["announce_info"])
            basic = unpackb(ann["announce_basic_info"])
            self.assertEqual(basic["announce_id"], 1)
            self.assertIn("Welcome", basic["title"])
            self.assertIn("Welcome", ann["text_1"])
        finally:
            writer.close()
            await writer.wait_closed()

        # Verify HTTP POST /avatar returns avatar_data_size=12288 and valid base64 of raw_avatar
        avatar_form = urllib.parse.urlencode(
            {"msgid": "CMD_GET_AVATAR_HTTP", "rqid": 99, "urltype": "AVATAR", "client": "WIN", "pid": pid}
        ).encode("utf-8")
        hr, hw = await asyncio.open_connection("127.0.0.1", self.http.bound_port)
        hw.write(
            (
                f"POST /avatar HTTP/1.1\r\n"
                f"Host: 127.0.0.1\r\n"
                f"Content-Type: application/x-www-form-urlencoded\r\n"
                f"Content-Length: {len(avatar_form)}\r\n"
                f"\r\n"
            ).encode("latin1")
            + avatar_form
        )
        await hw.drain()
        chunks = []
        while True:
            part = await asyncio.wait_for(hr.read(16384), timeout=3.0)
            if not part:
                break
            chunks.append(part)
        hw.close()
        await hw.wait_closed()
        raw_http = b"".join(chunks)
        avatar_http = json.loads(raw_http.split(b"\r\n\r\n", 1)[1].decode("utf-8"))
        self.assertEqual(avatar_http["result"], RESULT_OK)
        self.assertEqual(avatar_http["avatar_data_size"], 12288)
        self.assertEqual(base64.b64decode(avatar_http["avatar_data"]), raw_avatar)
        self.assertEqual(avatar_http["avatar_md5"], avatar_md5)

        # Session 2: fresh TCP reconnect -> verify all account/profile/GP fields persisted
        reader2, writer2 = await asyncio.open_connection("127.0.0.1", self.tcp.bound_port)
        seq2 = 1
        try:
            resp, seq2 = await self._rpc(reader2, writer2, seq2, {"msgid": "CMD_LOGIN", "rqid": 10, "svrtype": "MENU", "client": "WIN", "username": "110000100000666"})
            self.assertEqual(resp["result"], RESULT_OK)

            resp, seq2 = await self._rpc(reader2, writer2, seq2, {"msgid": "CMD_SET_CURRENTPLAYER", "rqid": 11, "svrtype": "MENU", "client": "WIN"})
            self.assertEqual(resp["result"], RESULT_OK)

            resp, seq2 = await self._rpc(reader2, writer2, seq2, {"msgid": "CMD_GET_PLAYERINFO", "rqid": 12, "svrtype": "MENU", "client": "WIN"})
            self.assertEqual(resp["result"], RESULT_OK)
            self.assertEqual(resp["name"], "RitmadaPro")
            self.assertEqual(resp["favoriteTeam"], "AC Milan")
            self.assertEqual(resp["favoritePlayer"], "Kaka")
            self.assertEqual(resp["intro"], "PES 2018 Revived!")
            self.assertEqual(unpackb(resp["manner"])["manner"], "AAA")
            self.assertEqual(unpackb(resp["rankmatch_stats"])["rating"], 400)
            self.assertEqual(unpackb(resp["rankmatch_stats"])["division"], "12")
            self.assertEqual(unpackb(resp["coop_profile_data"])["coop_level"], 1)

            resp, seq2 = await self._rpc(reader2, writer2, seq2, {"msgid": "CMD_GET_GP_ACHIEVEMENT", "rqid": 13, "svrtype": "MENU", "client": "WIN"})
            self.assertEqual(resp["result"], RESULT_OK)
            self.assertEqual(resp["all_gp"], 12500)
            self.assertEqual(resp["pes_point"], 0)
            self.assertEqual(resp["all_achievement_bit_array"][0], 3)
        finally:
            writer2.close()
            await writer2.wait_closed()

        # Session 3: Server-side Logout & Create New Account via /admin/new_account
        hr, hw = await asyncio.open_connection("127.0.0.1", self.http.bound_port)
        hw.write(b"POST /admin/new_account HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 0\r\n\r\n")
        await hw.drain()
        resp_admin = await asyncio.wait_for(hr.read(4096), timeout=3.0)
        hw.close()
        await hw.wait_closed()
        self.assertIn(b"303 See Other", resp_admin)

        reader3, writer3 = await asyncio.open_connection("127.0.0.1", self.tcp.bound_port)
        seq3 = 1
        try:
            resp, seq3 = await self._rpc(reader3, writer3, seq3, {"msgid": "CMD_LOGIN", "rqid": 14, "svrtype": "ACCOUNT", "client": "WIN", "username": "110000100000666"})
            self.assertEqual(resp["result"], RESULT_OK)
            resp, seq3 = await self._rpc(reader3, writer3, seq3, {"msgid": "CMD_GET_PLAYERLIST", "rqid": 15, "svrtype": "ACCOUNT", "client": "WIN"})
            self.assertEqual(resp["player_count"], 0)
        finally:
            writer3.close()
            await writer3.wait_closed()

    async def test_multi_instance_sandboxie_auto_slot_login(self) -> None:
        r1, w1 = await asyncio.open_connection("127.0.0.1", self.tcp.bound_port)
        r2, w2 = await asyncio.open_connection("127.0.0.1", self.tcp.bound_port)
        seq1 = seq2 = 1
        try:
            resp1, seq1 = await self._rpc(r1, w1, seq1, {"msgid": "CMD_LOGIN", "rqid": 1, "svrtype": "ACCOUNT", "client": "WIN", "username": "110000100000666"})
            self.assertEqual(resp1["result"], RESULT_OK)
            resp1, seq1 = await self._rpc(r1, w1, seq1, {"msgid": "CMD_CREATE_PLAYER", "rqid": 2, "svrtype": "ACCOUNT", "client": "WIN", "name": "HostPES1"})
            self.assertEqual(resp1["result"], RESULT_OK)
            pid1 = resp1["pid"]

            # Second PES instance (Sandboxie) with identical SteamID gets auto-assigned slot 2
            resp2, seq2 = await self._rpc(r2, w2, seq2, {"msgid": "CMD_LOGIN", "rqid": 1, "svrtype": "ACCOUNT", "client": "WIN", "username": "110000100000666"})
            self.assertEqual(resp2["result"], RESULT_OK)
            resp2, seq2 = await self._rpc(r2, w2, seq2, {"msgid": "CMD_GET_PLAYERLIST", "rqid": 2, "svrtype": "ACCOUNT", "client": "WIN"})
            self.assertEqual(resp2["player_count"], 0)
            resp2, seq2 = await self._rpc(r2, w2, seq2, {"msgid": "CMD_CREATE_PLAYER", "rqid": 3, "svrtype": "ACCOUNT", "client": "WIN", "name": "GuestPES2"})
            self.assertEqual(resp2["result"], RESULT_OK)
            pid2 = resp2["pid"]
            self.assertNotEqual(pid1, pid2)
        finally:
            w1.close()
            w2.close()
            await w1.wait_closed()
            await w2.wait_closed()

    async def test_simultaneous_dual_client_account_to_menu_handoff(self) -> None:
        """Regression test for two same-PC clients racing ACCOUNT->MENU login (Player0 / VZLN128)."""
        from pes18_server.handlers import ClientSession

        # Seed slot=1 and slot=2 accounts with distinct players
        acc1 = self.db.resolve_login_account("110000100000666")
        acc2 = self.db.resolve_login_account("110000100000666_p2")
        _, p1 = self.db.create_player(acc1, "test")
        _, p2 = self.db.create_player(acc2, "arch")
        assert not isinstance(p1, str) and not isinstance(p2, str)

        # Exact live race: W1 ACCOUNT logs in & disconnects -> W2 ACCOUNT logs in ->
        # W1 MENU logs in BEFORE W2 ACCOUNT disconnects -> W2 MENU logs in
        w1_acc = ClientSession(peer="127.0.0.1:64689")
        w2_acc = ClientSession(peer="127.0.0.1:64692")
        w1_menu = ClientSession(peer="127.0.0.1:64693")
        w2_menu = ClientSession(peer="127.0.0.1:64695")
        try:
            self.dispatcher.dispatch(w1_acc, {"msgid": "CMD_LOGIN", "rqid": 11, "svrtype": "ACCOUNT", "username": "110000100000666"})
            self.assertEqual(w1_acc.account_id, acc1)
            self.dispatcher.dispatch(w1_acc, {"msgid": "CMD_DISCONNECT", "rqid": 15})

            # W2 ACCOUNT must NOT steal slot=1 while W1's ACCOUNT->MENU lease is pending
            self.dispatcher.dispatch(w2_acc, {"msgid": "CMD_LOGIN", "rqid": 11, "svrtype": "ACCOUNT", "username": "110000100000666"})
            self.assertEqual(w2_acc.account_id, acc2)

            # W1 MENU connects while W2 ACCOUNT is still open -> claims slot=1 (acc1)
            self.dispatcher.dispatch(w1_menu, {"msgid": "CMD_LOGIN", "rqid": 17, "svrtype": "MENU", "username": "110000100000666"})
            self.assertEqual(w1_menu.account_id, acc1)
            self.dispatcher.dispatch(w1_menu, {"msgid": "CMD_SET_CURRENTPLAYER", "rqid": 18, "name": "test"})
            self.assertEqual(w1_menu.current_pid, p1.pid)

            # W2 ACCOUNT disconnects, then W2 MENU connects -> claims slot=2 (acc2)
            self.dispatcher.dispatch(w2_acc, {"msgid": "CMD_DISCONNECT", "rqid": 15})
            self.dispatcher.dispatch(w2_menu, {"msgid": "CMD_LOGIN", "rqid": 17, "svrtype": "MENU", "username": "110000100000666"})
            self.assertEqual(w2_menu.account_id, acc2)
            self.dispatcher.dispatch(w2_menu, {"msgid": "CMD_SET_CURRENTPLAYER", "rqid": 18, "name": "arch"})
            self.assertEqual(w2_menu.current_pid, p2.pid)
        finally:
            for s in (w1_acc, w2_acc, w1_menu, w2_menu):
                self.dispatcher.cleanup_session(s)


if __name__ == "__main__":
    unittest.main(verbosity=2)
