"""Integration tests for TCP login/lobby/room flow, text chat relay, and owner handover."""

from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import ServerTestCase
from pes18_server.config import MSGID_KEEPALIVE, RESULT_OK
from pes18_server.handlers import ClientSession
from pes18_server.mio import parse_frame_from_buffer, serialize_frame
from pes18_server.msgpack_codec import unpackb


class TestLobbyAndRoom(ServerTestCase):
    async def test_tcp_full_login_lobby_room_flow(self) -> None:
        reader, writer = await asyncio.open_connection("127.0.0.1", self.tcp.bound_port)
        seq = 1
        try:
            # 1. Keepalive
            ka = serialize_frame(MSGID_KEEPALIVE, seq, b"", self.bf)
            seq += 1
            writer.write(ka)
            await writer.drain()
            raw_ka = await asyncio.wait_for(reader.read(24), timeout=3.0)
            ka_buf = bytearray(raw_ka)
            ka_frame = parse_frame_from_buffer(ka_buf, self.bf)
            self.assertIsNotNone(ka_frame)
            assert ka_frame is not None
            self.assertEqual(ka_frame.msg_id, MSGID_KEEPALIVE)

            # 2. CMD_GET_SVRLIST & CMD_GET_SVRVERSION
            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_GET_SVRLIST", "rqid": 1, "svrtype": "GATE", "client": "WIN"})
            self.assertEqual(resp["result"], RESULT_OK)
            self.assertGreater(resp["server_num"], 0)
            svr_types = [unpackb(item)["svrtype"] for item in resp["svrlist"]]
            self.assertIn("ACCOUNT", svr_types)
            self.assertIn("P2PMATCH", svr_types)

            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_GET_SVRVERSION", "rqid": 11, "svrtype": "GATE", "client": "WIN"})
            self.assertEqual(resp["result"], RESULT_OK)
            self.assertEqual(resp["patch_version"], "1.05.00")

            # 3. CMD_GET_CHALLENGECODE
            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_GET_CHALLENGECODE", "rqid": 2, "svrtype": "GATE", "client": "WIN"})
            self.assertEqual(resp["result"], RESULT_OK)
            self.assertEqual(len(resp["challenge_code"]), 32)

            # 4. CMD_LOGIN
            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_LOGIN", "rqid": 3, "svrtype": "GATE", "client": "WIN", "username": "Ritmada"})
            self.assertEqual(resp["result"], RESULT_OK)

            # 5. CMD_GET_PLAYERLIST (initially empty) -> CMD_CREATE_PLAYER -> CMD_GET_PLAYERLIST
            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_GET_PLAYERLIST", "rqid": 4, "svrtype": "MENU", "client": "WIN"})
            self.assertEqual(resp["player_count"], 0)

            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_CREATE_PLAYER", "rqid": 5, "svrtype": "MENU", "client": "WIN", "name": "RitmadaFC"})
            self.assertEqual(resp["result"], RESULT_OK)

            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_GET_PLAYERLIST", "rqid": 6, "svrtype": "MENU", "client": "WIN"})
            self.assertEqual(resp["player_count"], 1)
            self.assertEqual(unpackb(resp["player_data"])["name"], "RitmadaFC")

            # 6. Lobby & Room
            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_GET_LOBBYLIST", "rqid": 7, "svrtype": "MENU", "client": "WIN", "lobby_type": "FREE", "lang": "en"})
            self.assertEqual(resp["lobby_list_num"], 1)
            self.assertEqual(unpackb(resp["lobby_list"][0])["name"], "Test Lobby")

            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_JOIN_LOBBY", "rqid": 8, "svrtype": "P2PMATCH", "client": "WIN", "lobby_id": 1})
            self.assertEqual(resp["result"], RESULT_OK)

            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_GET_LOBBYINFO", "rqid": 80, "svrtype": "P2PMATCH", "client": "WIN", "lobby_id": 1})
            self.assertEqual(resp["result"], RESULT_OK)
            self.assertEqual(resp["has_info"], "NO")

            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_GET_BLOCKLIST", "rqid": 81, "svrtype": "P2PMATCH", "client": "WIN"})
            self.assertEqual(resp["result"], RESULT_OK)
            self.assertEqual(resp["count"], 1)
            blk0 = unpackb(resp["bklist"][0])
            self.assertEqual(blk0["block_id"], 1)
            self.assertEqual(blk0["name"], "Friendly Match Rooms")

            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_JOIN_BLOCK", "rqid": 82, "svrtype": "P2PMATCH", "client": "WIN", "block_id": 1})
            self.assertEqual(resp["result"], RESULT_OK)

            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_CREATEJOIN_ROOM", "rqid": 9, "svrtype": "P2PMATCH", "client": "WIN", "name": "Friendly 1v1", "max_players": 2})
            self.assertEqual(resp["result"], RESULT_OK)
            room_id = resp["room_id"]
            self.assertGreaterEqual(room_id, 1)

            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_REQWATCHL_ROOMLIST", "rqid": 91, "svrtype": "P2PMATCH", "client": "WIN", "lobby_id": 1})
            self.assertEqual(resp["result"], RESULT_OK)
            self.assertEqual(resp["list_type"], "ADD")
            self.assertEqual(resp["list_num"], 1)
            room_entry = unpackb(resp["list_data"][0])
            self.assertEqual(room_entry["room_id"], room_id)
            self.assertEqual(room_entry["name"], "Friendly 1v1")
            self.assertEqual(unpackb(room_entry["gameenv"])["gametime"], 10)

            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_REQWATCHL_ROOMPLAYERLIST_NTL", "rqid": 92, "svrtype": "P2PMATCH", "client": "WIN", "room_id": room_id})
            self.assertEqual(resp["result"], RESULT_OK)
            self.assertEqual(resp["list_num"], 1)
            self.assertEqual(unpackb(resp["list_data"][0])["name"], "RitmadaFC")

            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_WATCH_ROOMSTATE", "rqid": 93, "svrtype": "P2PMATCH", "client": "WIN"})
            self.assertEqual(resp["result"], RESULT_OK)
            self.assertEqual(resp["state"], "WAITING")

            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_ENTRY_GAME", "rqid": 94, "svrtype": "P2PMATCH", "client": "WIN", "entry": "TRUE"})
            self.assertEqual(resp["result"], RESULT_OK)
            self.assertEqual(resp["entryflag"], "TRUE")

            # 7. Disconnect
            resp, seq = await self._rpc(reader, writer, seq, {"msgid": "CMD_DISCONNECT", "rqid": 10, "svrtype": "MENU", "client": "WIN", "logoutstat": 0})
            self.assertEqual(resp["result"], RESULT_OK)
        finally:
            writer.close()
            await writer.wait_closed()

    async def test_room_and_block_textchat_relay(self) -> None:
        s1 = ClientSession(peer="10.0.1.1:50001")
        s2 = ClientSession(peer="10.0.1.2:50002")
        s3 = ClientSession(peer="10.0.1.3:50003")
        for s in (s1, s2, s3):
            self.dispatcher._active_sessions[s.peer] = s
        try:
            self.dispatcher.dispatch(s1, {"msgid": "CMD_LOGIN", "rqid": 1, "username": "chat_u1"})
            p1 = self.dispatcher.dispatch(s1, {"msgid": "CMD_CREATE_PLAYER", "rqid": 2, "name": "ChatHost"})["pid"]
            self.dispatcher.dispatch(s1, {"msgid": "CMD_SET_CURRENTPLAYER", "rqid": 3, "name": "ChatHost"})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_JOIN_LOBBY", "rqid": 4, "lobby_id": 1})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_JOIN_BLOCK", "rqid": 5, "block_id": 1})

            self.dispatcher.dispatch(s2, {"msgid": "CMD_LOGIN", "rqid": 1, "username": "chat_u2"})
            p2 = self.dispatcher.dispatch(s2, {"msgid": "CMD_CREATE_PLAYER", "rqid": 2, "name": "ChatGuest"})["pid"]
            self.dispatcher.dispatch(s2, {"msgid": "CMD_SET_CURRENTPLAYER", "rqid": 3, "name": "ChatGuest"})
            self.dispatcher.dispatch(s2, {"msgid": "CMD_JOIN_LOBBY", "rqid": 4, "lobby_id": 1})
            self.dispatcher.dispatch(s2, {"msgid": "CMD_JOIN_BLOCK", "rqid": 5, "block_id": 1})

            self.dispatcher.dispatch(s3, {"msgid": "CMD_LOGIN", "rqid": 1, "username": "chat_u3"})
            p3 = self.dispatcher.dispatch(s3, {"msgid": "CMD_CREATE_PLAYER", "rqid": 2, "name": "ChatLobby"})["pid"]
            self.dispatcher.dispatch(s3, {"msgid": "CMD_SET_CURRENTPLAYER", "rqid": 3, "name": "ChatLobby"})
            self.dispatcher.dispatch(s3, {"msgid": "CMD_JOIN_LOBBY", "rqid": 4, "lobby_id": 1})
            self.dispatcher.dispatch(s3, {"msgid": "CMD_JOIN_BLOCK", "rqid": 5, "block_id": 1})

            # s1 creates room FIRST, then s2 joins lobby afterwards -> s2 must see s1's room via list_type="ADD"
            room_id = self.dispatcher.dispatch(s1, {"msgid": "CMD_CREATEJOIN_ROOM", "rqid": 6, "name": "ChatRoom", "max_players": 2})["room_id"]
            rl2 = self.dispatcher.dispatch(s2, {"msgid": "CMD_REQWATCHL_ROOMLIST", "rqid": 6, "lobby_id": 1})
            self.assertEqual(rl2["list_type"], "ADD")
            self.assertEqual(rl2["list_num"], 1)
            self.assertEqual(unpackb(rl2["list_data"][0])["room_id"], room_id)
            self.assertEqual(unpackb(rl2["list_data"][0])["name"], "ChatRoom")
            self.dispatcher.dispatch(s2, {"msgid": "CMD_JOIN_ROOM_NTL", "rqid": 7, "room_id": room_id, "password": ""})
            for s in (s1, s2, s3):
                s.pending_pushes.clear()

            # 1. ROOM chat -> echoed to sender s1 and opponent s2, NOT s3
            r = self.dispatcher.dispatch(
                s1,
                {"msgid": "CMD_SEND_TEXTCHAT", "rqid": 7, "channel": "ROOM", "statement": "gg glhf!", "list_flg": "NOTHING", "list_pid": []},
            )
            self.assertEqual(r["result"], RESULT_OK)
            self.assertEqual(len(s1.pending_pushes), 1)
            self.assertEqual(len(s2.pending_pushes), 1)
            self.assertEqual(s3.pending_pushes, [])
            msg = s2.pending_pushes[0]
            self.assertEqual(msg["msgid"], "CMD_WATCH_TEXTCHAT")
            self.assertEqual(msg["rqid"], 0)
            self.assertEqual(msg["channel"], "ROOM")
            self.assertEqual(msg["from_pid"], p1)
            self.assertEqual(msg["name"], "ChatHost")
            self.assertEqual(msg["statement"], "gg glhf!")

            # 2. CHAT_BAN excludes p2, still echoes to sender p1
            for s in (s1, s2, s3):
                s.pending_pushes.clear()
            self.dispatcher.dispatch(
                s1,
                {"msgid": "CMD_SEND_TEXTCHAT", "rqid": 8, "channel": "ROOM", "statement": "muted check", "list_flg": "CHAT_BAN", "list_pid": [p2]},
            )
            self.assertEqual(len(s1.pending_pushes), 1)
            self.assertEqual(s2.pending_pushes, [])

            # 3. BLOCK chat reaches s1, s2, and s3; CHAT_SEND filters to p3 (+ sender p1)
            for s in (s1, s2, s3):
                s.pending_pushes.clear()
            self.dispatcher.dispatch(
                s1,
                {"msgid": "CMD_SEND_TEXTCHAT", "rqid": 9, "channel": "BLOCK", "statement": "hello block", "list_flg": "NOTHING", "list_pid": []},
            )
            self.assertEqual((len(s1.pending_pushes), len(s2.pending_pushes), len(s3.pending_pushes)), (1, 1, 1))

            for s in (s1, s2, s3):
                s.pending_pushes.clear()
            self.dispatcher.dispatch(
                s1,
                {"msgid": "CMD_SEND_TEXTCHAT", "rqid": 10, "channel": "BLOCK", "statement": "whisper", "list_flg": "CHAT_SEND", "list_pid": [p3]},
            )
            self.assertEqual((len(s1.pending_pushes), len(s2.pending_pushes), len(s3.pending_pushes)), (1, 0, 1))

            # 4. Whitespace-only message does not push
            for s in (s1, s2, s3):
                s.pending_pushes.clear()
            self.dispatcher.dispatch(
                s1,
                {"msgid": "CMD_SEND_TEXTCHAT", "rqid": 11, "channel": "ROOM", "statement": "   ", "list_flg": "NOTHING", "list_pid": []},
            )
            self.assertEqual((s1.pending_pushes, s2.pending_pushes, s3.pending_pushes), ([], [], []))
        finally:
            for s in (s1, s2, s3):
                self.dispatcher.cleanup_session(s)

    async def test_owner_handover_entry_reset_and_set_room_option(self) -> None:
        """Regression test for AppointOwner -> Leave Match Room infinite loading (sub_140E1D240 / sub_140EAFE80)."""
        s1 = ClientSession(peer="10.0.2.1:50001")
        s2 = ClientSession(peer="10.0.2.2:50002")
        for s in (s1, s2):
            self.dispatcher._active_sessions[s.peer] = s
        try:
            self.dispatcher.dispatch(s1, {"msgid": "CMD_LOGIN", "rqid": 1, "username": "ho_u1"})
            p1 = self.dispatcher.dispatch(s1, {"msgid": "CMD_CREATE_PLAYER", "rqid": 2, "name": "HostOne"})["pid"]
            self.dispatcher.dispatch(s1, {"msgid": "CMD_SET_CURRENTPLAYER", "rqid": 3, "name": "HostOne"})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_JOIN_LOBBY", "rqid": 4, "lobby_id": 1})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_REQWATCHL_ROOMLIST", "rqid": 5, "lobby_id": 1})
            room_id = self.dispatcher.dispatch(s1, {"msgid": "CMD_CREATEJOIN_ROOM", "rqid": 6, "name": "Room HostOne", "max_players": 2})["room_id"]
            self.dispatcher.dispatch(s1, {"msgid": "CMD_ENTRY_GAME", "rqid": 7, "entry": "FALSE"})

            self.dispatcher.dispatch(s2, {"msgid": "CMD_LOGIN", "rqid": 1, "username": "ho_u2"})
            p2 = self.dispatcher.dispatch(s2, {"msgid": "CMD_CREATE_PLAYER", "rqid": 2, "name": "GuestTwo"})["pid"]
            self.dispatcher.dispatch(s2, {"msgid": "CMD_SET_CURRENTPLAYER", "rqid": 3, "name": "GuestTwo"})
            self.dispatcher.dispatch(s2, {"msgid": "CMD_JOIN_LOBBY", "rqid": 4, "lobby_id": 1})
            self.dispatcher.dispatch(s2, {"msgid": "CMD_REQWATCHL_ROOMLIST", "rqid": 5, "lobby_id": 1})
            self.dispatcher.dispatch(s2, {"msgid": "CMD_JOIN_ROOM_NTL", "rqid": 6, "room_id": room_id, "password": ""})
            pl_init = self.dispatcher.dispatch(s2, {"msgid": "CMD_REQWATCHL_ROOMPLAYERLIST_NTL", "rqid": 7, "room_id": room_id})
            # Un-entered players MUST report game_entry_no == -1 (sub_140EAFE80 checks game_entry_no >= 0)
            init_entries = {unpackb(b)["pid"]: unpackb(b)["game_entry_no"] for b in pl_init["list_data"]}
            self.assertEqual(init_entries, {p1: -1, p2: -1})
            self.dispatcher.dispatch(s2, {"msgid": "CMD_ENTRY_GAME", "rqid": 8, "entry": "FALSE"})

            # P2 clicks Start Match -> game_entry_no >= 0; then cancels -> back to -1
            self.dispatcher.dispatch(s2, {"msgid": "CMD_ENTRY_GAME", "rqid": 9, "entry": "TRUE"})
            pl_entered = self.dispatcher.dispatch(s2, {"msgid": "CMD_REQWATCHL_ROOMPLAYERLIST_NTL", "rqid": 10, "room_id": room_id})
            entered_map = {unpackb(b)["pid"]: unpackb(b)["game_entry_no"] for b in pl_entered["list_data"]}
            self.assertGreaterEqual(entered_map[p2], 0)
            self.assertEqual(entered_map[p1], -1)

            s1.pending_pushes.clear()
            s2.pending_pushes.clear()

            # P1 leaves room -> ownership hands over to P2
            self.dispatcher.dispatch(s1, {"msgid": "CMD_LEAVE_ROOM", "rqid": 8})
            p2_msgids = [m["msgid"] for m in s2.pending_pushes]
            self.assertIn("CMD_REQWATCHL_ROOMLIST", p2_msgids)
            self.assertIn("CMD_WATCH_ROOMSTATE", p2_msgids)
            # Roomlist UPDATE (is_room_owner="YES") must precede AppointOwner
            self.assertLess(p2_msgids.index("CMD_REQWATCHL_ROOMLIST"), p2_msgids.index("CMD_WATCH_ROOMSTATE"))
            rl_push = next(m for m in s2.pending_pushes if m["msgid"] == "CMD_REQWATCHL_ROOMLIST")
            room_obj = unpackb(rl_push["list_data"][0])
            self.assertEqual(len(room_obj["gamer"]), 1)
            gamer_p2 = unpackb(room_obj["gamer"][0])
            self.assertEqual(gamer_p2["pid"], p2)
            self.assertEqual(gamer_p2["is_room_owner"], "YES")

            # P2 executes sub_140E1D240 AppointOwner flow: CMD_ENTRY_GAME(FALSE) -> CMD_SET_ROOM_OPTION
            s1.pending_pushes.clear()
            s2.pending_pushes.clear()
            self.dispatcher.dispatch(s2, {"msgid": "CMD_ENTRY_GAME", "rqid": 11, "entry": "FALSE"})
            pl_push = next(m for m in s2.pending_pushes if m["msgid"] == "CMD_REQWATCHL_ROOMPLAYERLIST_NTL")
            self.assertEqual(unpackb(pl_push["list_data"][0])["game_entry_no"], -1)

            s1.pending_pushes.clear()
            s2.pending_pushes.clear()
            opt_resp = self.dispatcher.dispatch(
                s2,
                {
                    "msgid": "CMD_SET_ROOM_OPTION",
                    "rqid": 12,
                    "pid": p2,
                    "name": "Room GuestTwo",
                    "password": "",
                    "is_anyplayers": "NO",
                    "auto_start_num": 0,
                    "game_rating_limit": "NONE",
                },
            )
            self.assertEqual(opt_resp["result"], RESULT_OK)
            # Both P1 (back in Match Room List) and P2 receive updated room name
            for sess in (s1, s2):
                rl_upd = next(m for m in sess.pending_pushes if m["msgid"] == "CMD_REQWATCHL_ROOMLIST")
                self.assertEqual(rl_upd["list_type"], "UPDATE")
                self.assertEqual(unpackb(rl_upd["list_data"][0])["name"], "Room GuestTwo")

            # Finally P2 leaves room cleanly -> room deleted and P1 notified via DEL
            s1.pending_pushes.clear()
            self.dispatcher.dispatch(s2, {"msgid": "CMD_LEAVE_ROOM", "rqid": 13})
            self.assertIsNone(self.db.get_room_by_id(room_id))
            rl_del = next(m for m in s1.pending_pushes if m["msgid"] == "CMD_REQWATCHL_ROOMLIST")
            self.assertEqual(rl_del["list_type"], "DEL")
            self.assertEqual(unpackb(rl_del["list_data"][0])["room_id"], room_id)
        finally:
            for s in (s1, s2):
                self.dispatcher.cleanup_session(s)


if __name__ == "__main__":
    unittest.main(verbosity=2)
