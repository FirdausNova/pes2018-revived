"""Player portal routes and chunked HTTP file streaming for /dlc/<filename>."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from .config import ServerConfig
from .dlc_store import DlcStore
from .info_store import default_eula_text
from .portal_ui import render_portal_page

log = logging.getLogger("pes18.http")

STREAM_CHUNK_BYTES = 1024 * 1024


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
    ) -> bool:
        """Stream GET/HEAD /dlc/<filename> directly from disk in 1 MB chunks."""
        if method not in ("GET", "HEAD") or not path.startswith("/dlc/"):
            return False
        filename = path[len("/dlc/") :]
        fpath = self.dlc_store.resolve_dlc_path(filename)
        if fpath is None:
            log.info("HTTP %s /dlc/%s -> 404 Not Found", method, filename)
            await self._send_response(writer, 404, "text/plain", b"DLC File Not Found")
            return True

        size = fpath.stat().st_size
        ctype = "application/json" if fpath.suffix.lower() == ".json" else "application/octet-stream"
        header = (
            f"HTTP/1.1 200 OK\r\n"
            f"Content-Type: {ctype}\r\n"
            f"Content-Length: {size}\r\n"
            f"Connection: close\r\n"
            f"\r\n"
        ).encode("latin1")
        writer.write(header)
        await writer.drain()
        if method == "GET":
            with open(fpath, "rb") as f:
                while True:
                    chunk = f.read(STREAM_CHUNK_BYTES)
                    if not chunk:
                        break
                    writer.write(chunk)
                    await writer.drain()
        log.info("HTTP %s /dlc/%s -> 200 streamed (%d bytes)", method, filename, size)
        return True
