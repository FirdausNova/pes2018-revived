"""HTTP handler mixin for /api/web/v1/* (Bearer-only auth, CORS, HTTPS & rate limits)."""

from __future__ import annotations

import asyncio
import json
import logging
import urllib.parse
from typing import Any

from . import web_api_feeds as feeds
from .player_name import validate_player_name
from .steam_id import parse_decimal_steam_id64
from .web_api_player import (
    VALID_MATCH_CATEGORIES,
    build_profile_payload,
    build_stats_payload,
    rename_web_player,
)
from .web_api_public import (
    build_changelog_payload,
    build_launcher_payload,
    build_modes_payload,
    build_status_payload,
    iso_utc,
)
from .web_auth_store import WEB_LOGIN_CODE_TTL
from .web_security import (
    WebRateLimiter,
    check_web_https,
    is_loopback_ip,
    match_cors_origin,
    normalize_ip,
    resolve_client_ip,
)

log = logging.getLogger("pes18.web_api")

MAX_WEB_API_BODY = 64 * 1024
WEB_API_READ_TIMEOUT = 15.0
_HTTP_REASONS = {
    200: "OK", 204: "No Content", 400: "Bad Request", 401: "Unauthorized",
    403: "Forbidden", 404: "Not Found", 405: "Method Not Allowed",
    409: "Conflict", 413: "Payload Too Large", 429: "Too Many Requests",
    500: "Internal Server Error", 503: "Service Unavailable",
}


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
            "/api/web/v1/changelog": {"GET": self._web_changelog},
            "/api/web/v1/rankings": {"GET": self._web_rankings},
            "/api/web/v1/results": {"GET": self._web_results},
            "/api/web/v1/lobbies": {"GET": self._web_lobbies},
            "/api/web/v1/auth/code": {"POST": self._web_auth_code},
            "/api/web/v1/auth/exchange": {"POST": self._web_auth_exchange},
            "/api/web/v1/auth/logout": {"POST": self._web_auth_logout},
            "/api/web/v1/me/profile": {"GET": self._web_me_profile},
            "/api/web/v1/me/stats": {"GET": self._web_me_stats},
            "/api/web/v1/me/name": {"PATCH": self._web_me_name},
        }

    async def _send_web_response(
        self,
        writer: asyncio.StreamWriter,
        status: int,
        payload: dict[str, Any] | None,
        *,
        cors_origin: str | None = None,
        extra: dict[str, str] | None = None,
    ) -> None:
        body = b"" if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        hdrs: list[tuple[str, str]] = [("Cache-Control", "no-store")]
        if payload is not None:
            hdrs.append(("Content-Type", "application/json; charset=utf-8"))
        if cors_origin:
            hdrs.extend([("Access-Control-Allow-Origin", cors_origin), ("Vary", "Origin")])
        hdrs.extend((k, v) for k, v in (extra or {}).items())
        hdrs.extend([("Content-Length", str(len(body))), ("Connection", "close")])
        reason = _HTTP_REASONS.get(status, "OK")
        head = f"HTTP/1.1 {status} {reason}\r\n" + "".join(f"{k}: {v}\r\n" for k, v in hdrs) + "\r\n"
        writer.write(head.encode("latin1") + body)
        await writer.drain()

    def _check_web_transport(
        self, method: str, peer_ip: str, headers: dict[str, str], content_len: int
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
                    "Access-Control-Allow-Methods": "GET, POST, PATCH, OPTIONS",
                    "Access-Control-Allow-Headers": "Authorization, Content-Type",
                    "Access-Control-Max-Age": "600",
                },
            )
        if has_origin and not cors_origin:
            return None, (403, _err("ORIGIN_NOT_ALLOWED", "Origin is not allowed."), {})
        if not check_web_https(peer_ip, headers, self.cfg):
            return cors_origin, (403, _err("HTTPS_REQUIRED", "HTTPS via a trusted reverse proxy is required."), {})
        if content_len < 0 or content_len > MAX_WEB_API_BODY:
            return cors_origin, (413, _err("PAYLOAD_TOO_LARGE", "Request body exceeds 64 KiB limit."), {})
        return cors_origin, None

    async def _try_handle_web_api(
        self,
        method: str,
        target: str,
        peer_ip: str,
        headers: dict[str, str],
        reader: asyncio.StreamReader,
        content_len: int,
        writer: asyncio.StreamWriter,
    ) -> bool:
        parsed = urllib.parse.urlsplit(target)
        path = parsed.path
        if path != "/api/web/v1" and not path.startswith("/api/web/v1/"):
            return False

        cors_origin, early = self._check_web_transport(method, peer_ip, headers, content_len)
        if early is not None:
            await self._send_web_response(writer, early[0], early[1], cors_origin=cors_origin, extra=early[2])
            return True

        client_ip, untrusted_fwd, ip_err = resolve_client_ip(
            peer_ip, headers, getattr(self.cfg, "trusted_proxies", [])
        )
        if ip_err and not untrusted_fwd:
            await self._send_web_response(writer, 400, _err("BAD_REQUEST", ip_err), cors_origin=cors_origin)
            return True

        method_map = self._web_api_routes().get(path)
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
        status, payload, extra = handler(query, body, headers, client_ip, untrusted_fwd)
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

    def _web_public_feed(
        self, query: dict[str, str], ip: str, builder: Any, *, default: int = feeds.DEFAULT_FEED_LIMIT, max_limit: int = feeds.MAX_FEED_LIMIT
    ) -> tuple[int, dict[str, Any], dict[str, str]]:
        rl = self._rate_limit("public", ip)
        if rl:
            return rl
        limit = _parse_limit_param(query, default=default, max_limit=max_limit)
        if limit is None:
            return 400, _err("INVALID_PARAM", f"limit must be an integer between 1 and {max_limit}."), {}
        return 200, builder(limit), {}

    def _web_changelog(self, query: dict[str, str], _b: bytes, _h: dict[str, str], ip: str, _u: bool) -> tuple[int, dict[str, Any], dict[str, str]]:
        return self._web_public_feed(query, ip, lambda n: build_changelog_payload(self.cfg, self.db, self.dlc_store, limit=n), default=20, max_limit=50)

    def _web_rankings(self, query: dict[str, str], _b: bytes, _h: dict[str, str], ip: str, _u: bool) -> tuple[int, dict[str, Any], dict[str, str]]:
        return self._web_public_feed(query, ip, lambda n: feeds.build_rankings_payload(self.db, limit=n))

    def _web_results(self, query: dict[str, str], _b: bytes, _h: dict[str, str], ip: str, _u: bool) -> tuple[int, dict[str, Any], dict[str, str]]:
        return self._web_public_feed(query, ip, lambda n: feeds.build_results_payload(self.db, limit=n))

    def _web_lobbies(self, query: dict[str, str], _b: bytes, _h: dict[str, str], ip: str, _u: bool) -> tuple[int, dict[str, Any], dict[str, str]]:
        return self._web_public_feed(query, ip, lambda n: feeds.build_lobbies_payload(self.cfg, self.db, limit=n))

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
        acc = self.db.get_account_by_steam_id(steam_id)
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
