"""HTTP routes (Admin UI + JSON REST API) for LiveUpdate Weekly Condition (A-E Form) authoring."""

from __future__ import annotations

import asyncio
import json
import urllib.parse
from typing import Any

from ..store.dlc_store import DlcStore
from ..store.liveform_store import LiveFormStore
from ..weekly_scheduler import WeeklyLiveUpdateScheduler


def _json_resp(status: int, payload: dict[str, Any]) -> tuple[int, str, bytes]:
    return status, "application/json; charset=utf-8", json.dumps(payload, ensure_ascii=False).encode("utf-8")


class LiveFormHttpMixin:
    """Admin + REST API routes for managing PlayerWeekly.bin / TeamWeekly.bin A-E conditions."""

    dlc_store: DlcStore
    liveform_store: LiveFormStore
    weekly_scheduler: WeeklyLiveUpdateScheduler

    def _liveform_exact_routes(self) -> dict[tuple[str, str], Any]:
        return {
            ("POST", "/admin/liveform/set_player"): self._admin_liveform_set_player,
            ("POST", "/admin/liveform/set_club"): self._admin_liveform_set_club,
            ("POST", "/admin/liveform/remove"): self._admin_liveform_remove,
            ("POST", "/admin/liveform/simulate"): self._admin_liveform_simulate,
            ("POST", "/admin/liveform/clear"): self._admin_liveform_clear,
            ("POST", "/admin/liveform/publish"): self._admin_liveform_publish,
            ("POST", "/admin/liveform/auto/toggle"): self._admin_liveform_auto_toggle,
            ("GET", "/api/liveupdate/forms"): self._api_liveform_list,
            ("POST", "/api/liveupdate/forms/set"): self._api_liveform_set,
            ("POST", "/api/liveupdate/forms/simulate"): self._api_liveform_simulate,
            ("POST", "/api/liveupdate/forms/clear"): self._api_liveform_clear,
            ("POST", "/api/liveupdate/forms/publish"): self._api_liveform_publish,
        }

    def _admin_liveform_auto_toggle(self, params: dict[str, Any]) -> tuple[int, str, bytes]:
        enabled = str(params.get("enabled") or "0").strip().lower() in ("1", "true", "yes", "on")
        self.weekly_scheduler.set_enabled(enabled)
        msg = (
            "Auto weekly LiveUpdate enabled (every Thu 08:00 UTC / 15.00 WIB)"
            if enabled
            else "Auto weekly LiveUpdate disabled"
        )
        return self._redirect(f"/admin?msg={urllib.parse.quote_plus(msg)}#liveupdate")

    async def _try_handle_liveform_auto(
        self,
        method: str,
        target: str,
        reader: asyncio.StreamReader,
        content_len: int,
        writer: asyncio.StreamWriter,
    ) -> bool:
        path = urllib.parse.urlsplit(target).path
        if method != "POST" or path != "/admin/liveform/auto/run_now":
            return False
        if content_len > 0:
            await asyncio.wait_for(reader.readexactly(content_len), timeout=15.0)
        ok, msg, _meta = await self.weekly_scheduler.run_now()
        key = "msg" if ok else "err"
        status, ctype, resp_body = self._redirect(f"/admin?{key}={urllib.parse.quote_plus(msg)}#liveupdate")  # type: ignore[attr-defined]
        await self._send_response(writer, status, ctype, resp_body)  # type: ignore[attr-defined]
        return True

    def _admin_liveform_set_player(self, params: dict[str, Any]) -> tuple[int, str, bytes]:
        try:
            pid = int(params.get("player_id") or 0)
        except (TypeError, ValueError):
            pid = 0
        ok, msg = self.liveform_store.set_player_form(pid, str(params.get("condition") or "A"))
        key = "msg" if ok else "err"
        return self._redirect(f"/admin?{key}={urllib.parse.quote_plus(msg)}")

    def _admin_liveform_set_club(self, params: dict[str, Any]) -> tuple[int, str, bytes]:
        try:
            tid = int(params.get("team_id") or 0)
        except (TypeError, ValueError):
            tid = 0
        ok, msg = self.liveform_store.set_club_form(tid, str(params.get("condition") or "A"))
        key = "msg" if ok else "err"
        return self._redirect(f"/admin?{key}={urllib.parse.quote_plus(msg)}")

    def _admin_liveform_remove(self, params: dict[str, Any]) -> tuple[int, str, bytes]:
        try:
            pid = int(params.get("player_id") or 0)
        except (TypeError, ValueError):
            pid = 0
        removed = self.liveform_store.remove_player_form(pid)
        msg = f"Removed player #{pid} from weekly forms" if removed else "Player not found"
        return self._redirect(f"/admin?msg={urllib.parse.quote_plus(msg)}")

    def _admin_liveform_simulate(self, params: dict[str, Any]) -> tuple[int, str, bytes]:
        try:
            limit = int(params.get("limit") or 200)
        except (TypeError, ValueError):
            limit = 200
        ok, msg = self.liveform_store.simulate(limit=limit)
        key = "msg" if ok else "err"
        return self._redirect(f"/admin?{key}={urllib.parse.quote_plus(msg)}")

    def _admin_liveform_clear(self, _params: dict[str, Any]) -> tuple[int, str, bytes]:
        self.liveform_store.clear()
        return self._redirect("/admin?msg=Cleared+all+weekly+form+ratings")

    def _admin_liveform_publish(self, params: dict[str, Any]) -> tuple[int, str, bytes]:
        raw_v = str(params.get("version") or "").strip()
        ver = int(raw_v) if raw_v.isdigit() and int(raw_v) > 0 else None
        ok, msg, _meta = self.liveform_store.publish_liveupdate(self.dlc_store, version=ver)
        key = "msg" if ok else "err"
        return self._redirect(f"/admin?{key}={urllib.parse.quote_plus(msg)}")

    def _api_liveform_list(self, _params: dict[str, Any]) -> tuple[int, str, bytes]:
        return _json_resp(200, {"ok": True, **self.liveform_store.summary()})

    def _api_liveform_set(self, params: dict[str, Any]) -> tuple[int, str, bytes]:
        cond = str(params.get("condition") or "").strip()
        if not cond:
            return _json_resp(400, {"ok": False, "error": "condition (A..E) is required"})
        if params.get("team_id"):
            try:
                tid = int(params["team_id"])
            except (TypeError, ValueError):
                return _json_resp(400, {"ok": False, "error": "Invalid team_id"})
            inc = str(params.get("include_players", "1")).strip().lower() not in ("0", "false", "no")
            ok, msg = self.liveform_store.set_club_form(tid, cond, include_players=inc)
            return _json_resp(200 if ok else 400, {"ok": ok, "message": msg})
        try:
            pid = int(params.get("player_id") or 0)
        except (TypeError, ValueError):
            return _json_resp(400, {"ok": False, "error": "Invalid player_id"})
        ok, msg = self.liveform_store.set_player_form(pid, cond)
        return _json_resp(200 if ok else 400, {"ok": ok, "message": msg})

    def _api_liveform_simulate(self, params: dict[str, Any]) -> tuple[int, str, bytes]:
        try:
            limit = int(params.get("limit") or 200)
            seed = int(params["seed"]) if params.get("seed") not in (None, "") else None
        except (TypeError, ValueError):
            return _json_resp(400, {"ok": False, "error": "Invalid limit or seed"})
        ok, msg = self.liveform_store.simulate(limit=limit, seed=seed)
        return _json_resp(200 if ok else 400, {"ok": ok, "message": msg, "counts": self.liveform_store.summary()["counts"]})

    def _api_liveform_clear(self, _params: dict[str, Any]) -> tuple[int, str, bytes]:
        self.liveform_store.clear()
        return _json_resp(200, {"ok": True, "message": "Cleared all weekly form ratings"})

    def _api_liveform_publish(self, params: dict[str, Any]) -> tuple[int, str, bytes]:
        try:
            ver = int(params["version"]) if params.get("version") not in (None, "") else None
        except (TypeError, ValueError):
            return _json_resp(400, {"ok": False, "error": "Invalid version"})
        ok, msg, meta = self.liveform_store.publish_liveupdate(self.dlc_store, version=ver)
        return _json_resp(200 if ok else 400, {"ok": ok, "message": msg, "liveupdate": meta})
