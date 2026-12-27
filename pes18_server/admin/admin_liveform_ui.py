"""HTML renderer for the LiveUpdate Weekly Condition (A-E Form) Editor inside /admin."""

from __future__ import annotations

import html
import json
from typing import Any

from ..liveupdate_delta import MAX_PLAYER_WEEKLY
from ..myclub_store.recruit_catalog import get_catalog_status, list_catalog_teams

_COND_CLASS = {
    "A": "cond-a",
    "B": "cond-b",
    "C": "cond-c",
    "D": "cond-d",
    "E": "cond-e",
}


def _cond_badge(letter: str) -> str:
    cls = _COND_CLASS.get(letter, "cond-x")
    return f"<span class='badge cond-badge {cls}'>{html.escape(letter)}</span>"


def _cond_select(name: str = "condition", default: str = "A") -> str:
    labels = {
        "A": "A — Best (Green)",
        "B": "B — Good (Light Green)",
        "C": "C — Normal (Yellow)",
        "D": "D — Poor (Orange)",
        "E": "E — Worst (Red)",
    }
    opts = [
        f"<option value='{k}'{' selected' if k == default else ''}>{html.escape(lbl)}</option>"
        for k, lbl in labels.items()
    ]
    return f"<select name='{name}'>{''.join(opts)}</select>"


def _render_liveform_table(summary: dict[str, Any]) -> str:
    rows_html: list[str] = []
    players = list(summary.get("players") or [])
    for r in players[:200]:
        pid = int(r["player_id"])
        pname = str(r["name"])
        rem_confirm = html.escape(f"Hapus pemain #{pid} ({pname}) dari daftar kondisi mingguan?")
        rem_args = html.escape(json.dumps({"id": pid, "name": pname}))
        rows_html.append(
            f"<tr><td>{_cond_badge(str(r['condition']))}</td>"
            f"<td><b>{html.escape(pname)}</b> <span class='muted'>#{pid}</span></td>"
            f"<td><b>{int(r['ovr'])}</b></td>"
            f"<td>{html.escape(str(r['team_name']))}</td>"
            f"<td class='cell-actions'><form method='POST' action='/admin/liveform/remove' class='inline-form' "
            f"data-confirm='{rem_confirm}' data-i18n-confirm='confirm.remove_liveform' data-i18n-args='{rem_args}'>"
            f"<input type='hidden' name='player_id' value='{pid}'>"
            f"<button class='sm danger' type='submit'>Remove</button></form></td></tr>"
        )
    extra = int(summary.get("player_count", 0)) - len(rows_html)
    extra_note = (
        f"<p class='muted mt-xs'>Menampilkan {len(rows_html)} dari {int(summary.get('player_count', 0))} pemain "
        f"(+{extra} lainnya tersedia lewat <code>GET /api/liveupdate/forms</code>).</p>"
        if extra > 0
        else ""
    )
    body = "".join(rows_html) or '<tr data-empty-row="1"><td colspan="5" class="muted" data-i18n="empty.liveform">Belum ada rating kondisi mingguan yang diatur.</td></tr>'
    return (
        '<div class="table-toolbar mt-md">'
        '  <div class="search-group">'
        '    <input type="search" class="table-search" data-search-target="tbl-liveform" data-i18n-ph="ph.search_liveform" placeholder="Cari nama pemain, ID, atau klub...">'
        '    <select data-filter-target="tbl-liveform" data-filter-col="0" aria-label="Filter form">'
        '      <option value="">Semua Form (A-E)</option>'
        '      <option value="A">Form A</option><option value="B">Form B</option>'
        '      <option value="C">Form C</option><option value="D">Form D</option>'
        '      <option value="E">Form E</option>'
        '    </select>'
        '  </div>'
        '  <span class="table-count" data-search-count="tbl-liveform"></span>'
        '</div>'
        '<div class="table-wrap table-tall"><table id="tbl-liveform">'
        '<thead><tr><th>Form</th><th>Player</th><th>OVR</th><th>Club</th><th>Action</th></tr></thead>'
        f'<tbody>{body}</tbody></table></div>{extra_note}'
    )


