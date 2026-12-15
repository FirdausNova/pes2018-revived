"""HTML rendering for the PES 2018 Revived Admin Panel & Custom Cup Editor."""

from __future__ import annotations

import html
import json
import urllib.parse
from typing import Any

from .competition_store import (
    MAX_DURATION_MINUTES,
    MIN_DURATION_MINUTES,
    VALID_COMPE_KINDS,
    VALID_COMPE_LICENSES,
    VALID_COMPE_MODES,
    VALID_CONDITIONS,
    VALID_GAMETIMES,
)
from .database import Database

_GAMETIME_LABELS = {
    "TIME_5": "5 min (TIME_5)",
    "TIME_10": "10 min (TIME_10)",
    "TIME_15": "15 min (TIME_15)",
}


def _options_html(values: tuple[str, ...], selected: str = "", labels: dict[str, str] | None = None) -> str:
    out: list[str] = []
    for v in values:
        sel = " selected" if v == selected else ""
        label = (labels or {}).get(v, v)
        out.append(f"<option value='{html.escape(v)}'{sel}>{html.escape(label)}</option>")
    return "".join(out)


def _format_mmss(seconds: int) -> str:
    s = max(0, int(seconds))
    return f"{s // 60:02d}:{s % 60:02d}"


def render_admin_page(
    db: Database,
    sessions: list[dict[str, Any]],
    notice: str = "",
    error: str = "",
) -> str:
    accounts = db.list_accounts_summary()
    cups = db.list_competition_assets_summary()

    sess_rows = "".join(
        f"<tr><td>{html.escape(str(s['peer']))}</td><td>{html.escape(str(s['username']))}</td>"
        f"<td>{html.escape(str(s['account_id']))}</td><td>{html.escape(str(s['current_pid']))}</td></tr>"
        for s in sessions
    ) or "<tr><td colspan='4'>No active online session</td></tr>"

    acc_rows = ""
    for a in accounts:
        badge = "<span class='badge green'>ACTIVE</span>" if a["is_active"] else ""
        av = f"Yes ({a['avatar_data_size']}B)" if a["avatar_data_size"] else "None"
        acc_rows += (
            f"<tr><td>{a['account_id']} {badge}</td>"
            f"<td>{html.escape(str(a['username']))}</td>"
            f"<td>{html.escape(str(a['player_name'] or '(no player yet)'))}</td>"
            f"<td>{a['gp'] if a['gp'] is not None else '-'}</td>"
            f"<td>{av}</td>"
            f"<td><form method='POST' action='/admin/switch' style='margin:0'>"
            f"<input type='hidden' name='account_id' value='{a['account_id']}'>"
            f"<button type='submit'>Use This Account</button></form></td></tr>"
        )
    if not acc_rows:
        acc_rows = "<tr><td colspan='6'>No accounts yet</td></tr>"

    cups_json_map: dict[int, dict[str, Any]] = {}
    cup_rows = ""
    for c in cups:
        cid = int(c["compe_id"])
        cups_json_map[cid] = {
            "compe_id": cid,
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

        status_badge = (
            "<span class='badge green'>LIVE</span>"
            if int(c["enabled"])
            else "<span class='badge gray'>DISABLED</span>"
        )
        teams_desc = " &amp; ".join(
            t
            for t, flag in (("Club", c["use_club"]), ("National", c["use_national"]))
            if flag == "YES"
        ) or "None"
        flags: list[str] = []
        if c["is_equalization"] == "YES":
            flags.append("OVR Equalized")
        if c["is_e_sports"] == "YES":
            flags.append("eSports")
        if c["is_coach_mode"] == "YES":
            flags.append("Coach")
        if c["is_random_selection"] == "YES":
            flags.append("Random")
        flags_html = f"<br><small style='color:#1a73e8'>{', '.join(flags)}</small>" if flags else ""

        asset_cells: list[str] = []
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
            asset_cells.append(f"<td>{preview}{uploader}</td>")

        cup_rows += (
            f"<tr>"
            f"<td><b>#{cid} {html.escape(str(c['compe_name']))}</b> {status_badge}<br>"
            f"<small>Mode: <code>{html.escape(str(c['compe_mode']))}</code> | "
            f"Theme: <code>{html.escape(str(c['compe_kind']))}</code></small><br>"
            f"<small>License: {html.escape(str(c['compe_license']))} | Teams: {teams_desc} | "
            f"Cond: {html.escape(str(c['condition']))}</small>{flags_html}</td>"
            f"<td><small>Match: {html.escape(str(c['gametime_pre']))} / "
            f"{html.escape(str(c['gametime_playoff']))} / {html.escape(str(c['gametime_final']))}</small><br>"
            f"<small>Cycle: <b>{int(c['duration_minutes'])} min</b> | Left: <b>{_format_mmss(int(c['remaining_seconds']))}</b></small><br>"
            f"<small>Players: <b>{int(c['player_num'])}/{int(c['player_capacity'])}</b></small></td>"
            f"{''.join(asset_cells)}"
            f"<td style='white-space:nowrap'>"
            f"<button type='button' class='primary sm' onclick='editCup({cid})'>Edit</button> "
            f"<form method='POST' action='/admin/cup/reset_timer' style='display:inline'>"
            f"<input type='hidden' name='compe_id' value='{cid}'>"
            f"<button type='submit' class='sm'>Reset Timer</button></form><br>"
            f"<form method='POST' action='/admin/cup/delete' style='display:inline;margin-top:4px' "
            f"onsubmit=\"return confirm('Delete cup #{cid} ({html.escape(str(c['compe_name']))})?')\">"
            f"<input type='hidden' name='compe_id' value='{cid}'>"
            f"<button type='submit' class='danger sm' style='margin-top:4px'>Delete</button></form>"
            f"</td></tr>"
        )
    if not cup_rows:
        cup_rows = "<tr><td colspan='5'>No competitions yet — create one above!</td></tr>"

    notice_box = (
        f"<p class='alert ok'>{html.escape(notice)}</p>" if notice else ""
    )
    error_box = (
        f"<p class='alert err'>{html.escape(error)}</p>" if error else ""
    )

    mode_opts = _options_html(VALID_COMPE_MODES, "NORMAL")
    kind_opts = _options_html(VALID_COMPE_KINDS, "WEPES_CLUB_OPEN")
    lic_opts = _options_html(VALID_COMPE_LICENSES, "NO_LICENSE")
    cond_opts = _options_html(VALID_CONDITIONS, "NORMAL")
    gt_opts = _options_html(VALID_GAMETIMES, "TIME_10", _GAMETIME_LABELS)
    safe_cups_json = json.dumps(cups_json_map).replace("</", "<\\/")

    return f"""<!doctype html>
<html><head><meta charset="utf-8"><title>PES 2018 Revived - Admin &amp; Cup Editor</title>
<style>
body {{ font-family: system-ui, sans-serif; max-width: 1180px; margin: 24px auto; padding: 0 16px; background:#f4f6f9; color:#1c1e21; }}
h1 {{ margin-bottom: 12px; }}
h2 {{ margin-top: 26px; margin-bottom: 10px; }}
table {{ border-collapse: collapse; width: 100%; background:#fff; margin-bottom: 20px; border-radius: 6px; overflow: hidden; box-shadow: 0 1px 2px rgba(0,0,0,.05); }}
th, td {{ border: 1px solid #d0d7de; padding: 8px 10px; text-align: left; vertical-align: top; }}
th {{ background: #eef2f6; font-size: 13px; }}
button {{ padding: 6px 12px; cursor: pointer; border: 1px solid #c5ccd6; background: #fff; border-radius: 4px; }}
button.sm {{ padding: 4px 8px; font-size: 12px; }}
.actions {{ display: flex; gap: 12px; margin-bottom: 18px; flex-wrap: wrap; }}
.danger {{ background: #d93025; color: #fff; border-color: #d93025; }}
.primary {{ background: #1a73e8; color: #fff; border-color: #1a73e8; }}
.alert {{ padding: 10px 12px; border-radius: 5px; margin-bottom: 14px; }}
.alert.ok {{ background: #e6f7ec; border: 1px solid #2e8b57; color: #155724; }}
.alert.err {{ background: #fdecea; border: 1px solid #d93025; color: #8c1d18; }}
.card {{ background: #fff; border: 1px solid #d0d7de; border-radius: 8px; padding: 16px; margin-bottom: 20px; box-shadow: 0 1px 2px rgba(0,0,0,.05); }}
.grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 12px; }}
.field label {{ display: block; font-size: 12px; font-weight: 600; color: #444; margin-bottom: 4px; }}
.field input[type="text"], .field input[type="number"], .field select {{ width: 100%; box-sizing: border-box; padding: 6px 8px; border: 1px solid #c5ccd6; border-radius: 4px; font-size: 13px; }}
.checks {{ display: flex; flex-wrap: wrap; gap: 14px; margin: 14px 0 12px; padding: 10px; background: #f8fafc; border-radius: 6px; border: 1px solid #e2e8f0; }}
.checks label {{ font-size: 13px; display: flex; align-items: center; gap: 5px; cursor: pointer; }}
.badge {{ display: inline-block; padding: 1px 6px; font-size: 11px; border-radius: 10px; font-weight: 600; vertical-align: middle; }}
.badge.green {{ background: #d4edda; color: #155724; }}
.badge.gray {{ background: #e2e8f0; color: #475569; }}
</style></head><body>
<h1>PES 2018 Revived — Admin Panel &amp; Custom Cup Editor</h1>
{notice_box}{error_box}
<div class="actions">
  <form method="POST" action="/admin/logout"><button class="danger" type="submit">Logout Active Session</button></form>
  <form method="POST" action="/admin/new_account"><button class="primary" type="submit">Logout &amp; Create New Account</button></form>
</div>

<div class="card" id="cup-editor-card">
  <h2 id="editor-title" style="margin-top:0">Create Custom Cup</h2>
  <form id="cup-form" method="POST" action="/admin/cup/create">
    <input type="hidden" name="_form_submit" value="1">
    <input type="hidden" name="compe_id" id="f_compe_id" value="">
    <div class="grid">
      <div class="field">
        <label>Cup Name *</label>
        <input type="text" name="compe_name" id="f_compe_name" maxlength="64" required placeholder="e.g. Weekend Champions Cup">
      </div>
      <div class="field">
        <label>Mode (compe_mode)</label>
        <select name="compe_mode" id="f_compe_mode">{mode_opts}</select>
      </div>
      <div class="field">
        <label>Cup Theme / Trophy (compe_kind)</label>
        <select name="compe_kind" id="f_compe_kind">{kind_opts}</select>
      </div>
      <div class="field">
        <label>License Presentation</label>
        <select name="compe_license" id="f_compe_license">{lic_opts}</select>
      </div>
      <div class="field">
        <label>Match Time (Prelim)</label>
        <select name="gametime_pre" id="f_gametime_pre">{gt_opts}</select>
      </div>
      <div class="field">
        <label>Match Time (Playoff)</label>
        <select name="gametime_playoff" id="f_gametime_playoff">{gt_opts}</select>
      </div>
      <div class="field">
        <label>Match Time (Final)</label>
        <select name="gametime_final" id="f_gametime_final">{gt_opts}</select>
      </div>
      <div class="field">
        <label>Player Form / Condition</label>
        <select name="condition" id="f_condition">{cond_opts}</select>
      </div>
      <div class="field">
        <label>Round Duration ({MIN_DURATION_MINUTES}–{MAX_DURATION_MINUTES} min, max 99m)</label>
        <input type="number" name="duration_minutes" id="f_duration_minutes" min="{MIN_DURATION_MINUTES}" max="{MAX_DURATION_MINUTES}" value="60" required>
      </div>
      <div class="field">
        <label>Max Players (2–1000)</label>
        <input type="number" name="player_capacity" id="f_player_capacity" min="2" max="1000" value="100" required>
      </div>
      <div class="field">
        <label>Category Tag (optional)</label>
        <input type="text" name="category" id="f_category" maxlength="32" placeholder="Optional label">
      </div>
    </div>
    <div class="checks">
      <label><input type="checkbox" name="use_club" id="f_use_club" value="YES" checked> Allow Club Teams</label>
      <label><input type="checkbox" name="use_national" id="f_use_national" value="YES" checked> Allow National Teams</label>
      <label><input type="checkbox" name="is_equalization" id="f_is_equalization" value="YES"> Equalize Ratings (Balanced OVR)</label>
      <label><input type="checkbox" name="is_e_sports" id="f_is_e_sports" value="YES"> eSports Mode</label>
      <label><input type="checkbox" name="is_coach_mode" id="f_is_coach_mode" value="YES"> Coach Mode</label>
      <label><input type="checkbox" name="is_random_selection" id="f_is_random_selection" value="YES"> Random Selection</label>
      <label><input type="checkbox" name="enabled" id="f_enabled" value="1" checked> Active (Visible in-game)</label>
    </div>
    <div class="actions" style="margin-bottom:0">
      <button type="submit" class="primary" id="btn-submit-cup">+ Create Custom Cup</button>
      <button type="button" id="btn-cancel-edit" style="display:none" onclick="resetEditor()">Cancel Edit</button>
    </div>
  </form>
</div>

<h2>Online Competitions &amp; Custom Banners / Logos</h2>
<div class="card" style="background:#f8fafc;padding:12px 14px;margin-bottom:14px">
  <b>Panduan Ukuran Gambar (PES 2018 <code>UtilDlImg</code> / libpng 1.6.28):</b>
  <ul style="margin:6px 0 4px 18px;padding:0;font-size:13px;line-height:1.6">
    <li><b>Banner (<code>BANNER</code>)</b>: Rekomendasi <b>1000 &times; 100 px</b> (rasio lebar <b>10:1</b>, sesuai slot PES 2018 <code>~10:1</code>&ndash;<code>11.7:1</code> agar tidak gepeng/melebar; alternatif 960&times;96 / 1024&times;100 px) &mdash; Format <b>PNG</b>, Max Size <b>256 KB</b> (262.144 bytes).</li>
    <li><b>Logo (<code>LOGO</code>)</b>: Rekomendasi <b>256 &times; 256 px</b> (rasio kotak <b>1:1</b>, opsional 128&times;128 / 512&times;512 px, transparan didukung) &mdash; Format <b>PNG</b>, Max Size <b>256 KB</b> (262.144 bytes).</li>
    <li><small style="color:#555">Cup dengan custom logo otomatis memakai tema menu bersih (<code>NO_LICENSE</code>) agar emblem bawaan seperti UEFA Champions League tidak menumpuk di belakang logo custom. Perubahan langsung aktif tanpa restart server.</small></li>
  </ul>
</div>
<table>
  <tr>
    <th>Competition</th>
    <th>Schedule &amp; Rules</th>
    <th>Banner (BANNER)<br><small style="font-weight:normal;color:#555">1000&times;100 px (10:1) &middot; PNG &le; 256 KB</small></th>
    <th>Logo (LOGO)<br><small style="font-weight:normal;color:#555">256&times;256 px (1:1) &middot; PNG &le; 256 KB</small></th>
    <th>Actions</th>
  </tr>
  {cup_rows}
</table>

<h2>Active Online Sessions</h2>
<table><tr><th>Peer</th><th>Username</th><th>Account ID</th><th>Player PID</th></tr>{sess_rows}</table>

<h2>Saved Accounts &amp; Players</h2>
<table><tr><th>Account</th><th>Username</th><th>Player Name</th><th>GP</th><th>Avatar</th><th>Action</th></tr>{acc_rows}</table>

<script>
const CUPS = {safe_cups_json};

function editCup(cid) {{
  const c = CUPS[cid];
  if (!c) return;
  document.getElementById('editor-title').textContent = 'Edit Cup #' + cid + ' — ' + c.compe_name;
  document.getElementById('cup-form').action = '/admin/cup/update';
  document.getElementById('f_compe_id').value = cid;
  document.getElementById('f_compe_name').value = c.compe_name || '';
  document.getElementById('f_compe_mode').value = c.compe_mode || 'NORMAL';
  document.getElementById('f_compe_kind').value = c.compe_kind || 'WEPES_CLUB_OPEN';
  document.getElementById('f_compe_license').value = c.compe_license || 'NO_LICENSE';
  document.getElementById('f_gametime_pre').value = c.gametime_pre || 'TIME_10';
  document.getElementById('f_gametime_playoff').value = c.gametime_playoff || 'TIME_10';
  document.getElementById('f_gametime_final').value = c.gametime_final || 'TIME_10';
  document.getElementById('f_condition').value = c.condition || 'NORMAL';
  document.getElementById('f_duration_minutes').value = c.duration_minutes || 60;
  document.getElementById('f_player_capacity').value = c.player_capacity || 100;
  document.getElementById('f_category').value = c.category || '';
  document.getElementById('f_use_club').checked = c.use_club === 'YES';
  document.getElementById('f_use_national').checked = c.use_national === 'YES';
  document.getElementById('f_is_equalization').checked = c.is_equalization === 'YES';
  document.getElementById('f_is_e_sports').checked = c.is_e_sports === 'YES';
  document.getElementById('f_is_coach_mode').checked = c.is_coach_mode === 'YES';
  document.getElementById('f_is_random_selection').checked = c.is_random_selection === 'YES';
  document.getElementById('f_enabled').checked = !!c.enabled;
  document.getElementById('btn-submit-cup').textContent = 'Save Cup #' + cid;
  document.getElementById('btn-cancel-edit').style.display = 'inline-block';
  document.getElementById('cup-editor-card').scrollIntoView({{ behavior: 'smooth' }});
}}

function resetEditor() {{
  document.getElementById('editor-title').textContent = 'Create Custom Cup';
  document.getElementById('cup-form').action = '/admin/cup/create';
  document.getElementById('cup-form').reset();
  document.getElementById('f_compe_id').value = '';
  document.getElementById('f_use_club').checked = true;
  document.getElementById('f_use_national').checked = true;
  document.getElementById('f_enabled').checked = true;
  document.getElementById('btn-submit-cup').textContent = '+ Create Custom Cup';
  document.getElementById('btn-cancel-edit').style.display = 'none';
}}

async function uploadAsset(compeId, kind) {{
  const input = document.getElementById('f_' + compeId + '_' + kind);
  if (!input || !input.files || !input.files[0]) {{ alert('Choose a PNG file first.'); return; }}
  const file = input.files[0];
  if (file.size > 262144) {{ alert('PNG must be 256 KB or smaller (PES 2018 limit). Current size: ' + file.size + ' bytes.'); return; }}
  const res = await fetch('/admin/upload_banner?compe_id=' + compeId + '&kind=' + kind, {{
    method: 'POST',
    headers: {{ 'Content-Type': 'image/png' }},
    body: file
  }});
  const data = await res.json();
  if (data.ok) {{
    location.href = '/admin?msg=' + encodeURIComponent('Uploaded ' + kind + ' (' + data.message + ')');
  }} else {{
    alert('Upload failed: ' + (data.message || res.status));
  }}
}}
</script>
</body></html>"""
