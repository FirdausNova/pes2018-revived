"""Row rendering helpers for the PES 2018 Revived Admin Panel (cups, accounts, playoff test controls)."""

from __future__ import annotations

import html
import urllib.parse
from typing import Any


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


def render_account_rows(accounts: list[dict[str, Any]]) -> str:
    rows: list[str] = []
    for a in accounts:
        badge = "<span class='badge green'>ACTIVE</span>" if a["is_active"] else ""
        av = f"Yes ({a['avatar_data_size']}B)" if a["avatar_data_size"] else "None"
        sid = str(a.get("steam_id") or "")
        sid_esc = html.escape(sid)
        unlink_btn = (
            f"<form method='POST' action='/admin/account/steam_link' style='display:inline;margin-left:4px'>"
            f"<input type='hidden' name='account_id' value='{a['account_id']}'>"
            f"<input type='hidden' name='steam_id' value=''>"
            f"<button type='submit' class='sm danger'>Unlink</button></form>"
            if sid
            else ""
        )
        steam_cell = (
            f"<form method='POST' action='/admin/account/steam_link' style='display:inline'>"
            f"<input type='hidden' name='account_id' value='{a['account_id']}'>"
            f"<input type='text' name='steam_id' value='{sid_esc}' placeholder='17-digit or 15-hex' style='width:148px;font-size:12px'> "
            f"<label style='font-size:11px'><input type='checkbox' name='force_relink' value='1'>Force</label> "
            f"<button type='submit' class='sm'>Link</button></form>{unlink_btn}"
        )
        rows.append(
            f"<tr><td>{a['account_id']} {badge}</td>"
            f"<td>{html.escape(str(a['username']))}</td>"
            f"<td>{steam_cell}</td>"
            f"<td>{html.escape(str(a['player_name'] or '(no player yet)'))}</td>"
            f"<td>{a['gp'] if a['gp'] is not None else '-'}</td>"
            f"<td>{av}</td>"
            f"<td><form method='POST' action='/admin/switch' style='margin:0'>"
            f"<input type='hidden' name='account_id' value='{a['account_id']}'>"
            f"<button type='submit'>Use This Account</button></form></td></tr>"
        )
    return "".join(rows) or "<tr><td colspan='7'>No accounts yet</td></tr>"


def _render_asset_cells(cid: int, c: dict[str, Any]) -> str:
    cells: list[str] = []
    for kind, endpoint in (("banner", "/pes18/banner"), ("logo", "/pes18/logo")):
        meta = c.get(kind)
        if meta:
            fn = html.escape(str(meta["filename"]))
            kb = meta["size"] / 1024.0
            preview = (
                f"<div><img src='{endpoint}?fname={urllib.parse.quote(str(meta['filename']))}' "
                f"style='max-width:160px;max-height:56px;border:1px solid #ccc;display:block;margin-bottom:4px'>"
                f"<small>{fn} ({kb:.1f} KB)</small></div>"
                f"<form method='POST' action='/admin/delete_banner' style='display:inline;margin-right:4px'>"
                f"<input type='hidden' name='compe_id' value='{cid}'>"
                f"<input type='hidden' name='kind' value='{kind}'>"
                f"<button type='submit' class='sm'>Reset</button></form>"
            )
        else:
            preview = "<div style='color:#666;margin-bottom:4px'><small>Default PES 2018</small></div>"
        uploader = (
            f"<input type='file' accept='image/png' id='f_{cid}_{kind}' style='max-width:155px;font-size:11px'> "
            f"<button type='button' class='primary sm' onclick=\"uploadAsset({cid},'{kind}')\">Upload</button>"
        )
        cells.append(f"<td>{preview}{uploader}</td>")
    return "".join(cells)


