"""HTTP handlers for /api/web/v1/auth/link/{preview,confirm} (launcher account linking)."""

from __future__ import annotations

import json
from typing import Any

from ..steam_id import parse_decimal_steam_id64
from ..store.launcher_link_store import WEB_LINK_CHALLENGE_TTL
from .web_api_public import iso_utc
from .web_security import is_loopback_ip, normalize_ip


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


def resolve_single_active_session_for_ip(
    db: Any, tcp_server: Any | None, client_ip: str
) -> tuple[str, dict[str, Any] | None]:
    """Match live TCP game sessions on `client_ip` strictly (no historical IP leases).

    Returns:
      - `("none", None)` when no logged-in game account is active from `client_ip`
      - `("multiple", None)` when >1 distinct accounts are logged in from `client_ip`
      - `("no_profile", None)` when the single active account has no in-game player profile yet
      - `("ok", {"account_id", "pid", "name"})` when exactly one eligible account is active
    """
    norm_ip = normalize_ip(client_ip)
    if not norm_ip or tcp_server is None:
        return "none", None

    by_account: dict[int, int] = {}
    for sess in tcp_server.list_active_sessions():
        aid_raw = sess.get("account_id")
        if aid_raw is None:
            continue
        try:
            aid = int(aid_raw)
        except (TypeError, ValueError):
            continue
        if aid <= 0:
            continue
        uname = str(sess.get("username") or "")
        if uname.startswith("steam_"):
            continue
        peer = str(sess.get("peer") or "")
        peer_host = peer.rsplit(":", 1)[0] if ":" in peer else peer
        if normalize_ip(peer_host) != norm_ip:
            continue
        pid_raw = sess.get("current_pid")
        cur_pid = int(pid_raw) if isinstance(pid_raw, int) and pid_raw > 0 else 0
        if aid not in by_account or (by_account[aid] == 0 and cur_pid > 0):
            by_account[aid] = cur_pid

    if not by_account:
        return "none", None
    if len(by_account) > 1:
        return "multiple", None

    aid, cur_pid = next(iter(by_account.items()))
    acc = db.get_account_by_id(aid)
    if acc is None or acc.username.startswith("steam_"):
        return "none", None

    player = db.get_player_by_pid(cur_pid) if cur_pid > 0 else None
    if player is None or player.account_id != aid:
        players = db.get_players_for_account(aid)
        player = players[0] if players else None
    if player is None:
        return "no_profile", None

    return "ok", {"account_id": aid, "pid": player.pid, "name": player.name}


def _check_link_common(
    server: Any,
    body: bytes,
    client_ip: str,
    untrusted_fwd: bool,
) -> tuple[dict[str, Any] | None, str, tuple[int, dict[str, Any], dict[str, str]] | None]:
    rl_ip = server._rate_limit("auth_link_ip", client_ip)
    if rl_ip:
        return None, "", rl_ip
    policy = str(getattr(server.cfg, "web_auth_code_policy", "localhost_only") or "localhost_only").strip().lower()
    if policy == "disabled" or policy not in ("localhost_only", "active_session_ip"):
        return None, "", (503, _err("SERVICE_UNAVAILABLE", "Account linking is unavailable."), {})
    data = _parse_json_object(body)
    if data is None:
        return None, "", (400, _err("INVALID_JSON", "Request body must be a valid JSON object."), {})
    player_id = parse_decimal_steam_id64(str(data.get("player_id") or ""))
    if not player_id:
        return None, "", (400, _err("INVALID_PLAYER_ID", "player_id must be a valid 17-digit player ID."), {})
    if untrusted_fwd or (policy == "localhost_only" and not is_loopback_ip(client_ip)):
        return None, "", (403, _err("LINK_REQUEST_DENIED", "Account link request denied."), {})
    return data, player_id, None


def _session_status_error(state: str) -> tuple[int, dict[str, Any], dict[str, str]]:
    if state == "multiple":
        return (
            409,
            _err("MULTIPLE_ACTIVE_ACCOUNTS", "More than one game account is logged in from this IP address."),
            {},
        )
    if state == "no_profile":
        return (
            409,
            _err("PLAYER_PROFILE_MISSING", "Create an in-game player profile before linking your account."),
            {},
        )
    return (
        409,
        _err("NO_ACTIVE_GAME_SESSION", "Open the game and log in before linking your account."),
        {},
    )


def handle_auth_link_preview(
    server: Any,
    body: bytes,
    client_ip: str,
    untrusted_fwd: bool,
) -> tuple[int, dict[str, Any], dict[str, str]]:
    """POST /api/web/v1/auth/link/preview -> verify single active game session and issue confirm_token."""
    _, player_id, early = _check_link_common(server, body, client_ip, untrusted_fwd)
    if early is not None:
        return early

    sess_state, active = resolve_single_active_session_for_ip(server.db, server.tcp_server, client_ip)
    if sess_state != "ok" or active is None:
        return _session_status_error(sess_state)

    elig, msg = server.db.check_launcher_link_eligibility(player_id, active["account_id"])
    if elig == "link_conflict":
        return 409, _err("LINK_CONFLICT", msg), {}
    if elig == "account_already_linked":
        return 409, _err("ACCOUNT_ALREADY_LINKED", msg), {}
    if elig not in ("ok", "already_linked"):
        return 403, _err("LINK_REQUEST_DENIED", "Account link request denied."), {}

    rl_id = server._rate_limit("auth_link_id", player_id)
    if rl_id:
        return rl_id

    if elig == "already_linked":
        return 200, {"ok": True, "already_linked": True, "player": {"name": active["name"]}}, {}

    norm_ip = normalize_ip(client_ip)
    token, expires_at = server.db.create_launcher_link_challenge(
        player_id, active["account_id"], active["pid"], norm_ip
    )
    return (
        200,
        {
            "ok": True,
            "already_linked": False,
            "confirm_token": token,
            "expires_in": WEB_LINK_CHALLENGE_TTL,
            "expires_at": iso_utc(expires_at),
            "player": {"name": active["name"]},
        },
        {},
    )


def handle_auth_link_confirm(
    server: Any,
    body: bytes,
    client_ip: str,
    untrusted_fwd: bool,
) -> tuple[int, dict[str, Any], dict[str, str]]:
    """POST /api/web/v1/auth/link/confirm -> consume confirm_token and persist launcher_links."""
    data, player_id, early = _check_link_common(server, body, client_ip, untrusted_fwd)
    if early is not None or data is None:
        return early  # type: ignore[return-value]

    raw_token = data.get("confirm_token")
    confirm_token = raw_token.strip() if isinstance(raw_token, str) else ""
    if not confirm_token or len(confirm_token) > 128:
        return 400, _err("INVALID_CONFIRM_TOKEN", "confirm_token must be a non-empty string."), {}

    sess_state, active = resolve_single_active_session_for_ip(server.db, server.tcp_server, client_ip)
    if sess_state != "ok" or active is None:
        return _session_status_error(sess_state)

    rl_id = server._rate_limit("auth_link_id", player_id)
    if rl_id:
        return rl_id

    ok, err_code, err_msg = server.db.confirm_launcher_link(
        confirm_token, player_id, active["account_id"], normalize_ip(client_ip)
    )
    if not ok:
        status = 401 if err_code == "INVALID_CONFIRM_TOKEN" else (409 if err_code in ("LINK_CONFLICT", "ACCOUNT_ALREADY_LINKED") else 403)
        return status, _err(err_code, err_msg), {}

    return 200, {"ok": True, "linked": True, "player": {"name": active["name"]}}, {}
