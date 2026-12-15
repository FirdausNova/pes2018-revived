"""Unit and HTTP tests for Online Competition Custom Cup Editor & PNG asset uploads."""

from __future__ import annotations

import asyncio
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import ServerTestCase
from pes18_server.handlers import ClientSession
from pes18_server.msgpack_codec import unpackb

# Minimal valid 1x1 PNG (67 bytes) for UtilDlImg / libpng tests
SAMPLE_PNG = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    b"\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


class TestCompetitionAdmin(ServerTestCase):
    def _login_player(self, peer: str, username: str, pname: str) -> tuple[ClientSession, int]:
        s = ClientSession(peer=peer)
        self.dispatcher._active_sessions[s.peer] = s
        self.dispatcher.dispatch(s, {"msgid": "CMD_LOGIN", "rqid": 1, "username": username})
        pid = self.dispatcher.dispatch(s, {"msgid": "CMD_CREATE_PLAYER", "rqid": 2, "name": pname})["pid"]
        self.dispatcher.dispatch(s, {"msgid": "CMD_SET_CURRENTPLAYER", "rqid": 3, "name": pname})
        return s, pid

    async def _http_raw(
        self, method: str, path: str, body: bytes = b"", content_type: str = "application/octet-stream"
    ) -> tuple[int, dict[str, str], bytes]:
        reader, writer = await asyncio.open_connection("127.0.0.1", self.http.bound_port)
        req = (
            f"{method} {path} HTTP/1.1\r\n"
            f"Host: 127.0.0.1\r\n"
            f"Content-Type: {content_type}\r\n"
            f"Content-Length: {len(body)}\r\n"
            f"\r\n"
        ).encode("latin1") + body
        writer.write(req)
        await writer.drain()
        raw = await asyncio.wait_for(reader.read(65536), timeout=3.0)
        writer.close()
        await writer.wait_closed()
        head, resp_body = raw.split(b"\r\n\r\n", 1)
        lines = head.decode("latin1").split("\r\n")
        status = int(lines[0].split(" ")[1])
        hdrs = {k.strip().lower(): v.strip() for l in lines[1:] if ":" in l for k, v in [l.split(":", 1)]}
        return status, hdrs, resp_body

    async def test_complg_custom_banner_upload_and_http_serve(self) -> None:
        s1, _ = self._login_player("10.0.5.30:51030", "comp_banner_u", "BannerAdmin")
        try:
            # Verify CMD_GET_URLLIST exposes BANNER, LOGO, ADFILE, PES_LEAGUE_BANNER
            ulist = self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_URLLIST", "rqid": 4})["ulist"]
            url_types = {unpackb(b)["type"]: unpackb(b)["url"] for b in ulist}
            for key in ("BANNER", "LOGO", "ADFILE", "PES_LEAGUE_BANNER"):
                self.assertIn(key, url_types)

            # Reject non-PNG upload
            st_bad, _, body_bad = await self._http_raw(
                "POST", "/admin/upload_banner?compe_id=1&kind=banner", b"not-a-png", "image/png"
            )
            self.assertEqual(st_bad, 400)
            self.assertFalse(json.loads(body_bad.decode("utf-8"))["ok"])

            # Upload valid custom PNG banner & logo for competition #1
            st_b, _, body_b = await self._http_raw(
                "POST", "/admin/upload_banner?compe_id=1&kind=banner", SAMPLE_PNG, "image/png"
            )
            self.assertEqual(st_b, 200)
            res_b = json.loads(body_b.decode("utf-8"))
            self.assertTrue(res_b["ok"])
            banner_fname = res_b["message"]
            # Must NOT contain '.', '/', or '\\' (PES2018.exe AFP sub_1400C83E0 strips '.ext' on lookup)
            self.assertTrue(banner_fname.startswith("compe_1_banner_"))
            for forbidden in (".", "/", "\\"):
                self.assertNotIn(forbidden, banner_fname)

            st_l, _, body_l = await self._http_raw(
                "POST", "/admin/upload_banner?compe_id=1&kind=logo", SAMPLE_PNG, "image/png"
            )
            self.assertEqual(st_l, 200)
            logo_fname = json.loads(body_l.decode("utf-8"))["message"]
            for forbidden in (".", "/", "\\"):
                self.assertNotIn(forbidden, logo_fname)

            # Legacy DB rows with ".png" are automatically migrated on startup
            with self.db._conn:
                self.db._conn.execute(
                    "UPDATE comp_assets SET filename = ? WHERE compe_id = 1 AND kind = 'banner'",
                    (f"{banner_fname}.png",),
                )
            self.db._migrate_asset_filenames()
            self.assertEqual(self.db.get_competition_assets(1)["banner"], banner_fname)

            # CMD_GET_COMPLG_LIST & CMD_GET_COMPLG_INFO return the custom filenames
            lst = self.dispatcher.dispatch(
                s1,
                {
                    "msgid": "CMD_GET_COMPLG_LIST",
                    "rqid": 5,
                    "compe_list_kind": "NOW_PLAY",
                    "compe_kind": "KONAMI_CHAMPIONSHIP",
                    "compe_mode": "NORMAL",
                },
            )
            c0 = unpackb(lst["compe_list"][0])
            self.assertEqual(c0["banner_file_name"], banner_fname)

            info = unpackb(
                self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_COMPLG_INFO", "rqid": 6, "compe_id": 1})["compe_data"]
            )
            self.assertEqual(info["banner_file_name"], banner_fname)
            self.assertEqual(info["logo_file_name"], logo_fname)
            # Rating displays "OFF" in Competition Details only when min=0, max>=9999 (sub_140C45860)
            self.assertEqual(info["entry_limit_rating_min"], 0)
            self.assertEqual(info["entry_limit_rating_max"], 9999)

            # Uploading a custom logo on a UCL cup suppresses the baked-in UCL emblem
            # by serving NO_LICENSE / non-UCL compe_kind (sub_140DE44C0 + sub_140C36EA0)
            st_ucl_l, _, _ = await self._http_raw(
                "POST", "/admin/upload_banner?compe_id=2&kind=logo", SAMPLE_PNG, "image/png"
            )
            self.assertEqual(st_ucl_l, 200)
            ucl_info = unpackb(
                self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_COMPLG_INFO", "rqid": 61, "compe_id": 2})["compe_data"]
            )
            self.assertEqual(ucl_info["compe_license"], "NO_LICENSE")
            self.assertNotEqual(ucl_info["compe_kind"], "UEFA_Champions_League")

            # PES2018.exe UtilDlImg downloads via GET /pes18/banner?fname=<filename>
            st_get, hdrs_get, raw_get = await self._http_raw("GET", f"/pes18/banner?fname={banner_fname}")
            self.assertEqual(st_get, 200)
            self.assertEqual(hdrs_get.get("content-type"), "image/png")
            self.assertEqual(raw_get, SAMPLE_PNG)

            st_get_l, _, raw_get_l = await self._http_raw("GET", f"/pes18/logo?fname={logo_fname}")
            self.assertEqual(st_get_l, 200)
            self.assertEqual(raw_get_l, SAMPLE_PNG)

            # Unknown fname returns 404
            st_404, _, _ = await self._http_raw("GET", "/pes18/banner?fname=missing.png")
            self.assertEqual(st_404, 404)

            # /admin page renders competition banner section
            st_adm, _, html_adm = await self._http_raw("GET", "/admin")
            self.assertEqual(st_adm, 200)
            self.assertIn(banner_fname.encode("utf-8"), html_adm)

            # Reset banner via /admin/delete_banner -> reverts to empty ""
            st_del, _, _ = await self._http_raw(
                "POST", "/admin/delete_banner", b"compe_id=1&kind=banner", "application/x-www-form-urlencoded"
            )
            self.assertEqual(st_del, 303)
            info_after = unpackb(
                self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_COMPLG_INFO", "rqid": 7, "compe_id": 1})["compe_data"]
            )
            self.assertEqual(info_after["banner_file_name"], "")
        finally:
            self.dispatcher.cleanup_session(s1)

    async def test_custom_cup_editor_crud_validation_and_live_catalog(self) -> None:
        s1, _ = self._login_player("10.0.5.40:51040", "cup_editor_u", "CupMaster")
        try:
            # 1. Validation rejects duration > 99 or both teams disabled
            bad_dur = (
                b"_form_submit=1&compe_name=TooLong&compe_mode=NORMAL&compe_kind=WEPES_CLUB_OPEN"
                b"&compe_license=NO_LICENSE&gametime_pre=TIME_10&gametime_playoff=TIME_10&gametime_final=TIME_10"
                b"&condition=NORMAL&duration_minutes=120&player_capacity=32&use_club=YES&enabled=1"
            )
            st_bad1, hdrs_bad1, _ = await self._http_raw(
                "POST", "/admin/cup/create", bad_dur, "application/x-www-form-urlencoded"
            )
            self.assertEqual(st_bad1, 303)
            self.assertIn("err=", hdrs_bad1.get("location", ""))

            bad_teams = (
                b"_form_submit=1&compe_name=NoTeams&compe_mode=NORMAL&compe_kind=WEPES_CLUB_OPEN"
                b"&compe_license=NO_LICENSE&gametime_pre=TIME_10&gametime_playoff=TIME_10&gametime_final=TIME_10"
                b"&condition=NORMAL&duration_minutes=45&player_capacity=32&enabled=1"
            )
            st_bad2, hdrs_bad2, _ = await self._http_raw(
                "POST", "/admin/cup/create", bad_teams, "application/x-www-form-urlencoded"
            )
            self.assertEqual(st_bad2, 303)
            self.assertIn("err=", hdrs_bad2.get("location", ""))

            # 2. Create custom cup via /admin/cup/create
            create_body = (
                b"_form_submit=1&compe_name=Ritmada+Custom+Cup&compe_mode=NORMAL"
                b"&compe_kind=UEFA_Champions_League&compe_license=UEFA_CHAMPIONS_LEAGUE"
                b"&gametime_pre=TIME_5&gametime_playoff=TIME_10&gametime_final=TIME_15"
                b"&condition=NORMAL&duration_minutes=45&player_capacity=32"
                b"&use_club=YES&is_equalization=YES&enabled=1"
            )
            st_c, hdrs_c, _ = await self._http_raw(
                "POST", "/admin/cup/create", create_body, "application/x-www-form-urlencoded"
            )
            self.assertEqual(st_c, 303)
            self.assertIn("msg=Created+custom+cup", hdrs_c.get("location", ""))

            # Verify it appears immediately in CMD_GET_COMPLG_LIST (now 4 NORMAL cups)
            lst = self.dispatcher.dispatch(
                s1,
                {
                    "msgid": "CMD_GET_COMPLG_LIST",
                    "rqid": 4,
                    "compe_list_kind": "NOW_PLAY",
                    "compe_kind": "KONAMI_CHAMPIONSHIP",
                    "compe_mode": "NORMAL",
                },
            )
            self.assertEqual(lst["compe_num"], 4)
            custom = [unpackb(b) for b in lst["compe_list"] if unpackb(b)["compe_name"] == "Ritmada Custom Cup"][0]
            new_cid = int(custom["compe_id"])
            self.assertEqual(custom["compe_kind"], "UEFA_Champions_League")
            self.assertEqual(custom["compe_license"], "UEFA_CHAMPIONS_LEAGUE")
            self.assertEqual(custom["player_capacity"], 32)
            self.assertEqual(custom["compe_end_time"] - custom["entry_start_time"], 45 * 60)

            detail = unpackb(
                self.dispatcher.dispatch(s1, {"msgid": "CMD_GET_COMPLG_INFO", "rqid": 5, "compe_id": new_cid})[
                    "compe_data"
                ]
            )
            self.assertEqual(detail["gametime"], ["TIME_5", "TIME_10", "TIME_15"])
            self.assertEqual(detail["use_club"], "YES")
            self.assertEqual(detail["use_national"], "NO")
            self.assertEqual(detail["is_equalization"], "YES")

            # 3. Upload custom PNG banner to the newly created cup
            st_up, _, up_body = await self._http_raw(
                "POST", f"/admin/upload_banner?compe_id={new_cid}&kind=banner", SAMPLE_PNG, "image/png"
            )
            self.assertEqual(st_up, 200)
            banner_fn = json.loads(up_body.decode("utf-8"))["message"]
            st_png, _, png_bytes = await self._http_raw("GET", f"/pes18/banner?fname={banner_fn}")
            self.assertEqual(st_png, 200)
            self.assertEqual(png_bytes, SAMPLE_PNG)

            # 4. Disable cup via /admin/cup/update -> hidden from in-game list
            upd_body = (
                f"_form_submit=1&compe_id={new_cid}&compe_name=Ritmada+Edited+Cup&compe_mode=NORMAL"
                f"&compe_kind=International_Cup_Online&compe_license=NO_LICENSE"
                f"&gametime_pre=TIME_10&gametime_playoff=TIME_10&gametime_final=TIME_15"
                f"&condition=NORMAL&duration_minutes=30&player_capacity=16&use_national=YES"
            ).encode("utf-8")
            st_u, hdrs_u, _ = await self._http_raw(
                "POST", "/admin/cup/update", upd_body, "application/x-www-form-urlencoded"
            )
            self.assertEqual(st_u, 303)
            self.assertIn("msg=Updated+cup", hdrs_u.get("location", ""))

            lst_after_disable = self.dispatcher.dispatch(
                s1,
                {
                    "msgid": "CMD_GET_COMPLG_LIST",
                    "rqid": 6,
                    "compe_list_kind": "NOW_PLAY",
                    "compe_kind": "KONAMI_CHAMPIONSHIP",
                    "compe_mode": "NORMAL",
                },
            )
            self.assertEqual(lst_after_disable["compe_num"], 3)

            # 5. Reset timer & inspect /admin UI contains Cup Editor and edited cup
            st_rt, _, _ = await self._http_raw(
                "POST",
                "/admin/cup/reset_timer",
                f"compe_id={new_cid}".encode("utf-8"),
                "application/x-www-form-urlencoded",
            )
            self.assertEqual(st_rt, 303)
            st_adm, _, html_adm = await self._http_raw("GET", "/admin")
            self.assertEqual(st_adm, 200)
            self.assertIn(b"Create Custom Cup", html_adm)
            self.assertIn(b"Ritmada Edited Cup", html_adm)

            # 6. Delete custom cup -> cup and its uploaded banner are removed
            st_del, _, _ = await self._http_raw(
                "POST",
                "/admin/cup/delete",
                f"compe_id={new_cid}".encode("utf-8"),
                "application/x-www-form-urlencoded",
            )
            self.assertEqual(st_del, 303)
            self.assertIsNone(self.db.get_competition(new_cid))
            st_404, _, _ = await self._http_raw("GET", f"/pes18/banner?fname={banner_fn}")
            self.assertEqual(st_404, 404)
        finally:
            self.dispatcher.cleanup_session(s1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
