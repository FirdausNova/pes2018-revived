"""Isolated protocol & end-to-end server verification tests for PES 2018 Revived."""

from __future__ import annotations

import asyncio
import json
import os
import socket
import struct
import tempfile
import unittest
import urllib.parse

from pes18_server.config import (
    MSGID_AES_SINGLE,
    MSGID_BLOWFISH_SINGLE,
    MSGID_KEEPALIVE,
    RESULT_OK,
    LobbyConfig,
    ServerConfig,
)
from pes18_server.crypto import NclCryptAes, NclCryptBlowfish, mio_xor, pkcs7_pad, pkcs7_unpad
from pes18_server.database import Database
from pes18_server.handlers import CommandDispatcher
from pes18_server.http_server import Pes18HttpServer
from pes18_server.mio import (
    MioMessageAssembler,
    encode_message_frames,
    parse_frame_from_buffer,
    peek_msg_id,
    serialize_frame,
)
from pes18_server.msgpack_codec import packb, unpackb
from pes18_server.stun_server import (
    STUN_BINDING_REQUEST,
    STUN_BINDING_RESPONSE,
    STUN_MAGIC_COOKIE,
    Pes18StunServer,
)
from pes18_server.tcp_server import Pes18TcpServer


class TestCryptoAndCodec(unittest.TestCase):
    def test_msgpack_roundtrip(self) -> None:
        sample = {
            "msgid": "CMD_GET_CHALLENGECODE",
            "rqid": 42,
            "svrtype": "GATE",
            "client": "WIN",
            "nested": [{"pid": 1, "name": "Ritmada", "rating": 999, "flag": True, "empty": None}],
            "neg": -123456,
            "big": 76561198000000000,
        }
        raw = packb(sample)
        self.assertEqual(unpackb(raw), sample)

    def test_blowfish_roundtrip_and_wordswap(self) -> None:
        bf = NclCryptBlowfish()
        pt = b"CMD_GET_CHALLENGECODE_TEST_BLOCK_1234567"
        ct = bf.encrypt(pt)
        self.assertEqual(len(ct) % 8, 0)
        self.assertNotEqual(ct, pt)
        dec = bf.decrypt(ct)
        self.assertEqual(dec[: len(pt)], pt)

    def test_aes_256_cbc_roundtrip(self) -> None:
        key = bytes(range(32))
        iv = bytes(range(16, 32))
        aes = NclCryptAes(key)
        pt = pkcs7_pad(b"PES2018_NclEnhancedMio_TestPayload!", 16)
        ct = aes.encrypt_cbc(pt, iv)
        self.assertNotEqual(ct, pt)
        dec = pkcs7_unpad(aes.decrypt_cbc(ct, iv), 16)
        self.assertEqual(dec, b"PES2018_NclEnhancedMio_TestPayload!")

    def test_mio_single_and_multichunk_roundtrip(self) -> None:
        bf = NclCryptBlowfish()
        # Single packet
        msg = {"msgid": "CMD_GET_CHALLENGECODE", "rqid": 1, "svrtype": "GATE", "client": "WIN"}
        frames, next_seq = encode_message_frames(msg, 1, bf, enhanced=False)
        self.assertEqual(len(frames), 1)
        self.assertEqual(next_seq, 2)
        self.assertEqual(peek_msg_id(frames[0]), MSGID_BLOWFISH_SINGLE)

        buf = bytearray(frames[0])
        parsed = parse_frame_from_buffer(buf, bf)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        asm = MioMessageAssembler()
        ok, decoded = asm.feed(parsed)
        self.assertTrue(ok)
        self.assertEqual(decoded, msg)

        # Multi-chunk packet (> 1015 bytes even after zlib -> random-like payload)
        big_msg = {"msgid": "CMD_TEST_BIG", "rqid": 99, "blob": os.urandom(2600).hex()}
        frames2, next_seq2 = encode_message_frames(big_msg, next_seq, bf, enhanced=False)
        self.assertGreater(len(frames2), 1)
        buf2 = bytearray(b"".join(frames2))
        asm2 = MioMessageAssembler()
        final = None
        while buf2:
            f = parse_frame_from_buffer(buf2, bf)
            self.assertIsNotNone(f)
            assert f is not None
            ok, out = asm2.feed(f)
            if ok:
                final = out
        self.assertEqual(final, big_msg)

    def test_enhanced_mio_roundtrip(self) -> None:
        bf = NclCryptBlowfish()
        aes = NclCryptAes(bytes(range(32)))
        msg = {"msgid": "CMD_LOGIN", "rqid": 2, "username": "Ritmada"}
        frames, _ = encode_message_frames(msg, 10, bf, aes=aes, enhanced=True)
        self.assertEqual(len(frames), 1)
        self.assertEqual(peek_msg_id(frames[0]), MSGID_AES_SINGLE)

        buf = bytearray(frames[0])
        parsed = parse_frame_from_buffer(buf, bf, aes=aes)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertTrue(parsed.enhanced)
        asm = MioMessageAssembler()
        ok, decoded = asm.feed(parsed)
        self.assertTrue(ok)
        self.assertEqual(decoded, msg)


