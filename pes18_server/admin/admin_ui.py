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
from ..competition_store import (
    MAX_DURATION_MINUTES,
    MIN_DURATION_MINUTES,
    VALID_COMPE_KINDS,
    VALID_COMPE_LICENSES,
    VALID_COMPE_MODES,
    VALID_CONDITIONS,
    VALID_GAMETIMES,
)
from ..database import Database

_GAMETIME_LABELS = {
    "TIME_5": "5 min (TIME_5)",
    "TIME_10": "10 min (TIME_10)",
    "TIME_15": "15 min (TIME_15)",
}

_NAV_ICONS = {
    "ringkasan": '<svg viewBox="0 0 24 24"><rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/></svg>',
    "akun": '<svg viewBox="0 0 24 24"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>',
    "turnamen": '<svg viewBox="0 0 24 24"><path d="M6 9H4a2 2 0 0 1 0-4h2"/><path d="M18 9h2a2 2 0 0 0 0-4h-2"/><path d="M6 4h12v6a6 6 0 0 1-12 0V4Z"/><path d="M12 16v5"/><path d="M8 21h8"/></svg>',
    "myclub": '<svg viewBox="0 0 24 24"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>',
    "liveupdate": '<svg viewBox="0 0 24 24"><polyline points="23 4 23 10 17 10"/><polyline points="1 20 1 14 7 14"/><path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"/></svg>',
    "patch": '<svg viewBox="0 0 24 24"><path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/><polyline points="3.27 6.96 12 12.01 20.73 6.96"/><line x1="12" y1="22.08" x2="12" y2="12"/></svg>',
    "info": '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/></svg>',
}

_ADMIN_SCRIPT = "<script>window.PES_CUPS = __CUPS_JSON__;</script>"


def _options_html(values: tuple[str, ...], selected: str = "", labels: dict[str, str] | None = None) -> str:
    out: list[str] = []
    for v in values:
        sel = " selected" if v == selected else ""
        label = (labels or {}).get(v, v)
        out.append(f"<option value='{html.escape(v)}'{sel}>{html.escape(label)}</option>")
    return "".join(out)


def _render_alert(kind: str, tag: str, text: str) -> str:
    if not text:
        return ""
    role = "alert" if kind == "err" else "status"
    tag_key = "tag.err" if kind == "err" else "tag.ok"
    return (
        f'<div class="alert {kind}" role="{role}">'
        f'<div class="alert-body"><span class="alert-tag" data-i18n="{tag_key}">{tag}</span><span>{html.escape(text)}</span></div>'
        '<button type="button" class="alert-close" data-dismiss-alert aria-label="Tutup">&times;</button>'
        "</div>"
    )


def _render_sidebar(counts: dict[str, str]) -> str:
    items = (
        ("ringkasan", "Ringkasan", counts["sessions"]),
        ("akun", "Pemain/Akun", counts["accounts"]),
        ("turnamen", "Turnamen", counts["cups"]),
        ("myclub", "myClub", counts["agents"]),
        ("liveupdate", "LiveUpdate", counts["liveupdate"]),
        ("patch", "Patch Launcher", counts["patches"]),
        ("info", "Info", counts["info"]),
    )
    nav_html = "".join(
        f'<button type="button" class="nav-btn" data-tab="{tid}">'
        f'{_NAV_ICONS[tid]}<span class="nav-label" data-i18n="nav.{tid}">{label}</span>'
        f'<span class="nav-count">{html.escape(cnt)}</span></button>'
        for tid, label, cnt in items
    )
    return (
        '<aside class="sidebar" id="admin-sidebar" aria-label="Menu Admin">'
        '  <div class="brand">'
        '    <div>'
        '      <div class="brand-kicker">PES 2018 REVIVED</div>'
        '      <div class="brand-title">Admin Console</div>'
        '      <div class="brand-sub" data-i18n="brand.sub">Panel Server &amp; Katalog</div>'
        '    </div>'
        '    <button type="button" class="drawer-close" id="nav-close" aria-label="Tutup menu">&times;</button>'
        "  </div>"
        f'  <nav class="side-nav">{nav_html}</nav>'
        '  <div class="sidebar-foot"><span class="status-dot" data-i18n="status.online">Server Online</span></div>'
        "</aside>"
    )


