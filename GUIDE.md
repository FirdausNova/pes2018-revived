# Panduan Setup Server — PES 2018 Revived

Panduan lengkap langkah demi langkah untuk menjalankan private server **PES 2018 Revived** dari nol — baik untuk main sendiri di **1 PC**, mabar di **LAN / Wi-Fi**, maupun di-host di **VPS publik**.

> **Catatan penting:** Server ini memakai **Python 3.10+ bawaan (stdlib)**, jadi **tidak perlu `pip install`** paket apa pun. File game/CPK **tidak** disertakan di repo ini — setiap pemain tetap memakai instalasi PES 2018 masing-masing.

---

## Ringkasan Cepat (5 Langkah Utama)

1. Install **Python 3.10+** dan download repo ini.
2. Sesuaikan `"public_host"` di `config.json` dengan IP server kamu.
3. Jalankan `run_server.py` (port `80`, `10000`, `3478`, `15000`).
4. Buka 4 port tersebut di Firewall *(hanya perlu jika main lewat LAN atau VPS)*.
5. Arahkan 8 domain Konami di file `hosts` PC pemain ke IP server, lalu buka PES 2018.

---

## Persyaratan Awal

- **OS Server:** Windows 10/11, Linux (Ubuntu/Debian/Arch), atau macOS.
- **Python:** versi **3.10 atau lebih baru** (cek dengan `python --version` atau `python3 --version`).
- **Client Game:** **Pro Evolution Soccer 2018 (PC x64, Patch 1.05.00, Data Pack 4.00)**.
- **Port kosong:** Pastikan port **HTTP `80`** tidak sedang dipakai aplikasi lain (seperti XAMPP, Apache, IIS, atau Nginx).
- **Hak akses Admin / `sudo`:** Diperlukan untuk membuka port `80` dan mengedit file `hosts`.

---

## Langkah 1 — Download Server

Pilih salah satu cara di bawah:

- **Pakai Git (disarankan):**
  ```powershell
  git clone https://github.com/FirdausNova/pes2018-revived.git
  cd pes2018-revived
  ```
- **Tanpa Git:** Klik tombol **Code → Download ZIP** di GitHub, lalu ekstrak ke folder yang mudah diakses (misal `C:\pes2018-revived` atau `/opt/pes2018-revived`).

---

## Langkah 2 — Pilih Skenario & Atur `config.json`

Buka file `config.json` dengan Notepad / VS Code. Bagian paling penting yang **wajib** kamu cek hanyalah **`public_host`** dan **`http_port`**:

| Skenario | Nilai `"public_host"` | Cara mencari IP |
|---|---|---|
| **A. Main di 1 PC saja** (atau 2 window di PC yang sama) | `"127.0.0.1"` | Tidak perlu cek, langsung pakai `127.0.0.1` |
| **B. Main bareng di LAN / Wi-Fi** (2+ PC satu jaringan) | `"192.168.x.x"` *(IP LAN PC server)* | Windows: ketik `ipconfig` (lihat **IPv4 Address**)<br>Linux: ketik `hostname -I` |
| **C. VPS / Internet Publik** | `"<IP_PUBLIK_VPS>"` | Lihat IPv4 publik di panel VPS |

> **Kenapa `"public_host"` harus tepat?**
> Saat login, server memberi tahu PES 2018 alamat URL avatar, banner, ranking, dan alamat UDP GameRelay (Co-op / Team Play 11v11) berdasarkan nilai `public_host`. Jika salah isi (misalnya masih `127.0.0.1` saat main lewat LAN), PC teman tidak akan bisa memuat banner atau masuk match Co-op / Team Play.

### Contoh `config.json` untuk 1 PC atau LAN

```json
{
  "server": {
    "bind_host": "0.0.0.0",
    "public_host": "<SERVER_IP>",
    "gate_tcp_port": 10000,
    "http_port": 80,
    "stun_udp_port": 3478,
    "gamerelay_udp_port": 15000,
    "db_path": "pes18_revived.db",
    "log_level": "INFO"
  }
}
```

Ganti `<SERVER_IP>` sesuai tabel skenario di atas (misalnya `"127.0.0.1"` atau `"192.168.1.10"`). Biarkan bagian `"game"`, `"server_env"`, dan `"lobbies"` tetap default.

> **Penting:** PES 2018 selalu menghubungi HTTP di **port `80`** (tidak bisa diganti di dalam game). Jadi pastikan `"http_port": 80` di `config.json` atau selalu kirim `--http-port 80` saat menjalankan server.

---

## Langkah 3 — Jalankan Server

