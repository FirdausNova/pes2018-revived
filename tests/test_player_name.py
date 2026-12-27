"""Tests for shared player name validation, create_player, admin edit, and PATCH /api/web/v1/me/name."""

from __future__ import annotations

import asyncio
import json
import unittest

from pes18_server.config import RESULT_OK
from pes18_server.player_name import validate_player_name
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


class TestPlayerNameValidator(unittest.TestCase):
    def test_valid_names_trim_and_character_counting(self) -> None:
        self.assertEqual(validate_player_name("A"), (True, "A"))
        self.assertEqual(validate_player_name("  Ritmada  "), (True, "Ritmada"))
        self.assertEqual(validate_player_name("A B"), (True, "A B"))
        self.assertEqual(validate_player_name("  " + "X" * 16 + "  "), (True, "X" * 16))
        # 16 Latin-1 chars = 32 UTF-8 bytes -> valid (counted by character, not byte)
        latin1_16 = "é" * 16
        self.assertEqual(len(latin1_16.encode("utf-8")), 32)
        self.assertEqual(validate_player_name(latin1_16), (True, latin1_16))
        # Boundary codepoints: U+0020 (internal), U+0021, U+007E, U+00A0, U+00FF
        boundaries = "!~ \u00a0\u00ff"
        self.assertEqual(validate_player_name(boundaries), (True, boundaries))

    def test_invalid_names_rejected_never_truncated(self) -> None:
        invalid_cases = [
            None,
            123,
            ["Name"],
            "",
            "   ",
            "A" * 17,
            "é" * 17,
            "\x00abc",
            "abc\x1f",
            "\tabc",
            "abc\n",
            "abc\r",
            "a\nb",
            "abc\x7f",
            "abc\x80",
            "abc\x9f",
            "abc\u0100",
            "Иван",
            "أحمد",
            "太郎",
            "Goal⚽",
        ]
        for bad in invalid_cases:
            ok, msg = validate_player_name(bad)
            self.assertFalse(ok, f"Expected rejection for {bad!r}, got {msg!r}")
            self.assertTrue(msg)


