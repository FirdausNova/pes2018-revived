"""Row rendering helpers for the PES 2018 Revived Admin Panel (cups, accounts, playoff test controls)."""

from __future__ import annotations

import html
import json
import urllib.parse
from typing import Any

from ..store.avatar_store import avatar_asset_url


def format_mmss(seconds: int) -> str:
    s = max(0, int(seconds))
    return f"{s // 60:02d}:{s % 60:02d}"


def cup_editor_payload(c: dict[str, Any]) -> dict[str, Any]:
    return {
        "compe_id": int(c["compe_id"]),
        "compe_name": c["compe_name"],
        "compe_mode": c["compe_mode"],
        "compe_kind": c["compe_kind"],
        "compe_license": c["compe_license"],
        "category": c["category"],
        "use_club": c["use_club"],
        "use_national": c["use_national"],
        "gametime_pre": c["gametime_pre"],
        "gametime_playoff": c["gametime_playoff"],
        "gametime_final": c["gametime_final"],
        "condition": c["condition"],
        "player_capacity": c["player_capacity"],
        "duration_minutes": c["duration_minutes"],
        "is_coach_mode": c["is_coach_mode"],
        "is_random_selection": c["is_random_selection"],
        "is_e_sports": c["is_e_sports"],
        "is_equalization": c["is_equalization"],
        "enabled": c["enabled"],
    }


def _render_account_auth_cell(acc_id: int, uname: str, a: dict[str, Any], unlink_args: str) -> str:
    role = str(a.get("role") or "player").lower()
    has_pw = bool(a.get("has_password"))
    role_badge = "<span class='badge lime'>ADMIN</span>" if role == "admin" else "<span class='badge gray'>PLAYER</span>"
    pw_badge = "<span class='badge green'>Password</span>" if has_pw else "<span class='badge gray'>No Password</span>"
    next_role = "player" if role == "admin" else "admin"
    role_label = "Cabut Admin" if role == "admin" else "Jadikan Admin"
    role_i18n = "btn.demote_admin" if role == "admin" else "btn.promote_admin"
    role_cls = "sm warn" if role == "admin" else "sm"
    role_confirm = html.escape(f"Ubah role akun #{acc_id} ({uname}) menjadi {next_role}?")
    role_args = html.escape(json.dumps({"id": acc_id, "name": uname, "role": next_role}))
    role_form = (
        f"<form method='POST' action='/admin/account/role' class='inline-form' "
        f"data-confirm='{role_confirm}' data-i18n-confirm='confirm.set_role' data-i18n-args='{role_args}'>"
        f"<input type='hidden' name='account_id' value='{acc_id}'>"
        f"<input type='hidden' name='role' value='{next_role}'>"
        f"<button type='submit' class='{role_cls}' data-i18n='{role_i18n}'>{role_label}</button></form>"
    )
    reset_pw_confirm = html.escape(
        f"Reset kata sandi akun #{acc_id} ({uname}) dan cabut semua sesi aktif? "
        f"Pemain harus membuat kata sandi baru lewat launcher."
    )
    reset_pw_form = (
        f"<form method='POST' action='/admin/account/password_reset' class='inline-form' "
        f"data-confirm='{reset_pw_confirm}' data-i18n-confirm='confirm.reset_password' data-i18n-args='{unlink_args}'>"
        f"<input type='hidden' name='account_id' value='{acc_id}'>"
        f"<button type='submit' class='sm danger' data-i18n='btn.reset_password'>Reset Password</button></form>"
        if has_pw
        else ""
    )
    return f"<div class='row'>{role_badge} {pw_badge}</div><div class='row mt-xs'>{role_form}{reset_pw_form}</div>"