class TestEndToEndServers(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.cfg = ServerConfig(
            bind_host="127.0.0.1",
            public_host="127.0.0.1",
            gate_tcp_port=0,
            http_port=0,
            stun_udp_port=0,
            db_path=os.path.join(self._tmp.name, "test_pes18.db"),
            lobbies=[LobbyConfig(lobby_id=1, name="Test Lobby", lobby_type="FREE")],
        )
        self.db = Database(self.cfg.db_path)
        self.dispatcher = CommandDispatcher(self.cfg, self.db)
        self.tcp = Pes18TcpServer(self.cfg, self.dispatcher)
        self.http = Pes18HttpServer(self.cfg, self.db, tcp_server=self.tcp)
        self.stun = Pes18StunServer(self.cfg)
        await self.tcp.start()
        await self.http.start()
        await self.stun.start()
        self.bf = NclCryptBlowfish()

    async def asyncTearDown(self) -> None:
        await self.tcp.stop()
        await self.http.stop()
        await self.stun.stop()
        self.db.close()
        self._tmp.cleanup()

    async def _rpc(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        seq: int,
        payload: dict,
    ) -> tuple[dict, int]:
        frames, next_seq = encode_message_frames(payload, seq, self.bf, enhanced=False)
        for f in frames:
            writer.write(f)
        await writer.drain()

        buf = bytearray()
        asm = MioMessageAssembler()
        while True:
            chunk = await asyncio.wait_for(reader.read(4096), timeout=3.0)
            self.assertTrue(chunk, "Server closed connection unexpectedly")
            buf.extend(chunk)
            while True:
                frame = parse_frame_from_buffer(buf, self.bf)
                if frame is None:
                    break
                ok, msg = asm.feed(frame)
                if ok:
                    return msg, next_seq

    async def test_tcp_full_login_lobby_room_flow(self) -> None:
        reader, writer = await asyncio.open_connection("127.0.0.1", self.tcp.bound_port)
        seq = 1
        try:
            # 1. Keepalive
            ka = serialize_frame(MSGID_KEEPALIVE, seq, b"", self.bf)
            seq += 1
            writer.write(ka)
            await writer.drain()
            raw_ka = await asyncio.wait_for(reader.read(24), timeout=3.0)
            ka_buf = bytearray(raw_ka)
            ka_frame = parse_frame_from_buffer(ka_buf, self.bf)
            self.assertIsNotNone(ka_frame)
            assert ka_frame is not None
            self.assertEqual(ka_frame.msg_id, MSGID_KEEPALIVE)

            # 2. CMD_GET_SVRLIST & CMD_GET_SVRVERSION
            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_GET_SVRLIST", "rqid": 1, "svrtype": "GATE", "client": "WIN"})
            self.assertEqual(resp["result"], RESULT_OK)
            self.assertGreater(resp["server_num"], 0)
            svr_types = [unpackb(item)["svrtype"] for item in resp["svrlist"]]
            self.assertIn("ACCOUNT", svr_types)
            self.assertIn("P2PMATCH", svr_types)

            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_GET_SVRVERSION", "rqid": 11, "svrtype": "GATE", "client": "WIN"})
            self.assertEqual(resp["result"], RESULT_OK)
            self.assertEqual(resp["patch_version"], "1.05.00")

            # 3. CMD_GET_CHALLENGECODE
            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_GET_CHALLENGECODE", "rqid": 2, "svrtype": "GATE", "client": "WIN"})
            self.assertEqual(resp["result"], RESULT_OK)
            self.assertEqual(len(resp["challenge_code"]), 32)

            # 4. CMD_LOGIN
            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_LOGIN", "rqid": 3, "svrtype": "GATE", "client": "WIN", "username": "Ritmada"})
            self.assertEqual(resp["result"], RESULT_OK)

            # 5. CMD_GET_PLAYERLIST (initially empty) -> CMD_CREATE_PLAYER -> CMD_GET_PLAYERLIST
            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_GET_PLAYERLIST", "rqid": 4, "svrtype": "MENU", "client": "WIN"})
            self.assertEqual(resp["player_count"], 0)

            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_CREATE_PLAYER", "rqid": 5, "svrtype": "MENU", "client": "WIN", "name": "RitmadaFC"})
            self.assertEqual(resp["result"], RESULT_OK)

            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_GET_PLAYERLIST", "rqid": 6, "svrtype": "MENU", "client": "WIN"})
            self.assertEqual(resp["player_count"], 1)
            self.assertEqual(unpackb(resp["player_data"])["name"], "RitmadaFC")

            # 6. Lobby & Room
            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_GET_LOBBYLIST", "rqid": 7, "svrtype": "MENU", "client": "WIN", "lobby_type": "FREE", "lang": "en"})
            self.assertEqual(resp["lobby_list_num"], 1)
            self.assertEqual(unpackb(resp["lobby_list"][0])["name"], "Test Lobby")

            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_JOIN_LOBBY", "rqid": 8, "svrtype": "P2PMATCH", "client": "WIN", "lobby_id": 1})
            self.assertEqual(resp["result"], RESULT_OK)

            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_GET_LOBBYINFO", "rqid": 80, "svrtype": "P2PMATCH", "client": "WIN", "lobby_id": 1})
            self.assertEqual(resp["result"], RESULT_OK)
            self.assertEqual(resp["has_info"], "NO")

            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_GET_BLOCKLIST", "rqid": 81, "svrtype": "P2PMATCH", "client": "WIN"})
            self.assertEqual(resp["result"], RESULT_OK)
            self.assertEqual(resp["count"], 1)
            blk0 = unpackb(resp["bklist"][0])
            self.assertEqual(blk0["block_id"], 1)
            self.assertEqual(blk0["name"], "Friendly Match Rooms")

            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_JOIN_BLOCK", "rqid": 82, "svrtype": "P2PMATCH", "client": "WIN", "block_id": 1})
            self.assertEqual(resp["result"], RESULT_OK)

            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_CREATEJOIN_ROOM", "rqid": 9, "svrtype": "P2PMATCH", "client": "WIN", "name": "Friendly 1v1", "max_players": 2})
            self.assertEqual(resp["result"], RESULT_OK)
            room_id = resp["room_id"]
            self.assertGreaterEqual(room_id, 1)

            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_REQWATCHL_ROOMLIST", "rqid": 91, "svrtype": "P2PMATCH", "client": "WIN", "lobby_id": 1})
            self.assertEqual(resp["result"], RESULT_OK)
            self.assertEqual(resp["list_type"], "ADD")
            self.assertEqual(resp["list_num"], 1)
            room_entry = unpackb(resp["list_data"][0])
            self.assertEqual(room_entry["room_id"], room_id)
            self.assertEqual(room_entry["name"], "Friendly 1v1")
            self.assertEqual(unpackb(room_entry["gameenv"])["gametime"], 10)

            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_REQWATCHL_ROOMPLAYERLIST_NTL", "rqid": 92, "svrtype": "P2PMATCH", "client": "WIN", "room_id": room_id})
            self.assertEqual(resp["result"], RESULT_OK)
            self.assertEqual(resp["list_num"], 1)
            self.assertEqual(unpackb(resp["list_data"][0])["name"], "RitmadaFC")

            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_WATCH_ROOMSTATE", "rqid": 93, "svrtype": "P2PMATCH", "client": "WIN"})
            self.assertEqual(resp["result"], RESULT_OK)
            self.assertEqual(resp["state"], "WAITING")

            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_ENTRY_GAME", "rqid": 94, "svrtype": "P2PMATCH", "client": "WIN", "entry": "TRUE"})
            self.assertEqual(resp["result"], RESULT_OK)
            self.assertEqual(resp["entryflag"], "TRUE")

            # 7. Disconnect
            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_DISCONNECT", "rqid": 10, "svrtype": "MENU", "client": "WIN", "logoutstat": 0})
            self.assertEqual(resp["result"], RESULT_OK)
        finally:
            writer.close()
            await writer.wait_closed()

    async def test_http_gateinfo_and_auth_steam(self) -> None:
        # GateInfo.php (KEY: VALUE lines verified in sub_141667640 + sub_14166AEA0)
        reader, writer = await asyncio.open_connection("127.0.0.1", self.http.bound_port)
        writer.write(b"GET /ntl/api/GateInfo.php HTTP/1.1\r\nHost: ntl.service.konami.net\r\n\r\n")
        await writer.drain()
        raw = await asyncio.wait_for(reader.read(4096), timeout=3.0)
        writer.close()
        await writer.wait_closed()
        body = raw.split(b"\r\n\r\n", 1)[1].decode("utf-8")
        kv = dict(line.split(": ", 1) for line in body.strip().splitlines() if ": " in line)
        self.assertEqual(kv["STATUS"], "200")
        self.assertEqual(kv["API_STATUS"], "1")
        self.assertEqual(kv["LOG_ACTIVE"], "0")

        # CMD_AUTH_STEAM form-urlencoded POST (matches sub_141B115E0)
        form = urllib.parse.urlencode(
            {
                "msgid": "CMD_AUTH_STEAM",
                "rqid": 77,
                "urltype": "AUTH_STEAM",
                "ticket": "deadbeef",
                "steamid": "76561198000000001",
                "package_type": "DEFAULT",
            }
        ).encode("utf-8")
        reader, writer = await asyncio.open_connection("127.0.0.1", self.http.bound_port)
        req = (
            f"POST /pes18/auth_steam HTTP/1.1\r\n"
            f"Host: 127.0.0.1\r\n"
            f"Content-Type: application/x-www-form-urlencoded\r\n"
            f"Content-Length: {len(form)}\r\n"
            f"\r\n"
        ).encode("latin1") + form
        writer.write(req)
        await writer.drain()
        raw = await asyncio.wait_for(reader.read(4096), timeout=3.0)
        writer.close()
        await writer.wait_closed()
        body = raw.split(b"\r\n\r\n", 1)[1]
        decoded = json.loads(body.decode("utf-8"))
        self.assertEqual(decoded, {"msgid": "CMD_AUTH_STEAM", "rqid": 77, "result": RESULT_OK})

        # CMD_GET_AVATAR_HTTP form-urlencoded POST (verified in sub_1418D08F0)
        avatar_form = urllib.parse.urlencode(
            {
                "msgid": "CMD_GET_AVATAR_HTTP",
                "rqid": 78,
                "urltype": "AVATAR",
                "client": "NotImplement",
                "pid": 1,
            }
        ).encode("utf-8")
        reader, writer = await asyncio.open_connection("127.0.0.1", self.http.bound_port)
        req = (
            f"POST /avatar HTTP/1.1\r\n"
            f"Host: 127.0.0.1\r\n"
            f"Content-Type: application/x-www-form-urlencoded\r\n"
            f"Content-Length: {len(avatar_form)}\r\n"
            f"\r\n"
        ).encode("latin1") + avatar_form
        writer.write(req)
        await writer.drain()
        raw = await asyncio.wait_for(reader.read(4096), timeout=3.0)
        writer.close()
        await writer.wait_closed()
        body = raw.split(b"\r\n\r\n", 1)[1]
        avatar_resp = json.loads(body.decode("utf-8"))
        self.assertEqual(
            avatar_resp,
            {
                "msgid": "CMD_GET_AVATAR_HTTP",
                "rqid": 78,
                "result": RESULT_OK,
                "avatar_data_size": 0,
                "avatar_data": "",
                "avatar_md5": "",
            },
        )

        # CMD_GET_DLC_FILELIST form-urlencoded POST /flow (verified in sub_141A1B1C0)
        flow_form = urllib.parse.urlencode(
            {
                "msgid": "CMD_GET_DLC_FILELIST",
                "rqid": 79,
                "urltype": "FLOW",
                "file_type": "LIVEDATA",
                "region": "REGION_ALL",
                "pid": 0,
            }
        ).encode("utf-8")
        reader, writer = await asyncio.open_connection("127.0.0.1", self.http.bound_port)
        req = (
            f"POST /flow HTTP/1.1\r\n"
            f"Host: 127.0.0.1\r\n"
            f"Content-Type: application/x-www-form-urlencoded\r\n"
            f"Content-Length: {len(flow_form)}\r\n"
            f"\r\n"
        ).encode("latin1") + flow_form
        writer.write(req)
        await writer.drain()
        raw = await asyncio.wait_for(reader.read(4096), timeout=3.0)
        writer.close()
        await writer.wait_closed()
        flow_resp = json.loads(raw.split(b"\r\n\r\n", 1)[1].decode("utf-8"))
        self.assertEqual(
            flow_resp,
            {
                "msgid": "CMD_GET_DLC_FILELIST",
                "rqid": 79,
                "result": RESULT_OK,
                "dlcfile_list_count": 0,
                "dlcfile_list": [],
            },
        )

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
        import base64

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

    async def test_udp_stun_binding(self) -> None:
        def _send_and_recv(port: int, tx_id: bytes) -> bytes:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.settimeout(2.0)
            try:
                req = struct.pack(">HHI", STUN_BINDING_REQUEST, 0, STUN_MAGIC_COOKIE) + tx_id
                sock.sendto(req, ("127.0.0.1", port))
                resp, _ = sock.recvfrom(512)
                return resp
            finally:
                sock.close()

        tx_id = os.urandom(12)
        resp = await asyncio.to_thread(_send_and_recv, self.stun.bound_port, tx_id)
        mtype, mlen, cookie = struct.unpack_from(">HHI", resp, 0)
        self.assertEqual(mtype, STUN_BINDING_RESPONSE)
        self.assertEqual(cookie, STUN_MAGIC_COOKIE)
        self.assertEqual(resp[8:20], tx_id)
        self.assertGreater(mlen, 0)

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

    async def test_dispatcher_routes_smoke(self) -> None:
        routes = self.dispatcher._routes
        self.assertEqual(len(routes), 87)
        for msgid, handler in routes.items():
            self.assertTrue(msgid.startswith("CMD_"), f"Unexpected route key: {msgid}")
            self.assertTrue(callable(handler), f"Handler for {msgid} is not callable")
        for required in (
            "CMD_GET_SVRLIST",
            "CMD_LOGIN",
            "CMD_GET_PLAYERINFO",
            "CMD_GET_LOBBYLIST",
            "CMD_GET_BLOCKLIST",
            "CMD_CREATEJOIN_ROOM",
            "CMD_JOIN_ROOM_NTL",
            "CMD_ENTRY_GAME",
            "CMD_SET_GAMEMEMBER",
            "CMD_SEND_SYSTEM_NOTICE",
            "CMD_GET_PLAYER_PARAMETERLIST",
            "CMD_GET_MATCHID",
            "CMD_ADD_SCORE",
            "CMD_ADD_FOUL",
            "CMD_GET_GAMERESULTS",
            "CMD_REQ_GAMEADDPOINT",
            "CMD_SET_GAMEPLAYER_PLAYTIME",
            "CMD_GET_STORE_PRODUCT_LIST",
            "CMD_GET_STORE_TRANSACTION_STATE",
            "CMD_GET_GAMERELAY_QUALITYCHECKLIST",
            "CMD_DISCONNECT",
        ):
            self.assertIn(required, routes)

        from pes18_server.handlers import ClientSession

        s = ClientSession(peer="10.0.0.99:50099")
        self.assertEqual(
            self.dispatcher.dispatch(s, {"msgid": "CMD_SET_GAMEPLAYER_PLAYTIME", "rqid": 1})["result"],
            RESULT_OK,
        )
        prod = self.dispatcher.dispatch(s, {"msgid": "CMD_GET_STORE_PRODUCT_LIST", "rqid": 2})
        self.assertEqual(prod["product_list_num"], 0)
        self.assertEqual(prod["product_list"], [])
        tx = self.dispatcher.dispatch(s, {"msgid": "CMD_GET_STORE_TRANSACTION_STATE", "rqid": 3})
        self.assertEqual(tx["used_present_product_id_list_num"], 0)
        self.assertEqual(tx["used_present_product_id_list"], [])
        ql = self.dispatcher.dispatch(s, {"msgid": "CMD_GET_GAMERELAY_QUALITYCHECKLIST", "rqid": 4})
        self.assertEqual(ql["quality_check_data_num"], 0)
        self.assertEqual(ql["quality_list_num"], 0)

    async def test_match_score_foul_and_verdict_push(self) -> None:
        from pes18_server.handlers import ClientSession

        s1 = ClientSession(peer="10.0.0.1:50001")
        s2 = ClientSession(peer="10.0.0.2:50002")
        self.dispatcher._active_sessions[s1.peer] = s1
        self.dispatcher._active_sessions[s2.peer] = s2
        try:
            # Login & create two players
            self.dispatcher.dispatch(s1, {"msgid": "CMD_LOGIN", "rqid": 1, "username": "host_user"})
            p1 = self.dispatcher.dispatch(s1, {"msgid": "CMD_CREATE_PLAYER", "rqid": 2, "name": "HostFC"})["pid"]
            self.dispatcher.dispatch(s1, {"msgid": "CMD_SET_CURRENTPLAYER", "rqid": 3, "name": "HostFC"})

            self.dispatcher.dispatch(s2, {"msgid": "CMD_LOGIN", "rqid": 1, "username": "away_user"})
            p2 = self.dispatcher.dispatch(s2, {"msgid": "CMD_CREATE_PLAYER", "rqid": 2, "name": "AwayFC"})["pid"]
            self.dispatcher.dispatch(s2, {"msgid": "CMD_SET_CURRENTPLAYER", "rqid": 3, "name": "AwayFC"})

            # Create room, join, start match
            room_id = self.dispatcher.dispatch(s1, {"msgid": "CMD_CREATEJOIN_ROOM", "rqid": 4, "name": "VerdictRoom", "max_players": 2})["room_id"]
            self.dispatcher.dispatch(s2, {"msgid": "CMD_JOIN_ROOM_NTL", "rqid": 4, "room_id": room_id, "password": ""})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_ENTRY_GAME", "rqid": 5, "entry": "TRUE"})
            self.dispatcher.dispatch(s2, {"msgid": "CMD_ENTRY_GAME", "rqid": 5, "entry": "TRUE"})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_SET_GAMEMEMBER", "rqid": 6})
            s1.pending_pushes.clear()
            s2.pending_pushes.clear()

            # Teams + in-match goals (reported by both peers with identical gtimer -> deduped) + foul
            self.dispatcher.dispatch(s1, {"msgid": "CMD_SET_GAMETEAM", "rqid": 7, "home_team_id": 101, "away_team_id": 103})
            r_foul = self.dispatcher.dispatch(s1, {"msgid": "CMD_ADD_FOUL", "rqid": 8, "card_side": "HOME", "card_kind": "YELLOW", "gtimer": 1200})
            self.assertEqual(r_foul["result"], RESULT_OK)

            for s, rqid in ((s1, 9), (s2, 7)):
                r_sc = self.dispatcher.dispatch(s, {"msgid": "CMD_ADD_SCORE", "rqid": rqid, "goal_side": "HOME", "goal_player_pid": p1, "gtimer": 2500})
                self.assertEqual(r_sc["result"], RESULT_OK)
            for s, rqid in ((s1, 10), (s2, 8)):
                self.dispatcher.dispatch(s, {"msgid": "CMD_ADD_SCORE", "rqid": rqid, "goal_side": "HOME", "goal_player_pid": p1, "gtimer": 4100})
            for s, rqid in ((s1, 11), (s2, 9)):
                self.dispatcher.dispatch(s, {"msgid": "CMD_ADD_SCORE", "rqid": rqid, "goal_side": "AWAY", "goal_player_pid": p2, "gtimer": 6200})

            rm = self.db.get_room_by_id(room_id)
            self.assertIsNotNone(rm)
            self.assertEqual(len(rm.goals), 3)

            # First peer reaches END -> no verdict yet
            self.dispatcher.dispatch(s1, {"msgid": "CMD_CHANGE_GAMEPHASE", "rqid": 12, "phase": "END", "gtimer": 18000})
            self.assertEqual(s1.pending_pushes, [])
            self.assertEqual(s2.pending_pushes, [])

            # Second peer reaches END -> verdict pushed once to both peers
            self.dispatcher.dispatch(s2, {"msgid": "CMD_CHANGE_GAMEPHASE", "rqid": 10, "phase": "END", "gtimer": 18000})
            self.assertEqual(len(s1.pending_pushes), 1)
            self.assertEqual(len(s2.pending_pushes), 1)
            v = s1.pending_pushes[0]
            self.assertEqual(v["msgid"], "CMD_WATCH_GAMEADDPOINT")
            self.assertEqual(v["rqid"], 0)
            self.assertEqual(v["result"], RESULT_OK)
            self.assertEqual(v["winner_side"], "WINNER_HOME")
            self.assertEqual(v["gameend_reason"], "NORMAL_END")
            self.assertEqual(v["player_count"], 2)
            p_entries = [unpackb(b) for b in v["player_list"]]
            self.assertEqual([e["pid"] for e in p_entries], [p1, p2])
            self.assertEqual([e["side"] for e in p_entries], ["HOME", "AWAY"])
            self.assertEqual([e["team_id"] for e in p_entries], [101, 103])
            self.assertEqual(unpackb(p_entries[0]["pes_pname"])["name"], "HostFC")
            self.assertEqual(p_entries[0]["oldrating"], 400)
            self.assertEqual(p_entries[0]["rating"], 416)
            self.assertEqual(p_entries[0]["contWin_num"], 1)
            self.assertEqual(p_entries[1]["oldrating"], 400)
            self.assertEqual(p_entries[1]["rating"], 384)
            self.assertEqual(p_entries[1]["contWin_num"], 0)

            # Persisted player stats & Elo visible via CMD_GET_PLAYERINFO
            info1 = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_PLAYERINFO", "rqid": 15})
            rm1 = unpackb(info1["rankmatch_stats"])
            self.assertEqual(rm1["rating"], 416)
            self.assertEqual(rm1["match_num"], 1)
            self.assertEqual(rm1["win_num"], 1)
            self.assertEqual(rm1["lose_num"], 0)
            self.assertEqual(rm1["draw_num"], 0)
            self.assertEqual(rm1["contWin_num"], 1)
            self.assertEqual(rm1["contWinMax_num"], 1)
            self.assertEqual(rm1["goal"], 2)
            self.assertEqual(rm1["lostGoal"], 1)

            info2 = self.dispatcher.dispatch(s2, {"msgid": "CMD_GET_PLAYERINFO", "rqid": 11})
            rm2 = unpackb(info2["rankmatch_stats"])
            self.assertEqual(rm2["rating"], 384)
            self.assertEqual(rm2["match_num"], 1)
            self.assertEqual(rm2["lose_num"], 1)
            self.assertEqual(rm2["goal"], 1)
            self.assertEqual(rm2["lostGoal"], 2)

            # Match history returned via CMD_GET_GAMERESULTS (PES 2018 sub_14197E810 schema)
            gr = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_GAMERESULTS", "rqid": 16, "game_res_type": "ALL"})
            self.assertEqual(gr["result"], RESULT_OK)
            self.assertEqual(gr["rlist_num"], 1)
            entry = unpackb(gr["rlist"][0])
            self.assertEqual(entry["team"], [101, 103])
            self.assertEqual(entry["pk_flag"], "NO")
            self.assertEqual(entry["no_match"], "NO")
            self.assertEqual(entry["match_category"], "FREE_MATCH_1VS1")
            self.assertEqual(entry["gameend_reason"], "NORMAL_END")
            gr_players = [unpackb(pb) for pb in entry["player"]]
            self.assertEqual([(gp["pid"], gp["name"], gp["side"]) for gp in gr_players], [(p1, "HostFC", "HOME"), (p2, "AwayFC", "AWAY")])
            gr_scores = [unpackb(sb) for sb in entry["score"]]
            self.assertEqual([gs["score_1st"] for gs in gr_scores], [2, 1])
            self.assertEqual([gs["score_pk"] for gs in gr_scores], [0, 0])

            # Duplicate END does not double-push; CMD_REQ_GAMEADDPOINT re-pushes verdict cleanly
            s1.pending_pushes.clear()
            self.dispatcher.dispatch(s1, {"msgid": "CMD_CHANGE_GAMEPHASE", "rqid": 13, "phase": "END", "gtimer": 18001})
            self.assertEqual(s1.pending_pushes, [])
            r_req = self.dispatcher.dispatch(s1, {"msgid": "CMD_REQ_GAMEADDPOINT", "rqid": 14})
            self.assertEqual(r_req["result"], RESULT_OK)
            self.assertEqual(len(s1.pending_pushes), 1)
            self.assertEqual(s1.pending_pushes[0]["msgid"], "CMD_WATCH_GAMEADDPOINT")
            # Owner abrupt disconnect notifies remaining member (DEL + AppointOwner)
            s2.pending_pushes.clear()
            self.dispatcher.cleanup_session(s1)
            push_ids = [p["msgid"] for p in s2.pending_pushes]
            self.assertIn("CMD_REQWATCHL_ROOMPLAYERLIST_NTL", push_ids)
            self.assertIn("CMD_WATCH_ROOMSTATE", push_ids)
            state_push = next(p for p in s2.pending_pushes if p["msgid"] == "CMD_WATCH_ROOMSTATE")
            self.assertEqual(state_push["event"], "AppointOwner")
            self.assertEqual(state_push["owner_pid"], p2)
        finally:
            self.dispatcher.cleanup_session(s1)
            self.dispatcher.cleanup_session(s2)

    async def test_match_store_pk_draw_and_streak(self) -> None:
        from pes18_server.handlers import ClientSession

        acc1 = self.db.get_or_create_account("elo_user_1")
        acc2 = self.db.get_or_create_account("elo_user_2")
        _, p1 = self.db.create_player(acc1, "EloHome")
        _, p2 = self.db.create_player(acc2, "EloAway")
        assert not isinstance(p1, str) and not isinstance(p2, str)

        # Match 1: RANK_MATCH PK win for home (1-1, PK 4-3)
        st1 = self.db.record_match_result(
            match_id="200101",
            room_id=1,
            home_pid=p1.pid,
            away_pid=p2.pid,
            home_team_id=101,
            away_team_id=102,
            home_score=1,
            away_score=1,
            home_pk=4,
            away_pk=3,
            winner_side="WINNER_HOME",
            match_category="RANK_MATCH",
        )
        self.assertEqual(st1[p1.pid]["old_rating"], 400)
        self.assertEqual(st1[p1.pid]["new_rating"], 416)
        self.assertEqual(st1[p1.pid]["cont_win_num"], 1)

        # Match 2: FREE_MATCH_1VS1 win #2 for home -> streak=2
        st2 = self.db.record_match_result(
            match_id="200102",
            room_id=1,
            home_pid=p1.pid,
            away_pid=p2.pid,
            home_team_id=101,
            away_team_id=102,
            home_score=3,
            away_score=0,
            winner_side="WINNER_HOME",
            match_category="FREE_MATCH_1VS1",
        )
        self.assertEqual(st2[p1.pid]["cont_win_num"], 2)

        # Match 3: Draw -> streak resets to 0, cont_win_max_num stays 2
        self.db.record_match_result(
            match_id="200103",
            room_id=1,
            home_pid=p1.pid,
            away_pid=p2.pid,
            home_team_id=101,
            away_team_id=102,
            home_score=2,
            away_score=2,
            winner_side="WINNER_NONE",
            match_category="FREE_MATCH_1VS1",
        )
        rec1 = self.db.get_player_by_pid(p1.pid)
        assert rec1 is not None
        self.assertEqual(rec1.match_num, 3)
        self.assertEqual(rec1.win_num, 2)
        self.assertEqual(rec1.draw_num, 1)
        self.assertEqual(rec1.cont_win_num, 0)
        self.assertEqual(rec1.cont_win_max_num, 2)
        self.assertEqual(rec1.goal, 6)
        self.assertEqual(rec1.lost_goal, 3)

        # CMD_GET_GAMERESULTS filtering: ALL returns 3, RANK returns 1 with pk_flag="YES"
        s1 = ClientSession(peer="10.0.0.10:50010", account_id=acc1, current_pid=p1.pid)
        all_res = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_GAMERESULTS", "rqid": 1, "game_res_type": "ALL"})
        self.assertEqual(all_res["rlist_num"], 3)
        rank_res = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_GAMERESULTS", "rqid": 2, "game_res_type": "RANK"})
        self.assertEqual(rank_res["rlist_num"], 1)
        pk_entry = unpackb(rank_res["rlist"][0])
        self.assertEqual(pk_entry["pk_flag"], "YES")
        self.assertEqual([unpackb(s)["score_pk"] for s in pk_entry["score"]], [4, 3])

    async def test_room_and_block_textchat_relay(self) -> None:
        from pes18_server.handlers import ClientSession

        s1 = ClientSession(peer="10.0.1.1:50001")
        s2 = ClientSession(peer="10.0.1.2:50002")
        s3 = ClientSession(peer="10.0.1.3:50003")
        for s in (s1, s2, s3):
            self.dispatcher._active_sessions[s.peer] = s
        try:
            self.dispatcher.dispatch(s1, {"msgid": "CMD_LOGIN", "rqid": 1, "username": "chat_u1"})
            p1 = self.dispatcher.dispatch(s1, {"msgid": "CMD_CREATE_PLAYER", "rqid": 2, "name": "ChatHost"})["pid"]
            self.dispatcher.dispatch(s1, {"msgid": "CMD_SET_CURRENTPLAYER", "rqid": 3, "name": "ChatHost"})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_JOIN_LOBBY", "rqid": 4, "lobby_id": 1})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_JOIN_BLOCK", "rqid": 5, "block_id": 1})

            self.dispatcher.dispatch(s2, {"msgid": "CMD_LOGIN", "rqid": 1, "username": "chat_u2"})
            p2 = self.dispatcher.dispatch(s2, {"msgid": "CMD_CREATE_PLAYER", "rqid": 2, "name": "ChatGuest"})["pid"]
            self.dispatcher.dispatch(s2, {"msgid": "CMD_SET_CURRENTPLAYER", "rqid": 3, "name": "ChatGuest"})
            self.dispatcher.dispatch(s2, {"msgid": "CMD_JOIN_LOBBY", "rqid": 4, "lobby_id": 1})
            self.dispatcher.dispatch(s2, {"msgid": "CMD_JOIN_BLOCK", "rqid": 5, "block_id": 1})

            self.dispatcher.dispatch(s3, {"msgid": "CMD_LOGIN", "rqid": 1, "username": "chat_u3"})
            p3 = self.dispatcher.dispatch(s3, {"msgid": "CMD_CREATE_PLAYER", "rqid": 2, "name": "ChatLobby"})["pid"]
            self.dispatcher.dispatch(s3, {"msgid": "CMD_SET_CURRENTPLAYER", "rqid": 3, "name": "ChatLobby"})
            self.dispatcher.dispatch(s3, {"msgid": "CMD_JOIN_LOBBY", "rqid": 4, "lobby_id": 1})
            self.dispatcher.dispatch(s3, {"msgid": "CMD_JOIN_BLOCK", "rqid": 5, "block_id": 1})

            # s1 creates room FIRST, then s2 joins lobby afterwards -> s2 must see s1's room via list_type="ADD"
            room_id = self.dispatcher.dispatch(s1, {"msgid": "CMD_CREATEJOIN_ROOM", "rqid": 6, "name": "ChatRoom", "max_players": 2})["room_id"]
            rl2 = self.dispatcher.dispatch(s2, {"msgid": "CMD_REQWATCHL_ROOMLIST", "rqid": 6, "lobby_id": 1})
            self.assertEqual(rl2["list_type"], "ADD")
            self.assertEqual(rl2["list_num"], 1)
            self.assertEqual(unpackb(rl2["list_data"][0])["room_id"], room_id)
            self.assertEqual(unpackb(rl2["list_data"][0])["name"], "ChatRoom")
            self.dispatcher.dispatch(s2, {"msgid": "CMD_JOIN_ROOM_NTL", "rqid": 7, "room_id": room_id, "password": ""})
            for s in (s1, s2, s3):
                s.pending_pushes.clear()

            # 1. ROOM chat -> echoed to sender s1 and opponent s2, NOT s3
            r = self.dispatcher.dispatch(
                s1,
                {"msgid": "CMD_SEND_TEXTCHAT", "rqid": 7, "channel": "ROOM", "statement": "gg glhf!", "list_flg": "NOTHING", "list_pid": []},
            )
            self.assertEqual(r["result"], RESULT_OK)
            self.assertEqual(len(s1.pending_pushes), 1)
            self.assertEqual(len(s2.pending_pushes), 1)
            self.assertEqual(s3.pending_pushes, [])
            msg = s2.pending_pushes[0]
            self.assertEqual(msg["msgid"], "CMD_WATCH_TEXTCHAT")
            self.assertEqual(msg["rqid"], 0)
            self.assertEqual(msg["channel"], "ROOM")
            self.assertEqual(msg["from_pid"], p1)
            self.assertEqual(msg["name"], "ChatHost")
            self.assertEqual(msg["statement"], "gg glhf!")

            # 2. CHAT_BAN excludes p2, still echoes to sender p1
            for s in (s1, s2, s3):
                s.pending_pushes.clear()
            self.dispatcher.dispatch(
                s1,
                {"msgid": "CMD_SEND_TEXTCHAT", "rqid": 8, "channel": "ROOM", "statement": "muted check", "list_flg": "CHAT_BAN", "list_pid": [p2]},
            )
            self.assertEqual(len(s1.pending_pushes), 1)
            self.assertEqual(s2.pending_pushes, [])

            # 3. BLOCK chat reaches s1, s2, and s3; CHAT_SEND filters to p3 (+ sender p1)
            for s in (s1, s2, s3):
                s.pending_pushes.clear()
            self.dispatcher.dispatch(
                s1,
                {"msgid": "CMD_SEND_TEXTCHAT", "rqid": 9, "channel": "BLOCK", "statement": "hello block", "list_flg": "NOTHING", "list_pid": []},
            )
            self.assertEqual((len(s1.pending_pushes), len(s2.pending_pushes), len(s3.pending_pushes)), (1, 1, 1))

            for s in (s1, s2, s3):
                s.pending_pushes.clear()
            self.dispatcher.dispatch(
                s1,
                {"msgid": "CMD_SEND_TEXTCHAT", "rqid": 10, "channel": "BLOCK", "statement": "whisper", "list_flg": "CHAT_SEND", "list_pid": [p3]},
            )
            self.assertEqual((len(s1.pending_pushes), len(s2.pending_pushes), len(s3.pending_pushes)), (1, 0, 1))

            # 4. Whitespace-only message does not push
            for s in (s1, s2, s3):
                s.pending_pushes.clear()
            self.dispatcher.dispatch(
                s1,
                {"msgid": "CMD_SEND_TEXTCHAT", "rqid": 11, "channel": "ROOM", "statement": "   ", "list_flg": "NOTHING", "list_pid": []},
            )
            self.assertEqual((s1.pending_pushes, s2.pending_pushes, s3.pending_pushes), ([], [], []))
        finally:
            for s in (s1, s2, s3):
                self.dispatcher.cleanup_session(s)

    async def test_owner_handover_entry_reset_and_set_room_option(self) -> None:
        """Regression test for AppointOwner -> Leave Match Room infinite loading (sub_140E1D240 / sub_140EAFE80)."""
        from pes18_server.handlers import ClientSession

        s1 = ClientSession(peer="10.0.2.1:50001")
        s2 = ClientSession(peer="10.0.2.2:50002")
        for s in (s1, s2):
            self.dispatcher._active_sessions[s.peer] = s
        try:
            self.dispatcher.dispatch(s1, {"msgid": "CMD_LOGIN", "rqid": 1, "username": "ho_u1"})
            p1 = self.dispatcher.dispatch(s1, {"msgid": "CMD_CREATE_PLAYER", "rqid": 2, "name": "HostOne"})["pid"]
            self.dispatcher.dispatch(s1, {"msgid": "CMD_SET_CURRENTPLAYER", "rqid": 3, "name": "HostOne"})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_JOIN_LOBBY", "rqid": 4, "lobby_id": 1})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_REQWATCHL_ROOMLIST", "rqid": 5, "lobby_id": 1})
            room_id = self.dispatcher.dispatch(s1, {"msgid": "CMD_CREATEJOIN_ROOM", "rqid": 6, "name": "Room HostOne", "max_players": 2})["room_id"]
            self.dispatcher.dispatch(s1, {"msgid": "CMD_ENTRY_GAME", "rqid": 7, "entry": "FALSE"})

            self.dispatcher.dispatch(s2, {"msgid": "CMD_LOGIN", "rqid": 1, "username": "ho_u2"})
            p2 = self.dispatcher.dispatch(s2, {"msgid": "CMD_CREATE_PLAYER", "rqid": 2, "name": "GuestTwo"})["pid"]
            self.dispatcher.dispatch(s2, {"msgid": "CMD_SET_CURRENTPLAYER", "rqid": 3, "name": "GuestTwo"})
            self.dispatcher.dispatch(s2, {"msgid": "CMD_JOIN_LOBBY", "rqid": 4, "lobby_id": 1})
            self.dispatcher.dispatch(s2, {"msgid": "CMD_REQWATCHL_ROOMLIST", "rqid": 5, "lobby_id": 1})
            self.dispatcher.dispatch(s2, {"msgid": "CMD_JOIN_ROOM_NTL", "rqid": 6, "room_id": room_id, "password": ""})
            pl_init = self.dispatcher.dispatch(s2, {"msgid": "CMD_REQWATCHL_ROOMPLAYERLIST_NTL", "rqid": 7, "room_id": room_id})
            # Un-entered players MUST report game_entry_no == -1 (sub_140EAFE80 checks game_entry_no >= 0)
            init_entries = {unpackb(b)["pid"]: unpackb(b)["game_entry_no"] for b in pl_init["list_data"]}
            self.assertEqual(init_entries, {p1: -1, p2: -1})
            self.dispatcher.dispatch(s2, {"msgid": "CMD_ENTRY_GAME", "rqid": 8, "entry": "FALSE"})

            # P2 clicks Start Match -> game_entry_no >= 0; then cancels -> back to -1
            self.dispatcher.dispatch(s2, {"msgid": "CMD_ENTRY_GAME", "rqid": 9, "entry": "TRUE"})
            pl_entered = self.dispatcher.dispatch(s2, {"msgid": "CMD_REQWATCHL_ROOMPLAYERLIST_NTL", "rqid": 10, "room_id": room_id})
            entered_map = {unpackb(b)["pid"]: unpackb(b)["game_entry_no"] for b in pl_entered["list_data"]}
            self.assertGreaterEqual(entered_map[p2], 0)
            self.assertEqual(entered_map[p1], -1)

            s1.pending_pushes.clear()
            s2.pending_pushes.clear()

            # P1 leaves room -> ownership hands over to P2
            self.dispatcher.dispatch(s1, {"msgid": "CMD_LEAVE_ROOM", "rqid": 8})
            p2_msgids = [m["msgid"] for m in s2.pending_pushes]
            self.assertIn("CMD_REQWATCHL_ROOMLIST", p2_msgids)
            self.assertIn("CMD_WATCH_ROOMSTATE", p2_msgids)
            # Roomlist UPDATE (is_room_owner="YES") must precede AppointOwner
            self.assertLess(p2_msgids.index("CMD_REQWATCHL_ROOMLIST"), p2_msgids.index("CMD_WATCH_ROOMSTATE"))
            rl_push = next(m for m in s2.pending_pushes if m["msgid"] == "CMD_REQWATCHL_ROOMLIST")
            room_obj = unpackb(rl_push["list_data"][0])
            self.assertEqual(len(room_obj["gamer"]), 1)
            gamer_p2 = unpackb(room_obj["gamer"][0])
            self.assertEqual(gamer_p2["pid"], p2)
            self.assertEqual(gamer_p2["is_room_owner"], "YES")

            # P2 executes sub_140E1D240 AppointOwner flow: CMD_ENTRY_GAME(FALSE) -> CMD_SET_ROOM_OPTION
            s1.pending_pushes.clear()
            s2.pending_pushes.clear()
            self.dispatcher.dispatch(s2, {"msgid": "CMD_ENTRY_GAME", "rqid": 11, "entry": "FALSE"})
            pl_push = next(m for m in s2.pending_pushes if m["msgid"] == "CMD_REQWATCHL_ROOMPLAYERLIST_NTL")
            self.assertEqual(unpackb(pl_push["list_data"][0])["game_entry_no"], -1)

            s1.pending_pushes.clear()
            s2.pending_pushes.clear()
            opt_resp = self.dispatcher.dispatch(
                s2,
                {
                    "msgid": "CMD_SET_ROOM_OPTION",
                    "rqid": 12,
                    "pid": p2,
                    "name": "Room GuestTwo",
                    "password": "",
                    "is_anyplayers": "NO",
                    "auto_start_num": 0,
                    "game_rating_limit": "NONE",
                },
            )
            self.assertEqual(opt_resp["result"], RESULT_OK)
            # Both P1 (back in Match Room List) and P2 receive updated room name
            for sess in (s1, s2):
                rl_upd = next(m for m in sess.pending_pushes if m["msgid"] == "CMD_REQWATCHL_ROOMLIST")
                self.assertEqual(rl_upd["list_type"], "UPDATE")
                self.assertEqual(unpackb(rl_upd["list_data"][0])["name"], "Room GuestTwo")

            # Finally P2 leaves room cleanly -> room deleted and P1 notified via DEL
            s1.pending_pushes.clear()
            self.dispatcher.dispatch(s2, {"msgid": "CMD_LEAVE_ROOM", "rqid": 13})
            self.assertIsNone(self.db.get_room_by_id(room_id))
            rl_del = next(m for m in s1.pending_pushes if m["msgid"] == "CMD_REQWATCHL_ROOMLIST")
            self.assertEqual(rl_del["list_type"], "DEL")
            self.assertEqual(unpackb(rl_del["list_data"][0])["room_id"], room_id)
        finally:
            for s in (s1, s2):
                self.dispatcher.cleanup_session(s)


if __name__ == "__main__":
    unittest.main(verbosity=2)
