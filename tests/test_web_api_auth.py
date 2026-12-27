"""HTTP integration tests for /api/web/v1 auth code, Bearer session, logout, profile, and stats."""

from __future__ import annotations

import asyncio
import json
import unittest

from pes18_server.config import RESULT_OK
from pes18_server.webapi.web_security import WebRateLimiter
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


class TestWebApiAuthAndMe(ServerTestCase):
    async def test_full_launcher_handoff_bearer_profile_stats_and_logout(self) -> None:
        port = self.http.bound_port
        # 1) Player logs into TCP server with 15-char hex SteamID64 & creates a player
        r, w = await asyncio.open_connection("127.0.0.1", self.tcp.bound_port)
        seq = 1
        try:
            resp, seq = await self._rpc(
                r, w, seq,
                {"msgid": "CMD_LOGIN", "rqid": 1, "svrtype": "MENU", "username": "110000100000666"},
            )
            self.assertEqual(resp["result"], RESULT_OK)
            resp, seq = await self._rpc(
                r, w, seq,
                {"msgid": "CMD_CREATE_PLAYER", "rqid": 2, "svrtype": "MENU", "name": "Ritmada"},
            )
            self.assertEqual(resp["result"], RESULT_OK)
            pid = int(resp["pid"])
            resp, seq = await self._rpc(
                r, w, seq,
                {"msgid": "CMD_SET_CURRENTPLAYER", "rqid": 3, "svrtype": "MENU", "name": "Ritmada"},
            )
            self.assertEqual(resp["result"], RESULT_OK)

            # Record a match and teamplay rating for stats verification
            opp_acc = self.db.get_or_create_account("110000100000777", steam_id="76561197960267639")
            _, opp = self.db.create_player(opp_acc, "RivalFC")
            assert not isinstance(opp, str)
            self.db.record_match_result(
                match_id="m_101",
                room_id=1,
                home_pid=pid,
                away_pid=opp.pid,
                home_team_id=109,
                away_team_id=108,
                home_score=2,
                away_score=1,
                winner_side="WINNER_HOME",
                match_category="RANK_MATCH",
            )
            self.db.record_position_rating(pid, "position_CF", 700)

            # 2) Mint one-time code under default localhost_only policy
            st, hdrs, body = await _http_req(
                port,
                "POST",
                "/api/web/v1/auth/code",
                json.dumps({"steam_id": "76561197960267366"}).encode(),
                headers={"Content-Type": "application/json"},
            )
            self.assertEqual(st, 200)
            self.assertEqual(hdrs.get("cache-control"), "no-store")
            self.assertNotIn("set-cookie", hdrs)
            code_data = json.loads(body)
            self.assertEqual(code_data["expires_in"], 60)
            code = code_data["code"]

            # 3) Exchange code for 1-hour Bearer token (no Set-Cookie)
            st, hdrs, body = await _http_req(
                port,
                "POST",
                "/api/web/v1/auth/exchange",
                json.dumps({"code": code}).encode(),
                headers={"Content-Type": "application/json"},
            )
            self.assertEqual(st, 200)
            self.assertNotIn("set-cookie", hdrs)
            ex = json.loads(body)
            self.assertEqual(ex["session"]["token_type"], "Bearer")
            self.assertEqual(ex["session"]["expires_in"], 3600)
            self.assertEqual(ex["player"]["pid"], pid)
            token = ex["session"]["token"]

            # Replay of same code fails with 401 INVALID_CODE
            st, _, body = await _http_req(
                port, "POST", "/api/web/v1/auth/exchange", json.dumps({"code": code}).encode()
            )
            self.assertEqual(st, 401)
            self.assertEqual(json.loads(body)["error"]["code"], "INVALID_CODE")

            # 4) GET /me/profile requires Bearer (ignores Cookie), rejects ?pid=
            st, _, _ = await _http_req(
                port, "GET", "/api/web/v1/me/profile", headers={"Cookie": f"session={token}"}
            )
            self.assertEqual(st, 401)

            bearer = {"Authorization": f"Bearer {token}"}
            st, _, body = await _http_req(port, "GET", f"/api/web/v1/me/profile?pid={opp.pid}", headers=bearer)
            self.assertEqual(st, 400)
            self.assertEqual(json.loads(body)["error"]["code"], "INVALID_PARAM")

            st, hdrs, body = await _http_req(port, "GET", "/api/web/v1/me/profile", headers=bearer)
            self.assertEqual(st, 200)
            self.assertNotIn("set-cookie", hdrs)
            prof = json.loads(body)["profile"]
            self.assertEqual(prof["pid"], pid)
            self.assertEqual(prof["steam_id"], "76561197960267366")
            self.assertEqual(prof["name"], "Ritmada")
            self.assertTrue(prof["is_online"])
            self.assertIsNone(prof["myclub"])
            for secret_key in ("password_hash", "psid_high", "psid_low", "xb1_device_id", "username"):
                self.assertNotIn(secret_key, prof)

            # 5) GET /me/stats returns stats & recent matches without opponent IDs
            st, _, body = await _http_req(port, "GET", "/api/web/v1/me/stats?category=RANK&limit=5", headers=bearer)
            self.assertEqual(st, 200)
            stats = json.loads(body)
            self.assertEqual(stats["pid"], pid)
            self.assertEqual(stats["overall"]["win_num"], 1)
            self.assertEqual(stats["teamplay_positions"]["total_games"], 1)
            self.assertEqual(len(stats["recent_matches"]), 1)
            m0 = stats["recent_matches"][0]
            self.assertEqual(m0["opponent_name"], "RivalFC")
            self.assertEqual(m0["side"], "HOME")
            self.assertNotIn("away_pid", m0)
            self.assertNotIn("opponent_pid", m0)

            # Invalid category or pid param -> 400
            self.assertEqual((await _http_req(port, "GET", "/api/web/v1/me/stats?category=BOGUS", headers=bearer))[0], 400)
            self.assertEqual((await _http_req(port, "GET", f"/api/web/v1/me/stats?pid={opp.pid}", headers=bearer))[0], 400)

            # 6) POST /auth/logout revokes Bearer token without closing TCP game session
            st, _, body = await _http_req(port, "POST", "/api/web/v1/auth/logout", b"{}", headers=bearer)
            self.assertEqual(st, 200)
            self.assertTrue(json.loads(body)["ok"])
            self.assertEqual((await _http_req(port, "GET", "/api/web/v1/me/profile", headers=bearer))[0], 401)
            # Active TCP session is still alive
            hb, seq = await self._rpc(r, w, seq, {"msgid": "CMD_SEND_HEARTBEAT", "rqid": 4})
            self.assertEqual(hb["result"], RESULT_OK)
        finally:
            w.close()
            await w.wait_closed()

    async def test_auth_code_policies_proxy_rejection_and_rate_limits(self) -> None:
        port = self.http.bound_port
        acc_id = self.db.get_or_create_account("110000100000666", steam_id="76561197960267366")
        self.db.create_player(acc_id, "PolicyTester")
        # Account with NO player yet must also return identical 403 CODE_REQUEST_DENIED
        self.db.get_or_create_account("110000100000667", steam_id="76561197960267367")

        # Enumeration protection: unknown steam_id & no-player account -> identical 403
        for sid in ("76561198099999999", "76561197960267367"):
            st, _, body = await _http_req(
                port, "POST", "/api/web/v1/auth/code", json.dumps({"steam_id": sid}).encode()
            )
            self.assertEqual(st, 403)
            self.assertEqual(json.loads(body)["error"]["code"], "CODE_REQUEST_DENIED")

        # Reject untrusted forwarding headers on localhost_only (all 5 headers)
        self.http._web_rate_limiter = WebRateLimiter({"auth_code_ip": (100, 60.0), "auth_code_steam": (100, 60.0)})
        for hdr, val in (
            ("X-Forwarded-For", "127.0.0.1"),
            ("Forwarded", "for=127.0.0.1"),
            ("X-Real-IP", "127.0.0.1"),
            ("CF-Connecting-IP", "127.0.0.1"),
            ("True-Client-IP", "127.0.0.1"),
        ):
            st, _, body = await _http_req(
                port,
                "POST",
                "/api/web/v1/auth/code",
                json.dumps({"steam_id": "76561197960267366"}).encode(),
                headers={hdr: val},
            )
            self.assertEqual(st, 403, f"Untrusted {hdr} must be rejected")
            self.assertEqual(json.loads(body)["error"]["code"], "CODE_REQUEST_DENIED")

        # Trusted proxy resolving to non-loopback -> 403; resolving to loopback -> 200
        self.cfg.trusted_proxies = ["127.0.0.1"]
        st, _, _ = await _http_req(
            port,
            "POST",
            "/api/web/v1/auth/code",
            json.dumps({"steam_id": "76561197960267366"}).encode(),
            headers={"X-Forwarded-For": "203.0.113.55"},
        )
        self.assertEqual(st, 403)
        st, _, _ = await _http_req(
            port,
            "POST",
            "/api/web/v1/auth/code",
            json.dumps({"steam_id": "76561197960267366"}).encode(),
            headers={"X-Forwarded-For": "127.0.0.1"},
        )
        self.assertEqual(st, 200)
        self.cfg.trusted_proxies = []

        # Opt-in active_session_ip policy: denied without TCP login, allowed with TCP login
        self.cfg.web_auth_code_policy = "active_session_ip"
        st, _, body = await _http_req(
            port, "POST", "/api/web/v1/auth/code", json.dumps({"steam_id": "76561197960267366"}).encode()
        )
        self.assertEqual(st, 403)
        self.assertEqual(json.loads(body)["error"]["code"], "CODE_REQUEST_DENIED")

        r, w = await asyncio.open_connection("127.0.0.1", self.tcp.bound_port)
        try:
            await self._rpc(
                r, w, 1,
                {"msgid": "CMD_LOGIN", "rqid": 1, "svrtype": "MENU", "username": "110000100000666"},
            )
            st, _, _ = await _http_req(
                port, "POST", "/api/web/v1/auth/code", json.dumps({"steam_id": "76561197960267366"}).encode()
            )
            self.assertEqual(st, 200)
        finally:
            w.close()
            await w.wait_closed()

        # Per-endpoint rate limit returns 429 + Retry-After
        self.cfg.web_auth_code_policy = "localhost_only"
        self.http._web_rate_limiter = WebRateLimiter({"auth_code_ip": (5, 60.0), "auth_code_steam": (2, 60.0)})
        self.assertEqual(
            (await _http_req(port, "POST", "/api/web/v1/auth/code", json.dumps({"steam_id": "76561197960267366"}).encode()))[0],
            200,
        )
        self.assertEqual(
            (await _http_req(port, "POST", "/api/web/v1/auth/code", json.dumps({"steam_id": "76561197960267366"}).encode()))[0],
            200,
        )
        st, hdrs, body = await _http_req(
            port, "POST", "/api/web/v1/auth/code", json.dumps({"steam_id": "76561197960267366"}).encode()
        )
        self.assertEqual(st, 429)
        self.assertEqual(json.loads(body)["error"]["code"], "RATE_LIMITED")
        self.assertIn("retry-after", hdrs)

    async def test_denied_auth_code_requests_do_not_consume_steam_quota(self) -> None:
        port = self.http.bound_port
        acc_id = self.db.get_or_create_account("110000100000666", steam_id="76561197960267366")
        self.db.create_player(acc_id, "QuotaGuard")
        payload = json.dumps({"steam_id": "76561197960267366"}).encode()

        self.cfg.web_auth_code_policy = "localhost_only"
        self.http._web_rate_limiter = WebRateLimiter({"auth_code_ip": (20, 60.0), "auth_code_steam": (2, 60.0)})

        # Denied requests via untrusted proxy header, remote proxied IP, and missing active_session_ip
        for _ in range(3):
            st, _, _ = await _http_req(
                port, "POST", "/api/web/v1/auth/code", payload, headers={"X-Forwarded-For": "127.0.0.1"}
            )
            self.assertEqual(st, 403)

        self.cfg.trusted_proxies = ["127.0.0.1"]
        for _ in range(3):
            st, _, _ = await _http_req(
                port, "POST", "/api/web/v1/auth/code", payload, headers={"X-Forwarded-For": "203.0.113.77"}
            )
            self.assertEqual(st, 403)
        self.cfg.trusted_proxies = []

        self.cfg.web_auth_code_policy = "active_session_ip"
        for _ in range(3):
            st, _, _ = await _http_req(port, "POST", "/api/web/v1/auth/code", payload)
            self.assertEqual(st, 403)

        # Legitimate caller still has the full 2-request SteamID quota intact
        self.cfg.web_auth_code_policy = "localhost_only"
        self.assertEqual((await _http_req(port, "POST", "/api/web/v1/auth/code", payload))[0], 200)
        self.assertEqual((await _http_req(port, "POST", "/api/web/v1/auth/code", payload))[0], 200)
        st, hdrs, body = await _http_req(port, "POST", "/api/web/v1/auth/code", payload)
        self.assertEqual(st, 429)
        self.assertEqual(json.loads(body)["error"]["code"], "RATE_LIMITED")
        self.assertIn("retry-after", hdrs)

        # Per-IP limit still runs first even on denied requests
        self.http._web_rate_limiter = WebRateLimiter({"auth_code_ip": (2, 60.0), "auth_code_steam": (10, 60.0)})
        self.assertEqual(
            (await _http_req(port, "POST", "/api/web/v1/auth/code", payload, headers={"X-Forwarded-For": "127.0.0.1"}))[0],
            403,
        )
        self.assertEqual(
            (await _http_req(port, "POST", "/api/web/v1/auth/code", payload, headers={"X-Forwarded-For": "127.0.0.1"}))[0],
            403,
        )
        st, _, body = await _http_req(
            port, "POST", "/api/web/v1/auth/code", payload, headers={"X-Forwarded-For": "127.0.0.1"}
        )
        self.assertEqual(st, 429)
        self.assertEqual(json.loads(body)["error"]["code"], "RATE_LIMITED")


if __name__ == "__main__":
    unittest.main()
