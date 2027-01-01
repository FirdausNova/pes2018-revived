"""Editor for the single Home / What's New notification."""

from html import escape

from .. import dmm


def _image_field(name: str, label: str, path: str, revision: int) -> str:
    width, height = dmm.SIZES[name]
    return f"""<div class="field">
      <label for="dmm-{name}">{label} · {width} × {height} px</label>
      <input id="dmm-{name}" type="file" name="{name}" accept="image/png" data-preview="preview-{name}">
      <img id="preview-{name}" alt="{label}" src="/admin/dmm/{path}?v={revision}"
           class="dmm-preview" width="{width}" height="{height}">
    </div>"""


def render_dmm_editor(db) -> str:
    item = db.get_dmm()
    rev = item["revision"]
    return f"""<div class="card" id="dmm-editor">
  <div class="card-head">
    <h2>Home / What's New</h2>
    <span class="badge blue" id="dmm-id">ID {item["id"]}</span>
  </div>
  <form id="dmm-form" method="POST" action="{dmm.SAVE_PATH}" data-revision="{rev}" data-limit="{dmm.MAX_BYTES}">
    <div class="grid-2">
      <div class="field"><label for="dmm-title">Judul detail</label>
        <input id="dmm-title" type="text" name="title" maxlength="{dmm.TEXT_LIMITS['title']}"
               required value="{escape(item['title'])}"></div>
      <div class="field"><label for="dmm-panel">Ringkasan di Home</label>
        <input id="dmm-panel" type="text" name="panel_body" maxlength="{dmm.TEXT_LIMITS['panel_body']}"
               required value="{escape(item['panel_body'])}"></div>
    </div>
    <div class="field mt-sm"><label for="dmm-text">Teks detail</label>
      <textarea id="dmm-text" name="body" rows="4" required maxlength="{dmm.TEXT_LIMITS['body']}">{escape(item['body'])}</textarea>
    </div>
    <p class="muted">PNG RGB/RGBA 8-bit tanpa interlace, maksimal 250 KB per gambar.
    Kosongkan pilihan file untuk mempertahankan gambar saat ini.</p>
    <div class="grid-2">
      {_image_field("top", "Gambar Home", "top", rev)}
      {_image_field("body_image", "Gambar detail", "body", rev)}
    </div>
    <div class="checks"><label><input type="checkbox" name="active" {"checked" if item["active"] else ""}>
      Aktif di game</label></div>
    <p class="muted">Perubahan teks atau gambar membuat ID baru agar pemain yang sudah membaca mendapat versi terbaru.</p>
    <div class="actions">
      <button type="submit" class="primary">Simpan notifikasi</button>
      <span role="status" id="dmm-status"></span>
    </div>
  </form>
</div>{_SCRIPT}"""


_SCRIPT = """<script>
(() => {
  const form = document.getElementById("dmm-form");
  const status = document.getElementById("dmm-status");
  const fields = form.elements;
  const files = Array.from(form.querySelectorAll('input[type=file]'));
  const limit = Number(form.dataset.limit);
  function read(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onerror = () => reject(new Error("File tidak dapat dibaca."));
      reader.onload = () => resolve(reader.result.split(",")[1]);
      reader.readAsDataURL(file);
    });
  }
  for (const input of files) {
    const img = document.getElementById(input.dataset.preview);
    let preview;
    input.onchange = () => {
      status.textContent = "";
      const file = input.files[0];
      if (preview) URL.revokeObjectURL(preview);
      const tooBig = file && file.size > limit;
      input.setCustomValidity(tooBig ? "PNG maksimal 250 KB." : "");
      if (tooBig) input.reportValidity();
      preview = file && !tooBig ? URL.createObjectURL(file) : null;
      img.src = preview || img.dataset.saved;
    };
    img.dataset.saved = img.src;
  }
  form.addEventListener("submit", async event => {
    event.preventDefault();
    const data = {revision: Number(form.dataset.revision), active: fields.active.checked};
    for (const name of ["title", "panel_body", "body"]) data[name] = fields.namedItem(name).value;
    const controls = Array.from(fields);
    controls.forEach(c => c.disabled = true);
    status.textContent = "Menyimpan…";
    try {
      for (const input of files) {
        if (input.files.length) data[input.name] = await read(input.files[0]);
      }
      const response = await fetch(form.action, {
        method: "POST", headers: {"Content-Type":"application/json"}, body: JSON.stringify(data)
      });
      if (response.redirected || response.status === 401) throw new Error("Masuk ulang ke admin.");
      if (response.status === 413) throw new Error("PNG maksimal 250 KB per gambar.");
      const result = await response.json();
      if (!response.ok || !result.ok) throw new Error(result.error || "Gagal menyimpan.");
      form.dataset.revision = result.revision;
      document.getElementById("dmm-id").textContent = "ID " + result.id;
      for (const input of files) {
        const img = document.getElementById(input.dataset.preview);
        img.dataset.saved = img.dataset.saved.split("?")[0] + "?v=" + result.revision;
        input.value = "";
        input.onchange();
      }
      status.textContent = data.active ? "Tersimpan dan aktif." : "Tersimpan dan nonaktif.";
    } catch (error) {
      status.textContent = error.message;
    } finally {
      controls.forEach(c => c.disabled = false);
    }
  });
})();
</script>"""
