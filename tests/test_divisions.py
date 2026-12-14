"""Unit and end-to-end tests for Online Divisions, DP4.00 team catalog, and HTTP rankings."""

from __future__ import annotations

import asyncio
import json
import sys
import unittest
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import ServerTestCase
from pes18_server.config import RESULT_OK
from pes18_server.handlers import ClientSession
from pes18_server.msgpack_codec import unpackb
from pes18_server.team_data import GAME_TEAMS, get_team_info


class TestOnlineDivisions(ServerTestCase):
    def _login_player(self, peer: str, username: str, pname: str) -> tuple[ClientSession, int]:
        s = ClientSession(peer=peer)
        self.dispatcher._active_sessions[s.peer] = s
        self.dispatcher.dispatch(s, {"msgid": "CMD_LOGIN", "rqid": 1, "username": username})
        pid = self.dispatcher.dispatch(s, {"msgid": "CMD_CREATE_PLAYER", "rqid": 2, "name": pname})["pid"]
        self.dispatcher.dispatch(s, {"msgid": "CMD_SET_CURRENTPLAYER", "rqid": 3, "name": pname})
        return s, pid

    async def _http_post_json(self, path: str, form: dict[str, str]) -> dict:
        data = urllib.parse.urlencode(form).encode("utf-8")
        reader, writer = await asyncio.open_connection("127.0.0.1", self.http.bound_port)
        req = (
            f"POST {path} HTTP/1.1\r\n"
            f"Host: 127.0.0.1\r\n"
            f"Content-Type: application/x-www-form-urlencoded\r\n"
            f"Content-Length: {len(data)}\r\n"
            f"\r\n"
        ).encode("latin1") + data
        writer.write(req)
        await writer.drain()
        raw = await asyncio.wait_for(reader.read(65536), timeout=3.0)
        writer.close()
        await writer.wait_closed()
        header, body = raw.split(b"\r\n\r\n", 1)
        self.assertIn(b"200 OK", header)
        return json.loads(body.decode("utf-8"))

    async def test_division_info_and_point_info_schemas(self) -> None:
        s1, p1 = self._login_player("10.0.2.1:50101", "div_info_user", "DivPlayer")
        try:
            # Verify URL list exposes all 4 ranking endpoints
            urllist = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_URLLIST", "rqid": 4})
            url_types = {unpackb(b)["type"]: unpackb(b)["url"] for b in urllist["ulist"]}
            for key in ("DIVISION_RANK", "DIVISION_RANK_BYID", "RANK", "RANK_BYID"):
                self.assertIn(key, url_types)

            # Verify CMD_GET_DIVISION_INFO initial D12 state
            info = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_DIVISION_INFO", "rqid": 5, "pid": p1})
            self.assertEqual(info["result"], RESULT_OK)
            self.assertEqual(info["name"], "DivPlayer")
            self.assertEqual(unpackb(info["psn_user_id"])["account_id"], p1)

            dinfo = unpackb(info["division_info"])
            self.assertEqual(dinfo["division"], "D12")
            self.assertEqual(dinfo["demotion_point"], 0)
            self.assertEqual(dinfo["promotion_point"], 1000)
            self.assertEqual(dinfo["doublerank_promotion_point"], 2000)
            self.assertEqual(dinfo["other_match_num"], 10)
            self.assertEqual(dinfo["match_history_list"], [])
            mrec = unpackb(dinfo["match_record"])
            self.assertEqual(mrec["rating"], 400)

            # Verify CMD_GET_DIVISION_POINT_INFO returns 12 divisions
            pinfo = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_DIVISION_POINT_INFO", "rqid": 6})
            self.assertEqual(pinfo["result"], RESULT_OK)
            self.assertGreaterEqual(pinfo["server_num"], 1)
            self.assertEqual(len(pinfo["division_list"]), 12)
            divs = [unpackb(b) for b in pinfo["division_list"]]
            self.assertEqual([d["division_type"] for d in divs], [f"D{i}" for i in range(1, 13)])
            self.assertEqual(divs[-1]["point"], 1000)
            self.assertGreaterEqual(divs[-1]["rank"], 1)
        finally:
            self.dispatcher.cleanup_session(s1)

    async def test_online_divisions_match_season_and_http_rankings(self) -> None:
        s1, p1 = self._login_player("10.0.2.10:50110", "div_home", "DivHome")
        s2, p2 = self._login_player("10.0.2.11:50111", "div_away", "DivAway")
        try:
            # Match two players in Online Divisions (OC_RANK)
            self.dispatcher.dispatch(s1, {"msgid": "CMD_START_MATCHING", "rqid": 4, "pid": p1, "matching_type": "OC_RANK"})
            self.dispatcher.dispatch(s2, {"msgid": "CMD_START_MATCHING", "rqid": 4, "pid": p2, "matching_type": "OC_RANK"})
            self.assertEqual(s1.pending_pushes[-1]["matching_state"], "FINISH")
            self.assertEqual(s2.pending_pushes[-1]["matching_state"], "FINISH")
            s1.pending_pushes.clear()
            s2.pending_pushes.clear()

            # Complete GameRelay check + team select (Arsenal 101 vs Barcelona 108) + 2-1 Home win
            self.dispatcher.dispatch(
                s1,
                {"msgid": "CMD_SET_GAMERELAY_CHECK_RES", "rqid": 5, "pid": p1, "game_sycom": "P2P", "error_code": "NOERR"},
            )
            self.dispatcher.dispatch(
                s2,
                {"msgid": "CMD_SET_GAMERELAY_CHECK_RES", "rqid": 5, "pid": p2, "game_sycom": "P2P", "error_code": "NOERR"},
            )
            self.dispatcher.dispatch(s1, {"msgid": "CMD_SET_GAMEMEMBER", "rqid": 6})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_SET_GAMETEAM", "rqid": 7, "home_team_id": 101, "away_team_id": 108})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_ADD_SCORE", "rqid": 8, "goal_side": "HOME", "gtimer": 1200})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_ADD_SCORE", "rqid": 9, "goal_side": "AWAY", "gtimer": 3600})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_ADD_SCORE", "rqid": 10, "goal_side": "HOME", "gtimer": 6000})
            self.dispatcher.dispatch(s1, {"msgid": "CMD_CHANGE_GAMEPHASE", "rqid": 11, "phase": "END", "gtimer": 18000})
            self.dispatcher.dispatch(s2, {"msgid": "CMD_CHANGE_GAMEPHASE", "rqid": 6, "phase": "END", "gtimer": 18000})

            # Match history recorded as RANK_MATCH
            hist_rank = self.db.get_match_history(p1, game_res_type="RANK", limit=5)
            self.assertEqual(len(hist_rank), 1)
            self.assertEqual(hist_rank[0].match_category, "RANK_MATCH")

            # Division info updated for both home (WIN +team pts) and away (LOSE +0)
            expected_home_pts = get_team_info(101)[1]
            info1 = unpackb(
                self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_DIVISION_INFO", "rqid": 12, "pid": p1})["division_info"]
            )
            info2 = unpackb(
                self.dispatcher.dispatch(s2, {"msgid": "CMD_GET_DIVISION_INFO", "rqid": 7, "pid": p2})["division_info"]
            )
            self.assertEqual(info1["other_match_num"], 9)
            self.assertEqual(len(info1["match_history_list"]), 1)
            m1 = unpackb(info1["match_history_list"][0])
            self.assertEqual(m1["division_point"], expected_home_pts)
            self.assertEqual(m1["enemy_team_id"], 108)
            self.assertEqual(m1["enemy_side"], "AWAY")
            self.assertEqual(m1["enemy_name"], "DivAway")
            self.assertEqual(m1["home_score"], 2)
            self.assertEqual(m1["away_score"], 1)
            self.assertEqual(m1["win_lose"], "WIN")

            m2 = unpackb(info2["match_history_list"][0])
            self.assertEqual(m2["division_point"], 0)
            self.assertEqual(m2["enemy_side"], "HOME")
            self.assertEqual(m2["win_lose"], "LOSE")

            # Verify HTTP JSON Ranking endpoints (IDA-verified nested user schema)
            div_rank = await self._http_post_json(
                "/pes18/division_rank",
                {
                    "msgid": "CMD_GET_DIVISION_RANKING",
                    "rqid": "10",
                    "urltype": "DIVISION_RANK",
                    "division": "D12",
                    "start_index": "0",
                },
            )
            self.assertEqual(div_rank["result"], RESULT_OK)
            self.assertEqual(div_rank["msgid"], "CMD_GET_DIVISION_RANKING")
            self.assertGreaterEqual(div_rank["total_rank_num"], 2)
            top = div_rank["rank_list"][0]
            self.assertEqual(top["rank"], 1)
            self.assertEqual(top["point"], expected_home_pts)
            self.assertEqual(top["user"]["name"], "DivHome")
            self.assertEqual(top["user"]["division"], "D12")
            self.assertEqual(top["user"]["match_record"]["win_count"], 1)

            byid = await self._http_post_json(
                "/pes18/division_rank_byid",
                {
                    "msgid": "CMD_GET_DIVISION_RANKING_BYID_CLIENT",
                    "rqid": "11",
                    "urltype": "DIVISION_RANK_BYID",
                    "division": "D12",
                    "np_account_id": str(p2),
                },
            )
            self.assertEqual(byid["result"], RESULT_OK)
            self.assertEqual(len(byid["rank_list"]), 1)
            self.assertEqual(byid["rank_list"][0]["user"]["pid"], p2)

            overall = await self._http_post_json(
                "/pes18/rank",
                {
                    "msgid": "CMD_GET_RANKING",
                    "rqid": "12",
                    "urltype": "RANK",
                    "sort": "RATING",
                    "order": "DESC",
                    "start_index": "1",
                },
            )
            self.assertEqual(overall["result"], RESULT_OK)
            self.assertEqual(overall["rank_list"][0]["user"]["pid"], p1)

            overall_byid = await self._http_post_json(
                "/pes18/rank_byid",
                {
                    "msgid": "CMD_GET_RANKING_BYID_CLIENT",
                    "rqid": "13",
                    "urltype": "RANK_BYID",
                    "np_account_id": str(p1),
                },
            )
            self.assertEqual(overall_byid["result"], RESULT_OK)
            self.assertEqual(overall_byid["rank_list"][0]["user"]["pid"], p1)

            # Award extra points to cross D12 double-promotion threshold (2000) -> D10 on CMD_FINISH_SEASON
            self.db.record_division_match(
                pid=p1,
                enemy_name="DivAway",
                enemy_team_id=108,
                enemy_side="AWAY",
                home_score=3,
                away_score=0,
                win_lose="WIN",
                division_point=1700,
            )
            fin = self.dispatcher.dispatch(s1, {"msgid": "CMD_FINISH_SEASON", "rqid": 13, "pid": p1})
            self.assertEqual(fin["result"], RESULT_OK)

            after_fin = unpackb(
                self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_DIVISION_INFO", "rqid": 14, "pid": p1})["division_info"]
            )
            self.assertEqual(after_fin["division"], "D10")
            self.assertEqual(after_fin["other_match_num"], 10)
            self.assertEqual(after_fin["match_history_list"], [])
            self.assertEqual(self.db.get_player_by_pid(p1).division, 10)
            self.assertEqual(self.db.get_player_by_pid(p1).point, 0)

            # Finish D10 with 0 pts (< 1300 demotion threshold) -> relegated to D11
            self.dispatcher.dispatch(s1, {"msgid": "CMD_FINISH_SEASON", "rqid": 15, "pid": p1})
            self.assertEqual(self.db.get_player_by_pid(p1).division, 11)

            # Sanity-check DP4.00 catalog size
            self.assertEqual(len(GAME_TEAMS), 478)
        finally:
            self.dispatcher.cleanup_session(s1)
            self.dispatcher.cleanup_session(s2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