def _render_overview_panel(
    sessions: list[dict[str, Any]],
    accounts: list[dict[str, Any]],
    cups: list[dict[str, Any]],
    dlc_meta: dict[str, Any] | None,
    liveform_summary: dict[str, Any],
    patch_summary: dict[str, Any],
) -> str:
    lu_val = f"v{int(dlc_meta['dlc_version'])}" if (dlc_meta and dlc_meta.get("enabled")) else "OFF"
    lu_sub = html.escape(str(dlc_meta["filename"])) if dlc_meta else '<span data-i18n="metric.liveupdate_empty">Belum ada CPK</span>'
    patch_en = int(patch_summary.get("enabled_count", 0))
    patch_tot = int(patch_summary.get("total_count", 0))
    lf_cnt = int(liveform_summary.get("player_count", 0))
    sess_rows = "".join(
        f"<tr><td><code>{html.escape(str(s['peer']))}</code></td>"
        f"<td><b>{html.escape(str(s['username']))}</b></td>"
        f"<td>{html.escape(str(s['account_id']))}</td>"
        f"<td><code>{html.escape(str(s['current_pid']))}</code></td></tr>"
        for s in sessions
    ) or '<tr data-empty-row="1"><td colspan="4" class="muted" data-i18n="empty.sessions">Belum ada sesi online aktif saat ini.</td></tr>'
    logout_confirm = "Putuskan semua sesi pemain yang sedang online sekarang?"
    new_acc_confirm = (
        "PERINGATAN: Aksi ini berlaku untuk SEMUA pemain! "
        "Semua sesi aktif akan diputus dan login berikutnya akan membuat akun baru. Lanjutkan?"
    )
    return f"""<div class="metrics-grid">
  <div class="metric-card"><div class="metric-val">{len(sessions)}</div><div class="metric-label" data-i18n="metric.sessions">Sesi Online Aktif</div><div class="metric-sub" data-i18n="metric.sessions_sub">Koneksi TCP game saat ini</div></div>
  <div class="metric-card"><div class="metric-val">{len(accounts)}</div><div class="metric-label" data-i18n="metric.accounts">Akun Tersimpan</div><div class="metric-sub" data-i18n="metric.accounts_sub">Database pemain &amp; SteamID</div></div>
  <div class="metric-card"><div class="metric-val">{len(cups)}</div><div class="metric-label" data-i18n="metric.cups">Turnamen</div><div class="metric-sub" data-i18n="metric.cups_sub">Kompetisi online &amp; custom cup</div></div>
  <div class="metric-card"><div class="metric-val">{lu_val}</div><div class="metric-label" data-i18n="metric.liveupdate">LiveUpdate</div><div class="metric-sub">{lu_sub}</div></div>
  <div class="metric-card"><div class="metric-val">{patch_en}/{patch_tot}</div><div class="metric-label" data-i18n="metric.patch">Patch Launcher</div><div class="metric-sub" data-i18n="metric.patch_sub">CPK aktif di patch_manifest.json</div></div>
  <div class="metric-card"><div class="metric-val">{lf_cnt}</div><div class="metric-label" data-i18n="metric.liveform">Weekly Form</div><div class="metric-sub" data-i18n="metric.liveform_sub">Pemain kondisi A&ndash;E</div></div>
</div>
<div class="card">
  <div class="card-head">
    <div><h2 data-i18n="sec.global_ctrl">Kontrol Sesi Global</h2><p class="card-head-sub" data-i18n="sec.global_ctrl_sub">Peringatan: kedua tombol di bawah memutus sesi seluruh pemain yang sedang terhubung.</p></div>
    <div class="actions">
      <form method="POST" action="/admin/logout" class="inline-form" data-confirm="{html.escape(logout_confirm)}" data-i18n-confirm="confirm.logout">
        <button class="danger" type="submit" data-i18n="btn.logout_all">Logout Active Session</button>
      </form>
      <form method="POST" action="/admin/new_account" class="inline-form" data-confirm="{html.escape(new_acc_confirm)}" data-i18n-confirm="confirm.new_account">
        <button class="danger" type="submit" data-i18n="btn.logout_new">Logout &amp; Create New Account</button>
      </form>
    </div>
  </div>
</div>
<div class="card">
  <div class="card-head"><h2 data-i18n="sec.active_sessions">Active Online Sessions</h2><span class="table-count" data-search-count="tbl-sessions"></span></div>
  <div class="table-toolbar">
    <div class="search-group"><input type="search" class="table-search" data-search-target="tbl-sessions" data-i18n-ph="ph.search_sessions" placeholder="Cari peer, username, account ID, PID..."></div>
  </div>
  <div class="table-wrap"><table id="tbl-sessions">
    <thead><tr><th>Peer</th><th>Username</th><th>Account ID</th><th>Player PID</th></tr></thead>
    <tbody>{sess_rows}</tbody>
  </table></div>
</div>"""


