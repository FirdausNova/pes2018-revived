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
    toggle_cls = "sm warn" if enabled else "sm primary"
    del_confirm = html.escape(f"Hapus entri '{name}' dari katalog? File .cpk di folder dlc/ TIDAK akan dihapus.")
    del_args = html.escape(json.dumps({"name": name}))
    return (
        f"<tr>"
        f"<td><b><code>{esc_name}</code></b><div class='mt-xs'>{en_badge}{req_badge}{disk_badge}</div></td>"
        f"<td><b>{html.escape(str(e.get('title') or name))}</b>"
        f"<div class='muted mt-xs'>{html.escape(str(e.get('category') or 'CPK'))}"
        f" &middot; v{html.escape(str(e.get('version') or '—'))}"
        f" &middot; order #{int(e.get('order') or 0)}"
        f" &middot; DP {int(e.get('dp_ver', 400))} / EXE {int(e.get('exe_ver', 10500))}</div></td>"
        f"<td><b>{_fmt_bytes(int(e.get('size') or 0))}</b>"
        f"<div class='mt-xs'><code title='{html.escape(sha)}'>{html.escape(sha_short)}</code></div></td>"
        f"<td class='muted'>{html.escape(reqs)}</td>"
        f"<td><div class='action-stack'>"
        f"<button type='button' class='sm primary' onclick='editPatch({html.escape(js_name)})'>Edit</button>"
        f"<form method='POST' action='/admin/patches/toggle' class='inline-form'>"
        f"<input type='hidden' name='name' value='{esc_name}'>"
        f"<input type='hidden' name='enabled' value='{next_en}'>"
        f"<button type='submit' class='{toggle_cls}'>{toggle_lbl}</button></form>"
        f"<form method='POST' action='/admin/patches/rehash' class='inline-form'>"
        f"<input type='hidden' name='name' value='{esc_name}'>"
        f"<button type='submit' class='sm'>Rehash</button></form>"
        f"<form method='POST' action='/admin/patches/delete' class='inline-form' "
        f"data-confirm='{del_confirm}' data-i18n-confirm='confirm.remove_patch' data-i18n-args='{del_args}'>"
        f"<input type='hidden' name='name' value='{esc_name}'>"
        f"<button type='submit' class='sm danger'>Remove</button></form>"
        f"</div></td></tr>"
    )


