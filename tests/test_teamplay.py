"""Tests for Team Play Lobby (11v11 / MOMLobby) handlers, GameRelay SC routing, and position ratings."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import ServerTestCase
from pes18_server.config import LobbyConfig, RESULT_OK
from pes18_server.handlers import ClientSession
from pes18_server.msgpack_codec import packb, unpackb


class TestTeamPlayLobby(ServerTestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.cfg.lobbies.append(LobbyConfig(lobby_id=3, name="Team Play 1", lobby_type="MULTI"))

    def _login_player(self, peer: str, username: str, pname: str) -> tuple[ClientSession, int]:
        s = ClientSession(peer=peer)
        self.dispatcher._active_sessions[s.peer] = s
        self.dispatcher.dispatch(s, {"msgid": "CMD_LOGIN", "rqid": 1, "username": username})
        pid = self.dispatcher.dispatch(s, {"msgid": "CMD_CREATE_PLAYER", "rqid": 2, "name": pname})["pid"]
        self.dispatcher.dispatch(s, {"msgid": "CMD_SET_CURRENTPLAYER", "rqid": 3, "name": pname})
        return s, pid

    async def test_multi_lobby_block_and_gamerelay_sc_negotiation(self) -> None:
        s1, _p1 = self._login_player("10.0.9.1:51001", "tp_host", "TpHost")
        s_free, _pf = self._login_player("10.0.9.2:51002", "tp_free", "TpFree")
        try:
            # Lobby list filtered to MULTI returns Team Play lobby
            ll = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_LOBBYLIST", "rqid": 4, "lobby_type": "MULTI"})
            self.assertEqual(ll["lobby_list_num"], 1)
            self.assertEqual(unpackb(ll["lobby_list"][0])["lobby_id"], 3)

            self.dispatcher.dispatch(s1, {"msgid": "CMD_JOIN_LOBBY", "rqid": 5, "lobby_id": 3})
            bl = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_BLOCKLIST", "rqid": 6})
            self.assertEqual(unpackb(bl["bklist"][0])["name"], "Team Play Rooms")

            # Create 22-slot Team Play room with Team Play-specific options
            cr = self.dispatcher.dispatch(
                s1,
                {
                    "msgid": "CMD_CREATEJOIN_ROOM",
                    "rqid": 7,
                    "name": "11v11 Indo",
                    "max_players": 22,
                    "is_anyplayers": "YES",
                    "is_select_gk": "YES",
                    "vs_com": "PL_VS_PL",
                    "use_original_player": "NO",
                },
            )
            rid = cr["room_id"]
            rl = self.dispatcher.dispatch(s1, {"msgid": "CMD_REQWATCHL_ROOMLIST", "rqid": 8, "lobby_id": 3})
            room_obj = unpackb(rl["list_data"][0])
            self.assertEqual(room_obj["max_players"], 22)
            self.assertEqual(room_obj["is_anyplayers"], "YES")
            self.assertEqual(room_obj["is_select_gk"], "YES")
            self.assertEqual(room_obj["vs_com"], "PL_VS_PL")

            # MULTI lobby receives MODE_CS ("SC") GameRelay endpoint
            gr = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_GAMERELAY", "rqid": 9})
            self.assertEqual(gr["game_sycom"], "SC")
            gr_info = unpackb(gr["gamerelay"])
            self.assertEqual(gr_info["ip_addr"], "127.0.0.1")
            self.assertEqual(gr_info["port"], self.cfg.gamerelay_udp_port)
            self.assertEqual(gr_info["sg_identifier"], f"mom_{rid}")
            self.assertEqual(gr_info["grid"], rid)

            # FREE lobby remains P2P
            self.dispatcher.dispatch(s_free, {"msgid": "CMD_JOIN_LOBBY", "rqid": 4, "lobby_id": 1})
            gr_free = self.dispatcher.dispatch(s_free, {"msgid": "CMD_GET_GAMERELAY", "rqid": 5})
            self.assertEqual(gr_free["game_sycom"], "P2P")
        finally:
            self.dispatcher.cleanup_session(s1)
            self.dispatcher.cleanup_session(s_free)

    async def test_multi_room_entry_sides_teamchat_and_spectator_safe_match(self) -> None:
        s1, p1 = self._login_player("10.0.9.11:51011", "tp_h1", "TpHome1")
        s2, p2 = self._login_player("10.0.9.12:51012", "tp_h2", "TpHome2")
        s3, p3 = self._login_player("10.0.9.13:51013", "tp_a1", "TpAway1")
        s4, p4 = self._login_player("10.0.9.14:51014", "tp_sp", "TpSpec")
        try:
            for s in (s1, s2, s3, s4):
                self.dispatcher.dispatch(s, {"msgid": "CMD_JOIN_LOBBY", "rqid": 4, "lobby_id": 3})
            rid = self.dispatcher.dispatch(
                s1, {"msgid": "CMD_CREATEJOIN_ROOM", "rqid": 5, "name": "Squad 11v11", "max_players": 22}
            )["room_id"]
            for s in (s2, s3, s4):
                jr = self.dispatcher.dispatch(s, {"msgid": "CMD_JOIN_ROOM_NTL", "rqid": 5, "room_id": rid})
                self.assertEqual(jr["result"], RESULT_OK)

            # P1, P2 enter HOME; P3 enters AWAY; P4 remains spectator (not entered)
            self.dispatcher.dispatch(s1, {"msgid": "CMD_ENTRY_GAME", "rqid": 6, "entry": "TRUE", "side": "HOME"})
            self.dispatcher.dispatch(s2, {"msgid": "CMD_ENTRY_GAME", "rqid": 6, "entry": "TRUE", "side": "HOME"})
            self.dispatcher.dispatch(s3, {"msgid": "CMD_ENTRY_GAME", "rqid": 6, "entry": "TRUE", "side": "AWAY"})

            # CMD_GET_ENTRY_GAME returns exact entry_count + entrygame list (not entryflag)
            ge = self.dispatcher.dispatch(s4, {"msgid": "CMD_GET_ENTRY_GAME", "rqid": 6})
            self.assertEqual(ge["entry_count"], 3)
            self.assertEqual({unpackb(x)["pid"] for x in ge["entrygame"]}, {p1, p2, p3})

            # CMD_SET_GAMEMEMBERENV finalizes sides and captains
            self.dispatcher.dispatch(
                s1,
                {
                    "msgid": "CMD_SET_GAMEMEMBERENV",
                    "rqid": 7,
                    "list_num": 3,
                    "envlist": [
                        packb({"pid": p1, "side": "HOME", "sideLeader": "YES"}),
                        packb({"pid": p2, "side": "HOME", "sideLeader": "NO"}),
                        packb({"pid": p3, "side": "AWAY", "sideLeader": "YES"}),
                    ],
                },
            )
            pl = self.dispatcher.dispatch(s1, {"msgid": "CMD_REQWATCHL_ROOMPLAYERLIST_NTL", "rqid": 8, "room_id": rid})
            sides_by_pid = {unpackb(x)["pid"]: unpackb(x)["side"] for x in pl["list_data"]}
            self.assertEqual((sides_by_pid[p1], sides_by_pid[p2], sides_by_pid[p3]), ("HOME", "HOME", "AWAY"))

            # TEAM chat reaches HOME teammates only (P1 & P2), not AWAY P3
            for s in (s1, s2, s3, s4):
                s.pending_pushes.clear()
            self.dispatcher.dispatch(s1, {"msgid": "CMD_SEND_TEXTCHAT", "rqid": 9, "channel": "TEAM", "statement": "Press high!"})
            self.assertTrue(any(m["msgid"] == "CMD_WATCH_TEXTCHAT" for m in s2.pending_pushes))
            self.assertFalse(any(m["msgid"] == "CMD_WATCH_TEXTCHAT" for m in s3.pending_pushes))

            # Start match, set teams, score 2-1, reach END on active participants only (spectator P4 never sends END)
            self.dispatcher.dispatch(s1, {"msgid": "CMD_SET_GAMEMEMBER", "rqid": 10})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_SET_GAMETEAM", "rqid": 11, "home_team_id": 108, "away_team_id": 109})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_ADD_SCORE", "rqid": 12, "goal_side": "HOME", "gtimer": 12})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_ADD_SCORE", "rqid": 13, "goal_side": "HOME", "gtimer": 50})
            self.dispatcher.dispatch(s3, {"msgid": "CMD_ADD_SCORE", "rqid": 10, "goal_side": "AWAY", "gtimer": 70})
            for s in (s1, s2, s3, s4):
                s.pending_pushes.clear()

            self.dispatcher.dispatch(s1, {"msgid": "CMD_CHANGE_GAMEPHASE", "rqid": 14, "phase": "END", "gtimer": 90})
            self.dispatcher.dispatch(s2, {"msgid": "CMD_CHANGE_GAMEPHASE", "rqid": 10, "phase": "END", "gtimer": 90})
            self.assertEqual(s1.pending_pushes, [])
            self.dispatcher.dispatch(s3, {"msgid": "CMD_CHANGE_GAMEPHASE", "rqid": 11, "phase": "END", "gtimer": 90})

            verdict = s1.pending_pushes[-1]
            self.assertEqual(verdict["msgid"], "CMD_WATCH_GAMEADDPOINT")
            self.assertEqual(verdict["winner_side"], "WINNER_HOME")
            vp = {unpackb(x)["pid"]: (unpackb(x)["side"], unpackb(x)["team_id"]) for x in verdict["player_list"]}
            self.assertEqual(vp, {p1: ("HOME", 108), p2: ("HOME", 108), p3: ("AWAY", 109)})
            self.assertEqual(self.db.get_match_history(p1, limit=1)[0].match_category, "TEAM_FREE_MATCH")

            # Active participants leave game -> room resets to WAITING without waiting for spectator P4
            for s in (s1, s2, s3):
                self.dispatcher.dispatch(s, {"msgid": "CMD_LEAVE_GAME", "rqid": 20})
            rm = self.db.get_room_by_id(rid)
            self.assertIsNotNone(rm)
            assert rm is not None
            self.assertEqual(rm.state, "WAITING")
            self.assertEqual(rm.game_no, 1)
        finally:
            for s in (s1, s2, s3, s4):
                self.dispatcher.cleanup_session(s)

    async def test_teamplay_vscom_and_kick_request(self) -> None:
        s1, p1 = self._login_player("10.0.9.21:51021", "tp_own", "TpOwn")
        s2, p2 = self._login_player("10.0.9.22:51022", "tp_kicked", "TpKicked")
        try:
            self.dispatcher.dispatch(s1, {"msgid": "CMD_JOIN_LOBBY", "rqid": 4, "lobby_id": 3})
            self.dispatcher.dispatch(s2, {"msgid": "CMD_JOIN_LOBBY", "rqid": 4, "lobby_id": 3})
            rid = self.dispatcher.dispatch(
                s1,
                {"msgid": "CMD_CREATEJOIN_ROOM", "rqid": 5, "name": "VS COM 11", "vs_com": "PL_VS_COM", "max_players": 11},
            )["room_id"]
            self.dispatcher.dispatch(s2, {"msgid": "CMD_JOIN_ROOM_NTL", "rqid": 5, "room_id": rid})

            # Owner kicks P2 -> P2 removed & cannot rejoin
            s2.pending_pushes.clear()
            self.dispatcher.dispatch(s1, {"msgid": "CMD_SEND_KICK_REQUEST", "rqid": 6, "target_pid": p2})
            self.assertTrue(any(m.get("event") == "Kicked" for m in s2.pending_pushes))
            rejoin = self.dispatcher.dispatch(s2, {"msgid": "CMD_JOIN_ROOM_NTL", "rqid": 6, "room_id": rid})
            self.assertEqual(rejoin["result"], "ERR_JOINKICKEDROOM")

            # Remaining 1 human starts PL_VS_COM match & finishes cleanly
            self.dispatcher.dispatch(s1, {"msgid": "CMD_ENTRY_GAME", "rqid": 7, "entry": "TRUE", "side": "HOME"})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_SET_GAMEMEMBER", "rqid": 8})
            rm = self.db.get_room_by_id(rid)
            assert rm is not None
            self.assertEqual(rm.state, "SETENV")
            s1.pending_pushes.clear()
            self.dispatcher.dispatch(s1, {"msgid": "CMD_ADD_SCORE", "rqid": 9, "goal_side": "HOME", "gtimer": 33})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_CHANGE_GAMEPHASE", "rqid": 10, "phase": "END", "gtimer": 90})
            self.assertEqual(s1.pending_pushes[-1]["msgid"], "CMD_WATCH_GAMEADDPOINT")
            self.assertEqual(s1.pending_pushes[-1]["winner_side"], "WINNER_HOME")
        finally:
            self.dispatcher.cleanup_session(s1)
            self.dispatcher.cleanup_session(s2)

    async def test_position_ratings_persistence_and_room_bestplayer(self) -> None:
        s1, p1 = self._login_player("10.0.9.31:51031", "tp_r1", "TpRate1")
        s2, p2 = self._login_player("10.0.9.32:51032", "tp_r2", "TpRate2")
        try:
            self.dispatcher.dispatch(s1, {"msgid": "CMD_JOIN_LOBBY", "rqid": 4, "lobby_id": 3})
            self.dispatcher.dispatch(s2, {"msgid": "CMD_JOIN_LOBBY", "rqid": 4, "lobby_id": 3})
            rid = self.dispatcher.dispatch(s1, {"msgid": "CMD_CREATEJOIN_ROOM", "rqid": 5, "name": "BestRoom"})["room_id"]
            self.dispatcher.dispatch(s2, {"msgid": "CMD_JOIN_ROOM_NTL", "rqid": 5, "room_id": rid})

            self.dispatcher.dispatch(s1, {"msgid": "CMD_SET_POSITION_RATING", "rqid": 6, "position": "position_CF", "rating": 750})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_SET_POSITION_RATING", "rqid": 7, "position": "position_CF", "rating": 850})
            self.dispatcher.dispatch(s2, {"msgid": "CMD_SET_POSITION_RATING", "rqid": 6, "position": "position_GK", "rating": 720})
            self.dispatcher.dispatch(s2, {"msgid": "CMD_SET_POSITION_RATING", "rqid": 7, "position": "position_CF", "rating": 650})

            pr = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_POSITION_RATING", "rqid": 8, "target_pid": p1})
            self.assertEqual(pr["total_position_rating"], 800)
            self.assertEqual(pr["total_position_match_num"], 2)
            self.assertEqual(unpackb(pr["pos_rating_list"][0]), {"position": "position_CF", "rating": 800, "game_count": 2})

            bp = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_ROOM_BESTPLAYER", "rqid": 9, "room_id": rid})
            self.assertEqual(len(bp["position_best_player"]), 13)
            self.assertEqual(len(bp["role_best_player"]), 6)
            self.assertEqual(unpackb(bp["position_best_player"][0]), {"pid": p2, "rating": 720, "game_count": 1})
            self.assertEqual(unpackb(bp["position_best_player"][12]), {"pid": p1, "rating": 800, "game_count": 2})
            self.assertEqual(unpackb(bp["role_best_player"][0])["pid"], p2)
            self.assertEqual(unpackb(bp["role_best_player"][5])["pid"], p1)
        finally:
            self.dispatcher.cleanup_session(s1)
            self.dispatcher.cleanup_session(s2)

    async def test_teamplay_midmatch_no_operation_abnormalend_does_not_deadlock(self) -> None:
        s1, p1 = self._login_player("10.0.9.41:51041", "tp_afk1", "TpAfk1")
        s2, p2 = self._login_player("10.0.9.42:51042", "tp_afk2", "TpAfk2")
        try:
            for s in (s1, s2):
                self.dispatcher.dispatch(s, {"msgid": "CMD_JOIN_LOBBY", "rqid": 4, "lobby_id": 3})
            rid = self.dispatcher.dispatch(
                s1,
                {"msgid": "CMD_CREATEJOIN_ROOM", "rqid": 5, "name": "AFK Room", "vs_com": "PL_VS_COM", "max_players": 11},
            )["room_id"]
            self.dispatcher.dispatch(s2, {"msgid": "CMD_JOIN_ROOM_NTL", "rqid": 5, "room_id": rid})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_ENTRY_GAME", "rqid": 6, "entry": "TRUE", "side": "HOME"})
            self.dispatcher.dispatch(s2, {"msgid": "CMD_ENTRY_GAME", "rqid": 6, "entry": "TRUE", "side": "HOME"})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_SET_GAMEMEMBER", "rqid": 7})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_ADD_SCORE", "rqid": 8, "goal_side": "HOME", "gtimer": 2373})

            # P2 gets AFK-kicked (NO_OPERATION) mid-match -> P2 receives abnormal verdict immediately & on CMD_REQ_GAMEADDPOINT
            s2.pending_pushes.clear()
            self.dispatcher.dispatch(
                s2,
                {"msgid": "CMD_SEND_ABNORMALEND", "rqid": 9, "reason": "NO_OPERATION", "error_code": "VIXT1590_0x1a000000"},
            )
            abn = [m for m in s2.pending_pushes if m["msgid"] == "CMD_WATCH_GAMEADDPOINT"]
            self.assertEqual(len(abn), 1)
            self.assertEqual(abn[0]["gameend_reason"], "NO_OPERATION")

            s2.pending_pushes.clear()
            self.dispatcher.dispatch(s2, {"msgid": "CMD_REQ_GAMEADDPOINT", "rqid": 10})
            self.assertEqual(s2.pending_pushes[-1]["msgid"], "CMD_WATCH_GAMEADDPOINT")
            self.assertEqual(s2.pending_pushes[-1]["gameend_reason"], "NO_OPERATION")

            # P1 finishes the match alone without deadlocking on dropped P2
            s1.pending_pushes.clear()
            self.dispatcher.dispatch(s1, {"msgid": "CMD_CHANGE_GAMEPHASE", "rqid": 9, "phase": "END", "gtimer": 90})
            self.assertEqual(s1.pending_pushes[-1]["msgid"], "CMD_WATCH_GAMEADDPOINT")
            self.assertEqual(s1.pending_pushes[-1]["winner_side"], "WINNER_HOME")
        finally:
            self.dispatcher.cleanup_session(s1)
            self.dispatcher.cleanup_session(s2)

    async def test_teamplay_all_abandon_resets_room_and_pushes_playerlist_update(self) -> None:
        s1, p1 = self._login_player("10.0.9.51:51051", "tp_abn1", "TpAbn1")
        s2, p2 = self._login_player("10.0.9.52:51052", "tp_abn2", "TpAbn2")
        try:
            for s in (s1, s2):
                self.dispatcher.dispatch(s, {"msgid": "CMD_JOIN_LOBBY", "rqid": 4, "lobby_id": 3})
            rid = self.dispatcher.dispatch(
                s1,
                {"msgid": "CMD_CREATEJOIN_ROOM", "rqid": 5, "name": "Abandon Room", "vs_com": "PL_VS_COM", "max_players": 11},
            )["room_id"]
            self.dispatcher.dispatch(s2, {"msgid": "CMD_JOIN_ROOM_NTL", "rqid": 5, "room_id": rid})
            for s in (s1, s2):
                self.dispatcher.dispatch(s, {"msgid": "CMD_REQWATCHL_ROOMPLAYERLIST_NTL", "rqid": 6, "room_id": rid})
                self.dispatcher.dispatch(s, {"msgid": "CMD_ENTRY_GAME", "rqid": 7, "entry": "TRUE", "side": "HOME"})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_SET_GAMEMEMBER", "rqid": 8})

            # P1 abandons first -> room stays SETENV, playerlist updates P1 game_entry_no to -1
            s1.pending_pushes.clear()
            s2.pending_pushes.clear()
            self.dispatcher.dispatch(
                s1,
                {"msgid": "CMD_SEND_ABNORMALEND", "rqid": 9, "reason": "EXIT", "error_code": "ZBZB265_0x0"},
            )
            rm = self.db.get_room_by_id(rid)
            assert rm is not None
            self.assertEqual(rm.state, "SETENV")
            pl_pushes = [m for m in s2.pending_pushes if m["msgid"] == "CMD_REQWATCHL_ROOMPLAYERLIST_NTL"]
            self.assertTrue(pl_pushes)
            entries_after_p1 = {unpackb(x)["pid"]: unpackb(x)["game_entry_no"] for x in pl_pushes[-1]["list_data"]}
            self.assertEqual(entries_after_p1[p1], -1)
            self.assertGreaterEqual(entries_after_p1[p2], 1)

            # P2 abandons last -> room immediately resets to WAITING & broadcasts ROOMSTATE + ROOMPLAYERLIST_NTL
            s1.pending_pushes.clear()
            s2.pending_pushes.clear()
            self.dispatcher.dispatch(
                s2,
                {"msgid": "CMD_SEND_ABNORMALEND", "rqid": 9, "reason": "EXIT", "error_code": "ZBZB265_0x0"},
            )
            self.assertEqual(rm.state, "WAITING")
            self.assertEqual(rm.entries, {})
            self.assertTrue(
                any(m["msgid"] == "CMD_WATCH_ROOMSTATE" and m.get("state") == "WAITING" for m in s1.pending_pushes)
            )
            pl_pushes_final = [m for m in s1.pending_pushes if m["msgid"] == "CMD_REQWATCHL_ROOMPLAYERLIST_NTL"]
            self.assertTrue(pl_pushes_final)
            final_entries = {unpackb(x)["pid"]: unpackb(x)["game_entry_no"] for x in pl_pushes_final[-1]["list_data"]}
            self.assertEqual(final_entries, {p1: -1, p2: -1})
        finally:
            self.dispatcher.cleanup_session(s1)
            self.dispatcher.cleanup_session(s2)


if __name__ == "__main__":
    unittest.main()
