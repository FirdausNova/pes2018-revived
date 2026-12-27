"""HTML rendering for the PES 2018 Revived Admin Panel & Custom Cup Editor."""

from __future__ import annotations

import html
import json
from typing import Any

from .admin_cup_ui import cup_editor_payload, render_account_rows, render_cup_row
from .admin_info_ui import render_info_editor_panel
from .admin_liveform_ui import render_liveform_section
from .admin_myclub_ops_ui import render_myclub_ops_section
from .admin_myclub_ui import render_myclub_admin_section
from .admin_patch_ui import render_patch_catalog_section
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

_ADMIN_STYLES = """<style>
body { font-family: system-ui, sans-serif; max-width: 1180px; margin: 24px auto; padding: 0 16px; background:#f4f6f9; color:#1c1e21; }
h1 { margin-bottom: 12px; }
h2 { margin-top: 26px; margin-bottom: 10px; }
table { border-collapse: collapse; width: 100%; background:#fff; margin-bottom: 20px; border-radius: 6px; overflow: hidden; box-shadow: 0 1px 2px rgba(0,0,0,.05); }
th, td { border: 1px solid #d0d7de; padding: 8px 10px; text-align: left; vertical-align: top; }
th { background: #eef2f6; font-size: 13px; }
button { padding: 6px 12px; cursor: pointer; border: 1px solid #c5ccd6; background: #fff; border-radius: 4px; }
button.sm { padding: 4px 8px; font-size: 12px; }
.actions { display: flex; gap: 12px; margin-bottom: 18px; flex-wrap: wrap; }
.danger { background: #d93025; color: #fff; border-color: #d93025; }
.primary { background: #1a73e8; color: #fff; border-color: #1a73e8; }
.warn { background: #e37400; color: #fff; border-color: #e37400; }
.alert { padding: 10px 12px; border-radius: 5px; margin-bottom: 14px; }
.alert.ok { background: #e6f7ec; border: 1px solid #2e8b57; color: #155724; }
.alert.err { background: #fdecea; border: 1px solid #d93025; color: #8c1d18; }
.card { background: #fff; border: 1px solid #d0d7de; border-radius: 8px; padding: 16px; margin-bottom: 20px; box-shadow: 0 1px 2px rgba(0,0,0,.05); }
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 12px; }
.field label { display: block; font-size: 12px; font-weight: 600; color: #444; margin-bottom: 4px; }
.field input[type="text"], .field input[type="number"], .field select { width: 100%; box-sizing: border-box; padding: 6px 8px; border: 1px solid #c5ccd6; border-radius: 4px; font-size: 13px; }
.checks { display: flex; flex-wrap: wrap; gap: 14px; margin: 14px 0 12px; padding: 10px; background: #f8fafc; border-radius: 6px; border: 1px solid #e2e8f0; }
.checks label { font-size: 13px; display: flex; align-items: center; gap: 5px; cursor: pointer; }
.badge { display: inline-block; padding: 1px 6px; font-size: 11px; border-radius: 10px; font-weight: 600; vertical-align: middle; }
.badge.green { background: #d4edda; color: #155724; }
.badge.gray { background: #e2e8f0; color: #475569; }
.badge.blue { background: #dbeafe; color: #1e40af; }
.badge.warn { background: #ffedd5; color: #9a3412; }
.badge.purple { background: #f3e8ff; color: #6b21a8; }
</style>"""

