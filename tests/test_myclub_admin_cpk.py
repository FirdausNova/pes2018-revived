"""Unit & HTTP tests for myClub CPK decoder, Custom Special Agents, and /admin editor."""

from __future__ import annotations

import asyncio
import json
import struct
import sys
import unittest
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import ServerTestCase
from pes18_server.handlers import ClientSession
from pes18_server.msgpack_codec import packb, unpackb
from pes18_server.myclub_store.cpk_scanner import decode_player_record, ovr_to_rarity
from pes18_server.myclub_store.recruit_catalog import (
    get_catalog_status,
    reset_recruit_catalog_to_builtin,
)
from pes18_server.myclub_store.recruit_pool import RECRUIT_PLAYERS


def _build_synthetic_player_record(pid: int, nation_id: int, reg_pos: int, stat_offset: int) -> bytes:
    """Construct a valid 192-byte PES 2018 Player.bin record with uniform stats (40 + stat_offset)."""
    s = max(0, min(59, stat_offset))
    a2 = [0] * 13
    a2[2] = pid
    a2[3] = (nation_id & 0x1FF) | (s << 26)
    a2[4] = (s << 26)
    a2[5] = s | (s << 6) | (s << 12) | (s << 18) | (s << 24)
    a2[6] = s | (s << 6) | (s << 12) | (s << 18) | (s << 24)
    a2[7] = s | (s << 6) | (s << 12) | (s << 18) | (s << 24)
    a2[8] = s | (s << 6) | (s << 12) | (s << 18) | (s << 24)
    a2[9] = ((reg_pos & 0xF) << 9) | (s << 13) | (s << 19) | (s << 25)
    a2[10] = s | (s << 6) | (s << 12) | (s << 18) | (s << 24)
    return struct.pack("<13I", *a2) + b"\x00" * (192 - 52)


