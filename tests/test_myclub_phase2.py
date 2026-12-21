"""Tests for PES 2018 myClub Phase 2: contracts, releases, squads, items, EXP trainers & boosts."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from pes18_server.config import RESULT_OK, ServerConfig
from pes18_server.database import Database
from pes18_server.handlers import ClientSession, CommandDispatcher
from pes18_server.msgpack_codec import packb, unpackb
from pes18_server.myclub_store import (
    DEFAULT_COACH_ADAPTABILITY_RATE,
    DEFAULT_COACH_CONTRACT_GP,
    DEFAULT_COACH_CONTRACT_TERM,
    DEFAULT_MYCLUB_COINS,
    DEFAULT_MYCLUB_GP,
    DEFAULT_PLAYER_CONTRACT_COINS,
    DEFAULT_PLAYER_CONTRACT_GP,
    DEFAULT_PLAYER_CONTRACT_TERM,
    DEFAULT_PLAYER_SELL_GP,
    EXTEND_SLOT_COINS,
    EXTEND_SLOT_GP,
    MYCLUB_SCHEMA_VERSION,
)


class MyClubPhase2Tests(unittest.TestCase):
    def _make_env(self, tmp: str) -> tuple[Database, CommandDispatcher, ClientSession, int]:
        cfg = ServerConfig(
            public_host="127.0.0.1",
            http_port=8080,
            db_path=str(Path(tmp) / "myclub_p2.db"),
            dlc_dir=str(Path(tmp) / "dlc"),
        )
        db = Database(cfg.db_path)
        disp = CommandDispatcher(cfg, db)
        acc_id = db.get_or_create_account("mc_p2_user")
        _ok, p = db.create_player(acc_id, "Phase2FC")
        assert not isinstance(p, str)
        sess = ClientSession(peer="127.0.0.1:42000", account_id=acc_id, current_pid=p.pid)
        db.ensure_myclub_profile(p.pid, p.name)
        return db, disp, sess, p.pid

    def test_contract_renewals_gp_coins_and_ticket(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db, disp, sess, pid = self._make_env(tmp)
            try:
                players = db.list_myclub_players(pid)
                coaches = db.list_myclub_coaches(pid)
                p0_id, p1_id = int(players[0]["gameplayer_id"]), int(players[1]["gameplayer_id"])
                cuid = int(coaches[0]["coach_unique_id"])

                # Renew 2 players with GP (+900 min each)
                r1 = disp.dispatch(
                    sess,
                    {"msgid": "CMD_EXTEND_MYCLUB_GAMEPLAYER", "rqid": 1, "pid": pid, "gameplayer_id_list": [p0_id, p1_id], "use_pes_point": "NO"},
                )
                self.assertEqual(r1["result"], RESULT_OK)
                self.assertEqual(r1["gp"], DEFAULT_MYCLUB_GP - 2 * DEFAULT_PLAYER_CONTRACT_GP)
                terms = {unpackb(x)["gameplayer_id"]: unpackb(x)["contract_term"] for x in r1["contract_term_list"]}
                self.assertEqual(terms[p0_id], 2 * DEFAULT_PLAYER_CONTRACT_TERM)

                # Renew 1 player with Coins
                r2 = disp.dispatch(
                    sess,
                    {"msgid": "CMD_EXTEND_MYCLUB_GAMEPLAYER", "rqid": 2, "pid": pid, "gameplayer_id_list": [p0_id], "use_pes_point": "YES"},
                )
                self.assertEqual(r2["pes_point"], DEFAULT_MYCLUB_COINS - DEFAULT_PLAYER_CONTRACT_COINS)

                # Renew 1 player with EXTEND_PLAYER Contract Renewal Ticket (1 -> 0)
                r3 = disp.dispatch(
                    sess,
                    {"msgid": "CMD_EXTEND_MYCLUB_ITEM_GAMEPLAYER", "rqid": 3, "pid": pid, "gameplayer_id": p1_id},
                )
                self.assertEqual(r3["extend_ticket"], 0)
                ct = unpackb(r3["contract_term"])
                self.assertEqual(ct["gameplayer_id"], p1_id)
                self.assertEqual(ct["contract_term"], 3 * DEFAULT_PLAYER_CONTRACT_TERM)

                # Renew coach with GP (+25 matches)
                rc = disp.dispatch(
                    sess,
                    {"msgid": "CMD_EXTEND_MYCLUB_COACH", "rqid": 4, "pid": pid, "coach_unique_id": cuid, "use_pes_point": "NO"},
                )
                self.assertEqual(rc["contract_term"], 2 * DEFAULT_COACH_CONTRACT_TERM)
                self.assertEqual(rc["gp"], r1["gp"] - DEFAULT_COACH_CONTRACT_GP)
            finally:
                db.close()

    def test_protection_release_and_uniform_number_fixation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db, disp, sess, pid = self._make_env(tmp)
            try:
                players = db.list_myclub_players(pid)
                p0_id, p1_id = int(players[0]["gameplayer_id"]), int(players[1]["gameplayer_id"])

                # Lock p0 -> protected player cannot be sold
                disp.dispatch(sess, {"msgid": "CMD_SET_MYCLUB_PROTECTED_ENABLE", "rqid": 5, "pid": pid, "gameplayer_id_list": [p0_id]})
                s_blocked = disp.dispatch(sess, {"msgid": "CMD_SELL_MYCLUB_GAMEPLAYER", "rqid": 6, "pid": pid, "gameplayer_id_list": [p0_id]})
                self.assertEqual(s_blocked["gain_gp"], 0)
                self.assertEqual(len(db.list_myclub_players(pid)), 22)

                # Unlock p0 and sell p0 + p1
                disp.dispatch(sess, {"msgid": "CMD_SET_MYCLUB_PROTECTED_DISABLE", "rqid": 7, "pid": pid, "gameplayer_id_list": [p0_id]})
                s_ok = disp.dispatch(sess, {"msgid": "CMD_SELL_MYCLUB_GAMEPLAYER", "rqid": 8, "pid": pid, "gameplayer_id_list": [p0_id, p1_id]})
                self.assertEqual(s_ok["gain_gp"], 2 * DEFAULT_PLAYER_SELL_GP)
                self.assertEqual(s_ok["gp"], DEFAULT_MYCLUB_GP + 2 * DEFAULT_PLAYER_SELL_GP)
                self.assertEqual(len(db.list_myclub_players(pid)), 20)

                # Last remaining coach cannot be sold
                cuid = int(db.list_myclub_coaches(pid)[0]["coach_unique_id"])
                sc = disp.dispatch(sess, {"msgid": "CMD_SELL_MYCLUB_COACH", "rqid": 9, "pid": pid, "coach_unique_id": cuid})
                self.assertEqual(sc["gain_gp"], 0)

                # Custom uniform numbers persist across GET/SET
                p2_id = int(players[2]["gameplayer_id"])
                disp.dispatch(
                    sess,
                    {
                        "msgid": "CMD_SET_MYCLUB_PLAYER_NUMBER_FIXATION",
                        "rqid": 10,
                        "pid": pid,
                        "player_number_list": [packb({"player_id": p2_id, "number": 10})],
                        "player_number_list_num": 1,
                    },
                )
                got_nums = disp.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_PLAYER_NUMBER_FIXATION", "rqid": 11, "pid": pid})
                self.assertEqual(got_nums["player_number_list_num"], 1)
                self.assertEqual(unpackb(got_nums["player_number_list"][0]), {"player_id": p2_id, "number": 10})
            finally:
                db.close()

    def test_squad_crud_slots_and_team_settings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db, disp, sess, pid = self._make_env(tmp)
            try:
                cuid = int(db.list_myclub_coaches(pid)[0]["coach_unique_id"])
                sq1 = int(db.list_myclub_squads(pid)[0]["squad_id"])

                # Create, Copy, Set Coach, Delete squad
                sq2 = disp.dispatch(sess, {"msgid": "CMD_CREATE_MYCLUB_SQUAD", "rqid": 12, "pid": pid, "coach_unique_id": cuid, "name": "B Team"})["squad_id"]
                sq3 = disp.dispatch(sess, {"msgid": "CMD_COPY_MYCLUB_SQUAD", "rqid": 13, "pid": pid, "copy_squad_id": sq1, "name": "Backup"})["squad_id"]
                self.assertEqual(len(db.list_myclub_squads(pid)), 3)
                disp.dispatch(sess, {"msgid": "CMD_SET_MYCLUB_SQUAD_COACH", "rqid": 14, "pid": pid, "squad_id": sq2, "coach_unique_id": cuid, "tacticsPlanKind": 1, "gameplan_data": "GP1"})
                disp.dispatch(sess, {"msgid": "CMD_DELETE_MYCLUB_SQUAD", "rqid": 15, "pid": pid, "squad_id": sq3})
                self.assertEqual(len(db.list_myclub_squads(pid)), 2)

                # Expand player slots (GP) & scout slots (Coins)
                ep = disp.dispatch(sess, {"msgid": "CMD_EXTEND_MYCLUB_TEAM_PLAYERMAX", "rqid": 16, "pid": pid, "use_pes_point": "NO"})
                self.assertEqual(ep["gameplayer_list_max"], 55)
                self.assertEqual(ep["gp"], DEFAULT_MYCLUB_GP - EXTEND_SLOT_GP)
                es = disp.dispatch(sess, {"msgid": "CMD_EXTEND_MYCLUB_TEAM_SCOUTMAX", "rqid": 17, "pid": pid, "use_pes_point": "YES"})
                self.assertEqual(es["scout_max"], 55)
                self.assertEqual(es["pes_point"], DEFAULT_MYCLUB_COINS - EXTEND_SLOT_COINS)

                # Update team name, base team & hometown -> reflected in CMD_GET_MYCLUB_USER_INFO
                disp.dispatch(sess, {"msgid": "CMD_SET_MYCLUB_TEAM_NAME", "rqid": 18, "pid": pid, "team_name": "Garuda FC", "team_name_short": "GRD", "team_name_commentary_id": 42})
                disp.dispatch(sess, {"msgid": "CMD_SET_MYCLUB_TEAM_BASE", "rqid": 19, "pid": pid, "base_team_id": 109})
                disp.dispatch(sess, {"msgid": "CMD_SET_MYCLUB_HOMETOWN", "rqid": 20, "pid": pid, "home_town": packb({"nation_id": 62, "label": "IDN", "name": "Jakarta"})})
                info = disp.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_USER_INFO", "rqid": 21, "pid": pid})
                self.assertEqual(info["team_name"], "Garuda FC")
                self.assertEqual(info["team_name_short"], "GRD")
                self.assertEqual(info["base_team_id"], 109)
                self.assertEqual(info["team_name_commentary_id"], 42)
                self.assertEqual(unpackb(info["home_town"])["name"], "Jakarta")

                # Sub-menu read-only queries & main squad snapshot
                ms = disp.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_MAIN_SQUAD", "rqid": 21, "pid": pid})
                self.assertEqual(unpackb(ms["squad"])["squad_id"], sq1)
                self.assertEqual(ms["gameplayer_list_num"], 18)
                self.assertEqual(ms["coach_list_num"], 1)
                self.assertGreater(disp.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_RENTAL_GAMEPLAYERLIST", "rqid": 22, "pid": pid})["rental_gameplayer_list_num"], 0)
                self.assertEqual(disp.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_IS_FIRST_MEMBERLIST", "rqid": 23, "pid": pid})["is_first"], "NO")
                self.assertEqual(disp.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_GAMEPLAYER_EXPERIENCE", "rqid": 24, "pid": pid})["exp_list_num"], 0)
            finally:
                db.close()

    def test_exp_trainers_recovery_and_coach_boost_items(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db, disp, sess, pid = self._make_env(tmp)
            try:
                self.assertEqual(db.get_myclub_schema_version(), MYCLUB_SCHEMA_VERSION)
                players = db.list_myclub_players(pid)
                src_id, dst_id = int(players[0]["gameplayer_id"]), int(players[1]["gameplayer_id"])
                cuid = int(db.list_myclub_coaches(pid)[0]["coach_unique_id"])

                # Convert src player -> EXP trainer with full PES2018.exe base_player_info types
                # (play_style is a string enum like PLAY_STYLE_NONE, verified in sub_1418E7900 & sub_140DF1300)
                cr = disp.dispatch(
                    sess,
                    {
                        "msgid": "CMD_CREATE_MYCLUB_STAFF",
                        "rqid": 25,
                        "pid": pid,
                        "player_info_list": [
                            packb(
                                {
                                    "gameplayer_id": src_id,
                                    "gameplayer_level": 1,
                                    "registared_position": "CF",
                                    "position": ["POSITION_A", "POSITION_B"],
                                    "stronger_foot": "STRONGER_FOOT_RIGHT",
                                    "overall": 70,
                                    "ability": [70, 68, 65, 60, 72, 66],
                                    "play_style": "PLAY_STYLE_NONE",
                                    "nation_id": 62,
                                    "club_team_id": 108,
                                }
                            )
                        ],
                        "is_use_cloud_match": "NO",
                    },
                )
                self.assertEqual(len(cr["staff_info_list"]), 1)
                staff_obj = unpackb(cr["staff_info_list"][0])
                staff_id = staff_obj["id"]
                bpi = unpackb(staff_obj["base_player_info"])
                self.assertEqual(bpi["play_style"], "PLAY_STYLE_NONE")
                self.assertEqual(bpi["ability"], [70, 68, 65, 60, 72, 66])
                got_staff = disp.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_STAFF_LIST", "rqid": 26, "pid": pid})
                self.assertEqual(got_staff["staff_list_num"], 1)
                self.assertEqual(unpackb(unpackb(got_staff["staff_list"][0])["base_player_info"])["play_style"], "PLAY_STYLE_NONE")

                tr = disp.dispatch(
                    sess,
                    {"msgid": "CMD_USE_MYCLUB_STAFF", "rqid": 27, "pid": pid, "player_info": packb({"gameplayer_id": dst_id}), "staff_info_list": [packb({"id": staff_id})]},
                )
                self.assertGreater(tr["exp_added"], 0)
                post_info = unpackb(tr["exp_info_post"])
                self.assertGreater(post_info["level"], 1)
                self.assertLess(post_info["exp_current_level"], post_info["exp_total"])
                self.assertEqual(disp.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_STAFF_LIST", "rqid": 28, "pid": pid})["staff_list_num"], 0)

                # Stamina recovery (item), Tactical Training, Adaptability & Management Boosts
                rec = disp.dispatch(sess, {"msgid": "CMD_USE_MYCLUB_ITEM_RECOVERY", "rqid": 29, "pid": pid, "gameplayer_id_list": [dst_id], "is_all": "YES", "use_pes_point": "NO"})
                self.assertEqual(rec["pes_point"], DEFAULT_MYCLUB_COINS)
                tt = disp.dispatch(sess, {"msgid": "CMD_USE_MYCLUB_TACTICAL_TRAINING", "rqid": 30, "pid": pid, "coach_unique_id": cuid, "use_count": 1})
                self.assertEqual(len(tt["gameplayer_list"]), 21)
                ad = disp.dispatch(sess, {"msgid": "CMD_USE_MYCLUB_ADAPTABILITY_RATE_ITEM", "rqid": 31, "pid": pid, "coach_unique_id": cuid, "use_count": 1})
                self.assertGreater(unpackb(ad["coach"])["adaptability_rate"], DEFAULT_COACH_ADAPTABILITY_RATE)
                mg = disp.dispatch(sess, {"msgid": "CMD_USE_MYCLUB_MANAGEMENT_ITEM", "rqid": 32, "pid": pid, "coach_unique_id": cuid, "use_count": 1})
                self.assertEqual(unpackb(mg["coach"])["management"], 430)
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
