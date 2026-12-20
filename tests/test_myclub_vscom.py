"""Unit tests for PES 2018 myClub Phase 4a: VS COM opponent, result, game bonus & squad bonus."""

from __future__ import annotations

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
        self.assertEqual(MYCLUB_SCHEMA_VERSION, 7)
        self.assertEqual(self.db.get_myclub_schema_version(), 7)

        # 1. Initial VS COM match info
        info0 = unpackb(self._call("CMD_GET_MYCLUB_COM_MATCH_INFO")["match_stats"])
        self.assertEqual(info0["match_num"], 0)
        self.assertEqual(info0["win_num"], 0)
        self.assertEqual(info0["division"], "D12")

        # 2. Request COM opponent -> pid == 0xFFFFFFFF (native Team.bin COM club loader)
        opp = self._call("CMD_GET_MYCLUB_VSCOM_OPPONENT", {"is_coach_mode": "NO", "is_team_power_lv": "NO"})
        self.assertEqual(opp["pid"], 0xFFFFFFFF)
        self.assertEqual(opp["side"], "HOME")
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

        # 4. Record Win #1 (3-1) -> daily first win bonus + free scout
        t_home = packb({"score": 3, "score_1st": 2, "score_2nd": 1})
        t_away = packb({"score": 1, "score_1st": 0, "score_2nd": 1})
        res1 = self._call(
            "CMD_SET_MYCLUB_VSCOM_GAMERESULT",
            {
                "cpu_level": "NORMAL",
                "gameend_reason": "NORMAL_END",
                "winner_side": "WINNER_HOME",
                "team": [t_home, t_away],
                "is_interrupt": "NO",
            },
        )
        self.assertEqual(unpackb(res1["player_data"])["contWin_num"], 1)
        bonus1 = self._call("CMD_GET_MYCLUB_GAME_BONUS")
        self.assertEqual(bonus1["game_res"], "WIN")
        self.assertEqual(bonus1["is_first_win"], "YES")
        self.assertEqual(bonus1["old_cpu_level"], "NORMAL")
        self.assertEqual(bonus1["new_cpu_level"], "NORMAL")
        self.assertGreater(bonus1["gain_gp"], 3000)
        self.assertEqual(bonus1["gp"], gp_before + bonus1["gain_gp"])
        self.assertEqual(bonus1["gp_bonus_list_num"], 2)
        scout_ag = unpackb(bonus1["agent"])
        self.assertEqual(scout_ag["type"], "SCOUT")
        self.assertEqual(self.db.count_myclub_owned_scouts(self.pid), scouts_before + 1)

        # Calling CMD_GET_MYCLUB_GAME_BONUS twice must NOT double-credit GP
        bonus1_retry = self._call("CMD_GET_MYCLUB_GAME_BONUS")
        self.assertEqual(bonus1_retry["gp"], bonus1["gp"])

        # 5. Record Win #2 (2-0) -> promotes CPU level NORMAL -> HARD & no second daily first-win bonus
        self._call(
            "CMD_SET_MYCLUB_VSCOM_GAMERESULT",
            {
                "cpu_level": "NORMAL",
                "gameend_reason": "NORMAL_END",
                "winner_side": "WINNER_HOME",
                "team": [packb({"score": 2}), packb({"score": 0})],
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


if __name__ == "__main__":
    unittest.main()
