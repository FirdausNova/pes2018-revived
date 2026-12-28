"""HTTP integration tests for /api/web/v1/{live,competitions,leaderboards,myclub/pvp,myclub/vscom}."""

from __future__ import annotations

import json
import time
import unittest
from unittest.mock import patch

from pes18_server.config import LobbyConfig
from pes18_server.store.coop_store import CoopRoomRecord
from tests.helpers import ServerTestCase
from tests.test_web_api_public import _http_req


class TestWebApiCommunity(ServerTestCase):
    async def test_empty_community_feeds_return_empty_items(self) -> None:
        port = self.http.bound_port
        self.db._conn.execute("DELETE FROM competitions")
        self.db._conn.commit()
        for path in (
            "/api/web/v1/live",
            "/api/web/v1/competitions",
            "/api/web/v1/leaderboards",
            "/api/web/v1/myclub/pvp",
            "/api/web/v1/myclub/vscom",
        ):
            st, hdrs, body = await _http_req(port, "GET", path)
            self.assertEqual(st, 200, path)
            self.assertEqual(hdrs.get("cache-control"), "no-store")
            self.assertNotIn("set-cookie", hdrs)
            self.assertEqual(json.loads(body), {"ok": True, "items": []})

    async def test_live_matches_regular_myclub_coop_without_minute(self) -> None:
        port = self.http.bound_port
        now = int(time.time())
        self.cfg.lobbies = [
            LobbyConfig(lobby_id=1, name="Free", lobby_type="FREE"),
            LobbyConfig(lobby_id=2, name="myClub", lobby_type="MYCLUB"),
        ]
        a1, a2, a3, a4, a5 = (self.db.get_or_create_account(f"lv{i}") for i in range(1, 6))
        _, p1 = self.db.create_player(a1, "Raka")
        _, p2 = self.db.create_player(a2, "Dito")
        _, p3 = self.db.create_player(a3, "Ilham")
        _, p4 = self.db.create_player(a4, "Bagas")
        _, p5 = self.db.create_player(a5, "Tono")
        assert all(not isinstance(p, str) for p in (p1, p2, p3, p4, p5))
        self.db._conn.execute(
            "INSERT INTO myclub_profiles (pid, team_name, base_team_id, created_at, updated_at) VALUES (?, 'Garuda FC', 109, ?, ?)",
            (p3.pid, now, now),
        )
        self.db._conn.execute(
            "INSERT INTO myclub_profiles (pid, team_name, base_team_id, created_at, updated_at) VALUES (?, 'Biru United', 108, ?, ?)",
            (p4.pid, now, now),
        )
        self.db._conn.commit()

        # Waiting room must be excluded
        self.db.create_room(lobby_id=1, owner_pid=p5.pid, name="WaitingRoom")

        # Active Friendly room with no goals yet (score omitted, no minute)
        rm_free = self.db.create_room(lobby_id=1, owner_pid=p1.pid, name="LiveFriendly")
        rm_free.members.append(p2.pid)
        rm_free.state = "MATCH"
        rm_free.teams[p1.pid] = 109
        rm_free.teams[p2.pid] = 108

        # Active myClub room with goals (uses myClub team names + score, no minute)
        rm_mc = self.db.create_room(lobby_id=2, owner_pid=p3.pid, name="LiveMyClub")
        rm_mc.members.append(p4.pid)
        rm_mc.state = "MATCH"
        rm_mc.goals.update({(10, "HOME"), (25, "HOME"), (40, "AWAY")})

        # Active Co-op room
        self.db.coop_rooms[3] = CoopRoomRecord(
            room_id=3, owner_pid=p1.pid, clan_name="Nusantara", enemy_team_id=109,
            is_game="YES", members=[p1.pid, p2.pid], is_myclub_mode=True,
            goals={(15, "HOME")},
        )

        st, _, body = await _http_req(port, "GET", "/api/web/v1/live")
        self.assertEqual(st, 200)
        items = json.loads(body)["items"]
        self.assertEqual(len(items), 3)
        for it in items:
            self.assertNotIn("minute", it)

        by_mode = {it["mode"]: it for it in items}
        fr = by_mode["Friendly"]
        self.assertEqual((fr["home"], fr["away"]), ("Raka", "Dito"))
        self.assertNotIn("score", fr)
        self.assertEqual(fr["homeTeamId"], 109)
        self.assertEqual(fr["homeLogo"], "/api/web/v1/assets/club/109.png")
        self.assertEqual(fr["awayTeamId"], 108)
        self.assertEqual(fr["awayLogo"], "/api/web/v1/assets/club/108.png")

        mc = by_mode["myClub"]
        self.assertEqual((mc["home"], mc["away"]), ("Garuda FC", "Biru United"))
        self.assertEqual(mc["score"], [2, 1])

        cp = by_mode["myClub Co-op"]
        self.assertEqual(cp["home"], "Nusantara")
        self.assertEqual(cp["awayTeamId"], 109)
        self.assertEqual(cp["awayLogo"], "/api/web/v1/assets/club/109.png")
        self.assertEqual(cp["score"], [1, 0])

        # Limit validation
        self.assertEqual(len(json.loads((await _http_req(port, "GET", "/api/web/v1/live?limit=2"))[2])["items"]), 2)
        st_bad, _, body_bad = await _http_req(port, "GET", "/api/web/v1/live?limit=101")
        self.assertEqual(st_bad, 400)
        self.assertEqual(json.loads(body_bad)["error"]["code"], "INVALID_PARAM")

    async def test_competitions_playoffs_penalties_and_no_duplication(self) -> None:
        port = self.http.bound_port
        now = int(time.time())
        a1 = self.db.get_or_create_account("cp1")
        a2 = self.db.get_or_create_account("cp2")
        _, p1 = self.db.create_player(a1, "Bima")
        _, p2 = self.db.create_player(a2, "Sena")
        assert not isinstance(p1, str) and not isinstance(p2, str)

        comps = self.db.list_competitions(compe_mode="")
        self.assertGreaterEqual(len(comps), 1)
        cid = int(comps[0]["compe_id"])
        self.db._conn.execute(
            """
            INSERT INTO comp_matches (
                compe_id, played_at, home_pid, away_pid, home_score, away_score, home_pk, away_pk,
                winner_side, gameend_reason
            ) VALUES (?, ?, ?, ?, 1, 0, 5, 4, 'WINNER_HOME', 'NORMAL_END')
            """,
            (cid, now - 300, p1.pid, p2.pid),
        )
        bracket = {
            "rounds": {
                "4": [
                    {
                        "home_pid": p1.pid, "away_pid": 998877, "home_score": 2, "away_score": 1,
                        "home_pk": 0, "away_pk": 0, "is_end": "TRUE",
                    }
                ]
            }
        }
        self.db._conn.execute(
            """
            INSERT OR REPLACE INTO comp_playoffs (compe_id, phase, current_round, round_start_time, bracket_json, updated_at)
            VALUES (?, 'PLAYOFF', 4, ?, ?, ?)
            """,
            (cid, now + 600, json.dumps(bracket), now),
        )
        self.db._conn.commit()

        st, _, body = await _http_req(port, "GET", "/api/web/v1/competitions")
        self.assertEqual(st, 200)
        items = json.loads(body)["items"]
        cup = next(x for x in items if x["id"] == f"cup-{cid}")
        self.assertEqual(cup["status"], "in_progress")
        self.assertEqual(cup["phase"], {"id": "Babak Gugur", "en": "Playoffs"})
        self.assertIn("nextMatch", cup)
        # Completed qualifier matches appear in results ONLY (not duplicated into qualifiers)
        self.assertNotIn("qualifiers", cup)
        self.assertEqual(len(cup["results"]), 1)
        self.assertEqual(cup["results"][0]["score"], [1, 0])
        self.assertEqual(cup["results"][0]["penalties"], [5, 4])
        # Playoff bracket includes Final and never leaks missing pid
        self.assertEqual(cup["playoffs"][0]["round"], "Final")
        self.assertEqual(cup["playoffs"][0]["matches"][0]["home"], "Bima")
        self.assertEqual(cup["playoffs"][0]["matches"][0]["away"], "Unknown")
        self.assertNotIn("998877", body.decode("utf-8"))

    async def test_leaderboards_and_myclub_pvp_vscom_separation(self) -> None:
        port = self.http.bound_port
        now = int(time.time())
        a1 = self.db.get_or_create_account("lb1")
        a2 = self.db.get_or_create_account("lb2")
        self.db._conn.execute(
            "INSERT INTO players (account_id, name, rating, division, point, match_num, win_num, goal, lost_goal, created_at) "
            "VALUES (?, 'Arif', 800, 2, 1800, 10, 7, 25, 6, ?)",
            (a1, now),
        )
        p1_pid = int(self.db._conn.execute("SELECT last_insert_rowid()").fetchone()[0])
        self.db._conn.execute(
            "INSERT INTO players (account_id, name, rating, division, point, match_num, win_num, goal, lost_goal, created_at) "
            "VALUES (?, 'Rio', 750, 3, 1200, 4, 2, 12, 1, ?)",
            (a2, now),
        )
        p2_pid = int(self.db._conn.execute("SELECT last_insert_rowid()").fetchone()[0])
        self.db._conn.execute(
            "INSERT INTO myclub_profiles (pid, team_name, base_team_id, created_at, updated_at) VALUES (?, 'Garuda FC', 109, ?, ?)",
            (p1_pid, now, now),
        )
        self.db._conn.execute(
            "INSERT INTO myclub_profiles (pid, team_name, base_team_id, created_at, updated_at) VALUES (?, 'Timur FC', 108, ?, ?)",
            (p2_pid, now, now),
        )
        self.db._conn.executemany(
            """
            INSERT INTO matches (
                match_id, room_id, played_at, home_pid, away_pid, home_name, away_name,
                home_team_id, away_team_id, home_score, away_score, home_pk, away_pk,
                winner_side, gameend_reason, match_category
            ) VALUES (?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?, ?)
            """,
            [
                ("mc1", now - 100, p1_pid, p2_pid, "Arif", "Rio", 109, 108, 3, 1, "WINNER_HOME", "NORMAL_END", "MYCLUB_RANK"),
                # Interrupted match must NOT count in teams or myClub PvP
                ("mc2", now - 90, p1_pid, p2_pid, "Arif", "Rio", 109, 108, 9, 0, "WINNER_HOME", "DISCONNECT", "MYCLUB_RANK"),
                # VSCOM match must NOT leak into teams or myClub PvP
                ("vscom_1", now - 80, p1_pid, 0, "Garuda FC", "COM", 109, 101, 5, 0, "WINNER_HOME", "NORMAL_END", "VSCOM"),
            ],
        )
        self.db._conn.execute(
            "INSERT INTO myclub_vscom_state (pid, match_num, win_num, goal, updated_at) VALUES (?, 8, 6, 22, ?)",
            (p1_pid, now),
        )
        self.db._conn.execute(
            "INSERT INTO myclub_players (pid, gameplayer_id, goals, assists) VALUES (?, 4522, 14, 7)",
            (p1_pid,),
        )
        self.db._conn.commit()

        # Leaderboards: defence requires match_num >= 5 (only Arif qualifies)
        st, _, body = await _http_req(port, "GET", "/api/web/v1/leaderboards")
        self.assertEqual(st, 200)
        lb = json.loads(body)["items"]
        self.assertEqual([x["name"] for x in lb if x["metric"] == "active"], ["Arif", "Rio"])
        self.assertEqual([x["name"] for x in lb if x["metric"] == "defence"], ["Arif"])
        self.assertEqual([x["value"] for x in lb if x["metric"] == "defence"], [0.6])
        teams = [x for x in lb if x["metric"] == "teams"]
        self.assertEqual({t["teamId"]: t["value"] for t in teams}, {108: 1, 109: 1})
        self.assertEqual(teams[0]["image"], f"/api/web/v1/assets/club/{teams[0]['teamId']}.png")

        # myClub PvP: strictly from NORMAL_END MYCLUB* matches (3 goals, 1 win for Garuda FC; 1 goal, 0 wins for Timur FC)
        st, _, body = await _http_req(port, "GET", "/api/web/v1/myclub/pvp")
        self.assertEqual(st, 200)
        pvp = json.loads(body)["items"]
        pvp_goals = [x for x in pvp if x["metric"] == "teamGoals"]
        self.assertEqual([(x["name"], x["detail"], x["value"]) for x in pvp_goals], [("Garuda FC", "Arif", 3), ("Timur FC", "Rio", 1)])
        self.assertEqual(pvp_goals[0]["image"], "/api/web/v1/assets/club/109.png")
        pvp_wins = [x for x in pvp if x["metric"] == "wins"]
        self.assertEqual([(x["name"], x["detail"], x["value"]) for x in pvp_wins], [("Arif", "Garuda FC", 1)])
        self.assertEqual(pvp_wins[0]["clubImage"], "/api/web/v1/assets/club/109.png")

        # myClub VS COM: strictly from myclub_vscom_state + myclub_players
        st, _, body = await _http_req(port, "GET", "/api/web/v1/myclub/vscom")
        self.assertEqual(st, 200)
        vs = json.loads(body)["items"]
        self.assertEqual([(x["name"], x["value"]) for x in vs if x["metric"] == "teamGoals"], [("Garuda FC", 22)])
        self.assertEqual([(x["name"], x["value"]) for x in vs if x["metric"] == "wins"], [("Arif", 6)])
        scorers = [x for x in vs if x["metric"] == "scorers"]
        assists = [x for x in vs if x["metric"] == "assists"]
        self.assertEqual(scorers[0]["playerId"], 4522)
        self.assertEqual(scorers[0]["value"], 14)
        self.assertEqual(scorers[0]["image"], "/api/web/v1/assets/player/4522.png")
        self.assertEqual(scorers[0]["clubImage"], "/api/web/v1/assets/club/109.png")
        self.assertEqual(assists[0]["value"], 7)

        for path in ("/api/web/v1/leaderboards", "/api/web/v1/myclub/pvp", "/api/web/v1/myclub/vscom"):
            st_bad, _, body_bad = await _http_req(port, "GET", f"{path}?limit=51")
            self.assertEqual(st_bad, 400, path)
            self.assertEqual(json.loads(body_bad)["error"]["code"], "INVALID_PARAM")

    async def test_leaderboards_scorers_and_assists_from_match_events(self) -> None:
        port = self.http.bound_port
        now = int(time.time())
        a1 = self.db.get_or_create_account("sc1")
        a2 = self.db.get_or_create_account("sc2")
        _, p1 = self.db.create_player(a1, "Bima")
        _, p2 = self.db.create_player(a2, "Sena")
        assert not isinstance(p1, str) and not isinstance(p2, str)

        catalog = {
            4522: {"id": 4522, "name": "C. RONALDO", "team_id": 109, "team_name": "REAL MADRID"},
            8944: {"id": 8944, "name": "K. BENZEMA", "team_id": 109, "team_name": "REAL MADRID"},
            40323: {"id": 40323, "name": "P. AUBAMEYANG", "team_id": 101, "team_name": "Club #101"},
            40002: {"id": 40002, "name": "Z. IBRAHIMOVIC", "team_id": 0, "team_name": ""},
        }

        def fake_summary(gpid: int) -> dict[str, object]:
            return catalog.get(int(gpid), {"id": int(gpid), "name": f"Player #{int(gpid)}", "team_id": 0, "team_name": ""})

        # Match 1: NORMAL_END Friendly with regular goals, own goal, unknown player, and PK shootout
        self.db.record_match_result(
            match_id="100100", room_id=1, home_pid=p1.pid, away_pid=p2.pid,
            home_team_id=109, away_team_id=101, home_score=3, away_score=3,
            home_pk=4, away_pk=3, winner_side="WINNER_HOME",
            gameend_reason="NORMAL_END", match_category="FREE_MATCH_1VS1", played_at=now - 100,
            goal_events=[
                {"seq": 0, "side": "HOME", "minute": 10, "gtimer": 1000, "goal_gameplayer_id": 4522, "goal_player_side": "HOME", "is_own_goal": 0, "player_name": "C. RONALDO", "assist_gameplayer_id": 8944, "assist_player_side": "HOME", "assist_name": "K. BENZEMA"},
                {"seq": 1, "side": "HOME", "minute": 22, "gtimer": 2200, "goal_gameplayer_id": 4522, "goal_player_side": "HOME", "is_own_goal": 0, "player_name": "C. RONALDO", "assist_gameplayer_id": 999999, "assist_player_side": "HOME", "assist_name": ""},
                {"seq": 2, "side": "HOME", "minute": 35, "gtimer": 3500, "goal_gameplayer_id": 40002, "goal_player_side": "HOME", "is_own_goal": 0, "player_name": "Z. IBRAHIMOVIC", "assist_gameplayer_id": 8944, "assist_player_side": "HOME", "assist_name": "K. BENZEMA"},
                # Own goal must NOT count for scorer (40323) or assist (4522)
                {"seq": 3, "side": "HOME", "minute": 40, "gtimer": 4000, "goal_gameplayer_id": 40323, "goal_player_side": "AWAY", "is_own_goal": 1, "player_name": "P. AUBAMEYANG (OG)", "assist_gameplayer_id": 4522, "assist_player_side": "HOME", "assist_name": "C. RONALDO"},
                # Unknown catalog player (999999) with 4 goals must be skipped without consuming limit
                {"seq": 4, "side": "AWAY", "minute": 50, "gtimer": 5000, "goal_gameplayer_id": 999999, "goal_player_side": "AWAY", "is_own_goal": 0, "player_name": "", "assist_gameplayer_id": 0, "assist_player_side": "", "assist_name": ""},
                {"seq": 5, "side": "AWAY", "minute": 60, "gtimer": 6000, "goal_gameplayer_id": 999999, "goal_player_side": "AWAY", "is_own_goal": 0, "player_name": "", "assist_gameplayer_id": 0, "assist_player_side": "", "assist_name": ""},
                {"seq": 6, "side": "AWAY", "minute": 70, "gtimer": 7000, "goal_gameplayer_id": 999999, "goal_player_side": "AWAY", "is_own_goal": 0, "player_name": "", "assist_gameplayer_id": 0, "assist_player_side": "", "assist_name": ""},
                {"seq": 7, "side": "AWAY", "minute": 80, "gtimer": 8000, "goal_gameplayer_id": 999999, "goal_player_side": "AWAY", "is_own_goal": 0, "player_name": "", "assist_gameplayer_id": 0, "assist_player_side": "", "assist_name": ""},
            ],
        )
        # Match 2: NORMAL_END myClub PvP -> counts
        self.db.record_match_result(
            match_id="100101", room_id=1, home_pid=p1.pid, away_pid=p2.pid,
            home_team_id=109, away_team_id=101, home_score=1, away_score=0,
            winner_side="WINNER_HOME", gameend_reason="NORMAL_END", match_category="MYCLUB_RANK", played_at=now - 80,
            goal_events=[
                {"seq": 0, "side": "HOME", "minute": 55, "gtimer": 5500, "goal_gameplayer_id": 4522, "goal_player_side": "HOME", "is_own_goal": 0, "player_name": "C. RONALDO", "assist_gameplayer_id": 40323, "assist_player_side": "HOME", "assist_name": "P. AUBAMEYANG"},
            ],
        )
        # Match 3: DISCONNECT -> excluded
        self.db.record_match_result(
            match_id="100102", room_id=1, home_pid=p1.pid, away_pid=p2.pid,
            home_team_id=109, away_team_id=101, home_score=2, away_score=0,
            winner_side="WINNER_HOME", gameend_reason="DISCONNECT", match_category="FREE_MATCH_1VS1", played_at=now - 60,
            goal_events=[
                {"seq": 0, "side": "HOME", "minute": 15, "gtimer": 1500, "goal_gameplayer_id": 40323, "goal_player_side": "HOME", "is_own_goal": 0, "player_name": "P. AUBAMEYANG", "assist_gameplayer_id": 40002, "assist_player_side": "HOME", "assist_name": "Z. IBRAHIMOVIC"},
            ],
        )
        # Match 4: VSCOM -> excluded
        self.db.record_match_result(
            match_id="100103", room_id=1, home_pid=p1.pid, away_pid=0,
            home_team_id=109, away_team_id=101, home_score=2, away_score=0,
            winner_side="WINNER_HOME", gameend_reason="NORMAL_END", match_category="VSCOM", played_at=now - 40,
            goal_events=[
                {"seq": 0, "side": "HOME", "minute": 18, "gtimer": 1800, "goal_gameplayer_id": 40002, "goal_player_side": "HOME", "is_own_goal": 0, "player_name": "Z. IBRAHIMOVIC", "assist_gameplayer_id": 40323, "assist_player_side": "HOME", "assist_name": "P. AUBAMEYANG"},
            ],
        )

        with patch("pes18_server.webapi.web_api_rankings.get_player_summary", side_effect=fake_summary):
            st, _, body = await _http_req(port, "GET", "/api/web/v1/leaderboards")
            self.assertEqual(st, 200)
            items = json.loads(body)["items"]
            self.assertNotIn("Player #", body.decode("utf-8"))

            scorers = [x for x in items if x["metric"] == "scorers"]
            self.assertEqual(
                scorers,
                [
                    {"metric": "scorers", "name": "C. RONALDO", "detail": "REAL MADRID", "value": 3, "playerId": 4522, "image": "/api/web/v1/assets/player/4522.png"},
                    {"metric": "scorers", "name": "Z. IBRAHIMOVIC", "detail": "", "value": 1, "playerId": 40002, "image": "/api/web/v1/assets/player/40002.png"},
                ],
            )
            assists = [x for x in items if x["metric"] == "assists"]
            self.assertEqual(
                assists,
                [
                    {"metric": "assists", "name": "K. BENZEMA", "detail": "REAL MADRID", "value": 2, "playerId": 8944, "image": "/api/web/v1/assets/player/8944.png"},
                    {"metric": "assists", "name": "P. AUBAMEYANG", "detail": "", "value": 1, "playerId": 40323, "image": "/api/web/v1/assets/player/40323.png"},
                ],
            )

            # Limit applies after skipping unknown catalog players
            st_lim, _, body_lim = await _http_req(port, "GET", "/api/web/v1/leaderboards?limit=1")
            self.assertEqual(st_lim, 200)
            lim_items = json.loads(body_lim)["items"]
            self.assertEqual([x["playerId"] for x in lim_items if x["metric"] == "scorers"], [4522])
            self.assertEqual([x["playerId"] for x in lim_items if x["metric"] == "assists"], [8944])

    async def test_privacy_cors_and_methods(self) -> None:
        port = self.http.bound_port
        self.cfg.web_cors_origins = ["https://web.example.com"]
        self.cfg.trusted_proxies = ["127.0.0.1"]
        acc_id = self.db.get_or_create_account("110000100000888", steam_id="76561198888777666")
        self.db._conn.execute(
            "INSERT INTO players (pid, account_id, name, rating, division, point, match_num, win_num, goal, lost_goal, created_at) "
            "VALUES (776655, ?, 'CleanUser', 700, 3, 900, 6, 4, 10, 3, 1700000000)",
            (acc_id,),
        )
        self.db._conn.execute(
            "INSERT INTO myclub_vscom_state (pid, match_num, win_num, goal, updated_at) VALUES (776655, 3, 2, 5, 1700000000)"
        )
        self.db._conn.commit()

        forbidden = ("pid", "account_id", "steam_id", "776655", "76561198888777666", "198.51.100.88")
        for path in (
            "/api/web/v1/live",
            "/api/web/v1/competitions",
            "/api/web/v1/leaderboards",
            "/api/web/v1/myclub/pvp",
            "/api/web/v1/myclub/vscom",
        ):
            st, hdrs, body = await _http_req(
                port, "GET", path, headers={"Origin": "https://web.example.com", "X-Forwarded-For": "198.51.100.88"}
            )
            self.assertEqual(st, 200, path)
            self.assertEqual(hdrs.get("access-control-allow-origin"), "https://web.example.com")
            self.assertNotIn("access-control-allow-credentials", hdrs)
            text = body.decode("utf-8")
            for tok in forbidden:
                self.assertNotIn(tok, text, f"Sensitive token {tok!r} leaked in {path}")
            st_post, hdrs_post, _ = await _http_req(port, "POST", path, b"{}")
            self.assertEqual(st_post, 405, path)
            self.assertEqual(hdrs_post.get("allow"), "GET, OPTIONS")


if __name__ == "__main__":
    unittest.main()
