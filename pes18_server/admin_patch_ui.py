"""HTML & script rendering for the Launcher Patch Catalog Manager section in /admin."""

from __future__ import annotations

import html
import json
from typing import Any


def _fmt_bytes(size: int) -> str:
    n = int(size or 0)
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KiB"
    if n < 1024 * 1024 * 1024:
        return f"{n / (1024 * 1024):.2f} MiB"
    return f"{n / (1024 * 1024 * 1024):.2f} GiB"


def _render_entry_row(e: dict[str, Any]) -> str:
    name = str(e["name"])
    esc_name = html.escape(name)
    js_name = json.dumps(name)
    enabled = bool(e.get("enabled", True))
    en_badge = "<span class='badge green'>ENABLED</span>" if enabled else "<span class='badge gray'>DISABLED</span>"
    req_badge = " <span class='badge warn'>REQUIRED</span>" if e.get("required") else ""
    dstat = str(e.get("disk_status") or "ok")
    if dstat == "missing":
        disk_badge = " <span class='badge warn'>MISSING ON DISK</span>"
    elif dstat == "changed":
        disk_badge = " <span class='badge blue'>FILE CHANGED (REHASH)</span>"
    else:
        disk_badge = ""
    sha = str(e.get("sha256") or "")
    sha_short = f"{sha[:12]}…" if len(sha) > 12 else sha
    reqs = ", ".join(str(r) for r in (e.get("requires") or [])) or "—"
    next_en = "0" if enabled else "1"
    toggle_lbl = "Disable" if enabled else "Enable"
    return (
        f"<tr>"
        f"<td><b><code>{esc_name}</code></b><br>{en_badge}{req_badge}{disk_badge}</td>"
        f"<td><b>{html.escape(str(e.get('title') or name))}</b>"
        f"<br><small style='color:#555'>{html.escape(str(e.get('category') or 'CPK'))}"
        f" &middot; v{html.escape(str(e.get('version') or '—'))}"
        f" &middot; order #{int(e.get('order') or 0)}"
        f" &middot; DP {int(e.get('dp_ver', 400))} / EXE {int(e.get('exe_ver', 10500))}</small></td>"
        f"<td>{_fmt_bytes(int(e.get('size') or 0))}<br>"
        f"<code title='{html.escape(sha)}' style='font-size:11px'>{html.escape(sha_short)}</code></td>"
        f"<td style='font-size:12px'>{html.escape(reqs)}</td>"
        f"<td style='white-space:nowrap'>"
        f"<button type='button' class='sm' onclick='editPatch({html.escape(js_name)})'>Edit</button> "
        f"<form method='POST' action='/admin/patches/toggle' style='display:inline'>"
        f"<input type='hidden' name='name' value='{esc_name}'>"
        f"<input type='hidden' name='enabled' value='{next_en}'>"
        f"<button type='submit' class='sm'>{toggle_lbl}</button></form> "
        f"<form method='POST' action='/admin/patches/rehash' style='display:inline'>"
        f"<input type='hidden' name='name' value='{esc_name}'>"
        f"<button type='submit' class='sm'>Rehash</button></form> "
        f"<form method='POST' action='/admin/patches/delete' style='display:inline' "
        f"onsubmit=\"return confirm('Remove entry from catalog? The .cpk file in dlc/ will NOT be deleted.')\">"
        f"<input type='hidden' name='name' value='{esc_name}'>"
        f"<button type='submit' class='sm danger'>Remove</button></form>"
        f"</td></tr>"
    )


_PATCH_SCRIPT = """<script>
const PATCH_ENTRIES = __PATCH_JSON__;
function prefillPatch(name) {
  resetPatchForm();
  document.getElementById('p_name').value = name;
  document.getElementById('p_title').value = name.replace(/\\.cpk$/i, '');
  document.getElementById('patch-editor-title').textContent = 'Add Catalog Entry — ' + name;
  document.getElementById('p_title').focus();
}
function editPatch(name) {
  const e = PATCH_ENTRIES[name];
  if (!e) return;
  document.getElementById('patch-editor-title').textContent = 'Edit Catalog Entry — ' + name;
  document.getElementById('p_name').value = e.name || '';
  document.getElementById('p_title').value = e.title || '';
  document.getElementById('p_version').value = e.version || '';
  document.getElementById('p_category').value = e.category || 'CPK';
  document.getElementById('p_order').value = e.order ?? 0;
  document.getElementById('p_dp_ver').value = e.dp_ver ?? 400;
  document.getElementById('p_exe_ver').value = e.exe_ver ?? 10500;
  document.getElementById('p_requires').value = (e.requires || []).join(', ');
  document.getElementById('p_url').value = e.url || '';
  document.getElementById('p_mirrors').value = (e.mirrors || []).join(', ');
  document.getElementById('p_description').value = e.description || '';
  document.getElementById('p_changelog').value = e.changelog || '';
  document.getElementById('p_required').checked = !!e.required;
  document.getElementById('p_enabled').checked = e.enabled !== false;
  document.getElementById('patch-catalog-card').scrollIntoView({ behavior: 'smooth' });
}
function resetPatchForm() {
  document.getElementById('patch-editor-title').textContent = 'Add / Edit Catalog Entry';
  document.getElementById('patch-form').reset();
  document.getElementById('p_enabled').checked = true;
}
</script>"""


