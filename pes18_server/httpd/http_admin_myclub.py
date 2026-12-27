"""HTTP /admin endpoints for myClub Special Agent CRUD, GP/Coins Top-Up, Search & Preview."""

from __future__ import annotations

import json
import urllib.parse
from typing import Any

from ..myclub_store.recruit_catalog import (
    activate_local_cpk_catalog,
    get_player_summary,
    list_catalog_nations,
    list_catalog_teams,
    search_catalog_players,
)
from ..myclub_store.recruit_pool import compute_rate_info, filter_players_for_agent


class AdminMyClubHttpMixin:
    """Admin endpoints for myClub Special Agents, visual pickers & local CPK catalog rescans."""

    def _admin_myclub_routes(self) -> dict[tuple[str, str], Any]:
        return {
            ("POST", "/admin/myclub/agent/create"): self._handle_admin_mc_agent_create,
            ("POST", "/admin/myclub/agent/update"): self._handle_admin_mc_agent_update,
            ("POST", "/admin/myclub/agent/delete"): self._handle_admin_mc_agent_delete,
            ("POST", "/admin/myclub/topup"): self._handle_admin_mc_topup,
            ("POST", "/admin/myclub/rescan"): self._handle_admin_mc_rescan,
            ("GET", "/admin/myclub/search"): self._handle_admin_mc_search,
            ("GET", "/admin/myclub/preview"): self._handle_admin_mc_preview,
            ("POST", "/admin/myclub/inbox/send"): self._handle_admin_mc_inbox_send,
            ("POST", "/admin/myclub/news/create"): self._handle_admin_mc_news_create,
            ("POST", "/admin/myclub/news/toggle"): self._handle_admin_mc_news_toggle,
            ("POST", "/admin/myclub/news/delete"): self._handle_admin_mc_news_delete,
            ("POST", "/admin/myclub/club/update"): self._handle_admin_mc_club_update,
        }

    def _parse_mc_agent_form(self, params: dict[str, str]) -> dict[str, Any]:
        data: dict[str, Any] = dict(params)
        if params.get("_form_submit") == "1":
            data["enabled"] = params.get("enabled", "0")
        return data

    def _handle_admin_mc_agent_create(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        ok, res = self.db.create_myclub_custom_agent(self._parse_mc_agent_form(params))
        if ok:
            return self._redirect(f"/admin?msg={urllib.parse.quote_plus(f'Created Special Agent #{res}')}")
        return self._redirect(f"/admin?err={urllib.parse.quote_plus(str(res))}")

    def _handle_admin_mc_agent_update(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        try:
            aid = int(params.get("agent_id", "0") or "0")
        except ValueError:
            aid = 0
        ok, msg = self.db.update_myclub_custom_agent(aid, self._parse_mc_agent_form(params))
        key = "msg" if ok else "err"
        return self._redirect(f"/admin?{key}={urllib.parse.quote_plus(msg)}")

    def _handle_admin_mc_agent_delete(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        try:
            aid = int(params.get("agent_id", "0") or "0")
        except ValueError:
            aid = 0
        if self.db.delete_myclub_custom_agent(aid):
            return self._redirect(f"/admin?msg={urllib.parse.quote_plus(f'Deleted Special Agent #{aid}')}")
        return self._redirect("/admin?err=Special+Agent+not+found")

    def _handle_admin_mc_topup(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        try:
            pid = int(params.get("pid", "0") or "0")
            d_gp = int(params.get("delta_gp", "0") or "0")
            d_coins = int(params.get("delta_coins", "0") or "0")
        except ValueError:
            return self._redirect("/admin?err=Invalid+top-up+numbers")
        if pid <= 0:
            return self._redirect("/admin?err=Select+a+myClub+profile")
        ok, res = self.db.apply_myclub_currency_delta(pid, delta_gp=d_gp, delta_coins=d_coins, reason="admin_topup")
        if ok and isinstance(res, dict):
            txt = f"Granted +{d_gp:,} GP / +{d_coins:,} Coins to Club #{pid} (now {res['gp']:,} GP / {res['pes_point']:,} Coins)"
            return self._redirect(f"/admin?msg={urllib.parse.quote_plus(txt)}")
        return self._redirect(f"/admin?err={urllib.parse.quote_plus(str(res))}")

    def _handle_admin_mc_rescan(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        pes_dir = getattr(getattr(self, "cfg", None), "pes_game_dir", "") or None
        st = activate_local_cpk_catalog(pes_dir)
        txt = f"Active DB: {st['source']} ({st['player_count']:,} players, {st['club_count']} clubs)"
        return self._redirect(f"/admin?msg={urllib.parse.quote_plus(txt)}")

    def _handle_admin_mc_search(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        kind = str(params.get("kind") or "players").strip().lower()
        q = str(params.get("q") or "").strip()
        try:
            limit = max(1, min(100, int(params.get("limit") or "30")))
        except ValueError:
            limit = 30
        if kind == "teams":
            items = list_catalog_teams(q, limit=limit)
        elif kind == "nations":
            items = list_catalog_nations(q, limit=limit)
        else:
            raw_r = str(params.get("rarity") or "").strip()
            rarity = int(raw_r) if raw_r.isdigit() else None
            raw_t = str(params.get("team_id") or "0").strip()
            team_id = int(raw_t) if raw_t.isdigit() else 0
            pos = str(params.get("pos") or "").strip()
            items = search_catalog_players(q, rarity=rarity, team_id=team_id, pos_group=pos, limit=limit)
        return 200, "application/json; charset=utf-8", json.dumps({"items": items}).encode("utf-8")

    def _handle_admin_mc_preview(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        try:
            min_r = max(0, min(4, int(params.get("min_rarity") or "0")))
            max_r = max(min_r, min(4, int(params.get("max_rarity") or "4")))
            nation_id = max(0, int(params.get("nation_id") or "0"))
        except ValueError:
            min_r, max_r, nation_id = 0, 4, 0
        spec = {
            "pos_filter": str(params.get("pos_filter") or ""),
            "min_rarity": min_r,
            "max_rarity": max_r,
            "league_filter": str(params.get("league_filter") or ""),
            "team_ids": str(params.get("team_ids") or ""),
            "nation_id": nation_id,
            "player_ids": str(params.get("player_ids") or ""),
        }
        pool = filter_players_for_agent(spec)
        rt, cnts = compute_rate_info(pool)
        top = sorted(pool, key=lambda p: (p.rarity, p.ovr, -p.gameplayer_id), reverse=True)[:12]
        payload = {
            "total": len(pool),
            "counts": cnts,
            "pcts": [round(r / 1000.0, 1) for r in rt],
            "sample": [get_player_summary(p.gameplayer_id) for p in top],
        }
        return 200, "application/json; charset=utf-8", json.dumps(payload).encode("utf-8")

    def _handle_admin_mc_inbox_send(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        try:
            amt = int(params.get("amount") or "1")
        except ValueError:
            return self._redirect("/admin?err=Invalid+Inbox+amount")
        ok, res = self.db.send_myclub_inbox_gift(
            params.get("pid", "all"),
            title=str(params.get("title") or ""),
            item_type=str(params.get("item_type") or "GP"),
            amount=amt,
            extra=params,
        )
        if ok and isinstance(res, list):
            return self._redirect(f"/admin?msg={urllib.parse.quote_plus(f'Sent Inbox gift to {len(res)} club(s)')}")
        return self._redirect(f"/admin?err={urllib.parse.quote_plus(str(res))}")

    def _handle_admin_mc_news_create(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        ok, res = self.db.create_myclub_custom_news(params)
        if ok:
            return self._redirect(f"/admin?msg={urllib.parse.quote_plus(f'Published myClub news #{res}')}")
        return self._redirect(f"/admin?err={urllib.parse.quote_plus(str(res))}")

    def _handle_admin_mc_news_toggle(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        try:
            aid = int(params.get("announce_id") or "0")
        except ValueError:
            aid = 0
        ok, msg = self.db.update_myclub_custom_news(aid, {"enabled": params.get("enabled", "1")})
        key = "msg" if ok else "err"
        return self._redirect(f"/admin?{key}={urllib.parse.quote_plus(msg)}")

    def _handle_admin_mc_news_delete(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        try:
            aid = int(params.get("announce_id") or "0")
        except ValueError:
            aid = 0
        if self.db.delete_myclub_custom_news(aid):
            return self._redirect(f"/admin?msg={urllib.parse.quote_plus(f'Deleted myClub news #{aid}')}")
        return self._redirect("/admin?err=myClub+news+not+found")

    def _handle_admin_mc_club_update(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        try:
            pid = int(params.get("pid") or "0")
            raw_tid = str(params.get("base_team_id") or "").strip()
            base_tid = int(raw_tid) if raw_tid else None
        except ValueError:
            return self._redirect("/admin?err=Invalid+club+ID")
        name = str(params.get("team_name") or "").strip() or None
        short = str(params.get("team_name_short") or "").strip() or None
        ok, res = self.db.update_myclub_club_profile(pid, team_name=name, team_name_short=short, base_team_id=base_tid)
        if ok and isinstance(res, dict):
            txt = f"Updated Club #{pid}: {res['team_name']} ({res['team_name_short']}, {res['base_team_name']})"
            return self._redirect(f"/admin?msg={urllib.parse.quote_plus(txt)}")
        return self._redirect(f"/admin?err={urllib.parse.quote_plus(str(res))}")
