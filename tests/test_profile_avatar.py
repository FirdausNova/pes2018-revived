"""Tests for profile pictures (PP): content validation, metadata stripping, Web API, feeds & /admin."""

from __future__ import annotations

import asyncio
import json
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

from pes18_server.avatar_image import (
    AvatarValidationError,
    MAX_GIF_FRAMES,
    sanitize_avatar_bytes,
)
from pes18_server.config import ServerConfig
from pes18_server.database import Database
from pes18_server.httpd.http_server import Pes18HttpServer


def _png_chunk(ctype: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", zlib.crc32(ctype + data) & 0xFFFFFFFF)


def _make_png(w: int = 32, h: int = 32, *, extra_chunks: list[tuple[bytes, bytes]] | None = None, trailing: bytes = b"") -> bytes:
    rows = b"".join(b"\x00" + (b"\x10\x20\x30\xff" * w) for _ in range(h))
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    parts = [b"\x89PNG\r\n\x1a\n", _png_chunk(b"IHDR", ihdr)]
    for tag, data in (extra_chunks or []):
        parts.append(_png_chunk(tag, data))
    parts.append(_png_chunk(b"IDAT", zlib.compress(rows, 6)))
    parts.append(_png_chunk(b"IEND", b""))
    return b"".join(parts) + trailing


def _make_jpeg(w: int = 32, h: int = 32, *, exif: bytes = b"", comment: bytes = b"", trailing: bytes = b"") -> bytes:
    parts = [b"\xFF\xD8"]
    # JFIF APP0 with fake 1x1 thumbnail (3 bytes) to verify thumbnail stripping
    jfif = b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x01\x01\xAA\xBB\xCC"
    parts.append(b"\xFF\xE0" + struct.pack(">H", len(jfif) + 2) + jfif)
    if exif:
        parts.append(b"\xFF\xE1" + struct.pack(">H", len(exif) + 2) + exif)
    if comment:
        parts.append(b"\xFF\xFE" + struct.pack(">H", len(comment) + 2) + comment)
    # Minimal DQT + SOF0 + DHT + SOS + scan + EOI
    dqt = b"\x00" + (b"\x10" * 64)
    parts.append(b"\xFF\xDB" + struct.pack(">H", len(dqt) + 2) + dqt)
    sof0 = struct.pack(">BHHB", 8, h, w, 1) + b"\x01\x11\x00"
    parts.append(b"\xFF\xC0" + struct.pack(">H", len(sof0) + 2) + sof0)
    dht = b"\x00" + (b"\x00" * 16)
    parts.append(b"\xFF\xC4" + struct.pack(">H", len(dht) + 2) + dht)
    sos = b"\x01\x01\x00\x00\x3F\x00"
    parts.append(b"\xFF\xDA" + struct.pack(">H", len(sos) + 2) + sos)
    parts.append(b"\x12\xFF\x00\x34\xFF\xD9" + trailing)
    return b"".join(parts)


def _make_gif(
    w: int = 32,
    h: int = 32,
    *,
    frames: int = 1,
    comment: bytes = b"",
    xmp: bytes = b"",
    loop: bool = True,
    trailing: bytes = b"",
) -> bytes:
    parts = [b"GIF89a", struct.pack("<HHBBB", w, h, 0x80, 0, 0), b"\x00\x00\x00\xff\xff\xff"]
    if loop:
        parts.append(b"\x21\xFF\x0BNETSCAPE2.0\x03\x01\x00\x00\x00")
    if comment:
        parts.append(b"\x21\xFE" + bytes([len(comment)]) + comment + b"\x00")
    if xmp:
        parts.append(b"\x21\xFF\x0BXMP DataXMP" + bytes([len(xmp)]) + xmp + b"\x00")
    for _ in range(frames):
        parts.append(b"\x21\xF9\x04\x00\x0A\x00\x00\x00")
        parts.append(b"\x2C" + struct.pack("<HHHHB", 0, 0, min(w, 16), min(h, 16), 0))
        parts.append(b"\x02\x02\x4C\x01\x00")
    parts.append(b"\x3B" + trailing)
    return b"".join(parts)


async def _raw_http(
    port: int,
    method: str,
    path: str,
    body: bytes = b"",
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    hdrs = {"Host": f"127.0.0.1:{port}", "Connection": "close"}
    if body:
        hdrs["Content-Length"] = str(len(body))
    if headers:
        hdrs.update(headers)
    req = f"{method} {path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in hdrs.items()) + "\r\n"
    writer.write(req.encode("latin1") + body)
    await writer.drain()
    raw = await reader.read()
    writer.close()
    await writer.wait_closed()
    head, _, payload = raw.partition(b"\r\n\r\n")
    lines = head.decode("latin1").split("\r\n")
    status = int(lines[0].split(" ", 2)[1])
    out_hdrs: dict[str, str] = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            out_hdrs[k.strip().lower()] = v.strip()
    return status, out_hdrs, payload


class AvatarImageSanitizerTests(unittest.TestCase):
    def test_png_strips_metadata_and_trailing_and_validates_limits(self) -> None:
        raw = _make_png(
            64,
            64,
            extra_chunks=[(b"tEXt", b"Author\x00SecretUser"), (b"eXIf", b"GPS-EXIF-DATA")],
            trailing=b"<script>alert(1)</script>",
        )
        res = sanitize_avatar_bytes(raw, allow_gif=False)
        self.assertEqual((res.ext, res.mime_type, res.width, res.height), ("png", "image/png", 64, 64))
        self.assertNotIn(b"SecretUser", res.data)
        self.assertNotIn(b"GPS-EXIF-DATA", res.data)
        self.assertNotIn(b"<script>", res.data)
        self.assertTrue(res.data.endswith(_png_chunk(b"IEND", b"")))

        with self.assertRaises(AvatarValidationError) as ctx_small:
            sanitize_avatar_bytes(_make_png(8, 8), allow_gif=False)
        self.assertEqual(ctx_small.exception.code, "INVALID_DIMENSIONS")

        with self.assertRaises(AvatarValidationError) as ctx_big:
            sanitize_avatar_bytes(_make_png(1025, 32), allow_gif=False)
        self.assertEqual(ctx_big.exception.code, "INVALID_DIMENSIONS")

        # Corrupt CRC rejected
        bad = bytearray(_make_png(32, 32))
        bad[-1] ^= 0xFF
        with self.assertRaises(AvatarValidationError):
            sanitize_avatar_bytes(bytes(bad), allow_gif=False)

    def test_jpeg_strips_exif_comment_thumbnail_and_trailing(self) -> None:
        raw = _make_jpeg(
            128,
            128,
            exif=b"Exif\x00\x00GPS-LAT-LON",
            comment=b"SECRET-COMMENT",
            trailing=b"TRAILING-POLYGLOT",
        )
        res = sanitize_avatar_bytes(raw, allow_gif=False)
        self.assertEqual((res.ext, res.mime_type, res.width, res.height), ("jpg", "image/jpeg", 128, 128))
        self.assertNotIn(b"GPS-LAT-LON", res.data)
        self.assertNotIn(b"SECRET-COMMENT", res.data)
        self.assertNotIn(b"TRAILING-POLYGLOT", res.data)
        self.assertNotIn(b"\xAA\xBB\xCC", res.data)
        self.assertTrue(res.data.endswith(b"\xFF\xD9"))

    def test_gif_admin_only_frame_limit_and_metadata_strip(self) -> None:
        raw = _make_gif(64, 64, frames=3, comment=b"GIF-COMMENT", xmp=b"XMP-SECRET", trailing=b"TAIL")
        with self.assertRaises(AvatarValidationError) as ctx_role:
            sanitize_avatar_bytes(raw, allow_gif=False)
        self.assertEqual(ctx_role.exception.status, 403)
        self.assertEqual(ctx_role.exception.code, "GIF_REQUIRES_ADMIN")

        res = sanitize_avatar_bytes(raw, allow_gif=True)
        self.assertEqual((res.ext, res.mime_type, res.width, res.height, res.frame_count), ("gif", "image/gif", 64, 64, 3))
        self.assertNotIn(b"GIF-COMMENT", res.data)
        self.assertNotIn(b"XMP-SECRET", res.data)
        self.assertNotIn(b"TAIL", res.data)
        self.assertIn(b"NETSCAPE2.0", res.data)

        with self.assertRaises(AvatarValidationError) as ctx_frames:
            sanitize_avatar_bytes(_make_gif(32, 32, frames=MAX_GIF_FRAMES + 1), allow_gif=True)
        self.assertEqual(ctx_frames.exception.code, "TOO_MANY_FRAMES")

        with self.assertRaises(AvatarValidationError) as ctx_dim:
            sanitize_avatar_bytes(_make_gif(513, 32, frames=1), allow_gif=True)
        self.assertEqual(ctx_dim.exception.code, "INVALID_DIMENSIONS")

    def test_svg_and_oversized_files_are_rejected(self) -> None:
        svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
        with self.assertRaises(AvatarValidationError) as ctx_svg:
            sanitize_avatar_bytes(svg, allow_gif=True)
        self.assertEqual(ctx_svg.exception.status, 415)

        over_1mb_png = _make_png(32, 32, trailing=b"A" * (1024 * 1024 + 10))
        with self.assertRaises(AvatarValidationError) as ctx_sz:
            sanitize_avatar_bytes(over_1mb_png, allow_gif=True)
        self.assertEqual(ctx_sz.exception.status, 413)


class ProfileAvatarHttpTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test.db"
        self.avatars_dir = Path(self._tmp.name) / "avatars"
        self.cfg = ServerConfig(
            bind_host="127.0.0.1",
            public_host="127.0.0.1",
            http_port=0,
            db_path=str(self.db_path),
            dlc_dir=str(Path(self._tmp.name) / "dlc"),
            avatars_dir=str(self.avatars_dir),
            admin_token="adm-avatar-tok",
            web_cors_origins=["https://web.example"],
        )
        self.db = Database(self.db_path)
        self.http = Pes18HttpServer(self.cfg, self.db)
        await self.http.start()
        self.port = self.http.bound_port

        self.acc_id = self.db.get_or_create_account("110000100000666", steam_id="76561197960267366")
        ok, player = self.db.create_player(self.acc_id, "NovaPP")
        assert ok and not isinstance(player, str)
        self.pid = player.pid
        self.db.update_player_avatar(self.pid, "INGAME_B64", "md5ingame", 16)
        self.db._conn.execute(
            "UPDATE players SET match_num = 6, win_num = 4, goal = 12, lost_goal = 3, point = 500 WHERE pid = ?",
            (self.pid,),
        )
        self.db._conn.commit()
        sess = self.db.create_web_session(self.acc_id, self.pid, auth_method="launcher_code")
        assert sess is not None
        self.token = sess["token"]

    async def asyncTearDown(self) -> None:
        await self.http.stop()
        self.db.close()
        self._tmp.cleanup()

    async def test_upload_serve_headers_feeds_gif_role_and_delete(self) -> None:
        # SVG disguised as image/png must be rejected (415)
        st_svg, _, _ = await _raw_http(
            self.port,
            "POST",
            "/api/web/v1/me/avatar",
            b'<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64"></svg>',
            {"Authorization": f"Bearer {self.token}", "Content-Type": "image/png"},
        )
        self.assertEqual(st_svg, 415)

        # Non-admin GIF rejected (403)
        st_gif_no, _, body_gif_no = await _raw_http(
            self.port,
            "POST",
            "/api/web/v1/me/avatar",
            _make_gif(32, 32, frames=2),
            {"Authorization": f"Bearer {self.token}", "Content-Type": "image/gif"},
        )
        self.assertEqual(st_gif_no, 403)
        self.assertEqual(json.loads(body_gif_no)["error"]["code"], "GIF_REQUIRES_ADMIN")

        # Valid PNG with metadata -> uploaded, stripped, served with fixed Content-Type + nosniff
        png_raw = _make_png(48, 48, extra_chunks=[(b"tEXt", b"Key\x00HiddenText")], trailing=b"EXTRA")
        st_up, _, body_up = await _raw_http(
            self.port,
            "POST",
            "/api/web/v1/me/avatar",
            png_raw,
            {"Authorization": f"Bearer {self.token}", "Content-Type": "application/octet-stream"},
        )
        self.assertEqual(st_up, 200)
        av_info = json.loads(body_up)["avatar"]
        av_url = av_info["url"]
        self.assertTrue(av_url.startswith("/api/web/v1/assets/avatar/"))
        self.assertTrue(av_url.endswith(".png"))
        fname1 = av_url.rsplit("/", 1)[1]
        self.assertTrue((self.avatars_dir / fname1).is_file())
        # PES in-game avatar_data untouched
        self.assertEqual(self.db.get_player_by_pid(self.pid).avatar_data, "INGAME_B64")

        st_get, hdrs_get, raw_get = await _raw_http(self.port, "GET", av_url)
        self.assertEqual(st_get, 200)
        self.assertEqual(hdrs_get.get("content-type"), "image/png")
        self.assertEqual(hdrs_get.get("x-content-type-options"), "nosniff")
        self.assertIn("sandbox", hdrs_get.get("content-security-policy", ""))
        self.assertNotIn(b"HiddenText", raw_get)
        self.assertNotIn(b"EXTRA", raw_get)

        st_head, hdrs_head, raw_head = await _raw_http(self.port, "HEAD", av_url)
        self.assertEqual(st_head, 200)
        self.assertEqual(hdrs_head.get("content-type"), "image/png")
        self.assertEqual(raw_head, b"")

        # Traversal & invalid filename rejected
        st_trav, _, _ = await _raw_http(self.port, "GET", "/api/web/v1/assets/avatar/../test.db")
        self.assertEqual(st_trav, 404)

        # Profile & public feeds expose avatar_url / avatarUrl without internal IDs
        _, _, prof_raw = await _raw_http(
            self.port, "GET", "/api/web/v1/me/profile", headers={"Authorization": f"Bearer {self.token}"}
        )
        self.assertEqual(json.loads(prof_raw)["profile"]["avatar_url"], av_url)

        _, _, rank_raw = await _raw_http(self.port, "GET", "/api/web/v1/rankings")
        rank_item = json.loads(rank_raw)["items"][0]
        self.assertEqual(rank_item["avatarUrl"], av_url)
        self.assertNotIn("pid", rank_item)
        self.assertNotIn("account_id", rank_item)

        _, _, lb_raw = await _raw_http(self.port, "GET", "/api/web/v1/leaderboards")
        active_items = [it for it in json.loads(lb_raw)["items"] if it["metric"] == "active"]
        self.assertEqual(active_items[0]["avatarUrl"], av_url)

        # Promote to admin -> GIF upload succeeds and removes old PNG file
        self.db.admin_set_account_role(self.acc_id, "admin")
        st_gif, _, body_gif = await _raw_http(
            self.port,
            "POST",
            "/api/web/v1/me/avatar",
            _make_gif(48, 48, frames=2, comment=b"NOPE"),
            {"Authorization": f"Bearer {self.token}", "Content-Type": "application/octet-stream"},
        )
        self.assertEqual(st_gif, 200)
        gif_url = json.loads(body_gif)["avatar"]["url"]
        self.assertTrue(gif_url.endswith(".gif"))
        self.assertFalse((self.avatars_dir / fname1).exists())
        st_g2, hdrs_g2, raw_g2 = await _raw_http(self.port, "GET", gif_url)
        self.assertEqual(st_g2, 200)
        self.assertEqual(hdrs_g2.get("content-type"), "image/gif")
        self.assertEqual(hdrs_g2.get("x-content-type-options"), "nosniff")
        self.assertNotIn(b"NOPE", raw_g2)

        # Admin /admin page displays PP preview & delete button; POST /admin/account/avatar_delete removes it
        st_adm, _, adm_html = await _raw_http(
            self.port, "GET", "/admin", headers={"Authorization": "Bearer adm-avatar-tok"}
        )
        self.assertEqual(st_adm, 200)
        self.assertIn(gif_url.encode("utf-8"), adm_html)
        self.assertIn(b"/admin/account/avatar_delete", adm_html)

        st_del_adm, _, _ = await _raw_http(
            self.port,
            "POST",
            "/admin/account/avatar_delete",
            f"account_id={self.acc_id}".encode("utf-8"),
            {"Authorization": "Bearer adm-avatar-tok"},
        )
        self.assertEqual(st_del_adm, 303)
        st_gone, _, _ = await _raw_http(self.port, "GET", gif_url)
        self.assertEqual(st_gone, 404)

        # Self upload JPEG then self DELETE /api/web/v1/me/avatar
        st_jpg, _, body_jpg = await _raw_http(
            self.port,
            "POST",
            "/api/web/v1/me/avatar",
            _make_jpeg(48, 48, exif=b"Exif\x00\x00SECRET"),
            {"Authorization": f"Bearer {self.token}", "Content-Type": "image/jpeg"},
        )
        self.assertEqual(st_jpg, 200)
        jpg_url = json.loads(body_jpg)["avatar"]["url"]
        st_del_me, _, body_del_me = await _raw_http(
            self.port, "DELETE", "/api/web/v1/me/avatar", headers={"Authorization": f"Bearer {self.token}"}
        )
        self.assertEqual(st_del_me, 200)
        self.assertTrue(json.loads(body_del_me)["deleted"])
        st_gone2, _, _ = await _raw_http(self.port, "GET", jpg_url)
        self.assertEqual(st_gone2, 404)

    async def test_avatar_upload_rate_limit(self) -> None:
        png = _make_png(32, 32)
        for _ in range(5):
            st, _, _ = await _raw_http(
                self.port,
                "POST",
                "/api/web/v1/me/avatar",
                png,
                {"Authorization": f"Bearer {self.token}", "Content-Type": "image/png"},
            )
            self.assertEqual(st, 200)
        st6, hdrs6, body6 = await _raw_http(
            self.port,
            "POST",
            "/api/web/v1/me/avatar",
            png,
            {"Authorization": f"Bearer {self.token}", "Content-Type": "image/png"},
        )
        self.assertEqual(st6, 429)
        self.assertIn("retry-after", hdrs6)
        self.assertEqual(json.loads(body6)["error"]["code"], "RATE_LIMITED")


if __name__ == "__main__":
    unittest.main()