_PATCH_SCRIPT = """<script>
const PATCH_ENTRIES = __PATCH_JSON__;
function patchReqNoneLabel() {
  return window.pesAdminT ? window.pesAdminT('patch.req_none') : 'Tidak ada';
}
function syncPatchRequires() {
  const hidden = document.getElementById('p_requires');
  const summary = document.getElementById('p_requires_summary');
  if (!hidden || !summary) return;
  const chosen = [];
  document.querySelectorAll('#p_requires_list .req-item:not(.hidden) .p-req-cb:checked').forEach(cb => {
    chosen.push(cb.value);
  });
  hidden.value = chosen.join(', ');
  const label = chosen.length ? chosen.join(', ') : patchReqNoneLabel();
  summary.textContent = label;
  summary.title = label;
}
function refreshPatchRequiresList(currentName) {
  const cur = String(currentName || '').trim().toLowerCase();
  let visible = 0;
  document.querySelectorAll('#p_requires_list .req-item').forEach(item => {
    const isSelf = !!cur && item.dataset.cpk === cur;
    item.classList.toggle('hidden', isSelf);
    const cb = item.querySelector('.p-req-cb');
    if (isSelf && cb) cb.checked = false;
    if (!isSelf) visible += 1;
  });
  const emptyNote = document.getElementById('p_requires_empty');
  if (emptyNote) emptyNote.classList.toggle('hidden', visible > 0);
  syncPatchRequires();
}
function prefillPatch(name) {
  resetPatchForm();
  document.getElementById('p_name').value = name;
  document.getElementById('p_title').value = name.replace(/\\.cpk$/i, '');
  document.getElementById('patch-editor-title').textContent = 'Add Catalog Entry — ' + name;
  refreshPatchRequiresList(name);
  document.getElementById('p_title').focus();
}
function editPatch(name) {
  const e = PATCH_ENTRIES[name];
  if (!e) return;
  if (window.pesAdminActivateTab) window.pesAdminActivateTab('patch');
  document.getElementById('patch-editor-title').textContent = 'Edit Catalog Entry — ' + name;
  document.getElementById('p_name').value = e.name || '';
  document.getElementById('p_title').value = e.title || '';
  document.getElementById('p_version').value = e.version || '';
  document.getElementById('p_category').value = e.category || 'CPK';
  document.getElementById('p_order').value = e.order ?? 0;
  document.getElementById('p_dp_ver').value = e.dp_ver ?? 400;
  document.getElementById('p_exe_ver').value = e.exe_ver ?? 10500;
  refreshPatchRequiresList(e.name || '');
  const wanted = new Set((e.requires || []).map(r => String(r).toLowerCase()));
  document.querySelectorAll('#p_requires_list .req-item:not(.hidden) .p-req-cb').forEach(cb => {
    cb.checked = wanted.has(cb.value.toLowerCase());
  });
  syncPatchRequires();
  const det = document.getElementById('p_requires_details');
  if (det) det.open = false;
  document.getElementById('p_url').value = e.url || '';
  document.getElementById('p_mirrors').value = (e.mirrors || []).join(', ');
  document.getElementById('p_description').value = e.description || '';
  document.getElementById('p_changelog').value = e.changelog || '';
  document.getElementById('p_required').checked = !!e.required;
  document.getElementById('p_enabled').checked = e.enabled !== false;
  document.getElementById('patch-editor-card').scrollIntoView({ behavior: 'smooth' });
}
function resetPatchForm() {
  document.getElementById('patch-editor-title').textContent = window.pesAdminT ? window.pesAdminT('sec.patch_editor') : 'Add / Edit Catalog Entry';
  document.getElementById('patch-form').reset();
  document.getElementById('p_enabled').checked = true;
  document.querySelectorAll('#p_requires_list .p-req-cb').forEach(cb => { cb.checked = false; });
  const det = document.getElementById('p_requires_details');
  if (det) det.open = false;
  refreshPatchRequiresList('');
}
document.addEventListener('DOMContentLoaded', () => {
  const nameInput = document.getElementById('p_name');
  if (nameInput) {
    nameInput.addEventListener('input', () => refreshPatchRequiresList(nameInput.value));
    nameInput.addEventListener('change', () => refreshPatchRequiresList(nameInput.value));
  }
  refreshPatchRequiresList(nameInput ? nameInput.value : '');
});
document.addEventListener('pes-admin-lang-change', syncPatchRequires);
</script>"""


def _render_requires_picker(entries: list[dict[str, Any]]) -> str:
    items = "".join(
        f"<label class='req-item' data-cpk='{html.escape(str(e['name']).lower())}'>"
        f"<input type='checkbox' class='p-req-cb' value='{html.escape(str(e['name']))}' onchange='syncPatchRequires()'>"
        f"<span><code>{html.escape(str(e['name']))}</code>"
        f" <span class='muted'>{html.escape(str(e.get('title') or ''))}</span></span></label>"
        for e in entries
    )
    empty_cls = "muted req-empty hidden" if entries else "muted req-empty"
    return (
        "<input type='hidden' name='requires' id='p_requires' value=''>"
        "<details class='req-picker' id='p_requires_details'>"
        "<summary id='p_requires_summary'>Tidak ada</summary>"
        f"<div class='req-list' id='p_requires_list'>{items}"
        f"<div class='{empty_cls}' id='p_requires_empty' data-i18n='patch.req_empty'>Belum ada CPK lain di katalog.</div>"
        "</div></details>"
    )


