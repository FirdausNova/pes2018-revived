"""Unit & protocol tests for PES LEAGUE mode handlers and banner assets."""

from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import ServerTestCase
from pes18_server.competition_store.constants import MAX_COMP_ASSET_BYTES, PNG_MAGIC
from pes18_server.config import RESULT_OK


class TestPesLeague(ServerTestCase):
    async def test_pesleague_menu_commands_and_default_banner(self) -> None:
        r, w = await asyncio.open_connection("127.0.0.1", self.tcp.bound_port)
        seq = 1
        try:
            resp, seq = await self._rpc(
                r, w, seq, {"msgid": "CMD_LOGIN", "rqid": 1, "username": "pl_u1", "svrtype": "MENU"}
            )
            self.assertEqual(resp["result"], RESULT_OK)

            resp, seq = await self._rpc(
                r, w, seq, {"msgid": "CMD_CREATE_PLAYER", "rqid": 2, "name": "PLPlayer1"}
            )
            self.assertEqual(resp["result"], RESULT_OK)
            pid = int(resp["pid"])

            resp, seq = await self._rpc(
                r, w, seq, {"msgid": "CMD_SET_CURRENTPLAYER", "rqid": 3, "pid": pid}
            )
            self.assertEqual(resp["result"], RESULT_OK)

            join_resp, seq = await self._rpc(
                r,
                w,
                seq,
                {
                    "msgid": "CMD_JOIN_PESLEAGUE_COMPE_MODE",
                    "rqid": 4,
                    "pid": pid,
                    "compe_mode": "PES_LEAGUE",
                },
            )
            self.assertEqual(join_resp["result"], RESULT_OK)

            menu_resp, seq = await self._rpc(
                r,
                w,
                seq,
                {
                    "msgid": "CMD_GET_PESLEAGUE_MAINMENU_INFO",
                    "rqid": 5,
                    "pid": pid,
                    "mode": "PES_LEAGUE_COMPE",
                },
            )
            self.assertEqual(menu_resp["result"], RESULT_OK)
            self.assertEqual(menu_resp["division"], "NONE")
            self.assertEqual(menu_resp["new_result"], "NO")

            list_resp, seq = await self._rpc(
                r,
                w,
                seq,
                {
                    "msgid": "CMD_GET_PESLEAGUE_COMPE_LIST",
                    "rqid": 6,
                    "pid": pid,
                    "mode": "PES_LEAGUE_COMPE",
                    "start_index": 0,
                    "is_end": "NO",
                    "is_join_only": "NO",
                },
            )
            self.assertEqual(list_resp["result"], RESULT_OK)
            self.assertEqual(list_resp["mode"], "PES_LEAGUE_COMPE")
            self.assertEqual(list_resp["compe_list"], [])
            self.assertEqual(list_resp["list_num"], 0)
            self.assertEqual(list_resp["list_max"], 0)

            leave_resp, seq = await self._rpc(
                r,
                w,
                seq,
                {"msgid": "CMD_LEAVE_PESLEAGUE_COMPE_MODE", "rqid": 7, "pid": pid},
            )
            self.assertEqual(leave_resp["result"], RESULT_OK)

            for fname in ("pesLeagueMainBannerDL", "pesLeagueMyCulbMainBannerDL"):
                status, ctype, body = self.http._route(
                    "GET", f"/pes18/banner?fname={fname}", b""
                )
                self.assertEqual(status, 200)
                self.assertEqual(ctype, "image/png")
                self.assertTrue(body.startswith(PNG_MAGIC))
                self.assertLessEqual(len(body), MAX_COMP_ASSET_BYTES)
        finally:
            w.close()
            await w.wait_closed()


if __name__ == "__main__":
    unittest.main(verbosity=2)