def _render_cup_editor_panel() -> str:
    mode_opts = _options_html(VALID_COMPE_MODES, "NORMAL")
    kind_opts = _options_html(VALID_COMPE_KINDS, "WEPES_CLUB_OPEN")
    lic_opts = _options_html(VALID_COMPE_LICENSES, "NO_LICENSE")
    cond_opts = _options_html(VALID_CONDITIONS, "NORMAL")
    gt_opts = _options_html(VALID_GAMETIMES, "TIME_10", _GAMETIME_LABELS)
    return f"""<div class="card" id="cup-editor-card">
  <div class="card-head"><h2 id="editor-title" data-i18n="sec.cup_editor">Create Custom Cup</h2></div>
  <form id="cup-form" method="POST" action="/admin/cup/create">
    <input type="hidden" name="_form_submit" value="1">
    <input type="hidden" name="compe_id" id="f_compe_id" value="">
    <div class="grid">
      <div class="field"><label>Cup Name *</label><input type="text" name="compe_name" id="f_compe_name" maxlength="64" required placeholder="e.g. Weekend Champions Cup"></div>
      <div class="field"><label>Mode (compe_mode)</label><select name="compe_mode" id="f_compe_mode">{mode_opts}</select></div>
      <div class="field"><label>Cup Theme / Trophy (compe_kind)</label><select name="compe_kind" id="f_compe_kind">{kind_opts}</select></div>
      <div class="field"><label>License Presentation</label><select name="compe_license" id="f_compe_license">{lic_opts}</select></div>
      <div class="field"><label>Match Time (Prelim)</label><select name="gametime_pre" id="f_gametime_pre">{gt_opts}</select></div>
      <div class="field"><label>Match Time (Playoff)</label><select name="gametime_playoff" id="f_gametime_playoff">{gt_opts}</select></div>
      <div class="field"><label>Match Time (Final)</label><select name="gametime_final" id="f_gametime_final">{gt_opts}</select></div>
      <div class="field"><label>Player Form / Condition</label><select name="condition" id="f_condition">{cond_opts}</select></div>
      <div class="field"><label>Round Duration ({MIN_DURATION_MINUTES}&ndash;{MAX_DURATION_MINUTES} min)</label><input type="number" name="duration_minutes" id="f_duration_minutes" min="{MIN_DURATION_MINUTES}" max="{MAX_DURATION_MINUTES}" value="60" required></div>
      <div class="field"><label>Max Players (2&ndash;1000)</label><input type="number" name="player_capacity" id="f_player_capacity" min="2" max="1000" value="100" required></div>
      <div class="field"><label>Category Tag (optional)</label><input type="text" name="category" id="f_category" maxlength="32" placeholder="Optional label"></div>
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
    <div class="actions">
      <button type="submit" class="primary" id="btn-submit-cup" data-i18n="btn.create_cup">+ Create Custom Cup</button>
      <button type="button" id="btn-cancel-edit" class="hidden" onclick="resetEditor()" data-i18n="btn.cancel_edit">Cancel Edit</button>
    </div>
  </form>
</div>"""


def _render_competitions_panel(cups: list[dict[str, Any]]) -> str:
    cup_rows = "".join(render_cup_row(c) for c in cups) or (
        '<tr data-empty-row="1"><td colspan="5" class="muted" data-i18n="empty.cups">Belum ada kompetisi — buat baru di form atas.</td></tr>'
    )
    return f"""<div class="card">
  <div class="card-head">
    <h2 data-i18n="sec.cups">Online Competitions &amp; Custom Banners / Logos</h2>
    <span class="table-count" data-search-count="tbl-cups"></span>
  </div>
  <details class="guide-details">
    <summary data-i18n="sec.guide_summary">Panduan Ukuran Gambar Banner &amp; Logo (PES 2018 UtilDlImg / libpng)</summary>
    <ul class="guide-list">
      <li><b>Banner (<code>BANNER</code>)</b>: Rekomendasi <b>1000 &times; 100 px</b> (rasio 10:1; alternatif 960&times;96 / 1024&times;100 px) &mdash; Format <b>PNG</b>, maks <b>256 KB</b>.</li>
      <li><b>Logo (<code>LOGO</code>)</b>: Rekomendasi <b>256 &times; 256 px</b> (rasio 1:1, transparan didukung) &mdash; Format <b>PNG</b>, maks <b>256 KB</b>.</li>
      <li>Cup dengan custom logo otomatis memakai tema bersih (<code>NO_LICENSE</code>) agar emblem bawaan tidak menumpuk.</li>
      <li class="note-warn"><b>Playoff [Test Only]</b>: Tombol <code>Start Playoff [Test]</code> / <code>Reset Qualifier [Test]</code> hanya untuk menguji bracket knockout tanpa mengubah katalog cup.</li>
    </ul>
  </details>
  <div class="table-toolbar">
    <div class="search-group"><input type="search" class="table-search" data-search-target="tbl-cups" data-i18n-ph="ph.search_cups" placeholder="Cari nama cup, ID, mode, atau status..."></div>
  </div>
  <div class="table-wrap"><table id="tbl-cups">
    <thead><tr>
      <th>Competition</th>
      <th>Schedule &amp; Rules</th>
      <th>Banner (1000&times;100 PNG)</th>
      <th>Logo (256&times;256 PNG)</th>
      <th>Actions</th>
    </tr></thead>
    <tbody>{cup_rows}</tbody>
  </table></div>
</div>"""


