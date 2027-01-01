"""DMM read receipts and notification publishing."""

import asyncio
import base64
import json
import struct
import sys
import zlib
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

    def editor(self, **changes):
        item = self.db.get_dmm()
        values = {key: item[key] for key in ("title", "panel_body", "body", "revision")}
        return {**values, "active": bool(item["active"]), **changes}

    def save(self, values):
        status, _, raw = self.http._route("POST", "/admin/dmm/save", json.dumps(values).encode())
        return status, json.loads(raw)

    def image(self, slot, nid):
        return self.http._route("GET", f"/pes18/dmm/{slot}?fname={nid}", b"")

    async def test_editor_publishing_and_visibility(self):
        a = self.player("Alice")
        nid = self.notifications(a)[0]["id"]
        self.receipt(a, [nid])
        self.assertEqual(self.save(self.editor(active=False))[0], 200)
        self.assertEqual(self.notifications(self.player("Bob")), [])
        self.assertEqual(self.image("top", nid)[0], 404)
        self.assertEqual(self.image("body", nid)[0], 404)
        self.assertEqual(self.http._route("GET", "/admin/dmm/body", b"")[0], 200)
        self.assertEqual(self.save(self.editor(active=True))[1]["id"], nid)
        self.assertEqual(self.notifications(a), [])
        payload = self.editor(title='Test "1"', panel_body="Latest", body="One\n</textarea><script>bad()")
        status, result = self.save(payload)
        self.assertEqual(status, 200)
        self.assertGreater(result["id"], nid)
        self.assertEqual(self.save(payload)[0], 400)  # stale editor
        self.receipt(a, [nid])
        item, = self.notifications(a)
        self.assertEqual(item["id"], result["id"])
        for key in ("title", "body", "panel_body"):
            self.assertEqual(item[key], payload[key])
        self.assertEqual(self.image("top", nid)[0], 404)
        page = self.http._route("GET", "/admin", b"")[2]
        self.assertIn(b'dmm-form', page)
        self.assertIn(b'&lt;/textarea&gt;&lt;script&gt;', page)
        self.assertNotIn(b'<script>bad()', page)

    @staticmethod
    def png(width, height, length=0):
        def chunk(name, data):
            return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))
        head = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
        data = zlib.compress(bytes((width * 3 + 1) * height))
        png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", data)
        if length:
            png += chunk(b"tEXt", b"Note\0" + b"a" * (length - len(png) - 29))
        return png + chunk(b"IEND", b"")

    async def test_editor_language_keys_and_error_parameters(self):
        page = self.http._route("GET", "/admin", b"")[2].decode()
        js = self.http._route("GET", "/admin/assets/admin_i18n.js", b"")[2].decode()
        for key in ("title", "panel_body", "body", "top", "body_image", "active", "save"):
            self.assertIn(f'data-i18n="dmm.{key}"', page)
            self.assertEqual(js.count(f'"dmm.{key}":'), 2)
        self.assertIn('"dmm.save": "Save notification"', js)
        status, error = self.save(self.editor(body_image=base64.b64encode(self.png(594, 264)).decode()))
        self.assertEqual(status, 400)
        self.assertEqual(error["code"], "dimensions")
        self.assertEqual(error["args"], {"width": 1422, "height": 132})

    async def test_reject_bad_upload_without_partial_save(self):
        old = self.db.get_dmm(images=True)
        top = self.png(594, 264)
        body = self.png(1422, 132)
        for bad in (b"not PNG", top, body[:24], body[:-1], body[:-2] + b"xx", self.png(1422, 132, 250001)):
            values = self.editor(title="Don't save", top=base64.b64encode(top).decode(),
                                 body_image=base64.b64encode(bad).decode())
            self.assertEqual(self.save(values)[0], 400)
        for values in (self.editor(active="false"), self.editor(title=" "), self.editor(top="!")):
            self.assertEqual(self.save(values)[0], 400)
        self.assertEqual(old, self.db.get_dmm(images=True))

    async def test_http_upload_both_at_limit_and_persist(self):
        top = self.png(594, 264, 250000)
        body = self.png(1422, 132, 250000)
        payload = json.dumps(self.editor(top=base64.b64encode(top).decode(),
                                         body_image=base64.b64encode(body).decode())).encode()
        self.cfg.admin_token = "dmm-test"

        async def upload(auth, data):
            reader, writer = await asyncio.open_connection("127.0.0.1", self.http.bound_port)
            headers = (f"POST /admin/dmm/save HTTP/1.1\r\nHost: 127.0.0.1:{self.http.bound_port}\r\n"
                       f"Authorization: Bearer {auth}\r\nContent-Type: application/json\r\n"
                       f"Content-Length: {len(data)}\r\n\r\n")
            writer.write(headers.encode() + data)
            try:
                return await asyncio.wait_for(reader.read(), timeout=5)
            finally:
                writer.close()
                await writer.wait_closed()

        before = self.db.get_dmm()["id"]
        self.assertTrue((await upload("wrong", b"{}")).startswith(b"HTTP/1.1 401"))
        self.assertEqual(before, self.db.get_dmm()["id"])
        response = await upload("dmm-test", payload)
        self.assertTrue(response.startswith(b"HTTP/1.1 200"), response[:180])
        nid = self.db.get_dmm()["id"]
        self.assertGreater(nid, before)
        self.assertEqual(self.image("top", nid)[2], top)
        self.assertEqual(self.image("body", nid)[2], body)
        other = Database(self.cfg.db_path)
        try:
            self.assertEqual(other.get_dmm(images=True), self.db.get_dmm(images=True))
        finally:
            other.close()
