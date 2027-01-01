"""HTTP handler mixin for /api/web/v1/* (Bearer-only auth, CORS, HTTPS & rate limits)."""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import urllib.parse
from typing import Any

from ..avatar_image import MAX_GIF_AVATAR_BYTES
from ..cpk_assets import CpkAssetStore, WEB_ASSET_RE, lookup_web_asset
from ..player_name import validate_player_name
from ..steam_id import parse_decimal_steam_id64
from ..webapi.web_api_avatar import (
    handle_web_me_avatar_delete,
    handle_web_me_avatar_upload,
    try_handle_web_avatar_asset,
)
from ..webapi.web_api_community import get_public_feed_spec
from ..webapi.web_api_link import handle_auth_link_confirm, handle_auth_link_preview
from ..webapi.web_api_password import handle_web_auth_login, handle_web_me_password
from ..webapi.web_api_player import VALID_MATCH_CATEGORIES, build_profile_payload, build_stats_payload, rename_web_player
from ..webapi.web_api_public import build_launcher_payload, build_modes_payload, build_status_payload, iso_utc
from ..store.web_auth_store import WEB_LOGIN_CODE_TTL
from ..webapi.web_security import (
    WebRateLimiter, check_web_https, encode_web_http_response,
    is_loopback_ip, match_cors_origin, normalize_ip, resolve_client_ip,
)

log = logging.getLogger("pes18.web_api")

MAX_WEB_API_BODY = 64 * 1024
WEB_API_READ_TIMEOUT = 15.0


def _err(code: str, message: str) -> dict[str, Any]:
    return {"ok": False, "error": {"code": code, "message": message}}


def _parse_json_object(body: bytes) -> dict[str, Any] | None:
    if not body:
        return {}
    try:
        parsed = json.loads(body.decode("utf-8"))
    except Exception:
        return None
    return parsed if isinstance(parsed, dict) else None


def _extract_bearer(headers: dict[str, str]) -> str:
    # Bearer token ONLY — never reads Cookie headers.
    auth = str(headers.get("authorization", "") or "").strip()
    return auth[7:].strip() if auth.lower().startswith("bearer ") else ""


def _parse_limit_param(query: dict[str, str], default: int = 20, max_limit: int = 50) -> int | None:
    if "limit" not in query:
        return default
    try:
        val = int(query["limit"])
    except ValueError:
        return None
    return val if 1 <= val <= max_limit else None