def _render_dlc_panel(dlc_meta: dict[str, Any] | None) -> str:
    if dlc_meta:
        badge = "<span class='badge green'>ENABLED</span>" if dlc_meta["enabled"] else "<span class='badge gray'>DISABLED</span>"
        next_en = "0" if dlc_meta["enabled"] else "1"
        toggle_label = "Disable LiveUpdate" if dlc_meta["enabled"] else "Enable LiveUpdate"
        toggle_cls = "sm warn" if dlc_meta["enabled"] else "sm primary"
        next_ver = int(dlc_meta["dlc_version"]) + 1
        status_html = (
            f"<p class='mb-sm'><b>Active CPK:</b> <code>{html.escape(dlc_meta['filename'])}</code> "
            f"{badge} &middot; <b>Version:</b> <code>{dlc_meta['dlc_version']}</code> "
            f"&middot; <b>Size:</b> {dlc_meta['size']:,} bytes "
            f"&middot; <b>MD5:</b> <code>{html.escape(dlc_meta['md5'])}</code></p>"
            f"<div class='actions mb-md'>"
            f"<form method='POST' action='/admin/dlc/toggle' class='inline-form'>"
            f"<input type='hidden' name='enabled' value='{next_en}'>"
            f"<button class='{toggle_cls}' type='submit'>{toggle_label}</button></form>"
            f"<form method='POST' action='/admin/dlc/delete' class='inline-form' data-confirm='Hapus LiveUpdate CPK yang aktif?' data-i18n-confirm='confirm.delete_dlc'>"
            f"<button class='sm danger' type='submit' data-i18n='btn.delete_cpk'>Delete CPK</button></form></div>"
        )
    else:
        next_ver = 100
        status_html = "<p class='muted mb-sm'>Belum ada LiveUpdate CPK aktif (<code>CMD_GET_DLC_FILELIST</code> mengembalikan daftar kosong).</p>"
    return f"""<div class="card">
  <div class="card-head"><h2>LiveUpdate CPK Hosting (<code>CMD_GET_DLC_FILELIST</code> / <code>LIVE00000000</code>)</h2></div>
  {status_html}
  <div class="form-bar">
    <input type="file" id="f_dlc_cpk" accept=".cpk">
    <label class="row">Version: <input type="number" id="f_dlc_ver" value="{next_ver}" min="1" max="999999" class="w-xs"></label>
    <button type="button" class="primary sm" onclick="uploadLiveUpdate()" data-i18n="btn.upload_dlc">Upload LiveUpdate CPK (&le; 32 MB)</button>
  </div>
  <p class="muted mt-sm">Buat file LiveUpdate valid dengan <code>python tools/build_liveupdate_cpk.py liveupdate ...</code>. PES 2018 memuat <code>LIVE00000000</code> ke RAM pada prioritas 100 (MD5 terverifikasi).</p>
</div>"""


def _render_accounts_panel(accounts: list[dict[str, Any]]) -> str:
    acc_rows = render_account_rows(accounts)
    return f"""<div class="card">
  <div class="card-head">
    <div>
      <h2 data-i18n="sec.accounts">Saved Accounts &amp; Players</h2>
      <p class="card-head-sub" data-i18n="sec.accounts_sub">Peringatan: tombol Use This Account mengganti akun aktif global untuk seluruh pemain dan memutus sesi aktif.</p>
    </div>
    <span class="table-count" data-search-count="tbl-accounts"></span>
  </div>
  <div class="table-toolbar">
    <div class="search-group"><input type="search" class="table-search" data-search-target="tbl-accounts" data-i18n-ph="ph.search_accounts" placeholder="Cari account ID, username, SteamID64, atau nama pemain..."></div>
  </div>
  <div class="table-wrap"><table id="tbl-accounts">
    <thead><tr><th>Account</th><th>Username</th><th>SteamID64</th><th>Player Name</th><th>Role &amp; Password</th><th>GP</th><th>Avatar</th><th>Action</th></tr></thead>
    <tbody>{acc_rows}</tbody>
  </table></div>
</div>"""


