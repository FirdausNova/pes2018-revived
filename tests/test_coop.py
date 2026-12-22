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

            # Sentinel 0x3FFFF (262143) team IDs from Casual Match must randomize distinct top clubs (never hardcoded 101/108)
            from pes18_server.handlers.coop_matching import _COOP_TOP_CLUBS

            seen_pairs: set[tuple[int, int]] = set()
            for idx in range(8):
                s1.pending_pushes.clear()
                s2.pending_pushes.clear()
                self.dispatcher.dispatch(
                    s1,
                    {"msgid": "CMD_START_COOP_VSCOM_OPPONENT", "rqid": 12 + idx, "my_team_id": 0x3FFFF, "vs_team_id": 0x3FFFF, "owner_pid": p1},
                )
                my_team_s = unpackb(s1.pending_pushes[0]["my_team"])
                com_team_s = unpackb(s1.pending_pushes[0]["com_team"])
                self.assertIn(my_team_s["base_team_id"], _COOP_TOP_CLUBS)
                self.assertIn(com_team_s["base_team_id"], _COOP_TOP_CLUBS)
                self.assertNotEqual(my_team_s["base_team_id"], com_team_s["base_team_id"])
                self.assertEqual(com_team_s["pid"], 0xFFFFFFFF)
                seen_pairs.add((my_team_s["base_team_id"], com_team_s["base_team_id"]))
            self.assertGreater(len(seen_pairs), 1)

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

    async def test_coop_gamerelay_check_res_solo_and_multiplayer_and_startgame(self) -> None:
        s1, p1 = self._login_player("10.0.3.20:50220", "coop_g1", "CoopG1")
        s2, p2 = self._login_player("10.0.3.21:50221", "coop_g2", "CoopG2")
        try:
            # 2-player Clan Match VS COM: check_res must wait for BOTH Co-op room members before pushing NOERR
            rid = self.dispatcher.dispatch(s1, {"msgid": "CMD_CREATEJOIN_COOP_ROOM", "rqid": 4})["room_id"]
            self.dispatcher.dispatch(s2, {"msgid": "CMD_JOIN_COOP_ROOM", "rqid": 4, "room_id": rid})
            self.dispatcher.dispatch(
                s1, {"msgid": "CMD_START_COOP_VSCOM_OPPONENT", "rqid": 5, "my_team_id": 101, "vs_team_id": 108, "owner_pid": p1}
            )
            rm = self.db.get_coop_room_by_id(rid)
            assert rm is not None
            self.assertEqual(rm.is_game, "YES")
            s1.pending_pushes.clear()
            s2.pending_pushes.clear()

            # P1 reports NOERR -> must NOT push prematurely while P2 is still checking
            self.dispatcher.dispatch(
                s1, {"msgid": "CMD_SET_GAMERELAY_CHECK_RES", "rqid": 6, "pid": p1, "game_sycom": "SC", "error_code": "NOERR"}
            )
            self.assertEqual(s1.pending_pushes, [])
            self.assertEqual(s2.pending_pushes, [])

            # P2 reports NOERR -> BOTH P1 and P2 receive CMD_WATCH_GAMERELAY_CHECK_RES(NOERR)
            self.dispatcher.dispatch(
                s2, {"msgid": "CMD_SET_GAMERELAY_CHECK_RES", "rqid": 5, "pid": p2, "game_sycom": "SC", "error_code": "NOERR"}
            )
            self.assertEqual(s1.pending_pushes[-1]["msgid"], "CMD_WATCH_GAMERELAY_CHECK_RES")
            self.assertEqual(s1.pending_pushes[-1]["error_code"], "NOERR")
            self.assertEqual(s2.pending_pushes[-1]["msgid"], "CMD_WATCH_GAMERELAY_CHECK_RES")
            self.assertEqual(s2.pending_pushes[-1]["error_code"], "NOERR")

            # Post-NOERR OnlineModeTaskCoopStartGame sequence
            for cmd in ("CMD_SEND_MATCHING_RESULT", "CMD_SET_GAMEMEMBER", "CMD_SET_GAMEMEMBERENV", "CMD_SET_GAMETEAM"):
                self.assertEqual(self.dispatcher.dispatch(s1, {"msgid": cmd, "rqid": 7})["result"], RESULT_OK)
            mid_resp = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_MATCHID", "rqid": 8})
            self.assertEqual(mid_resp["match_id"], str(200000 + rid * 100))
            mdata = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_COOP_MATCH_DATA", "rqid": 9})
            self.assertEqual(mdata["result"], RESULT_OK)
            self.dispatcher.dispatch(s1, {"msgid": "CMD_LEAVE_GAME", "rqid": 10})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_RETURN_COOP_ROOM", "rqid": 11})
            self.assertEqual(rm.is_game, "NO")

            # 1-player Solo Co-op VS COM (1P + 2 COM vs COM): single member check_res pushes NOERR immediately
            self.dispatcher.dispatch(s2, {"msgid": "CMD_LEAVE_COOP_ROOM", "rqid": 6, "room_id": rid})
            s1.pending_pushes.clear()
            self.dispatcher.dispatch(
                s1, {"msgid": "CMD_SET_GAMERELAY_CHECK_RES", "rqid": 12, "pid": p1, "game_sycom": "SC", "error_code": "NOERR"}
            )
            self.assertEqual(s1.pending_pushes[-1]["msgid"], "CMD_WATCH_GAMERELAY_CHECK_RES")
            self.assertEqual(s1.pending_pushes[-1]["error_code"], "NOERR")
        finally:
            self.dispatcher.cleanup_session(s1)
            self.dispatcher.cleanup_session(s2)

    async def test_clan_invite_entry_expel_and_myclub_coop_squad(self) -> None:
        s1, p1 = self._login_player("10.0.3.30:50230", "clan_own", "ClanOwn")
        s2, p2 = self._login_player("10.0.3.31:50231", "clan_mem", "ClanMem")
        try:
            self.assertEqual(
                self.dispatcher.dispatch(s1, {"msgid": "CMD_CREATE_CLAN", "rqid": 4, "clan_name": "Nusantara"})["result"],
                RESULT_OK,
            )
            # Invite flow: P1 invites P2 -> P2 sees request, P1 sees pending -> P2 accepts -> both in clan
            self.assertEqual(
                self.dispatcher.dispatch(s1, {"msgid": "CMD_INVITE_CLAN", "rqid": 5, "target_pid": p2})["result"],
                RESULT_OK,
            )
            self.assertEqual(
                self.dispatcher.dispatch(s2, {"msgid": "CMD_GET_COOP_MAINMENU_INFO", "rqid": 4})["is_exist_new_request"],
                "YES",
            )
            self.assertEqual(
                self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_COOP_MAINMENU_INFO", "rqid": 6})["is_exist_new_pending"],
                "YES",
            )
            reqs = self.dispatcher.dispatch(s2, {"msgid": "CMD_GET_CLAN_REQUEST_LIST", "rqid": 5})
            self.assertEqual(reqs["request_info_list_num"], 1)
            entry = unpackb(reqs["request_info_list"][0])
            self.assertEqual(entry["applicant_clan_name"], "Nusantara")
            self.assertEqual(unpackb(entry["appliciant_user_id"])["pid"], p1)
            pends = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_CLAN_PENDING_LIST", "rqid": 7})
            self.assertEqual(pends["pending_info_list_num"], 1)

            self.assertEqual(
                self.dispatcher.dispatch(s2, {"msgid": "CMD_ACCEPT_CLAN_INVITE", "rqid": 6, "target_pid": p1})["result"],
                RESULT_OK,
            )
            # Sender (P1) receives status='ACCEPT' in PENDING_LIST until confirmed via CMD_CONFIRM_CLAN_REQUEST
            pends_acc = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_CLAN_PENDING_LIST", "rqid": 70})
            self.assertEqual(pends_acc["pending_info_list_num"], 1)
            self.assertEqual(unpackb(pends_acc["pending_info_list"][0])["status"], "ACCEPT")
            self.dispatcher.dispatch(
                s1, {"msgid": "CMD_CONFIRM_CLAN_REQUEST", "rqid": 71, "request_list": pends_acc["pending_info_list"]}
            )
            self.assertEqual(
                self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_CLAN_PENDING_LIST", "rqid": 72})["pending_info_list_num"], 0
            )
            clist = self.dispatcher.dispatch(s2, {"msgid": "CMD_GET_CLAN_LIST", "rqid": 7})
            self.assertEqual(clist["clan_list_num"], 1)
            self.assertEqual(unpackb(clist["clan_list"][0])["clan_member_num"], 2)

            # Expel + Entry request + Accept entry
            self.dispatcher.dispatch(s1, {"msgid": "CMD_EXPEL_CLAN_MEMBER", "rqid": 8, "target_pid": p2})
            self.assertEqual(self.dispatcher.dispatch(s2, {"msgid": "CMD_GET_CLAN_LIST", "rqid": 8})["clan_list_num"], 0)
            self.dispatcher.dispatch(s2, {"msgid": "CMD_ENTRY_CLAN", "rqid": 9, "target_pid": p1})
            self.assertEqual(
                self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_CLAN_REQUEST_LIST", "rqid": 9})["request_info_list_num"], 1
            )
            self.dispatcher.dispatch(s1, {"msgid": "CMD_ACCEPT_CLAN_ENTRY", "rqid": 10, "target_pid": p2})
            self.assertEqual(self.dispatcher.dispatch(s2, {"msgid": "CMD_GET_CLAN_LIST", "rqid": 10})["clan_list_num"], 1)

            # myClub CO-OP 3-command squad assembly flow
            rid = self.dispatcher.dispatch(s1, {"msgid": "CMD_CREATEJOIN_COOP_ROOM", "rqid": 11})["room_id"]
            self.dispatcher.dispatch(s2, {"msgid": "CMD_JOIN_COOP_ROOM", "rqid": 11, "room_id": rid})
            set_r = self.dispatcher.dispatch(
                s1,
                {
                    "msgid": "CMD_SET_MYCLUB_COOP_MEMBER_LIST",
                    "rqid": 12,
                    "member_list": [packb({"gameplayer_id": 4522, "parameters": ""})],
                    "member_list_num": 1,
                },
            )
            self.assertEqual(set_r["result"], RESULT_OK)
            all_r = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_MYCLUB_ALL_COOP_MEMBER_LIST", "rqid": 13})
            self.assertGreater(all_r["coop_memberlist_num"], 0)
            conf_r = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_MYCLUB_CONFIRM_COOP_SQUAD", "rqid": 14})
            my_team = unpackb(conf_r["my_team"])
            team_data = unpackb(my_team["team_data"])
            self.assertEqual(team_data["member_num"], 18)
            self.assertGreater(conf_r["elected_myplayerlist_num"], 0)
            self.assertEqual(len(conf_r["all_elected_playerlist"]), 18)
        finally:
            self.dispatcher.cleanup_session(s1)
            self.dispatcher.cleanup_session(s2)

    async def test_clan_settings_search_reject_and_follow_flow(self) -> None:
        s1, p1 = self._login_player("10.0.3.40:50240", "clan_s1", "ClanS1")
        s2, p2 = self._login_player("10.0.3.41:50241", "clan_s2", "ClanS2")
        try:
            self.assertEqual(
                self.dispatcher.dispatch(s1, {"msgid": "CMD_CREATE_CLAN", "rqid": 4, "clan_name": "AlphaSquad"})["result"],
                RESULT_OK,
            )
            self.assertEqual(
                self.dispatcher.dispatch(s2, {"msgid": "CMD_CREATE_CLAN", "rqid": 4, "clan_name": "BetaClub"})["result"],
                RESULT_OK,
            )

            # 1. CMD_GET_CLAN_SETTINGS & CMD_SET_CLAN_SETTINGS use packed clan_basic_settings
            gs = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_CLAN_SETTINGS", "rqid": 5})
            bs = unpackb(gs["clan_basic_settings"])
            self.assertEqual(bs["clan_name"], "AlphaSquad")
            self.assertEqual(bs["enable_request"], "YES")

            # Duplicate rename must return ERR_ALREADYEXISTS
            dup = self.dispatcher.dispatch(
                s1,
                {
                    "msgid": "CMD_SET_CLAN_SETTINGS",
                    "rqid": 6,
                    "clan_basic_settings": packb({"clan_name": "BetaClub", "enable_request": "YES", "clan_comment": "dup"}),
                },
            )
            self.assertEqual(dup["result"], "ERR_ALREADYEXISTS")

            # Valid rename + comment + enable_request save atomically
            ok_set = self.dispatcher.dispatch(
                s1,
                {
                    "msgid": "CMD_SET_CLAN_SETTINGS",
                    "rqid": 7,
                    "clan_basic_settings": packb({"clan_name": "GarudaPro", "enable_request": "NO", "clan_comment": "Welcome"}),
                },
            )
            self.assertEqual(ok_set["result"], RESULT_OK)
            bs2 = unpackb(self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_CLAN_SETTINGS", "rqid": 8})["clan_basic_settings"])
            self.assertEqual(bs2["clan_name"], "GarudaPro")
            self.assertEqual(bs2["enable_request"], "NO")
            self.assertEqual(bs2["clan_comment"], "Welcome")

            # 2. CMD_GET_CLAN_INFO returns clan_stats_online & clan_stats_myclub
            ci = self.dispatcher.dispatch(s2, {"msgid": "CMD_GET_CLAN_INFO", "rqid": 5, "owner_pid": p1})
            cinfo = unpackb(ci["clan_info"])
            self.assertEqual(unpackb(cinfo["basic_settings"])["clan_name"], "GarudaPro")
            st_on = unpackb(cinfo["clan_stats_online"])
            self.assertEqual(st_on["current_division"], "D12")
            self.assertEqual(unpackb(st_on["season_match_stats"])["match_count"], 0)
            self.assertEqual(unpackb(cinfo["clan_stats_myclub"])["current_rating"], 0)

            # 3. CMD_GET_CLAN_LIST honors search_options (name, enable_request, is_joined_clan, pagination)
            all_clans = self.dispatcher.dispatch(
                s2,
                {"msgid": "CMD_GET_CLAN_LIST", "rqid": 6, "search_options": packb({"is_joined_clan": "NO", "start_index": 0})},
            )
            self.assertEqual(all_clans["all_list_num"], 2)
            self.assertEqual(all_clans["clan_list_num"], 2)
            filt_name = self.dispatcher.dispatch(
                s2,
                {
                    "msgid": "CMD_GET_CLAN_LIST",
                    "rqid": 7,
                    "search_options": packb({"clan_name": "garuda", "is_joined_clan": "NO"}),
                },
            )
            self.assertEqual(filt_name["clan_list_num"], 1)
            self.assertEqual(unpackb(unpackb(filt_name["clan_list"][0])["basic_settings"])["clan_name"], "GarudaPro")
            filt_open = self.dispatcher.dispatch(
                s2,
                {
                    "msgid": "CMD_GET_CLAN_LIST",
                    "rqid": 8,
                    "search_options": packb({"enable_request": "YES", "is_joined_clan": "NO"}),
                },
            )
            self.assertEqual(filt_open["clan_list_num"], 1)
            self.assertEqual(unpackb(unpackb(filt_open["clan_list"][0])["basic_settings"])["clan_name"], "BetaClub")

            # 4. CMD_GET_CLAN_SIMPLE_INFO_LIST & CMD_GET_CLAN_MEMBER_MODE
            simple = self.dispatcher.dispatch(
                s2, {"msgid": "CMD_GET_CLAN_SIMPLE_INFO_LIST", "rqid": 9, "owner_pid_list": [p1, p2]}
            )
            self.assertEqual(simple["clan_simple_info_list_num"], 2)
            self.assertEqual(unpackb(simple["clan_simple_info_list"][0])["clan_name"], "GarudaPro")
            mmode = self.dispatcher.dispatch(s2, {"msgid": "CMD_GET_CLAN_MEMBER_MODE", "rqid": 10, "pid": p1})
            self.assertEqual(mmode["clan_member_num"], 1)

            # 5. Entry request wire enums: type='JOIN', REQUEST_LIST status='PENDING', PENDING_LIST status='REQUEST'
            self.dispatcher.dispatch(s2, {"msgid": "CMD_ENTRY_CLAN", "rqid": 11, "target_pid": p1})
            reqs = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_CLAN_REQUEST_LIST", "rqid": 9})
            self.assertEqual(reqs["request_info_list_num"], 1)
            req_entry = unpackb(reqs["request_info_list"][0])
            self.assertEqual(req_entry["type"], "JOIN")
            self.assertEqual(req_entry["status"], "PENDING")
            pends = self.dispatcher.dispatch(s2, {"msgid": "CMD_GET_CLAN_PENDING_LIST", "rqid": 12})
            self.assertEqual(pends["pending_info_list_num"], 1)
            pend_entry = unpackb(pends["pending_info_list"][0])
            self.assertEqual(pend_entry["type"], "JOIN")
            self.assertEqual(pend_entry["status"], "REQUEST")
            self.dispatcher.dispatch(
                s1, {"msgid": "CMD_REJECT_CLAN_REQUEST", "rqid": 10, "request_list": reqs["request_info_list"]}
            )
            self.assertEqual(
                self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_CLAN_REQUEST_LIST", "rqid": 11})["request_info_list_num"], 0
            )
            # Sender (P2) receives status='REJECT' in PENDING_LIST until confirmed via CMD_CONFIRM_CLAN_REQUEST
            pends_rej = self.dispatcher.dispatch(s2, {"msgid": "CMD_GET_CLAN_PENDING_LIST", "rqid": 13})
            self.assertEqual(pends_rej["pending_info_list_num"], 1)
            self.assertEqual(unpackb(pends_rej["pending_info_list"][0])["status"], "REJECT")
            self.dispatcher.dispatch(
                s2, {"msgid": "CMD_CONFIRM_CLAN_REQUEST", "rqid": 14, "request_list": pends_rej["pending_info_list"]}
            )
            self.assertEqual(
                self.dispatcher.dispatch(s2, {"msgid": "CMD_GET_CLAN_PENDING_LIST", "rqid": 15})["pending_info_list_num"], 0
            )

            # 6. Follow list, lock, live is_follow reflection in clan info, and Co-op reject list
            self.dispatcher.dispatch(s1, {"msgid": "CMD_FOLLOW_USER", "rqid": 12, "follow_pid_list": [p2]})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_LOCK_FOLLOW_USER", "rqid": 13, "target_pid": p2, "is_lock": "YES"})
            flist = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_FOLLOW_LIST", "rqid": 14})
            self.assertEqual(flist["follow_list_num"], 1)
            fitem = unpackb(flist["follow_list"][0])
            self.assertEqual(unpackb(fitem["user_id"])["pid"], p2)
            self.assertEqual(fitem["is_locked"], "YES")
            ci_follow = unpackb(
                self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_CLAN_INFO", "rqid": 15, "owner_pid": p2})["clan_info"]
            )
            self.assertEqual(unpackb(unpackb(ci_follow["basic_settings"])["owner_info"])["is_follow"], "YES")

            rej = self.dispatcher.dispatch(s1, {"msgid": "CMD_SET_COOP_REJECT", "rqid": 16, "set_reject_pid_list": [p2]})
            self.assertEqual(rej["reject_list_num"], 1)
            rej2 = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_COOP_REJECT_LIST", "rqid": 17})
            self.assertEqual(rej2["reject_list_num"], 1)
            self.dispatcher.dispatch(s1, {"msgid": "CMD_SET_COOP_REJECT", "rqid": 18, "unset_reject_pid_list": [p2]})
            self.assertEqual(
                self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_COOP_REJECT_LIST", "rqid": 19})["reject_list_num"], 0
            )
        finally:
            self.dispatcher.cleanup_session(s1)
            self.dispatcher.cleanup_session(s2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