def _render_auto_weekly_card(auto_status: dict[str, Any] | None) -> str:
    st = auto_status or {}
    enabled = bool(st.get("enabled", False))
    badge = "<span class='badge green'>AKTIF</span>" if enabled else "<span class='badge gray'>NONAKTIF</span>"
    next_en = "0" if enabled else "1"
    toggle_lbl = "Nonaktifkan" if enabled else "Aktifkan"
    toggle_key = "btn.weekly_disable" if enabled else "btn.weekly_enable"
    toggle_cls = "sm warn" if enabled else "sm primary"
    next_utc = html.escape(str(st.get("next_run_utc") or "—"))
    next_wib = html.escape(str(st.get("next_run_wib") or "—"))
    last_utc = str(st.get("last_published_utc") or "")
    last_wib = str(st.get("last_published_wib") or "")
    last_ver = int(st.get("last_version") or 0)
    if last_utc:
        ver_tag = f" &middot; <code>v{last_ver}</code>" if last_ver > 0 else ""
        last_html = f"<code>{html.escape(last_utc)}</code> (<code>{html.escape(last_wib)}</code>){ver_tag}"
    else:
        last_html = "<span class='muted' data-i18n='weekly.never'>Belum pernah</span>"
    err_txt = str(st.get("last_error") or "").strip()
    err_html = (
        f"<p class='note-warn mt-xs'><b>Error terakhir:</b> {html.escape(err_txt)} "
        f"(LiveUpdate sebelumnya tetap dipakai.)</p>"
        if err_txt
        else ""
    )
    run_confirm = html.escape(
        "Acak penuh kondisi A-E semua pemain non-Legend dan langsung publish LiveUpdate versi baru sekarang? "
        "Aksi ini akan MENIMPA seluruh setelan kondisi manual yang ada. Lanjutkan?"
    )
    return f"""<div class="card" id="weekly-auto-card">
  <div class="card-head">
    <div>
      <h2><span data-i18n="sec.weekly_auto">LiveUpdate Mingguan Otomatis</span> {badge}</h2>
      <p class="card-head-sub" data-i18n="sec.weekly_auto_sub">Jadwal: setiap Kamis 08:00 UTC (15.00 WIB) &mdash; acak penuh A&ndash;E (20% per huruf, tanpa Legend, maks {MAX_PLAYER_WEEKLY:,} pemain) lalu publish otomatis tanpa mematikan server.</p>
    </div>
    <div class="actions">
      <form method="POST" action="/admin/liveform/auto/toggle" class="inline-form">
        <input type="hidden" name="enabled" value="{next_en}">
        <button type="submit" class="{toggle_cls}" data-i18n="{toggle_key}">{toggle_lbl}</button>
      </form>
      <form method="POST" action="/admin/liveform/auto/run_now" class="inline-form" data-confirm="{run_confirm}" data-i18n-confirm="confirm.weekly_run_now">
        <button type="submit" class="sm danger" data-i18n="btn.weekly_run_now">Acak sekarang</button>
      </form>
    </div>
  </div>
  <div class="grid-2">
    <div class="subcard">
      <div class="subcard-title" data-i18n="weekly.next_label">Jadwal Berikutnya (Kamis 08:00 UTC / 15.00 WIB)</div>
      <p><code>{next_utc}</code> &middot; <code>{next_wib}</code></p>
    </div>
    <div class="subcard">
      <div class="subcard-title" data-i18n="weekly.last_label">Publish Otomatis Terakhir</div>
      <p>{last_html}</p>
    </div>
  </div>
  {err_html}
</div>"""


def _render_liveform_cpk_warn() -> str:
    if int(get_catalog_status().get("club_count", 0)) > 0:
        return ""
    return (
        '<div class="alert warn mb-md" id="lf-cpk-warn">'
        '<div class="alert-body"><span class="alert-tag" data-i18n="tag.info">Info</span>'
        '<span data-i18n="cpk.missing_hint">Katalog CPK game lokal belum termuat, sehingga nama tampil sebagai Player #... / Club #.... '
        'Isi pes_game_dir di config.json lalu restart run_server.py atau klik Rescan Local CPK.</span></div>'
        '<form method="POST" action="/admin/myclub/rescan" class="inline-form">'
        '<button type="submit" class="sm primary" data-i18n="btn.rescan_cpk">Rescan Local CPK</button></form></div>'
    )


