"""Validation, graph cycle checks, and launcher manifest formatting for PatchCatalogStore."""

from __future__ import annotations

import re
import urllib.parse
from typing import Any

MAX_CATALOG_ENTRIES = 128
MIN_CPK_BYTES = 4
MAX_CPK_BYTES = 32 * 1024 * 1024 * 1024

_CPK_NAME_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,30}\.cpk$", re.IGNORECASE)
_RESERVED_CPK_RE = re.compile(
    r"^(dt80_|LIVE\d|(?:CON|PRN|NUL|AUX|COM[1-9]|LPT[1-9])\.)",
    re.IGNORECASE,
)


def validate_patch_cpk_name(name: str, *, liveupdate_filename: str = "") -> tuple[bool, str]:
    """Validate a CPK filename strictly (no path traversal, matches launcher Pack.Validate)."""
    raw = str(name or "").strip()
    if not raw or "\x00" in raw or "/" in raw or "\\" in raw or ".." in raw or raw.startswith("."):
        return False, "Invalid CPK filename (path separators, '..' and dotfiles are not allowed)"
    if len(raw) > 35 or not _CPK_NAME_RE.match(raw):
        return False, "CPK filename must be 5-35 ASCII chars ([A-Za-z0-9_.-]) ending with .cpk"
    if _RESERVED_CPK_RE.match(raw):
        return False, "Reserved CPK prefix (dt80_, LIVE<digit>, or Windows device name) is not allowed"
    if liveupdate_filename and raw.lower() == liveupdate_filename.strip().lower():
        return False, "Active LiveUpdate CPK cannot be added to the launcher patch catalog"
    return True, raw


def validate_optional_url(raw: str) -> tuple[bool, str]:
    val = str(raw or "").strip()
    if not val:
        return True, ""
    if len(val) > 2048 or any(ch.isspace() or ord(ch) < 32 for ch in val):
        return False, "URL must be <= 2048 characters with no whitespace or control characters"
    parsed = urllib.parse.urlsplit(val)
    if parsed.username or parsed.password or parsed.fragment:
        return False, "URL must not include credentials or #fragments"
    if parsed.scheme:
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            return False, "Absolute URL must use http:// or https:// with a valid host"
    elif ".." in parsed.path.split("/"):
        return False, "Relative URL must not contain '..' segments"
    return True, val


def parse_int_field(raw: Any, default: int, lo: int, hi: int, label: str) -> tuple[int | None, str]:
    text = str(raw if raw is not None else "").strip()
    if not text:
        return default, ""
    try:
        val = int(text)
    except ValueError:
        return None, f"{label} must be an integer"
    if val < lo or val > hi:
        return None, f"{label} must be between {lo} and {hi}"
    return val, ""


def parse_list_field(raw: Any) -> list[str]:
    if isinstance(raw, list):
        items = [str(x).strip() for x in raw]
    else:
        items = [p.strip() for p in re.split(r"[\r\n,]+", str(raw or ""))]
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        if item and item.lower() not in seen:
            seen.add(item.lower())
            out.append(item)
    return out


def parse_entry_fields(form: dict[str, Any], name: str) -> tuple[dict[str, Any] | None, str]:
    title = str(form.get("title") or "").strip() or name
    version = str(form.get("version") or "").strip()
    category = str(form.get("category") or "").strip() or "CPK"
    description = str(form.get("description") or "").strip()
    changelog = str(form.get("changelog") or "").replace("\r\n", "\n").strip()
    for val, mx, label in (
        (title, 100, "title"), (version, 40, "version"), (category, 48, "category"),
        (description, 500, "description"), (changelog, 3000, "changelog"),
    ):
        if len(val) > mx:
            return None, f"{label} exceeds maximum length of {mx} characters"
    order, err = parse_int_field(form.get("order"), 0, 0, 99999, "order")
    if err:
        return None, err
    dp_ver, err = parse_int_field(form.get("dp_ver"), 400, 0, 400, "dp_ver")
    if err:
        return None, err
    exe_ver, err = parse_int_field(form.get("exe_ver"), 10500, 0, 10502, "exe_ver")
    if err:
        return None, err
    ok_url, url_val = validate_optional_url(str(form.get("url") or ""))
    if not ok_url:
        return None, f"url: {url_val}"
    mirrors_raw = parse_list_field(form.get("mirrors"))
    if len(mirrors_raw) > 8:
        return None, "mirrors supports at most 8 URLs"
    mirrors: list[str] = []
    for m in mirrors_raw:
        ok_m, m_val = validate_optional_url(m)
        if not ok_m:
            return None, f"mirror '{m}': {m_val}"
        mirrors.append(m_val)
    requires = parse_list_field(form.get("requires"))
    if len(requires) > 63:
        return None, "requires supports at most 63 prerequisite entries"
    req_flag = str(form.get("required") or "").strip().lower() in ("1", "true", "yes", "on")
    en_raw = form.get("enabled")
    enabled = True if en_raw is None else (str(en_raw).strip().lower() in ("1", "true", "yes", "on"))
    return {
        "name": name, "title": title, "version": version, "category": category,
        "description": description, "changelog": changelog, "required": req_flag,
        "order": order, "dp_ver": dp_ver, "exe_ver": exe_ver,
        "url": url_val, "mirrors": mirrors, "requires": requires, "enabled": enabled,
    }, ""


def validate_enabled_graph(entries: list[dict[str, Any]]) -> tuple[bool, str]:
    enabled = [e for e in entries if e.get("enabled", True)]
    if len(enabled) > MAX_CATALOG_ENTRIES:
        return False, f"Catalog exceeds maximum of {MAX_CATALOG_ENTRIES} enabled packages"
    by_low = {str(e["name"]).lower(): e for e in enabled}
    for e in enabled:
        me = str(e["name"]).lower()
        for req in e.get("requires", ()):
            rlow = str(req).lower()
            if rlow == me:
                return False, f"Package {e['name']} cannot require itself"
            if rlow not in by_low:
                return False, f"Enabled package {e['name']} requires '{req}', which is missing or disabled"
    state: dict[str, int] = {}

    def _dfs(node: str) -> bool:
        state[node] = 1
        for req in by_low[node].get("requires", ()):
            nxt = str(req).lower()
            st = state.get(nxt, 0)
            if st == 1 or (st == 0 and _dfs(nxt)):
                return True
        state[node] = 2
        return False

    for key in by_low:
        if state.get(key, 0) == 0 and _dfs(key):
            return False, "Circular dependency detected in 'requires'"
    return True, ""


def build_manifest_entry(e: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "name": str(e["name"]),
        "title": str(e.get("title") or e["name"]),
        "version": str(e.get("version") or ""),
        "category": str(e.get("category") or "CPK"),
        "description": str(e.get("description") or ""),
        "changelog": str(e.get("changelog") or ""),
        "required": bool(e.get("required", False)),
        "order": int(e.get("order") or 0),
        "size": int(e.get("size") or 0),
        "sha256": str(e.get("sha256") or "").lower(),
        "dp_ver": int(e.get("dp_ver", 400)),
        "exe_ver": int(e.get("exe_ver", 10500)),
        "requires": list(e.get("requires") or []),
    }
    if str(e.get("url") or "").strip():
        out["url"] = str(e["url"]).strip()
    mirrors = [str(m).strip() for m in (e.get("mirrors") or []) if str(m).strip()]
    if mirrors:
        out["mirrors"] = mirrors
    return out
