"""Synthetic unit & HTTP integration tests for /api/web/v1/assets/(club|player)/<id>.png."""

from __future__ import annotations

import json
import os
import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

from pes18_server.config import ServerConfig
from pes18_server.cpk import build_dpfilelist, write_cpk
from pes18_server.cpk_assets import CpkAssetStore, _encode_rgba_png, _resolve_pes_root, dds_to_png
from tests.helpers import ServerTestCase
from tests.test_web_api_public import _http_req


def _make_dxt_dds(fourcc: bytes) -> bytes:
    """Build a valid minimal 4x4 DXT1/DXT5 DDS texture in memory (no real game files)."""
    hdr = bytearray(128)
    hdr[0:4] = b"DDS "
    struct.pack_into("<III", hdr, 4, 124, 0x1007, 4)  # dwSize, dwFlags, dwHeight
    struct.pack_into("<I", hdr, 16, 4)  # dwWidth
    struct.pack_into("<II", hdr, 76, 32, 0x4)  # ddspf.dwSize, DDPF_FOURCC
    hdr[84:88] = fourcc
    if fourcc == b"DXT1":
        block = struct.pack("<HHI", 0xF800, 0x001F, 0x00000000)
    else:
        block = bytes([255, 128, 0, 0, 0, 0, 0, 0]) + struct.pack("<HHI", 0x07E0, 0x001F, 0x00000000)
    return bytes(hdr) + block


def _wrap_wesys(payload: bytes) -> bytes:
    comp = zlib.compress(payload)
    return b"\x00\x01\x01WESYS" + struct.pack("<II", len(comp), len(payload)) + comp


def _build_synthetic_game_dir(root: Path) -> tuple[bytes, bytes]:
    """Create a temporary synthetic PES 2018 CPK layout with club emblems & nested player CPK."""
    (root / "Data").mkdir(parents=True, exist_ok=True)
    (root / "download").mkdir(parents=True, exist_ok=True)

    base_png = _encode_rgba_png(2, 2, bytes([255, 0, 0, 255] * 4))
    patch_png = _encode_rgba_png(2, 2, bytes([0, 255, 0, 255] * 4))

    nested_path = root / "_tmp_player0.cpk"
    write_cpk(
        nested_path,
        {
            "common/render/symbol/player/player_4522.dds": _make_dxt_dds(b"DXT5"),
            "common/render/symbol/player/player_7511.dds": _wrap_wesys(_make_dxt_dds(b"DXT1")),
        },
    )
    nested_bytes = nested_path.read_bytes()
    nested_path.unlink()

    write_cpk(
        root / "Data" / "dt15_x64.cpk",
        {
            "common/render/symbol/flag/emblem_0109_r.png": base_png,
            "common/render/symbol/flag/emblem_0108_f_l.png": base_png,
            "common/render/symbol/player/player0.cpk": nested_bytes,
        },
    )
    write_cpk(
        root / "download" / "custom_crests.cpk",
        {
            "common/render/symbol/flag/emblem_0109_r.png": patch_png,
        },
    )
    dp_bytes = build_dpfilelist([("custom_crests.cpk", 400, 10500)])
    (root / "download" / "DpFileList.bin").write_bytes(dp_bytes)
    return base_png, patch_png


