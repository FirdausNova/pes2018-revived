"""Unit tests for PES 2018 myClub Phase 4a: VS COM opponent, result, game bonus & squad bonus."""

from __future__ import annotations

import base64
import os
import tempfile
import unittest

from pes18_server.config import RESULT_OK, ServerConfig
from pes18_server.database import Database
from pes18_server.handlers import ClientSession, CommandDispatcher
from pes18_server.msgpack_codec import packb, unpackb
from pes18_server.myclub_store import MYCLUB_SCHEMA_VERSION
from pes18_server.myclub_store.vscom import CPU_LEVEL_ORDER


class MyClubVscomPhase4aTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self._tmp.close()
        self.db_path = self._tmp.name
        self.db = Database(self.db_path)
        self.cfg = ServerConfig(db_path=self.db_path)
        self.disp = CommandDispatcher(self.cfg, self.db)
        self.sess = ClientSession(peer="127.0.0.1:50040")
        acct = self.db.get_or_create_account("p4a_user")
        _ok, p = self.db.create_player(acct, "VscomUser")
        assert not isinstance(p, str)
        self.pid = p.pid
        self.sess.current_pid = self.pid
        self.db.ensure_myclub_profile(self.pid, "VscomUser")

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

    def test_vscom_match_info_opponent_result_ladder_and_bonus(self) -> None:
        self.assertEqual(MYCLUB_SCHEMA_VERSION, 15)
        self.assertEqual(self.db.get_myclub_schema_version(), 15)

        # 1. Initial VS COM match info
        info0 = unpackb(self._call("CMD_GET_MYCLUB_COM_MATCH_INFO")["match_stats"])
        self.assertEqual(info0["match_num"], 0)
        self.assertEqual(info0["win_num"], 0)
        self.assertEqual(info0["division"], "D12")

        # 2. Request COM opponent -> pid == 0xFFFFFFFF (native Team.bin COM club loader), COM side AWAY
        opp = self._call("CMD_GET_MYCLUB_VSCOM_OPPONENT", {"is_coach_mode": "NO", "is_team_power_lv": "NO"})
        self.assertEqual(opp["pid"], 0xFFFFFFFF)
        self.assertEqual(opp["side"], "AWAY")
        self.assertIn(opp["cpu_level"], CPU_LEVEL_ORDER)
        self.assertEqual(opp["cpu_level"], "NORMAL")
        self.assertGreater(opp["base_team_id"], 0)
        td = unpackb(opp["team_data"])
        self.assertEqual(td["member_num"], 18)
        self.assertEqual(len(td["member_list"]), 18)
        self.assertEqual(len(opp["concept_data"]), 18)

        # 3. Interrupt / empty login check must NOT record a match or grant GP
        gp_before = self.db.ensure_myclub_profile(self.pid)["gp"]
        scouts_before = self.db.count_myclub_owned_scouts(self.pid)
        self._call("CMD_SET_MYCLUB_VSCOM_GAMERESULT", {"gameend_reason": "NORMAL_END", "is_interrupt": "YES"})
        self.assertEqual(self.db.ensure_myclub_profile(self.pid)["gp"], gp_before)

        # 4. Record Win #1 (3-1) using real PES2018.exe wire format:
        #    team=[user_team_id, opp_team_id], score=[packb(5 halves), packb(5 halves)], past_game_played_pid=pid
        user_tid = int(self.db.ensure_myclub_profile(self.pid)["base_team_id"])
        s_home = packb({"score_1st": 2, "score_2nd": 1, "score_ex1st": 0, "score_ex2nd": 0, "score_pk": 0})
        s_away = packb({"score_1st": 0, "score_2nd": 1, "score_ex1st": 0, "score_ex2nd": 0, "score_pk": 0})
        res1 = self._call(
            "CMD_SET_MYCLUB_VSCOM_GAMERESULT",
            {
                "cpu_level": "NORMAL",
                "gameend_reason": "NORMAL_END",
                "winner_side": "WINNER_HOME",
                "team": [user_tid, int(opp["base_team_id"])],
                "score": [s_home, s_away],
                "past_game_played_pid": self.pid,
                "gameplayer_played_info_list": [packb({"gameplayer_id": 1001, "play_time": 90, "position": "CF"})],
                "is_interrupt": "NO",
            },
        )
        self.assertEqual(unpackb(res1["player_data"])["contWin_num"], 1)
        bonus1 = self._call("CMD_GET_MYCLUB_GAME_BONUS")
        self.assertEqual(bonus1["game_res"], "WIN")
        self.assertEqual(bonus1["is_first_win"], "YES")
        self.assertEqual(bonus1["old_cpu_level"], "NORMAL")
        self.assertEqual(bonus1["new_cpu_level"], "NORMAL")
        self.assertGreater(bonus1["gain_gp"], 2000)
        self.assertEqual(bonus1["gp"], gp_before + bonus1["gain_gp"])
        self.assertEqual(bonus1["gp_bonus_list_num"], 2)
        scout_ag = unpackb(bonus1["agent"])
        self.assertEqual(scout_ag["type"], "SCOUT")
        self.assertEqual(self.db.count_myclub_owned_scouts(self.pid), scouts_before + 1)

        # Calling CMD_GET_MYCLUB_GAME_BONUS twice must NOT double-credit GP
        bonus1_retry = self._call("CMD_GET_MYCLUB_GAME_BONUS")
        self.assertEqual(bonus1_retry["gp"], bonus1["gp"])

        # 5. Record Win #2 (0-2 with user as AWAY side) -> auto-detects user_is_away from team IDs,
        #    promotes CPU level NORMAL -> HARD & no second daily first-win bonus
        self._call(
            "CMD_SET_MYCLUB_VSCOM_GAMERESULT",
            {
                "cpu_level": "NORMAL",
                "gameend_reason": "NORMAL_END",
                "winner_side": "WINNER_AWAY",
                "team": [int(opp["base_team_id"]), user_tid],
                "score": [
                    packb({"score_1st": 0, "score_2nd": 0, "score_ex1st": 0, "score_ex2nd": 0, "score_pk": 0}),
                    packb({"score_1st": 1, "score_2nd": 1, "score_ex1st": 0, "score_ex2nd": 0, "score_pk": 0}),
                ],
                "past_game_played_pid": self.pid,
                "gameplayer_played_info_list": [packb({"gameplayer_id": 1001, "play_time": 90, "position": "CF"})],
                "is_interrupt": "NO",
            },
        )
        bonus2 = self._call("CMD_GET_MYCLUB_GAME_BONUS")
        self.assertEqual(bonus2["is_first_win"], "NO")
        self.assertEqual(bonus2["old_cpu_level"], "NORMAL")
        self.assertEqual(bonus2["new_cpu_level"], "HARD")
        self.assertEqual(bonus2["match_num"], 2)

        # 6. Verify match stats & persistence across DB reopen
        info2 = unpackb(self._call("CMD_GET_MYCLUB_COM_MATCH_INFO")["match_stats"])
        self.assertEqual(info2["match_num"], 2)
        self.assertEqual(info2["win_num"], 2)
        self.assertEqual(info2["contWin_num"], 2)
        self.assertEqual(info2["goal"], 5)
        self.assertEqual(info2["lostGoal"], 1)

        # 7. Squad bonus target player list
        sb = self._call("CMD_GET_MYCLUB_SQUAD_BONUS_TARGET_PLAYERLIST", {"compe_id": 1001})
        self.assertGreater(sb["gameplayer_id_list_num"], 0)
        self.assertEqual(len(sb["gameplayer_id_list"]), sb["gameplayer_id_list_num"])
        self.assertEqual(sb["need_player_num"], 1)

        # 8. Reopen DB -> VS COM state & promoted HARD level persist
        self.db.close()
        self.db = Database(self.db_path)
        st = self.db.ensure_myclub_vscom_state(self.pid)
        self.assertEqual(st["cpu_level"], "HARD")
        self.assertEqual(st["match_num"], 2)
        self.assertEqual(st["goal"], 5)

    def test_squad_gameplan_raw_byte_size_528_not_base64_704(self) -> None:
        """PES2018.exe sub_140DE7C60 requires raw 528 bytes, NOT 704-char Base64 length."""
        raw_gp = bytes(range(256)) * 2 + bytes(16)
        self.assertEqual(len(raw_gp), 528)
        b64_gp = base64.b64encode(raw_gp).decode("ascii")
        self.assertEqual(len(b64_gp), 704)

        squads0 = self._call("CMD_GET_MYCLUB_SQUADLIST")["squad_list"]
        sq0 = unpackb(squads0[0])
        sq_id = int(sq0["squad_id"])
        self._call(
            "CMD_SET_MYCLUB_SQUAD_GAMEPLAN",
            {
                "squad_id": sq_id,
                "gameplan_data": b64_gp,
                "gameplan_data_size": 528,
            },
        )
        sq1 = unpackb(self._call("CMD_GET_MYCLUB_SQUADLIST")["squad_list"][0])
        self.assertEqual(sq1["gameplan_data_size"], 528)
        self.assertEqual(sq1["gameplan_data"], b64_gp)

        gp_resp = self._call("CMD_GET_MYCLUB_SQUAD_GAMEPLAN", {"squad_id": sq_id})
        self.assertEqual(gp_resp["gameplan_data_size"], 528)
        self.assertEqual(gp_resp["gameplan_data"], b64_gp)

    def test_login_flush_ignored_and_commentary_info_schema(self) -> None:
        """Login cleanup CMD_SET_MYCLUB_VSCOM_GAMERESULT must not record ghost DRAW/GP."""
        gp0 = self.db.ensure_myclub_profile(self.pid)["gp"]
        # 1. Login flush with default 0-0 score & WINNER_NONE (no active match, no played_info)
        zero_score = [
            packb({"score_1st": 0, "score_2nd": 0, "score_ex1st": 0, "score_ex2nd": 0, "score_pk": 0}),
            packb({"score_1st": 0, "score_2nd": 0, "score_ex1st": 0, "score_ex2nd": 0, "score_pk": 0}),
        ]
        self._call(
            "CMD_SET_MYCLUB_VSCOM_GAMERESULT",
            {
                "gameend_reason": "NORMAL_END",
                "winner_side": "WINNER_NONE",
                "team": [0, 0],
                "score": zero_score,
                "is_interrupt": "NO",
                "past_game_played_pid": 0,
            },
        )
        # 2. Interrupted match disconnect flush (is_interrupt == YES)
        self._call(
            "CMD_SET_MYCLUB_VSCOM_GAMERESULT",
            {
                "gameend_reason": "NORMAL_END",
                "winner_side": "WINNER_AWAY",
                "team": [108, 101],
                "score": zero_score,
                "is_interrupt": "YES",
                "past_game_played_pid": self.pid,
            },
        )
        self.assertEqual(self.db.ensure_myclub_profile(self.pid)["gp"], gp0)
        st = self.db.ensure_myclub_vscom_state(self.pid)
        self.assertEqual(st["match_num"], 0)
        self.assertEqual(st["draw_num"], 0)

        # 3. Genuine 0-0 draw with played_info & past_game_played_pid == pid IS recorded
        self._call(
            "CMD_SET_MYCLUB_VSCOM_GAMERESULT",
            {
                "gameend_reason": "NORMAL_END",
                "winner_side": "WINNER_NONE",
                "team": [108, 101],
                "score": zero_score,
                "gameplayer_played_info_list": [packb({"gameplayer_id": 1001, "play_time": 90, "position": "CB"})],
                "is_interrupt": "NO",
                "past_game_played_pid": self.pid,
            },
        )
        st_after = self.db.ensure_myclub_vscom_state(self.pid)
        self.assertEqual(st_after["match_num"], 1)
        self.assertEqual(st_after["draw_num"], 1)

        # 4. CMD_GET_MYCLUB_COMMENTARY_INFO schema
        comm = self._call(
            "CMD_GET_MYCLUB_COMMENTARY_INFO",
            {"match_category": 1, "team_spirit": 78, "team_power_level": 3},
        )
        self.assertEqual(comm["team_spirit_prematch"], 78)
        self.assertEqual(comm["team_power_level_prematch"], 3)
        self.assertEqual(comm["total_match_num"], 1)
        self.assertEqual(len(comm["division_num"]), 13)
        self.assertEqual(comm["is_coach_norma_clear"], "NO")
        self.assertEqual(comm["division_stats"], [])
        self.assertEqual(comm["get_player_result"], [])


if __name__ == "__main__":
    unittest.main()