### Di Windows (PowerShell — **Run as Administrator**)

```powershell
cd C:\pes2018-revived
python -u run_server.py --tcp-port 10000 --http-port 80 --stun-port 3478 --gamerelay-port 15000
```

*(Opsional, sangat disarankan jika server dan game ada di PC yang sama)* — tambahkan `--pes-dir` agar katalog pemain/manajer **myClub** otomatis membaca database CPK lokal kamu (baik Vanilla DP4 maupun Custom Patch seperti SmokePatch):

```powershell
python -u run_server.py --tcp-port 10000 --http-port 80 --stun-port 3478 --gamerelay-port 15000 --pes-dir "E:\Pro Evolution Soccer 2018"
```

### Di Linux / VPS

```bash
cd /opt/pes2018-revived
sudo python3 -u run_server.py --tcp-port 10000 --http-port 80 --stun-port 3478 --gamerelay-port 15000
```

> **Tips Linux (tanpa `sudo`):** Jika tidak ingin menjalankan Python sebagai `root`, beri izin bind port 80 sekali saja:
> ```bash
> sudo setcap 'cap_net_bind_service=+ep' "$(readlink -f "$(which python3)")"
> ```
> Setelah itu cukup jalankan `python3 -u run_server.py --http-port 80`.

### Tanda Server Berhasil Berjalan

Jika semua normal, kamu akan melihat 5 baris log ini di terminal:

```text
[INFO] pes18.tcp: PES 2018 Gate/Lobby TCP server listening on ('0.0.0.0', 10000)
[INFO] pes18.http: PES 2018 HTTP server (NTL/AuthSteam/Info) listening on ('0.0.0.0', 80)
[INFO] pes18.stun: PES 2018 UDP STUN server listening on ('0.0.0.0', 3478)
[INFO] pes18.gamerelay: PES 2018 UDP GameRelay (SC/Lltcp) server listening on ('0.0.0.0', 15000)
[INFO] root: PES 2018 Revived ready (...). Press Ctrl+C to stop.
```

Biarkan jendela terminal ini tetap terbuka selama bermain. Tekan `Ctrl+C` untuk mematikan server dengan aman.

---

## Langkah 4 — Buka Firewall *(Khusus LAN & VPS)*

Kalau kamu hanya main di **1 PC (`127.0.0.1`)**, lewati langkah ini.

Jika ada PC lain di LAN atau pemain dari internet, buka **4 port** ini di PC/VPS server:

| Port | Protokol | Fungsi |
|---:|---|---|
| **10000** | TCP | Gate, Login, Lobby, Room, myClub, Competition |
| **80** | TCP | GateInfo, AuthSteam, Avatar, Banner, Ranking, Portal & `/admin` |
| **3478** | UDP | STUN (deteksi NAT untuk match P2P 1v1) |
| **15000** | UDP | GameRelay `Lltcp` (wajib untuk **Online Co-op** & **Team Play 11v11**) |

### Windows Firewall (PowerShell — **Run as Administrator**)

```powershell
New-NetFirewallRule -DisplayName "PES18 Gate TCP" -Direction Inbound -Protocol TCP -LocalPort 10000 -Action Allow
New-NetFirewallRule -DisplayName "PES18 HTTP" -Direction Inbound -Protocol TCP -LocalPort 80 -Action Allow
New-NetFirewallRule -DisplayName "PES18 STUN UDP" -Direction Inbound -Protocol UDP -LocalPort 3478 -Action Allow
New-NetFirewallRule -DisplayName "PES18 GameRelay UDP" -Direction Inbound -Protocol UDP -LocalPort 15000 -Action Allow
```

### Linux UFW (Ubuntu / Debian)

```bash
sudo ufw allow 10000/tcp
sudo ufw allow 80/tcp
sudo ufw allow 3478/udp
sudo ufw allow 15000/udp
```

*(Jika memakai VPS cloud seperti AWS / GCP / Oracle / Alibaba, buka juga ke-4 port tersebut di Security Group / Firewall dashboard penyedia VPS kamu.)*

---

## Langkah 5 — Atur File `hosts` di Setiap PC Pemain

Langkah ini dilakukan di **semua PC yang menjalankan `PES2018.exe`** (termasuk PC server jika kamu juga main di PC yang sama).

1. Buka **Notepad** dengan klik kanan → **Run as Administrator**.
2. Klik **File → Open**, lalu buka:
   - **Windows:** `C:\Windows\System32\drivers\etc\hosts` *(ubah filter kanan bawah dari `Text Documents (*.txt)` ke **`All Files (*.*)`** agar file `hosts` terlihat)*.
   - **Linux / Wine:** `/etc/hosts` (`sudo nano /etc/hosts`).
