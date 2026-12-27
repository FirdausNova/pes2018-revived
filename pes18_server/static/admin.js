(() => {
  const TAB_KEY = "pes18_admin_active_tab";
  const TAB_META = {
    ringkasan: ["Ringkasan", "Status server, metrik cepat, dan sesi online aktif"],
    akun: ["Pemain & Akun", "Kelola akun tersimpan, tautan SteamID64, dan pergantian akun"],
    turnamen: ["Turnamen", "Editor custom cup, banner/logo kompetisi, dan uji playoff"],
    myclub: ["myClub", "Special Agent, top-up GP/Coins, hadiah inbox, berita, dan klub"],
    liveupdate: ["LiveUpdate", "Hosting LIVE00000000.cpk dan kondisi mingguan pemain (A-E)"],
    patch: ["Patch Launcher", "Katalog CPK lokal dan pembaruan dlc/patch_manifest.json"],
    info: ["Info & Kebijakan", "Pengumuman Online Information dan Privacy Policy (EULA_PES)"],
  };

  function validTab(id) {
    return Boolean(id && document.querySelector(`.tab-panel[data-panel="${id}"]`));
  }

  function closeDrawer() {
    const sb = document.getElementById("admin-sidebar");
    const bd = document.getElementById("nav-backdrop");
    const btn = document.getElementById("nav-toggle");
    if (sb) sb.classList.remove("open");
    if (bd) bd.classList.remove("open");
    if (btn) btn.setAttribute("aria-expanded", "false");
  }

  let activeTabId = "ringkasan";

  function tr(key, args, fallback) {
    if (typeof window.pesAdminT === "function") return window.pesAdminT(key, args);
    return fallback !== undefined ? fallback : key;
  }

  function updateTopbarMeta(target) {
    const meta = TAB_META[target];
    if (!meta) return;
    const titleEl = document.getElementById("active-page-title");
    const subEl = document.getElementById("active-page-sub");
    if (titleEl) titleEl.textContent = tr(`tab.${target}.title`, null, meta[0]);
    if (subEl) subEl.textContent = tr(`tab.${target}.sub`, null, meta[1]);
  }

  function activateTab(tabId, updateHash) {
    const target = validTab(tabId) ? tabId : "ringkasan";
    activeTabId = target;
    document.querySelectorAll(".tab-panel[data-panel]").forEach((p) => {
      p.classList.toggle("active", p.dataset.panel === target);
    });
    document.querySelectorAll(".nav-btn[data-tab]").forEach((b) => {
      const on = b.dataset.tab === target;
      b.classList.toggle("active", on);
      if (on) b.setAttribute("aria-current", "page");
      else b.removeAttribute("aria-current");
    });
    updateTopbarMeta(target);
    try {
      sessionStorage.setItem(TAB_KEY, target);
    } catch (_err) {}
    if (updateHash && location.hash !== "#" + target) {
      history.replaceState(null, "", location.pathname + location.search + "#" + target);
    }
    closeDrawer();
  }

  function applyTableFilter(tableId) {
    const tbl = document.getElementById(tableId);
    if (!tbl || !tbl.tBodies.length) return;
    const tbody = tbl.tBodies[0];
    const searchEl = document.querySelector(`[data-search-target="${tableId}"]`);
    const filterEl = document.querySelector(`[data-filter-target="${tableId}"]`);
    const q = (searchEl ? searchEl.value : "").trim().toLowerCase();
    const fVal = (filterEl ? filterEl.value : "").trim().toLowerCase();
    const fCol = filterEl ? parseInt(filterEl.dataset.filterCol || "0", 10) : 0;

    let total = 0;
    let shown = 0;
    Array.from(tbody.rows).forEach((row) => {
      if (row.dataset.emptyRow === "1" || row.dataset.noMatchRow === "1") return;
      total += 1;
      const text = (row.textContent || "").toLowerCase();
      const matchQ = !q || text.includes(q);
      let matchF = true;
      if (fVal) {
        const cell = row.cells[fCol];
        const cellText = (cell ? cell.textContent : "").trim().toLowerCase();
        matchF = cellText === fVal || cellText.startsWith(fVal + " ");
      }
      const vis = matchQ && matchF;
      row.classList.toggle("hidden", !vis);
      if (vis) shown += 1;
    });

    let noMatch = tbody.querySelector('tr[data-no-match-row="1"]');
    if (total > 0 && shown === 0) {
      if (!noMatch) {
        noMatch = document.createElement("tr");
        noMatch.dataset.noMatchRow = "1";
        const cols = tbl.tHead && tbl.tHead.rows[0] ? tbl.tHead.rows[0].cells.length : 5;
        noMatch.innerHTML = `<td colspan="${cols}" class="muted"></td>`;
        tbody.appendChild(noMatch);
      }
      noMatch.cells[0].textContent = tr("empty.no_match", null, "Tidak ada data yang cocok dengan pencarian.");
      noMatch.classList.remove("hidden");
    } else if (noMatch) {
      noMatch.classList.add("hidden");
    }

    const badge = document.querySelector(`[data-search-count="${tableId}"]`);
    if (badge) {
      badge.textContent =
        total === 0
          ? tr("count.rows", { n: 0 }, "0 baris")
          : q || fVal
            ? tr("count.filtered", { s: shown, n: total }, `${shown} / ${total} baris`)
            : tr("count.rows", { n: total }, `${total} baris`);
    }
  }

  window.pesAdminActivateTab = (tabId) => activateTab(tabId, true);

  window.editCup = (cid) => {
    const c = (window.PES_CUPS || {})[cid];
    if (!c) return;
    activateTab("turnamen", true);
    document.getElementById("editor-title").textContent = "Edit Cup #" + cid + " — " + c.compe_name;
    document.getElementById("cup-form").action = "/admin/cup/update";
    document.getElementById("f_compe_id").value = cid;
    document.getElementById("f_compe_name").value = c.compe_name || "";
    document.getElementById("f_compe_mode").value = c.compe_mode || "NORMAL";
    document.getElementById("f_compe_kind").value = c.compe_kind || "WEPES_CLUB_OPEN";
    document.getElementById("f_compe_license").value = c.compe_license || "NO_LICENSE";
    document.getElementById("f_gametime_pre").value = c.gametime_pre || "TIME_10";
    document.getElementById("f_gametime_playoff").value = c.gametime_playoff || "TIME_10";
    document.getElementById("f_gametime_final").value = c.gametime_final || "TIME_10";
    document.getElementById("f_condition").value = c.condition || "NORMAL";
    document.getElementById("f_duration_minutes").value = c.duration_minutes || 60;
    document.getElementById("f_player_capacity").value = c.player_capacity || 100;
    document.getElementById("f_category").value = c.category || "";
    document.getElementById("f_use_club").checked = c.use_club === "YES";
    document.getElementById("f_use_national").checked = c.use_national === "YES";
    document.getElementById("f_is_equalization").checked = c.is_equalization === "YES";
    document.getElementById("f_is_e_sports").checked = c.is_e_sports === "YES";
    document.getElementById("f_is_coach_mode").checked = c.is_coach_mode === "YES";
    document.getElementById("f_is_random_selection").checked = c.is_random_selection === "YES";
    document.getElementById("f_enabled").checked = Boolean(c.enabled);
    document.getElementById("btn-submit-cup").textContent = "Save Cup #" + cid;
    document.getElementById("btn-cancel-edit").classList.remove("hidden");
    document.getElementById("cup-editor-card").scrollIntoView({ behavior: "smooth" });
  };

  window.resetEditor = () => {
    document.getElementById("editor-title").textContent = "Create Custom Cup";
    document.getElementById("cup-form").action = "/admin/cup/create";
    document.getElementById("cup-form").reset();
    document.getElementById("f_compe_id").value = "";
    document.getElementById("f_use_club").checked = true;
    document.getElementById("f_use_national").checked = true;
    document.getElementById("f_enabled").checked = true;
    document.getElementById("btn-submit-cup").textContent = "+ Create Custom Cup";
    document.getElementById("btn-cancel-edit").classList.add("hidden");
  };

  window.uploadAsset = async (compeId, kind) => {
    const input = document.getElementById("f_" + compeId + "_" + kind);
    if (!input || !input.files || !input.files[0]) {
      alert("Pilih file PNG terlebih dahulu.");
      return;
    }
    const file = input.files[0];
    if (file.size > 262144) {
      alert("Ukuran PNG maksimal 256 KB (batas PES 2018). Ukuran saat ini: " + file.size + " bytes.");
      return;
    }
    const res = await fetch("/admin/upload_banner?compe_id=" + compeId + "&kind=" + kind, {
      method: "POST",
      headers: { "Content-Type": "image/png" },
      body: file,
    });
    const data = await res.json();
    if (data.ok) {
      location.href = "/admin?msg=" + encodeURIComponent("Uploaded " + kind + " (" + data.message + ")") + "#turnamen";
    } else {
      alert("Upload gagal: " + (data.message || res.status));
    }
  };

  window.uploadLiveUpdate = async () => {
    const input = document.getElementById("f_dlc_cpk");
    const ver = document.getElementById("f_dlc_ver").value || "100";
    if (!input || !input.files || !input.files[0]) {
      alert("Pilih file .cpk terlebih dahulu.");
      return;
    }
    const file = input.files[0];
    if (file.size > 33554432) {
      alert("Ukuran LiveUpdate CPK maksimal 32 MB (batas RAM).");
      return;
    }
    const url = "/admin/dlc/upload?filename=" + encodeURIComponent(file.name) + "&version=" + encodeURIComponent(ver);
    const res = await fetch(url, { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file });
    const data = await res.json();
    if (data.ok) location.href = "/admin?msg=" + encodeURIComponent(data.message) + "#liveupdate";
    else alert("Upload gagal: " + (data.message || res.status));
  };

  window.mcToggleInboxFields = () => {
    const sel = document.getElementById("mc-in-type");
    if (!sel) return;
    const t = sel.value;
    const agentRow = document.getElementById("mc-in-agent-row");
    const scoutRow = document.getElementById("mc-in-scout-row");
    const itemRow = document.getElementById("mc-in-item-row");
    if (agentRow) agentRow.classList.toggle("hidden", !(t === "SPECIAL_AGENT" || t === "TOP_AGENT"));
    if (scoutRow) scoutRow.classList.toggle("hidden", t !== "SCOUT");
    if (itemRow) itemRow.classList.toggle("hidden", t !== "ITEM");
    const amt = document.getElementById("mc-in-amt");
    if (amt) {
      if (t === "GP" && amt.value === "1") amt.value = "10000";
      else if (t !== "GP" && t !== "PES_POINT") amt.value = "1";
    }
  };

  document.addEventListener("DOMContentLoaded", () => {
    document.documentElement.classList.add("js-tabs");

    let initial = (location.hash || "").replace(/^#/, "");
    if (!validTab(initial)) {
      try {
        initial = sessionStorage.getItem(TAB_KEY) || "ringkasan";
      } catch (_err) {
        initial = "ringkasan";
      }
    }
    activateTab(initial, false);

    document.querySelectorAll(".nav-btn[data-tab]").forEach((btn) => {
      btn.addEventListener("click", () => activateTab(btn.dataset.tab, true));
    });

    document.querySelectorAll("[data-goto]").forEach((btn) => {
      btn.addEventListener("click", () => activateTab(btn.dataset.goto, true));
    });

    window.addEventListener("hashchange", () => {
      const h = (location.hash || "").replace(/^#/, "");
      if (validTab(h)) activateTab(h, false);
    });

    const toggle = document.getElementById("nav-toggle");
    const closeBtn = document.getElementById("nav-close");
    const sidebar = document.getElementById("admin-sidebar");
    const backdrop = document.getElementById("nav-backdrop");
    if (toggle && sidebar && backdrop) {
      toggle.addEventListener("click", () => {
        const open = !sidebar.classList.contains("open");
        sidebar.classList.toggle("open", open);
        backdrop.classList.toggle("open", open);
        toggle.setAttribute("aria-expanded", open ? "true" : "false");
      });
      if (closeBtn) closeBtn.addEventListener("click", closeDrawer);
      backdrop.addEventListener("click", closeDrawer);
      document.addEventListener("keydown", (e) => {
        if (e.key === "Escape") closeDrawer();
      });
    }

    document.querySelectorAll("[data-dismiss-alert]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const box = btn.closest(".alert");
        if (box) box.remove();
      });
    });

    document.querySelectorAll("[data-search-target]").forEach((inp) => {
      const tid = inp.dataset.searchTarget;
      inp.addEventListener("input", () => applyTableFilter(tid));
      applyTableFilter(tid);
    });

    document.querySelectorAll("[data-filter-target]").forEach((sel) => {
      const tid = sel.dataset.filterTarget;
      sel.addEventListener("change", () => applyTableFilter(tid));
      applyTableFilter(tid);
    });

    document.addEventListener("pes-admin-lang-change", () => {
      updateTopbarMeta(activeTabId);
      document.querySelectorAll("[data-search-target]").forEach((inp) => {
        applyTableFilter(inp.dataset.searchTarget);
      });
    });

    document.addEventListener("click", (e) => {
      const btn = e.target.closest("button[data-confirm]");
      if (btn && !window.confirm(btn.dataset.confirm)) {
        e.preventDefault();
        e.stopImmediatePropagation();
      }
    });

    document.addEventListener("submit", (e) => {
      const form = e.target;
      if (form && form.dataset && form.dataset.confirm) {
        if (!window.confirm(form.dataset.confirm)) {
          e.preventDefault();
        }
      }
    });
  });
})();
