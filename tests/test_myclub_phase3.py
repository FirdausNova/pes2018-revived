"""Unit tests for PES 2018 myClub Phase 3: Agents, Scouts, Managers, Loans & Auction House."""

from __future__ import annotations

import os
import tempfile
import time
import unittest

from pes18_server.config import RESULT_OK, ServerConfig
from pes18_server.database import Database
from pes18_server.handlers import ClientSession, CommandDispatcher
from pes18_server.msgpack_codec import packb, unpackb
from pes18_server.myclub_store import MYCLUB_SCHEMA_VERSION


class MyClubPhase3Test(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self._tmp.close()
        self.db_path = self._tmp.name
        self.db = Database(self.db_path)
        self.cfg = ServerConfig(db_path=self.db_path)
        self.disp = CommandDispatcher(self.cfg, self.db)
        self.sess = ClientSession(peer="127.0.0.1:50003")
        acct = self.db.get_or_create_account("p3_user")
        _ok, p = self.db.create_player(acct, "Phase3User")
        assert not isinstance(p, str)
        self.pid = p.pid
        self.sess.current_pid = self.pid
        self.db.ensure_myclub_profile(self.pid, "Phase3User")
        # Grant extra GP for testing Agents, Managers, Loans & Auctions
        self.db.apply_myclub_currency_delta(self.pid, delta_gp=100000, delta_coins=1000, reason="test_fund")

    def tearDown(self) -> None:
        self.disp.close()
        self.db.close()
        try:
            os.unlink(self.db_path)
        except OSError:
            pass

    def _call(self, msgid: str, extra: dict | None = None) -> dict:
        req = {"msgid": msgid, "rqid": 1, "pid": self.pid}
        if extra:
            req.update(extra)
        resp = self.disp.dispatch(self.sess, req)
        self.assertEqual(resp["result"], RESULT_OK)
        return resp

    def test_schema_v11_and_starter_agents_seeded(self) -> None:
        self.assertEqual(self.db.get_myclub_schema_version(), MYCLUB_SCHEMA_VERSION)
        self.assertEqual(MYCLUB_SCHEMA_VERSION, 14)
        resp = self._call("CMD_GET_MYCLUB_AGENTLIST")
        self.assertGreaterEqual(resp["agent_list_num"], 4)
        items = [unpackb(b) for b in resp["agent_list"]]
        types = {it["type"] for it in items}
        self.assertIn("SCOUT", types)
        self.assertIn("SPECIAL", types)
        # Verify 5-element rate_table sums to 100000 (100.000%) in [White, Bronze, Silver, Gold, Black] order
        rate = unpackb(items[0]["rate"])
        self.assertEqual(len(rate["rate_table"]), 5)
        self.assertEqual(sum(rate["rate_table"]), 100000)
        self.assertEqual(len(rate["rate_player_num"]), 5)

    def test_top_agent_two_step_buy_and_ball_spin(self) -> None:
        mkt = self._call("CMD_GET_MYCLUB_MARKET_AGENTLIST", {"is_tutorial": "NO"})
        self.assertGreaterEqual(mkt["market_agent_list_num"], 7)
        agents = [unpackb(b) for b in mkt["market_agent_list"]]
        fw_agent = next(a for a in agents if a["agent_id"] == 1001)
        self.assertEqual(fw_agent["type"], "TOP")
        self.assertEqual(fw_agent["skill"], "TOP_POSITION_LARGE_FW")

        gp_before = self.db.ensure_myclub_profile(self.pid)["gp"]
        buy = self._call("CMD_BUY_MYCLUB_MARKET_AGENT", {"agent_id": 1001, "use_pes_point": "NO"})
        self.assertEqual(buy["gp"], gp_before - 10000)
        self.assertEqual(buy["lose_pes_point"], 0)

        # Verify owned count incremented and spin it via CMD_USE_MYCLUB_AGENT
        use = self._call(
            "CMD_USE_MYCLUB_AGENT",
            {
                "agent_list": [packb({"agent_id": 1001, "type": "TOP", "skill": "TOP_POSITION_LARGE_FW", "grade": 5, "team_id": 0, "nation_id": 0})],
                "agent_list_num": 1,
            },
        )
        self.assertTrue(use["gameplayer"])
        gp_obj = unpackb(use["gameplayer"])
        self.assertEqual(unpackb(gp_obj["level_info"])["level"], 30)
        self.assertEqual(gp_obj["contract_term"], 900)
        self.assertEqual(len(use["lottery_ball_cnt_list"]), 5)
        # PES2018.exe sub_140C92340 requires sum == 100 (0x64) to play ball-spin roulette!
        self.assertEqual(sum(use["lottery_ball_cnt_list"]), 100)
        # Signed Top Agent player (Silver/Gold/Black) must have real default_overall >= 75 (not White 65)
        self.assertGreaterEqual(gp_obj["default_overall"], 75)

        # Signed player must persist in myclub_players
        plist = [unpackb(b)["gameplayer_id"] for b in self._call("CMD_GET_MYCLUB_GAMEPLAYERLIST")["gameplayer_list"]]
        self.assertIn(gp_obj["gameplayer_id"], plist)

    def test_scout_simulator_combo_sign_and_sell(self) -> None:
        # Simulator with 2 starter Scouts: 3★ LEAGUE_ENG + 3★ POSITION_CF
        s1 = packb({"agent_id": 5001, "type": "SCOUT", "skill": "LEAGUE_ENG", "grade": 3, "team_id": 0, "nation_id": 0})
        s2 = packb({"agent_id": 5003, "type": "SCOUT", "skill": "POSITION_CF", "grade": 3, "team_id": 0, "nation_id": 0})
        sim = self._call("CMD_GET_MYCLUB_PROCURABLE_GAMEPLAYERLIST_SCOUT", {"agent_list": [s1, s2], "agent_list_num": 2})
        self.assertGreater(sim["gameplayer_list_num"], 0)
        procurable_ids = {unpackb(b)["gameplayer_id"] for b in sim["gameplayer_list"]}
        self.assertIn(110638, procurable_ids)  # Verified DP4 Silver English League CF

        # Reverse lookup: which owned scouts match player 110638?
        rev = self._call("CMD_GET_MYCLUB_PROCURABLE_SCOUTLIST_GAMEPLAYER", {"gameplayer": 110638})
        self.assertGreaterEqual(rev["agent_list_num"], 2)

        # Combine & sign player at level 1
        signed = self._call("CMD_USE_MYCLUB_AGENT", {"agent_list": [s1, s2], "agent_list_num": 2})
        gp_obj = unpackb(signed["gameplayer"])
        self.assertIn(gp_obj["gameplayer_id"], procurable_ids)
        self.assertEqual(unpackb(gp_obj["level_info"])["level"], 1)

        # Sell remaining 3★ NATION_EURO starter scout (agent_id=5002)
        s3 = packb({"agent_id": 5002, "type": "SCOUT", "skill": "NATION_EURO", "grade": 3, "team_id": 0, "nation_id": 0})
        sell = self._call("CMD_SELL_MYCLUB_SCOUT", {"agent_list": [s3]})
        self.assertGreater(sell["gain_gp"], 0)

    def test_manager_market_and_loan_players(self) -> None:
        mkt = self._call("CMD_GET_MYCLUB_MARKET_COACHLIST")
        self.assertGreaterEqual(mkt["market_coach_list_num"], 10)
        coaches = [unpackb(b) for b in mkt["market_coach_list"]]
        target = next(c for c in coaches if c["is_locked"] == "NO")
        cid = target["coach_id"]

        avail = self._call("CMD_GET_MYCLUB_IS_MARKET_COACH_AVAILABLE", {"coach_id": cid})
        self.assertEqual(avail["is_get"], "YES")

        bought = self._call("CMD_BUY_MYCLUB_MARKET_COACH", {"coach_id": cid, "use_pes_point": "NO", "is_coach_texture_use": "NO"})
        self.assertTrue(bought["coach"])
        self.assertEqual(unpackb(bought["coach"])["coach_id"], cid)
        # Re-checking availability must now return NO (already owned)
        self.assertEqual(self._call("CMD_GET_MYCLUB_IS_MARKET_COACH_AVAILABLE", {"coach_id": cid})["is_get"], "NO")

        norma = self._call("CMD_GET_MYCLUB_COACH_CONTRACT_NORMA", {"coach_unique_id": 1})
        self.assertEqual(norma["is_contract_end"], "NO")

        # Loan Players
        loans = self._call("CMD_GET_MYCLUB_DEFAULT_RENTAL_GAMEPLAYERLIST")
        self.assertGreater(loans["rental_gameplayer_list_num"], 0)
        first_loan = unpackb(loans["rental_gameplayer_list"][0])
        loan_pid = unpackb(first_loan["gameplayer"])["gameplayer_id"]
        rented = self._call("CMD_RENT_MYCLUB_GAMEPLAYER", {"gameplayer_id": loan_pid, "use_pes_point": "NO"})
        self.assertEqual(rented["gp"], bought["gp"] - first_loan["gp"])

    def test_auction_house_search_bid_outbid_refund_watch_wish_and_settlement(self) -> None:
        # Search open auctions (5★ only)
        flt = packb({"is_settings_rarity": "YES", "grade_list": [5]})
        res = self._call("CMD_GET_MYCLUB_REFINE_SEARCH_AUCTION_LIST", {"refine_search_auction": flt, "start_index": 0})
        self.assertGreater(res["total_auction_info_list_num"], 0)
        first = unpackb(res["auction_info_list"][0])
        self.assertEqual(first["grade"], 5)
        self.assertIn("is_highest_bider", first)
        prod_id = first["product_id"]

        # Detail & Watch List
        det = unpackb(self._call("CMD_GET_MYCLUB_AUCTION_SCOUT_DETAIL", {"product_id": prod_id})["auction_scout_detail"])
        self.assertIn("is_highest_bidder", det)
        self._call("CMD_ADD_MYCLUB_AUCTION_WATCH_LIST", {"product_id": prod_id})
        wl = self._call("CMD_GET_MYCLUB_AUCTION_WATCH_LIST")
        self.assertEqual(wl["total_auction_info_list_num"], 1)

        # Bid by User 1
        bid_amt = det["price_start"] + 1000
        gp_before = self.db.ensure_myclub_profile(self.pid)["gp"]
        t1 = self._call("CMD_TENDER_MYCLUB_AUCTION_SCOUT", {"product_id": prod_id, "tender_gp": bid_amt, "is_finalround": "NO"})
        self.assertEqual(t1["gp"], gp_before - bid_amt)
        det1 = unpackb(t1["auction_scout_detail"])
        self.assertEqual(det1["is_highest_bidder"], "YES")
        self.assertEqual(det1["auction_state"], "AUCTION_USER_STATE_HIGHEST_BIDER")

        # Outbid by User 2 -> User 1 gets automatic GP refund!
        acct2 = self.db.get_or_create_account("p3_rival")
        _ok2, p2 = self.db.create_player(acct2, "RivalUser")
        assert not isinstance(p2, str)
        self.db.ensure_myclub_profile(p2.pid, "RivalUser")
        self.db.apply_myclub_currency_delta(p2.pid, delta_gp=50000, reason="rival_fund")
        ok2, _ = self.db.tender_myclub_auction(p2.pid, prod_id, bid_amt + 2000)
        self.assertTrue(ok2)
        self.assertEqual(self.db.ensure_myclub_profile(self.pid)["gp"], gp_before)

        # Final round reservation + cancel refunds GP cleanly
        r_res = self._call("CMD_TENDER_MYCLUB_AUCTION_SCOUT_FINALROUND_RESERVATION", {"product_id": prod_id, "tender_gp": 3000})
        self.assertEqual(r_res["gp"], gp_before - 3000)
        c_res = self._call("CMD_TENDER_MYCLUB_AUCTION_SCOUT_FINALROUND_RESERVATION_CANCEL", {"product_id": prod_id})
        self.assertEqual(c_res["gain_gp"], 3000)
        self.assertEqual(c_res["gp"], gp_before)

        # Wish List + Price Ranking + Tender Users + Reports
        self._call("CMD_ADD_MYCLUB_AUCTION_WISH_LIST", {"agent": packb({"skill": "LEAGUE_SPA", "grade": 5, "team_id": 0, "nation_id": 0})})
        wish = self._call("CMD_GET_MYCLUB_AUCTION_WISH_LIST", {"start_index": 0})
        self.assertEqual(wish["total_wish_info_list_num"], 1)
        self.assertGreater(self._call("CMD_GET_MYCLUB_AUCTION_PRICE_RANKING", {"ranking_kind": "ALL"})["auction_price_ranking_num"], 0)
        self.assertGreaterEqual(self._call("CMD_GET_MYCLUB_AUCTION_SCOUT_TENDER_USERINFOLIST", {"product_id": prod_id})["auction_tender_userlist_num"], 2)
        self.assertGreaterEqual(self._call("CMD_GET_MYCLUB_AUCTION_REPORT_LIST")["total_auction_report_list_num"], 1)

        # Force auction expiry -> settle awards Scout to User 2 (highest bidder)!
        scouts_before = self.db.count_myclub_owned_scouts(p2.pid)
        with self.db._conn:
            self.db._conn.execute("UPDATE myclub_auctions SET finalround_end_time = ? WHERE product_id = ?", (int(time.time()) - 10, prod_id))
        self.db._settle_and_refill_auctions()
        self.assertEqual(self.db.count_myclub_owned_scouts(p2.pid), scouts_before + 1)

        # Persistence across DB reopen
        self.db.close()
        self.db = Database(self.db_path)
        self.assertEqual(self.db.count_myclub_owned_scouts(p2.pid), scouts_before + 1)

    def test_legends_excluded_from_scouts_and_regular_agents(self) -> None:
        import pes18_server.myclub_store.recruit_catalog as rc
        from pes18_server.myclub_store.recruit_pool import (
            RECRUIT_PLAYERS,
            RecruitPlayer,
            filter_players_for_agent,
            filter_players_for_scouts,
        )

        orig = rc._ACTIVE_PLAYERS
        try:
            legend_maradona = RecruitPlayer(2453, 4, "FW", "POSITION_ST", "LEAGUE_LEGENDS", "NATION_AME", 5194, 144, 97, "D. MARADONA", True)
            legend_beckham = RecruitPlayer(815, 4, "MF", "POSITION_RMF", "LEAGUE_LEGENDS", "NATION_EURO", 2703, 204, 88, "D. BECKHAM", True)
            rc._ACTIVE_PLAYERS = RECRUIT_PLAYERS + (legend_maradona, legend_beckham)

            # 1. Scouts (even 5★ NATION_AME / NATION_EURO / POSITION_ST / NO_LEAGUE) must NEVER include Legends
            for sk in ("NATION_AME", "NATION_EURO", "POSITION_ST", "NO_LEAGUE"):
                ids = {p.gameplayer_id for p in filter_players_for_scouts([{"skill": sk, "grade": 5, "team_id": 0, "nation_id": 0}])}
                self.assertNotIn(2453, ids)
                self.assertNotIn(815, ids)

            # 2. Top Agents & Regular Special Agents exclude Legends by default
            reg_ids = {p.gameplayer_id for p in filter_players_for_agent({"min_rarity": 2, "max_rarity": 4})}
            self.assertNotIn(2453, reg_ids)
            self.assertNotIn(815, reg_ids)

            # 3. Dedicated Legends Special Agent (LEAGUE_LEGENDS) or explicit player_ids includes ONLY Legends
            leg_ids = {p.gameplayer_id for p in filter_players_for_agent({"league_filter": ("LEAGUE_LEGENDS",), "min_rarity": 0, "max_rarity": 4})}
            self.assertEqual(leg_ids, {2453, 815})
        finally:
            rc._ACTIVE_PLAYERS = orig


if __name__ == "__main__":
    unittest.main()