3. Tambahkan 8 baris ini di paling bawah (ganti `<SERVER_IP>` dengan IP server kamu, misalnya `127.0.0.1` atau `192.168.1.10`):

   ```text
   <SERVER_IP> pes18-pc-gate.cs.konami.net
   <SERVER_IP> pes18-pc-stun.cs.konami.net
   <SERVER_IP> ntl.service.konami.net
   <SERVER_IP> ntljp.service.konami.net
   <SERVER_IP> ntleu.service.konami.net
   <SERVER_IP> ntlus.service.konami.net
   <SERVER_IP> info.service.konami.net
   <SERVER_IP> pes18-trial.cs.konami.net
   ```

4. Simpan (**Ctrl+S**), lalu jalankan flush DNS di Command Prompt / PowerShell agar perubahan langsung aktif:
   ```powershell
   ipconfig /flushdns
   ```

---

## Langkah 6 — Tes Koneksi & Mulai Main!

Sebelum membuka game, lakukan 2 cek cepat dari browser di PC pemain:

1. **Cek Server Hidup:** Buka `http://<SERVER_IP>/health` → harus muncul JSON berisi `"status": "ok"`.
2. **Cek File `hosts` Benar:** Buka `http://ntl.service.konami.net/health` → harus menampilkan halaman yang sama. *(Jika gagal/timeout, berarti file `hosts` belum tersimpan benar atau belum di-flush.)*
3. **Buka Halaman Web Server:**
   - **Portal Pemain & Panduan:** `http://<SERVER_IP>/`
   - **Web Admin Panel:** `http://<SERVER_IP>/admin` *(kelola akun, Special Agent myClub, kirim hadiah Inbox, berita/popup, Custom Cup & banner/logo, upload LiveUpdate)*

Sekarang buka **PES 2018**, masuk ke mode online mana saja (**Friendly Match Lobby**, **Quick Match**, **Online Divisions**, **Online Competition**, **PES LEAGUE**, **Online Co-op**, **myClub**, atau **Team Play Lobby 11v11**). Akun akan dibuat otomatis saat login pertama kali!

---

## Panduan Tambahan (Opsional)

### 1. Main 2 PC / LAN dengan Copy Game yang Sama (Auto-Slot)
- Kamu tidak perlu repot ubah SteamID secara manual untuk tes LAN:
  - PC yang berjalan di host server (`127.0.0.1` / IP server) otomatis memakai **slot 1**.
  - PC lain di LAN yang memakai SteamID sama otomatis dibuatkan **slot 2, 3, dst.** dengan akun dan `pid` terpisah.
  - Membuka 2 window PES 2018 bersamaan di 1 PC juga sudah didukung (handoff FIFO 5 detik).
- Kamu juga bisa membuat/mengganti akun aktif lewat **Web Admin Panel** (`/admin`).

### 2. Menggunakan Custom Patch (SmokePatch, dll.)
- **Syarat wajib mabar:** Semua PC pemain harus memakai **database CPK yang sama** supaya tidak terjadi desync saat kickoff.
- Untuk menyamakan folder `download/` antar PC secara otomatis (lengkap dengan backup `DpFileList.bin.orig_dp4`), gunakan tool bawaan `tools/install_patch.py`:
  ```powershell
  # Di PC Server: buat manifest dari folder download kamu
  python tools/install_patch.py make-manifest --download-dir "E:\Pro Evolution Soccer 2018\download" --out dlc/patch_manifest.json

  # Di PC Teman: sinkronisasi langsung dari server via HTTP
  python tools/install_patch.py install --target "D:\Pro Evolution Soccer 2018" --from-server "http://<SERVER_IP>/dlc"
  ```
- Detail teknis aturan patch PES 2018 bisa dibaca di [docs/CUSTOM_PATCHES.md](docs/CUSTOM_PATCHES.md).

### 3. Mengamankan Server Sebelum Dibuka ke VPS / Internet Publik
Secara default, `/admin` dan `/api/*` terbuka tanpa login agar praktis di LAN. **Sebelum membuka server ke internet publik**, tambahkan pengaturan keamanan ini di bagian `"server"` dalam `config.json`:

```json
"server": {
  "bind_host": "0.0.0.0",
  "public_host": "<IP_PUBLIK_VPS>",
  "gate_tcp_port": 10000,
  "http_port": 80,
  "stun_udp_port": 3478,
  "gamerelay_udp_port": 15000,
  "admin_token": "ganti-dengan-password-panjang-dan-acak",
  "admin_localhost_only": false,
  "http_rate_limit_rpm": 120,
  "max_tcp_connections_per_ip": 10
}
```

