"""Integration tests for HTTP (GateInfo, AuthSteam, Avatar, Flow) and UDP STUN servers."""

from __future__ import annotations

import asyncio
import json
import os
import socket
import struct
import sys
import unittest
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import ServerTestCase
from pes18_server.config import RESULT_OK
from pes18_server.stun_server import (
    STUN_BINDING_REQUEST,
    STUN_BINDING_RESPONSE,
    STUN_MAGIC_COOKIE,
)


class TestServers(ServerTestCase):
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
