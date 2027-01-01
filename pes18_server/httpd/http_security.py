"""HTTP security helpers: optional Admin/API auth, PNG upload validation & per-IP rate limiting."""

from __future__ import annotations

import contextvars
import hashlib
import hmac
import json
import re
import struct
import time
import urllib.parse
from collections import deque
from typing import Any

from ..admin.admin_login_ui import render_admin_login_page
from ..password_auth import dummy_verify_password, verify_password
from ..webapi.web_security import WebRateLimiter, is_trusted_proxy, resolve_client_ip

_ADMIN_REQ_HTTPS: contextvars.ContextVar[bool] = contextvars.ContextVar("pes18_admin_req_https", default=False)
_ADMIN_LOGIN_BUCKETS: dict[str, tuple[int, float]] = {"admin_login": (10, 900.0)}

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_LOOPBACK_IPS = frozenset({"127.0.0.1", "::1", "::ffff:127.0.0.1", "localhost"})
_REDACTED = "[REDACTED]"
_SENSITIVE_KEY_EXACT = frozenset({"pass", "pwd", "auth"})
_SENSITIVE_KEY_SUBSTRINGS = (
    "password",
    "passwd",
    "token",
    "secret",
    "api_key",
    "apikey",
    "authorization",
    "cookie",
    "ticket",
)
_RAW_SENSITIVE_RE = re.compile(
    r"(password|passwd|token|secret|api_?key|authorization|cookie|ticket|\bpwd\b|\bpass\b)",
    re.IGNORECASE,
)


def is_sensitive_key(key: Any) -> bool:
    norm = str(key or "").strip().lower()
    if not norm:
        return False
    return norm in _SENSITIVE_KEY_EXACT or any(part in norm for part in _SENSITIVE_KEY_SUBSTRINGS)


def _is_sensitive_log_path(path: str) -> bool:
    low = str(path or "").strip().lower()
    return "/login" in low or "/password" in low


