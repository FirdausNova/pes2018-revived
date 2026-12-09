"""Asyncio HTTP server for PES 2018 NTL GateInfo, CMD_AUTH_STEAM, and Info endpoints.

Verified endpoints from PES2018.exe:
  - /ntl/api/GateInfo.php                  (VA 0x1424e3448, sub_140F28140)
  - CMD_AUTH_STEAM form-urlencoded POST    (VA 0x1425bd4a0, sub_141B115E0)
  - /XME998-E1/info/                       (VA 0x1422de518)
  - /pes18_trial_pc/trial/get_trial_url_list.php (VA 0x1422de720)
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
import time
import urllib.parse
from typing import Any

from .config import RESULT_OK, ServerConfig
from .database import Database

log = logging.getLogger("pes18.http")

MAX_HTTP_HEADER = 16 * 1024
MAX_HTTP_BODY = 256 * 1024


class Pes18HttpServer:
    def __init__(self, cfg: ServerConfig, db: Database, tcp_server: Any | None = None) -> None:
        self.cfg = cfg
        self.db = db
        self.tcp_server = tcp_server
        self._server: asyncio.AbstractServer | None = None

    async def start(self) -> None:
        self._server = await asyncio.start_server(
            self._handle_client,
            host=self.cfg.bind_host,
            port=self.cfg.http_port,
        )
        addrs = ", ".join(str(s.getsockname()) for s in (self._server.sockets or []))
        log.info("PES 2018 HTTP server (NTL/AuthSteam/Info) listening on %s", addrs)

    @property
    def bound_port(self) -> int:
        if not self._server or not self._server.sockets:
            return self.cfg.http_port
        return int(self._server.sockets[0].getsockname()[1])

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        try:
            raw_hdr = await reader.readuntil(b"\r\n\r\n")
            if len(raw_hdr) > MAX_HTTP_HEADER:
                await self._send_response(writer, 431, "text/plain", b"Headers too large")
                return
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, ConnectionResetError):
            writer.close()
            return

        try:
            lines = raw_hdr.decode("latin1").split("\r\n")
            req_line = lines[0].split(" ")
            if len(req_line) < 2:
                await self._send_response(writer, 400, "text/plain", b"Bad Request")
                return
            method, target = req_line[0].upper(), req_line[1]
            headers: dict[str, str] = {}
            for line in lines[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    headers[k.strip().lower()] = v.strip()

            content_len = int(headers.get("content-length", "0") or "0")
            if content_len < 0 or content_len > MAX_HTTP_BODY:
                await self._send_response(writer, 413, "text/plain", b"Payload too large")
                return

            body = await reader.readexactly(content_len) if content_len > 0 else b""
            status, ctype, resp_body = self._route(method, target, body)
            await self._send_response(writer, status, ctype, resp_body)
        except Exception:
            log.exception("HTTP request handling error")
            try:
                await self._send_response(writer, 500, "text/plain", b"Internal Server Error")
            except Exception:
                pass
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

    def _route(self, method: str, target: str, body: bytes) -> tuple[int, str, bytes]:
        parsed = urllib.parse.urlsplit(target)
        path = parsed.path
        params = dict(urllib.parse.parse_qsl(parsed.query))
        if body:
            try:
                form = dict(urllib.parse.parse_qsl(body.decode("utf-8", errors="ignore")))
                params.update(form)
            except Exception:
                pass

        log.info(
            "HTTP %s %s params=%s body=%r",
            method,
            path,
            list(params.keys()),
            body[:300],
        )

        # 1. NTL GateInfo.php (verified in sub_141667640 + sub_14166AEA0: KEY: VALUE lines)
        if path.lower().endswith("/ntl/api/gateinfo.php"):
            now = int(time.time())
            gate_text = (
                f"STATUS: 200\r\n"
                f"API_STATUS: 1\r\n"
                f"LOG_ACTIVE: 0\r\n"
                f"SERVER_TIME: {now}\r\n"
                f"PUT_LOG_URL: http://{self.cfg.public_host}:{self.cfg.http_port}/ntl/api/PutLog.php\r\n"
            )
            return 200, "text/plain; charset=utf-8", gate_text.encode("utf-8")

        # 2. CMD_AUTH_STEAM (sub_141B115E0 req form-urlencoded; sub_1418D08F0 HTTP resp is JSON)
        if params.get("msgid") == "CMD_AUTH_STEAM" or path.lower().endswith("/auth_steam"):
            rqid = int(params.get("rqid", "0") or "0")
            steamid = str(params.get("steamid", ""))
            if steamid:
                self.db.get_or_create_account(f"steam_{steamid}", steam_id=steamid)
            resp = {
                "msgid": "CMD_AUTH_STEAM",
                "rqid": rqid,
                "result": RESULT_OK,
            }
            return 200, "application/json", json.dumps(resp).encode("utf-8")

        # 2b. CMD_GET_AVATAR_HTTP (verified in sub_1418D08F0 + sub_1415DCDC0:
        #     avatar_data is Base64, avatar_data_size is binary size <= 32768)
        if params.get("msgid") == "CMD_GET_AVATAR_HTTP" or path.lower().endswith("/avatar"):
            rqid = int(params.get("rqid", "0") or "0")
            pid = int(params.get("pid", "0") or "0")
            p = self.db.get_player_by_pid(pid) if pid > 0 else None
            avatar_data = p.avatar_data if p else ""
            avatar_md5 = p.avatar_md5 if p else ""
            avatar_size = p.avatar_data_size if p else 0
            if avatar_data and avatar_size <= 0:
                avatar_size = 12288
            resp = {
                "msgid": "CMD_GET_AVATAR_HTTP",
                "rqid": rqid,
                "result": RESULT_OK,
                "avatar_data_size": avatar_size,
                "avatar_data": avatar_data,
                "avatar_md5": avatar_md5,
            }
            return 200, "application/json", json.dumps(resp).encode("utf-8")

        # 2c. CMD_GET_DLC_FILELIST (verified in sub_141A1B1C0: HTTP POST /flow -> JSON)
        if params.get("msgid") == "CMD_GET_DLC_FILELIST" or path.lower().endswith("/flow"):
            rqid = int(params.get("rqid", "0") or "0")
            resp = {
                "msgid": "CMD_GET_DLC_FILELIST",
                "rqid": rqid,
                "result": RESULT_OK,
                "dlcfile_list_count": 0,
                "dlcfile_list": [],
            }
            return 200, "application/json", json.dumps(resp).encode("utf-8")

        # 3. Server-side Account Logout & Switcher Web Panel (/admin)
        if path in ("/admin", "/admin/"):
            return 200, "text/html; charset=utf-8", self._render_admin_page(params.get("msg", "")).encode("utf-8")

        if path == "/admin/logout" and method == "POST":
            kicked = self.tcp_server.kick_all_sessions() if self.tcp_server else 0
            return self._redirect(f"/admin?msg=Logged+out+({kicked}+session+disconnected)")

        if path == "/admin/new_account" and method == "POST":
            kicked = self.tcp_server.kick_all_sessions() if self.tcp_server else 0
            self.db.prepare_new_account_on_next_login()
            return self._redirect(
                f"/admin?msg=Logged+out+({kicked})+and+armed+New+Account+creation+for+next+login"
            )

        if path == "/admin/switch" and method == "POST":
            acc_id = int(params.get("account_id", "0") or "0")
            ok = self.db.switch_active_account(acc_id)
            kicked = self.tcp_server.kick_all_sessions() if self.tcp_server else 0
            msg = f"Switched+to+account+{acc_id}+(disconnected+{kicked})" if ok else "Account+not+found"
            return self._redirect(f"/admin?msg={msg}")

        # 3. Info endpoint (VA 0x1422de518: http://info.service.konami.net/XME998-E1/info/)
        if "/info/" in path.lower():
            return 200, "text/plain; charset=utf-8", b"PES 2018 Revived Private Server Online\n"

        # 4. Trial URL list (VA 0x1422de720)
        if path.lower().endswith("get_trial_url_list.php"):
            return 200, "application/json", json.dumps({"result": RESULT_OK, "urls": []}).encode("utf-8")

        # 5. Health check
        if path == "/health":
            return 200, "application/json", json.dumps({"status": "ok", "game": "PES2018"}).encode("utf-8")

        return 404, "text/plain", b"Not Found"

    def _redirect(self, location: str) -> tuple[int, str, bytes]:
        return 303, f"text/plain\r\nLocation: {location}", b"Redirecting"

    def _render_admin_page(self, notice: str = "") -> str:
        sessions = self.tcp_server.list_active_sessions() if self.tcp_server else []
        accounts = self.db.list_accounts_summary()
        sess_rows = "".join(
            f"<tr><td>{html.escape(str(s['peer']))}</td><td>{html.escape(str(s['username']))}</td>"
            f"<td>{html.escape(str(s['account_id']))}</td><td>{html.escape(str(s['current_pid']))}</td></tr>"
            for s in sessions
        ) or "<tr><td colspan='4'>No active online session</td></tr>"

        acc_rows = ""
        for a in accounts:
            badge = "<b>[ACTIVE]</b>" if a["is_active"] else ""
            av = f"Yes ({a['avatar_data_size']}B)" if a["avatar_data_size"] else "None"
            acc_rows += (
                f"<tr><td>{a['account_id']} {badge}</td>"
                f"<td>{html.escape(str(a['username']))}</td>"
                f"<td>{html.escape(str(a['player_name'] or '(no player yet)'))}</td>"
                f"<td>{a['gp'] if a['gp'] is not None else '-'}</td>"
                f"<td>{av}</td>"
                f"<td><form method='POST' action='/admin/switch' style='margin:0'>"
                f"<input type='hidden' name='account_id' value='{a['account_id']}'>"
                f"<button type='submit'>Use This Account</button></form></td></tr>"
            )
        if not acc_rows:
            acc_rows = "<tr><td colspan='6'>No accounts yet</td></tr>"

        banner = f"<p style='padding:10px;background:#e6f7ec;border:1px solid #2e8b57'>{html.escape(notice)}</p>" if notice else ""
        return f"""<!doctype html>
