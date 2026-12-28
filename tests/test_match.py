"""Integration tests for match score/foul telemetry, verdict push, and match store Elo/streaks."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import ServerTestCase
from pes18_server.config import RESULT_OK
from pes18_server.handlers import ClientSession
from pes18_server.msgpack_codec import unpackb


class TestMatch(ServerTestCase):
    async def test_match_score_foul_and_verdict_push(self) -> None:
        s1 = ClientSession(peer="10.0.0.1:50001")
        s2 = ClientSession(peer="10.0.0.2:50002")
        self.dispatcher._active_sessions[s1.peer] = s1
        self.dispatcher._active_sessions[s2.peer] = s2
        try:
            # Login & create two players
            self.dispatcher.dispatch(s1, {"msgid": "CMD_LOGIN", "rqid": 1, "username": "host_user"})
            p1 = self.dispatcher.dispatch(s1, {"msgid": "CMD_CREATE_PLAYER", "rqid": 2, "name": "HostFC"})["pid"]
            self.dispatcher.dispatch(s1, {"msgid": "CMD_SET_CURRENTPLAYER", "rqid": 3, "name": "HostFC"})

            self.dispatcher.dispatch(s2, {"msgid": "CMD_LOGIN", "rqid": 1, "username": "away_user"})
            p2 = self.dispatcher.dispatch(s2, {"msgid": "CMD_CREATE_PLAYER", "rqid": 2, "name": "AwayFC"})["pid"]
            self.dispatcher.dispatch(s2, {"msgid": "CMD_SET_CURRENTPLAYER", "rqid": 3, "name": "AwayFC"})

            # Create room, join, start match
            room_id = self.dispatcher.dispatch(s1, {"msgid": "CMD_CREATEJOIN_ROOM", "rqid": 4, "name": "VerdictRoom", "max_players": 2})["room_id"]
            self.dispatcher.dispatch(s2, {"msgid": "CMD_JOIN_ROOM_NTL", "rqid": 4, "room_id": room_id, "password": ""})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_ENTRY_GAME", "rqid": 5, "entry": "TRUE"})
            self.dispatcher.dispatch(s2, {"msgid": "CMD_ENTRY_GAME", "rqid": 5, "entry": "TRUE"})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_SET_GAMEMEMBER", "rqid": 6})
            s1.pending_pushes.clear()
            s2.pending_pushes.clear()

            # Teams + in-match goals (reported by both peers with identical gtimer -> deduped) + foul
            self.dispatcher.dispatch(s1, {"msgid": "CMD_SET_GAMETEAM", "rqid": 7, "home_team_id": 101, "away_team_id": 103})
            r_foul = self.dispatcher.dispatch(s1, {"msgid": "CMD_ADD_FOUL", "rqid": 8, "card_side": "HOME", "card_kind": "YELLOW", "gtimer": 1200})
            self.assertEqual(r_foul["result"], RESULT_OK)

            for s, rqid in ((s1, 9), (s2, 7)):
                r_sc = self.dispatcher.dispatch(s, {"msgid": "CMD_ADD_SCORE", "rqid": rqid, "goal_side": "HOME", "goal_player_pid": p1, "gtimer": 2500})
                self.assertEqual(r_sc["result"], RESULT_OK)
            for s, rqid in ((s1, 10), (s2, 8)):
                self.dispatcher.dispatch(s, {"msgid": "CMD_ADD_SCORE", "rqid": rqid, "goal_side": "HOME", "goal_player_pid": p1, "gtimer": 4100})
            for s, rqid in ((s1, 11), (s2, 9)):
                self.dispatcher.dispatch(s, {"msgid": "CMD_ADD_SCORE", "rqid": rqid, "goal_side": "AWAY", "goal_player_pid": p2, "gtimer": 6200})

            rm = self.db.get_room_by_id(room_id)
            self.assertIsNotNone(rm)
            self.assertEqual(len(rm.goals), 3)

            # First peer reaches END -> no verdict yet
            self.dispatcher.dispatch(s1, {"msgid": "CMD_CHANGE_GAMEPHASE", "rqid": 12, "phase": "END", "gtimer": 18000})
            self.assertEqual(s1.pending_pushes, [])
            self.assertEqual(s2.pending_pushes, [])

            # Second peer reaches END -> verdict pushed once to both peers
            self.dispatcher.dispatch(s2, {"msgid": "CMD_CHANGE_GAMEPHASE", "rqid": 10, "phase": "END", "gtimer": 18000})
            self.assertEqual(len(s1.pending_pushes), 1)
            self.assertEqual(len(s2.pending_pushes), 1)
            v = s1.pending_pushes[0]
            self.assertEqual(v["msgid"], "CMD_WATCH_GAMEADDPOINT")
            self.assertEqual(v["rqid"], 0)
            self.assertEqual(v["result"], RESULT_OK)
            self.assertEqual(v["winner_side"], "WINNER_HOME")
            self.assertEqual(v["gameend_reason"], "NORMAL_END")
            self.assertEqual(v["player_count"], 2)
            p_entries = [unpackb(b) for b in v["player_list"]]
            self.assertEqual([e["pid"] for e in p_entries], [p1, p2])
            self.assertEqual([e["side"] for e in p_entries], ["HOME", "AWAY"])
            self.assertEqual([e["team_id"] for e in p_entries], [101, 103])
            self.assertEqual(unpackb(p_entries[0]["pes_pname"])["name"], "HostFC")
            self.assertEqual(p_entries[0]["oldrating"], 400)
            self.assertEqual(p_entries[0]["rating"], 416)
            self.assertEqual(p_entries[0]["contWin_num"], 1)
            self.assertEqual(p_entries[1]["oldrating"], 400)
            self.assertEqual(p_entries[1]["rating"], 384)
            self.assertEqual(p_entries[1]["contWin_num"], 0)

            # Persisted player stats & Elo visible via CMD_GET_PLAYERINFO
            info1 = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_PLAYERINFO", "rqid": 15})
            rm1 = unpackb(info1["rankmatch_stats"])
            self.assertEqual(rm1["rating"], 416)
            self.assertEqual(rm1["match_num"], 1)
            self.assertEqual(rm1["win_num"], 1)
            self.assertEqual(rm1["lose_num"], 0)
            self.assertEqual(rm1["draw_num"], 0)
            self.assertEqual(rm1["contWin_num"], 1)
            self.assertEqual(rm1["contWinMax_num"], 1)
            self.assertEqual(rm1["goal"], 2)
            self.assertEqual(rm1["lostGoal"], 1)

            info2 = self.dispatcher.dispatch(s2, {"msgid": "CMD_GET_PLAYERINFO", "rqid": 11})
            rm2 = unpackb(info2["rankmatch_stats"])
            self.assertEqual(rm2["rating"], 384)
            self.assertEqual(rm2["match_num"], 1)
            self.assertEqual(rm2["lose_num"], 1)
            self.assertEqual(rm2["goal"], 1)
            self.assertEqual(rm2["lostGoal"], 2)

            # Match history returned via CMD_GET_GAMERESULTS (PES 2018 sub_14197E810 schema)
            gr = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_GAMERESULTS", "rqid": 16, "game_res_type": "ALL"})
            self.assertEqual(gr["result"], RESULT_OK)
            self.assertEqual(gr["rlist_num"], 1)
            entry = unpackb(gr["rlist"][0])
            self.assertEqual(entry["team"], [101, 103])
            self.assertEqual(entry["pk_flag"], "NO")
            self.assertEqual(entry["no_match"], "NO")
            self.assertEqual(entry["match_category"], "FREE_MATCH_1VS1")
            self.assertEqual(entry["gameend_reason"], "NORMAL_END")
            gr_players = [unpackb(pb) for pb in entry["player"]]
            self.assertEqual([(gp["pid"], gp["name"], gp["side"]) for gp in gr_players], [(p1, "HostFC", "HOME"), (p2, "AwayFC", "AWAY")])
            gr_scores = [unpackb(sb) for sb in entry["score"]]
            self.assertEqual([gs["score_1st"] for gs in gr_scores], [2, 1])
            self.assertEqual([gs["score_pk"] for gs in gr_scores], [0, 0])

            # Duplicate END does not double-push; CMD_REQ_GAMEADDPOINT re-pushes verdict cleanly
            s1.pending_pushes.clear()
            self.dispatcher.dispatch(s1, {"msgid": "CMD_CHANGE_GAMEPHASE", "rqid": 13, "phase": "END", "gtimer": 18001})
            self.assertEqual(s1.pending_pushes, [])
            r_req = self.dispatcher.dispatch(s1, {"msgid": "CMD_REQ_GAMEADDPOINT", "rqid": 14})
            self.assertEqual(r_req["result"], RESULT_OK)
            self.assertEqual(len(s1.pending_pushes), 1)
            self.assertEqual(s1.pending_pushes[0]["msgid"], "CMD_WATCH_GAMEADDPOINT")
            # Owner abrupt disconnect notifies remaining member (DEL + AppointOwner)
            s2.pending_pushes.clear()
            self.dispatcher.cleanup_session(s1)
            push_ids = [p["msgid"] for p in s2.pending_pushes]
            self.assertIn("CMD_REQWATCHL_ROOMPLAYERLIST_NTL", push_ids)
            self.assertIn("CMD_WATCH_ROOMSTATE", push_ids)
            state_push = next(p for p in s2.pending_pushes if p["msgid"] == "CMD_WATCH_ROOMSTATE")
            self.assertEqual(state_push["event"], "AppointOwner")
            self.assertEqual(state_push["owner_pid"], p2)
        finally:
            self.dispatcher.cleanup_session(s1)
            self.dispatcher.cleanup_session(s2)

    async def test_match_store_pk_draw_and_streak(self) -> None:
        acc1 = self.db.get_or_create_account("elo_user_1")
        acc2 = self.db.get_or_create_account("elo_user_2")
        _, p1 = self.db.create_player(acc1, "EloHome")
        _, p2 = self.db.create_player(acc2, "EloAway")
        assert not isinstance(p1, str) and not isinstance(p2, str)

        # Match 1: RANK_MATCH PK win for home (1-1, PK 4-3)
        st1 = self.db.record_match_result(
            match_id="200101",
            room_id=1,
            home_pid=p1.pid,
            away_pid=p2.pid,
            home_team_id=101,
            away_team_id=102,
            home_score=1,
            away_score=1,
            home_pk=4,
            away_pk=3,
            winner_side="WINNER_HOME",
            match_category="RANK_MATCH",
        )
        self.assertEqual(st1[p1.pid]["old_rating"], 400)
        self.assertEqual(st1[p1.pid]["new_rating"], 416)
        self.assertEqual(st1[p1.pid]["cont_win_num"], 1)

        # Match 2: FREE_MATCH_1VS1 win #2 for home -> streak=2
        st2 = self.db.record_match_result(
            match_id="200102",
            room_id=1,
            home_pid=p1.pid,
            away_pid=p2.pid,
            home_team_id=101,
            away_team_id=102,
            home_score=3,
            away_score=0,
            winner_side="WINNER_HOME",
            match_category="FREE_MATCH_1VS1",
        )
        self.assertEqual(st2[p1.pid]["cont_win_num"], 2)

        # Match 3: Draw -> streak resets to 0, cont_win_max_num stays 2
        self.db.record_match_result(
            match_id="200103",
            room_id=1,
            home_pid=p1.pid,
            away_pid=p2.pid,
            home_team_id=101,
            away_team_id=102,
            home_score=2,
            away_score=2,
            winner_side="WINNER_NONE",
            match_category="FREE_MATCH_1VS1",
        )
        rec1 = self.db.get_player_by_pid(p1.pid)
        assert rec1 is not None
        self.assertEqual(rec1.match_num, 3)
        self.assertEqual(rec1.win_num, 2)
        self.assertEqual(rec1.draw_num, 1)
        self.assertEqual(rec1.cont_win_num, 0)
        self.assertEqual(rec1.cont_win_max_num, 2)
        self.assertEqual(rec1.goal, 6)
        self.assertEqual(rec1.lost_goal, 3)

        # CMD_GET_GAMERESULTS filtering: ALL returns 3, RANK returns 1 with pk_flag="YES"
        s1 = ClientSession(peer="10.0.0.10:50010", account_id=acc1, current_pid=p1.pid)
        all_res = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_GAMERESULTS", "rqid": 1, "game_res_type": "ALL"})
        self.assertEqual(all_res["rlist_num"], 3)
        rank_res = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_GAMERESULTS", "rqid": 2, "game_res_type": "RANK"})
        self.assertEqual(rank_res["rlist_num"], 1)
        pk_entry = unpackb(rank_res["rlist"][0])
        self.assertEqual(pk_entry["pk_flag"], "YES")
        self.assertEqual([unpackb(s)["score_pk"] for s in pk_entry["score"]], [4, 3])

    async def test_friendly_rematch_leave_game_pushes_resultwait_before_waiting(self) -> None:
        s1 = ClientSession(peer="10.0.0.3:50001")
        s2 = ClientSession(peer="10.0.0.4:50002")
        self.dispatcher._active_sessions[s1.peer] = s1
        self.dispatcher._active_sessions[s2.peer] = s2
        try:
            self.dispatcher.dispatch(s1, {"msgid": "CMD_LOGIN", "rqid": 1, "username": "rematch_host"})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_CREATE_PLAYER", "rqid": 2, "name": "RemHost"})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_SET_CURRENTPLAYER", "rqid": 3, "name": "RemHost"})

            self.dispatcher.dispatch(s2, {"msgid": "CMD_LOGIN", "rqid": 1, "username": "rematch_away"})
            self.dispatcher.dispatch(s2, {"msgid": "CMD_CREATE_PLAYER", "rqid": 2, "name": "RemAway"})
            self.dispatcher.dispatch(s2, {"msgid": "CMD_SET_CURRENTPLAYER", "rqid": 3, "name": "RemAway"})

            room_id = self.dispatcher.dispatch(
                s1, {"msgid": "CMD_CREATEJOIN_ROOM", "rqid": 4, "name": "RematchRoom", "max_players": 2}
            )["room_id"]
            self.dispatcher.dispatch(s2, {"msgid": "CMD_JOIN_ROOM_NTL", "rqid": 4, "room_id": room_id, "password": ""})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_ENTRY_GAME", "rqid": 5, "entry": "TRUE"})
            self.dispatcher.dispatch(s2, {"msgid": "CMD_ENTRY_GAME", "rqid": 5, "entry": "TRUE"})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_SET_GAMEMEMBER", "rqid": 6})

            # First peer leaves -> room still active, no reset push yet
            s1.pending_pushes.clear()
            s2.pending_pushes.clear()
            self.dispatcher.dispatch(s1, {"msgid": "CMD_LEAVE_GAME", "rqid": 7})
            self.assertEqual(s1.pending_pushes, [])
            self.assertEqual(s2.pending_pushes, [])

            # Second peer leaves -> Friendly room MUST push RESULTWAIT before WAITING
            # so OnlineModeTaskLobbyRoomMain (0x140e1e440) runs OnlineModeMultiPlay::Reset() (0x140dd9cb0).
            self.dispatcher.dispatch(s2, {"msgid": "CMD_LEAVE_GAME", "rqid": 6})
            for sess in (s1, s2):
                states = [
                    (p["event"], p["state"])
                    for p in sess.pending_pushes
                    if p["msgid"] == "CMD_WATCH_ROOMSTATE"
                ]
                self.assertEqual(states, [("StateChanged", "RESULTWAIT"), ("StateChanged", "WAITING")])

            rm = self.db.get_room_by_id(room_id)
            assert rm is not None
            self.assertEqual(rm.state, "WAITING")
            self.assertEqual(rm.entries, {})
            self.assertEqual(rm.game_no, 1)

            # MULTI (Team Play) room keeps single WAITING push without extra RESULTWAIT
            rm.is_multi_lobby = True
            self.dispatcher.dispatch(s1, {"msgid": "CMD_ENTRY_GAME", "rqid": 8, "entry": "TRUE"})
            self.dispatcher.dispatch(s2, {"msgid": "CMD_ENTRY_GAME", "rqid": 7, "entry": "TRUE"})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_SET_GAMEMEMBER", "rqid": 9})
            s1.pending_pushes.clear()
            s2.pending_pushes.clear()
            self.dispatcher.dispatch(s1, {"msgid": "CMD_LEAVE_GAME", "rqid": 10})
            self.dispatcher.dispatch(s2, {"msgid": "CMD_LEAVE_GAME", "rqid": 8})
            multi_states = [
                p["state"] for p in s1.pending_pushes if p["msgid"] == "CMD_WATCH_ROOMSTATE"
            ]
            self.assertEqual(multi_states, ["WAITING"])
        finally:
            self.dispatcher.cleanup_session(s1)
            self.dispatcher.cleanup_session(s2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