def _render_account_avatar_cell(acc_id: int, uname: str, a: dict[str, Any], unlink_args: str) -> str:
    game_av = f"In-game: {a['avatar_data_size']}B" if a.get("avatar_data_size") else "In-game: None"
    pp_url = avatar_asset_url(str(a.get("profile_avatar_file") or ""))
    if not pp_url:
        return f"<div class='muted'>{html.escape(game_av)}</div>"
    del_confirm = html.escape(f"Hapus foto profil (PP) akun #{acc_id} ({uname})?")
    return (
        f"<div class='row'>"
        f"<img src='{html.escape(pp_url)}' class='avatar-thumb' alt='PP'>"
        f"<form method='POST' action='/admin/account/avatar_delete' class='inline-form' "
        f"data-confirm='{del_confirm}' data-i18n-confirm='confirm.delete_pp' data-i18n-args='{unlink_args}'>"
        f"<input type='hidden' name='account_id' value='{acc_id}'>"
        f"<button type='submit' class='sm danger' data-i18n='btn.delete_pp'>Hapus PP</button></form></div>"
        f"<div class='muted mt-xs'>{html.escape(game_av)}</div>"
    )


def render_account_rows(accounts: list[dict[str, Any]]) -> str:
    rows: list[str] = []
    for a in accounts:
        acc_id = int(a["account_id"])
        uname = str(a["username"])
        badge = " <span class='badge green'>ACTIVE</span>" if a["is_active"] else ""
        sid = str(a.get("steam_id") or "")
        sid_esc = html.escape(sid)
        unlink_confirm = html.escape(f"Putuskan tautan SteamID64 dari akun #{acc_id} ({uname})?")
        unlink_args = html.escape(json.dumps({"id": acc_id, "name": uname}))
        unlink_btn = (
            f"<form method='POST' action='/admin/account/steam_link' class='inline-form' "
            f"data-confirm='{unlink_confirm}' data-i18n-confirm='confirm.unlink_steam' data-i18n-args='{unlink_args}'>"
            f"<input type='hidden' name='account_id' value='{acc_id}'>"
            f"<input type='hidden' name='steam_id' value=''>"
            f"<button type='submit' class='sm danger'>Unlink</button></form>"
            if sid
            else ""
        )
        launcher_id = str(a.get("launcher_id") or "")
        launcher_row = ""
        if launcher_id:
            lunlink_confirm = html.escape(f"Putuskan tautan ID Pemain launcher dari akun #{acc_id} ({uname})?")
            launcher_row = (
                f"<div class='row mt-xs muted'>Launcher: <code>{html.escape(launcher_id)}</code> "
                f"<form method='POST' action='/admin/account/launcher_unlink' class='inline-form' "
                f"data-confirm='{lunlink_confirm}' data-i18n-confirm='confirm.unlink_launcher' data-i18n-args='{unlink_args}'>"
                f"<input type='hidden' name='account_id' value='{acc_id}'>"
                f"<button type='submit' class='sm danger'>Unlink</button></form></div>"
            )
        steam_cell = (
            f"<div class='steam-box'>"
            f"<form method='POST' action='/admin/account/steam_link' class='inline-form'>"
            f"<input type='hidden' name='account_id' value='{acc_id}'>"
            f"<input type='text' name='steam_id' value='{sid_esc}' placeholder='17-digit / 15-hex' class='w-md'>"
            f"<label class='row muted'><input type='checkbox' name='force_relink' value='1'>Force</label>"
            f"<button type='submit' class='sm'>Link</button></form>{unlink_btn}{launcher_row}</div>"
        )
        auth_cell = _render_account_auth_cell(acc_id, uname, a, unlink_args)
        avatar_cell = _render_account_avatar_cell(acc_id, uname, a, unlink_args)
        switch_confirm = html.escape(
            f"PERINGATAN: Aksi ini berlaku untuk SEMUA pemain! "
            f"Server akan mengganti akun aktif global ke akun #{acc_id} ({uname}) "
            f"dan memutus semua sesi yang sedang berjalan. Lanjutkan?"
        )
        rows.append(
            f"<tr><td><b>#{acc_id}</b>{badge}</td>"
            f"<td><b>{html.escape(uname)}</b></td>"
            f"<td>{steam_cell}</td>"
            f"<td>{html.escape(str(a['player_name'] or '(no player yet)'))}</td>"
            f"<td>{auth_cell}</td>"
            f"<td>{a['gp'] if a['gp'] is not None else '-'}</td>"
            f"<td>{avatar_cell}</td>"
            f"<td class='cell-actions'><form method='POST' action='/admin/switch' class='inline-form' "
            f"data-confirm='{switch_confirm}' data-i18n-confirm='confirm.use_account' data-i18n-args='{unlink_args}'>"
            f"<input type='hidden' name='account_id' value='{acc_id}'>"
            f"<button type='submit' class='sm danger' data-i18n='btn.use_account'>Use This Account</button></form></td></tr>"
        )
    return "".join(rows) or '<tr data-empty-row="1"><td colspan="8" class="muted" data-i18n="empty.accounts">Belum ada akun tersimpan.</td></tr>'


