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

from .. import dmm
from ..config import RESULT_OK, ServerConfig
from ..database import Database
from ..store.dlc_store import DlcStore, MAX_LIVEUPDATE_BYTES
from .http_admin import AdminHttpHandlersMixin
from .http_admin_myclub import AdminMyClubHttpMixin
from .http_api import ApiHttpHandlersMixin
from .http_liveform import LiveFormHttpMixin
from .http_patches import PatchAdminHttpMixin
from .http_portal import PortalHttpHandlersMixin
from .http_security import SecurityHttpMixin, SlidingWindowRateLimiter, redact_body_for_log, redact_params
from .http_store import StoreHttpHandlersMixin
from .http_web_api import WebApiHttpMixin
from ..store.liveform_store import LiveFormStore
from ..myclub_store.compev_banners import get_compev_default_asset
from ..store.patch_catalog_store import PatchCatalogStore
from ..weekly_scheduler import WeeklyLiveUpdateScheduler

log = logging.getLogger("pes18.http")

MAX_HTTP_HEADER = 16 * 1024
MAX_HTTP_BODY = 256 * 1024
HTTP_READ_TIMEOUT = 15.0


class Pes18HttpServer(
    AdminHttpHandlersMixin,
    AdminMyClubHttpMixin,
    ApiHttpHandlersMixin,
    LiveFormHttpMixin,
    PatchAdminHttpMixin,
    PortalHttpHandlersMixin,
    SecurityHttpMixin,
    StoreHttpHandlersMixin,
    WebApiHttpMixin,
):
    def __init__(self, cfg: ServerConfig, db: Database, tcp_server: Any | None = None, dlc_store: DlcStore | None = None) -> None:
        self.cfg = cfg
        self.db = db
        self.tcp_server = tcp_server
        self.dlc_store = dlc_store or DlcStore(cfg.dlc_dir)
        self.liveform_store = LiveFormStore(self.dlc_store.dlc_dir)
        self.weekly_scheduler = WeeklyLiveUpdateScheduler(self.liveform_store, self.dlc_store)
        self.patch_catalog = PatchCatalogStore(self.dlc_store.dlc_dir)
        self._rate_limiter = SlidingWindowRateLimiter(getattr(cfg, "http_rate_limit_rpm", 0))
        self._server: asyncio.AbstractServer | None = None
        self._msgid_routes = {
            "CMD_AUTH_STEAM": self._handle_auth_steam,
            "CMD_GET_AVATAR_HTTP": self._handle_avatar,
            "CMD_GET_DLC_FILELIST": self._handle_flow,
            "CMD_GET_DIVISION_RANKING": self._handle_ranking,
            "CMD_GET_DIVISION_RANKING_BYID_CLIENT": self._handle_ranking,
            "CMD_GET_RANKING": self._handle_ranking,
            "CMD_GET_RANKING_BYID_CLIENT": self._handle_ranking,
            "CMD_GET_MYCLUB_RANKING": self._handle_myclub_ranking,
            "CMD_GET_MYCLUB_RANKING_BYID": self._handle_myclub_ranking,
            "CMD_GET_MYCLUB_RANKING_BYID_CLIENT": self._handle_myclub_ranking,
            "CMD_GET_CLAN_RANKING": self._handle_clan_ranking,
            "CMD_GET_CLAN_RANKING_BYID": self._handle_clan_ranking,
            **self._store_msgid_routes(),
        }
        self._exact_routes = {
            ("GET", "/"): self._handle_portal_page,
            ("GET", "/downloads"): self._handle_portal_page,
            ("GET", "/health"): self._handle_health,
            **dmm.IMAGE_ROUTES,
            **self._admin_exact_routes(),
            **self._admin_myclub_routes(),
            **self._api_exact_routes(),
            **self._liveform_exact_routes(),
            **self._security_exact_routes(),
        }
        self._suffix_routes = (
            ("/ntl/api/gateinfo.php", self._handle_gateinfo),
            ("/auth_steam", self._handle_auth_steam),
            ("/avatar", self._handle_avatar),
            ("/banner", self._handle_comp_asset),
            ("/logo", self._handle_comp_asset),
            ("/adfile", self._handle_comp_asset),
            ("/eula", self._handle_eula),
            ("/flow", self._handle_flow),
            ("/division_rank_byid", self._handle_ranking),
            ("/division_rank", self._handle_ranking),
            ("/myclub_rank_byid", self._handle_myclub_ranking),
            ("/myclub_rank", self._handle_myclub_ranking),
            ("/clan_rank_byid", self._handle_clan_ranking),
            ("/clan_rank", self._handle_clan_ranking),
            ("/rank_byid", self._handle_ranking),
            ("/rank", self._handle_ranking),
            ("get_trial_url_list.php", self._handle_trial_url_list),
            *self._store_suffix_routes(),
        )

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._handle_client, host=self.cfg.bind_host, port=self.cfg.http_port)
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
            peer = writer.get_extra_info("peername")
            peer_ip = str(peer[0]) if peer else ""
            if await self._try_handle_web_api(method, target, peer_ip, headers, reader, content_len, writer):
                return
            max_body = MAX_LIVEUPDATE_BYTES if target.startswith("/admin/dlc/upload") else MAX_HTTP_BODY
            if content_len < 0 or content_len > max_body:
                await self._send_response(writer, 413, "text/plain", b"Payload too large")
                return
            parsed_path = urllib.parse.urlsplit(target).path
            blocked = self._check_http_security(peer_ip, parsed_path, headers, method=method)
            if blocked is not None:
                await self._send_response(writer, *blocked)
                return
            if await self._try_stream_dlc(writer, method, parsed_path, headers):
                return
            if await self._try_handle_patch_admin(method, target, reader, content_len, writer):
                return
            if await self._try_handle_liveform_auto(method, target, reader, content_len, writer):
                return
            body = await asyncio.wait_for(reader.readexactly(content_len), timeout=HTTP_READ_TIMEOUT) if content_len > 0 else b""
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
            log.info("HTTP POST /admin/upload_banner params=%s bytes=%d", redact_params(params), len(body))
            return self._handle_admin_upload_banner(params, body)
        if method == "POST" and path == "/admin/dlc/upload":
            log.info("HTTP POST /admin/dlc/upload params=%s bytes=%d", redact_params(params), len(body))
            return self._handle_admin_dlc_upload(params, body)
        if method in ("GET", "HEAD") and path.startswith("/dlc/"):
            data = self.dlc_store.read_dlc_file(path[len("/dlc/") :])
            return (200, "application/octet-stream", b"" if method == "HEAD" else data) if data is not None else (404, "text/plain", b"DLC File Not Found")

        self._parse_request_body(body, params)

        log.info("HTTP %s %s params=%s body=%s", method, path, list(params.keys()), redact_body_for_log(path, body, params))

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
        # sub_141B115E0 req form-urlencoded; sub_1418D08F0 HTTP resp is JSON.
        # Do NOT create orphan steam_<id> rows (existing rows remain untouched).
        rqid = int(params.get("rqid", "0") or "0")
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
        # Verified in sub_141A1B1C0 + sub_141D21BB0: HTTP POST /flow -> JSON
        rqid = int(params.get("rqid", "0") or "0")
        file_type = params.get("file_type", "LIVEDATA")
        base_url = f"http://{self.cfg.public_host}:{self.cfg.http_port}"
        resp = self.dlc_store.build_filelist_response(rqid, base_url, file_type=file_type)
        log.info(
            "HTTP /flow CMD_GET_DLC_FILELIST type=%s count=%d",
            file_type,
            resp["dlcfile_list_count"],
        )
        return 200, "application/json", json.dumps(resp).encode("utf-8")

    @staticmethod
    def _format_ranking_entry(rank_no: int, p: Any, is_division: bool) -> dict[str, Any]:
        div_num = min(12, max(1, int(p.division)))
        return {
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

        total_rank_num, ranked_rows = self.db.get_ranked_players(
            division=params.get("division", "") if is_division else "",
            sort=params.get("sort", ""),
            order=params.get("order", "DESC"),
            start_index=int(params.get("start_index", "0") or "0"),
            limit=100,
            pid_filter=pid_filter,
            is_division_ranking=is_division,
        )
        rank_list = [self._format_ranking_entry(rank_no, p, is_division) for rank_no, p in ranked_rows]
        resp = {
            "msgid": msgid,
            "rqid": rqid,
            "result": RESULT_OK,
            "date": int(time.time()),
            "total_rank_num": total_rank_num,
            "rank_list": rank_list,
        }
        return 200, "application/json", json.dumps(resp).encode("utf-8")

    def _handle_comp_asset(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        # UtilDlImg (sub_140F3D4C0): GET <BANNER|LOGO|ADFILE>?fname=<name> -> PNG (<= 256 KiB)
        fname = params.get("fname", "")
        raw = self.db.get_competition_asset_by_filename(fname)
        if raw is None:
            raw = self.db.get_pesleague_default_banner(fname)
        if raw is None:
            raw = get_compev_default_asset(fname)
        if raw is None:
            log.info("HTTP comp asset fname=%r -> 404 Not Found", fname)
            return 404, "text/plain", b"Banner Not Found"
        log.info("HTTP comp asset fname=%r -> 200 image/png (%d bytes)", fname, len(raw))
        return 200, "image/png", raw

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

    async def _send_response(self, writer: asyncio.StreamWriter, status: int, content_type: str, body: bytes) -> None:
        reason = {200: "OK", 303: "See Other", 400: "Bad Request", 401: "Unauthorized", 403: "Forbidden", 404: "Not Found", 413: "Payload Too Large", 429: "Too Many Requests", 431: "Request Header Fields Too Large", 500: "Internal Server Error"}.get(status, "OK")
        header = (f"HTTP/1.1 {status} {reason}\r\nContent-Type: {content_type}\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n").encode("latin1")
        writer.write(header + body)
        await writer.drain()
