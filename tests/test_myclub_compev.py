"""Tests for myClub Phase 4c: VS COM Challenge Cup (10 COMPEV commands, schema v9)."""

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
from pes18_server.myclub_store.compev_banners import get_compev_default_asset


class TestMyClubCompev(unittest.TestCase):
    def setUp(self) -> None:
        fd, self.db_path = tempfile.mkstemp(prefix="pes18_myclub_compev_", suffix=".db")
        os.close(fd)
        self.db = Database(self.db_path)
        self.cfg = ServerConfig(db_path=self.db_path)
        self.disp = CommandDispatcher(self.cfg, self.db)
        self.sess = ClientSession(peer="127.0.0.1:41443")
        acct = self.db.get_or_create_account("compev_tester")
        _ok, p = self.db.create_player(acct, "CompevTester")
        assert not isinstance(p, str)
        self.pid = p.pid
        self.sess.current_pid = self.pid
        self.db.ensure_myclub_profile(self.pid, "CompevTester")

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

    def _play_vscom(
        self, home_goals: int, away_goals: int, opp_tid: int, match_id: str, winner: str | None = None
    ) -> dict[str, Any]:
        user_tid = int(self.db.ensure_myclub_profile(self.pid)["base_team_id"])
        s_h = packb({"score_1st": home_goals, "score_2nd": 0, "score_ex1st": 0, "score_ex2nd": 0, "score_pk": 0})
        s_a = packb({"score_1st": away_goals, "score_2nd": 0, "score_ex1st": 0, "score_ex2nd": 0, "score_pk": 0})
        ws = winner or ("WINNER_HOME" if home_goals > away_goals else ("WINNER_AWAY" if away_goals > home_goals else "WINNER_NONE"))
        return self._call(
            "CMD_SET_MYCLUB_VSCOM_GAMERESULT",
            {
                "match_id": match_id,
                "cpu_level": "NORMAL",
                "gameend_reason": "NORMAL_END",
                "winner_side": ws,
                "team": [user_tid, opp_tid],
                "score": [s_h, s_a],
                "past_game_played_pid": self.pid,
                "gameplayer_played_info_list": [],
                "is_interrupt": "NO",
            },
        )

    def test_schema_v9_menu_flags_list_and_info(self) -> None:
        self.assertEqual(MYCLUB_SCHEMA_VERSION, 10)
        self.assertEqual(self.db.get_myclub_schema_version(), 10)

        mm = self._call("CMD_GET_MYCLUB_MAINMENU_INFO")
        self.assertEqual(mm["exist_vscom_challenge"], "YES")
        self.assertEqual(mm["exist_vscom_challenge_not_cleared"], "YES")

        self._call("CMD_JOIN_COMPEV_MODE", {"compe_mode": "EVENT_COM_COMPE"})
        my_ent = self._call("CMD_GET_COMPEV_MYENTRY_COMPEID", {"compe_mode": "EVENT_COM_COMPE"})
        self.assertEqual(my_ent["compe_id"], 0)

        lst = self._call("CMD_GET_COMPEV_LIST", {"compe_list_kind": "NOW_PLAY", "compe_mode": "EVENT_COM_COMPE"})
        self.assertEqual(lst["compe_num"], 3)
        cups = [unpackb(b) for b in lst["compe_list"]]
        self.assertEqual([c["compe_id"] for c in cups], [5001, 5002, 5003])
        self.assertEqual([c["compe_kind"] for c in cups], ["ONEMATCH", "KO", "LEAGUE"])
        self.assertEqual(cups[0]["status"], "STARTED")
        self.assertEqual(cups[0]["banner_file_name"], "compev_banner_5001")
        for cid in (5001, 5002, 5003):
            b_png = get_compev_default_asset(f"compev_banner_{cid}")
            l_png = get_compev_default_asset(f"compev_logo_{cid}")
            assert b_png is not None and l_png is not None
            self.assertTrue(b_png.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertTrue(l_png.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertLessEqual(len(b_png), 256 * 1024)
            self.assertLessEqual(len(l_png), 256 * 1024)
        # Verified in sub_140E84DD0 & sub_140E84D50: 0xFFFFFFFF disables max-match lockout
        self.assertEqual(cups[0]["add_limit_match_num_max"], 0xFFFFFFFF)

        # Live-verified PES2018.exe wire mode "COM" + VS COM aliases must all list cups
        for alias in ("COM", "VSCOM_COMPE", "MYCLUB_VSCOM_COMPE", "MYCLUB_COM_COMPE"):
            al = self._call("CMD_GET_COMPEV_LIST", {"compe_list_kind": "NOW_PLAY", "compe_mode": alias})
            self.assertEqual(al["compe_num"], 3)

        # Past/Scheduled tabs return empty instead of duplicating active cups
        old_lst = self._call("CMD_GET_COMPEV_LIST", {"compe_list_kind": "OLD_ALL", "compe_mode": "EVENT_COM_COMPE"})
        self.assertEqual(old_lst["compe_num"], 0)

        info = unpackb(self._call("CMD_GET_COMPEV_INFO", {"compe_id": 5001})["compe_data"])
        self.assertEqual(info["clear_match_num"], 1)
        self.assertEqual(info["clear_win_point"], 3)
        self.assertEqual(len(info["event_compe_reward_list"]), 2)
        rew1 = unpackb(info["event_compe_reward_list"][0])
        self.assertEqual(rew1["cleared_count"], 1)
        rew1_p = unpackb(rew1["compe_reward"])
        self.assertEqual((rew1_p["present_type"], rew1_p["count"]), ("GP", 10000))

        self._call("CMD_SYNC_COMPEV_PROGRESS", {"target_pid": self.pid, "room_id": 0})
        self._call("CMD_LEAVE_COMPEV_MODE")

    def test_onematch_cup_clear_idempotency_and_reentry_repeat_reward(self) -> None:
        self._call("CMD_JOIN_COMPEV", {"compe_mode": "EVENT_COM_COMPE", "compe_id": 5001, "compe_cpu_level": "NORMAL"})
        self.assertEqual(self._call("CMD_GET_COMPEV_MYENTRY_COMPEID")["compe_id"], 5001)

        log0 = unpackb(self._call("CMD_GET_COMPEV_MAINMENU_INFO", {"compe_id": 5001})["compe_log"])
        self.assertEqual((log0["status"], log0["result"], log0["cleared_count"]), ("PROGRESS", "NORESULT", 0))

        # Active cup serves Cup 5001's opponent (ARSENAL FC, team_id=101)
        opp = self._call("CMD_GET_MYCLUB_VSCOM_OPPONENT")
        self.assertEqual(opp["base_team_id"], 101)

        inbox_before = len(self.db.list_myclub_inbox(self.pid))
        self._play_vscom(2, 0, 101, match_id="cup5001_m1")
        # Duplicate replay of exact same match_id must NOT double-advance or double-award!
        self._play_vscom(2, 0, 101, match_id="cup5001_m1")

        log1 = unpackb(self._call("CMD_GET_COMPEV_MAINMENU_INFO", {"compe_id": 5001})["compe_log"])
        self.assertEqual((log1["status"], log1["result"], log1["cleared_count"]), ("END", "FINISHWIN", 1))
        self.assertEqual(len(log1["match_history"]), 1)
        mh = unpackb(log1["match_history"][0])
        self.assertEqual((mh["home_score"], mh["away_score"], mh["win_lose"]), (2, 0, "WIN"))

        inbox_after = self.db.list_myclub_inbox(self.pid)
        self.assertEqual(len(inbox_after), inbox_before + 1)
        self.assertEqual(inbox_after[-1]["amount"], 10000)

        # Claim the Challenge Cup reward via Inbox!
        gp_pre_claim = self.db.ensure_myclub_profile(self.pid)["gp"]
        recv = self._call("CMD_RECV_MYCLUB_PRESENT", {"present_id": inbox_after[-1]["present_id"]})
        self.assertEqual(unpackb(recv["receive_result_list"][0])["result"], "SUCCESS_ADDED")
        self.assertEqual(self.db.ensure_myclub_profile(self.pid)["gp"], gp_pre_claim + 10000)

        # Re-entry preserves cleared_count=1 and awards Repeat Reward (2,000 GP) on second clear
        self._call("CMD_REENTRY_COMPEV", {"compe_id": 5001})
        log_re = unpackb(self._call("CMD_GET_COMPEV_MAINMENU_INFO", {"compe_id": 5001})["compe_log"])
        self.assertEqual((log_re["status"], log_re["result"], log_re["cleared_count"]), ("PROGRESS", "NORESULT", 1))
        self.assertEqual(len(log_re["match_history"]), 0)

        self._play_vscom(1, 0, 101, match_id="cup5001_m2")
        log2 = unpackb(self._call("CMD_GET_COMPEV_MAINMENU_INFO", {"compe_id": 5001})["compe_log"])
        self.assertEqual((log2["status"], log2["result"], log2["cleared_count"]), ("END", "FINISHWIN", 2))
        inbox_rep = self.db.list_myclub_inbox(self.pid)
        self.assertEqual(inbox_rep[-1]["amount"], 2000)

    def test_ko_elimination_league_points_leave_and_persistence(self) -> None:
        # KO cup (5002): Win R1 (Arsenal 101), then Lose R2 (Juventus 120) -> END / FINISHLOSE
        self._call("CMD_JOIN_COMPEV", {"compe_mode": "EVENT_COM_COMPE", "compe_id": 5002})
        self.assertEqual(self._call("CMD_GET_MYCLUB_VSCOM_OPPONENT")["base_team_id"], 101)
        self._play_vscom(3, 1, 101, match_id="ko5002_r1")
        self.assertEqual(self._call("CMD_GET_MYCLUB_VSCOM_OPPONENT")["base_team_id"], 120)
        self._play_vscom(0, 2, 120, match_id="ko5002_r2")
        ko_log = unpackb(self._call("CMD_GET_COMPEV_MAINMENU_INFO", {"compe_id": 5002})["compe_log"])
        self.assertEqual((ko_log["status"], ko_log["result"], ko_log["cleared_count"]), ("END", "FINISHLOSE", 0))

        # LEAGUE cup (5003): 6 points needed in 3 matches -> 2 wins clears immediately (40,000 GP)
        self._call("CMD_JOIN_COMPEV", {"compe_mode": "EVENT_COM_COMPE", "compe_id": 5003})
        self._play_vscom(2, 1, 172, match_id="lg5003_m1")
        lg1 = unpackb(self._call("CMD_GET_COMPEV_MAINMENU_INFO", {"compe_id": 5003})["compe_log"])
        self.assertEqual((lg1["status"], lg1["result"]), ("PROGRESS", "NORESULT"))
        self._play_vscom(1, 0, 114, match_id="lg5003_m2")
        lg2 = unpackb(self._call("CMD_GET_COMPEV_MAINMENU_INFO", {"compe_id": 5003})["compe_log"])
        self.assertEqual((lg2["status"], lg2["result"], lg2["cleared_count"]), ("END", "FINISHWIN", 1))
        self.assertEqual(self.db.list_myclub_inbox(self.pid)[-1]["amount"], 40000)

        # Leave resets active entry to 0, while cleared_count persists across DB reopen
        self._call("CMD_LEAVE_COMPEV", {"compe_mode": "EVENT_COM_COMPE"})
        self.assertEqual(self._call("CMD_GET_COMPEV_MYENTRY_COMPEID")["compe_id"], 0)

        self.disp.close()
        self.db.close()
        self.db = Database(self.db_path)
        self.disp = CommandDispatcher(self.cfg, self.db)
        reopened = unpackb(self._call("CMD_GET_COMPEV_MAINMENU_INFO", {"compe_id": 5003})["compe_log"])
        self.assertEqual((reopened["status"], reopened["result"], reopened["cleared_count"]), ("END", "FINISHWIN", 1))


if __name__ == "__main__":
    unittest.main(verbosity=2)