def _render_asset_cells(cid: int, c: dict[str, Any]) -> str:
    cells: list[str] = []
    for kind, endpoint in (("banner", "/pes18/banner"), ("logo", "/pes18/logo")):
        meta = c.get(kind)
        if meta:
            fn = html.escape(str(meta["filename"]))
            kb = meta["size"] / 1024.0
            reset_confirm = html.escape(f"Reset {kind} untuk kompetisi #{cid} ke bawaan PES 2018?")
            reset_args = html.escape(json.dumps({"id": cid, "kind": kind}))
            preview = (
                f"<div class='mb-sm'>"
                f"<img src='{endpoint}?fname={urllib.parse.quote(str(meta['filename']))}' class='preview-img' alt='{kind}'>"
                f"<span class='muted'>{fn} ({kb:.1f} KB)</span></div>"
                f"<form method='POST' action='/admin/delete_banner' class='inline-form' "
                f"data-confirm='{reset_confirm}' data-i18n-confirm='confirm.reset_asset' data-i18n-args='{reset_args}'>"
                f"<input type='hidden' name='compe_id' value='{cid}'>"
                f"<input type='hidden' name='kind' value='{kind}'>"
                f"<button type='submit' class='sm danger'>Reset</button></form>"
            )
        else:
            preview = "<div class='muted mb-sm'>Default PES 2018</div>"
        uploader = (
            f"<div class='form-bar mt-xs'>"
            f"<input type='file' accept='image/png' id='f_{cid}_{kind}' class='file-compact'>"
            f"<button type='button' class='primary sm' onclick=\"uploadAsset({cid},'{kind}')\">Upload</button>"
            f"</div>"
        )
        cells.append(f"<td class='asset-cell'>{preview}{uploader}</td>")
    return "".join(cells)


def _render_playoff_controls(cid: int, c: dict[str, Any]) -> tuple[str, str]:
    phase = str(c.get("playoff_phase") or "QUALIFIER")
    match_count = str(c.get("playoff_match_count") or "MATCH_1")
    if phase in ("PLAYOFF", "FINISHED"):
        badge = (
            f"<span class='badge warn'>PLAYOFF ({html.escape(match_count)})</span>"
            if phase == "PLAYOFF"
            else "<span class='badge purple'>FINISHED</span>"
        )
        confirm = html.escape(f"[Test Only] Kembalikan cup #{cid} ke fase Qualifier?")
        cargs = html.escape(json.dumps({"id": cid}))
        btn = (
            f"<form method='POST' action='/admin/cup/playoff' class='inline-form' "
            f"data-confirm='{confirm}' data-i18n-confirm='confirm.playoff_reset' data-i18n-args='{cargs}'>"
            f"<input type='hidden' name='compe_id' value='{cid}'>"
            f"<input type='hidden' name='action' value='reset'>"
            f"<button type='submit' class='sm' title='Testing only: restore Qualifier phase without altering cup catalog'>"
            f"Reset Qualifier [Test]</button></form>"
        )
    else:
        badge = "<span class='badge blue'>QUALIFIER</span>"
        confirm = html.escape(f"[Test Only] Mulai Knockout Playoff untuk cup #{cid} sekarang?")
        cargs = html.escape(json.dumps({"id": cid}))
        btn = (
            f"<form method='POST' action='/admin/cup/playoff' class='inline-form' "
            f"data-confirm='{confirm}' data-i18n-confirm='confirm.playoff_start' data-i18n-args='{cargs}'>"
            f"<input type='hidden' name='compe_id' value='{cid}'>"
            f"<input type='hidden' name='action' value='start'>"
            f"<button type='submit' class='warn sm' title='Testing only: immediately seed entered players into Knockout Playoff'>"
            f"Start Playoff [Test]</button></form>"
        )
    return badge, btn


