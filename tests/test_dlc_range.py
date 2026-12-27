"""HTTP streaming & RFC 9110 Range tests for GET/HEAD /dlc/<file> and LiveUpdate compatibility."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from pes18_server.httpd import http_portal
from tests.helpers import ServerTestCase
from tests.test_web_api_public import _http_req


class TestDlcRangeStreaming(ServerTestCase):
    async def test_get_head_range_206_416_and_chunked_streaming(self) -> None:
        port = self.http.bound_port
        dlc_dir = Path(self.cfg.dlc_dir)
        dlc_dir.mkdir(parents=True, exist_ok=True)
        payload = bytes(range(256)) * 10  # 2560 bytes
        (dlc_dir / "pack_test.cpk").write_bytes(payload)
        (dlc_dir / "empty.cpk").write_bytes(b"")
        (dlc_dir / ".hidden_state.json").write_text('{"secret":1}', encoding="utf-8")

        # Full GET streams in chunks (never calls read_dlc_file / read_bytes)
        with mock.patch.object(http_portal, "STREAM_CHUNK_BYTES", 512), mock.patch.object(
            self.http.dlc_store, "read_dlc_file", side_effect=AssertionError("read_dlc_file must not be called")
        ):
            st, hdrs, body = await _http_req(port, "GET", "/dlc/pack_test.cpk")
            self.assertEqual(st, 200)
            self.assertEqual(hdrs.get("accept-ranges"), "bytes")
            self.assertEqual(int(hdrs.get("content-length", "0")), len(payload))
            self.assertEqual(hdrs.get("content-type"), "application/octet-stream")
            self.assertEqual(body, payload)

        # HEAD reports real Content-Length with empty body
        st, hdrs, body = await _http_req(port, "HEAD", "/dlc/pack_test.cpk")
        self.assertEqual(st, 200)
        self.assertEqual(hdrs.get("accept-ranges"), "bytes")
        self.assertEqual(int(hdrs.get("content-length", "0")), len(payload))
        self.assertEqual(body, b"")

        # Open-ended Range (launcher resume at 75%)
        st, hdrs, body = await _http_req(port, "GET", "/dlc/pack_test.cpk", headers={"Range": "bytes=1920-"})
        self.assertEqual(st, 206)
        self.assertEqual(hdrs.get("accept-ranges"), "bytes")
        self.assertEqual(hdrs.get("content-range"), f"bytes 1920-{len(payload) - 1}/{len(payload)}")
        self.assertEqual(int(hdrs.get("content-length", "0")), len(payload) - 1920)
        self.assertEqual(body, payload[1920:])

        # Bounded Range + beyond-EOF end clamping
        st, hdrs, body = await _http_req(port, "GET", "/dlc/pack_test.cpk", headers={"Range": "bytes=10-99"})
        self.assertEqual(st, 206)
        self.assertEqual(hdrs.get("content-range"), f"bytes 10-99/{len(payload)}")
        self.assertEqual(int(hdrs.get("content-length", "0")), 90)
        self.assertEqual(body, payload[10:100])

        st, hdrs, body = await _http_req(port, "GET", "/dlc/pack_test.cpk", headers={"Range": "bytes=2500-99999"})
        self.assertEqual(st, 206)
        self.assertEqual(hdrs.get("content-range"), f"bytes 2500-{len(payload) - 1}/{len(payload)}")
        self.assertEqual(body, payload[2500:])

        # Suffix Range
        st, hdrs, body = await _http_req(port, "GET", "/dlc/pack_test.cpk", headers={"Range": "bytes=-64"})
        self.assertEqual(st, 206)
        self.assertEqual(hdrs.get("content-range"), f"bytes {len(payload) - 64}-{len(payload) - 1}/{len(payload)}")
        self.assertEqual(body, payload[-64:])

        # HEAD with Range reports exact slice length and empty body
        st, hdrs, body = await _http_req(port, "HEAD", "/dlc/pack_test.cpk", headers={"Range": "bytes=100-199"})
        self.assertEqual(st, 206)
        self.assertEqual(hdrs.get("content-range"), f"bytes 100-199/{len(payload)}")
        self.assertEqual(int(hdrs.get("content-length", "0")), 100)
        self.assertEqual(body, b"")

        # Invalid ranges -> 416 Range Not Satisfiable + Content-Range: bytes */<size>
        for bad_range in (
            f"bytes={len(payload)}-",
            "bytes=99999-",
            "bytes=200-100",
            "bytes=-0",
            "bytes=abc-def",
            "bytes=0-10, 20-30",
            "items=0-10",
        ):
            st, hdrs, body = await _http_req(port, "GET", "/dlc/pack_test.cpk", headers={"Range": bad_range})
            self.assertEqual(st, 416, bad_range)
            self.assertEqual(hdrs.get("content-range"), f"bytes */{len(payload)}")
            self.assertEqual(hdrs.get("accept-ranges"), "bytes")
            self.assertEqual(body, b"")

        # Empty file with Range -> 416 bytes */0
        st, hdrs, _ = await _http_req(port, "GET", "/dlc/empty.cpk", headers={"Range": "bytes=0-0"})
        self.assertEqual(st, 416)
        self.assertEqual(hdrs.get("content-range"), "bytes */0")

        # Dotfiles and traversal paths rejected with 404
        for bad_path in ("/dlc/.hidden_state.json", "/dlc/../config.json", "/dlc/sub/file.cpk"):
            st, _, _ = await _http_req(port, "GET", bad_path)
            self.assertEqual(st, 404, bad_path)

    async def test_liveupdate_flow_and_download_intact(self) -> None:
        port = self.http.bound_port
        live_cpk = b"CPK " + b"\x00" * 124
        ok, _ = self.http.dlc_store.save_liveupdate("LIVE00000000.cpk", live_cpk, dlc_version=105, enabled=True)
        self.assertTrue(ok)

        st, _, body = await _http_req(port, "POST", "/pes18/flow", b"msgid=CMD_GET_DLC_FILELIST&rqid=7&file_type=LIVEDATA")
        self.assertEqual(st, 200)
        flow = json.loads(body)
        self.assertEqual(flow["dlcfile_list_count"], 1)
        self.assertEqual(flow["dlcfile_list"][0]["name"], "LIVE00000000.cpk")

        st, hdrs, dl_body = await _http_req(port, "GET", "/dlc/LIVE00000000.cpk")
        self.assertEqual(st, 200)
        self.assertEqual(hdrs.get("accept-ranges"), "bytes")
        self.assertEqual(dl_body, live_cpk)


if __name__ == "__main__":
    unittest.main()
