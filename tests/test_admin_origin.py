"""Tests for strict same-origin Origin enforcement on all POST /admin/* routes."""

from __future__ import annotations

import unittest

from tests.helpers import ServerTestCase
from tests.test_web_api_public import _http_req


class TestAdminPostOriginGuard(ServerTestCase):
    async def test_post_admin_origin_enforcement(self) -> None:
        port = self.http.bound_port
        host_hdr = f"127.0.0.1:{port}"
        same_origin = f"http://127.0.0.1:{port}"
        # Even if an origin is allowlisted for /api/web/v1 CORS, POST /admin/* MUST reject it
        self.cfg.web_cors_origins = ["https://web.example.com"]

        # Request without Origin header is allowed
        st, hdrs, _ = await _http_req(port, "POST", "/admin/logout", headers={"Host": host_hdr})
        self.assertEqual(st, 303)
        self.assertNotIn("access-control-allow-origin", hdrs)

        # Same-origin Origin header is allowed (both /admin/logout and /admin/login)
        for path in ("/admin/logout", "/admin/login"):
            st, hdrs, _ = await _http_req(
                port, "POST", path, headers={"Host": host_hdr, "Origin": same_origin}
            )
            self.assertEqual(st, 303, path)
            self.assertNotIn("access-control-allow-origin", hdrs)

        # Cross-origin / mismatched port / mismatched scheme / null / empty Origin -> 403
        bad_origins = (
            "https://web.example.com",
            f"http://evil.example.com:{port}",
            "http://127.0.0.1:4321",
            f"https://127.0.0.1:{port}",
            "null",
            "",
            f"{same_origin}/extra",
        )
        for bad in bad_origins:
            for path in ("/admin/logout", "/admin/login", "/admin/dlc/toggle"):
                st, hdrs, _ = await _http_req(
                    port, "POST", path, headers={"Host": host_hdr, "Origin": bad}
                )
                self.assertEqual(st, 403, f"Expected 403 for {path} Origin={bad!r}")
                self.assertNotIn("access-control-allow-origin", hdrs)

        # Trusted HTTPS reverse proxy: exact https://<host> matches, different origin rejected
        self.cfg.trusted_proxies = ["127.0.0.1"]
        st, _, _ = await _http_req(
            port,
            "POST",
            "/admin/logout",
            headers={
                "Host": "admin.example.com",
                "X-Forwarded-Proto": "https",
                "Origin": "https://admin.example.com",
            },
        )
        self.assertEqual(st, 303)

        st, _, _ = await _http_req(
            port,
            "POST",
            "/admin/logout",
            headers={
                "Host": "admin.example.com",
                "X-Forwarded-Proto": "https",
                "Origin": "http://admin.example.com",
            },
        )
        self.assertEqual(st, 403)


if __name__ == "__main__":
    unittest.main()