_ADMIN_SCRIPT = """<script>
const CUPS = __CUPS_JSON__;

function editCup(cid) {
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
  document.getElementById('cup-editor-card').scrollIntoView({ behavior: 'smooth' });
}

function resetEditor() {
  document.getElementById('editor-title').textContent = 'Create Custom Cup';
  document.getElementById('cup-form').action = '/admin/cup/create';
  document.getElementById('cup-form').reset();
  document.getElementById('f_compe_id').value = '';
  document.getElementById('f_use_club').checked = true;
  document.getElementById('f_use_national').checked = true;
  document.getElementById('f_enabled').checked = true;
  document.getElementById('btn-submit-cup').textContent = '+ Create Custom Cup';
  document.getElementById('btn-cancel-edit').style.display = 'none';
}

async function uploadAsset(compeId, kind) {
  const input = document.getElementById('f_' + compeId + '_' + kind);
  if (!input || !input.files || !input.files[0]) { alert('Choose a PNG file first.'); return; }
  const file = input.files[0];
  if (file.size > 262144) { alert('PNG must be 256 KB or smaller (PES 2018 limit). Current size: ' + file.size + ' bytes.'); return; }
  const res = await fetch('/admin/upload_banner?compe_id=' + compeId + '&kind=' + kind, {
    method: 'POST',
    headers: { 'Content-Type': 'image/png' },
    body: file
  });
  const data = await res.json();
  if (data.ok) {
    location.href = '/admin?msg=' + encodeURIComponent('Uploaded ' + kind + ' (' + data.message + ')');
  } else {
    alert('Upload failed: ' + (data.message || res.status));
  }
}
async function uploadLiveUpdate() {
  const input = document.getElementById('f_dlc_cpk');
  const ver = document.getElementById('f_dlc_ver').value || '100';
  if (!input || !input.files || !input.files[0]) { alert('Choose a .cpk file first.'); return; }
  const file = input.files[0];
  if (file.size > 33554432) { alert('LiveUpdate CPK must be <= 32 MB (RAM limit).'); return; }
  const url = '/admin/dlc/upload?filename=' + encodeURIComponent(file.name) + '&version=' + encodeURIComponent(ver);
  const res = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: file });
  const data = await res.json();
  if (data.ok) { location.href = '/admin?msg=' + encodeURIComponent(data.message); }
  else { alert('Upload failed: ' + (data.message || res.status)); }
}
</script>"""


def _options_html(values: tuple[str, ...], selected: str = "", labels: dict[str, str] | None = None) -> str:
    out: list[str] = []
    for v in values:
        sel = " selected" if v == selected else ""
        label = (labels or {}).get(v, v)
        out.append(f"<option value='{html.escape(v)}'{sel}>{html.escape(label)}</option>")
    return "".join(out)


def _render_cup_editor_panel() -> str:
    mode_opts = _options_html(VALID_COMPE_MODES, "NORMAL")
    kind_opts = _options_html(VALID_COMPE_KINDS, "WEPES_CLUB_OPEN")
    lic_opts = _options_html(VALID_COMPE_LICENSES, "NO_LICENSE")
    cond_opts = _options_html(VALID_CONDITIONS, "NORMAL")
    gt_opts = _options_html(VALID_GAMETIMES, "TIME_10", _GAMETIME_LABELS)
    return f"""<div class="card" id="cup-editor-card">
  <h2 id="editor-title" style="margin-top:0">Create Custom Cup</h2>
  <form id="cup-form" method="POST" action="/admin/cup/create">
    <input type="hidden" name="_form_submit" value="1">
    <input type="hidden" name="compe_id" id="f_compe_id" value="">
    <div class="grid">
      <div class="field">
        <label>Cup Name *</label>
        <input type="text" name="compe_name" id="f_compe_name" maxlength="64" required placeholder="e.g. Weekend Champions Cup">
      </div>
      <div class="field"><label>Mode (compe_mode)</label><select name="compe_mode" id="f_compe_mode">{mode_opts}</select></div>
      <div class="field"><label>Cup Theme / Trophy (compe_kind)</label><select name="compe_kind" id="f_compe_kind">{kind_opts}</select></div>
      <div class="field"><label>License Presentation</label><select name="compe_license" id="f_compe_license">{lic_opts}</select></div>
      <div class="field"><label>Match Time (Prelim)</label><select name="gametime_pre" id="f_gametime_pre">{gt_opts}</select></div>
      <div class="field"><label>Match Time (Playoff)</label><select name="gametime_playoff" id="f_gametime_playoff">{gt_opts}</select></div>
      <div class="field"><label>Match Time (Final)</label><select name="gametime_final" id="f_gametime_final">{gt_opts}</select></div>
      <div class="field"><label>Player Form / Condition</label><select name="condition" id="f_condition">{cond_opts}</select></div>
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
</div>"""


