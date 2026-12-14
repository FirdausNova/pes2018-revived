"""Unit and end-to-end tests for Quick Match matchmaking, options, and GameRelay check flow."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import ServerTestCase
from pes18_server.config import RESULT_OK
from pes18_server.handlers import ClientSession
from pes18_server.msgpack_codec import packb, unpackb


class TestQuickMatch(ServerTestCase):
    def _login_player(self, peer: str, username: str, pname: str) -> tuple[ClientSession, int]:
        s = ClientSession(peer=peer)
        self.dispatcher._active_sessions[s.peer] = s
        self.dispatcher.dispatch(s, {"msgid": "CMD_LOGIN", "rqid": 1, "username": username})
        pid = self.dispatcher.dispatch(s, {"msgid": "CMD_CREATE_PLAYER", "rqid": 2, "name": pname})["pid"]
        self.dispatcher.dispatch(s, {"msgid": "CMD_SET_CURRENTPLAYER", "rqid": 3, "name": pname})
        return s, pid

    async def test_quickmatch_options_and_team_lists(self) -> None:
        s1, p1 = self._login_player("10.0.1.1:50001", "qm_opt_user", "OptPlayer")
        try:
            opt = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_QUICKMATCHOPTION", "rqid": 4, "pid": p1})
            self.assertEqual(opt["result"], RESULT_OK)
            self.assertEqual(opt["is_pass_level"], "NO")
            self.assertEqual(opt["rating_level"], "RATING_LEVEL_NONE")
            self.assertEqual(opt["ping_level"], "PING_LEVEL_NONE")
            self.assertEqual(opt["team_class"], "TEAM_NONE")
            self.assertEqual(opt["is_league"], "NO")
            self.assertEqual(opt["is_team_power_lv"], "NO")

            r_set = self.dispatcher.dispatch(
                s1,
                {
                    "msgid": "CMD_SET_QUICKMATCHOPTION",
                    "rqid": 5,
                    "pid": p1,
                    "is_pass_level": "YES",
                    "rating_level": "RATING_LEVEL_2",
                    "ping_level": "PING_LEVEL_3",
                    "team_class": "TEAM_SAME",
                    "is_league": "NO",
                    "is_team_power_lv": "YES",
                },
            )
            self.assertEqual(r_set["result"], RESULT_OK)

            opt2 = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_QUICKMATCHOPTION", "rqid": 6, "pid": p1})
            self.assertEqual(opt2["is_pass_level"], "YES")
            self.assertEqual(opt2["rating_level"], "RATING_LEVEL_2")
            self.assertEqual(opt2["ping_level"], "PING_LEVEL_3")
            self.assertEqual(opt2["team_class"], "TEAM_SAME")
            self.assertEqual(opt2["is_team_power_lv"], "YES")

            tlist = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_GAME_TEAM_LIST", "rqid": 7, "pid": p1})
            self.assertEqual(tlist["team_list_num"], 478)
            self.assertEqual(len(tlist["team_list"]), 478)
            teams_by_id = {unpackb(b)["team_id"]: unpackb(b) for b in tlist["team_list"]}
            self.assertEqual(teams_by_id[101]["team_class"], "TEAM_A")
            self.assertEqual(teams_by_id[108]["team_class"], "TEAM_A")

            tlist_a = self.dispatcher.dispatch(
                s1,
                {"msgid": "CMD_GET_GAME_TEAM_LIST", "rqid": 8, "pid": p1, "team_class": "TEAM_A"},
            )
            self.assertEqual(tlist_a["team_list_num"], 29)
            self.assertTrue(all(unpackb(b)["team_class"] == "TEAM_A" for b in tlist_a["team_list"]))

            often = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_OFTEN_USED_TEAM_LIST", "rqid": 9, "pid": p1})
            self.assertEqual(often["used_team_id_list_num"], 0)
            self.assertEqual(often["used_team_id_list"], [])
            self.assertEqual(often["last_used_team_id"], 0x3FFFF)
        finally:
            self.dispatcher.cleanup_session(s1)

    async def test_quickmatch_full_end_to_end_flow(self) -> None:
        s1, p1 = self._login_player("10.0.1.10:50010", "qm_home", "QuickHome")
        s2, p2 = self._login_player("10.0.1.11:50011", "qm_away", "QuickAway")
        try:
            addr1 = packb({"address_family": 1, "sa_data": "ADDR1"})
            addr2 = packb({"address_family": 1, "sa_data": "ADDR2"})
            self.dispatcher.dispatch(
                s1,
                {"msgid": "CMD_SEND_IPANDPORT_NTL", "rqid": 4, "host_addr": addr1, "reflexive_addr": addr1, "ntl_nat_type": 2},
            )
            self.dispatcher.dispatch(
                s2,
                {"msgid": "CMD_SEND_IPANDPORT_NTL", "rqid": 4, "host_addr": addr2, "reflexive_addr": addr2, "ntl_nat_type": 3},
            )

            # P1 starts Quick Match -> queued + receives condition & SEARCHING
            r1 = self.dispatcher.dispatch(
                s1,
                {"msgid": "CMD_START_MATCHING", "rqid": 5, "pid": p1, "matching_type": "OC_QUICK"},
            )
            self.assertEqual(r1["result"], RESULT_OK)
            self.assertEqual([m["msgid"] for m in s1.pending_pushes], ["CMD_WATCH_MATCHING_CONDITION", "CMD_WATCH_MATCHING"])
            self.assertEqual(s1.pending_pushes[1]["matching_state"], "SEARCHING")
            s1.pending_pushes.clear()

            # P2 starts Quick Match -> paired immediately with P1, both receive FINISH
            r2 = self.dispatcher.dispatch(
                s2,
                {"msgid": "CMD_START_MATCHING", "rqid": 5, "pid": p2, "matching_type": "OC_QUICK"},
            )
            self.assertEqual(r2["result"], RESULT_OK)
            self.assertEqual(len(s1.pending_pushes), 1)
            self.assertEqual(len(s2.pending_pushes), 1)

            wm1 = s1.pending_pushes[0]
            wm2 = s2.pending_pushes[0]
            self.assertEqual(wm1["msgid"], "CMD_WATCH_MATCHING")
            self.assertEqual(wm1["matching_state"], "FINISH")
            self.assertEqual(wm1["player_num"], 2)
            self.assertEqual(wm2["matching_state"], "FINISH")

            members = [unpackb(b) for b in wm1["member"]]
            self.assertEqual([m["pid"] for m in members], [p1, p2])
            self.assertEqual([m["is_owner"] for m in members], ["YES", "NO"])
            self.assertEqual([m["side"] for m in members], ["HOME", "AWAY"])
            self.assertEqual(members[0]["host_addr"], addr1)
            self.assertEqual(members[1]["host_addr"], addr2)
            self.assertEqual(members[0]["ntl_nat_type"], 2)
            self.assertEqual(members[1]["ntl_nat_type"], 3)

            # Quick Match virtual room must NOT appear in Friendly Match Lobby 1
            self.assertEqual(self.db.get_rooms_in_lobby(1), [])
            s1.pending_pushes.clear()
            s2.pending_pushes.clear()

            # Both query CMD_GET_GAMERELAY -> P2P
            gr1 = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_GAMERELAY", "rqid": 6, "pid": p1})
            self.assertEqual(gr1["game_sycom"], "P2P")
            self.assertEqual(unpackb(gr1["gamerelay"])["port"], 0)

            # GameRelay check barrier: P1 reports NOERR (waits), P2 reports NOERR -> push NOERR to both
            self.dispatcher.dispatch(
                s1,
                {"msgid": "CMD_SET_GAMERELAY_CHECK_RES", "rqid": 7, "pid": p1, "game_sycom": "P2P", "error_code": "NOERR"},
            )
            self.assertEqual(s1.pending_pushes, [])
            self.assertEqual(s2.pending_pushes, [])

            self.dispatcher.dispatch(
                s2,
                {"msgid": "CMD_SET_GAMERELAY_CHECK_RES", "rqid": 7, "pid": p2, "game_sycom": "P2P", "error_code": "NOERR"},
            )
            self.assertEqual(len(s1.pending_pushes), 1)
            self.assertEqual(len(s2.pending_pushes), 1)
            self.assertEqual(s1.pending_pushes[0]["msgid"], "CMD_WATCH_GAMERELAY_CHECK_RES")
            self.assertEqual(s1.pending_pushes[0]["error_code"], "NOERR")
            self.assertEqual(s2.pending_pushes[0]["error_code"], "NOERR")
            s1.pending_pushes.clear()
            s2.pending_pushes.clear()

            # CMD_SEND_MATCHING_RESULT + owner CMD_SET_GAMEMEMBER (no Friendly-Lobby pushes)
            self.assertEqual(
                self.dispatcher.dispatch(
                    s1,
                    {"msgid": "CMD_SEND_MATCHING_RESULT", "rqid": 8, "pid": p1, "error_code": "NOERR", "game_sycom": "P2P"},
                )["result"],
                RESULT_OK,
            )
            self.assertEqual(
                self.dispatcher.dispatch(s1, {"msgid": "CMD_SET_GAMEMEMBER", "rqid": 9})["result"],
                RESULT_OK,
            )
            self.assertEqual(s1.pending_pushes, [])
            self.assertEqual(s2.pending_pushes, [])

            # Shared match_id, team selection, score, END -> verdict + QUICK_MATCH history + often-used teams
            mid1 = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_MATCHID", "rqid": 10})["match_id"]
            mid2 = self.dispatcher.dispatch(s2, {"msgid": "CMD_GET_MATCHID", "rqid": 10})["match_id"]
            self.assertEqual(mid1, mid2)

            self.dispatcher.dispatch(s1, {"msgid": "CMD_SET_GAMETEAM", "rqid": 11, "home_team_id": 108, "away_team_id": 109})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_ADD_SCORE", "rqid": 12, "goal_side": "HOME", "gtimer": 3000})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_CHANGE_GAMEPHASE", "rqid": 13, "phase": "END", "gtimer": 18000})
            self.dispatcher.dispatch(s2, {"msgid": "CMD_CHANGE_GAMEPHASE", "rqid": 11, "phase": "END", "gtimer": 18000})

            self.assertEqual(len(s1.pending_pushes), 1)
            self.assertEqual(s1.pending_pushes[0]["msgid"], "CMD_WATCH_GAMEADDPOINT")
            self.assertEqual(s1.pending_pushes[0]["winner_side"], "WINNER_HOME")

            hist = self.db.get_match_history(p1, limit=5)
            self.assertEqual(len(hist), 1)
            self.assertEqual(hist[0].match_category, "QUICK_MATCH")

            often1 = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_OFTEN_USED_TEAM_LIST", "rqid": 14, "pid": p1})
            self.assertEqual(often1["used_team_id_list"], [108])
            self.assertEqual(often1["last_used_team_id"], 108)

            # Both leave game -> virtual Quick Match room removed
            self.dispatcher.dispatch(s1, {"msgid": "CMD_LEAVE_GAME", "rqid": 15})
            self.dispatcher.dispatch(s2, {"msgid": "CMD_LEAVE_GAME", "rqid": 12})
            self.assertIsNone(self.db.get_room_for_player(p1))
            self.assertIsNone(self.db.get_room_for_player(p2))
        finally:
            self.dispatcher.cleanup_session(s1)
            self.dispatcher.cleanup_session(s2)

    async def test_quickmatch_cancel_and_disconnect_abort(self) -> None:
        s1, p1 = self._login_player("10.0.1.20:50020", "qm_cancel1", "CancelP1")
        s2, p2 = self._login_player("10.0.1.21:50021", "qm_cancel2", "CancelP2")
        try:
            # Queue then cancel -> must remove from queue AND push CMD_WATCH_MATCHING (CANCEL)
            self.dispatcher.dispatch(s1, {"msgid": "CMD_START_MATCHING", "rqid": 4, "pid": p1, "matching_type": "OC_QUICK"})
            self.assertEqual(len(self.db.matching_queues.get("OC_QUICK", [])), 1)
            s1.pending_pushes.clear()
            self.dispatcher.dispatch(s1, {"msgid": "CMD_CANCEL_MATCHING", "rqid": 5, "pid": p1})
            self.assertEqual(len(self.db.matching_queues.get("OC_QUICK", [])), 0)
            self.assertEqual(len(s1.pending_pushes), 1)
            self.assertEqual(s1.pending_pushes[0]["msgid"], "CMD_WATCH_MATCHING")
            self.assertEqual(s1.pending_pushes[0]["matching_state"], "CANCEL")
            self.assertEqual(s1.pending_pushes[0]["player_num"], 0)
            s1.pending_pushes.clear()

            # Match two players, then P1 disconnects before relay check completes -> P2 gets ER_CONNECT
            self.dispatcher.dispatch(s1, {"msgid": "CMD_START_MATCHING", "rqid": 6, "pid": p1, "matching_type": "OC_QUICK"})
            self.dispatcher.dispatch(s2, {"msgid": "CMD_START_MATCHING", "rqid": 4, "pid": p2, "matching_type": "OC_QUICK"})
            s1.pending_pushes.clear()
            s2.pending_pushes.clear()

            self.dispatcher.cleanup_session(s1)
            self.assertEqual(len(s2.pending_pushes), 1)
            self.assertEqual(s2.pending_pushes[0]["msgid"], "CMD_WATCH_GAMERELAY_CHECK_RES")
            self.assertEqual(s2.pending_pushes[0]["error_code"], "ER_CONNECT")
        finally:
            self.dispatcher.cleanup_session(s1)
            self.dispatcher.cleanup_session(s2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
