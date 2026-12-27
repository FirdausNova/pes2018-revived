"""Player portal routes and chunked HTTP file streaming for /dlc/<filename>."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

from ..config import RESULT_OK, ServerConfig
from ..store.dlc_store import DlcStore
from ..store.info_store import default_eula_text
from ..portal_ui import render_portal_page

log = logging.getLogger("pes18.http")

STREAM_CHUNK_BYTES = 1024 * 1024


def _parse_byte_range(range_header: str, total_size: int) -> tuple[int, int] | None:
    """Parse a single RFC 9110 `Range: bytes=...` header, or return None for 416."""
    raw = str(range_header or "").strip()
    if total_size <= 0 or not raw.lower().startswith("bytes="):
        return None
    spec = raw[6:].strip()
    if not spec or "," in spec or "-" not in spec:
        return None
    start_s, end_s = spec.split("-", 1)
    start_s, end_s = start_s.strip(), end_s.strip()
    if not start_s and not end_s:
        return None
    if not start_s:
        if not end_s.isdigit():
            return None
        suffix = int(end_s)
        if suffix <= 0:
            return None
        return max(0, total_size - suffix), total_size - 1
    if not start_s.isdigit():
        return None
    start = int(start_s)
    if start >= total_size:
        return None
    if not end_s:
        return start, total_size - 1
    if not end_s.isdigit():
        return None
    end = int(end_s)
    if end < start:
        return None
    return start, min(end, total_size - 1)


class PortalHttpHandlersMixin:
    """Public player portal and chunked DLC download mixin for Pes18HttpServer.

    Expects on `self`:
      - `self.cfg`: ServerConfig
      - `self.dlc_store`: DlcStore
      - `self.tcp_server`: Pes18TcpServer | None
    """

    cfg: ServerConfig
    dlc_store: DlcStore
    tcp_server: Any | None

    def _handle_portal_page(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        sessions = self.tcp_server.list_active_sessions() if self.tcp_server else []
        dlc_meta = self.dlc_store.get_liveupdate_meta()
        manifest = self.dlc_store.get_patch_manifest()
        page = render_portal_page(self.cfg, len(sessions), dlc_meta, manifest)
        return 200, "text/html; charset=utf-8", page.encode("utf-8")

    def _handle_eula(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        # Verified in PES2018.exe ProcessOnlineInformationGetEura (0x1411315E0 -> sub_140DBA350):
        # HTTP GET to EULA_PES / EULA_MYCLUB / EULA_PES_LEAGUE / EULA_KONAMIID returns plain UTF-8 text (<= 128 KB).
        kind = str(params.get("type", "pes") or "pes").lower()
        db = getattr(self, "db", None)
        custom = db.get_eula_document(kind) if db is not None else None
        body = custom if custom is not None else default_eula_text(kind, self.cfg.public_host)
        return 200, "text/plain; charset=utf-8", body.encode("utf-8")

    async def _try_stream_dlc(
        self,
        writer: asyncio.StreamWriter,
        method: str,
        path: str,
        headers: dict[str, str] | None = None,
    ) -> bool:
        """Stream GET/HEAD /dlc/<filename> from disk in chunks with RFC 9110 Range support."""
        if method not in ("GET", "HEAD") or not path.startswith("/dlc/"):
            return False
        filename = path[len("/dlc/") :]
        fpath = self.dlc_store.resolve_dlc_path(filename)
        if fpath is None:
            log.info("HTTP %s /dlc/%s -> 404 Not Found", method, filename)
            await self._send_response(writer, 404, "text/plain", b"DLC File Not Found")
            return True

        size = fpath.stat().st_size
        is_json = fpath.suffix.lower() == ".json"
        ctype = "application/json" if is_json else "application/octet-stream"
        range_hdr = str((headers or {}).get("range", "") or "").strip()
        start, end, status_line = 0, size - 1, "200 OK"
        extra_hdrs: list[str] = ["Accept-Ranges: bytes"]
        if is_json:
            extra_hdrs.append("Cache-Control: no-store")
        if range_hdr:
            parsed = _parse_byte_range(range_hdr, size)
            if parsed is None:
                resp = (
                    f"HTTP/1.1 416 Range Not Satisfiable\r\n"
                    f"Accept-Ranges: bytes\r\n"
                    f"Content-Range: bytes */{size}\r\n"
                    f"Content-Length: 0\r\n"
                    f"Connection: close\r\n\r\n"
                ).encode("latin1")
                writer.write(resp)
                await writer.drain()
                log.info("HTTP %s /dlc/%s Range=%r -> 416", method, filename, range_hdr)
                return True
            start, end = parsed
            status_line = "206 Partial Content"
            extra_hdrs.append(f"Content-Range: bytes {start}-{end}/{size}")

        content_len = (end - start + 1) if size > 0 else 0
        hdr_block = "".join(f"{h}\r\n" for h in extra_hdrs)
        header = (
            f"HTTP/1.1 {status_line}\r\n"
            f"Content-Type: {ctype}\r\n"
            f"{hdr_block}"
            f"Content-Length: {content_len}\r\n"
            f"Connection: close\r\n"
            f"\r\n"
        ).encode("latin1")
        writer.write(header)
        await writer.drain()
        if method == "GET" and content_len > 0:
            remaining = content_len
            with open(fpath, "rb") as f:
                if start > 0:
                    f.seek(start)
                while remaining > 0:
                    chunk = f.read(min(STREAM_CHUNK_BYTES, remaining))
                    if not chunk:
                        break
                    writer.write(chunk)
                    await writer.drain()
                    remaining -= len(chunk)
        log.info("HTTP %s /dlc/%s -> %s (%d bytes)", method, filename, status_line[:3], content_len)
        return True

    def _handle_myclub_ranking(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        # Verified in PES2018.exe 0x1425A1480..0x1425A2068 (MYCLUB_RANKING / MYCLUB_RANKING_BYID)
        rqid = int(params.get("rqid", "0") or "0")
        urltype = str(params.get("urltype", "") or "").upper()
        msgid = str(params.get("msgid", "") or "") or (
            "CMD_GET_MYCLUB_RANKING_BYID_CLIENT" if "BYID" in urltype else "CMD_GET_MYCLUB_RANKING"
        )
        is_byid = "BYID" in msgid.upper() or "BYID" in urltype
        is_coach = str(params.get("is_coach", "NO") or "NO").strip().upper() in ("YES", "1", "TRUE")
        start_index = max(0, int(params.get("start_index", "0") or "0"))
        sort = str(params.get("sort", "RATING") or "RATING")
        order = str(params.get("order", "DESC") or "DESC")
        target_pid = int(params.get("np_account_id", "0") or params.get("pid", "0") or "0") if is_byid else None
        db = getattr(self, "db", None)
        total, rows = (
            db.get_myclub_ranking(
                is_coach=is_coach, start_index=start_index, limit=20, sort=sort, order=order, target_pid=target_pid
            )
            if db is not None
            else (0, [])
        )
        rank_list = [
            {
                "user": {
                    "pid": int(r["pid"]),
                    "name": str(r["name"]),
                    "xuid": 0,
                    "xuid_one": "",
                    "psn_user_id": {"account_id": int(r["pid"]), "online_id": "", "is_valid_cache": "YES"},
                    "npid": {"handler": {"data": "", "term": 0, "dummy": []}, "opt": [], "reserved": []},
                    "division": f"D{min(12, max(1, int(r['division'])))}",
                    "favoriteTeam": str(r["favorite_team"] or ""),
                    "favoritePlayer": str(r["favorite_player"] or ""),
                    "intro": str(r["intro"]),
                    "manner": str(r["manner"] or "AAA"),
                    "match_record": {
                        "win_count": int(r["win_num"]),
                        "draw_count": int(r["draw_num"]),
                        "lose_count": int(r["lose_num"]),
                        "win_s_max": int(r["cont_win_max"]),
                        "rating": int(r["rating"]),
                    },
                },
                "rank": int(r["rank"]),
                "team_id": int(r["base_team_id"]),
                "team_name": str(r["team_name"]),
            }
            for r in rows
        ]
        resp = {
            "msgid": msgid,
            "rqid": rqid,
            "result": RESULT_OK,
            "date": int(time.time()),
            "total_rank_num": total,
            "rank_list": rank_list,
        }
        return 200, "application/json", json.dumps(resp).encode("utf-8")

    def _handle_clan_ranking(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        # Verified JSON schema in PES2018.exe 0x1425AC358..0x1425ACE88 (CLAN_RANKING / CLAN_RANKING_BYID)
        rqid = int(params.get("rqid", "0") or "0")
        urltype = str(params.get("urltype", "") or "").upper()
        msgid = str(params.get("msgid", "") or "") or (
            "CMD_GET_CLAN_RANKING_BYID" if "BYID" in urltype else "CMD_GET_CLAN_RANKING"
        )
        is_byid = "BYID" in msgid.upper() or "BYID" in urltype
        is_myclub = str(params.get("is_myclub", "NO") or "NO").strip().upper() in ("YES", "1", "TRUE")
        division = str(params.get("division", "") or "")
        start_index = max(0, int(params.get("start_index", "0") or "0"))
        owner_filter = int(params.get("np_account_id", "0") or params.get("pid", "0") or "0") if is_byid else None
        db = getattr(self, "db", None)
        total, rows = (
            db.get_clan_ranking(
                is_myclub=is_myclub,
                division=division,
                start_index=start_index,
                limit=50,
                owner_pid_filter=owner_filter,
            )
            if db is not None
            else (0, [])
        )
        now = int(time.time())
        entries: list[dict[str, Any]] = []
        for rank_no, clan, st in rows:
            opid = int(clan["owner_pid"])
            p = db.get_player_by_pid(opid) if db is not None else None
            prof = db.get_or_create_coop_profile(opid) if db is not None else {}
            entries.append(
                {
                    "rank": int(rank_no),
                    "rating": int(st["current_rating"]),
                    "division_change_type": "NONE",
                    "basic_settings": {
                        "clan_name": str(clan["clan_name"]),
                        "owner_info": {
                            "user_id": {
                                "pid": opid,
                                "xuid_one": "",
                                "pname": p.name if p else f"Player{opid}",
                                "psn_user_id": {"account_id": opid, "online_id": "", "is_valid_cache": "YES"},
                            },
                            "coop_level": int(prof.get("coop_level") or 1),
                            "is_coop_beginner": str(prof.get("is_coop_beginner") or "NO"),
                            "is_follow": "NO",
                            "last_login": now,
                            "current_online_mode": "COOP",
                            "is_join_online_mode": "YES",
                        },
                        "enable_request": str(clan.get("enable_request") or "YES"),
                        "clan_comment": str(clan.get("clan_comment") or ""),
                        "is_banned": "NO",
                    },
                    "match_stats": {
                        "match_count": int(st["season_match"]),
                        "win_count": int(st["season_win"]),
                        "draw_count": int(st["season_draw"]),
                        "lose_count": int(st["season_lose"]),
                        "win_s": int(st["season_win_s"]),
                        "win_s_max": int(st["season_win_s_max"]),
                        "goal": int(st["season_goal"]),
                        "lost_goal": int(st["season_lost_goal"]),
                    },
                }
            )
        resp = {
            "msgid": msgid,
            "rqid": rqid,
            "result": RESULT_OK,
            "date": now,
            "clan_ranking": entries,
            "clan_ranking_num": len(entries),
            "clan_ranking_all_list_num": total,
        }
        return 200, "application/json", json.dumps(resp).encode("utf-8")