def _render_competitions_panel(cups: list[dict[str, Any]]) -> str:
    cup_rows = "".join(render_cup_row(c) for c in cups) or (
        "<tr><td colspan='5'>No competitions yet — create one above!</td></tr>"
    )
    return f"""<h2>Online Competitions &amp; Custom Banners / Logos</h2>
<div class="card" style="background:#f8fafc;padding:12px 14px;margin-bottom:14px">
  <b>Panduan Ukuran Gambar (PES 2018 <code>UtilDlImg</code> / libpng 1.6.28):</b>
  <ul style="margin:6px 0 4px 18px;padding:0;font-size:13px;line-height:1.6">
    <li><b>Banner (<code>BANNER</code>)</b>: Rekomendasi <b>1000 &times; 100 px</b> (rasio lebar <b>10:1</b>, sesuai slot PES 2018 <code>~10:1</code>&ndash;<code>11.7:1</code> agar tidak gepeng/melebar; alternatif 960&times;96 / 1024&times;100 px) &mdash; Format <b>PNG</b>, Max Size <b>256 KB</b> (262.144 bytes).</li>
    <li><b>Logo (<code>LOGO</code>)</b>: Rekomendasi <b>256 &times; 256 px</b> (rasio kotak <b>1:1</b>, opsional 128&times;128 / 512&times;512 px, transparan didukung) &mdash; Format <b>PNG</b>, Max Size <b>256 KB</b> (262.144 bytes).</li>
    <li><small style="color:#555">Cup dengan custom logo otomatis memakai tema menu bersih (<code>NO_LICENSE</code>) agar emblem bawaan seperti UEFA Champions League tidak menumpuk di belakang logo custom. Perubahan langsung aktif tanpa restart server.</small></li>
    <li><small style="color:#9a3412"><b>Playoff [Test Only]</b>: Tombol <code>Start Playoff [Test]</code> / <code>Reset Qualifier [Test]</code> hanya untuk menguji bracket knockout tanpa menunggu jendela kualifikasi &mdash; katalog cup, aturan, dan banner/logo asli tidak diubah.</small></li>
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
</table>"""


def _render_dlc_panel(dlc_meta: dict[str, Any] | None) -> str:
    if dlc_meta:
        badge = (
            "<span class='badge green'>ENABLED</span>"
            if dlc_meta["enabled"]
            else "<span class='badge gray'>DISABLED</span>"
        )
        next_en = "0" if dlc_meta["enabled"] else "1"
        toggle_label = "Disable LiveUpdate" if dlc_meta["enabled"] else "Enable LiveUpdate"
        next_ver = int(dlc_meta["dlc_version"]) + 1
        status_html = (
            f"<p style='margin:0 0 10px'><b>Active CPK:</b> <code>{html.escape(dlc_meta['filename'])}</code> "
            f"{badge} &middot; <b>Version:</b> <code>{dlc_meta['dlc_version']}</code> "
            f"&middot; <b>Size:</b> {dlc_meta['size']:,} bytes "
            f"&middot; <b>MD5:</b> <code>{html.escape(dlc_meta['md5'])}</code></p>"
            f"<div class='actions' style='margin-bottom:12px'>"
            f"<form method='POST' action='/admin/dlc/toggle'>"
            f"<input type='hidden' name='enabled' value='{next_en}'>"
            f"<button class='sm' type='submit'>{toggle_label}</button></form>"
            f"<form method='POST' action='/admin/dlc/delete' onsubmit=\"return confirm('Delete LiveUpdate CPK?')\">"
            f"<button class='sm danger' type='submit'>Delete CPK</button></form></div>"
        )
    else:
        next_ver = 100
        status_html = "<p style='margin:0 0 10px;color:#555'>No LiveUpdate CPK hosted yet (<code>CMD_GET_DLC_FILELIST</code> returns empty list).</p>"
    return (
        "<div class='card'>\n"
        "  <h2 style='margin-top:0'>LiveUpdate CPK Hosting (<code>CMD_GET_DLC_FILELIST</code> / <code>LIVE00000000</code>)</h2>\n"
        f"  {status_html}\n"
        "  <div style='display:flex;gap:10px;flex-wrap:wrap;align-items:center'>\n"
        "    <input type='file' id='f_dlc_cpk' accept='.cpk'>\n"
        f"    <label style='font-size:13px'>Version: <input type='number' id='f_dlc_ver' value='{next_ver}' min='1' max='999999' style='width:90px;padding:4px 6px'></label>\n"
        "    <button type='button' class='primary sm' onclick='uploadLiveUpdate()'>Upload LiveUpdate CPK (&le; 32 MB)</button>\n"
        "  </div>\n"
        "  <p style='margin:8px 0 0;font-size:12px;color:#555'>Build a valid LiveUpdate CPK with <code>python tools/build_liveupdate_cpk.py liveupdate ...</code>. "
        "PES 2018 loads <code>LIVE00000000</code> into RAM at priority 100 (MD5 verified, no RSA signature).</p>\n"
        "</div>"
    )


