# PES 2018 Revived — Private Server

Private server emulator for **Pro Evolution Soccer 2018 (PC x64, Patch 1.05.00, Data Pack 4.00)** built with pure Python 3.10+ stdlib (cross-platform: Windows CNG `bcrypt.dll` fast path + pure-Python FIPS-197 / optional `cryptography` AES-256-CBC on Linux/macOS/CI), reverse-engineered from the PES 2018 client.

![PES 2018 Revived — Live 2-Player Online Match](docs/assets/live_gameplay.jpg)

## Status

**Online Mode Progress: `100.0%` overall weighted (`8 / 8` modes Live)** — `██████████` · `8 Live` · `0 Partial` · `0 Planned`

| Mode | Progress | Status | Scope / Notes |
|---|---:|---|---|
| Friendly Match Lobby (1v1) | `100%` | Live | Match rooms, chat, saved gameplans, full P2P 1v1 matches, Elo ratings, and match history. |
| Quick Match | `100%` | Live | Instant 1v1 P2P matchmaking with full match completion and persistent Elo ratings. |
| Online Divisions | `100%` | Live | 10-match `D12`–`D1` ranked seasons across 478 official teams with live HTTP leaderboards. |
| Online Competition (Qualifier & Playoff) | `100%` | Live | Qualifying rounds, Top-16 knockout playoff brackets, custom cups, and PNG banners/logos. |
| PES LEAGUE (1v1) | `100%` | Live | Balanced-stats 1v1 competitions with dynamic banners and persistent standings. |
| Online Co-op | `100%` | Live | Casual, Clan, and myClub Co-op matches over UDP GameRelay with full clan management, follows, and rankings. |
| myClub | `100%` | Live | Complete single-player and online myClub experience with onboarding, squads, agents/auctions, cups, divisions, economy, and `/admin` tools. |
| Team Play Lobby (11v11) | `100%` | Live | 22-slot `PL_VS_PL` and `PL_VS_COM` rooms over UDP GameRelay with side/captain sync, team chat, and position ratings. |

See [docs/MILESTONES.md](docs/MILESTONES.md) for per-mode details and the reverse-engineering roadmap, and [docs/ISSUES.md](docs/ISSUES.md) for open/resolved issues.

---

## Quick Start

**Cross-platform** (Windows, Linux, macOS — Python 3.10+ stdlib only, zero mandatory third-party packages; uses Windows CNG `bcrypt.dll` on Windows and pure-Python FIPS-197 AES-256-CBC — or optional `cryptography` if installed — on Linux/macOS/CI):

```powershell
python -u run_server.py --tcp-port 10000 --http-port 80 --stun-port 3478 --gamerelay-port 15000
```

> Note: Binding port `80` requires elevated privileges (or pass `--http-port 8080`). The public **Player Portal & Downloads** page is available at `http://127.0.0.1/` (`/downloads`), the **Web Admin Panel** (myClub Special Agent Visual Editor, Custom Inbox/News/Club Editor, Custom Online Information / Privacy Policy Editor, Custom Cup Editor, LiveUpdate CPK uploader, session controls) is at `http://127.0.0.1/admin`, and the JSON REST API is at `/api/*` (see [docs/API.md](docs/API.md)). Pass `--pes-dir "<PES 2018 path>"` (or set `PES18_GAME_DIR`) to auto-discover your local vanilla DP4 or custom CPK patch database via `DpFileList.bin`.

### LiveUpdate & Optional License Patch Tooling
- **In-game LiveUpdate (`CMD_GET_DLC_FILELIST`)**: Build delta LiveUpdate CPKs (`LIVE00000000.cpk`) with `tools/build_liveupdate_cpk.py` and manage them via `/admin` (no `.exe` patch required; verified with MD5/SHA-256).
- **Player Portal & License Patch Sync (`/` + `/downloads` + `download/` / `DpFileList.bin`)**: Publish optional full-license CPK packs into the host's local gitignored `dlc/` directory with `tools/install_patch.py make-manifest`; players see direct chunked-stream downloads (`/dlc/<file>`) and a one-command `tools/install_patch.py install --from-server` sync guide (with automatic `DpFileList.bin.orig_dp4` backup and one-command uninstall) right on the public portal at `/`.

### Verification

```powershell
python -m compileall -q pes18_server run_server.py tests tools
python -m unittest discover -s tests -v
python tools\check_sizes.py --strict
```

---

## How to Connect (Local / LAN)

Point the 8 Konami domains to your server's IP address (`<SERVER_IP>`, e.g., `127.0.0.1` for local or your host LAN IP) in:
- **Windows**: `C:\Windows\System32\drivers\etc\hosts`
- **Linux / Wine**: `/etc/hosts`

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

### Multi-Client LAN (Auto-Slot)
- Same-host clients (`127.0.0.1` / server LAN IP) use a 5-second FIFO `ACCOUNT -> MENU` handoff lease so simultaneous dual-window launches never collide.
- Remote LAN clients are automatically assigned separate `slot=2+` accounts so clients sharing one SteamID keep distinct `pid`s.

---

## Documentation

- [GUIDE.md](GUIDE.md) — Step-by-step server setup guide from scratch (Single PC, LAN/Wi-Fi, & Public VPS), firewall, `hosts` setup, and troubleshooting
- [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md) — Git workflow, verification checklist, releases, and repository policy
- [docs/MAINTAINABILITY.md](docs/MAINTAINABILITY.md) — Size thresholds, refactoring recipes, hotspot order, and `check_sizes.py` ratchet
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — Module map, request flow, dependency rules, and testing strategy
- [docs/PROTOCOL.md](docs/PROTOCOL.md) — Protocol specification, crypto, WatchList pushes, `UtilDlImg` / AFP textures, and `PES2018.exe` RE notes
- [docs/MYCLUB_RULES.md](docs/MYCLUB_RULES.md) — myClub economy, post-match progression, idempotency, and Legend separation rules
- [docs/API.md](docs/API.md) — HTTP JSON REST API for Web Portals (Accounts, Change myClub Club, Custom Inbox, Custom News & Catalog)
- [docs/CUSTOM_PATCHES.md](docs/CUSTOM_PATCHES.md) — PES 2018 engine rules for using any custom CPK patch (licensing, `DpFileList.bin`, LiveUpdate, and P2P sync)
- [docs/MILESTONES.md](docs/MILESTONES.md) — Development milestones & reverse-engineering roadmap
- [docs/ISSUES.md](docs/ISSUES.md) — Open & resolved issue tracker

---

## Disclaimer

This is an unofficial fan project created for preservation and educational purposes. It is not affiliated with, endorsed by, or connected to Konami Digital Entertainment. No game files, assets, or copyrighted materials are distributed in this repository.
