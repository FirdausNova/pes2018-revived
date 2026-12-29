"""Web API handlers for /api/web/v1/auth/login and /api/web/v1/me/password."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from ..password_auth import (
    PASSWORD_MAX_LEN,
    dummy_verify_password,
    hash_password,
    validate_password_policy,
    verify_password,
)
from .web_api_public import iso_utc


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
    auth = str(headers.get("authorization", "") or "").strip()
    return auth[7:].strip() if auth.lower().startswith("bearer ") else ""


async def handle_web_auth_login(
    server: Any, body: bytes, client_ip: str
) -> tuple[int, dict[str, Any], dict[str, str]]:
    """POST /api/web/v1/auth/login — verify player name (case-insensitive) + scrypt password."""
    rl_ip = server._rate_limit("auth_login_ip", client_ip)
    if rl_ip:
        return rl_ip
    data = _parse_json_object(body)
    if data is None:
        return 400, _err("INVALID_JSON", "Request body must be a valid JSON object."), {}
    raw_name = data.get("name")
    raw_password = data.get("password")
    if not isinstance(raw_name, str) or not isinstance(raw_password, str):
        return 400, _err("BAD_REQUEST", "name and password must be strings."), {}
    clean_name = raw_name.strip(" ")
    if not clean_name or len(clean_name) > 64 or not raw_password or len(raw_password) > PASSWORD_MAX_LEN:
        return 400, _err("BAD_REQUEST", "name and password are required."), {}

    rl_acc = server._rate_limit("auth_login_account", clean_name.casefold())
    if rl_acc:
        return rl_acc

    invalid = (401, _err("INVALID_CREDENTIALS", "Invalid player name or password."), {})
    found = server.db.find_account_player_by_name_ci(clean_name)
    if found is None:
        await asyncio.to_thread(dummy_verify_password, raw_password)
        return invalid
    acc, player = found
    stored_hash = server.db.get_account_password_hash(acc.id)
    if not stored_hash:
        await asyncio.to_thread(dummy_verify_password, raw_password)
        return invalid
    matched = await asyncio.to_thread(verify_password, raw_password, stored_hash)
    if not matched:
        return invalid

    result = server.db.create_web_session(acc.id, player.pid, auth_method="password")
    if result is None:
        return invalid
    player_out = dict(result["player"])
    player_out["role"] = acc.role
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
            "player": player_out,
        },
        {},
    )


async def handle_web_me_password(
    server: Any,
    query: dict[str, str],
    body: bytes,
    headers: dict[str, str],
    client_ip: str,
) -> tuple[int, dict[str, Any], dict[str, str]]:
    """POST /api/web/v1/me/password — create initial password (launcher session) or change password."""
    sess, err = server._require_web_session(headers)
    if err is not None or sess is None:
        return err  # type: ignore[return-value]
    if "pid" in query or "account_id" in query:
        return 400, _err("INVALID_PARAM", "pid and account_id parameters are not accepted."), {}
    rl = server._rate_limit("me_password", f"{sess['account_id']}:{client_ip}")
    if rl:
        return rl
    data = _parse_json_object(body)
    if data is None:
        return 400, _err("INVALID_JSON", "Request body must be a valid JSON object."), {}
    if "pid" in data or "account_id" in data or "role" in data:
        return 400, _err("INVALID_PARAM", "pid, account_id, and role parameters are not accepted."), {}

    ok_pw, clean_pw_or_err = validate_password_policy(data.get("new_password"))
    if not ok_pw:
        return 400, _err("INVALID_PASSWORD", clean_pw_or_err), {}

    account_id = int(sess["account_id"])
    existing_hash = server.db.get_account_password_hash(account_id)
    if not existing_hash:
        if sess.get("auth_method") != "launcher_code":
            return (
                403,
                _err(
                    "PASSWORD_SETUP_REQUIRES_LAUNCHER",
                    "Initial password can only be set from a launcher sign-in session.",
                ),
                {},
            )
        new_hash = await asyncio.to_thread(hash_password, clean_pw_or_err)
        ok_save = server.db.set_account_password_hash(
            account_id,
            new_hash,
            keep_web_token=_extract_bearer(headers),
        )
        if not ok_save:
            return 404, _err("PLAYER_NOT_FOUND", "Account not found."), {}
        return 200, {"ok": True, "mode": "created", "sessions_revoked": "others", "has_password": True}, {}

    current_pw = data.get("current_password")
    if not isinstance(current_pw, str) or not current_pw or len(current_pw) > PASSWORD_MAX_LEN:
        return 400, _err("CURRENT_PASSWORD_REQUIRED", "current_password is required to change password."), {}
    matched = await asyncio.to_thread(verify_password, current_pw, existing_hash)
    if not matched:
        return 401, _err("INVALID_CREDENTIALS", "Current password is incorrect."), {}

    new_hash = await asyncio.to_thread(hash_password, clean_pw_or_err)
    ok_save = server.db.set_account_password_hash(account_id, new_hash, keep_web_token=None)
    if not ok_save:
        return 404, _err("PLAYER_NOT_FOUND", "Account not found."), {}
    return 200, {"ok": True, "mode": "changed", "sessions_revoked": "all", "has_password": True}, {}