def render_admin_page(
    db: Database,
    sessions: list[dict[str, Any]],
    notice: str = "",
    error: str = "",
    dlc_meta: dict[str, Any] | None = None,
    public_host: str = "127.0.0.1",
    liveform_summary: dict[str, Any] | None = None,
    patch_summary: dict[str, Any] | None = None,
    weekly_auto_status: dict[str, Any] | None = None,
) -> str:
    accounts = db.list_accounts_summary()
    cups = db.list_competition_assets_summary()
    cups_json_map = {int(c["compe_id"]): cup_editor_payload(c) for c in cups}
    safe_cups_json = json.dumps(cups_json_map).replace("</", "<\\/")
    script_html = _ADMIN_SCRIPT.replace("__CUPS_JSON__", safe_cups_json)
    mc_html, mc_script = render_myclub_admin_section(db)
    patch_html, patch_script = render_patch_catalog_section(patch_summary)
    lf_data = liveform_summary or {}
    patch_data = patch_summary or {}
    next_ver = (int(dlc_meta["dlc_version"]) + 1) if dlc_meta else 100
    lf_html = render_liveform_section(lf_data, next_version=next_ver, auto_status=weekly_auto_status)
    info_html = render_info_editor_panel(db, public_host)
    lu_tag = f"v{int(dlc_meta['dlc_version'])}" if (dlc_meta and dlc_meta.get("enabled")) else "OFF"
    nav_counts = {
        "sessions": str(len(sessions)), "accounts": str(len(accounts)), "cups": str(len(cups)),
        "agents": str(len(db.list_myclub_custom_agents(include_disabled=True))),
        "liveupdate": lu_tag, "patches": str(int(patch_data.get("enabled_count", 0))),
        "info": str(len(db.list_announcements(enabled_only=False))),
    }
    alerts = _render_alert("ok", "Berhasil", notice) + _render_alert("err", "Gagal", error)
    return f"""<!doctype html>
<html lang="id"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>PES 2018 Revived — Admin Panel</title>
<link rel="stylesheet" href="/admin/assets/admin.css">
</head><body>
<div class="app-shell">
  {_render_sidebar(nav_counts)}
  <div class="nav-backdrop" id="nav-backdrop"></div>
  <div class="workspace">
    <header class="topbar">
      <div class="topbar-left">
        <button type="button" class="menu-toggle" id="nav-toggle" aria-label="Buka menu" aria-expanded="false">
          <svg viewBox="0 0 24 24"><line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="18" x2="21" y2="18"/></svg>
        </button>
        <div>
          <h1 class="page-title" id="active-page-title">Ringkasan</h1>
          <p class="page-sub" id="active-page-sub">Status server, metrik cepat, dan sesi online aktif</p>
        </div>
      </div>
      <div class="topbar-meta">
        <div class="lang-switch" role="group" aria-label="Language">
          <button type="button" class="lang-btn active" data-lang-btn="id" aria-pressed="true">ID</button>
          <button type="button" class="lang-btn" data-lang-btn="en" aria-pressed="false">EN</button>
        </div>
        <span class="badge lime">Host: {html.escape(str(public_host))}</span>
        <span class="badge gray">Sesi: {len(sessions)}</span>
      </div>
    </header>
    <main class="content">
      {alerts}
      <section class="tab-panel active" data-panel="ringkasan" id="panel-ringkasan">{_render_overview_panel(sessions, accounts, cups, dlc_meta, lf_data, patch_data)}</section>
      <section class="tab-panel" data-panel="akun" id="panel-akun">{_render_accounts_panel(accounts)}</section>
      <section class="tab-panel" data-panel="turnamen" id="panel-turnamen">{_render_cup_editor_panel()}{_render_competitions_panel(cups)}</section>
      <section class="tab-panel" data-panel="myclub" id="panel-myclub">{mc_html}{render_myclub_ops_section(db)}</section>
      <section class="tab-panel" data-panel="liveupdate" id="panel-liveupdate">{_render_dlc_panel(dlc_meta)}{lf_html}</section>
      <section class="tab-panel" data-panel="patch" id="panel-patch">{patch_html}</section>
      <section class="tab-panel" data-panel="info" id="panel-info">{info_html}</section>
    </main>
  </div>
</div>
<script src="/admin/assets/admin_i18n.js" defer></script>
<script src="/admin/assets/admin.js" defer></script>
{script_html}
{mc_script}
{patch_script}
</body></html>"""
