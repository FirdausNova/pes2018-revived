"""Async admin HTTP handlers for the launcher patch catalog manager (/admin/patches/* & /api/patches)."""

from __future__ import annotations

import asyncio
import json
import logging
import urllib.parse
from typing import Any

log = logging.getLogger("pes18.http.patches")

_PATCH_POST_PATHS = frozenset({
    "/admin/patches/save",
    "/admin/patches/toggle",
    "/admin/patches/delete",
    "/admin/patches/rehash",
})


class PatchAdminHttpMixin:
    """Non-blocking admin routes for managing `dlc/patch_manifest.json`.

    Hashing large CPK files runs inside `asyncio.to_thread` behind an `asyncio.Lock`
    so the server event loop remains responsive. All routes sit behind `_check_http_security`
    (admin auth, localhost restriction, same-origin POST Origin check) and never emit CORS.
    """

    dlc_store: Any
    patch_catalog: Any

    def _get_patch_write_lock(self) -> asyncio.Lock:
        lock = getattr(self, "_patch_write_lock", None)
        if lock is None:
            lock = asyncio.Lock()
            self._patch_write_lock = lock
        return lock

    def _active_liveupdate_filename(self) -> str:
        meta = self.dlc_store.get_liveupdate_meta() if hasattr(self, "dlc_store") else None
        return str(meta["filename"]) if meta and meta.get("filename") else ""

    async def _try_handle_patch_admin(
        self,
        method: str,
        target: str,
        reader: asyncio.StreamReader,
        content_len: int,
        writer: asyncio.StreamWriter,
    ) -> bool:
        parsed = urllib.parse.urlsplit(target)
        path = parsed.path
        if method == "GET" and path == "/api/patches":
            live_name = self._active_liveupdate_filename()
            summary = await asyncio.to_thread(self.patch_catalog.list_summary, liveupdate_filename=live_name)
            raw = json.dumps({"ok": True, **summary}, ensure_ascii=False).encode("utf-8")
            await self._send_response(writer, 200, "application/json; charset=utf-8\r\nCache-Control: no-store", raw)  # type: ignore[attr-defined]
            return True

        if method != "POST" or path not in _PATCH_POST_PATHS:
            return False

        body = (
            await asyncio.wait_for(reader.readexactly(content_len), timeout=15.0)
            if content_len > 0
            else b""
        )
        params: dict[str, Any] = dict(urllib.parse.parse_qsl(parsed.query, keep_blank_values=True))
        self._parse_request_body(body, params)  # type: ignore[attr-defined]

        if params.get("_form_submit") == "1":
            params["required"] = params.get("required", "0")
            params["enabled"] = params.get("enabled", "0")

        live_name = self._active_liveupdate_filename()
        async with self._get_patch_write_lock():
            if path == "/admin/patches/save":
                ok, info = await asyncio.to_thread(self.patch_catalog.save_entry, params, liveupdate_filename=live_name)
            elif path == "/admin/patches/toggle":
                en = str(params.get("enabled", "1")).strip().lower() in ("1", "true", "yes", "on")
                ok, info = await asyncio.to_thread(
                    self.patch_catalog.toggle_entry, str(params.get("name") or ""), en, liveupdate_filename=live_name
                )
            elif path == "/admin/patches/delete":
                ok, info = await asyncio.to_thread(self.patch_catalog.delete_entry, str(params.get("name") or ""))
            else:
                ok, info = await asyncio.to_thread(
                    self.patch_catalog.rehash_entry, str(params.get("name") or ""), liveupdate_filename=live_name
                )

        log.info("ADMIN_PATCH %s ok=%s msg=%s", path, ok, info)
        key = "msg" if ok else "err"
        status, ctype, resp_body = self._redirect(f"/admin?{key}={urllib.parse.quote_plus(info)}")  # type: ignore[attr-defined]
        await self._send_response(writer, status, ctype, resp_body)  # type: ignore[attr-defined]
        return True