def render_liveform_section(
    summary: dict[str, Any],
    next_version: int = 100,
    auto_status: dict[str, Any] | None = None,
) -> str:
    counts = summary.get("counts") or {}
    pills = " ".join(f"{_cond_badge(k)} <b>{int(counts.get(k, 0))}</b>" for k in ("A", "B", "C", "D", "E"))
    club_opts = ["<option value=''>-- Pilih Klub --</option>"] + [
        f"<option value='{int(t['id'])}'>{html.escape(str(t['name']))} (#{int(t['id'])})</option>"
        for t in list_catalog_teams(limit=200)
    ]
    cpk_warn = _render_liveform_cpk_warn()
    auto_card = _render_auto_weekly_card(auto_status)
    return f"""{auto_card}
<div class="card">
  <div class="card-head">
    <div>
      <h2>LiveUpdate Weekly Condition Ratings (<code>PlayerWeekly.bin</code> A&ndash;E Form)</h2>
      <p class="card-head-sub">Configured: <b>{int(summary.get('player_count', 0))}</b> players &middot; <b>{int(summary.get('team_count', 0))}</b> clubs &nbsp;|&nbsp; {pills}</p>
    </div>
  </div>
  {cpk_warn}
  <div class="actions mb-md">
    <form method="POST" action="/admin/liveform/simulate" class="inline-form">
      <input type="number" name="limit" value="200" min="10" max="2000" class="w-xs" aria-label="Jumlah pemain simulasi">
      <button class="sm" type="submit">Auto-Simulate Top Players (A&ndash;E)</button>
    </form>
    <form method="POST" action="/admin/liveform/publish" class="inline-form">
      <label class="row">v<input type="number" name="version" value="{int(next_version)}" min="1" max="999999" class="w-xs"></label>
      <button class="sm primary" type="submit">Build &amp; Publish LIVE00000000.cpk</button>
    </form>
    <form method="POST" action="/admin/liveform/clear" class="inline-form" data-confirm="Hapus seluruh rating kondisi mingguan (A-E)?" data-i18n-confirm="confirm.clear_liveform">
      <button class="sm danger" type="submit" data-i18n="btn.clear_all">Clear All</button>
    </form>
  </div>
  <div class="grid-2">
    <form method="POST" action="/admin/liveform/set_player" class="subcard">
      <div class="subcard-title">Set Single Player Condition</div>
      <div class="form-bar">
        <input type="text" id="lf_search" placeholder="Cari nama pemain..." class="grow" oninput="lfSearchPlayers(this.value)">
        <select id="lf_pid_pick" class="w-md" onchange="if(this.value) document.getElementById('lf_pid').value=this.value"><option value="">-- Matches --</option></select>
        <input type="number" name="player_id" id="lf_pid" placeholder="Player ID" required class="w-sm">
        {_cond_select('condition', 'A')}
        <button class="sm primary" type="submit">Set Player</button>
      </div>
    </form>
    <form method="POST" action="/admin/liveform/set_club" class="subcard">
      <div class="subcard-title">Set Whole Club Condition</div>
      <div class="form-bar">
        <select name="team_id" required class="grow">{''.join(club_opts)}</select>
        {_cond_select('condition', 'A')}
        <button class="sm primary" type="submit">Set Club</button>
      </div>
    </form>
  </div>
  {_render_liveform_table(summary)}
  <p class="muted mt-sm">Setelah dipublikasikan, PES 2018 otomatis mengunduh <code>LIVE00000000.cpk</code> baru pada login / Apply Live Update berikutnya.</p>
  <script>
  let _lfTimer = null;
  function lfSearchPlayers(q) {{
    clearTimeout(_lfTimer);
    if (!q || q.trim().length < 2) return;
    _lfTimer = setTimeout(async () => {{
      const r = await fetch('/api/catalog/players?q=' + encodeURIComponent(q.trim()) + '&limit=25');
      const d = await r.json();
      const sel = document.getElementById('lf_pid_pick');
      sel.innerHTML = '<option value="">-- Pilih (' + (d.count || 0) + ') --</option>';
      (d.players || []).forEach(p => {{
        const opt = document.createElement('option');
        opt.value = p.id;
        opt.textContent = p.name + ' (' + p.ovr + ' · #' + p.id + ')';
        sel.appendChild(opt);
      }});
    }}, 180);
  }}
  </script>
</div>"""