def _render_playoff_controls(cid: int, c: dict[str, Any]) -> tuple[str, str]:
    phase = str(c.get("playoff_phase") or "QUALIFIER")
    match_count = str(c.get("playoff_match_count") or "MATCH_1")
    if phase == "PLAYOFF":
        badge = f"<span class='badge warn'>PLAYOFF ({html.escape(match_count)})</span>"
        btn = (
            f"<form method='POST' action='/admin/cup/playoff' style='display:inline'>"
            f"<input type='hidden' name='compe_id' value='{cid}'>"
            f"<input type='hidden' name='action' value='reset'>"
            f"<button type='submit' class='sm' style='margin-top:4px' "
            f"title='Testing only: restore Qualifier phase without altering cup catalog'>"
            f"Reset Qualifier [Test]</button></form>"
        )
    elif phase == "FINISHED":
        badge = "<span class='badge purple'>FINISHED</span>"
        btn = (
            f"<form method='POST' action='/admin/cup/playoff' style='display:inline'>"
            f"<input type='hidden' name='compe_id' value='{cid}'>"
            f"<input type='hidden' name='action' value='reset'>"
            f"<button type='submit' class='sm' style='margin-top:4px' "
            f"title='Testing only: restore Qualifier phase without altering cup catalog'>"
            f"Reset Qualifier [Test]</button></form>"
        )
    else:
        badge = "<span class='badge blue'>QUALIFIER</span>"
        btn = (
            f"<form method='POST' action='/admin/cup/playoff' style='display:inline'>"
            f"<input type='hidden' name='compe_id' value='{cid}'>"
            f"<input type='hidden' name='action' value='start'>"
            f"<button type='submit' class='warn sm' style='margin-top:4px' "
            f"title='Testing only: immediately seed entered players into Knockout Playoff without modifying cup catalog'>"
            f"Start Playoff [Test]</button></form>"
        )
    return badge, btn


def render_cup_row(c: dict[str, Any]) -> str:
    cid = int(c["compe_id"])
    status_badge = (
        "<span class='badge green'>LIVE</span>"
        if int(c["enabled"])
        else "<span class='badge gray'>DISABLED</span>"
    )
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
    flags_html = f"<br><small style='color:#1a73e8'>{', '.join(flags)}</small>" if flags else ""
    asset_cells = _render_asset_cells(cid, c)
    return (
        f"<tr>"
        f"<td><b>#{cid} {html.escape(str(c['compe_name']))}</b> {status_badge} {phase_badge}<br>"
        f"<small>Mode: <code>{html.escape(str(c['compe_mode']))}</code> | "
        f"Theme: <code>{html.escape(str(c['compe_kind']))}</code></small><br>"
        f"<small>License: {html.escape(str(c['compe_license']))} | Teams: {teams_desc} | "
        f"Cond: {html.escape(str(c['condition']))}</small>{flags_html}</td>"
        f"<td><small>Match: {html.escape(str(c['gametime_pre']))} / "
        f"{html.escape(str(c['gametime_playoff']))} / {html.escape(str(c['gametime_final']))}</small><br>"
        f"<small>Cycle: <b>{int(c['duration_minutes'])} min</b> | "
        f"Left: <b>{format_mmss(int(c['remaining_seconds']))}</b></small><br>"
        f"<small>Players: <b>{int(c['player_num'])}/{int(c['player_capacity'])}</b></small></td>"
        f"{asset_cells}"
        f"<td style='white-space:nowrap'>"
        f"<button type='button' class='primary sm' onclick='editCup({cid})'>Edit</button> "
        f"<form method='POST' action='/admin/cup/reset_timer' style='display:inline'>"
        f"<input type='hidden' name='compe_id' value='{cid}'>"
        f"<button type='submit' class='sm'>Reset Timer</button></form><br>"
        f"{playoff_btn}<br>"
        f"<form method='POST' action='/admin/cup/delete' style='display:inline;margin-top:4px' "
        f"onsubmit=\"return confirm('Delete cup #{cid} ({html.escape(str(c['compe_name']))})?')\">"
        f"<input type='hidden' name='compe_id' value='{cid}'>"
        f"<button type='submit' class='danger sm' style='margin-top:4px'>Delete</button></form>"
        f"</td></tr>"
    )
