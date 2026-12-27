"""Shared in-process server test fixture and RPC helper for PES 2018 Revived tests."""

from __future__ import annotations

import asyncio
import os
import tempfile
import unittest

from pes18_server.config import LobbyConfig, ServerConfig
from pes18_server.crypto import NclCryptBlowfish
from pes18_server.database import Database
from pes18_server.handlers import CommandDispatcher
from pes18_server.httpd.http_server import Pes18HttpServer
from pes18_server.mio import (
    MioMessageAssembler,
    encode_message_frames,
    parse_frame_from_buffer,
)
from pes18_server.stun_server import Pes18StunServer
from pes18_server.tcp_server import Pes18TcpServer


class ServerTestCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.cfg = ServerConfig(
            bind_host="127.0.0.1",
            public_host="127.0.0.1",
            gate_tcp_port=0,
            http_port=0,
            stun_udp_port=0,
            db_path=os.path.join(self._tmp.name, "test_pes18.db"),
            dlc_dir=os.path.join(self._tmp.name, "dlc"),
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
