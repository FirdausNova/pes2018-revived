"""HTML & JS panel renderer for the /admin Online Information & Privacy Policy Editor."""

from __future__ import annotations

import datetime
import html
import json
from typing import Any

from .database import Database
from .info_store import VALID_ANNOUNCE_TYPES, default_eula_text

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
  document.getElementById('btn-cancel-info').style.display = 'inline-block';
  document.getElementById('info-editor-card').scrollIntoView({ behavior: 'smooth' });
}
function resetInfoEditor() {
  document.getElementById('info-editor-title').textContent = 'Custom Online Information (News & Announcements)';
  document.getElementById('info-form').action = '/admin/info/create';
  document.getElementById('info-form').reset();
  document.getElementById('f_info_id').value = '';
  document.getElementById('f_info_enabled').checked = true;
  document.getElementById('btn-submit-info').textContent = '+ Publish Announcement';
  document.getElementById('btn-cancel-info').style.display = 'none';
}
</script>"""


def _render_info_row(item: dict[str, Any]) -> str:
    aid = int(item["announce_id"])
    badge = (
        "<span class='badge green'>LIVE</span>"
        if item.get("enabled")
        else "<span class='badge gray'>HIDDEN</span>"
    )
    dt_str = datetime.datetime.fromtimestamp(int(item.get("published_at") or 0)).strftime(
        "%Y-%m-%d %H:%M"
    )
    preview = str(item.get("body_text") or "").replace("\n", " ")[:110]
    return (
        f"<tr>"
        f"<td><b>#{aid}</b> {badge}<br><small style='color:#555'>{html.escape(dt_str)}</small></td>"
        f"<td><b>{html.escape(str(item['title']))}</b><br>"
        f"<small style='color:#555'>{html.escape(str(item['announce_type']))}</small></td>"
        f"<td><small>{html.escape(preview)}</small></td>"
        f"<td style='white-space:nowrap'>"
        f"<button type='button' class='sm primary' onclick='editInfo({aid})'>Edit</button> "
        f"<form method='POST' action='/admin/info/delete' style='display:inline' "
        f"onsubmit=\"return confirm('Delete announcement #{aid}?')\">"
        f"<input type='hidden' name='announce_id' value='{aid}'>"
        f"<button type='submit' class='sm danger'>Delete</button></form>"
        f"</td></tr>"
    )


def _render_announcement_editor(items: list[dict[str, Any]]) -> str:
    opts = "".join(
        f"<option value='{html.escape(t)}'>{html.escape(_ANNOUNCE_LABELS.get(t, t))}</option>"
        for t in VALID_ANNOUNCE_TYPES
    )
    rows = "".join(_render_info_row(it) for it in items) or (
        "<tr><td colspan='4'>No announcements yet.</td></tr>"
    )
    return (
        "<div class='card' id='info-editor-card'>\n"
        "  <h2 id='info-editor-title' style='margin-top:0'>Custom Online Information (News &amp; Announcements)</h2>\n"
        "  <form id='info-form' method='POST' action='/admin/info/create'>\n"
        "    <input type='hidden' name='_form_submit' value='1'>\n"
        "    <input type='hidden' name='announce_id' id='f_info_id' value=''>\n"
        "    <div class='grid'>\n"
        "      <div class='field'><label>Title *</label>"
        "<input type='text' name='title' id='f_info_title' maxlength='120' required placeholder='e.g. Weekend Cup Open!'></div>\n"
        f"      <div class='field'><label>Type</label><select name='announce_type' id='f_info_type'>{opts}</select></div>\n"
        "      <div class='field'><label>Footer / Subtitle (optional)</label>"
        "<input type='text' name='footer_text' id='f_info_footer' maxlength='500' placeholder='e.g. Patch 1.05.00'></div>\n"
        "      <div class='field'><label>Link URL (optional)</label>"
        "<input type='text' name='link_url' id='f_info_link' maxlength='256' placeholder='http://...'></div>\n"
        "    </div>\n"
        "    <div class='field' style='margin-top:10px'><label>Body Text *</label>"
        "<textarea name='body_text' id='f_info_body' rows='5' maxlength='4000' required "
        "style='width:100%;box-sizing:border-box;padding:8px;border:1px solid #c5ccd6;border-radius:4px;font-family:inherit;font-size:13px' "
        "placeholder='Write announcement content shown inside Online Information...'></textarea></div>\n"
        "    <div class='checks' style='margin:10px 0'>"
        "<label><input type='checkbox' name='enabled' id='f_info_enabled' value='1' checked> Active (Visible in-game)</label></div>\n"
        "    <div class='actions' style='margin-bottom:14px'>"
        "<button type='submit' class='primary' id='btn-submit-info'>+ Publish Announcement</button>"
        "<button type='button' id='btn-cancel-info' style='display:none' onclick='resetInfoEditor()'>Cancel Edit</button></div>\n"
        "  </form>\n"
        "  <table style='margin-bottom:0'><tr><th>ID / Date</th><th>Title &amp; Type</th><th>Preview</th><th>Actions</th></tr>"
        f"{rows}</table>\n"
        "</div>"
    )


def _render_eula_editor(db: Database, public_host: str) -> str:
    custom = db.get_eula_document("pes")
    active_text = custom if custom is not None else default_eula_text("pes", public_host)
    status_badge = (
        "<span class='badge blue'>CUSTOM</span>"
        if custom is not None
        else "<span class='badge gray'>DEFAULT</span>"
    )
    return (
        "<div class='card'>\n"
        f"  <h2 style='margin-top:0'>Privacy Policy / User Agreement (<code>EULA_PES</code>) {status_badge}</h2>\n"
        "  <form method='POST' action='/admin/eula/save'>\n"
        "    <input type='hidden' name='doc_type' value='pes'>\n"
        "    <div class='field'><label>Document Text (UTF-8 plain text, max 120 KB &mdash; shown in Online Information &rarr; Privacy Policy)</label>"
        "<textarea name='content' rows='7' "
        "style='width:100%;box-sizing:border-box;padding:8px;border:1px solid #c5ccd6;border-radius:4px;font-family:ui-monospace,Consolas,monospace;font-size:12px'>"
        f"{html.escape(active_text)}</textarea></div>\n"
        "    <div class='actions' style='margin:10px 0 0'>"
        "<button type='submit' class='primary sm'>Save Privacy Policy</button>"
        "<button type='submit' name='reset' value='1' class='sm' "
        "onclick=\"return confirm('Reset Privacy Policy back to default?')\">Reset to Default</button></div>\n"
        "  </form>\n"
        "</div>"
    )


def render_info_editor_panel(db: Database, public_host: str = "127.0.0.1") -> str:
    items = db.list_announcements(enabled_only=False)
    info_map = {int(it["announce_id"]): it for it in items}
    safe_json = json.dumps(info_map).replace("</", "<\\/")
    script = _INFO_SCRIPT.replace("__INFOS_JSON__", safe_json)
    return f"{_render_announcement_editor(items)}\n\n{_render_eula_editor(db, public_host)}\n{script}"
