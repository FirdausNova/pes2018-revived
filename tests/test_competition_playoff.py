"""Unit and end-to-end tests for Online Competition (COMPLG) Playoff / Knockout Brackets."""

from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import ServerTestCase
from pes18_server.competition_store.playoff import CHAMPION_REWARD_GP, RUNNER_UP_REWARD_GP
from pes18_server.config import RESULT_OK
from pes18_server.handlers import ClientSession
from pes18_server.msgpack_codec import packb, unpackb


async def _http_post_raw(port: int, path: str, body: str) -> str:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    payload = body.encode("utf-8")
    req = (
        f"POST {path} HTTP/1.1\r\n"
        f"Host: 127.0.0.1:{port}\r\n"
        f"Content-Type: application/x-www-form-urlencoded\r\n"
        f"Content-Length: {len(payload)}\r\n"
        f"Connection: close\r\n\r\n"
    ).encode("ascii") + payload
    writer.write(req)
    await writer.drain()
    raw = await reader.read(65536)
    writer.close()
    await writer.wait_closed()
    return raw.decode("utf-8", errors="ignore")


class TestCompetitionPlayoff(ServerTestCase):
    def _enter_player(
        self, idx: int, *, compe_id: int = 1, team_id: int = 109, team_name: str = "Real Madrid"
    ) -> tuple[ClientSession, int]:
        s = ClientSession(peer=f"10.0.9.{idx}:{52000 + idx}")
        self.dispatcher._active_sessions[s.peer] = s
        self.dispatcher.dispatch(s, {"msgid": "CMD_LOGIN", "rqid": 1, "username": f"po_u{idx}"})
        pid = self.dispatcher.dispatch(s, {"msgid": "CMD_CREATE_PLAYER", "rqid": 2, "name": f"PO{idx}"})["pid"]
        self.dispatcher.dispatch(s, {"msgid": "CMD_SET_CURRENTPLAYER", "rqid": 3, "name": f"PO{idx}"})
        self.dispatcher.dispatch(s, {"msgid": "CMD_JOIN_COMPLG_MODE", "rqid": 4})
        self.dispatcher.dispatch(s, {"msgid": "CMD_JOIN_COMPLG", "rqid": 5, "compe_id": compe_id, "is_entry": "YES"})
        self.dispatcher.dispatch(
            s,
            {
                "msgid": "CMD_SET_COMPLG_TEAM",
                "rqid": 6,
                "compe_id": compe_id,
                "team_id": team_id,
                "team_name": team_name,
                "member": [],
            },
        )
        return s, pid

    def _play_match_to_verdict(
        self, s_home: ClientSession, s_away: ClientSession, home_goals: int, away_goals: int
    ) -> None:
        self.dispatcher.dispatch(s_home, {"msgid": "CMD_CHANGE_GAMEPHASE", "rqid": 299, "phase": "FIRST_HALF"})
        for i in range(home_goals):
            self.dispatcher.dispatch(
                s_home, {"msgid": "CMD_ADD_SCORE", "rqid": 100 + i, "goal_side": "HOME", "gtimer": 100 + i * 50}
            )
        for i in range(away_goals):
            self.dispatcher.dispatch(
                s_away, {"msgid": "CMD_ADD_SCORE", "rqid": 200 + i, "goal_side": "AWAY", "gtimer": 120 + i * 50}
            )
        self.dispatcher.dispatch(s_home, {"msgid": "CMD_CHANGE_GAMEPHASE", "rqid": 300, "phase": "END"})
        self.dispatcher.dispatch(s_away, {"msgid": "CMD_CHANGE_GAMEPHASE", "rqid": 301, "phase": "END"})

    async def test_two_player_playoff_full_lifecycle_and_rewards(self) -> None:
        s1, p1 = self._enter_player(1, team_id=109, team_name="MD White")
        s2, p2 = self._enter_player(2, team_id=108, team_name="FC Barcelona")
        try:
            gp1_before = self.db.get_player_by_pid(p1).gp
            gp2_before = self.db.get_player_by_pid(p2).gp

            ok, state = self.db.start_competition_playoff(1)
            self.assertTrue(ok)
            assert isinstance(state, dict)
            # 2 players cascade through R16/QF/SF BYEs directly to Final (MATCH_4).
            self.assertEqual(state["phase"], "PLAYOFF")
            self.assertEqual(state["match_count"], "MATCH_4")
            self.assertEqual(self.db.get_competition(1)["status"], "MATCH_CLOSED")

            notified = self.dispatcher.broadcast_playoff_started(1)
            self.assertEqual(notified, 2)
            p1_pushes = {m["msgid"]: m for m in s1.pending_pushes}
            self.assertEqual(p1_pushes["CMD_WATCH_COMPLG_END_PRE"]["is_pre_end"], "YES")
            self.assertEqual(p1_pushes["CMD_WATCH_COMPLG_END"]["end_kind"], "FINAL_ADVANCEMENT")
            self.assertIn("CMD_WATCH_COMPLG_MATCH_START_TIME", [m["msgid"] for m in s2.pending_pushes])
            s1.pending_pushes.clear()
            s2.pending_pushes.clear()

            # Verify IDA-verified tournament & match_ntl schemas
            tour = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_COMPLG_TOURNAMENT", "rqid": 10, "compe_id": 1})
            self.assertEqual(tour["match_count"], "MATCH_4")
            self.assertEqual(tour["player_list_num"], 2)
            self.assertIsInstance(unpackb(tour["player_list"][0])["last_result"], int)
            self.assertEqual(len(tour["game_result_4"]), 1)
            self.assertEqual(unpackb(tour["game_result_4"][0])["is_end"], "FALSE")

            ntl = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_COMPLG_PLAYOFF_MATCH_NTL", "rqid": 11, "compe_id": 1})
            self.assertEqual(ntl["match_count"], "MATCH_4")
            self.assertEqual(ntl["match_table_num"], 1)
            pair = unpackb(ntl["match_table"][0])
            self.assertEqual({unpackb(pair["home"])["pid"], unpackb(pair["away"])["pid"]}, {p1, p2})

            # Ready-up creates COMPE room cleanly without premature MATCH_START push
            self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_COMPLG_PLAYOFF_PLAY_OK", "rqid": 12, "compe_id": 1})
            self.assertEqual(s1.pending_pushes, [])
            self.dispatcher.dispatch(s2, {"msgid": "CMD_GET_COMPLG_PLAYOFF_PLAY_OK", "rqid": 13, "compe_id": 1})
            self.assertIsNotNone(self.db.get_room_for_player(p1))
            self.assertEqual(s1.pending_pushes, [])
            # Round countdown fires MenuMode=3 sync then MATCH_START
            self.assertEqual(self.dispatcher.broadcast_playoff_menu_sync(1), 2)
            self.assertEqual(self.dispatcher.broadcast_playoff_match_start(1), 2)
            self.assertIn("CMD_WATCH_COMPLG_MATCH_START", [m["msgid"] for m in s1.pending_pushes])
            s1.pending_pushes.clear()
            s2.pending_pushes.clear()

            # Play Final to verdict (p1 wins 2-1)
            self._play_match_to_verdict(s1, s2, home_goals=2, away_goals=1)
            self.assertEqual(self.db.get_playoff_state(1)["phase"], "FINISHED")
            self.assertEqual(self.db.get_competition(1)["status"], "FINISHED")
            self.assertIn("CMD_WATCH_COMPLG_END_MATCH", [m["msgid"] for m in s1.pending_pushes])
            self.assertIn("CMD_WATCH_COMPLG_END", [m["msgid"] for m in s1.pending_pushes])
            self.assertEqual(self.db.get_player_by_pid(p1).gp, gp1_before + CHAMPION_REWARD_GP)
            self.assertEqual(self.db.get_player_by_pid(p2).gp, gp2_before + RUNNER_UP_REWARD_GP)

            # Verify PLAYOFF_RESULTS and COMMENDATION_DATA
            res1 = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_COMPLG_PLAYOFF_RESULTS", "rqid": 20, "compe_id": 1})
            res2 = self.dispatcher.dispatch(s2, {"msgid": "CMD_GET_COMPLG_PLAYOFF_RESULTS", "rqid": 21, "compe_id": 1})
            self.assertEqual(res1["my_result"], "VICTORY")
            self.assertEqual(res2["my_result"], "SECOND_PLACE")
            final_blob = unpackb(res1["game_result_4"][0])
            self.assertEqual(final_blob["is_end"], "TRUE")
            self.assertEqual(final_blob["win_pid"], p1)
            self.assertEqual(unpackb(final_blob["home_score"])["score_1st"], 2)
            comm = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_COMPLG_COMMENDATION_DATA", "rqid": 22, "compe_id": 1})
            self.assertEqual(comm["pid"], p1)
        finally:
            self.dispatcher.cleanup_session(s1)
            self.dispatcher.cleanup_session(s2)

    async def test_four_player_semifinal_advances_to_final(self) -> None:
        sessions = [self._enter_player(i) for i in range(10, 14)]
        try:
            ok, state = self.db.start_competition_playoff(1)
            self.assertTrue(ok)
            assert isinstance(state, dict)
            self.assertEqual(state["match_count"], "MATCH_3")
            semis = self.db.get_active_playoff_matches(1)
            self.assertEqual(len(semis), 2)

            # Resolve semi-final 1 -> stays in MATCH_3
            m0 = semis[0]
            r0 = self.dispatcher.on_playoff_match_completed(
                compe_id=1,
                home_pid=m0["home_pid"],
                away_pid=m0["away_pid"],
                home_score=3,
                away_score=1,
                winner_side="WINNER_HOME",
            )
            self.assertEqual(r0["phase"], "PLAYOFF")
            self.assertFalse(r0["round_advanced"])

            # Resolve semi-final 2 -> advances to MATCH_4 Final
            m1 = semis[1]
            r1 = self.dispatcher.on_playoff_match_completed(
                compe_id=1,
                home_pid=m1["home_pid"],
                away_pid=m1["away_pid"],
                home_score=0,
                away_score=2,
                winner_side="WINNER_AWAY",
            )
            self.assertEqual(r1["phase"], "PLAYOFF")
            self.assertTrue(r1["round_advanced"])
            self.assertEqual(r1["new_round"], 4)
            finals = self.db.get_active_playoff_matches(1)
            self.assertEqual(len(finals), 1)
            self.assertEqual({finals[0]["home_pid"], finals[0]["away_pid"]}, {m0["home_pid"], m1["away_pid"]})
            self.assertEqual(self.db.get_player_playoff_result(1, m0["away_pid"]), "BEST_4")
            self.assertEqual(self.db.get_player_playoff_result(1, m1["home_pid"]), "BEST_4")
        finally:
            for s, _ in sessions:
                self.dispatcher.cleanup_session(s)

    async def test_admin_playoff_endpoint_guard_and_clean_reset(self) -> None:
        before_comp = self.db.get_competition(1)
        s1, _ = self._enter_player(20)
        try:
            # <2 players -> rejected cleanly with error redirect
            resp_err = await _http_post_raw(self.http.bound_port, "/admin/cup/playoff", "compe_id=1&action=start")
            self.assertIn("303 See Other", resp_err)
            self.assertIn("err=", resp_err)
            self.assertEqual(self.db.get_playoff_state(1)["phase"], "QUALIFIER")

            # Add 2nd player -> start succeeds
            s2, _ = self._enter_player(21)
            try:
                resp_ok = await _http_post_raw(
                    self.http.bound_port, "/admin/cup/playoff", "compe_id=1&action=start"
                )
                self.assertIn("303 See Other", resp_ok)
                self.assertIn("msg=", resp_ok)
                self.assertEqual(self.db.get_playoff_state(1)["phase"], "PLAYOFF")

                # Reset back to Qualifier and verify cup catalog is completely unchanged
                resp_rst = await _http_post_raw(
                    self.http.bound_port, "/admin/cup/playoff", "compe_id=1&action=reset"
                )
                self.assertIn("303 See Other", resp_rst)
                self.assertEqual(self.db.get_playoff_state(1)["phase"], "QUALIFIER")
                after_comp = self.db.get_competition(1)
                self.assertEqual(after_comp["status"], "STARTED")
                self.assertEqual(after_comp["compe_name"], before_comp["compe_name"])
                self.assertEqual(after_comp["compe_kind"], before_comp["compe_kind"])
                self.assertEqual(after_comp["duration_minutes"], before_comp["duration_minutes"])
            finally:
                self.dispatcher.cleanup_session(s2)
        finally:
            self.dispatcher.cleanup_session(s1)


if __name__ == "__main__":
    unittest.main()