class TestCpkAssetsUnit(unittest.TestCase):
    def test_resolve_only_from_config_or_env_and_dds_decode(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(_resolve_pes_root(""))
            self.assertIsNone(_resolve_pes_root(None))

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            base_png, patch_png = _build_synthetic_game_dir(root)

            # Config path works
            self.assertEqual(_resolve_pes_root(str(root)), root)

            # Env PES18_GAME_DIR works and is loaded by ServerConfig.load()
            cfg_path = root / "config.json"
            cfg_path.write_text(json.dumps({"server": {"pes_game_dir": ""}}), encoding="utf-8")
            with mock.patch.dict(os.environ, {"PES18_GAME_DIR": str(root)}, clear=False):
                self.assertEqual(_resolve_pes_root(""), root)
                loaded = ServerConfig.load(cfg_path)
                self.assertEqual(loaded.pes_game_dir, str(root))

            # Explicit config.json server.pes_game_dir works when env var absent
            cfg_path.write_text(json.dumps({"server": {"pes_game_dir": str(root)}}), encoding="utf-8")
            with mock.patch.dict(os.environ, {"PES18_GAME_DIR": ""}, clear=False):
                loaded = ServerConfig.load(cfg_path)
                self.assertEqual(loaded.pes_game_dir, str(root))

            # DpFileList overlay overrides dt15_x64.cpk emblem; nested DDS -> PNG decodes cleanly
            store = CpkAssetStore(str(root))
            self.assertEqual(store.get_club_emblem_png(109), patch_png)
            self.assertEqual(store.get_club_emblem_png(108), base_png)
            self.assertIsNone(store.get_club_emblem_png(9999))
            p4522 = store.get_player_portrait_png(4522)
            p7511 = store.get_player_portrait_png(7511)
            self.assertIsNotNone(p4522)
            self.assertIsNotNone(p7511)
            assert p4522 is not None and p7511 is not None
            self.assertTrue(p4522.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertTrue(p7511.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertIsNone(dds_to_png(b"BAD"))


class TestWebApiAssetsHttp(ServerTestCase):
    async def test_assets_http_serving_headers_validation_and_rate_limit(self) -> None:
        port = self.http.bound_port
        self.cfg.web_cors_origins = ["https://web.example.com"]

        # Unconfigured game dir -> 404 JSON error envelope (never crashes)
        with mock.patch.dict(os.environ, {"PES18_GAME_DIR": ""}, clear=False):
            self.cfg.pes_game_dir = ""
            st, hdrs, body = await _http_req(port, "GET", "/api/web/v1/assets/club/109.png")
            self.assertEqual(st, 404)
            self.assertEqual(json.loads(body)["error"]["code"], "NOT_FOUND")

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _, patch_png = _build_synthetic_game_dir(root)
            self.cfg.pes_game_dir = str(root)
            # Reset lazy asset store so it indexes the synthetic game dir
            if hasattr(self.http, "_cpk_assets"):
                delattr(self.http, "_cpk_assets")

            # GET club emblem -> 200 image/png with public cache & CORS
            st, hdrs, body = await _http_req(
                port, "GET", "/api/web/v1/assets/club/109.png", headers={"Origin": "https://web.example.com"}
            )
            self.assertEqual(st, 200)
            self.assertEqual(hdrs.get("content-type"), "image/png")
            self.assertEqual(hdrs.get("cache-control"), "public, max-age=86400")
            self.assertEqual(hdrs.get("access-control-allow-origin"), "https://web.example.com")
            self.assertEqual(body, patch_png)

            # HEAD returns Content-Length and empty body
            st, hdrs, body = await _http_req(port, "HEAD", "/api/web/v1/assets/club/109.png")
            self.assertEqual(st, 200)
            self.assertEqual(hdrs.get("content-type"), "image/png")
            self.assertEqual(int(hdrs.get("content-length", "0")), len(patch_png))
            self.assertEqual(body, b"")

            # GET player portrait decoded from nested player0.cpk DDS -> PNG
            st, hdrs, body = await _http_req(port, "GET", "/api/web/v1/assets/player/4522.png")
            self.assertEqual(st, 200)
            self.assertEqual(hdrs.get("content-type"), "image/png")
            self.assertTrue(body.startswith(b"\x89PNG\r\n\x1a\n"))

            # Invalid IDs / path traversal -> 404; POST -> 405 with Allow: GET, HEAD, OPTIONS
            for bad in (
                "/api/web/v1/assets/club/0.png",
                "/api/web/v1/assets/club/0109.png",
                "/api/web/v1/assets/club/abc.png",
                "/api/web/v1/assets/club/../109.png",
                "/api/web/v1/assets/other/109.png",
            ):
                st, _, body = await _http_req(port, "GET", bad)
                self.assertEqual(st, 404, bad)
                self.assertEqual(json.loads(body)["error"]["code"], "NOT_FOUND")

            st, hdrs, body = await _http_req(port, "POST", "/api/web/v1/assets/club/109.png", b"{}")
            self.assertEqual(st, 405)
            self.assertEqual(hdrs.get("allow"), "GET, HEAD, OPTIONS")
            self.assertEqual(json.loads(body)["error"]["code"], "METHOD_NOT_ALLOWED")

            # Assets use their own rate-limit bucket (do NOT exhaust 'public' 60/60s bucket)
            self.cfg.trusted_proxies = ["127.0.0.1"]
            ip_hdr = {"X-Forwarded-For": "203.0.113.88"}
            for _ in range(65):
                st, _, _ = await _http_req(port, "HEAD", "/api/web/v1/assets/club/109.png", headers=ip_hdr)
                self.assertEqual(st, 200)
            st, _, _ = await _http_req(port, "GET", "/api/web/v1/status", headers=ip_hdr)
            self.assertEqual(st, 200)


if __name__ == "__main__":
    unittest.main()
