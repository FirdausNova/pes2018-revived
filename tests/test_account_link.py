"""Unit and HTTP integration tests for /api/web/v1/auth/link/{preview,confirm} and launcher_links."""

from __future__ import annotations

import json
import time
import unittest
from types import SimpleNamespace

from pes18_server.handlers.session import ClientSession
from tests.helpers import ServerTestCase
from tests.test_web_api_public import _http_req


def _add_fake_tcp(server: ServerTestCase, peer: str, account_id: int, username: str, current_pid: int | None) -> None:
    sess = ClientSession(peer=peer, account_id=account_id, username=username, current_pid=current_pid)
    server.tcp.active_sessions[peer] = (sess, SimpleNamespace(close=lambda: None))  # type: ignore[assignment]


class TestLauncherAccountLink(ServerTestCase):
    async def test_preview_confirm_separate_storage_and_auth_code(self) -> None:
        port = self.http.bound_port
        game_sid = "76561197960267366"
        launcher_pid = "76561198111111111"
        acc_id = self.db.get_or_create_account("110000100000666", steam_id=game_sid)
        ok, player = self.db.create_player(acc_id, "Bima")
        assert ok and not isinstance(player, str)

        # Two TCP sockets for the SAME account (ACCOUNT -> MENU handoff) still count as 1 account
        _add_fake_tcp(self, "127.0.0.1:51001", acc_id, "110000100000666", None)
        _add_fake_tcp(self, "127.0.0.1:51002", acc_id, "110000100000666", player.pid)

        st, _, body = await _http_req(
            port, "POST", "/api/web/v1/auth/link/preview",
            json.dumps({"player_id": launcher_pid}).encode("utf-8"),
        )
        self.assertEqual(st, 200)
        self.assertNotIn("steam", body.decode("utf-8").lower())
        doc = json.loads(body)
        self.assertTrue(doc["ok"])
        self.assertFalse(doc["already_linked"])
        self.assertEqual(doc["player"], {"name": "Bima"})
        self.assertNotIn("pid", doc["player"])
        self.assertNotIn("account_id", doc)
        token = doc["confirm_token"]
        self.assertTrue(token)

        # Confirm links launcher_id separately without overwriting accounts.steam_id
        st_c, _, body_c = await _http_req(
            port, "POST", "/api/web/v1/auth/link/confirm",
            json.dumps({"player_id": launcher_pid, "confirm_token": token}).encode("utf-8"),
        )
        self.assertEqual(st_c, 200)
        self.assertNotIn("steam", body_c.decode("utf-8").lower())
        self.assertEqual(json.loads(body_c), {"ok": True, "linked": True, "player": {"name": "Bima"}})

        acc_after = self.db.get_account_by_id(acc_id)
        assert acc_after is not None
        self.assertEqual(acc_after.steam_id, game_sid)
        self.assertEqual(self.db.get_launcher_id_for_account(acc_id), launcher_pid)

        # Single-use confirm token cannot be replayed
        st_rep, _, body_rep = await _http_req(
            port, "POST", "/api/web/v1/auth/link/confirm",
            json.dumps({"player_id": launcher_pid, "confirm_token": token}).encode("utf-8"),
        )
        self.assertEqual(st_rep, 401)
        self.assertEqual(json.loads(body_rep)["error"]["code"], "INVALID_CONFIRM_TOKEN")

        # Subsequent preview reports already_linked=True
        st_al, _, body_al = await _http_req(
            port, "POST", "/api/web/v1/auth/link/preview",
            json.dumps({"player_id": launcher_pid}).encode("utf-8"),
        )
        self.assertEqual(st_al, 200)
        self.assertEqual(json.loads(body_al), {"ok": True, "already_linked": True, "player": {"name": "Bima"}})

        # /api/web/v1/auth/code resolves via launcher_links and exchanges to a Bearer session
        st_code, _, body_code = await _http_req(
            port, "POST", "/api/web/v1/auth/code",
            json.dumps({"steam_id": launcher_pid}).encode("utf-8"),
        )
        self.assertEqual(st_code, 200)
        login_code = json.loads(body_code)["code"]
        st_ex, _, body_ex = await _http_req(
            port, "POST", "/api/web/v1/auth/exchange",
            json.dumps({"code": login_code}).encode("utf-8"),
        )
        self.assertEqual(st_ex, 200)
        self.assertEqual(json.loads(body_ex)["player"]["name"], "Bima")

    async def test_active_session_checks_multi_account_and_race_conditions(self) -> None:
        port = self.http.bound_port
        acc1 = self.db.get_or_create_account("user_one")
        acc2 = self.db.get_or_create_account("user_two")
        acc_noprof = self.db.get_or_create_account("user_noprof")
        _, p1 = self.db.create_player(acc1, "Alpha")
        _, p2 = self.db.create_player(acc2, "Beta")
        assert not isinstance(p1, str) and not isinstance(p2, str)
        lid = "76561198222222222"

        # Historical IP lease alone (no live TCP session) MUST be rejected
        self.dispatcher._login_ip_tracker().record(acc1, "127.0.0.1")
        st0, _, body0 = await _http_req(
            port, "POST", "/api/web/v1/auth/link/preview",
            json.dumps({"player_id": lid}).encode("utf-8"),
        )
        self.assertEqual(st0, 409)
        self.assertEqual(json.loads(body0)["error"]["code"], "NO_ACTIVE_GAME_SESSION")
        self.assertNotIn("steam", body0.decode("utf-8").lower())

        # Active account without player profile -> 409 PLAYER_PROFILE_MISSING
        _add_fake_tcp(self, "127.0.0.1:52000", acc_noprof, "user_noprof", None)
        st_np, _, body_np = await _http_req(
            port, "POST", "/api/web/v1/auth/link/preview",
            json.dumps({"player_id": lid}).encode("utf-8"),
        )
        self.assertEqual(st_np, 409)
        self.assertEqual(json.loads(body_np)["error"]["code"], "PLAYER_PROFILE_MISSING")
        self.tcp.active_sessions.clear()

        # >1 distinct account on same IP -> 409 MULTIPLE_ACTIVE_ACCOUNTS
        _add_fake_tcp(self, "127.0.0.1:52001", acc1, "user_one", p1.pid)
        _add_fake_tcp(self, "127.0.0.1:52002", acc2, "user_two", p2.pid)
        st_m, _, body_m = await _http_req(
            port, "POST", "/api/web/v1/auth/link/preview",
            json.dumps({"player_id": lid}).encode("utf-8"),
        )
        self.assertEqual(st_m, 409)
        self.assertEqual(json.loads(body_m)["error"]["code"], "MULTIPLE_ACTIVE_ACCOUNTS")
        self.assertNotIn("steam", body_m.decode("utf-8").lower())

        # Race on confirm: 1 account at preview, 2nd account joins before confirm -> rejected
        self.tcp.active_sessions.pop("127.0.0.1:52002")
        st_p, _, body_p = await _http_req(
            port, "POST", "/api/web/v1/auth/link/preview",
            json.dumps({"player_id": lid}).encode("utf-8"),
        )
        self.assertEqual(st_p, 200)
        tok = json.loads(body_p)["confirm_token"]

        _add_fake_tcp(self, "127.0.0.1:52002", acc2, "user_two", p2.pid)
        st_r1, _, body_r1 = await _http_req(
            port, "POST", "/api/web/v1/auth/link/confirm",
            json.dumps({"player_id": lid, "confirm_token": tok}).encode("utf-8"),
        )
        self.assertEqual(st_r1, 409)
        self.assertEqual(json.loads(body_r1)["error"]["code"], "MULTIPLE_ACTIVE_ACCOUNTS")

        # Race #2: acc1 leaves and only acc2 remains -> token bound to acc1 is rejected
        self.tcp.active_sessions.pop("127.0.0.1:52001")
        st_r2, _, body_r2 = await _http_req(
            port, "POST", "/api/web/v1/auth/link/confirm",
            json.dumps({"player_id": lid, "confirm_token": tok}).encode("utf-8"),
        )
        self.assertEqual(st_r2, 401)
        self.assertEqual(json.loads(body_r2)["error"]["code"], "INVALID_CONFIRM_TOKEN")
        self.assertEqual(self.db.get_launcher_id_for_account(acc1), "")
        self.assertEqual(self.db.get_launcher_id_for_account(acc2), "")

    async def test_never_steal_existing_link_or_overwrite_account(self) -> None:
        port = self.http.bound_port
        acc_a = self.db.get_or_create_account("owner_a", steam_id="76561198333333333")
        acc_b = self.db.get_or_create_account("owner_b")
        _, pa = self.db.create_player(acc_a, "OwnerA")
        _, pb = self.db.create_player(acc_b, "OwnerB")
        assert not isinstance(pa, str) and not isinstance(pb, str)

        # Pre-link acc_a to launcher_id 76561198444444444
        tok_a, _ = self.db.create_launcher_link_challenge("76561198444444444", acc_a, pa.pid, "127.0.0.1")
        ok_a, _, _ = self.db.confirm_launcher_link(tok_a, "76561198444444444", acc_a, "127.0.0.1")
        self.assertTrue(ok_a)

        # acc_b is active on 127.0.0.1 and tries to steal acc_a's launcher_id
        _add_fake_tcp(self, "127.0.0.1:53001", acc_b, "owner_b", pb.pid)
        st1, _, body1 = await _http_req(
            port, "POST", "/api/web/v1/auth/link/preview",
            json.dumps({"player_id": "76561198444444444"}).encode("utf-8"),
        )
        self.assertEqual(st1, 409)
        self.assertEqual(json.loads(body1)["error"]["code"], "LINK_CONFLICT")
        self.assertNotIn("OwnerA", body1.decode("utf-8"))
        self.assertNotIn("steam", body1.decode("utf-8").lower())

        # acc_b tries to steal acc_a's game accounts.steam_id -> 409 LINK_CONFLICT
        st2, _, body2 = await _http_req(
            port, "POST", "/api/web/v1/auth/link/preview",
            json.dumps({"player_id": "76561198333333333"}).encode("utf-8"),
        )
        self.assertEqual(st2, 409)
        self.assertEqual(json.loads(body2)["error"]["code"], "LINK_CONFLICT")

        # acc_a is active and tries to overwrite its own launcher_id with a different ID -> 409 ACCOUNT_ALREADY_LINKED
        self.tcp.active_sessions.clear()
        _add_fake_tcp(self, "127.0.0.1:53002", acc_a, "owner_a", pa.pid)
        st3, _, body3 = await _http_req(
            port, "POST", "/api/web/v1/auth/link/preview",
            json.dumps({"player_id": "76561198555555555"}).encode("utf-8"),
        )
        self.assertEqual(st3, 409)
        self.assertEqual(json.loads(body3)["error"]["code"], "ACCOUNT_ALREADY_LINKED")
        self.assertEqual(self.db.get_launcher_id_for_account(acc_a), "76561198444444444")

    async def test_policy_proxy_validation_and_admin_unlink(self) -> None:
        port = self.http.bound_port
        acc = self.db.get_or_create_account("lan_user", steam_id="76561197960267366")
        _, pl = self.db.create_player(acc, "LanHero")
        assert not isinstance(pl, str)
        lid = "76561198666666666"

        # Invalid player_id -> 400 without mentioning Steam
        st_bad, _, body_bad = await _http_req(
            port, "POST", "/api/web/v1/auth/link/preview",
            json.dumps({"player_id": "110000100000666"}).encode("utf-8"),
        )
        self.assertEqual(st_bad, 400)
        self.assertEqual(json.loads(body_bad)["error"]["code"], "INVALID_PLAYER_ID")
        self.assertNotIn("steam", body_bad.decode("utf-8").lower())

        # Disabled policy -> 503
        self.cfg.web_auth_code_policy = "disabled"
        st_dis, _, body_dis = await _http_req(
            port, "POST", "/api/web/v1/auth/link/preview",
            json.dumps({"player_id": lid}).encode("utf-8"),
        )
        self.assertEqual(st_dis, 503)
        self.assertEqual(json.loads(body_dis)["error"]["code"], "SERVICE_UNAVAILABLE")

        # Untrusted forwarding header -> 403 (and must not burn auth_link_id quota)
        self.cfg.web_auth_code_policy = "localhost_only"
        for _ in range(3):
            st_u, _, body_u = await _http_req(
                port, "POST", "/api/web/v1/auth/link/preview",
                json.dumps({"player_id": lid}).encode("utf-8"),
                headers={"X-Forwarded-For": "192.168.1.50"},
            )
            self.assertEqual(st_u, 403)
            self.assertEqual(json.loads(body_u)["error"]["code"], "LINK_REQUEST_DENIED")

        # active_session_ip with trusted proxy matching LAN TCP IP works, mismatching IP fails
        self.cfg.web_auth_code_policy = "active_session_ip"
        self.cfg.trusted_proxies = ["127.0.0.1"]
        _add_fake_tcp(self, "192.168.1.50:54000", acc, "lan_user", pl.pid)
        st_lan, _, body_lan = await _http_req(
            port, "POST", "/api/web/v1/auth/link/preview",
            json.dumps({"player_id": lid}).encode("utf-8"),
            headers={"X-Forwarded-For": "192.168.1.50"},
        )
        self.assertEqual(st_lan, 200)
        lan_tok = json.loads(body_lan)["confirm_token"]

        # Confirm from wrong IP fails
        st_wrong_ip, _, body_wip = await _http_req(
            port, "POST", "/api/web/v1/auth/link/confirm",
            json.dumps({"player_id": lid, "confirm_token": lan_tok}).encode("utf-8"),
            headers={"X-Forwarded-For": "192.168.1.51"},
        )
        self.assertEqual(st_wrong_ip, 409)
        self.assertEqual(json.loads(body_wip)["error"]["code"], "NO_ACTIVE_GAME_SESSION")

        # Confirm from matching IP succeeds
        st_ok, _, _ = await _http_req(
            port, "POST", "/api/web/v1/auth/link/confirm",
            json.dumps({"player_id": lid, "confirm_token": lan_tok}).encode("utf-8"),
            headers={"X-Forwarded-For": "192.168.1.50"},
        )
        self.assertEqual(st_ok, 200)

        # Admin page shows launcher_id and /admin/account/launcher_unlink removes link + revokes web session
        code, _ = self.db.create_web_login_code(acc, pl.pid)
        ex = self.db.exchange_web_login_code(code)
        assert ex is not None
        st_adm, _, html_adm = await _http_req(port, "GET", "/admin")
        self.assertEqual(st_adm, 200)
        self.assertIn(lid, html_adm.decode("utf-8"))
        self.assertIn("/admin/account/launcher_unlink", html_adm.decode("utf-8"))

        st_un, _, _ = await _http_req(
            port, "POST", "/admin/account/launcher_unlink",
            f"account_id={acc}".encode("utf-8"),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        self.assertEqual(st_un, 303)
        self.assertEqual(self.db.get_launcher_id_for_account(acc), "")
        self.assertEqual(self.db.get_account_by_id(acc).steam_id, "76561197960267366")  # type: ignore[union-attr]
        self.assertEqual(self.db.resolve_web_session(ex["token"])[0], "unauthorized")


if __name__ == "__main__":
    unittest.main()
