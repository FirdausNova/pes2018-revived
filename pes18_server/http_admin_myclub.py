"""HTTP /admin endpoints for myClub Special Agent CRUD, GP/Coins Top-Up, and CPK Rescan."""

from __future__ import annotations

import urllib.parse
from typing import Any

from .myclub_store.recruit_catalog import activate_local_cpk_catalog


class AdminMyClubHttpMixin:
    """Admin endpoints for myClub Special Agents & local CPK catalog rescans."""

    def _admin_myclub_routes(self) -> dict[tuple[str, str], Any]:
        return {
            ("POST", "/admin/myclub/agent/create"): self._handle_admin_mc_agent_create,
            ("POST", "/admin/myclub/agent/update"): self._handle_admin_mc_agent_update,
            ("POST", "/admin/myclub/agent/delete"): self._handle_admin_mc_agent_delete,
            ("POST", "/admin/myclub/topup"): self._handle_admin_mc_topup,
            ("POST", "/admin/myclub/rescan"): self._handle_admin_mc_rescan,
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
        txt = f"Active DB: {st['source']} ({st['player_count']:,} players)"
        return self._redirect(f"/admin?msg={urllib.parse.quote_plus(txt)}")
