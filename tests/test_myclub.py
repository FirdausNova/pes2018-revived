"""Tests for PES 2018 myClub Phase 1 store, atomic economy, inbox, and entry handlers."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from pes18_server.config import RESULT_OK, ServerConfig
from pes18_server.database import Database
from pes18_server.handlers import ClientSession, CommandDispatcher
from pes18_server.msgpack_codec import unpackb
from pes18_server.myclub_store import (
    DEFAULT_COACH_ADAPTABILITY_RATE,
    DEFAULT_MYCLUB_COINS,
    DEFAULT_MYCLUB_GP,
    DEFAULT_PLAYER_CONTRACT_TERM,
    MYCLUB_SCHEMA_VERSION,
    PLAYER_LEVEL_MAX,
    PRESENT_RESULT_SUCCESS_ADDED,
    deterministic_starter_selection,
)


class MyClubStoreAndEconomyTests(unittest.TestCase):
    def _make_env(self, tmp: str) -> tuple[Database, CommandDispatcher, ClientSession, int]:
        cfg = ServerConfig(
            public_host="127.0.0.1",
            http_port=8080,
            db_path=str(Path(tmp) / "myclub_test.db"),
            dlc_dir=str(Path(tmp) / "dlc"),
        )
        db = Database(cfg.db_path)
        dispatcher = CommandDispatcher(cfg, db)
        acc_id = db.get_or_create_account("myclub_tester")
        _ok, p = db.create_player(acc_id, "MyClubTester")
        assert not isinstance(p, str)
        sess = ClientSession(peer="127.0.0.1:41000", account_id=acc_id, current_pid=p.pid)
        return db, dispatcher, sess, p.pid

    def test_schema_version_and_deterministic_starter_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "mc.db"
            db = Database(db_path)
            try:
                self.assertEqual(db.get_myclub_schema_version(), MYCLUB_SCHEMA_VERSION)
                # Idempotent re-init does not fail or alter schema version
                db._init_myclub_schema()
                self.assertEqual(db.get_myclub_schema_version(), MYCLUB_SCHEMA_VERSION)

                acc_id = db.get_or_create_account("seed_user")
                _ok, p = db.create_player(acc_id, "SeedFC")
                assert not isinstance(p, str)
                expected_coach, expected_ids = deterministic_starter_selection(p.pid)
                self.assertEqual(len(expected_ids), 22)
                self.assertEqual(len(set(expected_ids)), 22)

                prof = db.ensure_myclub_profile(p.pid, p.name)
                self.assertEqual(prof["gp"], DEFAULT_MYCLUB_GP)
                self.assertEqual(prof["pes_point"], DEFAULT_MYCLUB_COINS)
                self.assertEqual(prof["progress_status"], "PROGRESS_CONTINUE_MYCLUB")
                players = db.list_myclub_players(p.pid)
                coaches = db.list_myclub_coaches(p.pid)
                self.assertEqual([r["gameplayer_id"] for r in players], expected_ids)
                self.assertEqual(coaches[0]["coach_id"], expected_coach)
            finally:
                db.close()

            # Reopen SQLite DB (simulating server restart) and verify state persists identically
            db2 = Database(db_path)
            try:
                players2 = db2.list_myclub_players(p.pid)
                self.assertEqual([r["gameplayer_id"] for r in players2], expected_ids)
                self.assertEqual(db2.ensure_myclub_profile(p.pid)["gp"], DEFAULT_MYCLUB_GP)
            finally:
                db2.close()

    def test_atomic_economy_delta_rollback_and_inbox_claim(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db, _disp, _sess, pid = self._make_env(tmp)
            try:
                db.ensure_myclub_profile(pid, "MyClubTester")
                # Reject insufficient funds with zero partial update
                ok, err = db.apply_myclub_currency_delta(pid, delta_gp=500, delta_coins=-9999, reason="bad_buy")
                self.assertFalse(ok)
                self.assertIn("Coins", str(err))
                self.assertEqual(db.ensure_myclub_profile(pid)["gp"], DEFAULT_MYCLUB_GP)
                self.assertEqual(db.ensure_myclub_profile(pid)["pes_point"], DEFAULT_MYCLUB_COINS)

                # Valid atomic update syncs myclub_profiles + players + ledger
                ok2, res2 = db.apply_myclub_currency_delta(pid, delta_gp=-2500, delta_coins=100, reason="buy")
                self.assertTrue(ok2)
                self.assertEqual(res2, {"gp": 7500, "pes_point": 350})
                self.assertEqual(db.get_player_by_pid(pid).gp, 7500)
                self.assertEqual(db.get_player_by_pid(pid).pes_point, 350)

                # Simulate mid-transaction failure -> full rollback leaves balances unchanged
                try:
                    with db._conn:
                        db._conn.execute("UPDATE myclub_profiles SET gp = gp - 5000 WHERE pid = ?", (pid,))
                        raise sqlite3.OperationalError("simulated crash")
                except sqlite3.OperationalError:
                    pass
                self.assertEqual(db.ensure_myclub_profile(pid)["gp"], 7500)

                # Inbox welcome gift claim is atomic and cannot double-claim
                inbox = db.list_myclub_inbox(pid, unclaimed_only=True)
                self.assertEqual(len(inbox), 1)
                ok_c, _ = db.claim_myclub_inbox_item(pid, inbox[0]["present_id"])
                self.assertTrue(ok_c)
                self.assertEqual(db.ensure_myclub_profile(pid)["gp"], 17500)
                self.assertEqual(db.get_player_by_pid(pid).gp, 17500)
                ok_dup, _ = db.claim_myclub_inbox_item(pid, inbox[0]["present_id"])
                self.assertFalse(ok_dup)
                self.assertEqual(db.ensure_myclub_profile(pid)["gp"], 17500)
            finally:
                db.close()

    def test_group_a_env_watch_catalog_and_vscom_schemas(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db, disp, sess, pid = self._make_env(tmp)
            try:
                env = disp.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_SERVER_ENV", "rqid": 1, "pid": pid})
                self.assertEqual(env["result"], RESULT_OK)
                self.assertEqual(env["player_level_max"], PLAYER_LEVEL_MAX)
                self.assertEqual(len(env["player_level_need_exp"]), PLAYER_LEVEL_MAX)
                self.assertEqual(env["license_out_player_list"], [])
                self.assertEqual(env["license_out_coach_list"], [])

                ref = disp.dispatch(sess, {"msgid": "CMD_REQWATCH_MYCLUB_AUCTION_REFUNDED_GP", "rqid": 2, "pid": pid})
                self.assertEqual(ref["refunded_gp_list"], [])

                sc = disp.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_SPECIAL_COACH_DATA_LIST", "rqid": 3, "pid": pid})
                self.assertEqual(len(sc["special_coach_list"]), 4)
                self.assertEqual(unpackb(sc["special_coach_list"][0])["coach_name"], "SABATINI")

                proc = disp.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_PROCURABLE_GAMEPLAYERLIST", "rqid": 4, "pid": pid})
                self.assertEqual(len(proc["gameplayer_list"]), proc["gameplayer_list_num"])
                self.assertGreater(proc["gameplayer_list_num"], 0)

                mkt = disp.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_MARKET_SCOUTLIST", "rqid": 5, "pid": pid})
                self.assertEqual(len(mkt["agent_list"]), mkt["agent_list_num"])
                self.assertGreater(mkt["agent_list_num"], 0)

                vs = disp.dispatch(
                    sess,
                    {"msgid": "CMD_SET_MYCLUB_VSCOM_GAMERESULT", "rqid": 6, "pid": pid, "gameend_reason": "NORMAL_END"},
                )
                pdata = unpackb(vs["player_data"])
                self.assertEqual(pdata["pid"], pid)
                self.assertEqual(unpackb(pdata["pes_pname"])["name"], "MyClubTester")
                self.assertEqual(vs["gameend_reason"], "NORMAL_END")
            finally:
                db.close()

    def test_group_b_myclub_user_info_schema_and_balances(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db, disp, sess, pid = self._make_env(tmp)
            try:
                resp = disp.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_USER_INFO", "rqid": 7, "pid": pid})
                self.assertEqual(resp["result"], RESULT_OK)
                self.assertEqual(resp["gp"], DEFAULT_MYCLUB_GP)
                self.assertEqual(resp["pes_point"], DEFAULT_MYCLUB_COINS)
                self.assertEqual(resp["progress_status"], "PROGRESS_CONTINUE_MYCLUB")
                self.assertEqual(resp["base_team_id"], 108)
                self.assertEqual(resp["total_get_player_num"], 22)
                ht = unpackb(resp["home_town"])
                self.assertEqual(ht, {"nation_id": 0, "label": "", "name": ""})
            finally:
                db.close()

    def test_group_c_players_coaches_and_squadlist_schemas(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db, disp, sess, pid = self._make_env(tmp)
            try:
                gp_resp = disp.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_GAMEPLAYERLIST", "rqid": 8, "pid": pid})
                self.assertEqual(gp_resp["result"], RESULT_OK)
                self.assertEqual(gp_resp["gameplayer_list_num"], 22)
                self.assertEqual(gp_resp["gameplayer_list_max"], 50)
                first_p = unpackb(gp_resp["gameplayer_list"][0])
                self.assertEqual(len(first_p["player_level_need_exp"]), PLAYER_LEVEL_MAX)
                self.assertEqual(unpackb(first_p["level_info"])["level"], 1)
                self.assertEqual(first_p["contract_term"], DEFAULT_PLAYER_CONTRACT_TERM)
                self.assertEqual(first_p["is_rental"], "NO")

                c_resp = disp.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_COACHLIST", "rqid": 9, "pid": pid})
                self.assertEqual(c_resp["coach_list_num"], 1)
                first_c = unpackb(c_resp["coach_list"][0])
                self.assertGreater(first_c["coach_id"], 0)
                self.assertEqual(first_c["contract_term"], 25)
                self.assertEqual(first_c["adaptability_rate"], DEFAULT_COACH_ADAPTABILITY_RATE)

                sq_resp = disp.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_SQUADLIST", "rqid": 10, "pid": pid})
                self.assertEqual(sq_resp["squad_list_num"], 1)
                first_sq = unpackb(sq_resp["squad_list"][0])
                self.assertEqual(first_sq["squad_id"], sq_resp["main_squad_id"])
                self.assertEqual(first_sq["member_num"], 18)
                self.assertEqual(len(first_sq["member_list"]), 18)
                self.assertEqual(first_sq["coach_id_list"], [first_c["coach_id"], 0, 0])
                self.assertEqual(first_sq["coach_unique_id_list"], [first_c["coach_unique_id"], 0, 0])
                m0 = unpackb(first_sq["member_list"][0])
                self.assertEqual(m0["gameplayer_id"], first_p["gameplayer_id"])
                self.assertEqual(m0["uniform_number"], 1)
            finally:
                db.close()

    def test_wave2_myclub_mainmenu_divisions_and_bonuses_schemas(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db, disp, sess, pid = self._make_env(tmp)
            try:
                prof = db.ensure_myclub_profile(pid, "MyClubTester")
                sq_id = int(prof["main_squad_id"])

                gp = disp.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_SQUAD_GAMEPLAN", "rqid": 11, "pid": pid, "squad_id": sq_id})
                self.assertEqual(gp["gameplan_data_size"], 0)
                self.assertEqual(gp["gameplan_data"], "")

                self.assertEqual(
                    disp.dispatch(sess, {"msgid": "CMD_SET_MYCLUB_MAIN_SQUAD", "rqid": 12, "pid": pid, "squad_id": sq_id})["result"],
                    RESULT_OK,
                )
                self.assertEqual(
                    disp.dispatch(sess, {"msgid": "CMD_SET_MYCLUB_CLOUD_SQUAD", "rqid": 13, "pid": pid, "cloud_squad_id": sq_id})["result"],
                    RESULT_OK,
                )

                div = disp.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_DIVISION_INFO", "rqid": 14, "pid": pid})
                self.assertEqual(len(div["division_info"]), 2)
                d0 = unpackb(div["division_info"][0])
                self.assertEqual(d0["division"], "D12")
                self.assertEqual(d0["other_match_num"], 10)

                fin = disp.dispatch(sess, {"msgid": "CMD_FINISH_MYCLUB_SEASON", "rqid": 15, "pid": pid})
                self.assertEqual(fin["player_extend_ticket_num"], 0)

                menu = disp.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_MAINMENU_INFO", "rqid": 16, "pid": pid})
                self.assertEqual(menu["present_num"], 1)
                self.assertEqual(menu["resume_match"], "NO")
                self.assertEqual(unpackb(menu["achievement_info"])["achievement_notice_kind"], "NONE")

                bonus = disp.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_LOGIN_BONUS", "rqid": 17, "pid": pid})
                self.assertEqual(bonus["is_bonus"], "YES")
                self.assertEqual(bonus["login_bonus_list_num"], 7)
                bonus2 = disp.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_LOGIN_BONUS", "rqid": 171, "pid": pid})
                self.assertEqual(bonus2["is_bonus"], "NO")

                cloud = disp.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_CLOUDMATCH_BONUS", "rqid": 18, "pid": pid})
                self.assertEqual(cloud["match_num"], 0)
                self.assertEqual(unpackb(cloud["cloud_bonus"])["present_type"], "NONE")

                self.assertEqual(disp.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_ITEMLIST", "rqid": 19, "pid": pid})["item_list_num"], 5)
                self.assertGreaterEqual(disp.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_AGENTLIST", "rqid": 20, "pid": pid})["agent_list_num"], 6)
                self.assertGreaterEqual(disp.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_MARKET_AGENTLIST", "rqid": 21, "pid": pid})["market_agent_list_num"], 7)
                feed = disp.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_EVENT_FEED", "rqid": 22, "pid": pid})
                self.assertGreaterEqual(len(feed["news_info"]), 2)
                self.assertEqual(feed["news_user"], [])
            finally:
                db.close()

    def test_inbox_presentlist_claim_and_squad_save_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db, disp, sess, pid = self._make_env(tmp)
            try:
                prof = db.ensure_myclub_profile(pid, "MyClubTester")
                sq_id = int(prof["main_squad_id"])

                plist = disp.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_PRESENTLIST", "rqid": 23, "pid": pid})
                self.assertEqual(plist["present_list_num"], 1)
                p0 = unpackb(plist["present_list"][0])
                self.assertEqual(p0["present_type"], "GP")
                self.assertEqual(p0["count"], 10000)

                recv = disp.dispatch(
                    sess,
                    {"msgid": "CMD_RECV_MYCLUB_PRESENT", "rqid": 24, "pid": pid, "present_id": p0["present_id"], "is_all": "NO"},
                )
                self.assertEqual(recv["receive_result_list_num"], 1)
                r0 = unpackb(recv["receive_result_list"][0])
                self.assertEqual(r0["result"], PRESENT_RESULT_SUCCESS_ADDED)
                self.assertEqual(db.ensure_myclub_profile(pid)["gp"], DEFAULT_MYCLUB_GP + 10000)

                # Auxiliary menu & squad queries return binary-verified empty/valid schemas
                urg = disp.dispatch(sess, {"msgid": "CMD_GET_URGENT_ANNOUNCEMENT", "rqid": 241, "pid": pid})
                self.assertEqual(urg["is_announcement"], "NO")
                self.assertEqual(unpackb(urg["announcement_data"])["read_check"], "NO")
                auc = disp.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_AUCTION_REPORT_LIST", "rqid": 242, "pid": pid})
                self.assertEqual(auc["total_auction_report_list_num"], 0)
                fix = disp.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_PLAYER_NUMBER_FIXATION", "rqid": 243, "pid": pid})
                self.assertEqual(fix["player_number_list_num"], 0)
                csq = disp.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_CLOUD_SQUADID", "rqid": 244, "pid": pid})
                self.assertEqual(csq["squad_id"], sq_id)

                # Inbox is now empty and mainmenu present_num drops to 0
                plist2 = disp.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_PRESENTLIST", "rqid": 25, "pid": pid})
                self.assertEqual(plist2["present_list_num"], 0)
                menu = disp.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_MAINMENU_INFO", "rqid": 26, "pid": pid})
                self.assertEqual(menu["present_num"], 0)

                # Squad save commands persist gameplan and name
                disp.dispatch(
                    sess,
                    {"msgid": "CMD_SET_MYCLUB_SQUAD_GAMEPLAN", "rqid": 27, "pid": pid, "squad_id": sq_id, "gameplan_data": "ABCD"},
                )
                disp.dispatch(
                    sess,
                    {"msgid": "CMD_SET_MYCLUB_SQUAD_NAME", "rqid": 28, "pid": pid, "squad_id": sq_id, "name": "Galacticos"},
                )
                gp_get = disp.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_SQUAD_GAMEPLAN", "rqid": 29, "pid": pid, "squad_id": sq_id})
                self.assertEqual(gp_get["gameplan_data"], "ABCD")
                self.assertEqual(db.list_myclub_squads(pid)[0]["name"], "Galacticos")

                # Verify v1 -> v2 contract_term migration upgrades match count (10) to minutes (900)
                with db._conn:
                    db._conn.execute("UPDATE myclub_players SET contract_term = 10 WHERE pid = ?", (pid,))
                    db._conn.execute("DELETE FROM myclub_schema_version WHERE version >= 2")
                db._init_myclub_schema()
                self.assertEqual(db.get_myclub_schema_version(), MYCLUB_SCHEMA_VERSION)
                self.assertEqual(db.list_myclub_players(pid)[0]["contract_term"], 900)
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
