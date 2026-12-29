"""Tests verifying sensitive HTTP params and request bodies are redacted from logs."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from pes18_server.config import ServerConfig
from pes18_server.database import Database
from pes18_server.httpd.http_security import redact_body_for_log, redact_params
from pes18_server.httpd.http_server import Pes18HttpServer


class HttpLogRedactionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test.db"
        self.cfg = ServerConfig(
            db_path=str(self.db_path),
            dlc_dir=str(Path(self._tmp.name) / "dlc"),
            admin_token="fixture-admin-tok-9911",
        )
        self.db = Database(self.db_path)
        self.http = Pes18HttpServer(self.cfg, self.db)

    def tearDown(self) -> None:
        self.db.close()
        self._tmp.cleanup()

    def test_admin_login_body_never_logged_in_plaintext(self) -> None:
        secret_tok = "fixture-admin-tok-9911"
        secret_pw = "fixture-pass-7733"

        with self.assertLogs("pes18.http", level="INFO") as cm:
            status, _, _ = self.http._route("POST", "/admin/login", f"token={secret_tok}".encode("utf-8"))
        self.assertEqual(status, 303)
        joined = "\n".join(cm.output)
        self.assertNotIn(secret_tok, joined)
        self.assertIn("<redacted", joined)

        with self.assertLogs("pes18.http", level="INFO") as cm2:
            self.http._route("POST", "/admin/login", f"name=alice&password={secret_pw}".encode("utf-8"))
        joined2 = "\n".join(cm2.output)
        self.assertNotIn(secret_pw, joined2)
        self.assertIn("<redacted", joined2)

    def test_non_login_form_and_json_sensitive_fields_are_redacted(self) -> None:
        tok = "fixture-tok-4455"
        pw = "fixture-pw-6677"

        with self.assertLogs("pes18.http", level="INFO") as cm_form:
            self.http._route(
                "POST",
                "/api/account/profile",
                f"pid=7&token={tok}&new_password={pw}&note=hello".encode("utf-8"),
            )
        out_form = "\n".join(cm_form.output)
        self.assertNotIn(tok, out_form)
        self.assertNotIn(pw, out_form)
        self.assertIn("[REDACTED]", out_form)
        self.assertIn("note=hello", out_form)

        payload = json.dumps({"pid": 7, "password": pw, "nested": {"admin_token": tok, "keep": "ok"}}).encode("utf-8")
        with self.assertLogs("pes18.http", level="INFO") as cm_json:
            self.http._route("POST", "/api/account/profile", payload)
        out_json = "\n".join(cm_json.output)
        self.assertNotIn(tok, out_json)
        self.assertNotIn(pw, out_json)
        self.assertIn("[REDACTED]", out_json)
        self.assertIn('"keep": "ok"', out_json)

    def test_malformed_sensitive_body_falls_back_to_full_redaction(self) -> None:
        secret = "fixture-broken-json-8899"
        with self.assertLogs("pes18.http", level="INFO") as cm:
            self.http._route("POST", "/api/account/profile", f'{{"token": "{secret}", "bad": '.encode("utf-8"))
        out = "\n".join(cm.output)
        self.assertNotIn(secret, out)
        self.assertIn("<redacted", out)

    def test_upload_routes_redact_sensitive_query_params(self) -> None:
        tok = "fixture-query-tok-2211"
        pw = "fixture-query-pw-3344"

        with self.assertLogs("pes18.http", level="INFO") as cm_banner:
            self.http._route(
                "POST",
                f"/admin/upload_banner?compe_id=1&kind=banner&token={tok}&password={pw}",
                b"not-a-png",
            )
        out_banner = "\n".join(cm_banner.output)
        self.assertNotIn(tok, out_banner)
        self.assertNotIn(pw, out_banner)
        self.assertIn("[REDACTED]", out_banner)
        self.assertIn("compe_id", out_banner)

        with self.assertLogs("pes18.http", level="INFO") as cm_dlc:
            self.http._route(
                "POST",
                f"/admin/dlc/upload?filename=LIVE00000000.cpk&token={tok}",
                b"bad-cpk",
            )
        out_dlc = "\n".join(cm_dlc.output)
        self.assertNotIn(tok, out_dlc)
        self.assertIn("[REDACTED]", out_dlc)
        self.assertIn("LIVE00000000.cpk", out_dlc)

    def test_regular_game_http_body_remains_visible_and_helpers_handle_variants(self) -> None:
        with self.assertLogs("pes18.http", level="INFO") as cm:
            self.http._route("POST", "/pes18/flow", b"msgid=CMD_GET_DLC_FILELIST&rqid=5&file_type=LIVEDATA")
        out = "\n".join(cm.output)
        self.assertIn("CMD_GET_DLC_FILELIST", out)
        self.assertIn("LIVEDATA", out)

        redacted = redact_params(
            {
                "Password": "a",
                "current_password": "b",
                "API_KEY": "c",
                "steam_ticket": "d",
                "Cookie": "e",
                "name": "PlayerOne",
                "nested": [{"secret_val": "f", "ok": 1}],
            }
        )
        for key in ("Password", "current_password", "API_KEY", "steam_ticket", "Cookie"):
            self.assertEqual(redacted[key], "[REDACTED]")
        self.assertEqual(redacted["name"], "PlayerOne")
        self.assertEqual(redacted["nested"][0]["secret_val"], "[REDACTED]")
        self.assertEqual(redacted["nested"][0]["ok"], 1)

        self.assertEqual(redact_body_for_log("/admin/login", b""), "b''")
        self.assertIn("<redacted", redact_body_for_log("/admin/account/password_reset", b"account_id=1"))


if __name__ == "__main__":
    unittest.main()
