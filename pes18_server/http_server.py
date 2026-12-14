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
HTTP_READ_TIMEOUT = 15.0


class Pes18HttpServer:
    def __init__(self, cfg: ServerConfig, db: Database, tcp_server: Any | None = None) -> None:
        self.cfg = cfg
        self.db = db
        self.tcp_server = tcp_server
        self._server: asyncio.AbstractServer | None = None
        self._msgid_routes = {
            "CMD_AUTH_STEAM": self._handle_auth_steam,
            "CMD_GET_AVATAR_HTTP": self._handle_avatar,
            "CMD_GET_DLC_FILELIST": self._handle_flow,
            "CMD_GET_DIVISION_RANKING": self._handle_ranking,
            "CMD_GET_DIVISION_RANKING_BYID_CLIENT": self._handle_ranking,
            "CMD_GET_RANKING": self._handle_ranking,
            "CMD_GET_RANKING_BYID_CLIENT": self._handle_ranking,
        }
        self._exact_routes = {
            ("GET", "/admin"): self._handle_admin_page,
            ("GET", "/admin/"): self._handle_admin_page,
            ("POST", "/admin/logout"): self._handle_admin_logout,
            ("POST", "/admin/new_account"): self._handle_admin_new_account,
            ("POST", "/admin/switch"): self._handle_admin_switch,
            ("POST", "/admin/delete_banner"): self._handle_admin_delete_banner,
            ("GET", "/health"): self._handle_health,
        }
        self._suffix_routes = (
            ("/ntl/api/gateinfo.php", self._handle_gateinfo),
            ("/auth_steam", self._handle_auth_steam),
            ("/avatar", self._handle_avatar),
            ("/banner", self._handle_comp_asset),
            ("/logo", self._handle_comp_asset),
            ("/adfile", self._handle_comp_asset),
            ("/flow", self._handle_flow),
            ("/division_rank_byid", self._handle_ranking),
            ("/division_rank", self._handle_ranking),
            ("/rank_byid", self._handle_ranking),
            ("/rank", self._handle_ranking),
            ("get_trial_url_list.php", self._handle_trial_url_list),
        )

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
            raw_hdr = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=HTTP_READ_TIMEOUT)
            if len(raw_hdr) > MAX_HTTP_HEADER:
                await self._send_response(writer, 431, "text/plain", b"Headers too large")
                return
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, asyncio.TimeoutError, ConnectionResetError):
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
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

            body = (
                await asyncio.wait_for(reader.readexactly(content_len), timeout=HTTP_READ_TIMEOUT)
                if content_len > 0
                else b""
            )
            status, ctype, resp_body = self._route(method, target, body)
            await self._send_response(writer, status, ctype, resp_body)
        except (asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionResetError):
            pass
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

        if method == "POST" and path == "/admin/upload_banner":
            log.info("HTTP POST /admin/upload_banner params=%s bytes=%d", params, len(body))
            return self._handle_admin_upload_banner(params, body)

        if body:
            try:
                params.update(dict(urllib.parse.parse_qsl(body.decode("utf-8", errors="ignore"))))
            except Exception:
                pass

        log.info("HTTP %s %s params=%s body=%r", method, path, list(params.keys()), body[:300])

        path_low = path.lower()
        handler = self._msgid_routes.get(params.get("msgid", ""))
        if handler is not None:
            return handler(params)

        for suffix, suffix_handler in self._suffix_routes:
            if path_low.endswith(suffix):
                return suffix_handler(params)

        exact_handler = self._exact_routes.get((method, path))
        if exact_handler is not None:
            return exact_handler(params)

        if "/info/" in path_low:
            return self._handle_info(params)

        return 404, "text/plain", b"Not Found"

    def _handle_gateinfo(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        # Verified in sub_141667640 + sub_14166AEA0: KEY: VALUE lines
        now = int(time.time())
        gate_text = (
            f"STATUS: 200\r\n"
            f"API_STATUS: 1\r\n"
            f"LOG_ACTIVE: 0\r\n"
            f"SERVER_TIME: {now}\r\n"
            f"PUT_LOG_URL: http://{self.cfg.public_host}:{self.cfg.http_port}/ntl/api/PutLog.php\r\n"
        )
        return 200, "text/plain; charset=utf-8", gate_text.encode("utf-8")

    def _handle_auth_steam(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        # sub_141B115E0 req form-urlencoded; sub_1418D08F0 HTTP resp is JSON
        rqid = int(params.get("rqid", "0") or "0")
        steamid = str(params.get("steamid", ""))
        if steamid:
            self.db.get_or_create_account(f"steam_{steamid}", steam_id=steamid)
        resp = {"msgid": "CMD_AUTH_STEAM", "rqid": rqid, "result": RESULT_OK}
        return 200, "application/json", json.dumps(resp).encode("utf-8")

    def _handle_avatar(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        # Verified in sub_1418D08F0 + sub_1415DCDC0: Base64 avatar_data, binary size <= 32768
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

    def _handle_flow(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        # Verified in sub_141A1B1C0: HTTP POST /flow -> JSON
        rqid = int(params.get("rqid", "0") or "0")
        resp = {
            "msgid": "CMD_GET_DLC_FILELIST",
            "rqid": rqid,
            "result": RESULT_OK,
            "dlcfile_list_count": 0,
            "dlcfile_list": [],
        }
        return 200, "application/json", json.dumps(resp).encode("utf-8")

    def _handle_ranking(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        # Verified JSON schema in PES2018.exe sub_141A16980, sub_141A259F0, sub_140EC4A70
        rqid = int(params.get("rqid", "0") or "0")
        urltype = str(params.get("urltype", "") or "").upper()
        msgid = str(params.get("msgid", "") or "")
        if not msgid:
            msgid = {
                "DIVISION_RANK": "CMD_GET_DIVISION_RANKING",
                "DIVISION_RANK_BYID": "CMD_GET_DIVISION_RANKING_BYID_CLIENT",
                "RANK": "CMD_GET_RANKING",
                "RANK_BYID": "CMD_GET_RANKING_BYID_CLIENT",
            }.get(urltype, "CMD_GET_DIVISION_RANKING")

        is_division = msgid.startswith("CMD_GET_DIVISION") or urltype.startswith("DIVISION")
        is_byid = msgid.endswith("_BYID_CLIENT") or "BYID" in urltype

        pid_filter: int | None = None
        if is_byid:
            for key in ("pid", "np_account_id", "account_id", "xuid"):
                raw_val = str(params.get(key, "") or "").strip()
                if raw_val.isdigit() and int(raw_val) > 0:
                    pid_filter = int(raw_val)
                    break

        start_index = int(params.get("start_index", "0") or "0")
        division = params.get("division", "") if is_division else ""
        sort = params.get("sort", "")
        order = params.get("order", "DESC")

        total_rank_num, ranked_rows = self.db.get_ranked_players(
            division=division,
            sort=sort,
            order=order,
            start_index=start_index,
            limit=100,
            pid_filter=pid_filter,
            is_division_ranking=is_division,
        )

        rank_list: list[dict[str, Any]] = []
        for rank_no, p in ranked_rows:
            div_num = min(12, max(1, int(p.division)))
            rank_list.append(
                {
                    "user": {
                        "pid": p.pid,
                        "name": p.name,
                        "xuid": 0,
                        "xuid_one": "",
                        "psn_user_id": {
                            "account_id": p.pid,
                            "online_id": "",
                            "is_valid_cache": "YES",
                        },
                        "npid": {
                            "handler": {"data": "", "term": 0, "dummy": []},
                            "opt": [],
                            "reserved": [],
                        },
                        "division": f"D{div_num}",
                        "favoriteTeam": p.favorite_team,
                        "favoritePlayer": p.favorite_player,
                        "intro": p.intro,
                        "manner": p.manner or "AAA",
                        "match_record": {
                            "win_count": p.win_num,
                            "draw_count": p.draw_num,
                            "lose_count": p.lose_num,
                            "win_s_max": p.cont_win_max_num,
                            "rating": p.rating,
                        },
                    },
                    "rank": rank_no,
                    "point": p.point if is_division else p.rating,
                }
            )

        resp = {
            "msgid": msgid,
            "rqid": rqid,
            "result": RESULT_OK,
            "date": int(time.time()),
            "total_rank_num": total_rank_num,
            "rank_list": rank_list,
        }
        return 200, "application/json", json.dumps(resp).encode("utf-8")

    def _handle_admin_page(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        return 200, "text/html; charset=utf-8", self._render_admin_page(params.get("msg", "")).encode("utf-8")

    def _handle_admin_logout(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        kicked = self.tcp_server.kick_all_sessions() if self.tcp_server else 0
        return self._redirect(f"/admin?msg=Logged+out+({kicked}+session+disconnected)")

    def _handle_admin_new_account(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        kicked = self.tcp_server.kick_all_sessions() if self.tcp_server else 0
        self.db.prepare_new_account_on_next_login()
        return self._redirect(
            f"/admin?msg=Logged+out+({kicked})+and+armed+New+Account+creation+for+next+login"
        )

    def _handle_admin_switch(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        acc_id = int(params.get("account_id", "0") or "0")
        ok = self.db.switch_active_account(acc_id)
        kicked = self.tcp_server.kick_all_sessions() if self.tcp_server else 0
        msg = f"Switched+to+account+{acc_id}+(disconnected+{kicked})" if ok else "Account+not+found"
        return self._redirect(f"/admin?msg={msg}")

    def _handle_comp_asset(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        # Verified in PES2018.exe UtilDlImg (sub_140F3D4C0):
        # GET <BANNER|LOGO|ADFILE url>?fname=<filename> -> raw PNG bytes (<= 256 KB)
        fname = params.get("fname", "")
        raw = self.db.get_competition_asset_by_filename(fname)
        if raw is None:
            return 404, "text/plain", b"Banner Not Found"
        return 200, "image/png", raw

    def _handle_admin_upload_banner(
        self, params: dict[str, str], body: bytes
    ) -> tuple[int, str, bytes]:
        try:
            compe_id = int(params.get("compe_id", "0") or "0")
        except ValueError:
            compe_id = 0
        kind = params.get("kind", "banner")
        ok, info = self.db.set_competition_asset(compe_id, kind, body)
        status = 200 if ok else 400
        return status, "application/json", json.dumps({"ok": ok, "message": info}).encode("utf-8")

    def _handle_admin_delete_banner(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        compe_id = int(params.get("compe_id", "0") or "0")
        kind = params.get("kind", "banner")
        removed = self.db.delete_competition_asset(compe_id, kind)
        msg = f"Reset+{kind}+for+competition+{compe_id}+to+default" if removed else "No+custom+asset+to+reset"
        return self._redirect(f"/admin?msg={msg}")

    def _handle_info(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        # VA 0x1422de518: http://info.service.konami.net/XME998-E1/info/
        return 200, "text/plain; charset=utf-8", b"PES 2018 Revived Private Server Online\n"

    def _handle_trial_url_list(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        # VA 0x1422de720
        return 200, "application/json", json.dumps({"result": RESULT_OK, "urls": []}).encode("utf-8")

    def _handle_health(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        return 200, "application/json", json.dumps({"status": "ok", "game": "PES2018"}).encode("utf-8")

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

        comp_rows = ""
        for c in self.db.list_competition_assets_summary():
            cid = int(c["compe_id"])
            cells = []
            for kind, endpoint in (("banner", "/pes18/banner"), ("logo", "/pes18/logo")):
                meta = c.get(kind)
                if meta:
                    fn = html.escape(str(meta["filename"]))
                    kb = meta["size"] / 1024.0
                    preview = (
                        f"<div><img src='{endpoint}?fname={urllib.parse.quote(str(meta['filename']))}' "
                        f"style='max-width:180px;max-height:64px;border:1px solid #ccc;display:block;margin-bottom:4px'>"
                        f"<small>{fn} ({kb:.1f} KB)</small></div>"
                        f"<form method='POST' action='/admin/delete_banner' style='display:inline;margin-right:6px'>"
                        f"<input type='hidden' name='compe_id' value='{cid}'>"
                        f"<input type='hidden' name='kind' value='{kind}'>"
                        f"<button type='submit'>Reset</button></form>"
                    )
                else:
                    preview = "<div style='color:#666;margin-bottom:4px'>Default PES 2018</div>"
                uploader = (
                    f"<input type='file' accept='image/png' id='f_{cid}_{kind}' style='max-width:170px'> "
                    f"<button type='button' class='primary' onclick=\"uploadAsset({cid},'{kind}')\">Upload PNG</button>"
                )
                cells.append(f"<td>{preview}{uploader}</td>")
            comp_rows += (
                f"<tr><td>#{cid} <b>{html.escape(str(c['compe_name']))}</b><br>"
                f"<small>{html.escape(str(c['compe_mode']))}</small></td>"
                f"{''.join(cells)}</tr>"
            )

        banner = f"<p style='padding:10px;background:#e6f7ec;border:1px solid #2e8b57'>{html.escape(notice)}</p>" if notice else ""
        return f"""<!doctype html>
<html><head><meta charset="utf-8"><title>PES 2018 Revived - Admin Panel</title>
<style>
body {{ font-family: system-ui, sans-serif; max-width: 960px; margin: 24px auto; padding: 0 16px; background:#f7f8fa; color:#1c1e21; }}
table {{ border-collapse: collapse; width: 100%; background:#fff; margin-bottom: 20px; }}
th, td {{ border: 1px solid #d0d7de; padding: 8px 10px; text-align: left; vertical-align: top; }}
th {{ background: #eef2f6; }}
button {{ padding: 6px 12px; cursor: pointer; }}
.actions {{ display: flex; gap: 12px; margin-bottom: 20px; }}
.danger {{ background: #d93025; color: #fff; border: none; border-radius: 4px; }}
.primary {{ background: #1a73e8; color: #fff; border: none; border-radius: 4px; }}
</style></head><body>
<h1>PES 2018 Revived — Admin Panel</h1>
{banner}
<div class="actions">
  <form method="POST" action="/admin/logout"><button class="danger" type="submit">Logout Active Session</button></form>
  <form method="POST" action="/admin/new_account"><button class="primary" type="submit">Logout &amp; Create New Account</button></form>
</div>
<h2>Online Competition Banners &amp; Logos</h2>
<p style="color:#555;margin-top:-8px">Upload custom <b>PNG</b> images (max <b>256 KB</b> — verified PES 2018 <code>UtilDlImg</code> 0x40000 buffer &amp; libpng 1.6.28). Re-enter Online Competitions in-game to see changes immediately.</p>
<table><tr><th>Competition</th><th>Banner (BANNER)</th><th>Logo (LOGO)</th></tr>{comp_rows}</table>
<h2>Active Online Sessions</h2>
<table><tr><th>Peer</th><th>Username</th><th>Account ID</th><th>Player PID</th></tr>{sess_rows}</table>
<h2>Saved Accounts &amp; Players</h2>
<table><tr><th>Account</th><th>Username</th><th>Player Name</th><th>GP</th><th>Avatar</th><th>Action</th></tr>{acc_rows}</table>
<script>
async function uploadAsset(compeId, kind) {{
  const input = document.getElementById('f_' + compeId + '_' + kind);
  if (!input || !input.files || !input.files[0]) {{ alert('Choose a PNG file first.'); return; }}
  const file = input.files[0];
  if (file.size > 262144) {{ alert('PNG must be 256 KB or smaller (PES 2018 limit). Current size: ' + file.size + ' bytes.'); return; }}
  const res = await fetch('/admin/upload_banner?compe_id=' + compeId + '&kind=' + kind, {{
    method: 'POST',
    headers: {{ 'Content-Type': 'image/png' }},
    body: file
  }});
  const data = await res.json();
  if (data.ok) {{
    location.href = '/admin?msg=' + encodeURIComponent('Uploaded ' + kind + ' (' + data.message + ')');
  }} else {{
    alert('Upload failed: ' + (data.message || res.status));
  }}
}}
</script>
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