class TestMyClubCpkAndCustomAgents(ServerTestCase):
    async def asyncTearDown(self) -> None:
        reset_recruit_catalog_to_builtin()
        await super().asyncTearDown()

    async def _http_req(
        self, method: str, path: str, form: dict[str, str] | None = None
    ) -> tuple[int, dict[str, str], bytes]:
        body = urllib.parse.urlencode(form).encode("utf-8") if form is not None else b""
        ctype = "application/x-www-form-urlencoded" if form is not None else "text/plain"
        reader, writer = await asyncio.open_connection("127.0.0.1", self.http.bound_port)
        req = (
            f"{method} {path} HTTP/1.1\r\n"
            f"Host: 127.0.0.1\r\n"
            f"Content-Type: {ctype}\r\n"
            f"Content-Length: {len(body)}\r\n"
            f"\r\n"
        ).encode("latin1") + body
        writer.write(req)
        await writer.drain()
        chunks: list[bytes] = []
        while True:
            part = await asyncio.wait_for(reader.read(65536), timeout=3.0)
            if not part:
                break
            chunks.append(part)
        writer.close()
        await writer.wait_closed()
        raw = b"".join(chunks)
        head, resp_body = raw.split(b"\r\n\r\n", 1)
        lines = head.decode("latin1").split("\r\n")
        status = int(lines[0].split(" ")[1])
        hdrs = {k.strip().lower(): v.strip() for l in lines[1:] if ":" in l for k, v in [l.split(":", 1)]}
        return status, hdrs, resp_body

    def _make_myclub_user(self, uname: str, pname: str) -> tuple[ClientSession, int]:
        s = ClientSession(peer=f"127.0.0.1:52001")
        acct = self.db.get_or_create_account(uname)
        _ok, p = self.db.create_player(acct, pname)
        assert not isinstance(p, str)
        s.current_pid = p.pid
        self.db.ensure_myclub_profile(p.pid, pname)
        self.db.apply_myclub_currency_delta(p.pid, delta_gp=100000, delta_coins=1000, reason="test")
        return s, p.pid

    def test_cpk_record_decoder_and_rarity_thresholds(self) -> None:
        self.assertEqual([ovr_to_rarity(v) for v in (69, 70, 74, 75, 79, 80, 84, 85, 94)], [0, 1, 1, 2, 2, 3, 3, 4, 4])
        # Low-stat CF vs high-stat CF -> monotonic OVR & valid fields
        low = decode_player_record(_build_synthetic_player_record(12345, 45, 12, 20))
        high = decode_player_record(_build_synthetic_player_record(54321, 191, 12, 50))
        self.assertIsNotNone(low)
        self.assertIsNotNone(high)
        assert low is not None and high is not None
        self.assertEqual(low[:3], (12345, 45, 12))
        self.assertEqual(high[:3], (54321, 191, 12))
        self.assertLess(low[3], high[3])
        self.assertGreaterEqual(high[3], 85)
        self.assertIsNone(decode_player_record(b"\x00" * 100))

        # Builtin catalog status stays deterministic in tests
        st = get_catalog_status()
        self.assertEqual(st["player_count"], len(RECRUIT_PLAYERS))
        self.assertEqual(sum(st["rarity_counts"]), len(RECRUIT_PLAYERS))

    def test_custom_special_agent_crud_and_live_spin(self) -> None:
        sess, pid = self._make_myclub_user("mc_custom_u", "CustomAgentFC")
        ok, new_id = self.db.create_myclub_custom_agent({
            "name": "LaLiga Black Ball Stars",
            "gp": 5000,
            "pes_point": 100,
            "pos_filter": "",
            "min_rarity": 4,
            "max_rarity": 4,
            "league_filter": "LEAGUE_SPA",
            "target_level": 30,
            "enabled": 1,
        })
        self.assertTrue(ok)
        self.assertIsInstance(new_id, int)
        assert isinstance(new_id, int)

        # Appears in market list & procurable list strictly honors Black Ball + LaLiga filter
        mkt = self.dispatcher.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_MARKET_AGENTLIST", "rqid": 1, "pid": pid, "is_tutorial": "NO"})
        agents = [unpackb(b) for b in mkt["market_agent_list"]]
        custom = next(a for a in agents if a["agent_id"] == new_id)
        self.assertEqual(custom["name"], "LaLiga Black Ball Stars")
        self.assertEqual(custom["gp"], 5000)

        proc = self.dispatcher.dispatch(
            sess, {"msgid": "CMD_GET_MYCLUB_PROCURABLE_GAMEPLAYERLIST", "rqid": 2, "pid": pid, "agent_id": new_id}
        )
        self.assertGreater(proc["gameplayer_list_num"], 0)

        # Buy & spin -> must yield a Black Ball player (default_overall >= 85) & roulette sum == 100
        self.dispatcher.dispatch(sess, {"msgid": "CMD_BUY_MYCLUB_MARKET_AGENT", "rqid": 3, "pid": pid, "agent_id": new_id, "use_pes_point": "NO"})
        spin = self.dispatcher.dispatch(
            sess,
            {
                "msgid": "CMD_USE_MYCLUB_AGENT",
                "rqid": 4,
                "pid": pid,
                "agent_list": [packb({"agent_id": new_id, "type": "SPECIAL", "skill": f"SPECIAL_{new_id}", "grade": 5, "team_id": 0, "nation_id": 0})],
                "agent_list_num": 1,
            },
        )
        self.assertEqual(sum(spin["lottery_ball_cnt_list"]), 100)
        gp_obj = unpackb(spin["gameplayer"])
        self.assertGreaterEqual(gp_obj["default_overall"], 85)

        # Disabling hides it from CMD_GET_MYCLUB_MARKET_AGENTLIST
        ok_u, _ = self.db.update_myclub_custom_agent(new_id, {"name": "Hidden Agent", "enabled": 0})
        self.assertTrue(ok_u)
        mkt2 = self.dispatcher.dispatch(sess, {"msgid": "CMD_GET_MYCLUB_MARKET_AGENTLIST", "rqid": 5, "pid": pid, "is_tutorial": "NO"})
        ids2 = {unpackb(b)["agent_id"] for b in mkt2["market_agent_list"]}
        self.assertNotIn(new_id, ids2)

        self.assertTrue(self.db.delete_myclub_custom_agent(new_id))

        # Custom Box-Draw (manual player_ids) & Multi-club (team_ids) agents
        ok_box, box_id = self.db.create_myclub_custom_agent({
            "name": "El Clasico Duo",
            "player_ids": "7511,4522",
            "enabled": 1,
        })
        self.assertTrue(ok_box and isinstance(box_id, int))
        assert isinstance(box_id, int)
        proc_box = self.dispatcher.dispatch(
            sess, {"msgid": "CMD_GET_MYCLUB_PROCURABLE_GAMEPLAYERLIST", "rqid": 6, "pid": pid, "agent_id": box_id}
        )
        box_pids = {unpackb(b)["gameplayer_id"] for b in proc_box["gameplayer_list"]}
        self.assertEqual(box_pids, {7511, 4522})

        ok_mc, mc_id = self.db.create_myclub_custom_agent({
            "name": "Barca + Madrid",
            "team_ids": "108,109",
            "min_rarity": 4,
            "max_rarity": 4,
            "enabled": 1,
        })
        self.assertTrue(ok_mc and isinstance(mc_id, int))
        assert isinstance(mc_id, int)
        proc_mc = self.dispatcher.dispatch(
            sess, {"msgid": "CMD_GET_MYCLUB_PROCURABLE_GAMEPLAYERLIST", "rqid": 7, "pid": pid, "agent_id": mc_id}
        )
        self.assertGreaterEqual(proc_mc["gameplayer_list_num"], 3)

    async def test_admin_http_search_and_preview_endpoints(self) -> None:
        st_s, _, body_s = await self._http_req("GET", "/admin/myclub/search?kind=players&rarity=4&limit=10")
        self.assertEqual(st_s, 200)
        items = json.loads(body_s.decode("utf-8"))["items"]
        self.assertGreater(len(items), 0)
        self.assertTrue(all(it["rarity"] == 4 for it in items))

        st_t, _, body_t = await self._http_req("GET", "/admin/myclub/search?kind=teams&limit=10")
        self.assertEqual(st_t, 200)
        self.assertGreater(len(json.loads(body_t.decode("utf-8"))["items"]), 0)

        st_p, _, body_p = await self._http_req("GET", "/admin/myclub/preview?min_rarity=4&max_rarity=4")
        self.assertEqual(st_p, 200)
        prev = json.loads(body_p.decode("utf-8"))
        self.assertGreater(prev["total"], 0)
        self.assertEqual(prev["pcts"][4], 100.0)
        self.assertEqual(sum(prev["counts"][:4]), 0)

    async def test_admin_http_myclub_editor_and_topup(self) -> None:
        _sess, pid = self._make_myclub_user("mc_http_u", "HttpAdminFC")

        # GET /admin renders the myClub Special Agent Editor card
        st, _, body = await self._http_req("GET", "/admin")
        self.assertEqual(st, 200)
        html_text = body.decode("utf-8")
        self.assertIn("myClub Special Agent Editor", html_text)
        self.assertIn("Rescan Local CPK", html_text)

        # POST /admin/myclub/agent/create
        st_c, hdrs_c, _ = await self._http_req(
            "POST",
            "/admin/myclub/agent/create",
            {
                "_form_submit": "1",
                "name": "HTTP Legends",
                "gp": "7500",
                "pes_point": "150",
                "pos_filter": "FW",
                "min_rarity": "3",
                "max_rarity": "4",
                "league_filter": "LEAGUE_ENG",
                "team_id": "0",
                "nation_id": "0",
                "target_level": "30",
                "limit_count": "0",
                "bgm_id": "2",
                "enabled": "1",
            },
        )
        self.assertEqual(st_c, 303)
        self.assertIn("Created+Special+Agent", hdrs_c.get("location", ""))
        created = next(a for a in self.db.list_myclub_custom_agents() if a["name"] == "HTTP Legends")

        # POST /admin/myclub/agent/update
        st_u, hdrs_u, _ = await self._http_req(
            "POST",
            "/admin/myclub/agent/update",
            {
                "_form_submit": "1",
                "agent_id": str(created["agent_id"]),
                "name": "HTTP Legends Updated",
                "gp": "8000",
                "pes_point": "200",
                "min_rarity": "4",
                "max_rarity": "4",
                "enabled": "1",
            },
        )
        self.assertEqual(st_u, 303)
        self.assertIn("msg=", hdrs_u.get("location", ""))
        updated = self.db.get_myclub_custom_agent(int(created["agent_id"]))
        assert updated is not None
        self.assertEqual(updated["name"], "HTTP Legends Updated")
        self.assertEqual(updated["gp"], 8000)

        # POST /admin/myclub/topup
        gp_before = self.db.ensure_myclub_profile(pid)["gp"]
        coins_before = self.db.ensure_myclub_profile(pid)["pes_point"]
        st_t, hdrs_t, _ = await self._http_req(
            "POST",
            "/admin/myclub/topup",
            {"pid": str(pid), "delta_gp": "25000", "delta_coins": "500"},
        )
        self.assertEqual(st_t, 303)
        self.assertIn("msg=", hdrs_t.get("location", ""))
        prof = self.db.ensure_myclub_profile(pid)
        self.assertEqual(prof["gp"], gp_before + 25000)
        self.assertEqual(prof["pes_point"], coins_before + 500)

        # POST /admin/myclub/agent/delete
        st_d, hdrs_d, _ = await self._http_req(
            "POST", "/admin/myclub/agent/delete", {"agent_id": str(created["agent_id"])}
        )
        self.assertEqual(st_d, 303)
        self.assertIn("Deleted+Special+Agent", hdrs_d.get("location", ""))
        self.assertIsNone(self.db.get_myclub_custom_agent(int(created["agent_id"])))


if __name__ == "__main__":
    unittest.main()
