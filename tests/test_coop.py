"""Unit and end-to-end tests for Online Co-op clans, rooms, matchmaking, vsCOM, and XP."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import ServerTestCase
from pes18_server.config import RESULT_OK
from pes18_server.handlers import ClientSession
from pes18_server.msgpack_codec import packb, unpackb


class TestOnlineCoop(ServerTestCase):
    def _login_player(self, peer: str, username: str, pname: str) -> tuple[ClientSession, int]:
        s = ClientSession(peer=peer)
        self.dispatcher._active_sessions[s.peer] = s
        self.dispatcher.dispatch(s, {"msgid": "CMD_LOGIN", "rqid": 1, "username": username})
        pid = self.dispatcher.dispatch(s, {"msgid": "CMD_CREATE_PLAYER", "rqid": 2, "name": pname})["pid"]
        self.dispatcher.dispatch(s, {"msgid": "CMD_SET_CURRENTPLAYER", "rqid": 3, "name": pname})
        return s, pid

    async def test_coop_menu_profile_clans_and_room_lifecycle(self) -> None:
        s1, p1 = self._login_player("10.0.3.1:50201", "coop_owner", "CoopOwner")
        s2, p2 = self._login_player("10.0.3.2:50202", "coop_mate", "CoopMate")
        try:
            menu = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_COOP_MAINMENU_INFO", "rqid": 4, "pid": p1})
            self.assertEqual(menu["result"], RESULT_OK)
            self.assertEqual(menu["is_coop_banned"], "NO")
            self.assertEqual(menu["is_exist_owner_clan"], "NO")

            # Create Clan -> verify menu & clan list reflect it
            self.assertEqual(
                self.dispatcher.dispatch(s1, {"msgid": "CMD_CREATE_CLAN", "rqid": 5, "clan_name": "GarudaFC"})["result"],
                RESULT_OK,
            )
            menu2 = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_COOP_MAINMENU_INFO", "rqid": 6, "pid": p1})
            self.assertEqual(menu2["is_exist_owner_clan"], "YES")
            clist = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_CLAN_LIST", "rqid": 7, "pid": p1})
            self.assertEqual(clist["clan_list_num"], 1)
            cinfo = unpackb(clist["clan_list"][0])
            self.assertEqual(unpackb(cinfo["basic_settings"])["clan_name"], "GarudaFC")

            # Create Co-op Room -> visible in CMD_GET_COOP_ROOMLIST -> P2 joins -> P1 receives member UPDATE
            cr = self.dispatcher.dispatch(
                s1,
                {
                    "msgid": "CMD_CREATEJOIN_COOP_ROOM",
                    "rqid": 8,
                    "basic_settings": packb({"room_name": "Squad1", "is_com_match": "YES"}),
                    "match_settings": packb({"user_team_id": 101, "enemy_team_id": 108, "cpu_level": "NORMAL"}),
                },
            )
            self.assertEqual(cr["result"], RESULT_OK)
            rid = cr["room_id"]

            rlist = self.dispatcher.dispatch(s2, {"msgid": "CMD_GET_COOP_ROOMLIST", "rqid": 4})
            self.assertEqual(rlist["room_list_num"], 1)
            rm_entry = unpackb(rlist["room_list"][0])
            self.assertEqual(unpackb(rm_entry["basic_settings"])["room_name"], "Squad1")

            self.dispatcher.dispatch(s1, {"msgid": "CMD_REQWATCHL_COOP_ROOM_MEMBER", "rqid": 9, "room_id": rid})
            s1.pending_pushes.clear()

            j = self.dispatcher.dispatch(s2, {"msgid": "CMD_JOIN_COOP_ROOM", "rqid": 5, "room_id": rid})
            self.assertEqual(j["result"], RESULT_OK)
            self.assertEqual(len(s1.pending_pushes), 1)
            self.assertEqual(s1.pending_pushes[0]["msgid"], "CMD_REQWATCHL_COOP_ROOM_MEMBER")
            self.assertEqual(s1.pending_pushes[0]["list_num"], 2)
            s1.pending_pushes.clear()

            # Ready + transition to matching + vsCOM opponent push
            self.dispatcher.dispatch(s2, {"msgid": "CMD_SET_COOP_MATCH_READY", "rqid": 6, "room_id": rid, "is_ready": "YES"})
            s1.pending_pushes.clear()
            s2.pending_pushes.clear()
            self.dispatcher.dispatch(s1, {"msgid": "CMD_SET_COOP_ROOM_TO_MATCHING", "rqid": 10, "room_id": rid})
            self.assertEqual(s1.pending_pushes[0]["msgid"], "CMD_WATCH_COOP_ROOM_TO_MATCHING_MEMBER")
            self.assertEqual(s1.pending_pushes[0]["player_index_list"], [0, 1])
            s1.pending_pushes.clear()
            s2.pending_pushes.clear()

            self.dispatcher.dispatch(
                s1,
                {"msgid": "CMD_START_COOP_VSCOM_OPPONENT", "rqid": 11, "my_team_id": 101, "vs_team_id": 108, "owner_pid": p1},
            )
            self.assertEqual(s1.pending_pushes[0]["msgid"], "CMD_WATCH_COOP_VSCOM_OPPONENT")
            self.assertEqual(s2.pending_pushes[0]["msgid"], "CMD_WATCH_COOP_VSCOM_OPPONENT")
            com_team = unpackb(s1.pending_pushes[0]["com_team"])
            self.assertEqual(com_team["base_team_id"], 108)
            self.assertEqual(com_team["pid"], 0xFFFFFFFF)
            self.assertEqual(com_team["team_name_commentary_id"], 0xFFFF)

            # Sentinel 0x3FFFF (262143) team IDs from Casual Match must be replaced with valid clubs
            s1.pending_pushes.clear()
            s2.pending_pushes.clear()
            self.dispatcher.dispatch(
                s1,
                {"msgid": "CMD_START_COOP_VSCOM_OPPONENT", "rqid": 12, "my_team_id": 0x3FFFF, "vs_team_id": 0x3FFFF, "owner_pid": p1},
            )
            my_team_s = unpackb(s1.pending_pushes[0]["my_team"])
            com_team_s = unpackb(s1.pending_pushes[0]["com_team"])
            self.assertTrue(0 < my_team_s["base_team_id"] < 0x3FFFF)
            self.assertTrue(0 < com_team_s["base_team_id"] < 0x3FFFF)
            self.assertNotEqual(my_team_s["base_team_id"], com_team_s["base_team_id"])
            self.assertEqual(com_team_s["pid"], 0xFFFFFFFF)

            # Co-op CMD_GET_GAMERELAY must return MODE_CS ("SC") + GameRelay endpoint
            gr = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_GAMERELAY", "rqid": 13, "pid": p1})
            self.assertEqual(gr["game_sycom"], "SC")
            gr_info = unpackb(gr["gamerelay"])
            self.assertEqual(gr_info["ip_addr"], self.cfg.public_host)
            self.assertEqual(gr_info["port"], self.cfg.gamerelay_udp_port)
            self.assertGreater(gr_info["grid"], 0)

            # Post-match Co-op level XP & profile update
            lvl = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_COOP_LEVEL_RESULT", "rqid": 12, "match_id": "100101"})
            self.assertEqual(len(lvl["coop_level_user_list"]), 2)
            self.assertEqual(unpackb(lvl["coop_level_user_list"][0])["after_point"], 250)

            # Owner leaves -> P2 receives CMD_WATCH_BREAKUP_COOP_ROOM
            s2.pending_pushes.clear()
            self.dispatcher.dispatch(s1, {"msgid": "CMD_LEAVE_COOP_ROOM", "rqid": 13, "room_id": rid})
            self.assertEqual(s2.pending_pushes[0]["msgid"], "CMD_WATCH_BREAKUP_COOP_ROOM")
            self.assertEqual(self.db.coop_rooms, {})
        finally:
            self.dispatcher.cleanup_session(s1)
            self.dispatcher.cleanup_session(s2)

    async def test_coop_group_and_match_matching_and_cancel(self) -> None:
        s1, p1 = self._login_player("10.0.3.10:50210", "coop_m1", "CoopM1")
        s2, p2 = self._login_player("10.0.3.11:50211", "coop_m2", "CoopM2")
        try:
            # Group matching cancel pushes CANCEL
            self.dispatcher.dispatch(s1, {"msgid": "CMD_START_COOP_GROUP_MATCHING", "rqid": 4, "matching_type": "COOP_CASUAL"})
            self.assertEqual(s1.pending_pushes[-1]["matching_state"], "SEARCHING")
            s1.pending_pushes.clear()
            self.dispatcher.dispatch(s1, {"msgid": "CMD_CANCEL_COOP_GROUP_MATCHING", "rqid": 5})
            self.assertEqual(s1.pending_pushes[-1]["msgid"], "CMD_WATCH_COOP_GROUP_MATCHING")
            self.assertEqual(s1.pending_pushes[-1]["matching_state"], "CANCEL")
            s1.pending_pushes.clear()

            # Group matching pairs P1 + P2 (with GUEST_NONE so neither is treated as a platform guest)
            self.dispatcher.dispatch(s1, {"msgid": "CMD_START_COOP_GROUP_MATCHING", "rqid": 6, "matching_type": "ONLINE_VSCOM_COOP"})
            s1.pending_pushes.clear()
            self.dispatcher.dispatch(s2, {"msgid": "CMD_START_COOP_GROUP_MATCHING", "rqid": 4, "matching_type": "ONLINE_VSCOM_COOP"})
            self.assertEqual(s1.pending_pushes[-1]["matching_state"], "FINISH")
            self.assertEqual(s1.pending_pushes[-1]["member_list_num"], 2)
            self.assertEqual(unpackb(s1.pending_pushes[-1]["member_list"][0])["guest_kind"], "GUEST_NONE")
            self.assertEqual(unpackb(s1.pending_pushes[-1]["member_list"][1])["guest_kind"], "GUEST_NONE")
            self.assertIsNotNone(self.db.get_room_for_player(p1))
            self.assertEqual(s2.pending_pushes[-1]["matching_state"], "FINISH")
            s1.pending_pushes.clear()
            s2.pending_pushes.clear()

            # Co-op match matching cancel + 2-group pair (creates virtual room for GameRelay)
            self.dispatcher.dispatch(s1, {"msgid": "CMD_START_COOP_MATCHING", "rqid": 7, "matching_type": "COOP_MATCH", "use_team_id": 101})
            self.assertEqual(s1.pending_pushes[-1]["matching_state"], "SEARCHING")
            s1.pending_pushes.clear()
            self.dispatcher.dispatch(s1, {"msgid": "CMD_CANCEL_COOP_MATCHING", "rqid": 8})
            self.assertEqual(s1.pending_pushes[-1]["matching_state"], "CANCEL")
            s1.pending_pushes.clear()

            self.dispatcher.dispatch(s1, {"msgid": "CMD_START_COOP_MATCHING", "rqid": 9, "matching_type": "COOP_MATCH", "use_team_id": 101})
            s1.pending_pushes.clear()
            self.dispatcher.dispatch(s2, {"msgid": "CMD_START_COOP_MATCHING", "rqid": 5, "matching_type": "COOP_MATCH", "use_team_id": 108})
            self.assertEqual(s1.pending_pushes[-1]["msgid"], "CMD_WATCH_COOP_MATCHING")
            self.assertEqual(s1.pending_pushes[-1]["matching_state"], "FINISH")
            self.assertEqual(s1.pending_pushes[-1]["group_list_num"], 2)
            self.assertEqual(s2.pending_pushes[-1]["matching_state"], "FINISH")

            # Co-op CMD_GET_GAMERELAY must stay on SC even after CMD_LEAVE_ROOM retry, and revert to P2P on 1v1 lobby/QM
            self.dispatcher.dispatch(s1, {"msgid": "CMD_LEAVE_ROOM", "rqid": 10})
            gr_retry = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_GAMERELAY", "rqid": 11})
            self.assertEqual(gr_retry["game_sycom"], "SC")
            self.dispatcher.dispatch(s1, {"msgid": "CMD_JOIN_LOBBY", "rqid": 12, "lobby_id": 1})
            gr_1v1 = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_GAMERELAY", "rqid": 13})
            self.assertEqual(gr_1v1["game_sycom"], "P2P")
        finally:
            self.dispatcher.cleanup_session(s1)
            self.dispatcher.cleanup_session(s2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
