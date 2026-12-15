"""Tests for the public Web User Portal (/, /downloads) and chunked /dlc/ streaming."""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from pes18_server.config import ServerConfig
from pes18_server.cpk import write_cpk
from pes18_server.database import Database
from pes18_server.dlc_store import DlcStore
from pes18_server.handlers import ClientSession, CommandDispatcher
from pes18_server.http_server import Pes18HttpServer
from pes18_server.msgpack_codec import unpackb


async def _raw_http_request(host: str, port: int, method: str, path: str) -> tuple[int, dict[str, str], bytes]:
    reader, writer = await asyncio.open_connection(host, port)
    try:
        req = f"{method} {path} HTTP/1.1\r\nHost: {host}:{port}\r\nConnection: close\r\n\r\n"
        writer.write(req.encode("latin1"))
        await writer.drain()
        raw = await reader.read()
    finally:
        writer.close()
        await writer.wait_closed()
    head, _, body = raw.partition(b"\r\n\r\n")
    lines = head.decode("latin1").split("\r\n")
    status = int(lines[0].split(" ", 2)[1])
    headers: dict[str, str] = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    return status, headers, body


class PortalAndStreamingTests(unittest.IsolatedAsyncioTestCase):
    def test_portal_page_renders_liveupdate_and_patch_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dlc_dir = Path(tmp) / "dlc"
            dlc_dir.mkdir(parents=True, exist_ok=True)
            cfg = ServerConfig(
                public_host="192.168.1.50",
                http_port=8080,
                db_path=str(Path(tmp) / "test.db"),
                dlc_dir=str(dlc_dir),
            )
            db = Database(cfg.db_path)
            dlc_store = DlcStore(cfg.dlc_dir)
            http_srv = Pes18HttpServer(cfg, db, dlc_store=dlc_store)
            try:
                # Default state: no LiveUpdate and no optional patch manifest
                st, ct, html_empty = http_srv._route("GET", "/", b"")
                self.assertEqual(st, 200)
                self.assertIn("text/html", ct)
                self.assertIn(b"192.168.1.50 pes18-pc-gate.cs.konami.net", html_empty)
                self.assertIn(b"No optional license CPK pack is currently published", html_empty)

                # Publish active LiveUpdate + optional license patch manifest
                sample_cpk = Path(tmp) / "live.cpk"
                write_cpk(sample_cpk, {"common/etc/version/version_wu.bin": b"105" + b"\x00" * 27})
                ok, _ = dlc_store.save_liveupdate("LIVE00000000.cpk", sample_cpk.read_bytes(), 105)
                self.assertTrue(ok)
                manifest = {
                    "format": "pes18_revived_patch_manifest_v1",
                    "files": [
                        {
                            "name": "smkdb_sy.cpk",
                            "size": 12_345_678,
                            "md5": "0123456789abcdef0123456789abcdef",
                            "dlc_ver": 400,
                            "app_ver": 10500,
                        }
                    ],
                }
                (dlc_dir / "patch_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

                for route_path in ("/", "/downloads"):
                    st, _ct, html_pub = http_srv._route("GET", route_path, b"")
                    self.assertEqual(st, 200)
                    self.assertIn(b"LIVE00000000.cpk", html_pub)
                    self.assertIn(b"v105", html_pub)
                    self.assertIn(b"smkdb_sy.cpk", html_pub)
                    self.assertIn(b"/dlc/smkdb_sy.cpk", html_pub)
                    self.assertIn(b"--from-server &quot;http://192.168.1.50:8080/dlc&quot;", html_pub)
            finally:
                db.close()

    async def test_chunked_dlc_http_streaming_get_head_and_404(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dlc_dir = Path(tmp) / "dlc"
            dlc_dir.mkdir(parents=True, exist_ok=True)
            cfg = ServerConfig(
                bind_host="127.0.0.1",
                public_host="127.0.0.1",
                http_port=0,
                db_path=str(Path(tmp) / "test.db"),
                dlc_dir=str(dlc_dir),
            )
            db = Database(cfg.db_path)
            dlc_store = DlcStore(cfg.dlc_dir)
            http_srv = Pes18HttpServer(cfg, db, dlc_store=dlc_store)
            await http_srv.start()
            try:
                assert http_srv._server is not None
                port = http_srv._server.sockets[0].getsockname()[1]

                # >1 MB payload to exercise multi-chunk streaming in _try_stream_dlc
                big_blob = (b"CPK " + bytes(range(256)) * 4096) + b"TAIL"
                (dlc_dir / "big_sample.cpk").write_bytes(big_blob)
                (dlc_dir / "patch_manifest.json").write_text('{"files":[]}', encoding="utf-8")

                st, hdrs, body = await _raw_http_request("127.0.0.1", port, "GET", "/dlc/big_sample.cpk")
                self.assertEqual(st, 200)
                self.assertEqual(hdrs.get("content-type"), "application/octet-stream")
                self.assertEqual(int(hdrs.get("content-length", "0")), len(big_blob))
                self.assertEqual(body, big_blob)

                st_h, hdrs_h, body_h = await _raw_http_request("127.0.0.1", port, "HEAD", "/dlc/big_sample.cpk")
                self.assertEqual(st_h, 200)
                self.assertEqual(int(hdrs_h.get("content-length", "0")), len(big_blob))
                self.assertEqual(body_h, b"")

                st_j, hdrs_j, body_j = await _raw_http_request("127.0.0.1", port, "GET", "/dlc/patch_manifest.json")
                self.assertEqual(st_j, 200)
                self.assertEqual(hdrs_j.get("content-type"), "application/json")
                self.assertEqual(body_j, b'{"files":[]}')

                st_404, _h404, _b404 = await _raw_http_request("127.0.0.1", port, "GET", "/dlc/missing.cpk")
                self.assertEqual(st_404, 404)
                st_trav, _ht, _bt = await _raw_http_request("127.0.0.1", port, "GET", "/dlc/../secret.txt")
                self.assertEqual(st_trav, 404)
            finally:
                await http_srv.stop()
                db.close()

    def test_online_info_announce_type_and_eula_privacy_endpoint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = ServerConfig(
                public_host="127.0.0.1",
                http_port=8080,
                db_path=str(Path(tmp) / "test.db"),
                dlc_dir=str(Path(tmp) / "dlc"),
            )
            db = Database(cfg.db_path)
            dispatcher = CommandDispatcher(cfg, db)
            http_srv = Pes18HttpServer(cfg, db)
            try:
                sess = ClientSession(peer="127.0.0.1:9999")
                urls = {unpackb(u)["type"]: unpackb(u)["url"] for u in dispatcher._cmd_get_urllist(sess, {})["ulist"]}
                for key in ("EULA_PES", "EULA_MYCLUB", "EULA_PES_LEAGUE", "EULA_STORE", "EULA_KONAMIID", "TOPINFO"):
                    self.assertIn(key, urls)
                self.assertTrue(urls["EULA_PES"].endswith("/pes18/eula?type=pes"))

                titles = dispatcher._cmd_get_globalinfotitlelist(sess, {})
                self.assertEqual(titles["annnounce_info_list_num"], 1)
                first = unpackb(titles["announce_info_list"][0])
                self.assertEqual(first["announce_type"], "NO_BANNER_INFO")

                body_resp = dispatcher._cmd_get_infobody(sess, {"announce_id": 1})
                info = unpackb(body_resp["announce_info"])
                basic = unpackb(info["announce_basic_info"])
                self.assertEqual(basic["announce_type"], "NO_BANNER_INFO")
                self.assertIsInstance(info["param_1"], int)
                self.assertIsInstance(info["param_2"], int)

                st, ct, raw = http_srv._route("GET", "/pes18/eula?type=pes", b"")
                self.assertEqual(st, 200)
                self.assertIn("text/plain", ct)
                self.assertIn(b"Privacy Policy", raw)
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