def _render_sessions_panel(sessions: list[dict[str, Any]]) -> str:
    sess_rows = "".join(
        f"<tr><td>{html.escape(str(s['peer']))}</td><td>{html.escape(str(s['username']))}</td>"
        f"<td>{html.escape(str(s['account_id']))}</td><td>{html.escape(str(s['current_pid']))}</td></tr>"
        for s in sessions
    ) or "<tr><td colspan='4'>No active online session</td></tr>"
    return (
        "<h2>Active Online Sessions</h2>\n"
        f"<table><tr><th>Peer</th><th>Username</th><th>Account ID</th><th>Player PID</th></tr>{sess_rows}</table>"
    )


def _render_accounts_panel(accounts: list[dict[str, Any]]) -> str:
    acc_rows = render_account_rows(accounts)
    return (
        "<h2>Saved Accounts &amp; Players</h2>\n"
        f"<table><tr><th>Account</th><th>Username</th><th>SteamID64</th><th>Player Name</th><th>GP</th><th>Avatar</th><th>Action</th></tr>{acc_rows}</table>"
    )


def render_admin_page(
    db: Database,
    sessions: list[dict[str, Any]],
    notice: str = "",
    error: str = "",
    dlc_meta: dict[str, Any] | None = None,
    public_host: str = "127.0.0.1",
    liveform_summary: dict[str, Any] | None = None,
    patch_summary: dict[str, Any] | None = None,
) -> str:
    accounts = db.list_accounts_summary()
    cups = db.list_competition_assets_summary()
    cups_json_map = {int(c["compe_id"]): cup_editor_payload(c) for c in cups}
    safe_cups_json = json.dumps(cups_json_map).replace("</", "<\\/")
    notice_box = f"<p class='alert ok'>{html.escape(notice)}</p>" if notice else ""
    error_box = f"<p class='alert err'>{html.escape(error)}</p>" if error else ""
    script_html = _ADMIN_SCRIPT.replace("__CUPS_JSON__", safe_cups_json)
    mc_html, mc_script = render_myclub_admin_section(db)
    patch_html, patch_script = render_patch_catalog_section(patch_summary)
    next_ver = (int(dlc_meta["dlc_version"]) + 1) if dlc_meta else 100
    lf_html = render_liveform_section(liveform_summary or {}, next_version=next_ver)
    return (
        "<!doctype html>\n"
        "<html><head><meta charset=\"utf-8\"><title>PES 2018 Revived - Admin &amp; Cup Editor</title>\n"
        f"{_ADMIN_STYLES}</head><body>\n"
        "<h1>PES 2018 Revived — Admin Panel &amp; Custom Cup Editor</h1>\n"
        f"{notice_box}{error_box}\n"
        '<div class="actions">\n'
        '  <form method="POST" action="/admin/logout"><button class="danger" type="submit">Logout Active Session</button></form>\n'
        '  <form method="POST" action="/admin/new_account"><button class="primary" type="submit">Logout &amp; Create New Account</button></form>\n'
        "</div>\n\n"
        f"{patch_html}\n\n"
        f"{_render_dlc_panel(dlc_meta)}\n\n"
        f"{lf_html}\n\n"
        f"{render_info_editor_panel(db, public_host)}\n\n"
        f"{mc_html}\n\n"
        f"{render_myclub_ops_section(db)}\n\n"
        f"{_render_cup_editor_panel()}\n\n"
        f"{_render_competitions_panel(cups)}\n\n"
        f"{_render_sessions_panel(sessions)}\n\n"
        f"{_render_accounts_panel(accounts)}\n\n"
        f"{script_html}\n{mc_script}\n{patch_script}\n"
        "</body></html>"
    )