def render_cup_row(c: dict[str, Any]) -> str:
    cid = int(c["compe_id"])
    cname = str(c["compe_name"])
    status_badge = "<span class='badge green'>LIVE</span>" if int(c["enabled"]) else "<span class='badge gray'>DISABLED</span>"
    phase_badge, playoff_btn = _render_playoff_controls(cid, c)
    teams_desc = " &amp; ".join(
        t for t, flag in (("Club", c["use_club"]), ("National", c["use_national"])) if flag == "YES"
    ) or "None"
    flags = [
        label
        for key, label in (
            ("is_equalization", "OVR Equalized"),
            ("is_e_sports", "eSports"),
            ("is_coach_mode", "Coach"),
            ("is_random_selection", "Random"),
        )
        if c[key] == "YES"
    ]
    flags_html = f"<div class='flags-note mt-xs'>{html.escape(', '.join(flags))}</div>" if flags else ""
    asset_cells = _render_asset_cells(cid, c)
    reset_confirm = html.escape(f"Reset countdown timer untuk cup #{cid} ({cname})?")
    del_confirm = html.escape(f"Hapus cup #{cid} ({cname}) secara permanen?")
    cup_args = html.escape(json.dumps({"id": cid, "name": cname}))
    return (
        f"<tr>"
        f"<td><b>#{cid} {html.escape(cname)}</b> {status_badge} {phase_badge}"
        f"<div class='muted mt-xs'>Mode: <code>{html.escape(str(c['compe_mode']))}</code> &middot; "
        f"Theme: <code>{html.escape(str(c['compe_kind']))}</code></div>"
        f"<div class='muted'>License: {html.escape(str(c['compe_license']))} &middot; Teams: {teams_desc} &middot; "
        f"Cond: {html.escape(str(c['condition']))}</div>{flags_html}</td>"
        f"<td><div class='muted'>Match: {html.escape(str(c['gametime_pre']))} / "
        f"{html.escape(str(c['gametime_playoff']))} / {html.escape(str(c['gametime_final']))}</div>"
        f"<div class='muted mt-xs'>Cycle: <b>{int(c['duration_minutes'])} min</b> &middot; "
        f"Left: <b>{format_mmss(int(c['remaining_seconds']))}</b></div>"
        f"<div class='muted mt-xs'>Players: <b>{int(c['player_num'])}/{int(c['player_capacity'])}</b></div></td>"
        f"{asset_cells}"
        f"<td><div class='action-stack'>"
        f"<button type='button' class='primary sm' onclick='editCup({cid})'>Edit</button>"
        f"<form method='POST' action='/admin/cup/reset_timer' class='inline-form' "
        f"data-confirm='{reset_confirm}' data-i18n-confirm='confirm.reset_timer' data-i18n-args='{cup_args}'>"
        f"<input type='hidden' name='compe_id' value='{cid}'>"
        f"<button type='submit' class='sm'>Reset Timer</button></form>"
        f"{playoff_btn}"
        f"<form method='POST' action='/admin/cup/delete' class='inline-form' "
        f"data-confirm='{del_confirm}' data-i18n-confirm='confirm.delete_cup' data-i18n-args='{cup_args}'>"
        f"<input type='hidden' name='compe_id' value='{cid}'>"
        f"<button type='submit' class='danger sm'>Delete</button></form>"
        f"</div></td></tr>"
    )