def _redact_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: (_REDACTED if is_sensitive_key(k) else _redact_value(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_value(v) for v in value]
    return value


def redact_params(params: dict[str, Any]) -> dict[str, Any]:
    """Return a shallow/recursive copy of request params with sensitive values redacted."""
    return {k: (_REDACTED if is_sensitive_key(k) else _redact_value(v)) for k, v in params.items()}


def redact_body_for_log(
    path: str,
    body: bytes,
    params: dict[str, Any] | None = None,
    *,
    limit: int = 300,
) -> str:
    """Format an HTTP request body for logging without ever leaking tokens or passwords."""
    if not body:
        return "b''"
    if _is_sensitive_log_path(path):
        return f"<redacted {len(body)} bytes>"
    has_sensitive_param = bool(params) and any(is_sensitive_key(k) for k in params)
    raw = body.decode("utf-8", errors="replace").strip()
    if raw.startswith("{") or raw.startswith("["):
        try:
            parsed = json.loads(raw)
        except Exception:
            if has_sensitive_param or _RAW_SENSITIVE_RE.search(raw):
                return f"<redacted {len(body)} bytes>"
            return repr(body[:limit])
        if has_sensitive_param or _RAW_SENSITIVE_RE.search(raw):
            return json.dumps(_redact_value(parsed), ensure_ascii=False)[:limit]
        return repr(body[:limit])
    if "=" in raw and (has_sensitive_param or _RAW_SENSITIVE_RE.search(raw)):
        pairs = urllib.parse.parse_qsl(raw, keep_blank_values=True)
        if pairs:
            sanitized = "&".join(
                f"{k}={_REDACTED if is_sensitive_key(k) else v}" for k, v in pairs
            )
            return repr(sanitized[:limit])
        return f"<redacted {len(body)} bytes>"
    if has_sensitive_param or _RAW_SENSITIVE_RE.search(raw):
        return f"<redacted {len(body)} bytes>"
    return repr(body[:limit])
_PUBLIC_ADMIN_ASSETS = frozenset({
    "/admin/assets/admin.css",
    "/admin/assets/admin.js",
    "/admin/assets/admin_i18n.js",
    "/admin/assets/barlow-body.woff2",
    "/admin/assets/barlow-display.woff2",
})


def is_same_origin_admin_request(
    peer_ip: str, headers: dict[str, str], cfg: Any, bound_port: int
) -> bool:
    """Allow requests without Origin; if Origin is present, require exact match with this server."""
    if "origin" not in headers:
        return True
    origin = str(headers.get("origin") or "").strip()
    if not origin or origin.lower() == "null":
        return False
    try:
        parsed = urllib.parse.urlsplit(origin)
        origin_port = parsed.port
    except ValueError:
        return False
    if (
        parsed.scheme.lower() not in ("http", "https")
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.path
        or parsed.query
        or parsed.fragment
    ):
        return False
    trusted = getattr(cfg, "trusted_proxies", []) or []
    behind_proxy = is_trusted_proxy(peer_ip, trusted)
    expected_scheme = (
        "https"
        if (behind_proxy and str(headers.get("x-forwarded-proto") or "").strip().lower() == "https")
        else "http"
    )
    if parsed.scheme.lower() != expected_scheme:
        return False
    default_port = 443 if expected_scheme == "https" else 80
    o_host = parsed.hostname.lower()
    o_port = origin_port if origin_port is not None else default_port

    host_hdr = str(headers.get("host") or "").strip()
    if host_hdr:
        try:
            hp = urllib.parse.urlsplit(f"{expected_scheme}://{host_hdr}")
            h_port = hp.port
        except ValueError:
            return False
        if not hp.hostname or hp.path or hp.query or hp.fragment or hp.username or hp.password:
            return False
        return o_host == hp.hostname.lower() and o_port == (h_port if h_port is not None else default_port)

    pub = str(getattr(cfg, "public_host", "127.0.0.1") or "127.0.0.1").strip().lower()
    return o_host in {pub, "127.0.0.1", "localhost", "::1"} and o_port == int(bound_port)


def validate_png_image(
    data: bytes,
    *,
    max_bytes: int = 256 * 1024,
    max_width: int = 2048,
    max_height: int = 2048,
) -> tuple[bool, str]:
    """Verify raw bytes are a real PNG with sane dimensions for PES 2018 UtilDlImg."""
    if not data or len(data) < 24:
        return False, "Empty or truncated PNG file"
    if len(data) > max_bytes:
        return False, f"PNG exceeds {max_bytes // 1024} KB limit ({len(data)} bytes)"
    if data[:8] != PNG_SIGNATURE or data[12:16] != b"IHDR":
        return False, "Invalid PNG file (missing PNG signature or IHDR header)"
    width, height = struct.unpack_from(">II", data, 16)
    if width < 1 or height < 1 or width > max_width or height > max_height:
        return False, f"Invalid PNG dimensions {width}x{height} (max {max_width}x{max_height})"
    return True, f"{width}x{height} PNG ({len(data)} bytes)"


class SlidingWindowRateLimiter:
    """In-memory per-IP sliding 60-second request limiter with automatic stale IP eviction."""

    def __init__(self, max_rpm: int = 0) -> None:
        self.max_rpm = max(0, int(max_rpm))
        self._hits: dict[str, deque[float]] = {}
        self._last_sweep = 0.0

    def allow(self, ip: str, now: float | None = None) -> tuple[bool, int]:
        if self.max_rpm <= 0:
            return True, 0
        ts = time.monotonic() if now is None else now
        cutoff = ts - 60.0
        if ts - self._last_sweep >= 60.0:
            self._last_sweep = ts
            for k in list(self._hits.keys()):
                q = self._hits[k]
                while q and q[0] <= cutoff:
                    q.popleft()
                if not q:
                    self._hits.pop(k, None)
        q = self._hits.setdefault(ip or "unknown", deque())
        while q and q[0] <= cutoff:
            q.popleft()
        if len(q) >= self.max_rpm:
            retry = max(1, int(60.0 - (ts - q[0])) + 1)
            return False, retry
        q.append(ts)
        return True, 0


def _sign_admin_cookie(token: str) -> str:
    return hmac.new(token.encode("utf-8"), b"pes18_revived_admin_session_v1", hashlib.sha256).hexdigest()


def _extract_cookie(headers: dict[str, str], name: str) -> str:
    raw = headers.get("cookie", "")
    for part in raw.split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            if k.strip() == name:
                return v.strip()
    return ""


class SecurityHttpMixin:
    """Optional Admin/API auth & sliding-window HTTP rate limiting for Pes18HttpServer."""

    cfg: Any
    db: Any
    _rate_limiter: SlidingWindowRateLimiter

    def _get_admin_login_limiter(self) -> WebRateLimiter:
        lim = getattr(self, "_admin_login_limiter", None)
        if lim is None:
            lim = WebRateLimiter(_ADMIN_LOGIN_BUCKETS)
            self._admin_login_limiter = lim
        return lim

    def _security_exact_routes(self) -> dict[tuple[str, str], Any]:
        return {
            ("GET", "/admin/login"): self._handle_admin_login_get,
            ("POST", "/admin/login"): self._handle_admin_login_post,
            ("POST", "/admin/logout_admin"): self._handle_admin_logout_cookie,
        }

    @staticmethod
    def _is_protected_path(path: str) -> bool:
        if (
            path in ("/admin/login",)
            or path in _PUBLIC_ADMIN_ASSETS
            or path == "/api/web/v1"
            or path.startswith("/api/web/v1/")
        ):
            return False
        return path == "/admin" or path.startswith("/admin/") or path.startswith("/api/")

    def _has_passworded_admin(self) -> bool:
        db = getattr(self, "db", None)
        return bool(db is not None and hasattr(db, "has_any_passworded_admin") and db.has_any_passworded_admin())

    def _is_authenticated(self, headers: dict[str, str]) -> bool:
        token = str(getattr(self.cfg, "admin_token", "") or "").strip()
        has_admins = self._has_passworded_admin()
        if not token and not has_admins:
            return True
        if token:
            auth = headers.get("authorization", "")
            if auth.lower().startswith("bearer ") and hmac.compare_digest(auth[7:].strip(), token):
                return True
            api_key = headers.get("x-api-key", "").strip()
            if api_key and hmac.compare_digest(api_key, token):
                return True
            cookie_val = _extract_cookie(headers, "pes18_admin")
            if cookie_val and hmac.compare_digest(cookie_val, _sign_admin_cookie(token)):
                return True
        sess_cookie = _extract_cookie(headers, "pes18_admin_session")
        db = getattr(self, "db", None)
        if sess_cookie and db is not None and hasattr(db, "resolve_admin_session"):
            if db.resolve_admin_session(sess_cookie) is not None:
                return True
        return False

    def _check_http_security(
        self, peer_ip: str, path: str, headers: dict[str, str], method: str = "GET"
    ) -> tuple[int, str, bytes] | None:
        ok, retry_after = self._rate_limiter.allow(peer_ip)
        if not ok:
            hdr = f"application/json; charset=utf-8\r\nRetry-After: {retry_after}"
            return 429, hdr, json.dumps({"ok": False, "error": "Rate limit exceeded"}).encode("utf-8")
        trusted = getattr(self.cfg, "trusted_proxies", []) or []
        is_https = is_trusted_proxy(peer_ip, trusted) and str(headers.get("x-forwarded-proto") or "").strip().lower() == "https"
        _ADMIN_REQ_HTTPS.set(is_https)
        if method == "POST" and (path == "/admin" or path.startswith("/admin/")):
            port = int(getattr(self, "bound_port", getattr(self.cfg, "http_port", 8080)))
            if not is_same_origin_admin_request(peer_ip, headers, self.cfg, port):
                return 403, "text/plain; charset=utf-8", b"Forbidden: Cross-origin admin POST rejected"
        if method == "POST" and path == "/admin/login":
            client_ip, _, _ = resolve_client_ip(peer_ip, headers, trusted)
            ok_login, retry_login = self._get_admin_login_limiter().allow("admin_login", client_ip or peer_ip)
            if not ok_login:
                hdr = f"text/plain; charset=utf-8\r\nRetry-After: {retry_login}"
                return 429, hdr, b"Too many admin login attempts. Try again later."
        if not self._is_protected_path(path):
            return None
        if getattr(self.cfg, "admin_localhost_only", False) and peer_ip not in _LOOPBACK_IPS:
            if path.startswith("/api/"):
                return 403, "application/json; charset=utf-8", json.dumps({"ok": False, "error": "Admin/API restricted to localhost"}).encode("utf-8")
            return 403, "text/plain; charset=utf-8", b"Forbidden: Admin panel restricted to localhost"
        if not self._is_authenticated(headers):
            if path.startswith("/api/") or path in ("/admin/upload_banner", "/admin/dlc/upload", "/admin/dmm/save"):
                return 401, "application/json; charset=utf-8\r\nWWW-Authenticate: Bearer", json.dumps({"ok": False, "error": "Unauthorized"}).encode("utf-8")
            return 303, "text/plain\r\nLocation: /admin/login", b"Login required"
        if method == "POST" and path == "/admin/logout_admin":
            sess_cookie = _extract_cookie(headers, "pes18_admin_session")
            db = getattr(self, "db", None)
            if sess_cookie and db is not None and hasattr(db, "revoke_admin_session"):
                db.revoke_admin_session(sess_cookie)
        return None

    def _handle_admin_login_get(self, params: dict[str, Any]) -> tuple[int, str, bytes]:
        return 200, "text/html; charset=utf-8", render_admin_login_page(str(params.get("err") or ""))

    def _handle_admin_login_post(self, params: dict[str, Any]) -> tuple[int, str, bytes]:
        secure_attr = "; Secure" if _ADMIN_REQ_HTTPS.get() else ""
        supplied_token = str(params.get("token") or "").strip()
        supplied_name = str(params.get("name") or "").strip(" ")
        supplied_pw = str(params.get("password") or "")
        if not supplied_token and (supplied_name or supplied_pw):
            db = getattr(self, "db", None)
            found = db.find_account_player_by_name_ci(supplied_name) if db is not None else None
            stored_hash = db.get_account_password_hash(found[0].id) if (found is not None and db is not None) else ""
            if found is None or found[0].role != "admin" or not stored_hash:
                dummy_verify_password(supplied_pw)
                err = urllib.parse.quote_plus("Invalid admin credentials")
                return 303, f"text/plain\r\nLocation: /admin/login?err={err}", b"Invalid credentials"
            if not verify_password(supplied_pw, stored_hash):
                err = urllib.parse.quote_plus("Invalid admin credentials")
                return 303, f"text/plain\r\nLocation: /admin/login?err={err}", b"Invalid credentials"
            sess_tok, _ = db.create_admin_session(found[0].id)
            hdr = (
                f"text/plain\r\n"
                f"Set-Cookie: pes18_admin_session={sess_tok}; HttpOnly; SameSite=Lax; Path=/{secure_attr}\r\n"
                f"Location: /admin"
            )
            return 303, hdr, b"Authenticated"

        expected = str(getattr(self.cfg, "admin_token", "") or "").strip()
        has_admins = self._has_passworded_admin()
        if (not expected and not has_admins) or (expected and hmac.compare_digest(supplied_token, expected)):
            sig = _sign_admin_cookie(expected) if expected else "open"
            hdr = (
                f"text/plain\r\n"
                f"Set-Cookie: pes18_admin={sig}; HttpOnly; SameSite=Lax; Path=/{secure_attr}\r\n"
                f"Location: /admin"
            )
            return 303, hdr, b"Authenticated"
        return 303, f"text/plain\r\nLocation: /admin/login?err={urllib.parse.quote_plus('Invalid admin token')}", b"Invalid token"

    def _handle_admin_logout_cookie(self, _params: dict[str, Any]) -> tuple[int, str, bytes]:
        secure_attr = "; Secure" if _ADMIN_REQ_HTTPS.get() else ""
        hdr = (
            f"text/plain\r\n"
            f"Set-Cookie: pes18_admin=; HttpOnly; SameSite=Lax; Path=/{secure_attr}; Max-Age=0\r\n"
            f"Set-Cookie: pes18_admin_session=; HttpOnly; SameSite=Lax; Path=/{secure_attr}; Max-Age=0\r\n"
            f"Location: /admin/login"
        )
        return 303, hdr, b"Signed out"