<html><head><meta charset="utf-8"><title>PES 2018 Revived - Account &amp; Logout Panel</title>
<style>
body {{ font-family: system-ui, sans-serif; max-width: 860px; margin: 24px auto; padding: 0 16px; background:#f7f8fa; color:#1c1e21; }}
table {{ border-collapse: collapse; width: 100%; background:#fff; margin-bottom: 20px; }}
th, td {{ border: 1px solid #d0d7de; padding: 8px 10px; text-align: left; }}
th {{ background: #eef2f6; }}
button {{ padding: 6px 12px; cursor: pointer; }}
.actions {{ display: flex; gap: 12px; margin-bottom: 20px; }}
.danger {{ background: #d93025; color: #fff; border: none; border-radius: 4px; }}
.primary {{ background: #1a73e8; color: #fff; border: none; border-radius: 4px; }}
</style></head><body>
<h1>PES 2018 Revived — Account &amp; Logout Panel</h1>
{banner}
<div class="actions">
  <form method="POST" action="/admin/logout"><button class="danger" type="submit">Logout Active Session</button></form>
  <form method="POST" action="/admin/new_account"><button class="primary" type="submit">Logout &amp; Create New Account</button></form>
</div>
<h2>Active Online Sessions</h2>
<table><tr><th>Peer</th><th>Username</th><th>Account ID</th><th>Player PID</th></tr>{sess_rows}</table>
<h2>Saved Accounts &amp; Players</h2>
<table><tr><th>Account</th><th>Username</th><th>Player Name</th><th>GP</th><th>Avatar</th><th>Action</th></tr>{acc_rows}</table>
</body></html>"""

    async def _send_response(
        self,
        writer: asyncio.StreamWriter,
        status: int,
        content_type: str,
        body: bytes,
    ) -> None:
        reason = {200: "OK", 303: "See Other", 400: "Bad Request", 404: "Not Found", 413: "Payload Too Large", 431: "Request Header Fields Too Large", 500: "Internal Server Error"}.get(status, "OK")
        header = (
            f"HTTP/1.1 {status} {reason}\r\n"
            f"Content-Type: {content_type}\r\n"
            f"Content-Length: {len(body)}\r\n"
            f"Connection: close\r\n"
            f"\r\n"
        ).encode("latin1")
        writer.write(header + body)
        await writer.drain()
