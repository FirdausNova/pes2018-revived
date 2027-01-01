# Server Setup Guide — PES 2018 Revived

A step-by-step guide to setting up and running the **PES 2018 Revived** private server from scratch — whether you are playing solo on **1 PC**, over **LAN / Wi-Fi**, or hosting on a **public VPS**.

> **Good to know:** This server uses **Python 3.10+ standard library only** — **no `pip install`** required. No game files or CPKs are distributed in this repository; each player uses their own copy of PES 2018.

---

## Quick Overview (5 Steps)

1. Install **Python 3.10+** and download this repository.
2. Copy `config.example.json` to `config.json` and set `"public_host"` to your server's IP address.
3. Start `run_server.py` (ports `80`, `10000`, `3478`, `15000`).
4. Allow those 4 ports in your Firewall *(only needed for LAN or VPS)*.
5. Point the 8 Konami domains in each player's `hosts` file to your server IP, then launch PES 2018.

---

## Prerequisites

- **Server OS:** Windows 10/11, Linux (Ubuntu/Debian/Arch), or macOS.
- **Python:** **3.10 or newer** (check with `python --version` or `python3 --version`).
- **Game Client:** **Pro Evolution Soccer 2018 (PC x64, Patch 1.05.00, Data Pack 4.00)**.
- **Free Port `80`:** Make sure nothing else is using HTTP port `80` (such as XAMPP, Apache, IIS, or Nginx).
- **Admin / `sudo` privileges:** Needed to bind port `80` and edit the system `hosts` file.

---

## Step 1 — Download the Server

Pick whichever method you prefer:

- **With Git (recommended):**
  ```powershell
  git clone https://github.com/FirdausNova/pes2018-revived.git
  cd pes2018-revived
  ```
- **Without Git:** Click **Code → Download ZIP** on GitHub and extract it to a simple folder (e.g., `C:\pes2018-revived` or `/opt/pes2018-revived`).

---

## Step 2 — Create & Edit `config.json`

Copy `config.example.json` to `config.json` (on Windows PowerShell: `Copy-Item config.example.json config.json`; on Linux/macOS: `cp config.example.json config.json`). `config.json` is listed in `.gitignore` so your local IP, tokens, and `pes_game_dir` stay private.

Open `config.json` in Notepad or VS Code. The only two settings you really need to check are **`public_host`** and **`http_port`**:

