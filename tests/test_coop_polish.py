"""Tests for Online Co-op Full-Time verdicts, Clan stats/rankings, idempotent XP, and myClub CO-OP."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import ServerTestCase
from pes18_server.config import RESULT_OK
from pes18_server.handlers import ClientSession
from pes18_server.msgpack_codec import packb, unpackb


class TestCoopPolish(ServerTestCase):
    def _login_player(self, peer: str, username: str, pname: str) -> tuple[ClientSession, int]:
        s = ClientSession(peer=peer)
        self.dispatcher._active_sessions[s.peer] = s
        self.dispatcher.dispatch(s, {"msgid": "CMD_LOGIN", "rqid": 1, "username": username})
        pid = self.dispatcher.dispatch(s, {"msgid": "CMD_CREATE_PLAYER", "rqid": 2, "name": pname})["pid"]
        self.dispatcher.dispatch(s, {"msgid": "CMD_SET_CURRENTPLAYER", "rqid": 3, "name": pname})
        return s, pid

    async def test_clan_match_fulltime_stats_idempotent_xp_and_http_rankings(self) -> None:
        s1, p1 = self._login_player("10.0.4.1:50301", "cp_own", "CpOwn")
        s2, p2 = self._login_player("10.0.4.2:50302", "cp_mem", "CpMem")
        try:
            # Verify CLAN_RANKING URLs are advertised in CMD_GET_URLLIST
            urls = {unpackb(u)["type"]: unpackb(u)["url"] for u in self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_URLLIST", "rqid": 4})["ulist"]}
            self.assertIn("CLAN_RANKING", urls)
            self.assertIn("CLAN_RANKING_BYID", urls)

            # Create two clans so rankings order is verifiable
            self.assertEqual(
                self.dispatcher.dispatch(s1, {"msgid": "CMD_CREATE_CLAN", "rqid": 5, "clan_name": "GarudaOne"})["result"],
                RESULT_OK,
            )
            self.assertEqual(
                self.dispatcher.dispatch(s2, {"msgid": "CMD_CREATE_CLAN", "rqid": 4, "clan_name": "GarudaTwo"})["result"],
                RESULT_OK,
            )

            # P1 creates Clan Match Room, P2 joins, start VS COM
            rid = self.dispatcher.dispatch(s1, {"msgid": "CMD_CREATEJOIN_COOP_ROOM", "rqid": 6})["room_id"]
            self.dispatcher.dispatch(s2, {"msgid": "CMD_JOIN_COOP_ROOM", "rqid": 5, "room_id": rid})
            self.dispatcher.dispatch(
                s1, {"msgid": "CMD_START_COOP_VSCOM_OPPONENT", "rqid": 7, "my_team_id": 101, "vs_team_id": 108, "owner_pid": p1}
            )
            mid1 = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_MATCHID", "rqid": 8})["match_id"]
            self.assertEqual(mid1, str(200000 + rid * 100))

            # Record 3-1 score (deduplicated across both clients) & reach END on both players
            for gtimer, side in ((10, "HOME"), (25, "HOME"), (40, "AWAY"), (75, "HOME")):
                self.dispatcher.dispatch(s1, {"msgid": "CMD_ADD_SCORE", "rqid": 9, "goal_side": side, "gtimer": gtimer})
                self.dispatcher.dispatch(s2, {"msgid": "CMD_ADD_SCORE", "rqid": 6, "goal_side": side, "gtimer": gtimer})
            s1.pending_pushes.clear()
            s2.pending_pushes.clear()

            # P1 reaches END -> waits for P2
            self.dispatcher.dispatch(s1, {"msgid": "CMD_CHANGE_GAMEPHASE", "rqid": 10, "phase": "END", "gtimer": 90})
            self.assertEqual(s1.pending_pushes, [])

            # P2 reaches END -> both receive CMD_WATCH_GAMEADDPOINT with both teammates on HOME
            self.dispatcher.dispatch(s2, {"msgid": "CMD_CHANGE_GAMEPHASE", "rqid": 7, "phase": "END", "gtimer": 90})
            self.assertEqual(s1.pending_pushes[-1]["msgid"], "CMD_WATCH_GAMEADDPOINT")
            self.assertEqual(s1.pending_pushes[-1]["winner_side"], "WINNER_HOME")
            self.assertEqual(s2.pending_pushes[-1]["msgid"], "CMD_WATCH_GAMEADDPOINT")
            sides = [unpackb(pl)["side"] for pl in s1.pending_pushes[-1]["player_list"]]
            self.assertEqual(sides, ["HOME", "HOME"])

            # Clan info reflects real persisted ONLINE stats (1W, 3GF, 1GA, rating=25)
            cinfo = unpackb(self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_CLAN_INFO", "rqid": 11, "owner_pid": p1})["clan_info"])
            st_on = unpackb(cinfo["clan_stats_online"])
            self.assertEqual(st_on["current_rating"], 25)
            self.assertEqual(st_on["season_win_count"], 1)
            sm = unpackb(st_on["season_match_stats"])
            self.assertEqual((sm["match_count"], sm["win_count"], sm["goal"], sm["lost_goal"]), (1, 1, 3, 1))
            self.assertEqual(unpackb(unpackb(cinfo["clan_stats_myclub"])["season_match_stats"])["match_count"], 0)

            # CMD_GET_COOP_LEVEL_RESULT uses status='FINISHED' and is idempotent across both teammates
            lvl1 = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_COOP_LEVEL_RESULT", "rqid": 12, "match_id": mid1})
            lvl2 = self.dispatcher.dispatch(s2, {"msgid": "CMD_GET_COOP_LEVEL_RESULT", "rqid": 8, "match_id": mid1})
            u1_a = unpackb(lvl1["coop_level_user_list"][0])
            u1_b = unpackb(lvl2["coop_level_user_list"][0])
            self.assertEqual(u1_a["status"], "FINISHED")
            self.assertEqual((u1_a["before_point"], u1_a["after_point"]), (0, 250))
            self.assertEqual((u1_b["before_point"], u1_b["after_point"]), (0, 250))
            self.assertEqual(self.db.get_or_create_coop_profile(p1)["coop_level_point"], 250)

            # HTTP CLAN_RANKING returns GarudaOne at rank #1 (rating 25) above GarudaTwo (rating 0)
            status, ctype, raw = self.http._handle_clan_ranking({"rqid": "1", "urltype": "CLAN_RANKING", "is_myclub": "NO"})
            self.assertEqual(status, 200)
            self.assertEqual(ctype, "application/json")
            body = json.loads(raw.decode("utf-8"))
            self.assertEqual(body["result"], RESULT_OK)
            self.assertEqual(body["clan_ranking_num"], 2)
            self.assertEqual(body["clan_ranking"][0]["rank"], 1)
            self.assertEqual(body["clan_ranking"][0]["rating"], 25)
            self.assertEqual(body["clan_ranking"][0]["basic_settings"]["clan_name"], "GarudaOne")
            self.assertEqual(body["clan_ranking"][0]["match_stats"]["win_count"], 1)

            # BYID lookup returns only the requested clan owner
            _, _, raw_byid = self.http._handle_clan_ranking(
                {"rqid": "2", "urltype": "CLAN_RANKING_BYID", "np_account_id": str(p2), "is_myclub": "NO"}
            )
            byid = json.loads(raw_byid.decode("utf-8"))
            self.assertEqual(byid["clan_ranking_num"], 1)
            self.assertEqual(byid["clan_ranking"][0]["rank"], 2)
            self.assertEqual(byid["clan_ranking"][0]["basic_settings"]["clan_name"], "GarudaTwo")

            # Return to room increments game_no -> rematch produces distinct match_id
            self.dispatcher.dispatch(s1, {"msgid": "CMD_RETURN_COOP_ROOM", "rqid": 13})
            mid2 = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_MATCHID", "rqid": 14})["match_id"]
            self.assertEqual(mid2, str(200000 + rid * 100 + 1))

            # myClub CO-OP VS COM pushes real 18-man myClub squad (raw 528B gameplan) and records clan_stats_myclub
            s1.pending_pushes.clear()
            self.dispatcher.dispatch(
                s1,
                {
                    "msgid": "CMD_START_COOP_VSCOM_OPPONENT",
                    "rqid": 15,
                    "is_myclub_mode": "YES",
                    "my_team_id": 0x3FFFF,
                    "vs_team_id": 108,
                    "owner_pid": p1,
                },
            )
            vs_push = s1.pending_pushes[-1]
            self.assertEqual(vs_push["msgid"], "CMD_WATCH_COOP_VSCOM_OPPONENT")
            mc_team = unpackb(vs_push["my_team"])
            mc_td = unpackb(mc_team["team_data"])
            self.assertEqual(mc_td["member_num"], 18)
            self.assertLessEqual(mc_td["gameplan_data_size"], 528)

            self.dispatcher.dispatch(s1, {"msgid": "CMD_ADD_SCORE", "rqid": 16, "goal_side": "HOME", "gtimer": 30})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_CHANGE_GAMEPHASE", "rqid": 17, "phase": "END", "gtimer": 90})
            self.dispatcher.dispatch(s2, {"msgid": "CMD_CHANGE_GAMEPHASE", "rqid": 9, "phase": "END", "gtimer": 90})
            cinfo2 = unpackb(self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_CLAN_INFO", "rqid": 18, "owner_pid": p1})["clan_info"])
            mc_sm = unpackb(unpackb(cinfo2["clan_stats_myclub"])["season_match_stats"])
            self.assertEqual((mc_sm["match_count"], mc_sm["win_count"], mc_sm["goal"]), (1, 1, 1))
        finally:
            self.dispatcher.cleanup_session(s1)
            self.dispatcher.cleanup_session(s2)

    async def test_myclub_coop_all_member_list_exact_18n_and_elected_squad_flow(self) -> None:
        """Regression test for PES 2018 sub_140F0DBE0 crash when coop_memberlist_num != 18/36/54."""
        s1, p1 = self._login_player("10.0.4.3:50303", "mc_host", "McHost")
        s2, p2 = self._login_player("10.0.4.4:50304", "mc_guest", "McGuest")
        s3, p3 = self._login_player("10.0.4.5:50305", "mc_third", "McThird")
        try:
            # All 3 players get overlapping starter myClub squads (same STARTER_GK_IDS / STARTER_OUTFIELD_IDS)
            for pid in (p1, p2, p3):
                self.db.ensure_myclub_profile(pid)

            rid = self.dispatcher.dispatch(s1, {"msgid": "CMD_CREATEJOIN_COOP_ROOM", "rqid": 4})["room_id"]
            self.dispatcher.dispatch(s2, {"msgid": "CMD_JOIN_COOP_ROOM", "rqid": 4, "room_id": rid})

            # 2-player myClub CO-OP MUST return EXACTLY 36 entries (18 for p1 + 18 for p2),
            # with explicit pid per item and empty parameters (NOT deduplicated across teammates!).
            res2 = self.dispatcher.dispatch(
                s1,
                {"msgid": "CMD_GET_MYCLUB_ALL_COOP_MEMBER_LIST", "rqid": 5, "coop_player_list": [p1, p2, 0]},
            )
            self.assertEqual(res2["coop_memberlist_num"], 36)
            self.assertEqual(len(res2["coop_memberlist"]), 36)
            items2 = [unpackb(b) for b in res2["coop_memberlist"]]
            self.assertEqual([it["pid"] for it in items2[:18]], [p1] * 18)
            self.assertEqual([it["pid"] for it in items2[18:36]], [p2] * 18)
            self.assertEqual(len({it["gameplayer_id"] for it in items2[:18]}), 18)
            self.assertEqual(len({it["gameplayer_id"] for it in items2[18:36]}), 18)
            self.assertTrue(all(it["parameters"] == "" for it in items2))

            # 3-player myClub CO-OP MUST return EXACTLY 54 entries (18 * 3)
            self.dispatcher.dispatch(s3, {"msgid": "CMD_JOIN_COOP_ROOM", "rqid": 4, "room_id": rid})
            res3 = self.dispatcher.dispatch(
                s1,
                {"msgid": "CMD_GET_MYCLUB_ALL_COOP_MEMBER_LIST", "rqid": 6, "coop_player_list": [p1, p2, p3]},
            )
            self.assertEqual(res3["coop_memberlist_num"], 54)
            self.assertEqual(len(res3["coop_memberlist"]), 54)

            # Host runs local election (sub_140F0DBE0) and uploads 18 elected players via CMD_SET_MYCLUB_COOP_MEMBER_LIST
            # with PES 2018's literal "NotImplement" placeholder in parameters
            elected_upload = []
            for idx in range(9):
                elected_upload.append(packb({"pid": p1, "gameplayer_id": items2[idx]["gameplayer_id"], "parameters": "NotImplement"}))
                elected_upload.append(packb({"pid": p2, "gameplayer_id": items2[18 + 9 + idx]["gameplayer_id"], "parameters": "NotImplement"}))
            set_res = self.dispatcher.dispatch(
                s1,
                {
                    "msgid": "CMD_SET_MYCLUB_COOP_MEMBER_LIST",
                    "rqid": 7,
                    "member_list": elected_upload,
                    "member_list_num": 18,
                },
            )
            self.assertEqual(set_res["result"], RESULT_OK)

            # Both host and guest call CMD_GET_MYCLUB_CONFIRM_COOP_SQUAD -> get exact 18 elected players,
            # sanitized parameters (""), and per-viewer elected_myplayerlist (9 each)!
            conf1 = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_MYCLUB_CONFIRM_COOP_SQUAD", "rqid": 8})
            conf2 = self.dispatcher.dispatch(s2, {"msgid": "CMD_GET_MYCLUB_CONFIRM_COOP_SQUAD", "rqid": 5})
            self.assertEqual(conf1["elected_myplayerlist_num"], 9)
            self.assertEqual(conf2["elected_myplayerlist_num"], 9)
            self.assertEqual(len(conf1["all_elected_playerlist"]), 18)
            td1 = unpackb(unpackb(conf1["my_team"])["team_data"])
            self.assertEqual(td1["member_num"], 18)
            for m in td1["member_list"]:
                p_str = unpackb(m)["parameters"]
                self.assertNotEqual(p_str, "NotImplement")
                vals = [int(x) for x in p_str.split(",")]
                self.assertEqual(len(vals), 94)
                self.assertGreaterEqual(vals[44], 150)  # height cm (no Slenderman)
                self.assertGreaterEqual(vals[45], 40)   # weight kg
                self.assertGreaterEqual(vals[14], 40)   # abilities >= 40 (no OVR 40 bug)
        finally:
            self.dispatcher.cleanup_session(s1)
            self.dispatcher.cleanup_session(s2)
            self.dispatcher.cleanup_session(s3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
