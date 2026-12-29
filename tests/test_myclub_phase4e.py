"""Tests for myClub Phase 4e: Achievements, Coach/Training Polish, Coin History, Wishlist & MYCLUB COMPLG."""

from __future__ import annotations

import os
import tempfile
import unittest
from typing import Any

from pes18_server.config import RESULT_OK, ServerConfig
from pes18_server.database import Database
from pes18_server.handlers import ClientSession, CommandDispatcher
from pes18_server.msgpack_codec import packb, unpackb
from pes18_server.myclub_store import MYCLUB_SCHEMA_VERSION


class TestMyClubPhase4e(unittest.TestCase):
    def setUp(self) -> None:
        fd, self.db_path = tempfile.mkstemp(prefix="pes18_myclub_4e_", suffix=".db")
        os.close(fd)
        self.db = Database(self.db_path)
        self.cfg = ServerConfig(db_path=self.db_path)
        self.disp = CommandDispatcher(self.cfg, self.db)
        self.sess = ClientSession(peer="127.0.0.1:42501")
        acct = self.db.get_or_create_account("mc_4e_user")
        _, p = self.db.create_player(acct, "Phase4eUser")
        assert not isinstance(p, str)
        self.pid = p.pid
        self.sess.current_pid = self.pid
        self.db.ensure_myclub_profile(self.pid, "Phase4e")

    def tearDown(self) -> None:
        self.disp.close()
        self.db.close()
        try:
            os.remove(self.db_path)
        except OSError:
            pass

    def _call(self, msgid: str, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        req: dict[str, Any] = {"msgid": msgid, "rqid": 1, "pid": self.pid}
        if extra:
            req.update(extra)
        resp = self.disp.dispatch(self.sess, req)
        self.assertEqual(resp["result"], RESULT_OK)
        return resp

    def test_achievements_list_set_read_claim_and_idempotency(self) -> None:
        self.assertEqual(MYCLUB_SCHEMA_VERSION, 15)
        self.assertEqual(self.db.get_myclub_schema_version(), 15)

        lst0 = self._call("CMD_GET_MYCLUB_ACHIEVEMENTLIST")
        self.assertEqual(lst0["achievement_list_num"], 10)
        cats = [unpackb(b)["achievement_category"] for b in lst0["achievement_list"]]
        self.assertIn("PLAY_VSCOM_MATCH", cats)
        self.assertIn("JOIN_VSCOM_COMPE", cats)

        # Increment PLAY_VSCOM_MATCH to 1 -> becomes claimable (50 myClub Coins, matching Konami PES 2018)
        self._call("CMD_SET_MYCLUB_ACHIEVEMENT", {"achievement_category": "PLAY_VSCOM_MATCH"})
        self._call("CMD_SEND_MYCLUB_READ_ACHIEVEMENTLIST", {"achievement_category_list": ["PLAY_VSCOM_MATCH"]})
        lst1 = [unpackb(b) for b in self._call("CMD_GET_MYCLUB_ACHIEVEMENTLIST")["achievement_list"]]
        vs_row = next(r for r in lst1 if r["achievement_category"] == "PLAY_VSCOM_MATCH")
        self.assertEqual(vs_row["value"], 1)
        self.assertEqual(vs_row["is_new"], "NO")
        m0_pres = unpackb(unpackb(vs_row["milestone_list"][0])["present"])
        self.assertEqual((m0_pres["present_type"], m0_pres["count"]), ("PES_POINT", 50))

        coins_before = self.db.ensure_myclub_profile(self.pid)["pes_point"]
        recv = self._call("CMD_RECV_MYCLUB_ACHIEVEMENT_BONUS", {"achievement_category": "PLAY_VSCOM_MATCH", "is_all": "NO"})
        self.assertEqual(len(recv["recv_achievement_list"]), 1)
        self.assertEqual(self.db.ensure_myclub_profile(self.pid)["pes_point"], coins_before + 50)

        # Second claim on same milestone must be idempotent (0 rewards)
        recv2 = self._call("CMD_RECV_MYCLUB_ACHIEVEMENT_BONUS", {"achievement_category": "PLAY_VSCOM_MATCH", "is_all": "NO"})
        self.assertEqual(len(recv2["recv_achievement_list"]), 0)
        self.assertEqual(self.db.ensure_myclub_profile(self.pid)["pes_point"], coins_before + 50)

    def test_coach_contract_update_special_training_coins_wishlist_and_myclub_complg(self) -> None:
        # 1. Coach free Norma contract extension
        coaches = self.db.list_myclub_coaches(self.pid)
        cid = int(coaches[0]["coach_unique_id"])
        old_term = int(coaches[0]["contract_term"])
        upd = self._call("CMD_UPDATE_MYCLUB_COACH_CONTRACT", {"coach_unique_id": cid})
        self.assertEqual(upd["next_norma"], 15)
        self.assertEqual(upd["contract_term"], min(99, old_term + 25))

        # 2. Special training coach item adds EXP cleanly without exceeding level_limit
        gpid = int(self.db.list_myclub_players(self.pid)[0]["gameplayer_id"])
        tr = self._call(
            "CMD_USE_MYCLUB_SPECIAL_TRAINING_COACH_ITEM",
            {"gameplayer_id": gpid, "use_item_list": [packb({"item_variation": "SPECIAL_TRAINER", "count": 2})]},
        )
        self.assertEqual(tr["exp_added"], 2000)
        self.assertGreater(unpackb(tr["exp_info_post"])["level"], unpackb(tr["exp_info_pre"])["level"])

        # 3. Increased coin list reflects ledger coin top-ups
        self.db.apply_myclub_currency_delta(self.pid, delta_coins=500, reason="test_coin_bonus")
        coins = self._call("CMD_GET_MYCLUB_INCREASED_COINLIST", {"start_index": 0})
        self.assertEqual(coins["increased_coin_list_total"], 2)
        self.assertEqual(coins["pes_point_free"], 750)
        self.assertEqual(unpackb(coins["increased_pes_point_list"][0])["pes_point"], 500)

        # 4. Auction wishlist priority promotion (CMD_SET_MYCLUB_WISHLIST_AT_TOP)
        w1 = self.db.add_myclub_auction_wish(self.pid, "LEAGUE_ENG", 5)
        w2 = self.db.add_myclub_auction_wish(self.pid, "LEAGUE_SPA", 5)
        self._call("CMD_SET_MYCLUB_WISHLIST_AT_TOP", {"wishlist_id": w2})
        wlist, _ = self.db.list_myclub_auction_wish(self.pid)
        self.assertEqual([w["wishlist_id"] for w in wlist[:2]], [w2, w1])

        # 5. Seeded MYCLUB Online Competitions (COMPLG compe_mode="MYCLUB")
        mc_comps = self._call("CMD_GET_COMPLG_LIST", {"compe_list_kind": "NOW_PLAY", "compe_mode": "MYCLUB"})
        self.assertGreaterEqual(mc_comps["compe_num"], 2)
        names = [unpackb(b)["compe_name"] for b in mc_comps["compe_list"]]
        self.assertIn("myClub Open Cup", names)
        self.assertIn("myClub SIM Championship", names)

    def test_unlock_modes_online_challenge_wdl_and_store_flow(self) -> None:
        import json as _json
        from pes18_server.httpd.http_server import Pes18HttpServer
        from pes18_server.myclub_store.compev_banners import get_compev_default_asset

        # 1. Main menu unlocks Friendly Match (all 3 enable flags YES) + Competitions + Online Challenge Cup
        menu0 = self._call("CMD_GET_MYCLUB_MAINMENU_INFO")
        self.assertEqual(menu0["is_free_enable"], "YES")
        self.assertEqual(menu0["is_coop_enable"], "YES")
        self.assertEqual(menu0["is_pesleague_enable"], "YES")
        self.assertEqual(menu0["exist_compe"], "YES")
        self.assertEqual(menu0["exist_compe_joinnable"], "YES")
        self.assertEqual(menu0["exist_online_challenge"], "YES")
        self.assertEqual(menu0["exist_online_challenge_not_cleared"], "YES")

        # 2. Online Challenge Cup live wire compe_mode="EVENT" returns 2 cups + PNG banners/logos
        self._call("CMD_JOIN_COMPEV_MODE", {"compe_mode": "EVENT"})
        ev_list = self._call("CMD_GET_COMPEV_LIST", {"compe_list_kind": "NOW_PLAY", "compe_mode": "EVENT"})
        self.assertEqual(ev_list["compe_num"], 2)
        ev_ids = [unpackb(b)["compe_id"] for b in ev_list["compe_list"]]
        self.assertEqual(ev_ids, [5101, 5102])
        self.assertTrue((get_compev_default_asset("compev_banner_5101") or b"").startswith(b"\x89PNG"))
        self.assertTrue((get_compev_default_asset("compev_logo_5102") or b"").startswith(b"\x89PNG"))

        # 3. Non-myClub matches (RANK_MATCH / FREE_MATCH_1VS1) must NOT leak into myClub LAST 20 RESULTS
        with self.db._conn:
            self.db._conn.execute(
                """
                INSERT INTO matches (match_id, room_id, played_at, home_pid, away_pid, home_name, away_name,
                    home_team_id, away_team_id, home_score, away_score, winner_side, match_category)
                VALUES ('non_mc_1', 1, 1700000000, ?, 999, 'Phase4e', 'Other', 108, 109, 2, 1, 'WINNER_HOME', 'RANK_MATCH')
                """,
                (self.pid,),
            )
        self.assertEqual(len(self._call("CMD_GET_MYCLUB_MAINMENU_INFO")["game_result_wdl"]), 0)
        self.assertEqual(self._call("CMD_GET_GAMERESULTS", {"game_res_type": "MYCLUB"})["rlist_num"], 0)
        # VS COM match populates game_result_wdl (club emblem + WIN), com_result_list, and LAST 20 RESULTS
        self._call(
            "CMD_SET_MYCLUB_VSCOM_GAMERESULT",
            {
                "cpu_level": "NORMAL",
                "winner_side": "WINNER_HOME",
                "team": [108, 101],
                "score": [packb({"score_1st": 3, "score_2nd": 0}), packb({"score_1st": 1, "score_2nd": 0})],
            },
        )
        menu1 = self._call("CMD_GET_MYCLUB_MAINMENU_INFO")
        self.assertEqual(menu1["com_match_num"], 1)
        self.assertEqual(len(menu1["game_result_wdl"]), 1)
        wdl0 = unpackb(menu1["game_result_wdl"][0])
        self.assertEqual(wdl0["team_id"], 101)
        self.assertEqual(wdl0["game_result"], "WIN")
        self.assertEqual(menu1["com_result_list_num"], 1)
        self.assertEqual(unpackb(menu1["com_result_list"][0])["team_id"], 101)
        hist = self._call("CMD_GET_GAMERESULTS", {"game_res_type": "MYCLUB"})
        self.assertEqual(hist["rlist_num"], 1)
        h0 = unpackb(hist["rlist"][0])
        self.assertEqual(h0["team"], [108, 101])
        self.assertEqual(unpackb(h0["player"][1])["is_com"], "YES")

        # 4. myClub Store TCP + HTTP Steam MicroTxn lifecycle (opt-in atomic + idempotent Coin top-up)
        self.cfg.store_purchase_enabled = True
        self.assertEqual(self._call("CMD_CHECK_MYCLUB_STORE")["is_enable"], "YES")
        prods = self._call("CMD_GET_STORE_PRODUCT_LIST")
        self.assertEqual(prods["product_list_num"], 6)
        coins_before = int(self.db.ensure_myclub_profile(self.pid)["pes_point"])
        tx = self._call("CMD_START_STORE_TRANSACTION", {"product_id": 102, "use_num": 1})
        self.assertGreater(tx["transaction_id"], 0)
        self._call("CMD_END_STORE_TRANSACTION", {"product_id": 102, "transaction_id": tx["transaction_id"]})
        self.assertEqual(int(self.db.ensure_myclub_profile(self.pid)["pes_point"]), coins_before + 250)
        # Replaying same transaction_id must be idempotent
        self._call("CMD_END_STORE_TRANSACTION", {"product_id": 102, "transaction_id": tx["transaction_id"]})
        self.assertEqual(int(self.db.ensure_myclub_profile(self.pid)["pes_point"]), coins_before + 250)

        http = Pes18HttpServer(self.cfg, self.db)
        st_code, _, st_body = http._route("POST", "/pes18/steam_store_start", f"msgid=CMD_START_STEAM_STORE&rqid=9&pid={self.pid}&itemid=101".encode())
        self.assertEqual(st_code, 200)
        order_id = _json.loads(st_body)["orderid"]
        self.assertGreater(order_id, 0)
        st_code2, _, _ = http._route("POST", "/pes18/steam_store_end", f"msgid=CMD_END_STEAM_STORE&rqid=10&pid={self.pid}&itemid=101&orderid={order_id}".encode())
        self.assertEqual(st_code2, 200)
        self.assertEqual(int(self.db.ensure_myclub_profile(self.pid)["pes_point"]), coins_before + 350)
        _, _, state_body = http._route("POST", "/pes18/steam_store_state", f"msgid=CMD_GET_STEAM_STORE_STATE&rqid=11&pid={self.pid}&orderid={order_id}".encode())
        self.assertEqual(_json.loads(state_body)["state"], "COMPLETED")
        _, _, link_body = http._route("POST", "/pes18/storelink", b"msgid=CMD_GET_STORELINK&rqid=12&region=EU")
        self.assertEqual(_json.loads(link_body)["result"], RESULT_OK)

    def test_reset_team_onboarding_tutorial_login_bonus_and_event_feed(self) -> None:
        # 1. Top up Coins so we can confirm Reset Team preserves Coins & resets GP/progress
        self.db.apply_myclub_currency_delta(self.pid, delta_coins=500, reason="pre_reset_coins")
        self._call("CMD_RESET_MYCLUB_TEAM")
        u0 = self._call("CMD_GET_MYCLUB_USER_INFO")
        self.assertEqual(u0["progress_status"], "PROGRESS_CREATE_TEAM")
        self.assertEqual(u0["pes_point"], 750)
        self.assertEqual(u0["gp"], 0)
        self.assertEqual(self._call("CMD_GET_MYCLUB_GAMEPLAYERLIST")["gameplayer_list_num"], 0)

        # 2. Special Coach registration + Authentic 4 starter managers (Sabatini, Aramburu, Fischer, Roldan)
        spec_c = self._call("CMD_GET_MYCLUB_SPECIAL_COACH_DATA_LIST")["special_coach_list"]
        self.assertEqual([unpackb(b)["coach_name"] for b in spec_c], ["SABATINI", "ARAMBURU", "FISCHER", "ROLDAN"])
        dcoaches = self._call("CMD_GET_MYCLUB_DEFAULT_COACHLIST")
        self.assertEqual(dcoaches["default_coach_list_num"], 4)
        dc0 = unpackb(dcoaches["default_coach_list"][0])
        self.assertEqual((dc0["coach_id"], dc0["management"], dc0["overall"], dc0["adaptability"]), (900001, 280, 68, 65))
        self.assertTrue(len(dc0["formation_data"]) > 100)
        sel_cid = dc0["coach_id"]
        self._call(
            "CMD_CREATE_MYCLUB_TEAM",
            {
                "team_name": "Revived Fresh FC",
                "team_name_short": "RFX",
                "base_team_id": 109,
                "coach_id": sel_cid,
                "rental_gameplayer_id": 2586,
                "team_name_commentary_id": 12,
                "home_town": packb({"nation_id": 100, "label": "ID", "name": "Jakarta"}),
            },
        )
        u1 = self._call("CMD_GET_MYCLUB_USER_INFO")
        self.assertEqual(u1["progress_status"], "PROGRESS_MEMBER_CHANGE")
        self.assertEqual(u1["team_name"], "Revived Fresh FC")
        self.assertEqual(u1["base_team_id"], 109)
        self.assertEqual(u1["pes_point"], 750)
        self.assertEqual(self._call("CMD_GET_MYCLUB_GAMEPLAYERLIST")["gameplayer_list_num"], 23)

        # 3. Real PES2018.exe tutorial auto-progression (ZERO loop: Special Agent -> Scout -> Records -> Continue!)
        # Client only sends CMD_SEND_MYCLUB_PROGRESS_STATUS after MEMBER_CHANGE, then relies on server auto-advance.
        nxt0 = self._call("CMD_SEND_MYCLUB_PROGRESS_STATUS", {"status": "PROGRESS_MEMBER_CHANGE"})["next_status"]
        self.assertEqual(nxt0, "PROGRESS_CONTRACT_SPECIAL_AGENT")
        self._call(
            "CMD_USE_MYCLUB_AGENT",
            {
                "agent_list": [packb({"agent_id": 9001, "type": "SPECIAL", "skill": "SPECIAL", "grade": 5, "team_id": 0, "nation_id": 0})],
                "agent_list_num": 1,
            },
        )
        self.assertEqual(self._call("CMD_GET_MYCLUB_USER_INFO")["progress_status"], "PROGRESS_SCOUT_SETTING")
        self._call(
            "CMD_USE_MYCLUB_AGENT",
            {
                "agent_list": [packb({"agent_id": 5001, "type": "SCOUT", "skill": "LEAGUE_ENG", "grade": 3, "team_id": 0, "nation_id": 0})],
                "agent_list_num": 1,
            },
        )
        self.assertEqual(self._call("CMD_GET_MYCLUB_USER_INFO")["progress_status"], "PROGRESS_ACHIEVEMENT_LIST")
        # Records claim finishes tutorial cleanly and monotonic guard prevents rewinding!
        claim = self._call("CMD_RECV_MYCLUB_ACHIEVEMENT_BONUS", {"achievement_category": "GET_PLAYER_BY_SPECIAL_AGENT", "is_all": "NO"})
        self.assertEqual(len(claim["recv_achievement_list"]), 1)
        self.assertEqual(self._call("CMD_GET_MYCLUB_USER_INFO")["progress_status"], "PROGRESS_CONTINUE_MYCLUB")
        self.assertEqual(
            self._call("CMD_SEND_MYCLUB_PROGRESS_STATUS", {"status": "PROGRESS_MEMBER_CHANGE"})["next_status"],
            "PROGRESS_CONTINUE_MYCLUB",
        )

        # 4. Daily Login Bonus (grants once per UTC day to Inbox, idempotent on repeat) & Event Feed
        lb1 = self._call("CMD_GET_MYCLUB_LOGIN_BONUS")
        self.assertEqual(lb1["is_bonus"], "YES")
        self.assertEqual(lb1["today_bonus_number"], 1)
        self.assertEqual(lb1["login_bonus_list_num"], 7)
        lb2 = self._call("CMD_GET_MYCLUB_LOGIN_BONUS")
        self.assertEqual(lb2["is_bonus"], "NO")
        feed = self._call("CMD_GET_MYCLUB_EVENT_FEED")
        self.assertGreaterEqual(len(feed["news_info"]), 2)

    def test_web_rest_api_club_switch_custom_inbox_and_custom_news(self) -> None:
        import json as _json
        from pes18_server.httpd.http_server import Pes18HttpServer

        http = Pes18HttpServer(self.cfg, self.db)

        # 1. Change myClub Club (logo/kits/name) & base player profile from Web JSON API
        sc, _, body = http._route(
            "POST", "/api/myclub/club",
            _json.dumps({"pid": self.pid, "base_team_id": 101, "team_name": "Web Arsenal FC", "team_name_short": "ARS"}).encode(),
        )
        self.assertEqual(sc, 200)
        self.assertEqual(_json.loads(body)["club"]["base_team_id"], 101)
        u = self._call("CMD_GET_MYCLUB_USER_INFO")
        self.assertEqual((u["base_team_id"], u["team_name"], u["team_name_short"]), (101, "Web Arsenal FC", "ARS"))

        sc_a, _, body_a = http._route("GET", f"/api/account?pid={self.pid}", b"")
        self.assertEqual(sc_a, 200)
        self.assertEqual(_json.loads(body_a)["account"]["team_name"], "Web Arsenal FC")

        # 2. Custom Inbox gifts via JSON API (Coins + Special Agent + 5★ Scout + Item) -> claim & spin!
        sc_in, _, body_in = http._route(
            "POST", "/api/myclub/inbox/send",
            _json.dumps({"pid": "all", "title": "Jump Start Bonus", "item_type": "COINS", "amount": 100}).encode(),
        )
        self.assertEqual(sc_in, 200)
        self.assertEqual(_json.loads(body_in)["delivered_count"], 1)
        sc_ag, _, _ = http._route(
            "POST", "/api/myclub/inbox/send",
            _json.dumps({"pid": self.pid, "title": "Veterans Bonus", "item_type": "SPECIAL_AGENT", "agent_id": 2001, "name": "PES 18 Special Agent", "amount": 1}).encode(),
        )
        self.assertEqual(sc_ag, 200)
        plist = [unpackb(b) for b in self._call("CMD_GET_MYCLUB_PRESENTLIST")["present_list"]]
        self.assertTrue(any(p["title"] == "Jump Start Bonus" and p["present_type"] == "PES_POINT" and p["count"] == 100 for p in plist))
        ag_pres = next(p for p in plist if p["present_type"] == "SPECIAL_AGENT" and p["entity_id"] == 2001)
        self.assertEqual((ag_pres["title"], ag_pres["name"], ag_pres["count"]), ("Veterans Bonus", "PES 18 Special Agent", 1))
        # Claim Special Agent from Inbox -> immediately ownable & spinnable via CMD_USE_MYCLUB_AGENT!
        self._call("CMD_RECV_MYCLUB_PRESENT", {"present_id": ag_pres["present_id"], "is_all": "NO"})
        spin = self._call(
            "CMD_USE_MYCLUB_AGENT",
            {"agent_list": [packb({"agent_id": 2001, "type": "SPECIAL", "skill": "SPECIAL", "grade": 5, "team_id": 0, "nation_id": 0})], "agent_list_num": 1},
        )
        self.assertTrue(spin["gameplayer"])

        # 3. Custom myClub EVENT ticker + URGENT popup via JSON API -> live TCP commands return them!
        http._route(
            "POST", "/api/myclub/news/create",
            _json.dumps({"kind": "EVENT", "title": "Ticker", "body": "Custom Event Ticker Live!"}).encode(),
        )
        http._route(
            "POST", "/api/myclub/news/create",
            _json.dumps({"kind": "URGENT", "title": "Jump Start Campaign", "body": "10,000 GP Everyday!"}).encode(),
        )
        ev = [unpackb(b) for b in self._call("CMD_GET_MYCLUB_EVENT_FEED")["news_info"]]
        self.assertEqual(ev[0]["text"], "Custom Event Ticker Live!")
        urg = self._call("CMD_GET_URGENT_ANNOUNCEMENT")
        self.assertEqual(urg["is_announcement"], "YES")
        self.assertEqual(unpackb(urg["announcement_data"])["title"], "Jump Start Campaign")
        # Second fetch for same player must NOT repeat popup (marked read server-side)
        urg2 = self._call("CMD_GET_URGENT_ANNOUNCEMENT")
        self.assertEqual(urg2["is_announcement"], "NO")

        # 4. Catalog, Online Info, Admin UI & Cloud Match Bonus (10 matches -> Inbox GP, idempotent!)
        sc_cat, _, body_cat = http._route("GET", "/api/catalog/status", b"")
        self.assertEqual(sc_cat, 200)
        self.assertTrue(_json.loads(body_cat)["ok"])
        sc_inf, _, body_inf = http._route("GET", "/api/info", b"")
        self.assertEqual(sc_inf, 200)
        self.assertGreaterEqual(_json.loads(body_inf)["count"], 1)
        sc_adm, _, body_adm = http._route("GET", "/admin", b"")
        self.assertEqual(sc_adm, 200)
        self.assertIn(b"myClub Inbox Gifts", body_adm)

        for i in range(10):
            self.db.record_myclub_cloud_match(self.pid, home_score=2 if i < 6 else 1, away_score=1)
        cm1 = self._call("CMD_GET_MYCLUB_CLOUDMATCH_BONUS")
        self.assertEqual((cm1["match_num"], cm1["win_num"], cm1["draw_num"], cm1["lose_num"]), (10, 6, 4, 0))
        cb = unpackb(cm1["cloud_bonus"])
        self.assertEqual((cb["present_type"], cb["count"]), ("GP", 1000 + 6 * 300 + 4 * 150))
        # Second call must be idempotent (0 pending matches -> NONE)
        cm2 = self._call("CMD_GET_MYCLUB_CLOUDMATCH_BONUS")
        self.assertEqual(cm2["match_num"], 0)
        self.assertEqual(unpackb(cm2["cloud_bonus"])["present_type"], "NONE")


if __name__ == "__main__":
    unittest.main(verbosity=2)
