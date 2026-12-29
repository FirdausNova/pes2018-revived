"""HTTP admin endpoints for sessions, custom cup CRUD, asset uploads, and Playoff test triggers."""

from __future__ import annotations

import json
import urllib.parse
from pathlib import Path
from typing import Any

from ..admin.admin_ui import render_admin_page
from ..database import Database
from .http_security import validate_png_image

_STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
_ADMIN_ASSETS: dict[str, tuple[str, str, str]] = {
    "/admin/assets/admin.css": ("admin.css", "text/css; charset=utf-8", "public, max-age=300"),
    "/admin/assets/admin.js": ("admin.js", "application/javascript; charset=utf-8", "public, max-age=300"),
    "/admin/assets/admin_i18n.js": ("admin_i18n.js", "application/javascript; charset=utf-8", "public, max-age=300"),
    "/admin/assets/barlow-body.woff2": ("barlow-body.woff2", "font/woff2", "public, max-age=86400"),
    "/admin/assets/barlow-display.woff2": ("barlow-display.woff2", "font/woff2", "public, max-age=86400"),
}


class AdminHttpHandlersMixin:
    """Admin panel HTTP handlers mixed into Pes18HttpServer.

    Expects on `self`:
      - `self.db`: Database
      - `self.tcp_server`: Pes18TcpServer | None
      - `self._redirect(location)`
    """

    db: Database
    tcp_server: Any | None

    def _admin_exact_routes(self) -> dict[tuple[str, str], Any]:
        routes: dict[tuple[str, str], Any] = {
            ("GET", "/admin"): self._handle_admin_page,
            ("GET", "/admin/"): self._handle_admin_page,
            ("POST", "/admin/logout"): self._handle_admin_logout,
            ("POST", "/admin/new_account"): self._handle_admin_new_account,
            ("POST", "/admin/switch"): self._handle_admin_switch,
            ("POST", "/admin/account/steam_link"): self._handle_admin_steam_link,
            ("POST", "/admin/account/launcher_unlink"): self._handle_admin_launcher_unlink,
            ("POST", "/admin/account/role"): self._handle_admin_account_role,
            ("POST", "/admin/account/password_reset"): self._handle_admin_password_reset,
            ("POST", "/admin/account/avatar_delete"): self._handle_admin_avatar_delete,
            ("POST", "/admin/delete_banner"): self._handle_admin_delete_banner,
            ("POST", "/admin/cup/create"): self._handle_admin_cup_create,
            ("POST", "/admin/cup/update"): self._handle_admin_cup_update,
            ("POST", "/admin/cup/delete"): self._handle_admin_cup_delete,
            ("POST", "/admin/cup/reset_timer"): self._handle_admin_cup_reset_timer,
            ("POST", "/admin/cup/playoff"): self._handle_admin_cup_playoff,
            ("POST", "/admin/dlc/toggle"): self._handle_admin_dlc_toggle,
            ("POST", "/admin/dlc/delete"): self._handle_admin_dlc_delete,
            ("POST", "/admin/info/create"): self._handle_admin_info_create,
            ("POST", "/admin/info/update"): self._handle_admin_info_update,
            ("POST", "/admin/info/delete"): self._handle_admin_info_delete,
            ("POST", "/admin/eula/save"): self._handle_admin_eula_save,
        }
        for asset_path in _ADMIN_ASSETS:
            routes[("GET", asset_path)] = self._make_admin_asset_handler(asset_path)
        return routes

    def _make_admin_asset_handler(self, asset_path: str) -> Any:
        fname, ctype, cache_ctl = _ADMIN_ASSETS[asset_path]

        def _handler(_params: dict[str, str]) -> tuple[int, str, bytes]:
            file_path = _STATIC_DIR / fname
            if not file_path.is_file():
                return 404, "text/plain; charset=utf-8", b"Asset Not Found"
            return 200, f"{ctype}\r\nCache-Control: {cache_ctl}", file_path.read_bytes()

        return _handler

    def _handle_admin_page(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        sessions = self.tcp_server.list_active_sessions() if self.tcp_server else []
        dlc_meta = self.dlc_store.get_liveupdate_meta() if hasattr(self, "dlc_store") else None
        liveform_summary = self.liveform_store.summary() if hasattr(self, "liveform_store") else None
        weekly_auto_status = self.weekly_scheduler.status() if hasattr(self, "weekly_scheduler") else None
        live_fname = str(dlc_meta["filename"]) if dlc_meta and dlc_meta.get("filename") else ""
        patch_summary = (
            self.patch_catalog.list_summary(liveupdate_filename=live_fname)
            if hasattr(self, "patch_catalog")
            else None
        )
        pub_host = getattr(getattr(self, "cfg", None), "public_host", "127.0.0.1")
        page = render_admin_page(
            self.db,
            sessions,
            notice=params.get("msg", ""),
            error=params.get("err", ""),
            dlc_meta=dlc_meta,
            public_host=pub_host,
            liveform_summary=liveform_summary,
            patch_summary=patch_summary,
            weekly_auto_status=weekly_auto_status,
        )
        return 200, "text/html; charset=utf-8", page.encode("utf-8")

    def _parse_cup_form(self, params: dict[str, str]) -> dict[str, Any]:
        is_browser_form = params.get("_form_submit") == "1"
        data: dict[str, Any] = dict(params)
        if is_browser_form:
            for yn_key in (
                "use_club",
                "use_national",
                "is_equalization",
                "is_e_sports",
                "is_coach_mode",
                "is_random_selection",
            ):
                data[yn_key] = params.get(yn_key, "NO")
            data["enabled"] = params.get("enabled", "0")
        return data

    def _handle_admin_cup_create(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        ok, res = self.db.create_competition(self._parse_cup_form(params))
        if ok:
            msg = urllib.parse.quote_plus(f"Created custom cup #{res}")
            return self._redirect(f"/admin?msg={msg}")
        err = urllib.parse.quote_plus(str(res))
        return self._redirect(f"/admin?err={err}")

    def _handle_admin_cup_update(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        try:
            cid = int(params.get("compe_id", "0") or "0")
        except ValueError:
            cid = 0
        ok, msg_text = self.db.update_competition(cid, self._parse_cup_form(params))
        if ok:
            return self._redirect(f"/admin?msg={urllib.parse.quote_plus(msg_text)}")
        return self._redirect(f"/admin?err={urllib.parse.quote_plus(msg_text)}")

    def _handle_admin_cup_delete(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        try:
            cid = int(params.get("compe_id", "0") or "0")
        except ValueError:
            cid = 0
        removed = self.db.delete_competition(cid)
        if removed:
            return self._redirect(f"/admin?msg={urllib.parse.quote_plus(f'Deleted cup #{cid}')}")
        return self._redirect("/admin?err=Competition+not+found")

    def _handle_admin_cup_reset_timer(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        try:
            cid = int(params.get("compe_id", "0") or "0")
        except ValueError:
            cid = 0
        ok = self.db.reset_competition_timer(cid)
        if ok:
            return self._redirect(f"/admin?msg={urllib.parse.quote_plus(f'Reset countdown timer for cup #{cid}')}")
        return self._redirect("/admin?err=Competition+not+found")

    def _handle_admin_cup_playoff(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        """Test-only endpoint to transition a cup into Knockout Playoff or back to Qualifier."""
        try:
            cid = int(params.get("compe_id", "0") or "0")
        except ValueError:
            cid = 0
        action = str(params.get("action", "start") or "start").strip().lower()
        if action == "reset":
            ok = self.db.reset_competition_playoff(cid)
            if ok:
                msg = urllib.parse.quote_plus(f"[Test Only] Reset cup #{cid} back to Qualifier phase")
                return self._redirect(f"/admin?msg={msg}")
            return self._redirect("/admin?err=Competition+not+found")
        ok, res = self.db.start_competition_playoff(cid)
        if not ok:
            return self._redirect(f"/admin?err={urllib.parse.quote_plus(str(res))}")
        assert isinstance(res, dict)
        notified = 0
        if self.tcp_server is not None:
            notified = self.tcp_server.dispatcher.broadcast_playoff_started(cid)
            self.tcp_server.flush_all_pushes()
            self.tcp_server.schedule_playoff_match_start(cid, delay_sec=15.0)
        msg = urllib.parse.quote_plus(
            f"[Test Only] Started Playoff for cup #{cid} ({res['match_count']}, notified {notified} players)"
        )
        return self._redirect(f"/admin?msg={msg}")

    def _handle_admin_logout(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        kicked = self.tcp_server.kick_all_sessions() if self.tcp_server else 0
        return self._redirect(f"/admin?msg=Logged+out+({kicked}+session+disconnected)")

    def _handle_admin_new_account(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        kicked = self.tcp_server.kick_all_sessions() if self.tcp_server else 0
        self.db.prepare_new_account_on_next_login()
        return self._redirect(
            f"/admin?msg=Logged+out+({kicked})+and+armed+New+Account+creation+for+next+login"
        )

    def _handle_admin_switch(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        acc_id = int(params.get("account_id", "0") or "0")
        ok = self.db.switch_active_account(acc_id)
        kicked = self.tcp_server.kick_all_sessions() if self.tcp_server else 0
        msg = f"Switched+to+account+{acc_id}+(disconnected+{kicked})" if ok else "Account+not+found"
        return self._redirect(f"/admin?msg={msg}")

    def _handle_admin_steam_link(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        try:
            acc_id = int(params.get("account_id", "0") or "0")
        except ValueError:
            acc_id = 0
        steam_id = str(params.get("steam_id", "") or "").strip()
        force = str(params.get("force_relink", "0") or "0").strip().lower() in ("1", "true", "yes", "on")
        ok, msg, _ = self.db.admin_set_account_steam_id(acc_id, steam_id, force_relink=force)
        key = "msg" if ok else "err"
        return self._redirect(f"/admin?{key}={urllib.parse.quote_plus(msg)}")

    def _handle_admin_launcher_unlink(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        try:
            acc_id = int(params.get("account_id", "0") or "0")
        except ValueError:
            acc_id = 0
        ok, msg, _ = self.db.admin_unlink_launcher_id(acc_id)
        key = "msg" if ok else "err"
        return self._redirect(f"/admin?{key}={urllib.parse.quote_plus(msg)}")

    def _handle_admin_account_role(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        try:
            acc_id = int(params.get("account_id", "0") or "0")
        except ValueError:
            acc_id = 0
        role = str(params.get("role", "") or "").strip().lower()
        ok, msg = self.db.admin_set_account_role(acc_id, role)
        key = "msg" if ok else "err"
        return self._redirect(f"/admin?{key}={urllib.parse.quote_plus(msg)}")

    def _handle_admin_password_reset(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        try:
            acc_id = int(params.get("account_id", "0") or "0")
        except ValueError:
            acc_id = 0
        ok, msg = self.db.admin_reset_account_password(acc_id)
        key = "msg" if ok else "err"
        return self._redirect(f"/admin?{key}={urllib.parse.quote_plus(msg)}")

    def _handle_admin_avatar_delete(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        try:
            acc_id = int(params.get("account_id", "0") or "0")
        except ValueError:
            acc_id = 0
        avatars_dir = str(getattr(getattr(self, "cfg", None), "avatars_dir", "data/avatars") or "data/avatars")
        ok, msg = self.db.delete_profile_avatar(acc_id, avatars_dir)
        key = "msg" if ok else "err"
        return self._redirect(f"/admin?{key}={urllib.parse.quote_plus(msg)}")

    def _handle_admin_upload_banner(
        self, params: dict[str, str], body: bytes
    ) -> tuple[int, str, bytes]:
        try:
            compe_id = int(params.get("compe_id", "0") or "0")
        except ValueError:
            compe_id = 0
        kind = params.get("kind", "banner")
        valid_png, png_msg = validate_png_image(body)
        if not valid_png:
            return 400, "application/json", json.dumps({"ok": False, "message": png_msg}).encode("utf-8")
        ok, info = self.db.set_competition_asset(compe_id, kind, body)
        status = 200 if ok else 400
        return status, "application/json", json.dumps({"ok": ok, "message": info}).encode("utf-8")

    def _handle_admin_delete_banner(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        compe_id = int(params.get("compe_id", "0") or "0")
        kind = params.get("kind", "banner")
        removed = self.db.delete_competition_asset(compe_id, kind)
        msg = f"Reset+{kind}+for+competition+{compe_id}+to+default" if removed else "No+custom+asset+to+reset"
        return self._redirect(f"/admin?msg={msg}")

    def _handle_admin_dlc_upload(
        self, params: dict[str, str], body: bytes
    ) -> tuple[int, str, bytes]:
        fname = params.get("filename", "LIVE00000000.cpk")
        try:
            ver = int(params.get("version", "100") or "100")
        except ValueError:
            ver = 0
        ok, info = self.dlc_store.save_liveupdate(fname, body, dlc_version=ver, enabled=True)
        status = 200 if ok else 400
        return status, "application/json", json.dumps({"ok": ok, "message": info}).encode("utf-8")

    def _handle_admin_dlc_toggle(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        enabled = params.get("enabled", "1") == "1"
        ok, info = self.dlc_store.set_enabled(enabled)
        key = "msg" if ok else "err"
        return self._redirect(f"/admin?{key}={urllib.parse.quote_plus(info)}")

    def _handle_admin_dlc_delete(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        removed = self.dlc_store.delete_liveupdate()
        msg = "Deleted+LiveUpdate+CPK" if removed else "No+LiveUpdate+CPK+to+delete"
        return self._redirect(f"/admin?msg={msg}")

    def _parse_info_form(self, params: dict[str, str]) -> dict[str, Any]:
        data: dict[str, Any] = dict(params)
        if params.get("_form_submit") == "1":
            data["enabled"] = params.get("enabled", "0")
        return data

    def _handle_admin_info_create(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        ok, res = self.db.create_announcement(self._parse_info_form(params))
        if ok:
            return self._redirect(f"/admin?msg={urllib.parse.quote_plus(f'Published announcement #{res}')}")
        return self._redirect(f"/admin?err={urllib.parse.quote_plus(str(res))}")

    def _handle_admin_info_update(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        try:
            aid = int(params.get("announce_id", "0") or "0")
        except ValueError:
            aid = 0
        ok, info = self.db.update_announcement(aid, self._parse_info_form(params))
        key = "msg" if ok else "err"
        return self._redirect(f"/admin?{key}={urllib.parse.quote_plus(info)}")

    def _handle_admin_info_delete(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        try:
            aid = int(params.get("announce_id", "0") or "0")
        except ValueError:
            aid = 0
        removed = self.db.delete_announcement(aid)
        if removed:
            return self._redirect(f"/admin?msg={urllib.parse.quote_plus(f'Deleted announcement #{aid}')}")
        return self._redirect("/admin?err=Announcement+not+found")

    def _handle_admin_eula_save(self, params: dict[str, str]) -> tuple[int, str, bytes]:
        doc_type = str(params.get("doc_type", "pes") or "pes")
        content = "" if params.get("reset") == "1" else str(params.get("content") or "")
        ok, info = self.db.set_eula_document(doc_type, content)
        key = "msg" if ok else "err"
        return self._redirect(f"/admin?{key}={urllib.parse.quote_plus(info)}")
