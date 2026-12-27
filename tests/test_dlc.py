"""Tests for CRIWARE CPK codec, DpFileList.bin, DlcStore, and LiveUpdate HTTP/TCP flow."""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

from pes18_server.config import RESULT_OK, ServerConfig
from pes18_server.cpk import (
    DPFILELIST_SIZE,
    build_dpfilelist,
    extract_cpk_files,
    parse_dpfilelist,
    read_cpk,
    write_cpk,
)
from pes18_server.database import Database
from pes18_server.store.dlc_store import DlcStore, format_wu_version_str, sanitize_dlc_filename
from pes18_server.handlers import ClientSession, CommandDispatcher
from pes18_server.httpd.http_server import Pes18HttpServer

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.build_liveupdate_cpk import (
    LIVEUPDATE_14_FILES,
    build_liveupdate_files,
    validate_delta_payload,
)
from tools.install_patch import install_from_dir, make_manifest, uninstall_patch


class CpkAndDpFileListTests(unittest.TestCase):
    def test_cpk_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cpk_path = Path(tmp) / "sample.cpk"
            src = {
                "common/etc/version/version_wu.bin": b"100" + b"\x00" * 27,
                "Coach.bin": b"C" * 16,
                "Player.bin": b"\x04\x10\x81WESYS" + b"A" * 120,
                "ara/string/all.str": b"STR",
                "Asset/model/bg/a.bin": b"BG",
                "TeamWeekly.bin": b"",
            }
            size = write_cpk(cpk_path, src)
            self.assertGreater(size, 2048)
            raw = cpk_path.read_bytes()
            self.assertEqual(raw[:4], b"CPK ")
            self.assertEqual(raw[2042:2048], b"(c)CRI")

            entries = read_cpk(cpk_path)
            self.assertEqual(len(entries), 6)
            # Verify CRIWARE Sorted=1 uppercase full-path binary search order
            paths = [e.full_path for e in entries]
            self.assertEqual(
                paths,
                [
                    "ara/string/all.str",
                    "Asset/model/bg/a.bin",
                    "Coach.bin",
                    "common/etc/version/version_wu.bin",
                    "Player.bin",
                    "TeamWeekly.bin",
                ],
            )
            extracted = extract_cpk_files(cpk_path)
            self.assertEqual(extracted, src)

    def test_dpfilelist_round_trip(self) -> None:
        items = [
            ("dt80_100E_x64.cpk", 100, 10200),
            ("dt80_400E_x64.cpk", 400, 10500),
            ("smkdb_sy.cpk", 400, 10500),
        ]
        blob = build_dpfilelist(items)
        self.assertEqual(len(blob), DPFILELIST_SIZE)
        parsed = parse_dpfilelist(blob)
        self.assertEqual(
            parsed,
            [
                ("dt80_100E_x64.cpk", 100, 10200, 1),
                ("dt80_400E_x64.cpk", 400, 10500, 1),
                ("smkdb_sy.cpk", 400, 10500, 1),
            ],
        )

    def test_liveupdate_builder_packages_14_root_files_and_version(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src_cpk = Path(tmp) / "src_db.cpk"
            ddir = Path(tmp) / "deltas"
            ddir.mkdir()
            (ddir / "Player.bin").write_bytes(b"P" * 192)
            write_cpk(
                src_cpk,
                {
                    "common/etc/pesdb/Team.bin": b"\x04\x10\x81WESYS_TEAM",
                },
            )
            out_files = build_liveupdate_files(
                src_cpk, version_int=105, delta_dir=ddir, include_pesdb=True
            )
            self.assertEqual(out_files["common/etc/version/version_wu.bin"][:4], b"105\x00")
            self.assertEqual(len(out_files["common/etc/version/version_wu.bin"]), 30)
            for req_name in LIVEUPDATE_14_FILES:
                self.assertIn(req_name, out_files)
                self.assertGreater(len(out_files[req_name]), 0)
            self.assertEqual(out_files["Player.bin"], b"P" * 192)
            self.assertEqual(out_files["common/etc/pesdb/Team.bin"], b"\x04\x10\x81WESYS_TEAM")
            ok_big, _ = validate_delta_payload("Player.bin", b"X" * (192 * 9601))
            self.assertFalse(ok_big)

    def test_install_patch_from_dir_manifest_and_uninstall(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src_dl = Path(tmp) / "p1" / "download"
            dst_game = Path(tmp) / "p2"
            dst_dl = dst_game / "download"
            src_dl.mkdir(parents=True)
            dst_dl.mkdir(parents=True)

            (dst_dl / "dt80_100E_x64.cpk").write_bytes(b"CPK " + b"\x00" * 64)
            orig_dp = build_dpfilelist([("dt80_100E_x64.cpk", 100, 10200)])
            (dst_dl / "DpFileList.bin").write_bytes(orig_dp)

            (src_dl / "smkdb_sy.cpk").write_bytes(b"CPK " + b"S" * 100)
            (src_dl / "smkdb_ki.cpk").write_bytes(b"CPK " + b"K" * 200)
            (src_dl / "DpFileList.bin").write_bytes(
                build_dpfilelist(
                    [
                        ("dt80_100E_x64.cpk", 100, 10200),
                        ("smkdb_sy.cpk", 400, 10500),
                        ("smkdb_ki.cpk", 400, 10500),
                    ]
                )
            )

            count = install_from_dir(dst_game, src_dl)
            self.assertEqual(count, 2)
            self.assertTrue((dst_dl / "DpFileList.bin.orig_dp4").is_file())
            installed = [n for n, *_ in parse_dpfilelist((dst_dl / "DpFileList.bin").read_bytes())]
            self.assertEqual(installed, ["dt80_100E_x64.cpk", "smkdb_sy.cpk", "smkdb_ki.cpk"])

            mf = make_manifest(src_dl, Path(tmp) / "patch_manifest.json")
            self.assertEqual([f["name"] for f in mf["files"]], ["smkdb_sy.cpk", "smkdb_ki.cpk"])

            self.assertTrue(uninstall_patch(dst_game))
            self.assertEqual((dst_dl / "DpFileList.bin").read_bytes(), orig_dp)


class DlcStoreAndHttpFlowTests(unittest.TestCase):
    def _make_cpk_bytes(self, tmp: str) -> bytes:
        p = Path(tmp) / "test_live.cpk"
        write_cpk(p, {"common/etc/version/version_wu.bin": b"105" + b"\x00" * 27})
        return p.read_bytes()

    def test_dlc_store_validation_and_version_format(self) -> None:
        self.assertEqual(sanitize_dlc_filename("../evil.cpk"), "evil.cpk")
        self.assertEqual(sanitize_dlc_filename("bad name.cpk"), "")
        self.assertEqual(format_wu_version_str(0), "0.00")
        self.assertEqual(format_wu_version_str(105), "1.05")

        with tempfile.TemporaryDirectory() as tmp:
            store = DlcStore(Path(tmp) / "dlc")
            ok, _ = store.save_liveupdate("bad.cpk", b"NOT_A_CPK" * 10, dlc_version=100)
            self.assertFalse(ok)
            self.assertEqual(store.active_livedata_version_str(), "0.00")

    def test_http_flow_download_admin_and_svrversion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = ServerConfig(
                public_host="127.0.0.1",
                http_port=8080,
                db_path=str(Path(tmp) / "test.db"),
                dlc_dir=str(Path(tmp) / "dlc"),
            )
            db = Database(cfg.db_path)
            dlc_store = DlcStore(cfg.dlc_dir)
            dispatcher = CommandDispatcher(cfg, db, dlc_store=dlc_store)
            http_srv = Pes18HttpServer(cfg, db, dlc_store=dlc_store)
            try:
                cpk_bytes = self._make_cpk_bytes(tmp)
                expected_md5 = hashlib.md5(cpk_bytes).hexdigest()

                # Upload via /admin/dlc/upload
                st, _ct, resp_raw = http_srv._route(
                    "POST",
                    "/admin/dlc/upload?filename=LIVE00000000.cpk&version=105",
                    cpk_bytes,
                )
                self.assertEqual(st, 200)
                self.assertTrue(json.loads(resp_raw)["ok"])

                # /flow returns exact CMD_GET_DLC_FILELIST JSON schema
                st, _ct, flow_raw = http_srv._route(
                    "POST",
                    "/pes18/flow",
                    b"msgid=CMD_GET_DLC_FILELIST&rqid=7&file_type=LIVEDATA&region=REGION_ALL",
                )
                self.assertEqual(st, 200)
                flow = json.loads(flow_raw)
                self.assertEqual(flow["result"], RESULT_OK)
                self.assertEqual(flow["rqid"], 7)
                self.assertEqual(flow["dlcfile_list_count"], 1)
                entry = flow["dlcfile_list"][0]
                self.assertEqual(entry["name"], "LIVE00000000.cpk")
                self.assertEqual(entry["size"], len(cpk_bytes))
                self.assertEqual(entry["hash"], expected_md5)
                self.assertEqual(entry["dlc_version"], "105")
                self.assertEqual(entry["required_program_version"], 10500)
                self.assertEqual(entry["url"], "http://127.0.0.1:8080/dlc/LIVE00000000.cpk")

                # Download via GET /dlc/<filename>
                st, ct, dl_bytes = http_srv._route("GET", "/dlc/LIVE00000000.cpk", b"")
                self.assertEqual(st, 200)
                self.assertEqual(ct, "application/octet-stream")
                self.assertEqual(dl_bytes, cpk_bytes)

                # CMD_GET_SVRVERSION reflects active LiveUpdate version
                sess = ClientSession(peer="127.0.0.1:1234")
                ver_resp = dispatcher._cmd_get_svrversion(sess, {})
                self.assertEqual(ver_resp["livedata_version"], "1.05")

                # Admin page renders active LiveUpdate details
                st, _ct, html_bytes = http_srv._route("GET", "/admin", b"")
                self.assertEqual(st, 200)
                self.assertIn(b"LIVE00000000.cpk", html_bytes)
                self.assertIn(expected_md5.encode("ascii"), html_bytes)

                # Toggle off disables delivery and resets livedata_version
                st, _ct, _ = http_srv._route("POST", "/admin/dlc/toggle", b"enabled=0")
                self.assertEqual(st, 303)
                ver_resp2 = dispatcher._cmd_get_svrversion(sess, {})
                self.assertEqual(ver_resp2["livedata_version"], "0.00")
                st, _ct, flow_raw2 = http_srv._route(
                    "POST",
                    "/pes18/flow",
                    b"msgid=CMD_GET_DLC_FILELIST&rqid=8&file_type=LIVEDATA",
                )
                self.assertEqual(json.loads(flow_raw2)["dlcfile_list_count"], 0)
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
