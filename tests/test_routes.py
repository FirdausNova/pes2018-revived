"""Smoke tests for CommandDispatcher route table integrity."""

from __future__ import annotations

import asyncio
import struct
import sys
import unittest
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import ServerTestCase
from pes18_server.config import RESULT_OK
from pes18_server.handlers import ClientSession
from pes18_server.msgpack_codec import unpackb


class TestRoutes(ServerTestCase):
    async def test_dmm_notification_and_image_urls(self) -> None:
        self.cfg.http_port = self.http.bound_port
        reader, writer = await asyncio.open_connection("127.0.0.1", self.tcp.bound_port)
        try:
            listing, seq = await self._rpc(reader, writer, 0, {"msgid": "CMD_GET_URLLIST", "rqid": 7})
            notif, _ = await self._rpc(reader, writer, seq, {"msgid": "CMD_GET_DMM_NOTIFICATION", "rqid": 8})
        finally:
            writer.close()
            await writer.wait_closed()

        urls = {item["type"]: item["url"] for item in map(unpackb, listing["ulist"])}
        self.assertEqual(len({urls[k] for k in ("BANNER", "DMM_TOP", "DMM_BODY")}), 3)
        self.assertEqual(notif["result"], RESULT_OK)
        self.assertEqual(notif["rqid"], 8)
        self.assertEqual(notif["info_list_num"], 1)
        packed, = notif["info_list"]
        row = unpackb(packed)
        self.assertEqual(row["type"], "EXTRA_EVENT")
        self.assertIsInstance(row["id"], int)
        self.assertGreater(row["date"], 0)
        self.assertEqual(row["compe_time"], 0)
        for field in ("title", "body", "panel_body", "compe_name", "link_url"):
            self.assertIsInstance(row[field], str)
        self.assertEqual(unpackb(row["storelinkinfo"]), {"link": "", "service_id": 0})

        def fetch(url: str) -> bytes:
            with urllib.request.urlopen(url, timeout=3) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(response.headers.get_content_type(), "image/png")
                return response.read()

        # The game requests BODY for the Home tile and TOP for the detail strip.
        for key, size in (("DMM_BODY", (594, 264)), ("DMM_TOP", (1422, 132))):
            png = await asyncio.to_thread(fetch, f"{urls[key]}?fname={row['id']}")
            self.assertLess(len(png), 250_000)
            self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertEqual(struct.unpack_from(">II", png, 16), size)
            self.assertTrue(png.endswith(b"IEND\xaeB`\x82"))
            for query in ("", "?fname=99999", "?fname=pesLeagueMainBannerDL"):
                self.assertEqual(self.http._route("GET", urls[key] + query, b"")[0], 404)
        self.assertEqual(self.http._route("GET", f"{urls['BANNER']}?fname={row['id']}", b"")[0], 404)

    async def test_dispatcher_routes_smoke(self) -> None:
        routes = self.dispatcher._routes
        self.assertEqual(len(routes), 345)
        for msgid, handler in routes.items():
            self.assertTrue(msgid.startswith("CMD_"), f"Unexpected route key: {msgid}")
            self.assertTrue(callable(handler), f"Handler for {msgid} is not callable")
        for required in (
            "CMD_GET_SVRLIST",
            "CMD_LOGIN",
            "CMD_GET_PLAYERINFO",
            "CMD_SET_GAMEPLAN",
            "CMD_GET_GAMEPLAN",
            "CMD_GET_LOBBYLIST",
            "CMD_GET_BLOCKLIST",
            "CMD_CREATEJOIN_ROOM",
            "CMD_JOIN_ROOM_NTL",
            "CMD_ENTRY_GAME",
            "CMD_SET_GAMEMEMBER",
            "CMD_SEND_SYSTEM_NOTICE",
            "CMD_GET_PLAYER_PARAMETERLIST",
            "CMD_GET_MATCHID",
            "CMD_ADD_SCORE",
            "CMD_ADD_FOUL",
            "CMD_GET_GAMERESULTS",
            "CMD_REQ_GAMEADDPOINT",
            "CMD_GET_GAME_TEAM_LIST",
            "CMD_GET_OFTEN_USED_TEAM_LIST",
            "CMD_GET_QUICKMATCHOPTION",
            "CMD_SET_QUICKMATCHOPTION",
            "CMD_START_MATCHING",
            "CMD_CANCEL_MATCHING",
            "CMD_WATCH_MATCHING",
            "CMD_WATCH_MATCHING_CONDITION",
            "CMD_GET_GAMERELAY",
            "CMD_SET_GAMERELAY_CHECK_RES",
            "CMD_WATCH_GAMERELAY_CHECK_RES",
            "CMD_SEND_MATCHING_RESULT",
            "CMD_GET_DIVISION_INFO",
            "CMD_GET_DIVISION_POINT_INFO",
            "CMD_FINISH_SEASON",
            "CMD_GET_COMPLG_LIST",
            "CMD_GET_COMPLG_INFO",
            "CMD_GET_COMPLG_MYENTRY_COMPEID",
            "CMD_JOIN_COMPLG_MODE",
            "CMD_JOIN_COMPLG",
            "CMD_LEAVE_COMPLG",
            "CMD_SET_COMPLG_TEAM",
            "CMD_GET_COMPLG_TEAM_DATA",
            "CMD_REQWATCH_COMPLG_PLAYERNUM",
            "CMD_GET_COMPLG_PRE_RESULTS",
            "CMD_GET_COMPLG_MYRESULTS",
            "CMD_GET_COMPLG_TOURNAMENT",
            "CMD_GET_COMPLG_TEAMRANKING",
            "CMD_JOIN_PESLEAGUE_COMPE_MODE",
            "CMD_LEAVE_PESLEAGUE_COMPE_MODE",
            "CMD_GET_PESLEAGUE_MAINMENU_INFO",
            "CMD_GET_PESLEAGUE_COMPE_LIST",
            "CMD_GET_PESLEAGUE_COMPE_INFO",
            "CMD_GET_PESLEAGUE_COMPE_OVERVIEW_INFO",
            "CMD_GET_PESLEAGUE_COMPE_PARTICIPATION_RIGHT",
            "CMD_GET_PESLEAGUE_COMPE_TEAM_LIST",
            "CMD_JOIN_PESLEAGUE_COMPE",
            "CMD_LEAVE_PESLEAGUE_COMPE",
            "CMD_GET_PESLEAGUE_1VS1_MAINMENU_INFO",
            "CMD_GET_PESLEAGUE_COMPE_RANKING",
            "CMD_GET_PESLEAGUE_COMPE_RANKING_BYID",
            "CMD_GET_PESLEAGUE_COMPE_RESULT_LIST",
            "CMD_GET_PESLEAGUE_COMPE_REWARD_INFO",
            "CMD_GET_PESLEAGUE_COMPE_REWARD_LIST",
            "CMD_GET_ONLINE_AD_FILE",
            "CMD_GET_COOP_MAINMENU_INFO",
            "CMD_GET_COOP_ROOMLIST",
            "CMD_CREATEJOIN_COOP_ROOM",
            "CMD_JOIN_COOP_ROOM",
            "CMD_REQWATCHL_COOP_ROOM_MEMBER",
            "CMD_START_COOP_MATCHING",
            "CMD_CANCEL_COOP_MATCHING",
            "CMD_START_COOP_GROUP_MATCHING",
            "CMD_START_COOP_VSCOM_OPPONENT",
            "CMD_GET_COOP_LEVEL_RESULT",
            "CMD_CREATE_CLAN",
            "CMD_GET_CLAN_LIST",
            "CMD_GET_FOLLOW_LIST",
            "CMD_FOLLOW_USER",
            "CMD_LOCK_FOLLOW_USER",
            "CMD_GET_MATCH_ANALYZE",
            "CMD_SEND_MATCH_ANALYZE",
            "CMD_SET_GAMEPLAYER_PLAYTIME",
            "CMD_GET_STORE_PRODUCT_LIST",
            "CMD_GET_STORE_TRANSACTION_STATE",
            "CMD_START_STORE_TRANSACTION",
            "CMD_END_STORE_TRANSACTION",
            "CMD_ROLLBACK_STORE_TRANSACTION",
            "CMD_SEND_STORE_TRANSACTION_ERROR_INFO",
            "CMD_GET_GAMERELAY_QUALITYCHECKLIST",
            "CMD_GET_MYCLUB_COMMENTARY_INFO",
            "CMD_JOIN_COMPEV_MODE",
            "CMD_LEAVE_COMPEV_MODE",
            "CMD_GET_COMPEV_MYENTRY_COMPEID",
            "CMD_GET_COMPEV_LIST",
            "CMD_GET_COMPEV_INFO",
            "CMD_JOIN_COMPEV",
            "CMD_LEAVE_COMPEV",
            "CMD_REENTRY_COMPEV",
            "CMD_GET_COMPEV_MAINMENU_INFO",
            "CMD_SYNC_COMPEV_PROGRESS",
            "CMD_GET_MYCLUB_HISTORYLIST",
            "CMD_SEND_MYCLUB_MATCH_RATING",
            "CMD_RECV_MYCLUB_ACHIEVEMENT_BONUS",
            "CMD_SEND_MYCLUB_READ_ACHIEVEMENTLIST",
            "CMD_SET_MYCLUB_ACHIEVEMENT",
            "CMD_SET_MYCLUB_WISHLIST_AT_TOP",
            "CMD_UPDATE_MYCLUB_COACH_CONTRACT",
            "CMD_USE_MYCLUB_SPECIAL_TRAINING_COACH_ITEM",
            "CMD_GET_MYCLUB_INCREASED_COINLIST",
            "CMD_RESET_MYCLUB_TEAM",
            "CMD_GET_MYCLUB_DEFAULT_COACHLIST",
            "CMD_CREATE_MYCLUB_TEAM",
            "CMD_SEND_MYCLUB_PROGRESS_STATUS",
            "CMD_GET_ENTRY_GAME",
            "CMD_SET_GAMEMEMBERENV",
            "CMD_GET_ROOM_BESTPLAYER",
            "CMD_SET_POSITION_RATING",
            "CMD_GET_POSITION_RATING",
            "CMD_SEND_KICK_REQUEST",
            "CMD_DISCONNECT",
        ):
            self.assertIn(required, routes)

        s = ClientSession(peer="10.0.0.99:50099")
        self.assertEqual(
            self.dispatcher.dispatch(s, {"msgid": "CMD_SET_GAMEPLAYER_PLAYTIME", "rqid": 1})["result"],
            RESULT_OK,
        )
        prod = self.dispatcher.dispatch(s, {"msgid": "CMD_GET_STORE_PRODUCT_LIST", "rqid": 2})
        self.assertEqual(prod["product_list_num"], 6)
        self.assertEqual(len(prod["product_list"]), 6)
        tx = self.dispatcher.dispatch(s, {"msgid": "CMD_GET_STORE_TRANSACTION_STATE", "rqid": 3})
        self.assertEqual(tx["used_present_product_id_list_num"], 0)
        self.assertEqual(tx["used_present_product_id_list"], [])
        ql = self.dispatcher.dispatch(s, {"msgid": "CMD_GET_GAMERELAY_QUALITYCHECKLIST", "rqid": 4})
        self.assertEqual(ql["quality_check_data_num"], 0)
        self.assertEqual(ql["quality_list_num"], 0)
        ma = self.dispatcher.dispatch(s, {"msgid": "CMD_GET_MATCH_ANALYZE", "rqid": 5})
        self.assertEqual(ma["analyze_data_size"], 0)
        self.assertEqual(ma["analyze_data_list"], [])
        self.assertEqual(
            self.dispatcher.dispatch(s, {"msgid": "CMD_SEND_MATCH_ANALYZE", "rqid": 6})["result"],
            RESULT_OK,
        )

    async def test_position_rating_and_menu_command_schemas(self) -> None:
        s = ClientSession(peer="10.0.0.99:50099")
        pr = self.dispatcher.dispatch(s, {"msgid": "CMD_GET_POSITION_RATING", "rqid": 7})
        self.assertEqual(pr["pos_rating_list"], [])
        self.assertEqual(pr["total_position_rating"], 0)
        self.assertEqual(pr["total_position_match_num"], 0)

        news = self.dispatcher.dispatch(s, {"msgid": "CMD_GET_DMM_ONLINE_NEWS", "rqid": 9})
        self.assertEqual(news["news_info"], [])

        warn = self.dispatcher.dispatch(s, {"msgid": "CMD_GET_MANNER_WARN", "rqid": 10})
        self.assertEqual(warn["warn_kind"], "NONE")

        env = self.dispatcher.dispatch(s, {"msgid": "CMD_GET_MATCH_ANALYZE_ENV", "rqid": 11})
        self.assertEqual(len(env["posession"]), 3)
        self.assertEqual(env["favorite_play_rate"], 10)

        bml = self.dispatcher.dispatch(s, {"msgid": "CMD_REQWATCHL_BLOCK_MATCH_LIST", "rqid": 12})
        self.assertEqual(bml["list_type"], "ADD")
        self.assertEqual(bml["list_key_name"], "room_id")
        self.assertEqual(bml["list_data"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
