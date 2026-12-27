"""Unit tests for /api/web/v1 config defaults, SHA-256 auth store, and transport security."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from pes18_server.config import ServerConfig
from pes18_server.database import Database
from pes18_server.store.web_auth_store import WEB_LOGIN_CODE_TTL, WEB_SESSION_TTL, sha256_hex
from pes18_server.webapi.web_security import (
    WebRateLimiter,
    check_web_https,
    is_loopback_ip,
    match_cors_origin,
    resolve_client_ip,
)


class TestWebConfigAndStore(unittest.TestCase):
    def test_config_defaults_and_loading(self) -> None:
        cfg = ServerConfig()
        self.assertEqual(cfg.web_auth_code_policy, "localhost_only")
        self.assertEqual(cfg.web_auth_ip_lease_sec, 900)
        self.assertEqual(cfg.web_cors_origins, [])
        self.assertFalse(cfg.web_require_https)
        self.assertEqual(cfg.trusted_proxies, [])

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "cfg.json"
            p.write_text(
                json.dumps(
                    {
                        "server": {
                            "web_auth_code_policy": "active_session_ip",
                            "web_auth_ip_lease_sec": 300,
                            "web_cors_origins": ["https://web.example.com"],
                            "web_require_https": True,
                            "trusted_proxies": ["127.0.0.1", "10.0.0.0/8"],
                            "launcher_version_path": "dlc/custom_launcher.json",
                        }
                    }
                ),
                encoding="utf-8",
            )
            loaded = ServerConfig.load(p)
            self.assertEqual(loaded.web_auth_code_policy, "active_session_ip")
            self.assertEqual(loaded.web_auth_ip_lease_sec, 300)
            self.assertEqual(loaded.web_cors_origins, ["https://web.example.com"])
            self.assertTrue(loaded.web_require_https)
            self.assertEqual(loaded.trusted_proxies, ["127.0.0.1", "10.0.0.0/8"])
            self.assertEqual(loaded.launcher_version_path, "dlc/custom_launcher.json")

    def test_hashed_single_use_code_and_1h_bearer_session_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Database(Path(td) / "auth.db")
            try:
                acc_id = db.get_or_create_account("110000100000666", steam_id="76561197960267366")
                ok, player = db.create_player(acc_id, "WebPlayer")
                self.assertTrue(ok)
                assert not isinstance(player, str)

                # Mint code1, then code2 -> code1 is invalidated immediately
                code1, exp1 = db.create_web_login_code(acc_id, player.pid, now=1000)
                self.assertEqual(exp1, 1000 + WEB_LOGIN_CODE_TTL)
                code2, exp2 = db.create_web_login_code(acc_id, player.pid, now=1005)
                self.assertEqual(exp2, 1005 + WEB_LOGIN_CODE_TTL)

                # Plaintext code must NOT exist in SQLite; only SHA-256 hex digest is stored
                rows = db._conn.execute("SELECT code_hash FROM web_login_codes").fetchall()
                self.assertEqual([r["code_hash"] for r in rows], [sha256_hex(code2)])
                self.assertNotIn(code2, [r["code_hash"] for r in rows])

                # code1 rejected; expired code2 rejected
                self.assertIsNone(db.exchange_web_login_code(code1, now=1006))
                self.assertIsNone(db.exchange_web_login_code(code2, now=1005 + WEB_LOGIN_CODE_TTL))

                # Valid exchange succeeds once; replay fails immediately
                ex = db.exchange_web_login_code(code2, now=1010)
                self.assertIsNotNone(ex)
                assert ex is not None
                self.assertEqual(ex["expires_in"], WEB_SESSION_TTL)
                self.assertEqual(ex["expires_at"], 1010 + WEB_SESSION_TTL)
                self.assertEqual(ex["player"]["pid"], player.pid)
                self.assertIsNone(db.exchange_web_login_code(code2, now=1011))

                # Token stored only as SHA-256 digest
                token = ex["token"]
                s_rows = db._conn.execute("SELECT token_hash FROM web_sessions").fetchall()
                self.assertEqual([r["token_hash"] for r in s_rows], [sha256_hex(token)])

                # Valid before 1h expiry, expired at/after 1h (and lazily pruned)
                state, sess = db.resolve_web_session(token, now=1010 + WEB_SESSION_TTL - 1)
                self.assertEqual(state, "ok")
                self.assertEqual(sess["pid"], player.pid)  # type: ignore[index]

                state_exp, sess_exp = db.resolve_web_session(token, now=1010 + WEB_SESSION_TTL)
                self.assertEqual(state_exp, "expired")
                self.assertIsNone(sess_exp)
                self.assertEqual(db._conn.execute("SELECT COUNT(*) FROM web_sessions").fetchone()[0], 0)

                # Admin unlink revokes active sessions for that account
                code3, _ = db.create_web_login_code(acc_id, player.pid, now=5000)
                ex3 = db.exchange_web_login_code(code3, now=5005)
                assert ex3 is not None
                ok_unlink, _, _ = db.admin_set_account_steam_id(acc_id, "")
                self.assertTrue(ok_unlink)
                self.assertEqual(db.resolve_web_session(ex3["token"], now=5010), ("unauthorized", None))
            finally:
                db.close()


class TestWebSecurityHelpers(unittest.TestCase):
    def test_resolve_client_ip_and_untrusted_proxy_rejection(self) -> None:
        # Direct loopback with no forwarding headers -> trusted
        ip, untrusted, err = resolve_client_ip("127.0.0.1", {}, [])
        self.assertEqual((ip, untrusted, err), ("127.0.0.1", False, ""))
        self.assertTrue(is_loopback_ip("::ffff:127.0.0.1"))
        self.assertTrue(is_loopback_ip("::1"))

        # Any forwarding header with empty trusted_proxies -> flagged untrusted even from 127.0.0.1
        for hdr in ("x-forwarded-for", "forwarded", "x-real-ip", "cf-connecting-ip", "true-client-ip"):
            val = "for=203.0.113.5" if hdr == "forwarded" else "203.0.113.5"
            _, untrusted, _ = resolve_client_ip("127.0.0.1", {hdr: val}, [])
            self.assertTrue(untrusted, f"Header {hdr} from unconfigured proxy must be untrusted")

        # Trusted proxy extracts rightmost non-trusted hop
        ip, untrusted, err = resolve_client_ip(
            "127.0.0.1",
            {"x-forwarded-for": "198.51.100.1, 203.0.113.9, 10.0.0.2"},
            ["127.0.0.1", "10.0.0.0/8"],
        )
        self.assertEqual((ip, untrusted, err), ("203.0.113.9", False, ""))

        # Forwarded header parsing
        ip, untrusted, err = resolve_client_ip(
            "127.0.0.1",
            {"forwarded": 'for="[2001:db8::1]:443";proto=https'},
            ["127.0.0.1"],
        )
        self.assertEqual((ip, untrusted, err), ("2001:db8::1", False, ""))

        # Malformed forwarding header from trusted proxy returns error
        ip, untrusted, err = resolve_client_ip("127.0.0.1", {"x-forwarded-for": "not-an-ip"}, ["127.0.0.1"])
        self.assertEqual(ip, "")
        self.assertFalse(untrusted)
        self.assertTrue(err)

    def test_https_cors_and_rate_limiter(self) -> None:
        cfg = ServerConfig(web_require_https=True, trusted_proxies=["127.0.0.1"])
        self.assertFalse(check_web_https("127.0.0.1", {}, cfg))
        self.assertFalse(check_web_https("192.168.1.5", {"x-forwarded-proto": "https"}, cfg))
        self.assertTrue(check_web_https("127.0.0.1", {"x-forwarded-proto": "https"}, cfg))

        # Exact case-sensitive CORS, wildcard ignored
        self.assertEqual(match_cors_origin({"origin": "https://App.Example.com"}, ["*", "https://app.example.com"]), (None, True))
        self.assertEqual(match_cors_origin({"origin": "https://app.example.com"}, ["https://app.example.com"]), ("https://app.example.com", True))
        self.assertEqual(match_cors_origin({}, ["https://app.example.com"]), (None, False))

        # Per-bucket sliding window
        rl = WebRateLimiter({"auth_code_steam": (2, 60.0)})
        self.assertEqual(rl.allow("auth_code_steam", "76561197960267366", now=10.0)[0], True)
        self.assertEqual(rl.allow("auth_code_steam", "76561197960267366", now=20.0)[0], True)
        ok, retry = rl.allow("auth_code_steam", "76561197960267366", now=30.0)
        self.assertFalse(ok)
        self.assertGreaterEqual(retry, 1)
        self.assertEqual(rl.allow("auth_code_steam", "76561197960267366", now=71.0)[0], True)


if __name__ == "__main__":
    unittest.main()
