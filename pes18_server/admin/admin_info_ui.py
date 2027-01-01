"""HTML & JS panel renderer for the /admin Online Information & Privacy Policy Editor."""

from __future__ import annotations

import datetime
import html
import json
from typing import Any

from .admin_dmm_ui import render_dmm_editor
from ..database import Database
from ..store.info_store import VALID_ANNOUNCE_TYPES, default_eula_text

_ANNOUNCE_LABELS = {
    "NO_BANNER_INFO": "Standard News (NO_BANNER_INFO)",
    "COMPE_INFO": "Competition Notice (COMPE_INFO)",
    "PERSONAL_INFO": "Personal Notice (PERSONAL_INFO)",
}

_INFO_SCRIPT = """<script>
const INFOS = __INFOS_JSON__;
function editInfo(id) {
  const it = INFOS[id];
  if (!it) return;
  if (window.pesAdminActivateTab) window.pesAdminActivateTab('info');
  document.getElementById('info-editor-title').textContent = 'Edit Announcement #' + id;
  document.getElementById('info-form').action = '/admin/info/update';
  document.getElementById('f_info_id').value = id;
  document.getElementById('f_info_title').value = it.title || '';
  document.getElementById('f_info_type').value = it.announce_type || 'NO_BANNER_INFO';
  document.getElementById('f_info_body').value = it.body_text || '';
  document.getElementById('f_info_footer').value = it.footer_text || '';
  document.getElementById('f_info_link').value = it.link_url || '';
  document.getElementById('f_info_enabled').checked = !!it.enabled;
  document.getElementById('btn-submit-info').textContent = 'Save Announcement #' + id;
  document.getElementById('btn-cancel-info').classList.remove('hidden');
  document.getElementById('info-editor-card').scrollIntoView({ behavior: 'smooth' });
}
function resetInfoEditor() {
  document.getElementById('info-editor-title').textContent = 'Custom Online Information (News & Announcements)';
  document.getElementById('info-form').action = '/admin/info/create';
  document.getElementById('info-form').reset();
  document.getElementById('f_info_id').value = '';
  document.getElementById('f_info_enabled').checked = true;
  document.getElementById('btn-submit-info').textContent = '+ Publish Announcement';
  document.getElementById('btn-cancel-info').classList.add('hidden');
}
</script>"""


def _render_info_row(item: dict[str, Any]) -> str:
    aid = int(item["announce_id"])
    badge = "<span class='badge green'>LIVE</span>" if item.get("enabled") else "<span class='badge gray'>HIDDEN</span>"
    dt_str = datetime.datetime.fromtimestamp(int(item.get("published_at") or 0)).strftime("%Y-%m-%d %H:%M")
    preview = str(item.get("body_text") or "").replace("\n", " ")[:110]
    del_confirm = html.escape(f"Hapus pengumuman #{aid}?")
    del_args = html.escape(json.dumps({"id": aid}))
    return (
        f"<tr>"
        f"<td><b>#{aid}</b> {badge}<div class='muted mt-xs'>{html.escape(dt_str)}</div></td>"
        f"<td><b>{html.escape(str(item['title']))}</b><div class='muted mt-xs'>{html.escape(str(item['announce_type']))}</div></td>"
        f"<td class='muted'>{html.escape(preview)}</td>"
        f"<td class='cell-actions'><div class='action-stack'>"
        f"<button type='button' class='sm primary' onclick='editInfo({aid})'>Edit</button>"
        f"<form method='POST' action='/admin/info/delete' class='inline-form' "
        f"data-confirm='{del_confirm}' data-i18n-confirm='confirm.delete_info' data-i18n-args='{del_args}'>"
        f"<input type='hidden' name='announce_id' value='{aid}'>"
        f"<button type='submit' class='sm danger'>Delete</button></form>"
        f"</div></td></tr>"
    )


