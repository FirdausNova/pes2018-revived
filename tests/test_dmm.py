"""DMM read receipts and notification publishing."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import ServerTestCase
from pes18_server.config import RESULT_OK
from pes18_server.database import Database
from pes18_server.handlers import ClientSession
from pes18_server.msgpack_codec import unpackb


class TestDmm(ServerTestCase):
    def player(self, name):
        session = ClientSession(peer=name)
        self.dispatcher.dispatch(session, {"msgid": "CMD_CREATE_PLAYER", "name": name})
        self.assertIsNotNone(session.current_pid)
        return session

    def notifications(self, session):
        resp = self.dispatcher.dispatch(session, {"msgid": "CMD_GET_DMM_NOTIFICATION", "pid": session.current_pid})
        self.assertEqual(resp["info_list_num"], len(resp["info_list"]))
        return list(map(unpackb, resp["info_list"]))

    def receipt(self, session, ids, **overrides):
        return self.dispatcher.dispatch(session, {
            "msgid": "CMD_SET_DMM_NOTIFICATION_READ", "rqid": 32,
            "pid": session.current_pid, "id_list_size": len(ids), "id_list": ids, **overrides,
        })

    async def test_receipts_survive_reopen_and_are_player_specific(self):
        a, b = self.player("Alice"), self.player("Bob")
        item, = self.notifications(a)
        nid = item["id"]
        for _ in range(2):
            self.assertEqual(self.receipt(a, [nid, nid]), {
                "msgid": "CMD_SET_DMM_NOTIFICATION_READ", "rqid": 32, "result": RESULT_OK,
            })
        self.assertEqual(self.notifications(a), [])
        self.assertEqual(self.notifications(b)[0]["id"], nid)
        other = Database(self.cfg.db_path)
        try:
            self.assertTrue(other.has_read_dmm(a.current_pid, nid))
            self.assertFalse(other.has_read_dmm(b.current_pid, nid))
        finally:
            other.close()

    async def test_reject_invalid_receipts_and_ignore_unknown_ids(self):
        a, b = self.player("Alice"), self.player("Bob")
        nid = self.notifications(a)[0]["id"]
        for extra in ({"pid": b.current_pid}, {"id_list_size": 2}, {"id_list": [str(nid)]},
                      {"id_list": [True]}, {"id_list": None}):
            self.assertNotEqual(self.receipt(a, [nid], **extra)["result"], RESULT_OK)
        self.assertEqual(self.receipt(a, [nid + 1])["result"], RESULT_OK)
        self.assertFalse(self.db.has_read_dmm(a.current_pid, nid + 1))
        self.assertTrue(self.notifications(a))
        self.assertTrue(self.notifications(b))