- `admin_token`: mengunci `/admin` (halaman login cookie) dan `/api/*` (`Authorization: Bearer <token>` atau header `X-API-Key`). Bisa juga diset lewat environment variable `PES18_ADMIN_TOKEN`.
- `admin_localhost_only: true`: memblokir total akses `/admin` dan `/api/*` dari luar mesin server (akses lewat SSH tunnel saja).
- `http_rate_limit_rpm` & `max_tcp_connections_per_ip`: mencegah spam/flood koneksi.

### 4. Backup & Restore Data Pemain
Semua data akun, riwayat match, Elo, Divisions, Competition, PES LEAGUE, Clan/Co-op, myClub (GP, Coins, skuad, pemain, manajer), dan Rating Posisi Team Play disimpan di satu file SQLite:
- **`pes18_revived.db`** (di folder root server).
- Untuk backup: matikan server (`Ctrl+C`), lalu salin file `pes18_revived.db` (dan folder `dlc/` jika kamu menghosting banner/LiveUpdate).

### 5. Menjalankan Server di Background (Linux `systemd`)
Buat file `/etc/systemd/system/pes18-revived.service`:

```ini
[Unit]
Description=PES 2018 Revived Private Server
After=network.target

[Service]
WorkingDirectory=/opt/pes2018-revived
ExecStart=/usr/bin/python3 -u run_server.py --tcp-port 10000 --http-port 80 --stun-port 3478 --gamerelay-port 15000
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
```

Aktifkan dengan:
```bash
sudo systemctl daemon-reload
sudo systemctl enable --now pes18-revived
sudo journalctl -u pes18-revived -f
```

---

## Troubleshooting Cepat

| Masalah | Penyebab Umum | Solusi |
|---|---|---|
| **`PermissionError` / `Address already in use` di port `80`** | Bukan Run as Admin, atau port `80` dipakai XAMPP/IIS/Apache/Nginx | Jalankan PowerShell sebagai **Administrator** (atau `sudo` di Linux), dan matikan service lain yang memakai port `80` (cek di Windows: `netstat -ano \| findstr :80`). |
| **Game gagal konek / masih menuju server Konami asli** | File `hosts` tersimpan sebagai `hosts.txt` atau belum flush DNS | Pastikan nama file tepat `hosts` tanpa `.txt`, lalu jalankan `ipconfig /flushdns` dan tes `http://ntl.service.konami.net/health` di browser. |
| **PC teman di LAN tidak bisa konek / stuck di loading** | Firewall masih memblokir port, atau `public_host` di `config.json` masih `127.0.0.1` | Ubah `public_host` ke IP LAN server (misal `192.168.1.10`), restart server, dan buka 4 port Firewall di Langkah 4. |
| **Match Co-op / Team Play 11v11 gagal masuk lapangan** | Port **UDP `15000`** (GameRelay) tertutup di firewall / router | Pastikan `UDP 15000` dibuka di firewall server dan `public_host` benar. |
| **Pool pemain myClub cuma 87 pemain** | Server dijalankan tanpa `--pes-dir` sehingga memakai katalog fallback bawaan | Jalankan server dengan `--pes-dir "C:\Path\Ke\PES 2018"` (atau klik **Rescan CPK** di `/admin`). |
| **Pemain terlihat kurus / OVR 40 atau desync antar PC** | Versi patch / `DpFileList.bin` antara PC 1 dan PC 2 berbeda | Samakan folder `download/` dan `DpFileList.bin` di semua PC pemain memakai `tools/install_patch.py`. |
| **Jeda ~30 detik setelah Abandon/selesai match di Team Play 11v11** | Cooldown 30.000 ms bawaan yang di-hardcode di `PES2018.exe` | Perilaku normal client; tunggu 30 detik sampai reconnect otomatis, atau keluar-masuk room sekali untuk langsung Ready tanpa tunggu. |

---

## Bacaan Lanjutan

- [README.md](README.md) — Ringkasan proyek & status semua mode online
- [docs/API.md](docs/API.md) — Dokumentasi REST API (`/api/*`) untuk integrasi web eksternal
- [docs/CUSTOM_PATCHES.md](docs/CUSTOM_PATCHES.md) — Aturan custom CPK patch & LiveUpdate
- [docs/PROTOCOL.md](docs/PROTOCOL.md) — Spesifikasi protokol & hasil reverse engineering `PES2018.exe`
- [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md) — Alur kontribusi, tes otomatis, & checklist rilis
