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
from pes18_server.msgpack_codec import unpackb


class TestPesLeague(ServerTestCase):
    async def _login_player(
        self, username: str, name: str
    ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter, int, int]:
        r, w = await asyncio.open_connection("127.0.0.1", self.tcp.bound_port)
        seq = 1
        resp, seq = await self._rpc(
            r, w, seq, {"msgid": "CMD_LOGIN", "rqid": 1, "username": username, "svrtype": "MENU"}
        )
        self.assertEqual(resp["result"], RESULT_OK)
        resp, seq = await self._rpc(
            r, w, seq, {"msgid": "CMD_CREATE_PLAYER", "rqid": 2, "name": name}
        )
        pid = int(resp["pid"])
        resp, seq = await self._rpc(
            r, w, seq, {"msgid": "CMD_SET_CURRENTPLAYER", "rqid": 3, "pid": pid}
        )
        self.assertEqual(resp["result"], RESULT_OK)
        return r, w, pid, seq

    async def test_pesleague_menu_and_default_banner(self) -> None:
        r, w, pid, seq = await self._login_player("pl_menu_u1", "PLMenu1")
        try:
            resp, seq = await self._rpc(
                r, w, seq,
                {"msgid": "CMD_JOIN_PESLEAGUE_COMPE_MODE", "rqid": 4, "pid": pid, "compe_mode": "PESLEAGUE"},
            )
            self.assertEqual(resp["result"], RESULT_OK)

            menu, seq = await self._rpc(
                r, w, seq,
                {"msgid": "CMD_GET_PESLEAGUE_MAINMENU_INFO", "rqid": 5, "pid": pid, "mode": "PESLEAGUE"},
            )
            self.assertEqual(menu["division"], "NONE")
            self.assertEqual(menu["new_result"], "NO")

            leave, seq = await self._rpc(
                r, w, seq, {"msgid": "CMD_LEAVE_PESLEAGUE_COMPE_MODE", "rqid": 6, "pid": pid}
            )
            self.assertEqual(leave["result"], RESULT_OK)

            for fname in ("pesLeagueMainBannerDL", "pesLeagueMyCulbMainBannerDL"):
                status, ctype, body = self.http._route("GET", f"/pes18/banner?fname={fname}", b"")
                self.assertEqual(status, 200)
                self.assertEqual(ctype, "image/png")
                self.assertTrue(body.startswith(PNG_MAGIC))
                self.assertLessEqual(len(body), MAX_COMP_ASSET_BYTES)
        finally:
            w.close()
            await w.wait_closed()

    async def test_pesleague_catalog_details_and_join_leave(self) -> None:
        r, w, pid, seq = await self._login_player("pl_cat_u1", "PLCat1")
        try:
            lst, seq = await self._rpc(
                r, w, seq,
                {
                    "msgid": "CMD_GET_PESLEAGUE_COMPE_LIST",
                    "rqid": 4,
                    "pid": pid,
                    "mode": "PESLEAGUE",
                    "start_index": 0,
                    "is_end": "NO",
                    "is_join_only": "NO",
                },
            )
            self.assertEqual(lst["list_num"], 2)
            self.assertEqual(lst["list_max"], 2)
            first = unpackb(lst["compe_list"][0])
            self.assertEqual(first["compe_id"], 101)
            self.assertEqual(first["type"], "MATCHING")
            self.assertEqual(first["is_entry"], "NO")

            info, seq = await self._rpc(
                r, w, seq,
                {"msgid": "CMD_GET_PESLEAGUE_COMPE_INFO", "rqid": 5, "pid": pid, "compe_id": 101, "round_id": 1},
            )
            self.assertEqual(info["entry_compe"], "NO")
            self.assertEqual(unpackb(info["compe_data"])["match_type"], "PES_LEAGUE_MATCH_1VS1")
            self.assertEqual(unpackb(info["compe_regulation"])["ranking_match_num"], 5)
            clan_basic = unpackb(unpackb(info["clan_info"])["basic_settings"])
            owner_uid = unpackb(clan_basic["owner_info"])["user_id"]
            self.assertIsInstance(owner_uid, bytes)
            self.assertIsInstance(unpackb(owner_uid)["psn_user_id"], bytes)

            ov, seq = await self._rpc(
                r, w, seq,
                {"msgid": "CMD_GET_PESLEAGUE_COMPE_OVERVIEW_INFO", "rqid": 6, "pid": pid, "compe_id": 101, "round_id": 1},
            )
            self.assertIn("PES LEAGUE", ov["overview_info"])

            pr, seq = await self._rpc(
                r, w, seq,
                {"msgid": "CMD_GET_PESLEAGUE_COMPE_PARTICIPATION_RIGHT", "rqid": 7, "pid": pid, "compe_id": 101, "round_id": 1},
            )
            pr_obj = unpackb(pr["participation_right"])
            self.assertEqual(pr_obj["is_get"], "NO")
            owner_nm = unpackb(pr_obj["clan_owner_name"])
            self.assertIsInstance(owner_nm["npid"], bytes)
            self.assertIsInstance(unpackb(owner_nm["npid"])["handler"], bytes)
            self.assertIsInstance(owner_nm["psn_user_id"], bytes)

            tl, seq = await self._rpc(
                r, w, seq,
                {"msgid": "CMD_GET_PESLEAGUE_COMPE_TEAM_LIST", "rqid": 8, "pid": pid, "compe_id": 101, "round_id": 1},
            )
            self.assertEqual(tl["team_list_num"], 478)

            join_c, seq = await self._rpc(
                r, w, seq,
                {"msgid": "CMD_JOIN_PESLEAGUE_COMPE", "rqid": 9, "pid": pid, "compe_id": 101, "round_id": 1, "team_id": 103},
            )
            self.assertEqual(join_c["result"], RESULT_OK)

            info2, seq = await self._rpc(
                r, w, seq,
                {"msgid": "CMD_GET_PESLEAGUE_COMPE_INFO", "rqid": 10, "pid": pid, "compe_id": 101, "round_id": 1},
            )
            self.assertEqual(info2["entry_compe"], "YES")
            self.assertEqual(info2["team_id"], 103)

            leave_c, seq = await self._rpc(
                r, w, seq,
                {"msgid": "CMD_LEAVE_PESLEAGUE_COMPE", "rqid": 11, "pid": pid, "compe_id": 101, "round_id": 1},
            )
            self.assertEqual(leave_c["result"], RESULT_OK)
            self.assertIsNone(self.db.get_pesleague_entry(101, 1, pid))
        finally:
            w.close()
            await w.wait_closed()

    async def test_pesleague_1vs1_menu_rankings_results_and_rewards(self) -> None:
        r, w, pid, seq = await self._login_player("pl_stats_u1", "PLStats1")
        try:
            resp, seq = await self._rpc(
                r, w, seq,
                {"msgid": "CMD_JOIN_PESLEAGUE_COMPE", "rqid": 4, "pid": pid, "compe_id": 101, "round_id": 1, "team_id": 101},
            )
            self.assertEqual(resp["result"], RESULT_OK)
            self.db.record_pesleague_match_result(101, 1, pid, goals_for=3, goals_against=1)

            ad, seq = await self._rpc(
                r, w, seq, {"msgid": "CMD_GET_ONLINE_AD_FILE", "rqid": 5, "pid": pid, "compe_id": 101, "round_id": 1}
            )
            self.assertEqual(ad["ad_banner_file_name"], "")

            m1v1, seq = await self._rpc(
                r, w, seq,
                {"msgid": "CMD_GET_PESLEAGUE_1VS1_MAINMENU_INFO", "rqid": 6, "pid": pid, "compe_id": 101, "round_id": 1},
            )
            self.assertGreater(m1v1["compe_end_time"], m1v1["matching_first_date"])
            self.assertEqual(m1v1["matching_time"], 86400)
            self.assertEqual(m1v1["team_id"], 101)
            self.assertEqual(m1v1["point"], 3)
            self.assertEqual(m1v1["win_count"], 1)
            self.assertEqual(m1v1["rank_type"], "POINT")

            rk, seq = await self._rpc(
                r, w, seq,
                {"msgid": "CMD_GET_PESLEAGUE_COMPE_RANKING", "rqid": 7, "pid": pid, "compe_id": 101, "round_id": 1},
            )
            self.assertEqual(rk["list_num"], 1)
            top = unpackb(rk["rank_list"][0])
            self.assertEqual(top["pid"], pid)
            self.assertEqual(top["rank"], 1)
            self.assertEqual(top["point"], 3)
            self.assertEqual(top["diff_score"], 2)
            self.assertEqual(top["is_mydata"], "YES")

            rk_id, seq = await self._rpc(
                r, w, seq,
                {"msgid": "CMD_GET_PESLEAGUE_COMPE_RANKING_BYID", "rqid": 8, "pid": pid, "compe_id": 101, "round_id": 1},
            )
            self.assertEqual(rk_id["list_num"], 1)

            res, seq = await self._rpc(
                r, w, seq,
                {"msgid": "CMD_GET_PESLEAGUE_COMPE_RESULT_LIST", "rqid": 9, "pid": pid, "mode": "PESLEAGUE"},
            )
            self.assertEqual(res["result_list_num"], 0)

            rw_info, seq = await self._rpc(
                r, w, seq,
                {"msgid": "CMD_GET_PESLEAGUE_COMPE_REWARD_INFO", "rqid": 10, "pid": pid, "compe_id": 101, "round_id": 1},
            )
            self.assertIn("GP", rw_info["reward_info"])

            rw_list, seq = await self._rpc(
                r, w, seq,
                {"msgid": "CMD_GET_PESLEAGUE_COMPE_REWARD_LIST", "rqid": 11, "pid": pid, "compe_id": 101, "round_id": 1},
            )
            self.assertEqual(rw_list["reward_list_num"], 0)
        finally:
            w.close()
            await w.wait_closed()


if __name__ == "__main__":
    unittest.main(verbosity=2)
