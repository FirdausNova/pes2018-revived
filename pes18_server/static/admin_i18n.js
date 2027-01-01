(() => {
  const LANG_KEY = "pes18_admin_lang";

  const DICT = {
    id: {
      "brand.sub": "Panel Server & Katalog",
      "status.online": "Server Online",
      "nav.ringkasan": "Ringkasan",
      "nav.akun": "Pemain/Akun",
      "nav.turnamen": "Turnamen",
      "nav.myclub": "myClub",
      "nav.liveupdate": "LiveUpdate",
      "nav.patch": "Patch Launcher",
      "nav.info": "Info",
      "tab.ringkasan.title": "Ringkasan",
      "tab.ringkasan.sub": "Status server, metrik cepat, dan sesi online aktif",
      "tab.akun.title": "Pemain & Akun",
      "tab.akun.sub": "Kelola akun tersimpan, tautan SteamID64, dan pergantian akun",
      "tab.turnamen.title": "Turnamen",
      "tab.turnamen.sub": "Editor custom cup, banner/logo kompetisi, dan uji playoff",
      "tab.myclub.title": "myClub",
      "tab.myclub.sub": "Special Agent, top-up GP/Coins, hadiah inbox, berita, dan klub",
      "tab.liveupdate.title": "LiveUpdate",
      "tab.liveupdate.sub": "Hosting LIVE00000000.cpk dan kondisi mingguan pemain (A-E)",
      "tab.patch.title": "Patch Launcher",
      "tab.patch.sub": "Katalog CPK lokal dan pembaruan dlc/patch_manifest.json",
      "tab.info.title": "Info & Kebijakan",
      "tab.info.sub": "Pengumuman Online Information dan Privacy Policy (EULA_PES)",
      "tag.ok": "Berhasil",
      "tag.err": "Gagal",
      "tag.info": "Info",
      "metric.sessions": "Sesi Online Aktif",
      "metric.sessions_sub": "Koneksi TCP game saat ini",
      "metric.accounts": "Akun Tersimpan",
      "metric.accounts_sub": "Database pemain & SteamID",
      "metric.cups": "Turnamen",
      "metric.cups_sub": "Kompetisi online & custom cup",
      "metric.liveupdate": "LiveUpdate",
      "metric.liveupdate_empty": "Belum ada CPK",
      "metric.patch": "Patch Launcher",
      "metric.patch_sub": "CPK aktif di patch_manifest.json",
      "metric.liveform": "Weekly Form",
      "metric.liveform_sub": "Pemain kondisi A–E",
      "sec.global_ctrl": "Kontrol Sesi Global",
      "sec.global_ctrl_sub": "Peringatan: kedua tombol di bawah memutus sesi seluruh pemain yang sedang terhubung.",
      "sec.active_sessions": "Sesi Online Aktif",
      "sec.accounts": "Akun & Pemain Tersimpan",
      "sec.accounts_sub": "Peringatan: tombol Use This Account mengganti akun aktif global untuk seluruh pemain dan memutus sesi aktif.",
      "sec.cup_editor": "Buat Custom Cup",
      "sec.cups": "Kompetisi Online & Banner / Logo Kustom",
      "sec.guide_summary": "Panduan Ukuran Gambar Banner & Logo (PES 2018 UtilDlImg / libpng)",
      "sec.patch_unreg": "File CPK Belum Terdaftar di Disk",
      "sec.patch_editor": "Tambah / Edit Entri Katalog",
      "sec.mc_topup": "Quick Top-Up GP / myClub Coins",
      "btn.logout_all": "Logout Active Session",
      "btn.logout_new": "Logout & Create New Account",
      "btn.use_account": "Use This Account",
      "btn.promote_admin": "Jadikan Admin",
      "btn.demote_admin": "Cabut Admin",
      "btn.reset_password": "Reset Password",
      "btn.delete_pp": "Hapus PP",
      "btn.rescan_cpk": "Rescan Local CPK",
      "btn.rehash_all": "Rehash Semua CPK",
      "btn.save_patch": "Simpan & Perbarui Manifest",
      "btn.reset_form": "Reset Form",
      "btn.clear_all": "Hapus Semua",
      "btn.delete_cpk": "Hapus CPK",
      "btn.upload_dlc": "Upload LiveUpdate CPK (≤ 32 MB)",
      "btn.create_cup": "+ Buat Custom Cup",
      "btn.cancel_edit": "Batal Edit",
      "btn.publish_info": "+ Terbitkan Pengumuman",
      "btn.save_eula": "Simpan Privacy Policy",
      "btn.reset_eula": "Reset ke Bawaan",
      "btn.create_agent": "+ Buat Special Agent",
      "btn.grant_topup": "+ Tambah GP/Coins",
      "btn.send_inbox": "+ Kirim ke Inbox",
      "btn.publish_mc_news": "+ Terbitkan Berita myClub",
      "btn.save_club": "Simpan Klub",
      "cpk.missing_hint": "Katalog CPK game lokal belum termuat, sehingga nama tampil sebagai Player #... / Club #.... Isi pes_game_dir di config.json lalu restart run_server.py atau klik Rescan Local CPK.",
      "ph.search_sessions": "Cari peer, username, account ID, PID...",
      "ph.search_accounts": "Cari account ID, username, SteamID64, atau nama pemain...",
      "ph.search_cups": "Cari nama cup, ID, mode, atau status...",
      "ph.search_agents": "Cari nama agent, ID, liga, atau klub...",
      "ph.search_mc_news": "Cari judul, kategori, atau isi berita myClub...",
      "ph.search_liveform": "Cari nama pemain, ID, atau klub...",
      "ph.search_patches": "Cari nama CPK, judul, kategori, versi...",
      "ph.search_info": "Cari judul, tipe, atau isi pengumuman...",
      "ph.login_name": "Nama pemain ber-role admin",
      "ph.login_pass": "Masukkan kata sandi",
      "ph.login_token": "Masukkan admin_token",
      "empty.sessions": "Belum ada sesi online aktif saat ini.",
      "empty.accounts": "Belum ada akun tersimpan.",
      "empty.cups": "Belum ada kompetisi — buat baru di form atas.",
      "empty.agents": "Belum ada Special Agent yang dikonfigurasi.",
      "empty.mc_news": "Belum ada berita myClub kustom (memakai ticker bawaan).",
      "empty.liveform": "Belum ada rating kondisi mingguan yang diatur.",
      "empty.patches": "Belum ada entri katalog patch — letakkan file .cpk di folder dlc/ lalu tambahkan di form bawah.",
      "empty.info": "Belum ada pengumuman.",
      "empty.unreg_cpk": "Tidak ada file .cpk baru yang belum terdaftar di folder dlc/.",
      "empty.no_match": "Tidak ada data yang cocok dengan pencarian.",
      "patch.req_none": "Tidak ada",
      "patch.req_empty": "Belum ada CPK lain di katalog.",
      "sec.weekly_auto": "LiveUpdate Mingguan Otomatis",
      "sec.weekly_auto_sub": "Jadwal: setiap Kamis 08:00 UTC (15.00 WIB) — acak penuh A–E (20% per huruf, tanpa Legend, maks 19.200 pemain) lalu publish otomatis tanpa mematikan server.",
      "weekly.next_label": "Jadwal Berikutnya (Kamis 08:00 UTC / 15.00 WIB)",
      "weekly.last_label": "Publish Otomatis Terakhir",
      "weekly.never": "Belum pernah",
      "btn.weekly_enable": "Aktifkan",
      "btn.weekly_disable": "Nonaktifkan",
      "btn.weekly_run_now": "Acak sekarang",
      "confirm.weekly_run_now": "Acak penuh kondisi A-E semua pemain non-Legend dan langsung publish LiveUpdate versi baru sekarang? Aksi ini akan MENIMPA seluruh setelan kondisi manual yang ada. Lanjutkan?",
      "count.rows": "{n} baris",
      "count.filtered": "{s} / {n} baris",
      "confirm.logout": "Putuskan semua sesi pemain yang sedang online sekarang?",
      "confirm.new_account": "PERINGATAN: Aksi ini berlaku untuk SEMUA pemain! Semua sesi aktif akan diputus dan login berikutnya akan membuat akun baru. Lanjutkan?",
      "confirm.use_account": "PERINGATAN: Aksi ini berlaku untuk SEMUA pemain! Server akan mengganti akun aktif global ke akun #{id} ({name}) dan memutus semua sesi yang sedang berjalan. Lanjutkan?",
      "confirm.unlink_steam": "Putuskan tautan SteamID64 dari akun #{id} ({name})?",
      "confirm.unlink_launcher": "Putuskan tautan ID Pemain launcher dari akun #{id} ({name})?",
      "confirm.set_role": "Ubah role akun #{id} ({name}) menjadi {role}?",
      "confirm.reset_password": "Reset kata sandi akun #{id} ({name}) dan cabut semua sesi aktif? Pemain harus membuat kata sandi baru lewat launcher.",
      "confirm.delete_pp": "Hapus foto profil (PP) akun #{id} ({name})?",
      "confirm.reset_asset": "Reset {kind} untuk kompetisi #{id} ke bawaan PES 2018?",
      "confirm.reset_timer": "Reset countdown timer untuk cup #{id} ({name})?",
      "confirm.delete_cup": "Hapus cup #{id} ({name}) secara permanen?",
      "confirm.playoff_start": "[Test Only] Mulai Knockout Playoff untuk cup #{id} sekarang?",
      "confirm.playoff_reset": "[Test Only] Kembalikan cup #{id} ke fase Qualifier?",
      "confirm.delete_dlc": "Hapus LiveUpdate CPK yang aktif?",
      "confirm.clear_liveform": "Hapus seluruh rating kondisi mingguan (A-E)?",
      "confirm.remove_liveform": "Hapus pemain #{id} ({name}) dari daftar kondisi mingguan?",
      "confirm.remove_patch": "Hapus entri '{name}' dari katalog? File .cpk di folder dlc/ TIDAK akan dihapus.",
      "confirm.delete_info": "Hapus pengumuman #{id}?",
      "confirm.reset_eula": "Reset Privacy Policy / EULA_PES kembali ke teks bawaan?",
      "confirm.delete_agent": "Hapus Special Agent #{id} ({name})?",
      "confirm.delete_mc_news": "Hapus berita myClub #{id}?",
      "login.title": "Login Panel Admin",
      "login.sub": "Masuk dengan akun admin (nama pemain & kata sandi) atau admin_token cadangan.",
      "login.name_label": "Nama Pemain (Admin)",
      "login.pass_label": "Kata Sandi",
      "login.submit_account": "Masuk dengan Akun Admin",
      "login.token_summary": "Cadangan: Masuk dengan admin_token",
      "login.label": "Admin Token",
      "login.submit": "Masuk",
    },
    en: {
      "brand.sub": "Server & Catalog Console",
      "status.online": "Server Online",
      "nav.ringkasan": "Overview",
      "nav.akun": "Players / Accounts",
      "nav.turnamen": "Tournaments",
      "nav.myclub": "myClub",
      "nav.liveupdate": "LiveUpdate",
      "nav.patch": "Patch Launcher",
      "nav.info": "Info",
      "tab.ringkasan.title": "Overview",
      "tab.ringkasan.sub": "Server health, live metrics, and active online sessions",
      "tab.akun.title": "Players & Accounts",
      "tab.akun.sub": "Manage saved accounts, SteamID64 links, and active account switch",
      "tab.turnamen.title": "Tournaments",
      "tab.turnamen.sub": "Custom cup editor, competition banners/logos, and playoff tests",
      "tab.myclub.title": "myClub",
      "tab.myclub.sub": "Special Agents, GP/Coins top-up, inbox gifts, news, and clubs",
      "tab.liveupdate.title": "LiveUpdate",
      "tab.liveupdate.sub": "LIVE00000000.cpk hosting and weekly player form ratings (A-E)",
      "tab.patch.title": "Patch Launcher",
      "tab.patch.sub": "Local CPK catalog and atomic dlc/patch_manifest.json management",
      "tab.info.title": "Info & Policy",
      "tab.info.sub": "Online Information announcements and Privacy Policy (EULA_PES)",
      "tag.ok": "Success",
      "tag.err": "Error",
      "tag.info": "Info",
      "metric.sessions": "Active Sessions",
      "metric.sessions_sub": "Live TCP game connections",
      "metric.accounts": "Saved Accounts",
      "metric.accounts_sub": "Players & SteamID database",
      "metric.cups": "Tournaments",
      "metric.cups_sub": "Online competitions & custom cups",
      "metric.liveupdate": "LiveUpdate",
      "metric.liveupdate_empty": "No CPK hosted",
      "metric.patch": "Patch Launcher",
      "metric.patch_sub": "Active CPKs in patch_manifest.json",
      "metric.liveform": "Weekly Form",
      "metric.liveform_sub": "Players with A–E ratings",
      "sec.global_ctrl": "Global Session Controls",
      "sec.global_ctrl_sub": "Warning: both buttons below disconnect every currently connected player.",
      "sec.active_sessions": "Active Online Sessions",
      "sec.accounts": "Saved Accounts & Players",
      "sec.accounts_sub": "Warning: Use This Account changes the global active account for ALL players and disconnects active sessions.",
      "sec.cup_editor": "Create Custom Cup",
      "sec.cups": "Online Competitions & Custom Banners / Logos",
      "sec.guide_summary": "Banner & Logo Image Size Guide (PES 2018 UtilDlImg / libpng)",
      "sec.patch_unreg": "Unregistered CPKs on Disk",
      "sec.patch_editor": "Add / Edit Catalog Entry",
      "sec.mc_topup": "Quick Top-Up GP / myClub Coins",
      "btn.logout_all": "Logout Active Session",
      "btn.logout_new": "Logout & Create New Account",
      "btn.use_account": "Use This Account",
      "btn.promote_admin": "Make Admin",
      "btn.demote_admin": "Revoke Admin",
      "btn.reset_password": "Reset Password",
      "btn.delete_pp": "Delete PP",
      "btn.rescan_cpk": "Rescan Local CPK",
      "btn.rehash_all": "Rehash All CPKs",
      "btn.save_patch": "Save & Update Manifest",
      "btn.reset_form": "Reset Form",
      "btn.clear_all": "Clear All",
      "btn.delete_cpk": "Delete CPK",
      "btn.upload_dlc": "Upload LiveUpdate CPK (≤ 32 MB)",
      "btn.create_cup": "+ Create Custom Cup",
      "btn.cancel_edit": "Cancel Edit",
      "btn.publish_info": "+ Publish Announcement",
      "btn.save_eula": "Save Privacy Policy",
      "btn.reset_eula": "Reset to Default",
      "btn.create_agent": "+ Create Special Agent",
      "btn.grant_topup": "+ Grant GP/Coins",
      "btn.send_inbox": "+ Send to Inbox",
      "btn.publish_mc_news": "+ Publish myClub News",
      "btn.save_club": "Save Club",
      "cpk.missing_hint": "Local game CPK catalog is not loaded, so names fall back to Player #... / Club #.... Set pes_game_dir in config.json and restart run_server.py, or click Rescan Local CPK.",
      "ph.search_sessions": "Search peer, username, account ID, PID...",
      "ph.search_accounts": "Search account ID, username, SteamID64, or player name...",
      "ph.search_cups": "Search cup name, ID, mode, or status...",
      "ph.search_agents": "Search agent name, ID, league, or club...",
      "ph.search_mc_news": "Search myClub news title, category, or body...",
      "ph.search_liveform": "Search player name, ID, or club...",
      "ph.search_patches": "Search CPK filename, title, category, version...",
      "ph.search_info": "Search announcement title, type, or body...",
      "ph.login_name": "Admin player name",
      "ph.login_pass": "Enter password",
      "ph.login_token": "Enter admin_token",
      "empty.sessions": "No active online sessions right now.",
      "empty.accounts": "No saved accounts yet.",
      "empty.cups": "No competitions yet — create one above.",
      "empty.agents": "No Special Agents configured.",
      "empty.mc_news": "No custom myClub news yet (using built-in ticker).",
      "empty.liveform": "No weekly condition ratings configured yet.",
      "empty.patches": "No patch catalog entries yet — place .cpk files in dlc/ and add them below.",
      "empty.info": "No announcements yet.",
      "empty.unreg_cpk": "No unregistered .cpk files detected in dlc/.",
      "empty.no_match": "No matching records found.",
      "patch.req_none": "None",
      "patch.req_empty": "No other CPKs in catalog yet.",
      "sec.weekly_auto": "Automatic Weekly LiveUpdate",
      "sec.weekly_auto_sub": "Schedule: every Thursday 08:00 UTC (15:00 WIB) — full random A–E (20% each, excluding Legends, up to 19,200 players) and auto-publish without stopping the server.",
      "weekly.next_label": "Next Scheduled Run (Thu 08:00 UTC / 15:00 WIB)",
      "weekly.last_label": "Last Automatic Publish",
      "weekly.never": "Never",
      "btn.weekly_enable": "Enable",
      "btn.weekly_disable": "Disable",
      "btn.weekly_run_now": "Randomize Now",
      "confirm.weekly_run_now": "Fully randomize A-E conditions for all non-Legend players and immediately publish a new LiveUpdate version? This will OVERWRITE all manual condition settings. Continue?",
      "count.rows": "{n} rows",
      "count.filtered": "{s} / {n} rows",
      "confirm.logout": "Disconnect all currently online players now?",
      "confirm.new_account": "WARNING: This action applies to ALL players! Every active session will be disconnected and the next login will create a new account. Continue?",
      "confirm.use_account": "WARNING: This action applies to ALL players! The server will switch the global active account to #{id} ({name}) and disconnect all active sessions. Continue?",
      "confirm.unlink_steam": "Unlink SteamID64 from account #{id} ({name})?",
      "confirm.unlink_launcher": "Unlink launcher Player ID from account #{id} ({name})?",
      "confirm.set_role": "Change role of account #{id} ({name}) to {role}?",
      "confirm.reset_password": "Reset password for account #{id} ({name}) and revoke ALL active sessions? The player must create a new password via the launcher.",
      "confirm.delete_pp": "Delete profile picture (PP) for account #{id} ({name})?",
      "confirm.reset_asset": "Reset {kind} for competition #{id} back to PES 2018 default?",
      "confirm.reset_timer": "Reset countdown timer for cup #{id} ({name})?",
      "confirm.delete_cup": "Permanently delete cup #{id} ({name})?",
      "confirm.playoff_start": "[Test Only] Start Knockout Playoff for cup #{id} now?",
      "confirm.playoff_reset": "[Test Only] Restore cup #{id} back to Qualifier phase?",
      "confirm.delete_dlc": "Delete the active LiveUpdate CPK?",
      "confirm.clear_liveform": "Clear all weekly condition ratings (A-E)?",
      "confirm.remove_liveform": "Remove player #{id} ({name}) from weekly condition list?",
      "confirm.remove_patch": "Remove entry '{name}' from catalog? The .cpk file in dlc/ will NOT be deleted.",
      "confirm.delete_info": "Delete announcement #{id}?",
      "confirm.reset_eula": "Reset Privacy Policy / EULA_PES back to default text?",
      "confirm.delete_agent": "Delete Special Agent #{id} ({name})?",
      "confirm.delete_mc_news": "Delete myClub news #{id}?",
      "login.title": "Admin Panel Login",
      "login.sub": "Sign in with an admin account (player name & password) or fallback admin_token.",
      "login.name_label": "Player Name (Admin)",
      "login.pass_label": "Password",
      "login.submit_account": "Sign In with Admin Account",
      "login.token_summary": "Fallback: Sign in with admin_token",
      "login.label": "Admin Token",
      "login.submit": "Sign In",
    },
  };

  let currentLang = "id";

  function detectLang() {
    const qs = new URLSearchParams(location.search);
    const q = (qs.get("lang") || "").toLowerCase();
    if (q === "id" || q === "en") return q;
    try {
      const saved = (localStorage.getItem(LANG_KEY) || "").toLowerCase();
      if (saved === "id" || saved === "en") return saved;
    } catch (_err) {}
    return "id";
  }

  function formatTemplate(str, args) {
    if (!args) return str;
    return String(str).replace(/\{(\w+)\}/g, (_m, k) => (args[k] !== undefined ? String(args[k]) : ""));
  }

  function t(key, args) {
    const pack = DICT[currentLang] || DICT.id;
    const raw = pack[key] !== undefined ? pack[key] : (DICT.id[key] !== undefined ? DICT.id[key] : key);
    return formatTemplate(raw, args);
  }

  function applyTranslations() {
    document.documentElement.lang = currentLang;
    document.querySelectorAll("[data-lang-btn]").forEach((btn) => {
      const active = btn.dataset.langBtn === currentLang;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    });
    document.querySelectorAll("[data-i18n]").forEach((el) => {
      el.textContent = t(el.dataset.i18n);
    });
    document.querySelectorAll("[data-i18n-ph]").forEach((el) => {
      el.setAttribute("placeholder", t(el.dataset.i18nPh));
    });
    document.querySelectorAll("[data-i18n-confirm]").forEach((el) => {
      let args = null;
      if (el.dataset.i18nArgs) {
        try { args = JSON.parse(el.dataset.i18nArgs); } catch (_err) {}
      }
      el.dataset.confirm = t(el.dataset.i18nConfirm, args);
    });
    document.dispatchEvent(new CustomEvent("pes-admin-lang-change", { detail: { lang: currentLang } }));
  }

  function setLang(lang) {
    currentLang = lang === "en" ? "en" : "id";
    try { localStorage.setItem(LANG_KEY, currentLang); } catch (_err) {}
    applyTranslations();
  }

  window.PES_I18N = DICT;
  window.pesAdminLang = () => currentLang;
  window.pesAdminT = t;
  window.pesAdminSetLang = setLang;

  document.addEventListener("DOMContentLoaded", () => {
    currentLang = detectLang();
    document.querySelectorAll("[data-lang-btn]").forEach((btn) => {
      btn.addEventListener("click", () => setLang(btn.dataset.langBtn));
    });
    applyTranslations();
  });
})();
