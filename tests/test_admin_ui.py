"""Tests for the revamped /admin UI: shared local assets, 7 sidebar sections, confirmations, and XSS escaping."""

from __future__ import annotations

import asyncio
import re
import tempfile
import unittest
import urllib.parse
from pathlib import Path

from pes18_server.config import ServerConfig
from pes18_server.database import Database
from pes18_server.store.dlc_store import DlcStore
from pes18_server.httpd.http_server import Pes18HttpServer


async def _http_get(
    port: int, path: str, headers: dict[str, str] | None = None
) -> tuple[int, dict[str, str], bytes]:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    try:
        hdr_lines = [f"GET {path} HTTP/1.1", f"Host: 127.0.0.1:{port}", "Connection: close"]
        for k, v in (headers or {}).items():
            hdr_lines.append(f"{k}: {v}")
        writer.write(("\r\n".join(hdr_lines) + "\r\n\r\n").encode("latin1"))
        await writer.drain()
        raw = await reader.read()
    finally:
        writer.close()
        await writer.wait_closed()
    head, _, body = raw.partition(b"\r\n\r\n")
    lines = head.decode("latin1").split("\r\n")
    status = int(lines[0].split(" ")[1])
    resp_hdrs: dict[str, str] = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            resp_hdrs[k.strip().lower()] = v.strip()
    return status, resp_hdrs, body


class AdminUiRevampTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.db = Database(root / "admin_ui_test.db")
        self.cfg = ServerConfig(
            bind_host="127.0.0.1",
            public_host="127.0.0.1",
            http_port=0,
            dlc_dir=str(root / "dlc"),
            web_cors_origins=["http://localhost:4321"],
            admin_token="",
            admin_localhost_only=True,
        )
        self.dlc = DlcStore(root / "dlc")
        self.http = Pes18HttpServer(self.cfg, self.db, tcp_server=None, dlc_store=self.dlc)
        await self.http.start()

    async def asyncTearDown(self) -> None:
        await self.http.stop()
        self.db.close()
        self._tmp.cleanup()

    async def test_shared_local_assets_and_no_cdn_or_cors(self) -> None:
        port = self.http.bound_port
        expected = (
            ("/admin/assets/admin.css", "text/css", b"@font-face"),
            ("/admin/assets/admin.js", "application/javascript", b"pes18_admin_active_tab"),
            ("/admin/assets/admin_i18n.js", "application/javascript", b"pes18_admin_lang"),
            ("/admin/assets/barlow-body.woff2", "font/woff2", b"wOF2"),
            ("/admin/assets/barlow-display.woff2", "font/woff2", b"wOF2"),
        )
        for path, ctype_prefix, magic in expected:
            st, hdrs, body = await _http_get(port, path, headers={"Origin": "http://localhost:4321"})
            self.assertEqual(st, 200, msg=f"asset {path}")
            self.assertTrue(hdrs.get("content-type", "").startswith(ctype_prefix), msg=f"ctype {path}")
            self.assertIn(magic, body[:4096], msg=f"content {path}")
            self.assertNotIn("access-control-allow-origin", hdrs)

        # Path traversal or unknown asset names are rejected
        for bad in ("/admin/assets/unknown.css", "/admin/assets/../http_admin.py"):
            st, _, _ = await _http_get(port, bad)
            self.assertEqual(st, 404)

        # Shared CSS has no external CDN references; i18n has both ID and EN global warnings
        _, _, css_raw = await _http_get(port, "/admin/assets/admin.css")
        css_text = css_raw.decode("utf-8")
        for forbidden in ("fonts.googleapis.com", "fonts.gstatic.com", "cdnjs.", "unpkg.com", "jsdelivr"):
            self.assertNotIn(forbidden, css_text)
        _, _, i18n_raw = await _http_get(port, "/admin/assets/admin_i18n.js")
        i18n_text = i18n_raw.decode("utf-8")
        self.assertIn("SEMUA pemain", i18n_text)
        self.assertIn("ALL players", i18n_text)

    async def test_sidebar_sections_searchable_tables_and_confirmations(self) -> None:
        port = self.http.bound_port
        # Create an account with SteamID so account row renders Unlink & Use This Account
        acc_id = self.db.get_or_create_account("alice_admin_test")
        self.db.admin_set_account_steam_id(acc_id, "76561197960267366")

        st, _, raw = await _http_get(port, "/admin?msg=Saved+OK&err=Sample+Error")
        self.assertEqual(st, 200)
        page = raw.decode("utf-8")

        # Shared CSS & JS linked; language switcher & CPK fallback hint present; zero inline styles
        self.assertIn('href="/admin/assets/admin.css"', page)
        self.assertIn('src="/admin/assets/admin_i18n.js"', page)
        self.assertIn('src="/admin/assets/admin.js"', page)
        self.assertIn('data-lang-btn="id"', page)
        self.assertIn('data-lang-btn="en"', page)
        self.assertIn('id="mc-cpk-warn"', page)
        self.assertIn('id="lf-cpk-warn"', page)
        self.assertNotIn("<style", page.lower())
        self.assertIsNone(re.search(r"""\sstyle\s*=\s*['"]""", page, flags=re.IGNORECASE))

        # All 7 sidebar menus & panels exist, with Patch Launcher separate from LiveUpdate
        for tab_id, label in (
            ("ringkasan", "Ringkasan"),
            ("akun", "Pemain/Akun"),
            ("turnamen", "Turnamen"),
            ("myclub", "myClub"),
            ("liveupdate", "LiveUpdate"),
            ("patch", "Patch Launcher"),
            ("info", "Info"),
        ):
            self.assertIn(f'data-tab="{tab_id}"', page)
            self.assertIn(f'data-panel="{tab_id}"', page)
            self.assertIn(label, page)

        # LiveUpdate and Patch Launcher are in separate panels
        lu_idx = page.index('id="panel-liveupdate"')
        patch_idx = page.index('id="panel-patch"')
        self.assertLess(lu_idx, patch_idx)
        self.assertIn("Launcher Patch Catalog", page[patch_idx:])
        self.assertNotIn("Launcher Patch Catalog", page[lu_idx:patch_idx])

        # Searchable tables present across sections
        for tid in ("tbl-sessions", "tbl-accounts", "tbl-cups", "tbl-mc-agents", "tbl-mc-news", "tbl-liveform", "tbl-patches", "tbl-info"):
            self.assertIn(f'id="{tid}"', page)
            self.assertIn(f'data-search-target="{tid}"', page)

        # Global-impact confirmation warnings for Logout & Create New Account and Use This Account
        self.assertIn('action="/admin/new_account"', page)
        new_acc_block = page[page.index('action="/admin/new_account"') : page.index('action="/admin/new_account"') + 520]
        self.assertIn("SEMUA pemain", new_acc_block)
        self.assertIn("danger", new_acc_block)

        switch_block = page[page.index("action='/admin/switch'") : page.index("action='/admin/switch'") + 520]
        self.assertIn("SEMUA pemain", switch_block)
        self.assertIn("danger", switch_block)

        # Clear feedback banners
        self.assertIn("Saved OK", page)
        self.assertIn("Sample Error", page)
        self.assertIn("alert ok", page)
        self.assertIn("alert err", page)

    async def test_xss_escaping_and_protected_login_theme(self) -> None:
        port = self.http.bound_port
        xss = '<script>alert("xss")</script>'
        self.db.create_announcement(
            {"title": xss, "announce_type": "NO_BANNER_INFO", "body_text": f"Body {xss}", "enabled": "1"}
        )
        q = urllib.parse.urlencode({"msg": xss, "err": xss})
        st, _, raw = await _http_get(port, f"/admin?{q}")
        self.assertEqual(st, 200)
        page = raw.decode("utf-8")
        self.assertNotIn(xss, page)
        self.assertIn("&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;", page)

        # Enable admin_token: /admin redirects to /admin/login, while login & shared assets remain accessible
        self.cfg.admin_token = "secret-admin-tok"
        st_adm, hdrs_adm, _ = await _http_get(port, "/admin")
        self.assertEqual(st_adm, 303)
        self.assertEqual(hdrs_adm.get("location"), "/admin/login")

        st_css, _, _ = await _http_get(port, "/admin/assets/admin.css")
        self.assertEqual(st_css, 200)

        st_login, _, login_raw = await _http_get(port, f"/admin/login?err={urllib.parse.quote_plus(xss)}")
        self.assertEqual(st_login, 200)
        login_html = login_raw.decode("utf-8")
        self.assertIn('href="/admin/assets/admin.css"', login_html)
        self.assertIn('src="/admin/assets/admin_i18n.js"', login_html)
        self.assertIn('data-lang-btn="id"', login_html)
        self.assertIn('data-lang-btn="en"', login_html)
        self.assertNotIn("<style", login_html.lower())
        self.assertNotIn(xss, login_html)
        self.assertIn("&lt;script&gt;", login_html)

    async def test_patch_requires_details_checkbox_picker(self) -> None:
        port = self.http.bound_port
        dlc_dir = Path(self.cfg.dlc_dir)
        dlc_dir.mkdir(parents=True, exist_ok=True)
        for fname in ("revived_base.cpk", "revived_kits.cpk"):
            (dlc_dir / fname).write_bytes(b"CPK " + b"\x00" * 128)
        ok1, _ = self.http.patch_catalog.save_entry({"name": "revived_base.cpk", "title": "Base Pack", "order": "10"})
        ok2, _ = self.http.patch_catalog.save_entry(
            {"name": "revived_kits.cpk", "title": "Kits Pack", "order": "20", "requires": "revived_base.cpk"}
        )
        self.assertTrue(ok1 and ok2)

        st, _, raw = await _http_get(port, "/admin")
        self.assertEqual(st, 200)
        page = raw.decode("utf-8")

        self.assertNotIn('type="text" name="requires"', page)
        self.assertIn("name='requires' id='p_requires'", page)
        self.assertIn("<details class='req-picker' id='p_requires_details'>", page)
        self.assertIn("<summary id='p_requires_summary'>Tidak ada</summary>", page)
        self.assertIn("class='p-req-cb' value='revived_base.cpk'", page)
        self.assertIn("class='p-req-cb' value='revived_kits.cpk'", page)
        self.assertIn("refreshPatchRequiresList", page)
        self.assertIn("syncPatchRequires", page)
        self.assertIsNone(re.search(r"""\sstyle\s*=\s*['"]""", page, flags=re.IGNORECASE))


if __name__ == "__main__":
    unittest.main()