def _render_announcement_editor(items: list[dict[str, Any]]) -> str:
    opts = "".join(
        f"<option value='{html.escape(t)}'>{html.escape(_ANNOUNCE_LABELS.get(t, t))}</option>"
        for t in VALID_ANNOUNCE_TYPES
    )
    rows = "".join(_render_info_row(it) for it in items) or (
        '<tr data-empty-row="1"><td colspan="4" class="muted" data-i18n="empty.info">Belum ada pengumuman.</td></tr>'
    )
    return f"""<div class="card" id="info-editor-card">
  <div class="card-head">
    <h2 id="info-editor-title">Custom Online Information (News &amp; Announcements)</h2>
    <span class="table-count" data-search-count="tbl-info"></span>
  </div>
  <form id="info-form" method="POST" action="/admin/info/create">
    <input type="hidden" name="_form_submit" value="1">
    <input type="hidden" name="announce_id" id="f_info_id" value="">
    <div class="grid">
      <div class="field"><label>Title *</label><input type="text" name="title" id="f_info_title" maxlength="120" required placeholder="e.g. Weekend Cup Open!"></div>
      <div class="field"><label>Type</label><select name="announce_type" id="f_info_type">{opts}</select></div>
      <div class="field"><label>Footer / Subtitle (optional)</label><input type="text" name="footer_text" id="f_info_footer" maxlength="500" placeholder="e.g. Patch 1.05.00"></div>
      <div class="field"><label>Link URL (optional)</label><input type="text" name="link_url" id="f_info_link" maxlength="256" placeholder="http://..."></div>
    </div>
    <div class="field mt-sm"><label>Body Text *</label><textarea name="body_text" id="f_info_body" rows="5" maxlength="4000" required placeholder="Tulis isi pengumuman yang tampil di Online Information..."></textarea></div>
    <div class="checks"><label><input type="checkbox" name="enabled" id="f_info_enabled" value="1" checked> Active (Visible in-game)</label></div>
    <div class="actions mb-md">
      <button type="submit" class="primary" id="btn-submit-info" data-i18n="btn.publish_info">+ Publish Announcement</button>
      <button type="button" id="btn-cancel-info" class="hidden" onclick="resetInfoEditor()" data-i18n="btn.cancel_edit">Cancel Edit</button>
    </div>
  </form>
  <div class="table-toolbar">
    <div class="search-group"><input type="search" class="table-search" data-search-target="tbl-info" data-i18n-ph="ph.search_info" placeholder="Cari judul, tipe, atau isi pengumuman..."></div>
  </div>
  <div class="table-wrap"><table id="tbl-info">
    <thead><tr><th>ID / Date</th><th>Title &amp; Type</th><th>Preview</th><th>Actions</th></tr></thead>
    <tbody>{rows}</tbody>
  </table></div>
</div>"""


def _render_eula_editor(db: Database, public_host: str) -> str:
    custom = db.get_eula_document("pes")
    active_text = custom if custom is not None else default_eula_text("pes", public_host)
    status_badge = "<span class='badge blue'>CUSTOM</span>" if custom is not None else "<span class='badge gray'>DEFAULT</span>"
    reset_confirm = html.escape("Reset Privacy Policy / EULA_PES kembali ke teks bawaan?")
    return f"""<div class="card">
  <div class="card-head"><h2>Privacy Policy / User Agreement (<code>EULA_PES</code>) {status_badge}</h2></div>
  <form method="POST" action="/admin/eula/save">
    <input type="hidden" name="doc_type" value="pes">
    <div class="field">
      <label>Document Text (UTF-8 plain text, max 120 KB &mdash; ditampilkan di Online Information &rarr; Privacy Policy)</label>
      <textarea name="content" rows="7" class="mono">{html.escape(active_text)}</textarea>
    </div>
    <div class="actions mt-sm">
      <button type="submit" class="primary sm" data-i18n="btn.save_eula">Save Privacy Policy</button>
      <button type="submit" name="reset" value="1" class="sm danger" data-confirm="{reset_confirm}" data-i18n-confirm="confirm.reset_eula" data-i18n="btn.reset_eula">Reset to Default</button>
    </div>
  </form>
</div>"""


def render_info_editor_panel(db: Database, public_host: str = "127.0.0.1") -> str:
    items = db.list_announcements(enabled_only=False)
    info_map = {int(it["announce_id"]): it for it in items}
    safe_json = json.dumps(info_map).replace("</", "<\\/")
    script = _INFO_SCRIPT.replace("__INFOS_JSON__", safe_json)
    return f"{render_dmm_editor(db)}\n{_render_announcement_editor(items)}\n{_render_eula_editor(db, public_host)}\n{script}"
