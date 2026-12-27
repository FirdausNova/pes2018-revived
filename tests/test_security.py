"""Tests for optional Admin/API auth, PNG/CPK upload validation, rate limiting & TCP connection cap."""

from __future__ import annotations

import asyncio
import json
import struct
import unittest

from pes18_server.httpd.http_security import PNG_SIGNATURE, SlidingWindowRateLimiter, validate_png_image
from tests.helpers import ServerTestCase


def _make_minimal_png(width: int = 16, height: int = 16) -> bytes:
    ihdr_data = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return PNG_SIGNATURE + struct.pack(">I", 13) + b"IHDR" + ihdr_data + b"\x00\x00\x00\x00"


async def _http_req(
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


class TestSecurityUnit(unittest.TestCase):
    def test_validate_png_image(self) -> None:
        ok, msg = validate_png_image(_make_minimal_png(1000, 100))
        self.assertTrue(ok)
        self.assertIn("1000x100", msg)

        self.assertFalse(validate_png_image(b"not a png file at all 1234567890")[0])
        self.assertFalse(validate_png_image(b"short")[0])
        self.assertFalse(validate_png_image(_make_minimal_png(0, 10))[0])
        self.assertFalse(validate_png_image(_make_minimal_png(4096, 100))[0])
        self.assertFalse(validate_png_image(_make_minimal_png(16, 16) + b"x" * (260 * 1024))[0])

    def test_sliding_window_rate_limiter(self) -> None:
        rl = SlidingWindowRateLimiter(max_rpm=2)
        self.assertEqual(rl.allow("10.0.0.5", now=100.0)[0], True)
        self.assertEqual(rl.allow("10.0.0.5", now=110.0)[0], True)
        ok, retry = rl.allow("10.0.0.5", now=120.0)
        self.assertFalse(ok)
        self.assertGreaterEqual(retry, 1)
        # After 60s window passes, allowed again
        self.assertEqual(rl.allow("10.0.0.5", now=161.0)[0], True)


class TestSecurityHttpAndTcp(ServerTestCase):
    async def test_admin_api_auth_cookie_and_game_passthrough(self) -> None:
        self.cfg.admin_token = "super-secret-token"
        port = self.http.bound_port

        # Unauthenticated /admin -> 303 redirect to /admin/login
        st, hdrs, _ = await _http_req(port, "GET", "/admin")
        self.assertEqual(st, 303)
        self.assertEqual(hdrs.get("location"), "/admin/login")

        # Unauthenticated /api/* -> 401 JSON
        st, _, body = await _http_req(port, "GET", "/api/accounts")
        self.assertEqual(st, 401)
        self.assertFalse(json.loads(body)["ok"])

        # Bearer & X-API-Key accepted on /api/*
        st, _, body = await _http_req(port, "GET", "/api/accounts", headers={"Authorization": "Bearer super-secret-token"})
        self.assertEqual(st, 200)
        self.assertTrue(json.loads(body)["ok"])

        st, _, body = await _http_req(port, "GET", "/api/accounts", headers={"X-API-Key": "super-secret-token"})
        self.assertEqual(st, 200)

        # Browser login -> Set-Cookie -> /admin 200 OK
        st, hdrs, _ = await _http_req(port, "POST", "/admin/login", b"token=wrong")
        self.assertEqual(st, 303)
        self.assertIn("err=", hdrs.get("location", ""))

        st, hdrs, _ = await _http_req(port, "POST", "/admin/login", b"token=super-secret-token")
        self.assertEqual(st, 303)
        self.assertEqual(hdrs.get("location"), "/admin")
        cookie_pair = hdrs["set-cookie"].split(";", 1)[0]
        st, _, html_body = await _http_req(port, "GET", "/admin", headers={"Cookie": cookie_pair})
        self.assertEqual(st, 200)
        self.assertIn(b"Admin Panel", html_body)

        # Game & public endpoints stay open without token
        for path in ("/", "/health", "/ntl/api/GateInfo.php"):
            st, _, _ = await _http_req(port, "GET", path)
            self.assertEqual(st, 200, f"{path} should remain open")

    async def test_upload_validation_rate_limit_and_tcp_cap(self) -> None:
        port = self.http.bound_port

        # Reject fake PNG upload
        st, _, body = await _http_req(port, "POST", "/admin/upload_banner?compe_id=1&kind=banner", b"JUNK_NOT_PNG_BYTES_1234567890")
        self.assertEqual(st, 400)
        self.assertFalse(json.loads(body)["ok"])

        # Reject fake CPK upload
        st, _, body = await _http_req(port, "POST", "/admin/dlc/upload?filename=LIVE00000000.cpk&version=101", b"NOT_A_CPK_" * 20)
        self.assertEqual(st, 400)
        self.assertFalse(json.loads(body)["ok"])

        # Localhost-only guard check directly on security hook
        self.cfg.admin_localhost_only = True
        blocked = self.http._check_http_security("203.0.113.9", "/api/accounts", {})
        self.assertIsNotNone(blocked)
        assert blocked is not None
        self.assertEqual(blocked[0], 403)
        self.cfg.admin_localhost_only = False

        # HTTP rate limit returns 429
        self.http._rate_limiter = SlidingWindowRateLimiter(max_rpm=2)
        self.assertEqual((await _http_req(port, "GET", "/health"))[0], 200)
        self.assertEqual((await _http_req(port, "GET", "/health"))[0], 200)
        st, hdrs, _ = await _http_req(port, "GET", "/health")
        self.assertEqual(st, 429)
        self.assertIn("retry-after", hdrs)

        # TCP per-IP connection cap closes excess connection immediately
        self.cfg.max_tcp_connections_per_ip = 1
        r1, w1 = await asyncio.open_connection("127.0.0.1", self.tcp.bound_port)
        await asyncio.sleep(0.05)
        r2, w2 = await asyncio.open_connection("127.0.0.1", self.tcp.bound_port)
        eof = await asyncio.wait_for(r2.read(16), timeout=2.0)
        self.assertEqual(eof, b"")
        w2.close()
        await w2.wait_closed()
        w1.close()
        await w1.wait_closed()


if __name__ == "__main__":
    unittest.main()