class TestPlayerNameIntegration(ServerTestCase):
    async def _mint_bearer(self, steam_id: str) -> str:
        port = self.http.bound_port
        st, _, body = await _http_req(
            port, "POST", "/api/web/v1/auth/code", json.dumps({"steam_id": steam_id}).encode()
        )
        self.assertEqual(st, 200)
        code = json.loads(body)["code"]
        st, _, body = await _http_req(
            port, "POST", "/api/web/v1/auth/exchange", json.dumps({"code": code}).encode()
        )
        self.assertEqual(st, 200)
        return str(json.loads(body)["session"]["token"])

    async def test_create_player_uses_shared_validator(self) -> None:
        r, w = await asyncio.open_connection("127.0.0.1", self.tcp.bound_port)
        seq = 1
        try:
            resp, seq = await self._rpc(
                r, w, seq, {"msgid": "CMD_LOGIN", "rqid": 1, "svrtype": "ACCOUNT", "username": "110000100000666"}
            )
            self.assertEqual(resp["result"], RESULT_OK)

            # Invalid names rejected with ERR_INVALIDLETTER (never silently truncated)
            for bad in ("", "   ", "A" * 17, "é" * 17, "Bad\nName", "Del\x7f", "C1\x9f", "太郎"):
                resp, seq = await self._rpc(
                    r, w, seq, {"msgid": "CMD_CREATE_PLAYER", "rqid": 2, "svrtype": "ACCOUNT", "name": bad}
                )
                self.assertEqual(resp["result"], "ERR_INVALIDLETTER", f"Failed for {bad!r}")
            self.assertEqual(self.db._conn.execute("SELECT COUNT(*) FROM players").fetchone()[0], 0)

            # Valid 16-char Latin-1 name with outer spaces trimmed
            resp, seq = await self._rpc(
                r, w, seq, {"msgid": "CMD_CREATE_PLAYER", "rqid": 3, "svrtype": "ACCOUNT", "name": "  " + "é" * 16 + "  "}
            )
            self.assertEqual(resp["result"], RESULT_OK)
            created = self.db.get_player_by_pid(int(resp["pid"]))
            assert created is not None
            self.assertEqual(created.name, "é" * 16)

            # Case-insensitive duplicate rejected with ERR_ALREADYEXISTS
            acc2 = self.db.get_or_create_account("110000100000667", steam_id="76561197960267367")
            ok_dup, err_dup = self.db.create_player(acc2, "É" * 16)
            self.assertFalse(ok_dup)
            self.assertEqual(err_dup, "ERR_ALREADYEXISTS")
        finally:
            w.close()
            await w.wait_closed()

    async def test_admin_profile_edit_validates_preserves_legacy_and_keeps_club_limits(self) -> None:
        port = self.http.bound_port
        acc1 = self.db.get_or_create_account("110000100000666", steam_id="76561197960267366")
        acc2 = self.db.get_or_create_account("110000100000667", steam_id="76561197960267367")
        _, p1 = self.db.create_player(acc1, "AdminTarget")
        _, p2 = self.db.create_player(acc2, "TakenName")
        assert not isinstance(p1, str) and not isinstance(p2, str)

        # Reject invalid names without truncating
        for bad in ("", "   ", "A" * 17, "Bad\x7f", "Bad\x9f", "漢字", 12345):
            st, _, body = await _http_req(
                port,
                "POST",
                "/api/account/profile",
                json.dumps({"pid": p1.pid, "name": bad}).encode(),
                headers={"Content-Type": "application/json"},
            )
            self.assertEqual(st, 400, f"Expected 400 for {bad!r}, got {st} {body!r}")
        self.assertEqual(self.db.get_player_by_pid(p1.pid).name, "AdminTarget")  # type: ignore[union-attr]

        # Reject case-insensitive duplicate -> 409
        st, _, _ = await _http_req(
            port,
            "POST",
            "/api/account/profile",
            json.dumps({"pid": p1.pid, "name": "takenname"}).encode(),
        )
        self.assertEqual(st, 409)

        # Valid admin rename trims outer spaces and accepts 16-char Latin-1
        st, _, body = await _http_req(
            port,
            "POST",
            "/api/account/profile",
            json.dumps({"pid": p1.pid, "name": "  José 16 chars!  "}).encode(),
        )
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(body)["profile"]["name"], "José 16 chars!")

        # Legacy long name (>16 chars) already in DB is NOT auto-modified when editing other fields
        legacy_name = "LegacyLongPlayerName24Ch"
        with self.db._conn:
            self.db._conn.execute("UPDATE players SET name = ? WHERE pid = ?", (legacy_name, p1.pid))
        st, _, body = await _http_req(
            port,
            "POST",
            "/api/account/profile",
            json.dumps({"pid": p1.pid, "favorite_team": 109, "intro": "Still here"}).encode(),
        )
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(body)["profile"]["name"], legacy_name)
        self.assertEqual(self.db.get_player_by_pid(p1.pid).name, legacy_name)  # type: ignore[union-attr]

        # Club/team name limits remain unchanged (>16 chars still accepted on myClub club)
        self.db.ensure_myclub_profile(p1.pid)
        st, _, body = await _http_req(
            port,
            "POST",
            "/api/myclub/club",
            json.dumps({"pid": p1.pid, "team_name": "Club Name Over Sixteen"}).encode(),
        )
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(body)["club"]["team_name"], "Club Name Over Sixteen")

    async def test_web_api_patch_me_name_full_contract_and_cors(self) -> None:
        port = self.http.bound_port
        self.cfg.web_cors_origins = ["https://web.example.com"]
        self.http._web_rate_limiter = WebRateLimiter({"me_name": (50, 900.0), "me_read": (50, 60.0)})

        acc1 = self.db.get_or_create_account("110000100000666", steam_id="76561197960267366")
        acc2 = self.db.get_or_create_account("110000100000667", steam_id="76561197960267367")
        _, p1 = self.db.create_player(acc1, "Ritmada")
        _, p2 = self.db.create_player(acc2, "RivalFC")
        assert not isinstance(p1, str) and not isinstance(p2, str)

        # Record a historical match so we can verify match history is NOT rewritten
        self.db.record_match_result(
            match_id="m_rename_1",
            room_id=1,
            home_pid=p1.pid,
            away_pid=p2.pid,
            home_team_id=109,
            away_team_id=108,
            home_score=3,
            away_score=0,
            winner_side="WINNER_HOME",
            match_category="RANK_MATCH",
        )

        # CORS preflight allows PATCH on /api/web/v1/me/name
        st, hdrs, _ = await _http_req(
            port, "OPTIONS", "/api/web/v1/me/name", headers={"Origin": "https://web.example.com"}
        )
        self.assertEqual(st, 204)
        self.assertEqual(hdrs.get("access-control-allow-origin"), "https://web.example.com")
        self.assertIn("PATCH", hdrs.get("access-control-allow-methods", ""))
        self.assertNotIn("access-control-allow-credentials", hdrs)

        # Method check -> 405 with Allow: PATCH, OPTIONS
        st, hdrs, body = await _http_req(port, "GET", "/api/web/v1/me/name")
        self.assertEqual(st, 405)
        self.assertEqual(json.loads(body)["error"]["code"], "METHOD_NOT_ALLOWED")
        self.assertIn("PATCH", hdrs.get("allow", ""))

        token = await self._mint_bearer("76561197960267366")
        bearer = {"Authorization": f"Bearer {token}", "Origin": "https://web.example.com"}

        # Cookie auth ignored -> 401
        st, _, _ = await _http_req(
            port, "PATCH", "/api/web/v1/me/name", b'{"name":"NoCookie"}', headers={"Cookie": f"session={token}"}
        )
        self.assertEqual(st, 401)

        # Reject pid/account_id in query or body -> 400 INVALID_PARAM
        st, _, body = await _http_req(
            port, "PATCH", f"/api/web/v1/me/name?pid={p2.pid}", b'{"name":"ValidName"}', headers=bearer
        )
        self.assertEqual(st, 400)
        self.assertEqual(json.loads(body)["error"]["code"], "INVALID_PARAM")
        st, _, body = await _http_req(
            port, "PATCH", "/api/web/v1/me/name", json.dumps({"pid": p2.pid, "name": "ValidName"}).encode(), headers=bearer
        )
        self.assertEqual(st, 400)
        self.assertEqual(json.loads(body)["error"]["code"], "INVALID_PARAM")

        # Invalid JSON -> 400 INVALID_JSON
        st, _, body = await _http_req(port, "PATCH", "/api/web/v1/me/name", b"{bad", headers=bearer)
        self.assertEqual(st, 400)
        self.assertEqual(json.loads(body)["error"]["code"], "INVALID_JSON")

        # Invalid names -> 400 INVALID_NAME (never truncated)
        for bad in ("", "   ", "A" * 17, "é" * 17, "Hi\nThere", "Hi\x7f", "Hi\x90", "Goal⚽", 999):
            st, _, body = await _http_req(
                port, "PATCH", "/api/web/v1/me/name", json.dumps({"name": bad}).encode(), headers=bearer
            )
            self.assertEqual(st, 400, f"Expected 400 for {bad!r}")
            self.assertEqual(json.loads(body)["error"]["code"], "INVALID_NAME")
        self.assertEqual(self.db.get_player_by_pid(p1.pid).name, "Ritmada")  # type: ignore[union-attr]

        # Case-insensitive collision with another player -> 409 NAME_TAKEN
        st, _, body = await _http_req(
            port, "PATCH", "/api/web/v1/me/name", json.dumps({"name": "rivalfc"}).encode(), headers=bearer
        )
        self.assertEqual(st, 409)
        self.assertEqual(json.loads(body)["error"]["code"], "NAME_TAKEN")

        # Same name -> 200 changed=False
        st, hdrs, body = await _http_req(
            port, "PATCH", "/api/web/v1/me/name", json.dumps({"name": "  Ritmada  "}).encode(), headers=bearer
        )
        self.assertEqual(st, 200)
        self.assertEqual(hdrs.get("access-control-allow-origin"), "https://web.example.com")
        self.assertEqual(
            json.loads(body),
            {"ok": True, "pid": p1.pid, "previous_name": "Ritmada", "name": "Ritmada", "changed": False},
        )

        # Valid rename with outer spaces -> 200 changed=True; match history untouched
        st, _, body = await _http_req(
            port, "PATCH", "/api/web/v1/me/name", json.dumps({"name": "  FirdausNova  "}).encode(), headers=bearer
        )
        self.assertEqual(st, 200)
        self.assertEqual(
            json.loads(body),
            {"ok": True, "pid": p1.pid, "previous_name": "Ritmada", "name": "FirdausNova", "changed": True},
        )
        st, _, body = await _http_req(port, "GET", "/api/web/v1/me/profile", headers=bearer)
        self.assertEqual(json.loads(body)["profile"]["name"], "FirdausNova")
        hist = self.db.get_match_history(p1.pid, limit=5)
        self.assertEqual(hist[0].home_name, "Ritmada")

        # Case-only self-rename succeeds; 16-char Latin-1 succeeds
        st, _, body = await _http_req(
            port, "PATCH", "/api/web/v1/me/name", json.dumps({"name": "firdausnova"}).encode(), headers=bearer
        )
        self.assertEqual(st, 200)
        self.assertTrue(json.loads(body)["changed"])

        latin1_16 = "ñ" * 16
        st, _, body = await _http_req(
            port, "PATCH", "/api/web/v1/me/name", json.dumps({"name": latin1_16}).encode(), headers=bearer
        )
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(body)["name"], latin1_16)

        # Legacy long name stays readable in /me/profile and can be renamed explicitly
        legacy_long = "VeryLongLegacyPlayerName"
        with self.db._conn:
            self.db._conn.execute("UPDATE players SET name = ? WHERE pid = ?", (legacy_long, p1.pid))
        st, _, body = await _http_req(port, "GET", "/api/web/v1/me/profile", headers=bearer)
        self.assertEqual(json.loads(body)["profile"]["name"], legacy_long)
        st, _, body = await _http_req(
            port, "PATCH", "/api/web/v1/me/name", json.dumps({"name": "CleanName"}).encode(), headers=bearer
        )
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(body)["previous_name"], legacy_long)
        self.assertEqual(json.loads(body)["name"], "CleanName")

        # Per-pid rate limit (me_name) returns 429 + Retry-After
        self.http._web_rate_limiter = WebRateLimiter({"me_name": (2, 900.0)})
        self.assertEqual(
            (await _http_req(port, "PATCH", "/api/web/v1/me/name", b'{"name":"RateOne"}', headers=bearer))[0], 200
        )
        self.assertEqual(
            (await _http_req(port, "PATCH", "/api/web/v1/me/name", b'{"name":"RateTwo"}', headers=bearer))[0], 200
        )
        st, hdrs, body = await _http_req(
            port, "PATCH", "/api/web/v1/me/name", b'{"name":"RateThree"}', headers=bearer
        )
        self.assertEqual(st, 429)
        self.assertEqual(json.loads(body)["error"]["code"], "RATE_LIMITED")
        self.assertIn("retry-after", hdrs)


if __name__ == "__main__":
    unittest.main()
