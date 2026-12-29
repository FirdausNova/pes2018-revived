"""Tests for scrypt account passwords, case-insensitive login, session revocation, and admin roles."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from pes18_server.config import ServerConfig
from pes18_server.database import Database
from pes18_server.httpd.http_server import Pes18HttpServer
from pes18_server.password_auth import hash_password, validate_password_policy, verify_password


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
            kl = k.strip().lower()
            out_hdrs[kl] = f"{out_hdrs[kl]}\n{v.strip()}" if kl in out_hdrs else v.strip()
    return status, out_hdrs, payload


def _cookie_value(set_cookie_hdr: str, name: str) -> str:
    for line in set_cookie_hdr.split("\n"):
        part = line.split(";", 1)[0].strip()
        if part.startswith(f"{name}="):
            return part[len(name) + 1 :]
    return ""


class PasswordHashingAndMigrationTests(unittest.TestCase):
    def test_scrypt_hashing_random_salt_and_policy(self) -> None:
        h1 = hash_password("Secret Pass 123!")
        h2 = hash_password("Secret Pass 123!")
        self.assertTrue(h1.startswith("scrypt$16384$8$1$"))
        self.assertNotEqual(h1, h2)
        self.assertTrue(verify_password("Secret Pass 123!", h1))
        self.assertTrue(verify_password("Secret Pass 123!", h2))
        self.assertFalse(verify_password("Secret Pass 123", h1))
        self.assertFalse(verify_password("Secret Pass 123!", "plain$bad"))
        self.assertFalse(verify_password("Secret Pass 123!", ""))

        self.assertFalse(validate_password_policy("short7!")[0])
        self.assertFalse(validate_password_policy("a" * 129)[0])
        self.assertFalse(validate_password_policy("bad\npassword")[0])
        self.assertTrue(validate_password_policy("  valid pass  ")[0])
        self.assertEqual(validate_password_policy("  valid pass  ")[1], "  valid pass  ")

    def test_legacy_database_migration_preserves_accounts_and_sessions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "legacy.db"
            conn = sqlite3.connect(db_path)
            conn.executescript(
                """
                CREATE TABLE accounts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT UNIQUE NOT NULL,
                    steam_id TEXT DEFAULT '',
                    password_hash TEXT DEFAULT '',
                    created_at INTEGER NOT NULL
                );
                CREATE TABLE web_sessions (
                    token_hash TEXT PRIMARY KEY,
                    account_id INTEGER NOT NULL,
                    pid INTEGER NOT NULL,
                    created_at INTEGER NOT NULL,
                    expires_at INTEGER NOT NULL
                );
                INSERT INTO accounts (username, steam_id, password_hash, created_at)
                VALUES ('110000100000666', '76561197960267366', '', 1700000000);
                INSERT INTO web_sessions (token_hash, account_id, pid, created_at, expires_at)
                VALUES ('abc123', 1, 1, 1700000000, 2900000000);
                """
            )
            conn.commit()
            conn.close()

            db = Database(db_path)
            try:
                acc = db.get_account_by_id(1)
                assert acc is not None
                self.assertEqual(acc.role, "player")
                self.assertFalse(acc.has_password)
                self.assertEqual(acc.password_updated_at, 0)
                ws_cols = {str(r["name"]) for r in db._conn.execute("PRAGMA table_info(web_sessions)").fetchall()}
                self.assertIn("auth_method", ws_cols)
                row = db._conn.execute("SELECT auth_method FROM web_sessions WHERE token_hash = 'abc123'").fetchone()
                self.assertEqual(row["auth_method"], "launcher_code")
            finally:
                db.close()


class WebPasswordAndAdminRoleTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test.db"
        self.cfg = ServerConfig(
            bind_host="127.0.0.1",
            public_host="127.0.0.1",
            http_port=0,
            db_path=str(self.db_path),
            dlc_dir=str(Path(self._tmp.name) / "dlc"),
            admin_token="backup-admin-tok-01",
            web_auth_code_policy="localhost_only",
        )
        self.db = Database(self.db_path)
        self.http = Pes18HttpServer(self.cfg, self.db)
        await self.http.start()
        self.port = self.http.bound_port

        self.acc_id = self.db.get_or_create_account("110000100000666", steam_id="76561197960267366")
        ok, player = self.db.create_player(self.acc_id, "AliceStar")
        assert ok and not isinstance(player, str)
        self.pid = player.pid

    async def asyncTearDown(self) -> None:
        await self.http.stop()
        self.db.close()
        self._tmp.cleanup()

    async def _launcher_session(self) -> str:
        code, _ = self.db.create_web_login_code(self.acc_id, self.pid)
        st, _, raw = await _raw_http(
            self.port,
            "POST",
            "/api/web/v1/auth/exchange",
            json.dumps({"code": code}).encode("utf-8"),
            {"Content-Type": "application/json"},
        )
        self.assertEqual(st, 200)
        return json.loads(raw)["session"]["token"]

    async def test_first_password_requires_launcher_revokes_other_sessions_and_login_works(self) -> None:
        # Non-launcher session must be rejected for initial password setup
        non_launcher = self.db.create_web_session(self.acc_id, self.pid, auth_method="password")
        assert non_launcher is not None
        st0, _, body0 = await _raw_http(
            self.port,
            "POST",
            "/api/web/v1/me/password",
            json.dumps({"new_password": "MyFirstPass!1"}).encode("utf-8"),
            {"Authorization": f"Bearer {non_launcher['token']}", "Content-Type": "application/json"},
        )
        self.assertEqual(st0, 403)
        self.assertEqual(json.loads(body0)["error"]["code"], "PASSWORD_SETUP_REQUIRES_LAUNCHER")

        # Create two launcher sessions; setting first password keeps current session & revokes the other
        tok_other = await self._launcher_session()
        tok_keep = await self._launcher_session()
        st1, _, body1 = await _raw_http(
            self.port,
            "POST",
            "/api/web/v1/me/password",
            json.dumps({"new_password": "MyFirstPass!1"}).encode("utf-8"),
            {"Authorization": f"Bearer {tok_keep}", "Content-Type": "application/json"},
        )
        self.assertEqual(st1, 200)
        d1 = json.loads(body1)
        self.assertEqual(d1["mode"], "created")
        self.assertEqual(d1["sessions_revoked"], "others")
        self.assertEqual(self.db.resolve_web_session(tok_keep)[0], "ok")
        self.assertEqual(self.db.resolve_web_session(tok_other)[0], "unauthorized")
        self.assertEqual(self.db.resolve_web_session(non_launcher["token"])[0], "unauthorized")

        # Profile exposes role & has_password, never password_hash
        st_p, _, body_p = await _raw_http(
            self.port, "GET", "/api/web/v1/me/profile", headers={"Authorization": f"Bearer {tok_keep}"}
        )
        self.assertEqual(st_p, 200)
        prof = json.loads(body_p)["profile"]
        self.assertEqual(prof["role"], "player")
        self.assertTrue(prof["has_password"])
        self.assertNotIn("password_hash", prof)

        # Case-insensitive player name login succeeds
        st_l, _, body_l = await _raw_http(
            self.port,
            "POST",
            "/api/web/v1/auth/login",
            json.dumps({"name": "aLiCeStAr", "password": "MyFirstPass!1"}).encode("utf-8"),
            {"Content-Type": "application/json"},
        )
        self.assertEqual(st_l, 200)
        login_tok = json.loads(body_l)["session"]["token"]
        self.assertEqual(self.db.resolve_web_session(login_tok)[1]["auth_method"], "password")

        # Changing password requires valid current_password and revokes ALL sessions (including current + admin)
        adm_tok, _ = self.db.create_admin_session(self.acc_id)
        st_bad, _, _ = await _raw_http(
            self.port,
            "POST",
            "/api/web/v1/me/password",
            json.dumps({"current_password": "WrongPass!9", "new_password": "MySecondPass!2"}).encode("utf-8"),
            {"Authorization": f"Bearer {login_tok}", "Content-Type": "application/json"},
        )
        self.assertEqual(st_bad, 401)
        self.assertEqual(self.db.resolve_web_session(login_tok)[0], "ok")

        st_ch, _, body_ch = await _raw_http(
            self.port,
            "POST",
            "/api/web/v1/me/password",
            json.dumps({"current_password": "MyFirstPass!1", "new_password": "MySecondPass!2"}).encode("utf-8"),
            {"Authorization": f"Bearer {login_tok}", "Content-Type": "application/json"},
        )
        self.assertEqual(st_ch, 200)
        self.assertEqual(json.loads(body_ch)["sessions_revoked"], "all")
        self.assertEqual(self.db.resolve_web_session(login_tok)[0], "unauthorized")
        self.assertEqual(self.db.resolve_web_session(tok_keep)[0], "unauthorized")
        self.assertIsNone(self.db.resolve_admin_session(adm_tok))

        # Old password rejected, new password works
        st_old, _, _ = await _raw_http(
            self.port,
            "POST",
            "/api/web/v1/auth/login",
            json.dumps({"name": "AliceStar", "password": "MyFirstPass!1"}).encode("utf-8"),
            {"Content-Type": "application/json"},
        )
        self.assertEqual(st_old, 401)
        st_new, _, _ = await _raw_http(
            self.port,
            "POST",
            "/api/web/v1/auth/login",
            json.dumps({"name": "alicestar", "password": "MySecondPass!2"}).encode("utf-8"),
            {"Content-Type": "application/json"},
        )
        self.assertEqual(st_new, 200)

    async def test_web_login_rate_limit_and_role_param_rejected(self) -> None:
        self.db.set_account_password_hash(self.acc_id, hash_password("RateLimitPass!1"))
        # 5 bad attempts for the same player name hit auth_login_account bucket on 6th
        for _ in range(5):
            st, _, _ = await _raw_http(
                self.port,
                "POST",
                "/api/web/v1/auth/login",
                json.dumps({"name": "AliceStar", "password": "WrongPassword!"}).encode("utf-8"),
                {"Content-Type": "application/json"},
            )
            self.assertEqual(st, 401)
        st6, hdrs6, body6 = await _raw_http(
            self.port,
            "POST",
            "/api/web/v1/auth/login",
            json.dumps({"name": "alicestar", "password": "RateLimitPass!1"}).encode("utf-8"),
            {"Content-Type": "application/json"},
        )
        self.assertEqual(st6, 429)
        self.assertIn("retry-after", hdrs6)
        self.assertEqual(json.loads(body6)["error"]["code"], "RATE_LIMITED")

        # Cannot set role through /api/web/v1/me/password
        tok = await self._launcher_session()
        st_r, _, _ = await _raw_http(
            self.port,
            "POST",
            "/api/web/v1/me/password",
            json.dumps({"new_password": "AnotherPass!9", "role": "admin"}).encode("utf-8"),
            {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
        )
        self.assertEqual(st_r, 400)

    async def test_admin_role_login_fallback_token_demotion_and_password_reset(self) -> None:
        self.db.set_account_password_hash(self.acc_id, hash_password("AdminSecret!9"))

        # Regular player cannot sign into /admin/login even with valid password
        st_no, hdrs_no, _ = await _raw_http(
            self.port, "POST", "/admin/login", b"name=AliceStar&password=AdminSecret!9"
        )
        self.assertEqual(st_no, 303)
        self.assertIn("/admin/login?err=", hdrs_no.get("location", ""))

        # Bootstrap via backup admin_token and promote AliceStar to admin
        st_tok, hdrs_tok, _ = await _raw_http(
            self.port, "POST", "/admin/login", b"token=backup-admin-tok-01"
        )
        self.assertEqual(st_tok, 303)
        self.assertEqual(hdrs_tok.get("location"), "/admin")
        tok_cookie = _cookie_value(hdrs_tok.get("set-cookie", ""), "pes18_admin")
        self.assertTrue(tok_cookie)

        st_prom, _, _ = await _raw_http(
            self.port,
            "POST",
            "/admin/account/role",
            f"account_id={self.acc_id}&role=admin".encode("utf-8"),
            {"Cookie": f"pes18_admin={tok_cookie}"},
        )
        self.assertEqual(st_prom, 303)

        # Now AliceStar (case-insensitive) can log into /admin/login with password
        st_ok, hdrs_ok, _ = await _raw_http(
            self.port, "POST", "/admin/login", b"name=alicestar&password=AdminSecret!9"
        )
        self.assertEqual(st_ok, 303)
        self.assertEqual(hdrs_ok.get("location"), "/admin")
        adm_cookie = _cookie_value(hdrs_ok.get("set-cookie", ""), "pes18_admin_session")
        self.assertTrue(adm_cookie)

        st_dash, _, dash_body = await _raw_http(
            self.port, "GET", "/admin", headers={"Cookie": f"pes18_admin_session={adm_cookie}"}
        )
        self.assertEqual(st_dash, 200)
        self.assertIn(b"ADMIN", dash_body)
        self.assertIn(b"/admin/account/password_reset", dash_body)

        # Even if admin_token is empty, /admin still requires auth when a passworded admin exists
        self.cfg.admin_token = ""
        st_unauth, hdrs_unauth, _ = await _raw_http(self.port, "GET", "/admin")
        self.assertEqual(st_unauth, 303)
        self.assertEqual(hdrs_unauth.get("location"), "/admin/login")
        self.cfg.admin_token = "backup-admin-tok-01"

        # Backup admin_token header still works for /api/*
        st_api, _, _ = await _raw_http(
            self.port, "GET", "/api/accounts", headers={"Authorization": "Bearer backup-admin-tok-01"}
        )
        self.assertEqual(st_api, 200)

        # Admin password reset revokes ALL web & admin sessions and clears password_hash
        web_tok = (self.db.create_web_session(self.acc_id, self.pid, auth_method="password") or {})["token"]
        st_rst, _, _ = await _raw_http(
            self.port,
            "POST",
            "/admin/account/password_reset",
            f"account_id={self.acc_id}".encode("utf-8"),
            {"Cookie": f"pes18_admin={tok_cookie}"},
        )
        self.assertEqual(st_rst, 303)
        self.assertEqual(self.db.resolve_web_session(web_tok)[0], "unauthorized")
        self.assertIsNone(self.db.resolve_admin_session(adm_cookie))
        st_after, hdrs_after, _ = await _raw_http(
            self.port, "GET", "/admin", headers={"Cookie": f"pes18_admin_session={adm_cookie}"}
        )
        self.assertEqual(st_after, 303)
        self.assertEqual(hdrs_after.get("location"), "/admin/login")

        # Re-set password, log in as admin, logout revokes session; login again, then demote revokes session
        self.db.set_account_password_hash(self.acc_id, hash_password("AdminSecret!9"))
        _, hdrs_lo, _ = await _raw_http(
            self.port, "POST", "/admin/login", b"name=AliceStar&password=AdminSecret!9"
        )
        adm_cookie_lo = _cookie_value(hdrs_lo.get("set-cookie", ""), "pes18_admin_session")
        self.assertIsNotNone(self.db.resolve_admin_session(adm_cookie_lo))
        st_lo, _, _ = await _raw_http(
            self.port, "POST", "/admin/logout_admin", b"", {"Cookie": f"pes18_admin_session={adm_cookie_lo}"}
        )
        self.assertEqual(st_lo, 303)
        self.assertIsNone(self.db.resolve_admin_session(adm_cookie_lo))

        _, hdrs_ok2, _ = await _raw_http(
            self.port, "POST", "/admin/login", b"name=AliceStar&password=AdminSecret!9"
        )
        adm_cookie2 = _cookie_value(hdrs_ok2.get("set-cookie", ""), "pes18_admin_session")
        self.assertTrue(adm_cookie2)
        await _raw_http(
            self.port,
            "POST",
            "/admin/account/role",
            f"account_id={self.acc_id}&role=player".encode("utf-8"),
            {"Cookie": f"pes18_admin={tok_cookie}"},
        )
        self.assertIsNone(self.db.resolve_admin_session(adm_cookie2))

    async def test_admin_login_rate_limit(self) -> None:
        for _ in range(10):
            st, _, _ = await _raw_http(self.port, "POST", "/admin/login", b"token=wrong")
            self.assertEqual(st, 303)
        st11, hdrs11, _ = await _raw_http(self.port, "POST", "/admin/login", b"token=backup-admin-tok-01")
        self.assertEqual(st11, 429)
        self.assertIn("retry-after", hdrs11)


if __name__ == "__main__":
    unittest.main()
