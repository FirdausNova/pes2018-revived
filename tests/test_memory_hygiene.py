"""Regression tests for memory hygiene, bounded caches, protocol caps, and clean teardown."""

from __future__ import annotations

import asyncio
import os
import struct
import sys
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import ServerTestCase
from pes18_server.config import MSGID_BLOWFISH_SINGLE, MSGID_BLOWFISH_START
from pes18_server.crypto import NclCryptAes
from pes18_server.handlers import ClientSession
from pes18_server.handlers.gate import GateHandlersMixin
from pes18_server.handlers.room import MAX_PENDING_PUSHES
from pes18_server.mio import MioFrame, MioMessageAssembler, MioProtocolError
from pes18_server.msgpack_codec import packb
from pes18_server.team_data import list_packed_game_teams


class TestMemoryHygiene(ServerTestCase):
    async def test_session_cleanup_and_bounded_ip_slots(self) -> None:
        # Exceed MAX_IP_SLOTS to verify LRU eviction keeps _ip_slots strictly bounded
        total_cycles = GateHandlersMixin.MAX_IP_SLOTS + 24
        for i in range(total_cycles):
            peer = f"10.50.{i // 256}.{i % 256}:40000"
            s = ClientSession(peer=peer)
            self.dispatcher._active_sessions[peer] = s
            self.dispatcher.dispatch(s, {"msgid": "CMD_LOGIN", "rqid": 1, "username": f"u{i}", "svrtype": "MENU"})
            pid = self.dispatcher.dispatch(s, {"msgid": "CMD_CREATE_PLAYER", "rqid": 2, "name": f"LeakP{i}"})["pid"]
            self.dispatcher.dispatch(s, {"msgid": "CMD_SET_CURRENTPLAYER", "rqid": 3, "pid": pid})
            self.dispatcher.dispatch(
                s,
                {"msgid": "CMD_SEND_IPANDPORT_NTL", "rqid": 4, "host_addr": packb({"sa_data": "A" * 32})},
            )
            self.dispatcher.dispatch(s, {"msgid": "CMD_GET_QUICKMATCHOPTION", "rqid": 5, "pid": pid})
            self.dispatcher.dispatch(s, {"msgid": "CMD_JOIN_LOBBY", "rqid": 6, "lobby_id": 1})
            self.dispatcher.dispatch(
                s,
                {"msgid": "CMD_START_MATCHING", "rqid": 7, "pid": pid, "matching_type": f"OC_TEST_{i % 3}"},
            )
            self.dispatcher.cleanup_session(s)

        self.assertEqual(len(self.dispatcher._active_sessions), 0)
        self.assertLessEqual(len(self.dispatcher._ip_slots), GateHandlersMixin.MAX_IP_SLOTS)
        self.assertEqual(len(self.dispatcher._pending_menu_leases), 0)
        self.assertEqual(len(self.db.player_ntl_endpoints), 0)
        self.assertEqual(len(self.db.quickmatch_options), 0)
        self.assertEqual(len(self.db.quickmatch_relay_checks), 0)
        self.assertEqual(self.db.matching_queues, {})
        self.assertEqual(self.db.rooms, {})
        self.assertEqual(self.db.lobby_members, {})

    async def test_pending_pushes_capped_for_stalled_session(self) -> None:
        s = ClientSession(peer="10.60.0.1:50001", current_pid=999)
        self.dispatcher._active_sessions[s.peer] = s
        try:
            for i in range(MAX_PENDING_PUSHES + 100):
                self.dispatcher._push_to_pid(999, "CMD_WATCH_NOTICE", {"data": i})
            self.assertEqual(len(s.pending_pushes), MAX_PENDING_PUSHES)
            self.assertEqual(s.pending_pushes[-1]["data"], MAX_PENDING_PUSHES + 99)
        finally:
            self.dispatcher.cleanup_session(s)
        self.assertEqual(s.pending_pushes, [])
        self.assertEqual(s.extra, {})

    async def test_mio_assembler_enforces_size_and_decompression_caps(self) -> None:
        asm = MioMessageAssembler()
        oversized_start = struct.pack(">IIIB", asm.MAX_ASSEMBLED_MSG + 1, 16, asm.MAX_ASSEMBLED_MSG + 1, 0) + b"x" * 16
        with self.assertRaises(MioProtocolError):
            asm.feed(MioFrame(msg_id=MSGID_BLOWFISH_START, sequence=1, body=oversized_start))
        self.assertEqual(len(asm._buf), 0)

        # Zlib bomb exceeding MAX_DECOMPRESSED_MSG
        bomb = zlib.compress(b"A" * (asm.MAX_DECOMPRESSED_MSG + 1024))
        single_body = struct.pack(">IIB", len(bomb), asm.MAX_DECOMPRESSED_MSG + 1024, 1) + bomb
        with self.assertRaises(MioProtocolError):
            asm.feed(MioFrame(msg_id=MSGID_BLOWFISH_SINGLE, sequence=2, body=single_body))

    async def test_aes_cng_x64_repeated_calls_and_team_cache(self) -> None:
        aes = NclCryptAes(os.urandom(32))
        iv = os.urandom(16)
        pt = b"0123456789ABCDEF" * 4
        for _ in range(100):
            ct = aes.encrypt_cbc(pt, iv)
            self.assertEqual(aes.decrypt_cbc(ct, iv), pt)

        first = list_packed_game_teams("TEAM_A")
        second = list_packed_game_teams("TEAM_A")
        self.assertEqual(len(first), 29)
        self.assertIs(first[0], second[0])

    async def test_http_server_reaps_stalled_connection(self) -> None:
        import pes18_server.httpd.http_server as http_mod

        orig_timeout = http_mod.HTTP_READ_TIMEOUT
        http_mod.HTTP_READ_TIMEOUT = 0.2
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", self.http.bound_port)
            try:
                # Send incomplete HTTP request and stall; server must close socket promptly
                writer.write(b"GET /health HTTP/1.1\r\n")
                await writer.drain()
                eof = await asyncio.wait_for(reader.read(16), timeout=2.0)
                self.assertEqual(eof, b"")
            finally:
                writer.close()
                await writer.wait_closed()
        finally:
            http_mod.HTTP_READ_TIMEOUT = orig_timeout


if __name__ == "__main__":
    unittest.main(verbosity=2)
