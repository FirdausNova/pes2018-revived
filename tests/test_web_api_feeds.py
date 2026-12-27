"""HTTP integration tests for public /api/web/v1/{rankings,results,lobbies} endpoints."""

from __future__ import annotations

import json
import time
import unittest

from pes18_server.config import LobbyConfig
from pes18_server.store.coop_store import CoopRoomRecord
from tests.helpers import ServerTestCase
from tests.test_web_api_public import _http_req


class TestWebApiFeeds(ServerTestCase):
    async def test_empty_feeds_return_empty_items(self) -> None:
        port = self.http.bound_port
        for path in ("/api/web/v1/rankings", "/api/web/v1/results", "/api/web/v1/lobbies"):
            st, hdrs, body = await _http_req(port, "GET", path)
            self.assertEqual(st, 200, path)
            self.assertEqual(hdrs.get("cache-control"), "no-store")
            self.assertNotIn("set-cookie", hdrs)
            self.assertEqual(json.loads(body), {"ok": True, "items": []})

    async def test_rankings_ordering_clamping_and_limits(self) -> None:
        port = self.http.bound_port
        now = int(time.time())
        rows = [
            ("Div1Top", 1, 2400, 920),
            ("Div1Low", 1, 1800, 880),
            ("Div2Mid", 2, 1500, 760),
            ("DivClampLow", 0, 500, 600),
            ("DivClampHigh", 99, 100, 410),
        ]
        for idx, (name, div, pts, rating) in enumerate(rows, start=1):
            acc_id = self.db.get_or_create_account(f"rk_{idx}")
            fav = "109" if idx == 1 else ""
            self.db._conn.execute(
                "INSERT INTO players (account_id, name, rating, division, point, match_num, favorite_team, created_at) "
                "VALUES (?, ?, ?, ?, ?, 10, ?, ?)",
                (acc_id, name, rating, div, pts, fav, now),
            )
        self.db._conn.commit()

        st, _, body = await _http_req(port, "GET", "/api/web/v1/rankings")
        self.assertEqual(st, 200)
        data = json.loads(body)
        self.assertTrue(data["ok"])
        items = data["items"]
        self.assertEqual(len(items), 5)
        self.assertEqual([it["player"] for it in items], ["DivClampLow", "Div1Top", "Div1Low", "Div2Mid", "DivClampHigh"])
        self.assertEqual([it["rank"] for it in items], [1, 2, 3, 4, 5])
        self.assertEqual(items[0]["division"], 1)
        self.assertEqual(items[-1]["division"], 12)
        self.assertEqual(items[1]["teamId"], 109)
        self.assertEqual(items[1]["clubImage"], "/api/web/v1/assets/club/109.png")
        for idx, it in enumerate(items):
            expected = {"rank", "player", "division", "points", "rating"}
            if idx == 1:
                expected |= {"teamId", "clubImage"}
            self.assertEqual(set(it.keys()), expected)

        # Seed extra players to verify default cap (50) and max cap (100)
        base_acc = self.db.get_or_create_account("rk_bulk")
        self.db._conn.executemany(
            "INSERT INTO players (account_id, name, rating, division, point, match_num, created_at) "
            "VALUES (?, ?, 400, 12, 0, 0, ?)",
            [(base_acc, f"Bulk{i}", now) for i in range(105)],
        )
        self.db._conn.commit()

        st, _, body = await _http_req(port, "GET", "/api/web/v1/rankings")
        self.assertEqual(st, 200)
        self.assertEqual(len(json.loads(body)["items"]), 50)

        st, _, body = await _http_req(port, "GET", "/api/web/v1/rankings?limit=100")
        self.assertEqual(st, 200)
        self.assertEqual(len(json.loads(body)["items"]), 100)

        st, _, body = await _http_req(port, "GET", "/api/web/v1/rankings?limit=2")
        self.assertEqual(st, 200)
        self.assertEqual(len(json.loads(body)["items"]), 2)

        for bad in ("0", "-1", "101", "abc"):
            st, _, body = await _http_req(port, "GET", f"/api/web/v1/rankings?limit={bad}")
            self.assertEqual(st, 400, bad)
            self.assertEqual(json.loads(body)["error"]["code"], "INVALID_PARAM")

    async def test_results_penalties_status_names_and_limits(self) -> None:
        port = self.http.bound_port
        acc = self.db.get_or_create_account("res_acc")
        _, p1 = self.db.create_player(acc, "NamedPlayer")
        assert not isinstance(p1, str)

        matches = [
            # Normal match without penalties (with team IDs for optional club logos)
            ("m-normal", 1700000100, p1.pid, 0, "Alice", "Bob", 109, 108, 2, 1, 0, 0, "NORMAL_END", "FREE_MATCH_1VS1"),
            # Draw match with penalties
            ("m-draw-pk", 1700000200, p1.pid, 0, "Carlos", "Diego", 0, 0, 2, 2, 5, 4, "NORMAL_END", "RANK_MATCH"),
            # Non-draw second-leg competition match decided on penalties
            ("m-leg2-pk", 1700000300, p1.pid, 0, "Elena", "Farah", 0, 0, 1, 0, 4, 3, "NORMAL_END", "COMPE"),
            # Interrupted match
            ("m-disc", 1700000400, p1.pid, 0, "Gani", "Hadi", 0, 0, 0, 3, 0, 0, "DISCONNECT", "MYCLUB_RANK"),
            # Legacy vscom match_id + Player<pid> name must not leak pid
            ("vscom_998877_1", 1700000500, p1.pid, 0, "", "", 0, 0, 1, 0, 0, 0, "NORMAL_END", "VSCOM"),
            # Missing pid with Player<pid> stored name -> Unknown (never leaks Player<pid>)
            ("m-anon", 1700000600, 998877, 887766, "Player998877", "", 0, 0, 0, 0, 0, 0, "NORMAL_END", "PES_LEAGUE"),
        ]
        self.db._conn.executemany(
            """
            INSERT INTO matches (
                match_id, room_id, played_at, home_pid, away_pid, home_name, away_name,
                home_team_id, away_team_id, home_score, away_score, home_pk, away_pk, gameend_reason, match_category
            ) VALUES (?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            matches,
        )
        self.db._conn.commit()

        st, _, body = await _http_req(port, "GET", "/api/web/v1/results")
        self.assertEqual(st, 200)
        items = json.loads(body)["items"]
        self.assertEqual(len(items), 6)

        by_id = {it["id"]: it for it in items}
        # Newest first
        self.assertEqual(items[0]["id"], "m-anon")
        self.assertEqual(items[-1]["id"], "m-normal")

        # Normal match: optional team logos included, no penalties key
        normal = by_id["m-normal"]
        self.assertEqual(
            set(normal.keys()),
            {"id", "mode", "playedAt", "home", "away", "score", "status", "homeTeamId", "homeLogo", "awayTeamId", "awayLogo"},
        )
        self.assertEqual(normal["homeTeamId"], 109)
        self.assertEqual(normal["homeLogo"], "/api/web/v1/assets/club/109.png")
        self.assertEqual(normal["awayTeamId"], 108)
        self.assertEqual(normal["awayLogo"], "/api/web/v1/assets/club/108.png")
        self.assertEqual(normal["mode"], "Friendly")
        self.assertEqual(normal["score"], [2, 1])
        self.assertEqual(normal["status"], "final")
        self.assertNotIn("penalties", normal)

        # Draw match with penalties
        draw_pk = by_id["m-draw-pk"]
        self.assertEqual(draw_pk["mode"], "Online Divisions")
        self.assertEqual(draw_pk["score"], [2, 2])
        self.assertEqual(draw_pk["penalties"], [5, 4])
        self.assertEqual(draw_pk["status"], "final")

        # Non-draw match with penalties (e.g. second leg of a two-legged tie)
        leg2_pk = by_id["m-leg2-pk"]
        self.assertEqual(leg2_pk["mode"], "Competition")
        self.assertEqual(leg2_pk["score"], [1, 0])
        self.assertEqual(leg2_pk["penalties"], [4, 3])
        self.assertEqual(leg2_pk["status"], "final")

        # Interrupted match
        disc = by_id["m-disc"]
        self.assertEqual(disc["mode"], "myClub")
        self.assertEqual(disc["status"], "interrupted")
        self.assertNotIn("penalties", disc)

        # Blank-name fallbacks
        vscom = items[1]
        self.assertTrue(vscom["id"].startswith("m"))
        self.assertEqual(vscom["mode"], "myClub VS COM")
        self.assertEqual(vscom["home"], "NamedPlayer")
        self.assertEqual(vscom["away"], "COM")

        anon = by_id["m-anon"]
        self.assertEqual(anon["mode"], "PES LEAGUE")
        self.assertEqual(anon["home"], "Unknown")
        self.assertEqual(anon["away"], "Unknown")
        self.assertNotIn("998877", body.decode("utf-8"))
        self.assertNotIn("887766", body.decode("utf-8"))

        # Cap enforcement: default 50, max 100
        self.db._conn.executemany(
            """
            INSERT INTO matches (
                match_id, room_id, played_at, home_pid, away_pid, home_name, away_name,
                home_score, away_score, home_pk, away_pk, gameend_reason, match_category
            ) VALUES (?, 1, ?, 1, 2, 'H', 'A', 1, 0, 0, 0, 'NORMAL_END', 'FREE_MATCH_1VS1')
            """,
            [(f"bulk-{i}", 1690000000 + i) for i in range(105)],
        )
        self.db._conn.commit()

        self.assertEqual(len(json.loads((await _http_req(port, "GET", "/api/web/v1/results"))[2])["items"]), 50)
        self.assertEqual(len(json.loads((await _http_req(port, "GET", "/api/web/v1/results?limit=100"))[2])["items"]), 100)
        self.assertEqual(len(json.loads((await _http_req(port, "GET", "/api/web/v1/results?limit=3"))[2])["items"]), 3)

        for bad in ("0", "101", "nan"):
            st, _, body = await _http_req(port, "GET", f"/api/web/v1/results?limit={bad}")
            self.assertEqual(st, 400, bad)
            self.assertEqual(json.loads(body)["error"]["code"], "INVALID_PARAM")

    async def test_lobbies_regular_coop_filtering_and_limits(self) -> None:
        port = self.http.bound_port
        self.cfg.lobbies = [
            LobbyConfig(lobby_id=1, name="Free", lobby_type="FREE"),
            LobbyConfig(lobby_id=2, name="myClub", lobby_type="MYCLUB"),
            LobbyConfig(lobby_id=3, name="TeamPlay", lobby_type="MULTI"),
        ]
        rm_free = self.db.create_room(lobby_id=1, owner_pid=10, name="Open Friendly", max_players=2, password="")
        rm_mc = self.db.create_room(lobby_id=2, owner_pid=11, name="Private myClub", max_players=2, password="test")
        rm_mc.members.append(12)
        rm_tp = self.db.create_room(lobby_id=3, owner_pid=13, name="Team Play Night", max_players=22)
        rm_tp.is_multi_lobby = True
        rm_qm = self.db.create_room(lobby_id=1, owner_pid=14, name="QuickMatch Hidden", max_players=2)
        rm_qm.is_quick_match = True

        self.db.coop_rooms[7] = CoopRoomRecord(
            room_id=7, owner_pid=20, room_name="Clan Alpha", password="dummy", members=[20, 21], is_myclub_mode=False
        )
        self.db.coop_rooms[8] = CoopRoomRecord(
            room_id=8, owner_pid=22, room_name="myClub Squad", password="", members=[22], is_myclub_mode=True
        )

        st, _, body = await _http_req(port, "GET", "/api/web/v1/lobbies")
        self.assertEqual(st, 200)
        items = json.loads(body)["items"]
        self.assertEqual(len(items), 5)
        for it in items:
            self.assertEqual(set(it.keys()), {"id", "name", "mode", "players", "capacity", "locked"})

        by_id = {it["id"]: it for it in items}
        self.assertNotIn(f"room-{rm_qm.room_id}", by_id)
        self.assertEqual(by_id[f"room-{rm_free.room_id}"], {
            "id": f"room-{rm_free.room_id}", "name": "Open Friendly", "mode": "Friendly",
            "players": 1, "capacity": 2, "locked": False,
        })
        self.assertEqual(by_id[f"room-{rm_mc.room_id}"], {
            "id": f"room-{rm_mc.room_id}", "name": "Private myClub", "mode": "myClub",
            "players": 2, "capacity": 2, "locked": True,
        })
        self.assertEqual(by_id[f"room-{rm_tp.room_id}"]["mode"], "Team Play")
        self.assertEqual(by_id[f"room-{rm_tp.room_id}"]["capacity"], 22)
        self.assertEqual(by_id["coop-7"], {
            "id": "coop-7", "name": "Clan Alpha", "mode": "Co-op",
            "players": 2, "capacity": 3, "locked": True,
        })
        self.assertEqual(by_id["coop-8"], {
            "id": "coop-8", "name": "myClub Squad", "mode": "myClub Co-op",
            "players": 1, "capacity": 3, "locked": False,
        })

        # Limit parameter, default cap (50), max cap (100), & validation
        st, _, body = await _http_req(port, "GET", "/api/web/v1/lobbies?limit=2")
        self.assertEqual(st, 200)
        self.assertEqual(len(json.loads(body)["items"]), 2)

        for i in range(105):
            self.db.create_room(lobby_id=1, owner_pid=1000 + i, name=f"RoomBulk {i}", max_players=2)
        self.assertEqual(len(json.loads((await _http_req(port, "GET", "/api/web/v1/lobbies"))[2])["items"]), 50)
        self.assertEqual(len(json.loads((await _http_req(port, "GET", "/api/web/v1/lobbies?limit=100"))[2])["items"]), 100)

        for bad in ("0", "101", "nope"):
            st, _, body = await _http_req(port, "GET", f"/api/web/v1/lobbies?limit={bad}")
            self.assertEqual(st, 400, bad)
            self.assertEqual(json.loads(body)["error"]["code"], "INVALID_PARAM")

    async def test_privacy_and_transport_guards(self) -> None:
        port = self.http.bound_port
        self.cfg.web_cors_origins = ["https://web.example.com"]
        self.cfg.trusted_proxies = ["127.0.0.1"]

        acc_id = self.db.get_or_create_account("110000100000777", steam_id="76561198999888777")
        self.db._conn.execute(
            "INSERT INTO players (pid, account_id, name, rating, division, point, match_num, created_at) "
            "VALUES (887766, ?, 'SafeName', 650, 4, 1200, 5, 1700000000)",
            (acc_id,),
        )
        self.db._conn.execute(
            """
            INSERT INTO matches (
                match_id, room_id, played_at, home_pid, away_pid, home_name, away_name,
                home_score, away_score, home_pk, away_pk, gameend_reason, match_category
            ) VALUES ('m-priv', 1, 1700000100, 887766, 0, 'SafeName', 'Opponent', 1, 0, 0, 0, 'NORMAL_END', 'RANK_MATCH')
            """
        )
        self.db._conn.commit()
        room_pin = "dummy-room-pin"
        self.db.create_room(lobby_id=1, owner_pid=887766, name="SafeRoom", password=room_pin)

        forbidden_tokens = ("pid", "account_id", "steam_id", "password", "887766", "76561198999888777", room_pin, "198.51.100.77")
        for path in ("/api/web/v1/rankings", "/api/web/v1/results", "/api/web/v1/lobbies"):
            st, hdrs, body = await _http_req(
                port,
                "GET",
                path,
                headers={"Origin": "https://web.example.com", "X-Forwarded-For": "198.51.100.77"},
            )
            self.assertEqual(st, 200, path)
            self.assertEqual(hdrs.get("access-control-allow-origin"), "https://web.example.com")
            self.assertEqual(hdrs.get("vary"), "Origin")
            self.assertNotIn("access-control-allow-credentials", hdrs)
            text = body.decode("utf-8")
            for tok in forbidden_tokens:
                self.assertNotIn(tok, text, f"Sensitive token {tok!r} leaked in {path}")

            # POST rejected with 405 + Allow: GET, OPTIONS
            st_post, hdrs_post, body_post = await _http_req(port, "POST", path, b"{}")
            self.assertEqual(st_post, 405, path)
            self.assertEqual(hdrs_post.get("allow"), "GET, OPTIONS")
            self.assertEqual(json.loads(body_post)["error"]["code"], "METHOD_NOT_ALLOWED")

        # Disallowed origin -> 403 ORIGIN_NOT_ALLOWED
        st, hdrs, body = await _http_req(
            port, "GET", "/api/web/v1/rankings", headers={"Origin": "https://evil.example.com"}
        )
        self.assertEqual(st, 403)
        self.assertEqual(json.loads(body)["error"]["code"], "ORIGIN_NOT_ALLOWED")
        self.assertNotIn("access-control-allow-origin", hdrs)

        # Shared public rate limit (60 / 60s per client IP)
        rl_hdrs = {"X-Forwarded-For": "203.0.113.55"}
        paths = ("/api/web/v1/rankings", "/api/web/v1/results", "/api/web/v1/lobbies")
        for i in range(60):
            st, _, _ = await _http_req(port, "GET", paths[i % 3], headers=rl_hdrs)
            self.assertEqual(st, 200)
        st, hdrs, body = await _http_req(port, "GET", "/api/web/v1/rankings", headers=rl_hdrs)
        self.assertEqual(st, 429)
        self.assertEqual(json.loads(body)["error"]["code"], "RATE_LIMITED")
        self.assertIn("retry-after", hdrs)


if __name__ == "__main__":
    unittest.main()
