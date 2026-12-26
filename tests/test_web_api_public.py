"""HTTP integration tests for public /api/web/v1/* endpoints, CORS, HTTPS, and compatibility."""

from __future__ import annotations

import asyncio
import json
import unittest
from pathlib import Path

from pes18_server.config import LobbyConfig
from tests.helpers import ServerTestCase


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


class TestWebApiPublic(ServerTestCase):
    async def test_status_modes_launcher_and_changelog(self) -> None:
        port = self.http.bound_port
        self.cfg.lobbies = [
            LobbyConfig(lobby_id=1, name="Free", lobby_type="FREE"),
            LobbyConfig(lobby_id=2, name="myClub", lobby_type="MYCLUB"),
            LobbyConfig(lobby_id=3, name="TeamPlay", lobby_type="MULTI"),
        ]

        # Create active room & match to verify live counts
        acc_id = self.db.get_or_create_account("110000100000666", steam_id="76561197960267366")
        _, p = self.db.create_player(acc_id, "StatusTester")
        assert not isinstance(p, str)
        rm = self.db.create_room(lobby_id=1, owner_pid=p.pid, name="Friendly1")
        rm.state = "MATCH"

        st, hdrs, body = await _http_req(port, "GET", "/api/web/v1/status")
        self.assertEqual(st, 200)
        self.assertEqual(hdrs.get("cache-control"), "no-store")
        self.assertNotIn("set-cookie", hdrs)
        data = json.loads(body)
        self.assertTrue(data["ok"])
        self.assertEqual(data["status"], "online")
        self.assertEqual(data["versions"]["game"], self.cfg.version)
        self.assertEqual(data["counts"]["active_lobbies"], 1)
        self.assertEqual(data["counts"]["live_matches"], 1)
        self.assertIn("gate_tcp", data["ports"])

        # Maintenance mode reflects cfg.maintenance_warn
        self.cfg.maintenance_warn = 1
        self.cfg.maintenance_time = "10:00-11:00 UTC"
        st, _, body = await _http_req(port, "GET", "/api/web/v1/status")
        self.assertEqual(json.loads(body)["status"], "maintenance")
        self.assertTrue(json.loads(body)["maintenance"]["active"])
        self.cfg.maintenance_warn = 0

        # GET /modes returns all 8 modes with live counts
        st, _, body = await _http_req(port, "GET", "/api/web/v1/modes")
        self.assertEqual(st, 200)
        modes = {m["id"]: m for m in json.loads(body)["modes"]}
        self.assertEqual(len(modes), 8)
        self.assertEqual(modes["friendly-match-lobby"]["active_rooms"], 1)
        self.assertEqual(modes["friendly-match-lobby"]["active_matches"], 1)

        # GET /launcher -> 503 when launcher_version.json missing
        st, _, body = await _http_req(port, "GET", "/api/web/v1/launcher")
        self.assertEqual(st, 503)
        self.assertEqual(json.loads(body)["error"]["code"], "LAUNCHER_META_UNAVAILABLE")

        # Write dlc/launcher_version.json + dlc/patch_manifest.json
        dlc_dir = Path(self.cfg.dlc_dir)
        dlc_dir.mkdir(parents=True, exist_ok=True)
        (dlc_dir / "launcher_version.json").write_text(
            json.dumps(
                {
                    "minimum_version": "1.3.0",
                    "latest_version": "1.3.0",
                    "download_url": "https://example.com/Revived.Connect.exe",
                    "size": 123456,
                    "sha256": "abc123",
                    "signature": "sig==",
                    "changelog": ["Signed updates", "Mirror fallback"],
                }
            ),
            encoding="utf-8",
        )
        (dlc_dir / "patch_manifest.json").write_text(
            json.dumps({"files": [{"name": "a.cpk"}, {"name": "b.cpk"}]}),
            encoding="utf-8",
        )
        st, _, body = await _http_req(port, "GET", "/api/web/v1/launcher")
        self.assertEqual(st, 200)
        ldata = json.loads(body)
        self.assertEqual(ldata["release"]["latest_version"], "1.3.0")
        self.assertEqual(ldata["patch_catalog"], {"available": True, "package_count": 2})

        # GET /changelog combines launcher_version.json + announcements and validates limit
        st, _, body = await _http_req(port, "GET", "/api/web/v1/changelog?limit=10")
        self.assertEqual(st, 200)
        cdata = json.loads(body)
        self.assertEqual(cdata["items"][0]["id"], "launcher-1.3.0")
        self.assertGreaterEqual(len(cdata["announcements"]), 1)

        st, _, body = await _http_req(port, "GET", "/api/web/v1/changelog?limit=999")
        self.assertEqual(st, 400)
        self.assertEqual(json.loads(body)["error"]["code"], "INVALID_PARAM")

    async def test_cors_https_errors_deferred_name_and_existing_routes_intact(self) -> None:
        port = self.http.bound_port
        self.cfg.admin_token = "adm-secret"
        self.cfg.web_cors_origins = ["https://web.example.com", "*"]

        # Allowed origin preflight -> 204, no Allow-Credentials
        st, hdrs, body = await _http_req(
            port, "OPTIONS", "/api/web/v1/status", headers={"Origin": "https://web.example.com"}
        )
        self.assertEqual(st, 204)
        self.assertEqual(body, b"")
        self.assertEqual(hdrs.get("access-control-allow-origin"), "https://web.example.com")
        self.assertIn("PATCH", hdrs.get("access-control-allow-methods", ""))
        self.assertEqual(hdrs.get("vary"), "Origin")
        self.assertNotIn("access-control-allow-credentials", hdrs)
        self.assertEqual(hdrs.get("cache-control"), "no-store")

        # Disallowed origin preflight and GET -> 403 ORIGIN_NOT_ALLOWED (no ACAO)
        for method in ("OPTIONS", "GET"):
            st, hdrs, body = await _http_req(
                port, method, "/api/web/v1/status", headers={"Origin": "https://evil.example.com"}
            )
            self.assertEqual(st, 403)
            self.assertEqual(json.loads(body)["error"]["code"], "ORIGIN_NOT_ALLOWED")
            self.assertNotIn("access-control-allow-origin", hdrs)

        # Admin routes MUST NEVER emit CORS headers even with allowlisted Origin, and remain protected
        st, hdrs, _ = await _http_req(
            port, "GET", "/api/accounts", headers={"Origin": "https://web.example.com"}
        )
        self.assertEqual(st, 401)
        self.assertNotIn("access-control-allow-origin", hdrs)

        st, hdrs, _ = await _http_req(
            port,
            "GET",
            "/api/accounts",
            headers={"Origin": "https://web.example.com", "Authorization": "Bearer adm-secret"},
        )
        self.assertEqual(st, 200)
        self.assertNotIn("access-control-allow-origin", hdrs)

        # HTTPS enforcement requires trusted_proxies + X-Forwarded-Proto: https (including OPTIONS)
        self.cfg.web_require_https = True
        self.cfg.trusted_proxies = []
        st, _, body = await _http_req(
            port, "GET", "/api/web/v1/status", headers={"X-Forwarded-Proto": "https"}
        )
        self.assertEqual(st, 403)
        self.assertEqual(json.loads(body)["error"]["code"], "HTTPS_REQUIRED")

        st, _, body = await _http_req(
            port, "OPTIONS", "/api/web/v1/status", headers={"Origin": "https://web.example.com"}
        )
        self.assertEqual(st, 403)
        self.assertEqual(json.loads(body)["error"]["code"], "HTTPS_REQUIRED")

        self.cfg.trusted_proxies = ["127.0.0.1"]
        st, _, _ = await _http_req(
            port, "GET", "/api/web/v1/status", headers={"X-Forwarded-Proto": "https"}
        )
        self.assertEqual(st, 200)
        self.cfg.web_require_https = False
        self.cfg.trusted_proxies = []

        # PATCH /api/web/v1/me/name requires Bearer auth (401); unknown path -> 404
        st, _, body = await _http_req(port, "PATCH", "/api/web/v1/me/name", b'{"name":"New"}')
        self.assertEqual(st, 401)
        self.assertEqual(json.loads(body)["error"]["code"], "UNAUTHORIZED")

        st, _, body = await _http_req(port, "GET", "/api/web/v1/nonexistent")
        self.assertEqual(st, 404)
        self.assertEqual(json.loads(body)["error"]["code"], "NOT_FOUND")

        # Wrong HTTP method -> 405 with Allow header
        st, hdrs, body = await _http_req(port, "POST", "/api/web/v1/status", b"{}")
        self.assertEqual(st, 405)
        self.assertIn("GET", hdrs.get("allow", ""))
        self.assertEqual(json.loads(body)["error"]["code"], "METHOD_NOT_ALLOWED")

        # Body > 64 KiB -> 413 PAYLOAD_TOO_LARGE JSON
        st, _, body = await _http_req(port, "POST", "/api/web/v1/auth/exchange", b"x" * (65 * 1024))
        self.assertEqual(st, 413)
        self.assertEqual(json.loads(body)["error"]["code"], "PAYLOAD_TOO_LARGE")

        # Existing game / portal / dlc endpoints stay intact
        dlc_dir = Path(self.cfg.dlc_dir)
        dlc_dir.mkdir(parents=True, exist_ok=True)
        (dlc_dir / "sample.bin").write_bytes(b"DLCBYTES")
        self.assertEqual((await _http_req(port, "GET", "/ntl/api/GateInfo.php"))[0], 200)
        self.assertEqual((await _http_req(port, "GET", "/health"))[0], 200)
        st, _, dlc_data = await _http_req(port, "GET", "/dlc/sample.bin")
        self.assertEqual(st, 200)
        self.assertEqual(dlc_data, b"DLCBYTES")


if __name__ == "__main__":
    unittest.main()