def _render_patch_form(cpk_options: str, entries: list[dict[str, Any]]) -> str:
    req_picker = _render_requires_picker(entries)
    return f"""<div class="card" id="patch-editor-card">
  <div class="card-head"><h2 id="patch-editor-title" data-i18n="sec.patch_editor">Add / Edit Catalog Entry</h2></div>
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
      <div class="field"><label>Load Order (0&ndash;99999)</label><input type="number" name="order" id="p_order" min="0" max="99999" value="10"></div>
      <div class="field"><label>DP Ver (0&ndash;400)</label><input type="number" name="dp_ver" id="p_dp_ver" min="0" max="400" value="400"></div>
      <div class="field"><label>EXE Ver (0&ndash;10502)</label><input type="number" name="exe_ver" id="p_exe_ver" min="0" max="10502" value="10500"></div>
      <div class="field"><label>Requires</label>{req_picker}</div>
      <div class="field"><label>Custom URL (optional)</label><input type="text" name="url" id="p_url" maxlength="2048" placeholder="Leave empty for /dlc/&lt;name&gt;"></div>
      <div class="field"><label>Mirrors (comma/newline, max 8)</label><input type="text" name="mirrors" id="p_mirrors" placeholder="https://cdn.example.org/patch.cpk"></div>
      <div class="field"><label>Description (max 500)</label><input type="text" name="description" id="p_description" maxlength="500"></div>
      <div class="field"><label>Changelog (max 3000)</label><input type="text" name="changelog" id="p_changelog" maxlength="3000"></div>
    </div>
    <div class="checks">
      <label><input type="checkbox" name="required" id="p_required" value="1"> Required for Online Play</label>
      <label><input type="checkbox" name="enabled" id="p_enabled" value="1" checked> Enabled in patch_manifest.json</label>
    </div>
    <div class="actions">
      <button type="submit" class="primary" id="btn-save-patch" data-i18n="btn.save_patch">Save &amp; Update Manifest</button>
      <button type="button" onclick="resetPatchForm()" data-i18n="btn.reset_form">Reset Form</button>
    </div>
  </form>
</div>"""


def render_patch_catalog_section(summary: dict[str, Any] | None) -> tuple[str, str]:
    data = summary or {"dlc_dir": "dlc", "enabled_count": 0, "total_count": 0, "entries": [], "unregistered": [], "disk_files": []}
    entries = list(data.get("entries") or [])
    unreg = list(data.get("unregistered") or [])
    disk_files = list(data.get("disk_files") or [])

    unreg_html = "".join(
        f"<button type='button' class='sm' onclick='prefillPatch({html.escape(json.dumps(u['name']))})'>"
        f"+ {html.escape(u['name'])} ({_fmt_bytes(u['size'])})</button>"
        for u in unreg
    ) or "<span class='muted' data-i18n='empty.unreg_cpk'>Tidak ada file .cpk baru yang belum terdaftar di folder dlc/.</span>"

    cpk_options = "".join(
        f"<option value='{html.escape(f['name'])}'>{html.escape(f['name'])} ({_fmt_bytes(f['size'])})</option>"
        for f in disk_files
    )
    rows_html = "".join(_render_entry_row(e) for e in entries) or (
        '<tr data-empty-row="1"><td colspan="5" class="muted" data-i18n="empty.patches">Belum ada entri katalog patch — letakkan file .cpk di folder dlc/ lalu tambahkan di form bawah.</td></tr>'
    )
    entries_map = {str(e["name"]): e for e in entries}
    safe_json = json.dumps(entries_map).replace("</", "<\\/")

    html_out = f"""<div class="card" id="patch-catalog-card">
  <div class="card-head">
    <div>
      <h2>Launcher Patch Catalog (<code>dlc/patch_manifest.json</code>)</h2>
      <p class="card-head-sub">
        Letakkan file <code>.cpk</code> secara manual di folder <code>{html.escape(str(data.get('dlc_dir', 'dlc')))}</code> (tanpa upload browser).
        Ukuran &amp; SHA-256 dihitung otomatis; menghapus entri tidak menghapus file <code>.cpk</code>.
        Aktif di manifest: <b>{int(data.get('enabled_count', 0))}</b> / {int(data.get('total_count', 0))}.
      </p>
    </div>
    <form method="POST" action="/admin/patches/rehash" class="inline-form">
      <button type="submit" class="sm" data-i18n="btn.rehash_all">Rehash All CPKs</button>
    </form>
  </div>
  <div class="subcard mb-md">
    <div class="subcard-title" data-i18n="sec.patch_unreg">Unregistered CPKs on Disk</div>
    <div class="actions">{unreg_html}</div>
  </div>
  <div class="table-toolbar">
    <div class="search-group"><input type="search" class="table-search" data-search-target="tbl-patches" data-i18n-ph="ph.search_patches" placeholder="Cari nama CPK, judul, kategori, versi..."></div>
    <span class="table-count" data-search-count="tbl-patches"></span>
  </div>
  <div class="table-wrap"><table id="tbl-patches">
    <thead><tr><th>CPK / Status</th><th>Package Info</th><th>Size &amp; SHA-256</th><th>Requires</th><th>Actions</th></tr></thead>
    <tbody>{rows_html}</tbody>
  </table></div>
</div>
{_render_patch_form(cpk_options, entries)}"""
    return html_out, _PATCH_SCRIPT.replace("__PATCH_JSON__", safe_json)
