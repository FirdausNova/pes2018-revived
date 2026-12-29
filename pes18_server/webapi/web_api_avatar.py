"""Web API handlers for /api/web/v1/me/avatar and /api/web/v1/assets/avatar/<filename>."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from ..avatar_image import AvatarValidationError, sanitize_avatar_bytes
from ..store.avatar_store import WEB_AVATAR_ASSET_RE, read_profile_avatar_file
from .web_api_public import iso_utc

log = logging.getLogger("pes18.web_api")

_AVATAR_STATIC_HEADERS: dict[str, str] = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; sandbox",
    "Cross-Origin-Resource-Policy": "cross-origin",
}


def _err(code: str, message: str) -> dict[str, Any]:
    return {"ok": False, "error": {"code": code, "message": message}}


def _avatars_dir(server: Any) -> str:
    return str(getattr(getattr(server, "cfg", None), "avatars_dir", "data/avatars") or "data/avatars")


async def handle_web_me_avatar_upload(
    server: Any,
    query: dict[str, str],
    body: bytes,
    headers: dict[str, str],
    client_ip: str,
) -> tuple[int, dict[str, Any], dict[str, str]]:
    """POST /api/web/v1/me/avatar — upload raw PNG/JPEG (all) or GIF (admin only), strip metadata."""
    sess, err = server._require_web_session(headers)
    if err is not None or sess is None:
        return err  # type: ignore[return-value]
    if "pid" in query or "account_id" in query:
        return 400, _err("INVALID_PARAM", "pid and account_id parameters are not accepted."), {}
    rl = server._rate_limit("me_avatar_upload", f"{sess['account_id']}:{client_ip}")
    if rl:
        return rl
    acc = server.db.get_account_by_id(int(sess["account_id"]))
    if acc is None:
        return 404, _err("PLAYER_NOT_FOUND", "Account not found."), {}

    allow_gif = acc.role == "admin"
    try:
        sanitized = await asyncio.to_thread(sanitize_avatar_bytes, body, allow_gif=allow_gif)
    except AvatarValidationError as exc:
        return exc.status, _err(exc.code, exc.message), {}

    saved = server.db.save_profile_avatar(acc.id, _avatars_dir(server), sanitized)
    return (
        200,
        {
            "ok": True,
            "avatar": {
                "url": saved["url"],
                "mime_type": saved["mime_type"],
                "size_bytes": saved["size_bytes"],
                "width": saved["width"],
                "height": saved["height"],
                "frame_count": saved["frame_count"],
                "updated_at": iso_utc(saved["updated_at"]),
            },
        },
        {},
    )


def handle_web_me_avatar_delete(
    server: Any,
    query: dict[str, str],
    headers: dict[str, str],
    client_ip: str,
) -> tuple[int, dict[str, Any], dict[str, str]]:
    """DELETE /api/web/v1/me/avatar — remove the authenticated player's own profile picture."""
    sess, err = server._require_web_session(headers)
    if err is not None or sess is None:
        return err  # type: ignore[return-value]
    if "pid" in query or "account_id" in query:
        return 400, _err("INVALID_PARAM", "pid and account_id parameters are not accepted."), {}
    rl = server._rate_limit("me_avatar_delete", f"{sess['account_id']}:{client_ip}")
    if rl:
        return rl
    deleted, _ = server.db.delete_profile_avatar(int(sess["account_id"]), _avatars_dir(server))
    return 200, {"ok": True, "deleted": deleted}, {}


async def try_handle_web_avatar_asset(
    server: Any,
    method: str,
    path: str,
    client_ip: str,
    cors_origin: str | None,
    writer: asyncio.StreamWriter,
) -> bool:
    """Serve GET/HEAD /api/web/v1/assets/avatar/<32-hex>.(png|jpg|gif) with fixed Content-Type & nosniff."""
    if not path.startswith("/api/web/v1/assets/avatar/"):
        return False
    if method not in ("GET", "HEAD"):
        await server._send_web_response(
            writer,
            405,
            _err("METHOD_NOT_ALLOWED", f"Method {method} is not allowed."),
            cors_origin=cors_origin,
            extra={"Allow": "GET, HEAD, OPTIONS"},
        )
        return True
    rl = server._rate_limit("assets", client_ip)
    if rl:
        await server._send_web_response(writer, rl[0], rl[1], cors_origin=cors_origin, extra=rl[2])
        return True
    m = WEB_AVATAR_ASSET_RE.match(path)
    if not m:
        await server._send_web_response(
            writer, 404, _err("NOT_FOUND", "Avatar asset not found."), cors_origin=cors_origin
        )
        return True
    loaded = await asyncio.to_thread(read_profile_avatar_file, _avatars_dir(server), m.group(1))
    if loaded is None:
        await server._send_web_response(
            writer, 404, _err("NOT_FOUND", "Avatar asset not found."), cors_origin=cors_origin
        )
        return True
    mime, raw = loaded
    log.info("WEB_API %s %s -> 200 (ip=%s)", method, path, client_ip)
    await server._send_web_response(
        writer,
        200,
        None,
        cors_origin=cors_origin,
        raw_body=raw,
        content_type=mime,
        cache_control="public, max-age=86400, immutable",
        extra=_AVATAR_STATIC_HEADERS,
        head_only=(method == "HEAD"),
    )
    return True
