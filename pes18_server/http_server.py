"""Asyncio HTTP server for PES 2018 NTL GateInfo, CMD_AUTH_STEAM, and Info endpoints.

Verified endpoints from PES2018.exe:
  - /ntl/api/GateInfo.php                  (VA 0x1424e3448, sub_140F28140)
  - CMD_AUTH_STEAM form-urlencoded POST    (VA 0x1425bd4a0, sub_141B115E0)
  - /XME998-E1/info/                       (VA 0x1422de518)
  - /pes18_trial_pc/trial/get_trial_url_list.php (VA 0x1422de720)
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import urllib.parse
from typing import Any

from .admin_ui import render_admin_page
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
            ("POST", "/admin/cup/create"): self._handle_admin_cup_create,
            ("POST", "/admin/cup/update"): self._handle_admin_cup_update,
            ("POST", "/admin/cup/delete"): self._handle_admin_cup_delete,
            ("POST", "/admin/cup/reset_timer"): self._handle_admin_cup_reset_timer,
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
        sessions = self.tcp_server.list_active_sessions() if self.tcp_server else []
        page = render_admin_page(
            self.db,
            sessions,
            notice=params.get("msg", ""),
            error=params.get("err", ""),
        )
        return 200, "text/html; charset=utf-8", page.encode("utf-8")

    def _parse_cup_form(self, params: dict[str, str]) -> dict[str, Any]:
        is_browser_form = params.get("_form_submit") == "1"
        data: dict[str, Any] = dict(params)
        if is_browser_form:
            for yn_key in (
                "use_club",
                "use_national",
                "is_equalization",
                "is_e_sports",
                "is_coach_mode",
                "is_random_selection",
            ):
                data[yn_key] = params.get(yn_key, "NO")
            data["enabled"] = params.get("enabled", "0")
        return data

    def _handle_admin_cup_create(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        ok, res = self.db.create_competition(self._parse_cup_form(params))
        if ok:
            msg = urllib.parse.quote_plus(f"Created custom cup #{res}")
            return self._redirect(f"/admin?msg={msg}")
        err = urllib.parse.quote_plus(str(res))
        return self._redirect(f"/admin?err={err}")

    def _handle_admin_cup_update(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        try:
            cid = int(params.get("compe_id", "0") or "0")
        except ValueError:
            cid = 0
        ok, msg_text = self.db.update_competition(cid, self._parse_cup_form(params))
        if ok:
            return self._redirect(f"/admin?msg={urllib.parse.quote_plus(msg_text)}")
        return self._redirect(f"/admin?err={urllib.parse.quote_plus(msg_text)}")

    def _handle_admin_cup_delete(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        try:
            cid = int(params.get("compe_id", "0") or "0")
        except ValueError:
            cid = 0
        removed = self.db.delete_competition(cid)
        if removed:
            return self._redirect(f"/admin?msg={urllib.parse.quote_plus(f'Deleted cup #{cid}')}")
        return self._redirect("/admin?err=Competition+not+found")

    def _handle_admin_cup_reset_timer(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        try:
            cid = int(params.get("compe_id", "0") or "0")
        except ValueError:
            cid = 0
        ok = self.db.reset_competition_timer(cid)
        if ok:
            return self._redirect(f"/admin?msg={urllib.parse.quote_plus(f'Reset countdown timer for cup #{cid}')}")
        return self._redirect("/admin?err=Competition+not+found")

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
            log.info("HTTP comp asset fname=%r -> 404 Not Found", fname)
            return 404, "text/plain", b"Banner Not Found"
        log.info("HTTP comp asset fname=%r -> 200 image/png (%d bytes)", fname, len(raw))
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
