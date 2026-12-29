"""Transport security helpers for /api/web/v1/*: proxy IP resolution, HTTPS, CORS & rate limits."""

from __future__ import annotations

import ipaddress
import json
import re
import time
from collections import deque
from typing import Any

FORWARDING_HEADERS: tuple[str, ...] = (
    "x-forwarded-for",
    "forwarded",
    "x-real-ip",
    "cf-connecting-ip",
    "true-client-ip",
)

_FORWARDED_FOR_RE = re.compile(r'for=(?:"([^"]+)"|([^;,\s]+))', re.IGNORECASE)

# Default per-endpoint rate limit buckets: (max_requests, window_seconds)
WEB_RATE_BUCKETS: dict[str, tuple[int, float]] = {
    "public": (60, 60.0),
    "assets": (300, 60.0),
    "auth_code_ip": (5, 60.0),
    "auth_code_steam": (3, 60.0),
    "auth_link_ip": (10, 60.0),
    "auth_link_id": (5, 60.0),
    "auth_exchange": (10, 60.0),
    "auth_login_ip": (10, 900.0),
    "auth_login_account": (5, 900.0),
    "auth_logout": (20, 60.0),
    "me_read": (30, 60.0),
    "me_name": (5, 900.0),
    "me_password": (5, 900.0),
    "me_avatar_upload": (5, 900.0),
    "me_avatar_delete": (10, 900.0),
}


def _strip_ip_token(raw: str) -> str:
    s = str(raw or "").strip().strip('"').strip("'")
    if not s:
        return ""
    if s.startswith("["):
        end = s.find("]")
        if end > 1:
            return s[1:end]
        return ""
    if s.count(":") == 1:
        host, port = s.rsplit(":", 1)
        if port.isdigit():
            return host
    return s


def normalize_ip(raw: str) -> str:
    """Validate and normalize an IPv4/IPv6 string (unwrapping ::ffff:a.b.c.d to IPv4), or ''."""
    token = _strip_ip_token(raw)
    if not token:
        return ""
    try:
        addr = ipaddress.ip_address(token)
    except ValueError:
        return ""
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        return str(addr.ipv4_mapped)
    return str(addr)


def is_loopback_ip(raw: str) -> bool:
    """Return True iff `raw` is a valid loopback IP (127.0.0.0/8, ::1, or ::ffff:127.x)."""
    norm = normalize_ip(raw)
    if not norm:
        return False
    return ipaddress.ip_address(norm).is_loopback


def _parse_trusted_networks(
    trusted_proxies: list[str] | tuple[str, ...] | set[str],
) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    nets: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for entry in trusted_proxies or ():
        item = str(entry or "").strip()
        if not item:
            continue
        try:
            net = ipaddress.ip_network(item, strict=False)
        except ValueError:
            continue
        if isinstance(net, ipaddress.IPv6Network) and net.prefixlen == 128 and net.network_address.ipv4_mapped:
            nets.append(ipaddress.ip_network(str(net.network_address.ipv4_mapped), strict=False))
        else:
            nets.append(net)
    return nets


def is_trusted_proxy(
    peer_ip: str, trusted_proxies: list[str] | tuple[str, ...] | set[str]
) -> bool:
    norm = normalize_ip(peer_ip)
    if not norm:
        return False
    nets = _parse_trusted_networks(trusted_proxies)
    if not nets:
        return False
    addr = ipaddress.ip_address(norm)
    return any(addr in net for net in nets)


def _extract_proxy_hops(headers: dict[str, str]) -> tuple[list[str], str]:
    if "x-forwarded-for" in headers:
        raw_parts = [p.strip() for p in headers["x-forwarded-for"].split(",")]
        hops = [normalize_ip(p) for p in raw_parts]
        if not hops or any(not h for h in hops):
            return [], "Malformed X-Forwarded-For header"
        return hops, ""
    if "forwarded" in headers:
        matches = _FORWARDED_FOR_RE.findall(headers["forwarded"])
        raw_hops = [m[0] or m[1] for m in matches]
        hops = [normalize_ip(h) for h in raw_hops]
        if not hops or any(not h for h in hops):
            return [], "Malformed Forwarded header"
        return hops, ""
    for single_hdr in ("x-real-ip", "cf-connecting-ip", "true-client-ip"):
        if single_hdr in headers:
            ip = normalize_ip(headers[single_hdr])
            if not ip:
                return [], f"Malformed {single_hdr} header"
            return [ip], ""
    return [], ""