def _render_patch_form(cpk_options: str) -> str:
    return f"""  <h3 id="patch-editor-title" style="margin:12px 0 8px">Add / Edit Catalog Entry</h3>
  <form id="patch-form" method="POST" action="/admin/patches/save">
    <input type="hidden" name="_form_submit" value="1">
    <div class="grid">
      <div class="field">
        <label>CPK File in dlc/ *</label>
        <input type="text" name="name" id="p_name" list="p_cpk_list" maxlength="35" required placeholder="e.g. revived_clubs.cpk">
        <datalist id="p_cpk_list">{cpk_options}</datalist>
      </div>
      <div class="field"><label>Title (max 100)</label><input type="text" name="title" id="p_title" maxlength="100" placeholder="Display title"></div>
      <div class="field"><label>Version (max 40)</label><input type="text" name="version" id="p_version" maxlength="40" value="1.0"></div>
      <div class="field"><label>Category (max 48)</label><input type="text" name="category" id="p_category" maxlength="48" value="CPK"></div>
      <div class="field"><label>Load Order (0–99999)</label><input type="number" name="order" id="p_order" min="0" max="99999" value="10"></div>
      <div class="field"><label>DP Ver (0–400)</label><input type="number" name="dp_ver" id="p_dp_ver" min="0" max="400" value="400"></div>
      <div class="field"><label>EXE Ver (0–10502)</label><input type="number" name="exe_ver" id="p_exe_ver" min="0" max="10502" value="10500"></div>
      <div class="field"><label>Requires (comma-separated CPKs)</label><input type="text" name="requires" id="p_requires" placeholder="revived_base.cpk"></div>
      <div class="field"><label>Custom URL (optional)</label><input type="text" name="url" id="p_url" maxlength="2048" placeholder="Leave empty for /dlc/&lt;name&gt;"></div>
      <div class="field"><label>Mirrors (comma/newline, max 8)</label><input type="text" name="mirrors" id="p_mirrors" placeholder="https://cdn.example.org/patch.cpk"></div>
      <div class="field"><label>Description (max 500)</label><input type="text" name="description" id="p_description" maxlength="500"></div>
      <div class="field"><label>Changelog (max 3000)</label><input type="text" name="changelog" id="p_changelog" maxlength="3000"></div>
    </div>
    <div class="checks">
      <label><input type="checkbox" name="required" id="p_required" value="1"> Required for Online Play</label>
      <label><input type="checkbox" name="enabled" id="p_enabled" value="1" checked> Enabled in patch_manifest.json</label>
    </div>
    <div class="actions" style="margin-bottom:0">
      <button type="submit" class="primary" id="btn-save-patch">Save &amp; Update Manifest</button>
      <button type="button" onclick="resetPatchForm()">Reset Form</button>
    </div>
  </form>"""


def render_patch_catalog_section(summary: dict[str, Any] | None) -> tuple[str, str]:
    data = summary or {"dlc_dir": "dlc", "enabled_count": 0, "total_count": 0, "entries": [], "unregistered": [], "disk_files": []}
    entries = list(data.get("entries") or [])
    unreg = list(data.get("unregistered") or [])
    disk_files = list(data.get("disk_files") or [])

    unreg_html = "".join(
        f"<button type='button' class='sm' onclick='prefillPatch({html.escape(json.dumps(u['name']))})'>"
        f"+ {html.escape(u['name'])} ({_fmt_bytes(u['size'])})</button> "
        for u in unreg
    ) or "<span style='color:#666;font-size:13px'>No unregistered CPK files detected in folder.</span>"

    cpk_options = "".join(
        f"<option value='{html.escape(f['name'])}'>{html.escape(f['name'])} ({_fmt_bytes(f['size'])})</option>"
        for f in disk_files
    )
    rows_html = "".join(_render_entry_row(e) for e in entries) or (
        "<tr><td colspan='5'>No patch catalog entries yet — place .cpk files in <code>dlc/</code> and add them below.</td></tr>"
    )
    entries_map = {str(e["name"]): e for e in entries}
    safe_json = json.dumps(entries_map).replace("</", "<\\/")

    html_out = f"""<div class="card" id="patch-catalog-card">
  <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
    <h2 style="margin:0">Launcher Patch Catalog (<code>dlc/patch_manifest.json</code>)</h2>
    <form method="POST" action="/admin/patches/rehash" style="margin:0">
      <button type="submit" class="sm">Rehash All CPKs</button>
    </form>
  </div>
  <p style="margin:8px 0 10px;font-size:13px;color:#444">
    Place large <code>.cpk</code> files manually inside <code>{html.escape(str(data.get('dlc_dir', 'dlc')))}</code> (no browser upload).
    Size and SHA-256 are computed automatically off the event loop. Removing an entry never deletes the <code>.cpk</code> file.
    Active in manifest: <b>{int(data.get('enabled_count', 0))}</b> / {int(data.get('total_count', 0))}.
  </p>
  <div style="margin-bottom:12px"><b>Unregistered CPKs on disk:</b> {unreg_html}</div>
  <table>
    <tr><th>CPK / Status</th><th>Package Info</th><th>Size &amp; SHA-256</th><th>Requires</th><th>Actions</th></tr>
    {rows_html}
  </table>
{_render_patch_form(cpk_options)}
</div>"""
    return html_out, _PATCH_SCRIPT.replace("__PATCH_JSON__", safe_json)
