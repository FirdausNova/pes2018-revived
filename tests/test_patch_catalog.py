"""Tests for /admin Launcher Patch Catalog Manager (patch_manifest.json, auth, non-blocking hash)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import threading
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

from pes18_server.store import patch_catalog_store
from tests.helpers import ServerTestCase
from tests.test_web_api_public import _http_req


def _form_body(fields: dict[str, str]) -> bytes:
    return urllib.parse.urlencode(fields).encode("utf-8")


class TestAdminPatchCatalog(ServerTestCase):
    async def test_crud_toggle_rehash_delete_preserves_cpk_and_liveupdate(self) -> None:
        port = self.http.bound_port
        dlc_dir = Path(self.cfg.dlc_dir)
        dlc_dir.mkdir(parents=True, exist_ok=True)
        base_bytes = b"CPK BASE DATA " * 100
        clubs_v1 = b"CPK CLUBS V1  " * 120
        clubs_v2 = b"CPK CLUBS V2 UPDATED " * 150
        (dlc_dir / "revived_base.cpk").write_bytes(base_bytes)
        (dlc_dir / "revived_clubs.cpk").write_bytes(clubs_v1)

        # LiveUpdate remains untouched and excluded from patch catalog picker
        live_cpk = b"CPK " + b"\x01" * 124
        ok_lu, _ = self.http.dlc_store.save_liveupdate("LIVE00000000.cpk", live_cpk, dlc_version=101, enabled=True)
        self.assertTrue(ok_lu)

        # /admin shows unregistered CPKs (excluding LIVE00000000.cpk)
        st, _, html_body = await _http_req(port, "GET", "/admin")
        self.assertEqual(st, 200)
        page = html_body.decode("utf-8")
        self.assertIn("revived_base.cpk", page)
        self.assertIn("revived_clubs.cpk", page)
        self.assertIn("Launcher Patch Catalog", page)

        # Add revived_base.cpk (required, order 10)
        st, hdrs, _ = await _http_req(
            port,
            "POST",
            "/admin/patches/save",
            _form_body({
                "_form_submit": "1", "name": "revived_base.cpk", "title": "Base Pack",
                "version": "1.0", "category": "Base", "order": "10", "dp_ver": "400",
                "exe_ver": "10500", "required": "1", "enabled": "1",
            }),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        self.assertEqual(st, 303)
        self.assertIn("msg=", hdrs.get("location", ""))

        # Add revived_clubs.cpk requiring revived_base.cpk with mirror
        st, hdrs, _ = await _http_req(
            port,
            "POST",
            "/admin/patches/save",
            _form_body({
                "_form_submit": "1", "name": "revived_clubs.cpk", "title": "Klub 2017/18",
                "version": "2.1", "category": "Klub", "order": "20", "dp_ver": "400",
                "exe_ver": "10500", "requires": "revived_base.cpk",
                "mirrors": "https://cdn.example.org/patch/revived_clubs.cpk",
                "description": "Lambang klub", "changelog": "Update seragam", "enabled": "1",
            }),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        self.assertEqual(st, 303)
        self.assertIn("msg=", hdrs.get("location", ""))

        # Verify GET /dlc/patch_manifest.json matches exact launcher format
        st, hdrs, body = await _http_req(port, "GET", "/dlc/patch_manifest.json")
        self.assertEqual(st, 200)
        self.assertEqual(hdrs.get("cache-control"), "no-store")
        manifest = json.loads(body)
        self.assertEqual(manifest["format"], 1)
        self.assertEqual([f["name"] for f in manifest["files"]], ["revived_base.cpk", "revived_clubs.cpk"])
        e_base, e_clubs = manifest["files"]
        self.assertEqual(e_base["size"], len(base_bytes))
        self.assertEqual(e_base["sha256"], hashlib.sha256(base_bytes).hexdigest())
        self.assertTrue(e_base["required"])
        self.assertNotIn("enabled", e_base)
        self.assertEqual(e_clubs["size"], len(clubs_v1))
        self.assertEqual(e_clubs["sha256"], hashlib.sha256(clubs_v1).hexdigest())
        self.assertEqual(e_clubs["requires"], ["revived_base.cpk"])
        self.assertEqual(e_clubs["mirrors"], ["https://cdn.example.org/patch/revived_clubs.cpk"])

        # Disabling revived_base.cpk while enabled revived_clubs.cpk requires it -> rejected
        st, hdrs, _ = await _http_req(
            port, "POST", "/admin/patches/toggle", _form_body({"name": "revived_base.cpk", "enabled": "0"}),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        self.assertEqual(st, 303)
        self.assertIn("err=", hdrs.get("location", ""))

        # Disable revived_clubs.cpk -> removed from manifest, preserved in admin state
        st, hdrs, _ = await _http_req(
            port, "POST", "/admin/patches/toggle", _form_body({"name": "revived_clubs.cpk", "enabled": "0"}),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        self.assertEqual(st, 303)
        self.assertIn("msg=", hdrs.get("location", ""))
        m_after = json.loads((await _http_req(port, "GET", "/dlc/patch_manifest.json"))[2])
        self.assertEqual([f["name"] for f in m_after["files"]], ["revived_base.cpk"])

        # Replace revived_clubs.cpk on disk, re-enable -> auto-rehashes new bytes
        (dlc_dir / "revived_clubs.cpk").write_bytes(clubs_v2)
        st, _, api_body = await _http_req(port, "GET", "/api/patches")
        self.assertEqual(st, 200)
        api_data = json.loads(api_body)
        clubs_rec = next(x for x in api_data["entries"] if x["name"] == "revived_clubs.cpk")
        self.assertEqual(clubs_rec["disk_status"], "changed")

        st, hdrs, _ = await _http_req(
            port, "POST", "/admin/patches/toggle", _form_body({"name": "revived_clubs.cpk", "enabled": "1"}),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        self.assertEqual(st, 303)
        self.assertIn("msg=", hdrs.get("location", ""))
        m_reen = json.loads((await _http_req(port, "GET", "/dlc/patch_manifest.json"))[2])
        e_clubs2 = next(f for f in m_reen["files"] if f["name"] == "revived_clubs.cpk")
        self.assertEqual(e_clubs2["size"], len(clubs_v2))
        self.assertEqual(e_clubs2["sha256"], hashlib.sha256(clubs_v2).hexdigest())

        # Delete catalog entry MUST NOT delete CPK file on disk
        st, hdrs, _ = await _http_req(
            port, "POST", "/admin/patches/delete", _form_body({"name": "revived_clubs.cpk"}),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        self.assertEqual(st, 303)
        self.assertIn("msg=", hdrs.get("location", ""))
        self.assertTrue((dlc_dir / "revived_clubs.cpk").is_file())
        m_del = json.loads((await _http_req(port, "GET", "/dlc/patch_manifest.json"))[2])
        self.assertEqual([f["name"] for f in m_del["files"]], ["revived_base.cpk"])

        # Internal state file is NOT downloadable via /dlc/
        st, _, _ = await _http_req(port, "GET", "/dlc/.patch_catalog_state.json")
        self.assertEqual(st, 404)

        # LiveUpdate flow & download remain completely intact
        st, _, lu_body = await _http_req(port, "POST", "/pes18/flow", b"msgid=CMD_GET_DLC_FILELIST&rqid=3&file_type=LIVEDATA")
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(lu_body)["dlcfile_list_count"], 1)

    async def test_validation_path_traversal_cycles_and_security(self) -> None:
        port = self.http.bound_port
        dlc_dir = Path(self.cfg.dlc_dir)
        dlc_dir.mkdir(parents=True, exist_ok=True)
        (dlc_dir / "a.cpk").write_bytes(b"CPK_A_DATA")
        (dlc_dir / "b.cpk").write_bytes(b"CPK_B_DATA")
        (dlc_dir / "LIVE00000000.cpk").write_bytes(b"CPK_LIVE_DATA")
        (dlc_dir / "dt80_400E_x64.cpk").write_bytes(b"CPK_DP4_DATA")

        # Reject path traversal, dotfiles, reserved prefixes, missing files
        for bad_name in ("../outside.cpk", "sub/a.cpk", "sub\\a.cpk", ".hidden.cpk", "LIVE00000000.cpk", "dt80_400E_x64.cpk", "CON.cpk", "missing.cpk"):
            ok, _ = self.http.patch_catalog.save_entry({"name": bad_name})
            self.assertFalse(ok, f"Should reject {bad_name!r}")

        # Reject cyclic requires (a -> b -> a)
        ok_a, _ = self.http.patch_catalog.save_entry({"name": "a.cpk", "enabled": "1"})
        ok_b, _ = self.http.patch_catalog.save_entry({"name": "b.cpk", "requires": "a.cpk", "enabled": "1"})
        self.assertTrue(ok_a and ok_b)
        ok_cyc, err_cyc = self.http.patch_catalog.save_entry({"name": "a.cpk", "requires": "b.cpk", "enabled": "1"})
        self.assertFalse(ok_cyc)
        self.assertIn("Circular", err_cyc)

        # Admin auth + no CORS + same-origin POST enforcement
        self.cfg.admin_token = "adm-secret"
        self.cfg.web_cors_origins = ["https://web.example.com"]
        host_hdr = f"127.0.0.1:{port}"

        st, hdrs, _ = await _http_req(port, "GET", "/api/patches", headers={"Origin": "https://web.example.com"})
        self.assertEqual(st, 401)
        self.assertNotIn("access-control-allow-origin", hdrs)

        st, hdrs, _ = await _http_req(
            port, "GET", "/api/patches",
            headers={"Authorization": "Bearer adm-secret", "Origin": "https://web.example.com"},
        )
        self.assertEqual(st, 200)
        self.assertNotIn("access-control-allow-origin", hdrs)

        # Cross-origin POST /admin/patches/save rejected with 403 even with valid token & allowlisted CORS origin
        st, hdrs, _ = await _http_req(
            port, "POST", "/admin/patches/save", _form_body({"name": "a.cpk"}),
            headers={
                "Host": host_hdr,
                "Authorization": "Bearer adm-secret",
                "Origin": "https://web.example.com",
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        self.assertEqual(st, 403)
        self.assertNotIn("access-control-allow-origin", hdrs)

        # Same-origin POST with valid token succeeds
        st, hdrs, _ = await _http_req(
            port, "POST", "/admin/patches/save", _form_body({"name": "a.cpk", "title": "Pack A"}),
            headers={
                "Host": host_hdr,
                "Authorization": "Bearer adm-secret",
                "Origin": f"http://{host_hdr}",
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        self.assertEqual(st, 303)
        self.assertIn("msg=", hdrs.get("location", ""))

    async def test_hashing_runs_off_event_loop(self) -> None:
        port = self.http.bound_port
        dlc_dir = Path(self.cfg.dlc_dir)
        dlc_dir.mkdir(parents=True, exist_ok=True)
        (dlc_dir / "big_pack.cpk").write_bytes(b"CPK_BIG_SAMPLE" * 50)

        started = threading.Event()
        release = threading.Event()
        real_hash = patch_catalog_store.compute_file_sha256

        def slow_hash(path: Path) -> tuple[int, int, str]:
            started.set()
            release.wait(timeout=5.0)
            return real_hash(path)

        with mock.patch.object(patch_catalog_store, "compute_file_sha256", side_effect=slow_hash):
            save_task = asyncio.create_task(
                _http_req(
                    port,
                    "POST",
                    "/admin/patches/save",
                    _form_body({"name": "big_pack.cpk", "title": "Big Pack"}),
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                )
            )
            # Wait until worker thread enters slow_hash
            while not started.is_set():
                await asyncio.sleep(0.01)
            # While slow_hash is blocked in worker thread, /health MUST respond immediately
            st_health, _, _ = await _http_req(port, "GET", "/health")
            self.assertEqual(st_health, 200)
            release.set()
            st_save, hdrs_save, _ = await save_task
            self.assertEqual(st_save, 303)
            self.assertIn("msg=", hdrs_save.get("location", ""))


if __name__ == "__main__":
    unittest.main()
