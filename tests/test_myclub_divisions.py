"""Tests for myClub Phase 4d: Divisions (Online 1v1 & SIM), History, Ratings & HTTP Rankings."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from typing import Any

from pes18_server.config import RESULT_OK, ServerConfig
from pes18_server.database import Database
from pes18_server.handlers import ClientSession, CommandDispatcher
from pes18_server.httpd.http_server import Pes18HttpServer
from pes18_server.msgpack_codec import packb, unpackb
from pes18_server.myclub_store import MYCLUB_SCHEMA_VERSION


class TestMyClubDivisions(unittest.TestCase):
    def setUp(self) -> None:
        fd, self.db_path = tempfile.mkstemp(prefix="pes18_myclub_div_", suffix=".db")
        os.close(fd)
        self.db = Database(self.db_path)
        self.cfg = ServerConfig(db_path=self.db_path)
        self.disp = CommandDispatcher(self.cfg, self.db)
        self.http = Pes18HttpServer(self.cfg, self.db)

        self.s1 = ClientSession(peer="127.0.0.1:42001")
        self.s2 = ClientSession(peer="127.0.0.1:42002")
        a1 = self.db.get_or_create_account("mc_div_p1")
        a2 = self.db.get_or_create_account("mc_div_p2")
        _, p1 = self.db.create_player(a1, "DivAlpha")
        _, p2 = self.db.create_player(a2, "DivBeta")
        assert not isinstance(p1, str) and not isinstance(p2, str)
        self.pid1, self.pid2 = p1.pid, p2.pid
        self.s1.current_pid, self.s2.current_pid = self.pid1, self.pid2
        self.disp._active_sessions[self.s1.peer] = self.s1
        self.disp._active_sessions[self.s2.peer] = self.s2
        self.db.ensure_myclub_profile(self.pid1, "Alpha")
        self.db.ensure_myclub_profile(self.pid2, "Beta")

    def tearDown(self) -> None:
        self.disp.close()
        self.db.close()
        try:
            os.remove(self.db_path)
        except OSError:
            pass

    def _call(self, sess: ClientSession, msgid: str, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        req: dict[str, Any] = {"msgid": msgid, "rqid": 1, "pid": sess.current_pid}
        if extra:
            req.update(extra)
        resp = self.disp.dispatch(sess, req)
        self.assertEqual(resp["result"], RESULT_OK)
        return resp

    def test_online_and_sim_queue_isolation_verdict_and_season_promotion(self) -> None:
        self.assertEqual(MYCLUB_SCHEMA_VERSION, 15)
        self.assertEqual(self.db.get_myclub_schema_version(), 15)

        # Verify URLLIST exposes MYCLUB_RANKING & MYCLUB_RANKING_BYID
        ulist = [unpackb(u)["type"] for u in self._call(self.s1, "CMD_GET_URLLIST")["ulist"]]
        self.assertIn("MYCLUB_RANKING", ulist)
        self.assertIn("MYCLUB_RANKING_BYID", ulist)

        # Queue P1 in Online 1v1 (is_coach_mode=NO) and P2 in SIM (is_coach_mode=YES) -> MUST NOT match!
        self._call(self.s1, "CMD_START_MATCHING", {"matching_type": "MYCLUB_RANK", "is_coach_mode": "NO"})
        self._call(self.s2, "CMD_START_MATCHING", {"matching_type": "MYCLUB_RANK", "is_coach_mode": "YES"})
        self.assertIsNone(self.db.get_room_for_player(self.pid1))
        self.assertIsNone(self.db.get_room_for_player(self.pid2))

        # Re-queue P2 into Online 1v1 -> matches P1 with real myClub team_name & D12!
        self._call(self.s2, "CMD_START_MATCHING", {"matching_type": "MYCLUB_RANK", "is_coach_mode": "NO"})
        rm = self.db.get_room_for_player(self.pid1)
        assert rm is not None
        self.assertEqual(rm.matching_type, "MYCLUB_RANK")
        rm.goals.add((15, "HOME"))
        rm.goals.add((62, "HOME"))
        rm.goals.add((78, "AWAY"))
        self.disp._build_verdict(rm)

        # Check Online [0] updated while SIM [1] stayed untouched at 0 matches!
        div1 = [unpackb(b) for b in self._call(self.s1, "CMD_GET_MYCLUB_DIVISION_INFO")["division_info"]]
        self.assertEqual(div1[0]["division"], "D12")
        self.assertEqual(div1[0]["other_match_num"], 9)
        self.assertEqual(unpackb(div1[0]["match_record"])["win_count"], 1)
        self.assertGreater(unpackb(div1[0]["match_record"])["rating"], 400)
        self.assertEqual(len(div1[0]["match_history_list"]), 1)
        self.assertEqual(div1[1]["other_match_num"], 10)
        self.assertEqual(unpackb(div1[1]["match_record"])["win_count"], 0)

        # Finish P1 Online season (3 pts >= D12 promotion_point=3 -> D11 + 1 Contract Renewal Ticket!)
        fin = self._call(self.s1, "CMD_FINISH_MYCLUB_SEASON", {"is_coach": "NO"})
        self.assertEqual(fin["player_extend_ticket_num"], 1)
        div1_next = [unpackb(b) for b in self._call(self.s1, "CMD_GET_MYCLUB_DIVISION_INFO")["division_info"]]
        self.assertEqual(div1_next[0]["division"], "D11")
        self.assertEqual(div1_next[0]["other_match_num"], 10)
        self.assertEqual(div1_next[1]["division"], "D12")

        # SIM match pairs cleanly & updates SIM [1] independently
        self._call(self.s1, "CMD_START_MATCHING", {"matching_type": "MYCLUB_RANK", "is_coach_mode": "YES"})
        self._call(self.s2, "CMD_START_MATCHING", {"matching_type": "MYCLUB_RANK", "is_coach_mode": "YES"})
        rm_sim = self.db.get_room_for_player(self.pid1)
        assert rm_sim is not None
        self.assertEqual(rm_sim.matching_type, "MYCLUB_RANK_SIM")
        rm_sim.goals.add((40, "AWAY"))
        self.disp._build_verdict(rm_sim)
        div2_sim = [unpackb(b) for b in self._call(self.s2, "CMD_GET_MYCLUB_DIVISION_INFO")["division_info"]]
        self.assertEqual(unpackb(div2_sim[1]["match_record"])["win_count"], 1)
        self.assertEqual(div2_sim[1]["other_match_num"], 9)

    def test_history_ratings_http_myclub_rankings_and_persistence(self) -> None:
        # Play 1 Online match (P1 wins) & 1 SIM match (P2 wins)
        self.db.record_myclub_division_match(
            home_pid=self.pid1, away_pid=self.pid2, is_coach=False,
            home_goals=2, away_goals=0, winner_side="WINNER_HOME", home_team_id=108, away_team_id=109,
        )
        self.db.record_myclub_division_match(
            home_pid=self.pid1, away_pid=self.pid2, is_coach=True,
            home_goals=0, away_goals=1, winner_side="WINNER_AWAY", home_team_id=108, away_team_id=109,
        )

        # CMD_GET_MYCLUB_HISTORYLIST reads economy ledger
        hist = self._call(self.s1, "CMD_GET_MYCLUB_HISTORYLIST", {"start_index": 0})
        self.assertGreaterEqual(hist["myclub_history_list_total"], 2)
        self.assertEqual(hist["myclub_history_list_num"], len(hist["myclub_history_list"]))
        first_item = unpackb(hist["myclub_history_list"][0])
        self.assertEqual(first_item["history_data_kind"], "REWARD")
        self.assertEqual(unpackb(first_item["history_data_in"])["data_type"], "GP")

        # CMD_SEND_MYCLUB_MATCH_RATING persists player match ratings
        self._call(
            self.s1,
            "CMD_SEND_MYCLUB_MATCH_RATING",
            {"rating_list": [packb({"gameplayer_id": 1001, "rating": 75})], "rating_num": 1},
        )
        cnt = self.db._conn.execute("SELECT COUNT(*) FROM myclub_match_ratings WHERE pid = ?", (self.pid1,)).fetchone()[0]
        self.assertEqual(cnt, 1)

        # HTTP MYCLUB_RANKING: Online ranks P1 #1; SIM ranks P2 #1!
        code_on, _, body_on = self.http._handle_myclub_ranking({"rqid": "10", "urltype": "MYCLUB_RANKING", "is_coach": "NO"})
        self.assertEqual(code_on, 200)
        j_on = json.loads(body_on.decode())
        self.assertEqual(j_on["total_rank_num"], 2)
        self.assertEqual(j_on["rank_list"][0]["user"]["pid"], self.pid1)
        self.assertEqual(j_on["rank_list"][0]["team_name"], "Alpha FC")

        code_sim, _, body_sim = self.http._handle_myclub_ranking({"rqid": "11", "urltype": "MYCLUB_RANKING", "is_coach": "YES"})
        self.assertEqual(code_sim, 200)
        j_sim = json.loads(body_sim.decode())
        self.assertEqual(j_sim["rank_list"][0]["user"]["pid"], self.pid2)

        # HTTP MYCLUB_RANKING_BYID returns exact target player
        code_id, _, body_id = self.http._handle_myclub_ranking(
            {"rqid": "12", "urltype": "MYCLUB_RANKING_BYID", "is_coach": "NO", "np_account_id": str(self.pid2)}
        )
        self.assertEqual(code_id, 200)
        j_id = json.loads(body_id.decode())
        self.assertEqual(len(j_id["rank_list"]), 1)
        self.assertEqual(j_id["rank_list"][0]["user"]["pid"], self.pid2)
        self.assertEqual(j_id["rank_list"][0]["rank"], 2)

        # Persistence across DB reopen
        self.disp.close()
        self.db.close()
        self.db = Database(self.db_path)
        self.disp = CommandDispatcher(self.cfg, self.db)
        reopen = [unpackb(b) for b in self._call(self.s1, "CMD_GET_MYCLUB_DIVISION_INFO")["division_info"]]
        self.assertEqual(unpackb(reopen[0]["match_record"])["win_count"], 1)
        self.assertEqual(unpackb(reopen[1]["match_record"])["lose_count"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