| Setup Mode | Value for `"public_host"` | How to find your IP |
|---|---|---|
| **A. Single PC** (solo or 2 windows on the same PC) | `"127.0.0.1"` | Always `127.0.0.1` |
| **B. Local LAN / Wi-Fi** (2+ PCs on the same network) | `"192.168.x.x"` *(server PC's LAN IP)* | Windows: run `ipconfig` (look for **IPv4 Address**)<br>Linux: run `hostname -I` |
| **C. Public VPS / Internet** | `"<VPS_PUBLIC_IP>"` | Copy your VPS IPv4 from your hosting panel |

> **Why does `"public_host"` matter?**
> When a client logs in, the server sends back URLs for avatars, banners, rankings, and the UDP GameRelay endpoint (used by **Online Co-op** and **Team Play 11v11**) built from `public_host`. If it is still `127.0.0.1` on a LAN setup, other PCs won't be able to load banners or enter Co-op / Team Play matches.

### Example `config.json` (Single PC or LAN)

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

Replace `<SERVER_IP>` based on the table above (for example `"127.0.0.1"` or `"192.168.1.10"`). Leave `"game"`, `"server_env"`, and `"lobbies"` at their defaults.

> **Important:** PES 2018 hardcodes HTTP **port `80`** in the client. Always set `"http_port": 80` in `config.json` or pass `--http-port 80` when starting the server.

---

## Step 3 — Start the Server

### On Windows (PowerShell — **Run as Administrator**)

```powershell
cd C:\pes2018-revived
python -u run_server.py --tcp-port 10000 --http-port 80 --stun-port 3478 --gamerelay-port 15000
```

*(Optional, recommended if the game is installed on the same PC)* — pass `--pes-dir` so **myClub** automatically scans your local CPK database (works with vanilla DP4 or custom patches like SmokePatch):

```powershell
python -u run_server.py --tcp-port 10000 --http-port 80 --stun-port 3478 --gamerelay-port 15000 --pes-dir "E:\Pro Evolution Soccer 2018"
```

### On Linux / VPS

```bash
cd /opt/pes2018-revived
sudo python3 -u run_server.py --tcp-port 10000 --http-port 80 --stun-port 3478 --gamerelay-port 15000
```

> **Linux tip (running without `sudo`):** Grant Python permission to bind port `80` once:
> ```bash
> sudo setcap 'cap_net_bind_service=+ep' "$(readlink -f "$(which python3)")"
> ```
> Then start the server normally as your regular user: `python3 -u run_server.py --http-port 80`.

### Confirming the Server Started Correctly

You should see these 5 lines in the terminal:

```text
[INFO] pes18.tcp: PES 2018 Gate/Lobby TCP server listening on ('0.0.0.0', 10000)
[INFO] pes18.http: PES 2018 HTTP server (NTL/AuthSteam/Info) listening on ('0.0.0.0', 80)
[INFO] pes18.stun: PES 2018 UDP STUN server listening on ('0.0.0.0', 3478)
[INFO] pes18.gamerelay: PES 2018 UDP GameRelay (SC/Lltcp) server listening on ('0.0.0.0', 15000)
[INFO] root: PES 2018 Revived ready (...). Press Ctrl+C to stop.
```

Keep this terminal window open while playing. Press `Ctrl+C` for a clean shutdown.

---

## Step 4 — Open Firewall Ports *(LAN & VPS Only)*

If you are only playing on **1 PC (`127.0.0.1`)**, skip this step.

For LAN or internet play, open these **4 ports** on the server machine:

| Port | Protocol | Used For |
|---:|---|---|
| **10000** | TCP | Gate, Login, Lobby, Rooms, myClub, Competitions |
| **80** | TCP | GateInfo, AuthSteam, Avatars, Banners, Rankings, Player Portal & `/admin` |
| **3478** | UDP | STUN (NAT discovery for 1v1 P2P matches) |
| **15000** | UDP | GameRelay `Lltcp` (required for **Online Co-op** & **Team Play 11v11**) |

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

*(If hosting on a cloud VPS such as AWS, GCP, Oracle, or DigitalOcean, also allow those 4 ports in your provider's Security Group / Cloud Firewall dashboard.)*

---

## Step 5 — Configure the `hosts` File on Every Player PC

Perform this step on **every PC running `PES2018.exe`** (including the server PC if you also play on it).

1. Open **Notepad** as Administrator (right-click Notepad → **Run as Administrator**).
2. Click **File → Open** and open:
   - **Windows:** `C:\Windows\System32\drivers\etc\hosts` *(switch the bottom-right dropdown from `Text Documents (*.txt)` to **`All Files (*.*)`** so `hosts` appears)*.
   - **Linux / Wine:** `/etc/hosts` (`sudo nano /etc/hosts`).
3. Append these 8 lines at the bottom (replace `<SERVER_IP>` with your server's IP, e.g., `127.0.0.1` or `192.168.1.10`):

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

4. Save (**Ctrl+S**), then flush the DNS cache in PowerShell / Command Prompt:
   ```powershell
   ipconfig /flushdns
   ```

---

## Step 6 — Verify Connection & Start Playing

Before launching the game, do two quick checks in a browser on the player PC:

1. **Server health check:** Visit `http://<SERVER_IP>/health` → should return JSON containing `"status": "ok"`.
2. **`hosts` redirect check:** Visit `http://ntl.service.konami.net/health` → should return the exact same JSON. *(If it fails or times out, double-check Step 5 and flush DNS.)*
3. **Useful Web Pages:**
   - **Player Portal & Downloads:** `http://<SERVER_IP>/`
   - **Web Admin Panel:** `http://<SERVER_IP>/admin` *(manage accounts, myClub Special Agents, custom Inbox gifts, News/Popup announcements, Custom Cups & PNG banners/logos, and LiveUpdate CPKs)*

Now launch **PES 2018** and jump into any online mode (**Friendly Match Lobby**, **Quick Match**, **Online Divisions**, **Online Competition**, **PES LEAGUE**, **Online Co-op**, **myClub**, or **Team Play Lobby 11v11**). Your account is created automatically on first login!

---

### Manage the Home / What's New banner

Open `/admin#info` and use **Home / What's New** to edit the detail title, Home summary and detail text. Select **Aktif di game** to show the notification. Leave a file field empty to keep its current image. Click **Simpan notifikasi** to save everything together.

| Image | Dimensions | Upload format |
|---|---|---|
| Home | 594 × 264 px | Non-interlaced 8-bit RGB or RGBA PNG, up to 250,000 bytes |
| Detail | 1422 × 132 px | Same format and limit |

The server keeps one notification in SQLite. Players receive it on the next notification fetch. Once a player reads it, the server omits that edition from their next list. Changing text or either image issues a new ID. Toggling visibility alone keeps the ID and read history. Restart the game for a fresh fetch when testing.

## Optional Guides

### 1. Playing on 2+ PCs with the Same SteamID (Auto-Slot)
- You do not need to manually edit SteamIDs for local LAN sessions:
  - The host machine (`127.0.0.1` / server LAN IP) is automatically pinned to **slot 1**.
  - Other LAN PCs sharing the same SteamID automatically get separate **slot 2, 3, ...** accounts with distinct player IDs (`pid`).
  - Running 2 windows simultaneously on the same PC is also supported via a 5-second FIFO login handoff.
- You can create or switch active accounts anytime from `/admin`.

### 2. Using Custom Patches (SmokePatch, etc.)
- **Important for multiplayer:** All players must use the **same CPK database** to avoid desyncs at kickoff.
- Use the built-in `tools/install_patch.py` helper to sync `download/` CPKs and `DpFileList.bin` cleanly across PCs (with automatic `DpFileList.bin.orig_dp4` backup):
  ```powershell
  # On the Server PC: generate a manifest from your download folder
  python tools/install_patch.py make-manifest --download-dir "E:\Pro Evolution Soccer 2018\download" --out dlc/patch_manifest.json

  # On Friend PCs: sync directly from the server over HTTP
  python tools/install_patch.py install --target "D:\Pro Evolution Soccer 2018" --from-server "http://<SERVER_IP>/dlc"
  ```
- See [docs/CUSTOM_PATCHES.md](docs/CUSTOM_PATCHES.md) for full details on PES 2018 patch rules.

### 3. Securing Your Server for a Public VPS / Internet
By default, `/admin` and `/api/*` have no login prompt for frictionless LAN play. **Before exposing your server to the public internet**, enable these built-in controls under `"server"` in `config.json`:

```json
"server": {
  "bind_host": "0.0.0.0",
  "public_host": "<VPS_PUBLIC_IP>",
  "gate_tcp_port": 10000,
  "http_port": 80,
  "stun_udp_port": 3478,
  "gamerelay_udp_port": 15000,
  "admin_token": "replace-with-a-long-random-secret",
  "admin_localhost_only": false,
  "http_rate_limit_rpm": 120,
  "max_tcp_connections_per_ip": 10
}
```

- `admin_token`: protects `/admin` (browser cookie login) and `/api/*` (`Authorization: Bearer <token>` or `X-API-Key`). Can also be set via the `PES18_ADMIN_TOKEN` environment variable.
- `admin_localhost_only: true`: blocks all non-loopback requests to `/admin` and `/api/*` (use an SSH tunnel to access admin).
- `http_rate_limit_rpm` & `max_tcp_connections_per_ip`: mitigates HTTP flooding and excessive TCP connections per IP.

### 4. Backing Up Player Data
All persistent state (accounts, match history, Elo, Divisions, Competitions, PES LEAGUE, Co-op/Clans, myClub squads/GP/Coins/players/managers, and Team Play position ratings) lives in a single SQLite file:
- **`pes18_revived.db`** in the server root folder.
- To back up: stop the server (`Ctrl+C`) and copy `pes18_revived.db` (plus the `dlc/` folder if you host LiveUpdate or patch files).

### 5. Running as a Background Service on Linux (`systemd`)
Create `/etc/systemd/system/pes18-revived.service`:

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

Enable and start it:
```bash
sudo systemctl daemon-reload
sudo systemctl enable --now pes18-revived
sudo journalctl -u pes18-revived -f
```

---

## Troubleshooting

| Issue | Common Cause | Solution |
|---|---|---|
| **`PermissionError` / `Address already in use` on port `80`** | Not running as Admin, or XAMPP/IIS/Apache/Nginx is occupying port `80` | Run PowerShell as **Administrator** (or `sudo` on Linux), and stop any other service bound to port `80` (Windows check: `netstat -ano \| findstr :80`). |
| **Game cannot connect / still hits official Konami servers** | `hosts` was saved as `hosts.txt`, or DNS cache wasn't flushed | Make sure the filename is `hosts` with no `.txt` extension, run `ipconfig /flushdns`, and test `http://ntl.service.konami.net/health` in your browser. |
| **LAN friends cannot connect or get stuck loading** | Firewall is blocking ports, or `public_host` in `config.json` is still `127.0.0.1` | Set `public_host` to the server PC's LAN IP (e.g. `192.168.1.10`), restart the server, and open all 4 ports from Step 4. |
| **Co-op / Team Play 11v11 fails to enter the match** | **UDP port `15000`** (GameRelay) is blocked by firewall/router | Allow `UDP 15000` inbound on the server firewall and verify `public_host`. |
| **myClub only shows 87 players** | Server was started without `--pes-dir`, falling back to the built-in DP4 sample catalog | Start the server with `--pes-dir "C:\Path\To\PES 2018"` (or click **Rescan CPK** in `/admin`). |
| **Skinny 40 OVR players or match desync between PCs** | Mismatched patch / `DpFileList.bin` between clients | Sync `download/` and `DpFileList.bin` across all players using `tools/install_patch.py`. |
| **~30-second wait after abandoning/finishing a Team Play 11v11 match** | Hardcoded 30,000 ms client-side reconnect cooldown inside `PES2018.exe` | Normal client behavior — either wait ~30 seconds for automatic reconnect, or leave and re-enter the room once to ready up immediately. |

---

## Further Reading

- [README.md](README.md) — Project overview and per-mode status table
- [docs/API.md](docs/API.md) — HTTP JSON REST API (`/api/*`) for external web portals
- [docs/CUSTOM_PATCHES.md](docs/CUSTOM_PATCHES.md) — Custom CPK patch rules and LiveUpdate authoring
- [docs/PROTOCOL.md](docs/PROTOCOL.md) — Wire protocol specification and `PES2018.exe` reverse-engineering notes
- [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md) — Contribution workflow, automated tests, and release checklist
