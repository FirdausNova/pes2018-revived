"""Lobby and block limits through the command dispatcher."""

import unittest

from pes18_server.config import LobbyConfig, ServerConfig
from pes18_server.database import Database
from pes18_server.handlers import ClientSession, CommandDispatcher
from pes18_server.msgpack_codec import unpackb


class TestLobbyCapacity(unittest.TestCase):
    def setUp(self):
        cfg = ServerConfig(lobbies=[
            LobbyConfig(lobby_id=1, name="Large", player_num_max=101),
            LobbyConfig(lobby_id=4, name="Small", player_num_max=1),
        ])
        self.db = Database(":memory:")
        self.addCleanup(self.db.close)
        self.dispatcher = CommandDispatcher(cfg, self.db)
        self.addCleanup(self.dispatcher.close)

    def player(self, pid):
        session = ClientSession(peer=f"test:{pid}", current_pid=pid)
        self.dispatcher._active_sessions[session.peer] = session
        return session

    def send(self, session, cmd, **fields):
        return self.dispatcher.dispatch(session, {"msgid": cmd, "rqid": 42, **fields})

    def test_full_lobby_allows_rejoin_and_preserves_failed_transfer(self):
        owner, guest = self.player(1), self.player(2)
        self.send(owner, "CMD_JOIN_LOBBY", lobby_id=4)
        self.send(owner, "CMD_JOIN_BLOCK", block_id=1)
        self.assertEqual(self.send(owner, "CMD_JOIN_LOBBY", lobby_id=4)["result"], "NOERR")
        self.assertEqual(owner.extra["block_id"], 1)
        self.send(guest, "CMD_JOIN_LOBBY", lobby_id=1)
        self.send(guest, "CMD_JOIN_BLOCK", block_id=1)
        self.send(guest, "CMD_REQWATCHL_ROOMLIST")
        previous = guest.extra.copy()
        self.assertEqual(self.send(guest, "CMD_JOIN_LOBBY", lobby_id=4), {
            "msgid": "CMD_JOIN_LOBBY", "rqid": 42, "result": "ERR_LOBBYUSERMAX",
        })
        self.assertEqual(guest.current_lobby_id, 1)
        self.assertEqual(guest.extra, previous)
        self.assertEqual(self.db.lobby_members, {1: {2}, 4: {1}})

    def test_disconnect_frees_lobby_and_transfer_requires_new_block_join(self):
        owner, guest = self.player(1), self.player(2)
        self.send(owner, "CMD_JOIN_LOBBY", lobby_id=4)
        self.send(guest, "CMD_JOIN_LOBBY", lobby_id=1)
        self.send(guest, "CMD_JOIN_BLOCK", block_id=1)
        self.dispatcher.cleanup_session(owner)
        self.assertEqual(self.db.lobby_player_count(4), 0)
        self.assertEqual(self.send(guest, "CMD_JOIN_LOBBY", lobby_id=4)["result"], "NOERR")
        self.assertEqual(self.db.lobby_members, {4: {2}})
        self.assertNotIn("block_id", guest.extra)

    def test_full_block_rejoin_rejection_and_disconnect(self):
        players = [self.player(pid) for pid in range(1, 102)]
        for player in players:
            self.send(player, "CMD_JOIN_LOBBY", lobby_id=1)
        guest = players[-1]
        for player in players[:-1]:
            self.assertEqual(self.send(player, "CMD_JOIN_BLOCK", block_id=1)["result"], "NOERR")
        block = unpackb(self.send(guest, "CMD_GET_BLOCKLIST")["bklist"][0])
        self.assertEqual((block["player_num"], block["max_player_num"]), (100, 100))
        self.assertEqual(self.send(players[0], "CMD_JOIN_BLOCK", block_id=1)["result"], "NOERR")
        guest.extra["block_id"] = 2
        self.assertEqual(self.send(guest, "CMD_JOIN_BLOCK", block_id=1), {
            "msgid": "CMD_JOIN_BLOCK", "rqid": 42, "result": "ERR_BLOCKISFULL",
        })
        self.assertEqual(guest.extra["block_id"], 2)
        self.assertEqual(self.db.lobby_player_count(1), 101)
        self.dispatcher.cleanup_session(players[0])
        self.assertEqual(self.send(guest, "CMD_JOIN_BLOCK", block_id=1)["result"], "NOERR")
