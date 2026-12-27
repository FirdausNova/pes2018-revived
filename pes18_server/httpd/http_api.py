"""JSON REST API endpoints for external Web Portals & Admin UIs (Accounts, myClub Club/Inbox/News)."""

from __future__ import annotations

import json
import urllib.parse
from typing import Any

from ..myclub_store.recruit_catalog import (
    get_catalog_status,
    list_catalog_nations,
    list_catalog_teams,
    search_catalog_players,
)
from ..myclub_store.recruit_pool import compute_rate_info, filter_players_for_agent


def _json_resp(status: int, payload: dict[str, Any]) -> tuple[int, str, bytes]:
    return status, "application/json; charset=utf-8", json.dumps(payload, ensure_ascii=False).encode("utf-8")


def _opt_int(params: dict[str, Any], key: str) -> int | None:
    if key not in params or params[key] in (None, ""):
        return None
    return int(params[key])


def _opt_str(params: dict[str, Any], key: str) -> str | None:
    if key not in params or params[key] is None:
        return None
    return str(params[key])


class ApiHttpHandlersMixin:
    """JSON REST API mixin for Pes18HttpServer (`/api/*`)."""

    def _parse_request_body(self, body: bytes, params: dict[str, Any]) -> None:
        if not body:
            return
        raw = body.decode("utf-8", errors="ignore").strip()
        if raw.startswith("{"):
            try:
                obj = json.loads(raw)
                if isinstance(obj, dict):
                    params.update(obj)
                    return
            except Exception:
                pass
        try:
            params.update(dict(urllib.parse.parse_qsl(raw)))
        except Exception:
            pass

    def _api_exact_routes(self) -> dict[tuple[str, str], Any]:
        return {
            ("GET", "/api/accounts"): self._api_list_accounts,
            ("GET", "/api/account"): self._api_get_account,
            ("POST", "/api/account/profile"): self._api_update_account_profile,
            ("POST", "/api/account/steam_link"): self._api_set_account_steam_link,
            ("POST", "/api/myclub/club"): self._api_update_myclub_club,
            ("POST", "/api/myclub/currency"): self._api_update_myclub_currency,
            ("POST", "/api/myclub/reset"): self._api_reset_myclub_team,
            ("GET", "/api/myclub/inbox"): self._api_list_myclub_inbox,
            ("POST", "/api/myclub/inbox/send"): self._api_send_myclub_inbox,
            ("POST", "/api/myclub/inbox/delete"): self._api_delete_myclub_inbox,
            ("GET", "/api/myclub/news"): self._api_list_myclub_news,
            ("POST", "/api/myclub/news/create"): self._api_create_myclub_news,
            ("POST", "/api/myclub/news/update"): self._api_update_myclub_news,
            ("POST", "/api/myclub/news/delete"): self._api_delete_myclub_news,
            ("GET", "/api/myclub/agents"): self._api_list_myclub_agents,
            ("GET", "/api/info"): self._api_list_online_info,
            ("POST", "/api/info/create"): self._api_create_online_info,
            ("POST", "/api/info/delete"): self._api_delete_online_info,
            ("GET", "/api/catalog/status"): self._api_catalog_status,
            ("GET", "/api/catalog/teams"): self._api_catalog_teams,
            ("GET", "/api/catalog/nations"): self._api_catalog_nations,
            ("GET", "/api/catalog/players"): self._api_catalog_players,
        }

    def _api_list_accounts(self, _params: dict[str, Any]) -> tuple[int, str, bytes]:
        items = self.db.list_accounts_overview()
        return _json_resp(200, {"ok": True, "count": len(items), "accounts": items})

    def _api_get_account(self, params: dict[str, Any]) -> tuple[int, str, bytes]:
        try:
            pid = int(params.get("pid") or 0)
        except (TypeError, ValueError):
            return _json_resp(400, {"ok": False, "error": "Invalid pid"})
        acct = self.db.get_account_overview(pid) if pid > 0 else None
        if acct is None:
            return _json_resp(404, {"ok": False, "error": "Account not found"})
        return _json_resp(200, {"ok": True, "account": acct})

    def _api_update_account_profile(self, params: dict[str, Any]) -> tuple[int, str, bytes]:
        try:
            pid = int(params.get("pid") or 0)
            fav = _opt_int(params, "favorite_team")
        except (TypeError, ValueError):
            return _json_resp(400, {"ok": False, "error": "Numeric field invalid"})
        raw_name = params["name"] if "name" in params and params["name"] is not None else None
        ok, res = self.db.update_account_player_profile(
            pid,
            name=raw_name,
            favorite_team=fav,
            intro=_opt_str(params, "intro"),
        )
        if not ok:
            msg = str(res)
            status = 404 if msg == "Player not found" else (409 if "already taken" in msg else 400)
            return _json_resp(status, {"ok": False, "error": msg})
        return _json_resp(200, {"ok": True, "profile": res})

    def _api_set_account_steam_link(self, params: dict[str, Any]) -> tuple[int, str, bytes]:
        try:
            acc_id = int(params.get("account_id") or 0)
        except (TypeError, ValueError):
            return _json_resp(400, {"ok": False, "error": "Invalid account_id"})
        steam_id = str(params.get("steam_id") or "").strip()
        force = str(params.get("force_relink") or "").strip().lower() in ("1", "true", "yes", "on")
        ok, msg, status = self.db.admin_set_account_steam_id(acc_id, steam_id, force_relink=force)
        if not ok:
            return _json_resp(status, {"ok": False, "error": msg})
        acc = self.db.get_account_by_id(acc_id)
        return _json_resp(
            200,
            {"ok": True, "account_id": acc_id, "steam_id": acc.steam_id if acc else "", "message": msg},
        )

    def _api_update_myclub_club(self, params: dict[str, Any]) -> tuple[int, str, bytes]:
        try:
            pid = int(params.get("pid") or 0)
            base_tid = _opt_int(params, "base_team_id")
            ht_nat = _opt_int(params, "hometown_nation_id")
        except (TypeError, ValueError):
            return _json_resp(400, {"ok": False, "error": "Numeric field invalid"})
        ok, res = self.db.update_myclub_club_profile(
            pid,
            team_name=_opt_str(params, "team_name"),
            team_name_short=_opt_str(params, "team_name_short"),
            base_team_id=base_tid,
            hometown_nation_id=ht_nat,
            hometown_label=_opt_str(params, "hometown_label"),
            hometown_name=_opt_str(params, "hometown_name"),
        )
        if not ok:
            return _json_resp(400, {"ok": False, "error": str(res)})
        return _json_resp(200, {"ok": True, "club": res})

    def _api_update_myclub_currency(self, params: dict[str, Any]) -> tuple[int, str, bytes]:
        try:
            pid = int(params.get("pid") or 0)
            d_gp = int(params.get("delta_gp") or 0)
            d_coins = int(params.get("delta_coins") or 0)
        except (TypeError, ValueError):
            return _json_resp(400, {"ok": False, "error": "Invalid currency parameters"})
        if pid <= 0:
            return _json_resp(400, {"ok": False, "error": "pid is required"})
        ok, res = self.db.apply_myclub_currency_delta(
            pid, delta_gp=d_gp, delta_coins=d_coins, reason=str(params.get("reason") or "api_adjust")
        )
        if not ok:
            return _json_resp(400, {"ok": False, "error": str(res)})
        return _json_resp(200, {"ok": True, "balances": res})

    def _api_reset_myclub_team(self, params: dict[str, Any]) -> tuple[int, str, bytes]:
        try:
            pid = int(params.get("pid") or 0)
        except (TypeError, ValueError):
            return _json_resp(400, {"ok": False, "error": "Invalid pid"})
        if pid <= 0:
            return _json_resp(400, {"ok": False, "error": "pid is required"})
        return _json_resp(200, {"ok": True, "result": self.db.reset_myclub_team(pid)})

    def _api_list_myclub_inbox(self, params: dict[str, Any]) -> tuple[int, str, bytes]:
        try:
            pid = int(params.get("pid") or 0)
        except (TypeError, ValueError):
            return _json_resp(400, {"ok": False, "error": "Invalid pid"})
        if pid <= 0:
            return _json_resp(400, {"ok": False, "error": "pid is required"})
        include_all = str(params.get("all") or "0").strip().lower() in ("1", "true", "yes")
        items = self.db.list_myclub_inbox(pid, unclaimed_only=not include_all)
        return _json_resp(200, {"ok": True, "count": len(items), "items": items})

    def _api_send_myclub_inbox(self, params: dict[str, Any]) -> tuple[int, str, bytes]:
        raw_pid = params.get("pid", "all")
        try:
            amount = int(params.get("amount") or 1)
        except (TypeError, ValueError):
            return _json_resp(400, {"ok": False, "error": "Invalid amount"})
        ok, res = self.db.send_myclub_inbox_gift(
            raw_pid,
            title=str(params.get("title") or ""),
            item_type=str(params.get("item_type") or "GP"),
            amount=amount,
            extra=params,
        )
        if not ok:
            return _json_resp(400, {"ok": False, "error": str(res)})
        return _json_resp(200, {"ok": True, "delivered_count": len(res), "delivered": res})

    def _api_delete_myclub_inbox(self, params: dict[str, Any]) -> tuple[int, str, bytes]:
        try:
            present_id = int(params.get("present_id") or 0)
        except (TypeError, ValueError):
            return _json_resp(400, {"ok": False, "error": "Invalid present_id"})
        deleted = self.db.delete_myclub_inbox_item(present_id)
        return _json_resp(200 if deleted else 404, {"ok": deleted, "present_id": present_id})

    def _api_list_myclub_news(self, params: dict[str, Any]) -> tuple[int, str, bytes]:
        kind = _opt_str(params, "kind")
        inc_dis = str(params.get("all") or "1").strip().lower() in ("1", "true", "yes")
        items = self.db.list_myclub_custom_news(kind=kind, include_disabled=inc_dis)
        return _json_resp(200, {"ok": True, "count": len(items), "items": items})

    def _api_create_myclub_news(self, params: dict[str, Any]) -> tuple[int, str, bytes]:
        ok, res = self.db.create_myclub_custom_news(params)
        if not ok:
            return _json_resp(400, {"ok": False, "error": str(res)})
        return _json_resp(200, {"ok": True, "announce_id": res})

    def _api_update_myclub_news(self, params: dict[str, Any]) -> tuple[int, str, bytes]:
        try:
            aid = int(params.get("announce_id") or 0)
        except (TypeError, ValueError):
            return _json_resp(400, {"ok": False, "error": "Invalid announce_id"})
        ok, msg = self.db.update_myclub_custom_news(aid, params)
        return _json_resp(200 if ok else 404, {"ok": ok, "message": msg})

    def _api_delete_myclub_news(self, params: dict[str, Any]) -> tuple[int, str, bytes]:
        try:
            aid = int(params.get("announce_id") or 0)
        except (TypeError, ValueError):
            return _json_resp(400, {"ok": False, "error": "Invalid announce_id"})
        deleted = self.db.delete_myclub_custom_news(aid)
        return _json_resp(200 if deleted else 404, {"ok": deleted, "announce_id": aid})

    def _api_list_myclub_agents(self, _params: dict[str, Any]) -> tuple[int, str, bytes]:
        out: list[dict[str, Any]] = []
        for ag in self.db.list_myclub_custom_agents(include_disabled=True):
            pool = filter_players_for_agent(ag)
            rt, cnts = compute_rate_info(pool)
            row = dict(ag)
            row["league_filter"] = list(ag.get("league_filter") or ())
            row["pool_total"] = len(pool)
            row["rarity_counts"] = cnts
            row["rarity_pcts"] = [round(r / 1000.0, 1) for r in rt]
            out.append(row)
        return _json_resp(200, {"ok": True, "count": len(out), "agents": out})

    def _api_list_online_info(self, _params: dict[str, Any]) -> tuple[int, str, bytes]:
        items = self.db.list_announcements(enabled_only=False)
        return _json_resp(
            200,
            {"ok": True, "count": len(items), "items": items, "eula_pes": self.db.get_eula_document("pes") or ""},
        )

    def _api_create_online_info(self, params: dict[str, Any]) -> tuple[int, str, bytes]:
        ok, res = self.db.create_announcement(params)
        if not ok:
            return _json_resp(400, {"ok": False, "error": str(res)})
        return _json_resp(200, {"ok": True, "announce_id": res})

    def _api_delete_online_info(self, params: dict[str, Any]) -> tuple[int, str, bytes]:
        try:
            aid = int(params.get("announce_id") or 0)
        except (TypeError, ValueError):
            return _json_resp(400, {"ok": False, "error": "Invalid announce_id"})
        deleted = self.db.delete_announcement(aid)
        return _json_resp(200 if deleted else 404, {"ok": deleted, "announce_id": aid})

    def _api_catalog_status(self, _params: dict[str, Any]) -> tuple[int, str, bytes]:
        return _json_resp(200, {"ok": True, "catalog": get_catalog_status()})

    def _api_catalog_teams(self, params: dict[str, Any]) -> tuple[int, str, bytes]:
        q = str(params.get("q") or "").strip()
        lim = max(1, min(200, int(params.get("limit") or 50)))
        items = list_catalog_teams(q, limit=lim)
        return _json_resp(200, {"ok": True, "count": len(items), "items": items})

    def _api_catalog_nations(self, params: dict[str, Any]) -> tuple[int, str, bytes]:
        q = str(params.get("q") or "").strip()
        lim = max(1, min(300, int(params.get("limit") or 100)))
        items = list_catalog_nations(q, limit=lim)
        return _json_resp(200, {"ok": True, "count": len(items), "items": items})

    def _api_catalog_players(self, params: dict[str, Any]) -> tuple[int, str, bytes]:
        q = str(params.get("q") or "").strip()
        raw_r = str(params.get("rarity") or "").strip()
        rarity = int(raw_r) if raw_r.isdigit() else None
        tid = int(params.get("team_id") or 0) if str(params.get("team_id") or "0").isdigit() else 0
        pos = str(params.get("pos") or "").strip()
        lim = max(1, min(100, int(params.get("limit") or 30)))
        items = search_catalog_players(q, rarity=rarity, team_id=tid, pos_group=pos, limit=lim)
        return _json_resp(200, {"ok": True, "count": len(items), "items": items})
