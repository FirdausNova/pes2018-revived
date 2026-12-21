"""Tests for PES 2018 LiveUpdate Weekly Condition (PlayerWeekly.bin & TeamWeekly.bin) authoring."""

from __future__ import annotations

import asyncio
import json
import struct
import tempfile
import unittest
from pathlib import Path

from pes18_server.cpk import extract_cpk_files, read_cpk
from pes18_server.liveupdate_delta import (
    CONDITION_TO_CODE,
    LIVEUPDATE_14_FILES,
    MAX_PLAYER_WEEKLY,
    MAX_TEAM_WEEKLY,
    build_weekly_liveupdate_cpk_bytes,
    decode_player_weekly,
    decode_team_weekly,
    encode_player_weekly,
    encode_team_weekly,
    normalize_condition,
    unwrap_wesys,
)
from tests.helpers import ServerTestCase


async def _http_request(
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


class TestLiveUpdateWeeklyCodec(unittest.TestCase):
    def test_condition_mapping_and_binary_layout(self) -> None:
        # Verified in PES2018.exe sub_1412984F0, sub_1412AFBB0, sub_141D1FAE0, sub_141E06950
        self.assertEqual(CONDITION_TO_CODE, {"E": 0, "D": 1, "C": 2, "B": 3, "A": 4})
        self.assertEqual(normalize_condition("a"), ("A", 4))
        self.assertEqual(normalize_condition(0), ("E", 0))
        with self.assertRaises(ValueError):
            normalize_condition("Z")

        raw_pw = encode_player_weekly({7511: 4, 4522: 0, 38240: 3}, compress=False)
        self.assertEqual(len(raw_pw), 3 * 12)
        # Sorted by player_id ascending; byte +8 holds low-3-bit condition code
        p0, r0, f0 = struct.unpack_from("<III", raw_pw, 0)
        p1, r1, f1 = struct.unpack_from("<III", raw_pw, 12)
        p2, r2, f2 = struct.unpack_from("<III", raw_pw, 24)
        self.assertEqual((p0, r0, f0), (4522, 0, 0))
        self.assertEqual((p1, r1, f1), (7511, 0, 4))
        self.assertEqual((p2, r2, f2), (38240, 0, 3))

        comp_pw = encode_player_weekly({7511: 4, 4522: 0}, compress=True)
        self.assertEqual(comp_pw[3:8], b"WESYS")
        self.assertEqual(decode_player_weekly(comp_pw), {4522: 0, 7511: 4})

        comp_tw = encode_team_weekly({108: 4, 109: 1}, compress=True)
        raw_tw = unwrap_wesys(comp_tw)
        self.assertEqual(len(raw_tw), 2 * 8)
        self.assertEqual(struct.unpack_from("<II", raw_tw, 0), (108, 4))
        self.assertEqual(struct.unpack_from("<II", raw_tw, 8), (109, 1))
        self.assertEqual(decode_team_weekly(comp_tw), {108: 4, 109: 1})

    def test_v123_record_caps_enforced(self) -> None:
        with self.assertRaises(ValueError):
            encode_player_weekly({i: 4 for i in range(1, MAX_PLAYER_WEEKLY + 2)})
        with self.assertRaises(ValueError):
            encode_team_weekly({i: 4 for i in range(1, MAX_TEAM_WEEKLY + 2)})

    def test_build_cpk_sorted_toc_and_roundtrip(self) -> None:
        cpk_bytes = build_weekly_liveupdate_cpk_bytes({7511: 4, 4522: 1}, {108: 4}, version_int=107)
        self.assertTrue(cpk_bytes.startswith(b"CPK "))
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "LIVE00000000.cpk"
            p.write_bytes(cpk_bytes)
            entries = read_cpk(p)
            paths = [e.full_path for e in entries]
            # CRIWARE Sorted=1 requires uppercase full_path ordering
            self.assertEqual([x.upper() for x in paths], sorted(x.upper() for x in paths))
            self.assertEqual(len(entries), 1 + len(LIVEUPDATE_14_FILES))
            files = extract_cpk_files(p)
            self.assertEqual(files["common/etc/version/version_wu.bin"].rstrip(b"\x00"), b"107")
            self.assertEqual(decode_player_weekly(files["PlayerWeekly.bin"]), {4522: 1, 7511: 4})
            self.assertEqual(decode_team_weekly(files["TeamWeekly.bin"]), {108: 4})


class TestLiveUpdateWeeklyHttpFlow(ServerTestCase):
    async def test_api_admin_simulate_and_publish_flow(self) -> None:
        port = self.http.bound_port

        # 1. Set a single player via REST API
        st, _, body = await _http_request(
            port,
            "POST",
            "/api/liveupdate/forms/set",
            json.dumps({"player_id": 7511, "condition": "A"}).encode("utf-8"),
        )
        self.assertEqual(st, 200)
        self.assertTrue(json.loads(body)["ok"])

        # 2. Simulate deterministic weekly forms across catalog
        st, _, body = await _http_request(
            port,
            "POST",
            "/api/liveupdate/forms/simulate",
            json.dumps({"limit": 40, "seed": 42}).encode("utf-8"),
        )
        self.assertEqual(st, 200)
        sim = json.loads(body)
        self.assertTrue(sim["ok"])
        self.assertGreaterEqual(sum(sim["counts"].values()), 10)

        # 3. Publish LIVE00000000.cpk v105 via REST API
        st, _, body = await _http_request(
            port,
            "POST",
            "/api/liveupdate/forms/publish",
            json.dumps({"version": 105}).encode("utf-8"),
        )
        self.assertEqual(st, 200)
        pub = json.loads(body)
        self.assertTrue(pub["ok"])
        self.assertEqual(pub["liveupdate"]["dlc_version"], 105)

        # 4. Verify CMD_GET_DLC_FILELIST & /dlc/LIVE00000000.cpk serve the generated CPK
        st, _, flow_body = await _http_request(
            port,
            "POST",
            "/pes18/flow",
            b"msgid=CMD_GET_DLC_FILELIST&rqid=1&file_type=LIVEDATA",
        )
        self.assertEqual(st, 200)
        flow = json.loads(flow_body)
        self.assertEqual(flow["dlcfile_list_count"], 1)
        self.assertEqual(flow["dlcfile_list"][0]["dlc_version"], "105")

        st, _, cpk_body = await _http_request(port, "GET", "/dlc/LIVE00000000.cpk")
        self.assertEqual(st, 200)
        self.assertTrue(cpk_body.startswith(b"CPK "))

        # 5. Admin HTML renders the LiveUpdate Weekly Condition editor
        st, _, admin_html = await _http_request(port, "GET", "/admin")
        self.assertEqual(st, 200)
        self.assertIn(b"PlayerWeekly.bin", admin_html)

        # 6. Clear via REST API
        st, _, body = await _http_request(port, "POST", "/api/liveupdate/forms/clear", b"{}")
        self.assertEqual(st, 200)
        st, _, body = await _http_request(port, "GET", "/api/liveupdate/forms")
        self.assertEqual(json.loads(body)["player_count"], 0)


if __name__ == "__main__":
    unittest.main()