class WebApiHttpMixin:
    """Mixin for Pes18HttpServer serving `/api/web/v1/*`."""

    cfg: Any
    db: Any
    dlc_store: Any
    tcp_server: Any | None

    def _get_web_rate_limiter(self) -> WebRateLimiter:
        rl = getattr(self, "_web_rate_limiter", None)
        if rl is None:
            rl = WebRateLimiter()
            self._web_rate_limiter = rl
        return rl

    def _web_api_routes(self) -> dict[str, dict[str, Any]]:
        return {
            "/api/web/v1/status": {"GET": self._web_status},
            "/api/web/v1/launcher": {"GET": self._web_launcher},
            "/api/web/v1/modes": {"GET": self._web_modes},
            "/api/web/v1/auth/code": {"POST": self._web_auth_code},
            "/api/web/v1/auth/link/preview": {"POST": lambda _q, b, _h, ip, u: handle_auth_link_preview(self, b, ip, u)},
            "/api/web/v1/auth/link/confirm": {"POST": lambda _q, b, _h, ip, u: handle_auth_link_confirm(self, b, ip, u)},
            "/api/web/v1/auth/exchange": {"POST": self._web_auth_exchange},
            "/api/web/v1/auth/login": {"POST": lambda _q, b, _h, ip, _u: handle_web_auth_login(self, b, ip)},
            "/api/web/v1/auth/logout": {"POST": self._web_auth_logout},
            "/api/web/v1/me/profile": {"GET": self._web_me_profile},
            "/api/web/v1/me/stats": {"GET": self._web_me_stats},
            "/api/web/v1/me/name": {"PATCH": self._web_me_name},
            "/api/web/v1/me/password": {"POST": lambda q, b, h, ip, _u: handle_web_me_password(self, q, b, h, ip)},
            "/api/web/v1/me/avatar": {
                "POST": lambda q, b, h, ip, _u: handle_web_me_avatar_upload(self, q, b, h, ip),
                "DELETE": lambda q, _b, h, ip, _u: handle_web_me_avatar_delete(self, q, h, ip),
            },
        }

    async def _send_web_response(self, writer: asyncio.StreamWriter, status: int, payload: dict[str, Any] | None, **kw: Any) -> None:
        writer.write(encode_web_http_response(status, payload, **kw))
        await writer.drain()

    def _check_web_transport(
        self, method: str, path: str, peer_ip: str, headers: dict[str, str], content_len: int
    ) -> tuple[str | None, tuple[int, dict[str, Any] | None, dict[str, str]] | None]:
        cors_origin, has_origin = match_cors_origin(headers, getattr(self.cfg, "web_cors_origins", []))
        if method == "OPTIONS":
            if not cors_origin:
                return None, (403, _err("ORIGIN_NOT_ALLOWED", "Origin is not allowed."), {})
            if not check_web_https(peer_ip, headers, self.cfg):
                return cors_origin, (403, _err("HTTPS_REQUIRED", "HTTPS via a trusted reverse proxy is required."), {})
            return cors_origin, (
                204,
                None,
                {
                    "Access-Control-Allow-Methods": "GET, HEAD, POST, PATCH, DELETE, OPTIONS",
                    "Access-Control-Allow-Headers": "Authorization, Content-Type",
                    "Access-Control-Max-Age": "600",
                },
            )
        if has_origin and not cors_origin:
            return None, (403, _err("ORIGIN_NOT_ALLOWED", "Origin is not allowed."), {})
        if not check_web_https(peer_ip, headers, self.cfg):
            return cors_origin, (403, _err("HTTPS_REQUIRED", "HTTPS via a trusted reverse proxy is required."), {})
        max_body = MAX_GIF_AVATAR_BYTES if (method == "POST" and path == "/api/web/v1/me/avatar") else MAX_WEB_API_BODY
        if content_len < 0 or content_len > max_body:
            msg = "Request body exceeds 2 MiB limit." if max_body > MAX_WEB_API_BODY else "Request body exceeds 64 KiB limit."
            return cors_origin, (413, _err("PAYLOAD_TOO_LARGE", msg), {})
        return cors_origin, None

    async def _try_handle_web_api(
        self, method: str, target: str, peer_ip: str, headers: dict[str, str],
        reader: asyncio.StreamReader, content_len: int, writer: asyncio.StreamWriter,
    ) -> bool:
        parsed = urllib.parse.urlsplit(target)
        path = parsed.path
        if path != "/api/web/v1" and not path.startswith("/api/web/v1/"):
            return False

        cors_origin, early = self._check_web_transport(method, path, peer_ip, headers, content_len)
        if early is not None:
            await self._send_web_response(writer, early[0], early[1], cors_origin=cors_origin, extra=early[2])
            return True

        client_ip, untrusted_fwd, ip_err = resolve_client_ip(
            peer_ip, headers, getattr(self.cfg, "trusted_proxies", [])
        )
        if ip_err and not untrusted_fwd:
            await self._send_web_response(writer, 400, _err("BAD_REQUEST", ip_err), cors_origin=cors_origin)
            return True

        if await try_handle_web_avatar_asset(self, method, path, client_ip, cors_origin, writer):
            return True
        if await self._try_handle_web_asset(method, path, client_ip, cors_origin, writer):
            return True

        spec = get_public_feed_spec(path, self.cfg, self.db, self.dlc_store)
        method_map = (
            {"GET": lambda q, _b, _h, ip, _u, sp=spec: self._web_public_feed(q, ip, sp[2], default=sp[0], max_limit=sp[1])}
            if spec is not None
            else self._web_api_routes().get(path)
        )
        if method_map is None:
            await self._send_web_response(writer, 404, _err("NOT_FOUND", "Endpoint not found."), cors_origin=cors_origin)
            return True
        handler = method_map.get(method)
        if handler is None:
            allow = ", ".join([*method_map.keys(), "OPTIONS"])
            await self._send_web_response(
                writer, 405, _err("METHOD_NOT_ALLOWED", f"Method {method} is not allowed."),
                cors_origin=cors_origin, extra={"Allow": allow},
            )
            return True

        body = (
            await asyncio.wait_for(reader.readexactly(content_len), timeout=WEB_API_READ_TIMEOUT)
            if content_len > 0
            else b""
        )
        query = dict(urllib.parse.parse_qsl(parsed.query, keep_blank_values=True))
        result = handler(query, body, headers, client_ip, untrusted_fwd)
        status, payload, extra = (await result) if inspect.isawaitable(result) else result
        log.info("WEB_API %s %s -> %d (ip=%s)", method, path, status, client_ip)
        await self._send_web_response(writer, status, payload, cors_origin=cors_origin, extra=extra)
        return True

    def _rate_limit(self, bucket: str, key: str) -> tuple[int, dict[str, Any], dict[str, str]] | None:
        ok, retry = self._get_web_rate_limiter().allow(bucket, key)
        if ok:
            return None
        return 429, _err("RATE_LIMITED", "Rate limit exceeded."), {"Retry-After": str(retry)}

    def _require_web_session(
        self, headers: dict[str, str]
    ) -> tuple[dict[str, int] | None, tuple[int, dict[str, Any], dict[str, str]] | None]:
        token = _extract_bearer(headers)
        if not token:
            return None, (401, _err("UNAUTHORIZED", "Missing or invalid Bearer token."), {"WWW-Authenticate": "Bearer"})
        state, sess = self.db.resolve_web_session(token)
        if state == "expired":
            return None, (401, _err("SESSION_EXPIRED", "Web session has expired."), {"WWW-Authenticate": "Bearer"})
        if state != "ok" or sess is None:
            return None, (401, _err("UNAUTHORIZED", "Invalid Bearer token."), {"WWW-Authenticate": "Bearer"})
        return sess, None

    def _has_active_or_recent_tcp_ip(self, account_id: int, client_ip: str) -> bool:
        norm_ip = normalize_ip(client_ip)
        if not norm_ip or self.tcp_server is None:
            return False
        for s in self.tcp_server.list_active_sessions():
            if s.get("account_id") == account_id:
                peer = str(s.get("peer") or "")
                peer_host = peer.rsplit(":", 1)[0] if ":" in peer else peer
                if normalize_ip(peer_host) == norm_ip:
                    return True
        disp = getattr(self.tcp_server, "dispatcher", None)
        if disp is not None and hasattr(disp, "has_recent_login_ip"):
            lease_sec = int(getattr(self.cfg, "web_auth_ip_lease_sec", 900) or 900)
            return bool(disp.has_recent_login_ip(account_id, norm_ip, lease_sec))
        return False

    def _web_status(self, _q: dict[str, str], _b: bytes, _h: dict[str, str], ip: str, _u: bool) -> tuple[int, dict[str, Any], dict[str, str]]:
        return self._rate_limit("public", ip) or (200, build_status_payload(self.cfg, self.db, self.dlc_store, self.tcp_server), {})

    def _web_launcher(self, _q: dict[str, str], _b: bytes, _h: dict[str, str], ip: str, _u: bool) -> tuple[int, dict[str, Any], dict[str, str]]:
        rl = self._rate_limit("public", ip)
        if rl:
            return rl
        payload = build_launcher_payload(self.cfg, self.dlc_store)
        return (200, payload, {}) if payload is not None else (503, _err("LAUNCHER_META_UNAVAILABLE", "Launcher metadata is not available."), {})

    def _web_modes(self, _q: dict[str, str], _b: bytes, _h: dict[str, str], ip: str, _u: bool) -> tuple[int, dict[str, Any], dict[str, str]]:
        return self._rate_limit("public", ip) or (200, build_modes_payload(self.cfg, self.db), {})

    async def _try_handle_web_asset(
        self, method: str, path: str, client_ip: str, cors_origin: str | None, writer: asyncio.StreamWriter
    ) -> bool:
        if not WEB_ASSET_RE.match(path):
            return False
        if method not in ("GET", "HEAD"):
            await self._send_web_response(
                writer, 405, _err("METHOD_NOT_ALLOWED", f"Method {method} is not allowed."),
                cors_origin=cors_origin, extra={"Allow": "GET, HEAD, OPTIONS"},
            )
            return True
        rl = self._rate_limit("assets", client_ip)
        if rl:
            await self._send_web_response(writer, rl[0], rl[1], cors_origin=cors_origin, extra=rl[2])
            return True
        store = getattr(self, "_cpk_assets", None)
        if store is None:
            store = CpkAssetStore(getattr(self.cfg, "pes_game_dir", "") or None)
            self._cpk_assets = store
        _, png = lookup_web_asset(store, path)
        if not png:
            await self._send_web_response(writer, 404, _err("NOT_FOUND", "Asset not found."), cors_origin=cors_origin)
            return True
        log.info("WEB_API %s %s -> 200 (ip=%s)", method, path, client_ip)
        await self._send_web_response(
            writer, 200, None, cors_origin=cors_origin, raw_body=png,
            content_type="image/png", cache_control="public, max-age=86400", head_only=(method == "HEAD"),
        )
        return True

    def _web_public_feed(
        self, query: dict[str, str], ip: str, builder: Any, *, default: int = 50, max_limit: int = 100
    ) -> tuple[int, dict[str, Any], dict[str, str]]:
        rl = self._rate_limit("public", ip)
        if rl:
            return rl
        limit = _parse_limit_param(query, default=default, max_limit=max_limit)
        if limit is None:
            return 400, _err("INVALID_PARAM", f"limit must be an integer between 1 and {max_limit}."), {}
        return 200, builder(limit), {}

    def _web_auth_code(self, _q: dict[str, str], body: bytes, _h: dict[str, str], ip: str, untrusted_fwd: bool) -> tuple[int, dict[str, Any], dict[str, str]]:
        rl_ip = self._rate_limit("auth_code_ip", ip)
        if rl_ip:
            return rl_ip
        policy = str(getattr(self.cfg, "web_auth_code_policy", "localhost_only") or "localhost_only").strip().lower()
        if policy == "disabled" or policy not in ("localhost_only", "active_session_ip"):
            return 503, _err("SERVICE_UNAVAILABLE", "Web login code issuance is unavailable."), {}
        data = _parse_json_object(body)
        if data is None:
            return 400, _err("INVALID_JSON", "Request body must be a valid JSON object."), {}
        steam_id = parse_decimal_steam_id64(str(data.get("steam_id") or ""))
        if not steam_id:
            return 400, _err("INVALID_STEAM_ID", "steam_id must be a valid 17-digit SteamID64."), {}

        denied = (403, _err("CODE_REQUEST_DENIED", "Login code request denied."), {})
        if untrusted_fwd or (policy == "localhost_only" and not is_loopback_ip(ip)):
            return denied
        acc = self.db.get_account_by_launcher_id(steam_id) or self.db.get_account_by_steam_id(steam_id)
        players = self.db.get_players_for_account(acc.id) if acc is not None else []
        if acc is None or not players:
            return denied
        if policy == "active_session_ip" and not self._has_active_or_recent_tcp_ip(acc.id, ip):
            return denied
        rl_sid = self._rate_limit("auth_code_steam", steam_id)
        if rl_sid:
            return rl_sid
        code, expires_at = self.db.create_web_login_code(acc.id, players[0].pid)
        return 200, {"ok": True, "code": code, "expires_in": WEB_LOGIN_CODE_TTL, "expires_at": iso_utc(expires_at)}, {}

    def _web_auth_exchange(self, _q: dict[str, str], body: bytes, _h: dict[str, str], ip: str, _u: bool) -> tuple[int, dict[str, Any], dict[str, str]]:
        rl = self._rate_limit("auth_exchange", ip)
        if rl:
            return rl
        data = _parse_json_object(body)
        if data is None:
            return 400, _err("INVALID_JSON", "Request body must be a valid JSON object."), {}
        raw_code = data.get("code")
        code = raw_code.strip() if isinstance(raw_code, str) else ""
        if not code or len(code) > 128:
            return 400, _err("BAD_REQUEST", "code must be a non-empty string (max 128 chars)."), {}
        result = self.db.exchange_web_login_code(code)
        if result is None:
            return 401, _err("INVALID_CODE", "Login code is invalid or expired."), {}
        return (
            200,
            {
                "ok": True,
                "session": {
                    "token": result["token"],
                    "token_type": "Bearer",
                    "expires_in": result["expires_in"],
                    "expires_at": iso_utc(result["expires_at"]),
                },
                "player": result["player"],
            },
            {},
        )

    def _web_auth_logout(self, _q: dict[str, str], _b: bytes, headers: dict[str, str], ip: str, _u: bool) -> tuple[int, dict[str, Any], dict[str, str]]:
        rl = self._rate_limit("auth_logout", ip)
        if rl:
            return rl
        sess, err = self._require_web_session(headers)
        if err is not None or sess is None:
            return err  # type: ignore[return-value]
        self.db.revoke_web_session(_extract_bearer(headers))
        return 200, {"ok": True}, {}

    def _web_me_profile(self, query: dict[str, str], _b: bytes, headers: dict[str, str], ip: str, _u: bool) -> tuple[int, dict[str, Any], dict[str, str]]:
        sess, err = self._require_web_session(headers)
        if err is not None or sess is None:
            return err  # type: ignore[return-value]
        rl = self._rate_limit("me_read", f"{sess['pid']}:{ip}")
        if rl:
            return rl
        if "pid" in query or "account_id" in query:
            return 400, _err("INVALID_PARAM", "pid and account_id parameters are not accepted."), {}
        payload = build_profile_payload(self.db, self.tcp_server, sess["account_id"], sess["pid"])
        return (200, payload, {}) if payload is not None else (404, _err("PLAYER_NOT_FOUND", "Player record not found."), {})

    def _web_me_stats(self, query: dict[str, str], _b: bytes, headers: dict[str, str], ip: str, _u: bool) -> tuple[int, dict[str, Any], dict[str, str]]:
        sess, err = self._require_web_session(headers)
        if err is not None or sess is None:
            return err  # type: ignore[return-value]
        rl = self._rate_limit("me_read", f"{sess['pid']}:{ip}")
        if rl:
            return rl
        if "pid" in query or "account_id" in query:
            return 400, _err("INVALID_PARAM", "pid and account_id parameters are not accepted."), {}
        limit = _parse_limit_param(query, default=20)
        if limit is None:
            return 400, _err("INVALID_PARAM", "limit must be an integer between 1 and 50."), {}
        category = str(query.get("category") or "ALL").strip().upper()
        if category not in VALID_MATCH_CATEGORIES:
            return 400, _err("INVALID_PARAM", "Unsupported category filter."), {}
        payload = build_stats_payload(self.db, sess["pid"], limit=limit, category=category)
        return (200, payload, {}) if payload is not None else (404, _err("PLAYER_NOT_FOUND", "Player record not found."), {})

    def _web_me_name(self, query: dict[str, str], body: bytes, headers: dict[str, str], _ip: str, _u: bool) -> tuple[int, dict[str, Any], dict[str, str]]:
        sess, err = self._require_web_session(headers)
        if err is not None or sess is None:
            return err  # type: ignore[return-value]
        if "pid" in query or "account_id" in query:
            return 400, _err("INVALID_PARAM", "pid and account_id parameters are not accepted."), {}
        rl = self._rate_limit("me_name", str(sess["pid"]))
        if rl:
            return rl
        data = _parse_json_object(body)
        if data is None:
            return 400, _err("INVALID_JSON", "Request body must be a valid JSON object."), {}
        if "pid" in data or "account_id" in data:
            return 400, _err("INVALID_PARAM", "pid and account_id parameters are not accepted."), {}
        ok_name, clean_or_err = validate_player_name(data.get("name"))
        if not ok_name:
            return 400, _err("INVALID_NAME", clean_or_err), {}
        status, payload = rename_web_player(self.db, sess["account_id"], sess["pid"], clean_or_err)
        return status, payload, {}