def resolve_client_ip(
    peer_ip: str,
    headers: dict[str, str],
    trusted_proxies: list[str] | tuple[str, ...] | set[str],
) -> tuple[str, bool, str]:
    """Resolve real client IP per Section 3.1.

    Returns `(client_ip, untrusted_forwarding_headers, error_message)`.
    - If NO forwarding headers exist: returns `(norm_peer, False, "")`.
    - If ANY forwarding header exists and `peer_ip` is NOT in `trusted_proxies`:
      returns `(norm_peer, True, "Untrusted forwarding header")`.
    - If ANY forwarding header exists and `peer_ip` IS in `trusted_proxies`:
      walks hops right-to-left and returns the rightmost non-trusted hop.
    """
    norm_peer = normalize_ip(peer_ip) or str(peer_ip or "")
    has_fwd = any(h in headers for h in FORWARDING_HEADERS)
    if not has_fwd:
        return norm_peer, False, ""
    if not is_trusted_proxy(norm_peer, trusted_proxies):
        return norm_peer, True, "Forwarding headers from untrusted or unconfigured proxy"

    hops, err = _extract_proxy_hops(headers)
    if err:
        return "", False, err
    nets = _parse_trusted_networks(trusted_proxies)
    for hop in reversed(hops):
        addr = ipaddress.ip_address(hop)
        if not any(addr in net for net in nets):
            return hop, False, ""
    return hops[0], False, ""


def check_web_https(peer_ip: str, headers: dict[str, str], cfg: Any) -> bool:
    """Enforce `server.web_require_https`: requires trusted proxy + X-Forwarded-Proto: https."""
    if not bool(getattr(cfg, "web_require_https", False)):
        return True
    trusted = getattr(cfg, "trusted_proxies", []) or []
    if not is_trusted_proxy(peer_ip, trusted):
        return False
    proto = str(headers.get("x-forwarded-proto", "") or "").strip().lower()
    return proto == "https"


def match_cors_origin(
    headers: dict[str, str], allowed_origins: list[str] | tuple[str, ...]
) -> tuple[str | None, bool]:
    """Return `(matched_origin, has_origin_header)` using exact case-sensitive match (never '*')."""
    if "origin" not in headers:
        return None, False
    origin = str(headers.get("origin") or "").strip()
    if not origin:
        return None, True
    allowset = {
        str(o).strip()
        for o in (allowed_origins or ())
        if str(o).strip() and str(o).strip() != "*"
    }
    if origin in allowset:
        return origin, True
    return None, True


WEB_HTTP_REASONS: dict[int, str] = {
    200: "OK", 204: "No Content", 400: "Bad Request", 401: "Unauthorized",
    403: "Forbidden", 404: "Not Found", 405: "Method Not Allowed",
    409: "Conflict", 413: "Payload Too Large", 415: "Unsupported Media Type",
    429: "Too Many Requests", 500: "Internal Server Error", 503: "Service Unavailable",
}


def encode_web_http_response(
    status: int,
    payload: dict[str, Any] | None,
    *,
    cors_origin: str | None = None,
    extra: dict[str, str] | None = None,
    raw_body: bytes | None = None,
    content_type: str = "application/json; charset=utf-8",
    cache_control: str = "no-store",
    head_only: bool = False,
) -> bytes:
    body = raw_body if raw_body is not None else (b"" if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8"))
    hdrs: list[tuple[str, str]] = [("Cache-Control", cache_control)]
    if raw_body is not None or payload is not None:
        hdrs.append(("Content-Type", content_type))
    if cors_origin:
        hdrs.extend([("Access-Control-Allow-Origin", cors_origin), ("Vary", "Origin")])
    hdrs.extend((k, v) for k, v in (extra or {}).items())
    hdrs.extend([("Content-Length", str(len(body))), ("Connection", "close")])
    reason = WEB_HTTP_REASONS.get(status, "OK")
    head = f"HTTP/1.1 {status} {reason}\r\n" + "".join(f"{k}: {v}\r\n" for k, v in hdrs) + "\r\n"
    return head.encode("latin1") + (b"" if head_only else body)


class WebRateLimiter:
    """Per-endpoint sliding-window rate limiter with stale-entry eviction."""

    def __init__(self, buckets: dict[str, tuple[int, float]] | None = None) -> None:
        self._buckets = dict(buckets or WEB_RATE_BUCKETS)
        self._hits: dict[tuple[str, str], deque[float]] = {}
        self._last_sweep = 0.0

    def allow(self, bucket: str, key: str, now: float | None = None) -> tuple[bool, int]:
        spec = self._buckets.get(bucket)
        if spec is None:
            return True, 0
        limit, window = spec
        if limit <= 0 or window <= 0:
            return True, 0
        ts = time.monotonic() if now is None else now
        if ts - self._last_sweep >= 60.0:
            self._sweep(ts)
        bkey = (bucket, str(key or "unknown"))
        q = self._hits.setdefault(bkey, deque())
        cutoff = ts - window
        while q and q[0] <= cutoff:
            q.popleft()
        if len(q) >= limit:
            retry = max(1, int(window - (ts - q[0])) + 1)
            return False, retry
        q.append(ts)
        return True, 0

    def _sweep(self, now: float) -> None:
        self._last_sweep = now
        for bkey in list(self._hits):
            spec = self._buckets.get(bkey[0])
            window = spec[1] if spec else 60.0
            cutoff = now - window
            q = self._hits[bkey]
            while q and q[0] <= cutoff:
                q.popleft()
            if not q:
                self._hits.pop(bkey, None)
