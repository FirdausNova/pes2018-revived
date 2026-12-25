# PES 2018 Revived — Private Server

Private server emulator for **Pro Evolution Soccer 2018 (PC x64, Patch 1.05.00, Data Pack 4.00)** built with pure Python 3.10+ stdlib (cross-platform: Windows CNG `bcrypt.dll` fast path + pure-Python FIPS-197 / optional `cryptography` AES-256-CBC on Linux/macOS/CI), reverse-engineered from the PES 2018 client.

![PES 2018 Revived — Live 2-Player Online Match](docs/assets/live_gameplay.jpg)

## Status

**Online Mode Progress: `100.0%` overall weighted (`8 / 8` modes Live)** — `██████████` · `8 Live` · `0 Partial` · `0 Planned`

| Mode | Progress | Status | Scope / Notes |
|---|---:|---|---|
| Friendly Match Lobby (1v1) | `100%` | Live | Lobby/block/rooms, chat, gameplan save, full P2P 1v1 match, Elo & history |
| Quick Match | `100%` | Live | Matchmaking queue, P2P `CMD_GET_GAMERELAY`, full 1v1 match & Elo persistence |
| Online Divisions | `100%` | Live | `OC_RANK`, 478 teams (`TEAM_A`–`E`), 10-match `D12`–`D1` seasons & HTTP rankings |
| Online Competition (Qualifier & Playoff) | `100%` | Live | 28 `COMPLG` cmds, Top-16 knockout playoff brackets, Custom Cup & PNG Banner/Logo Editor |
| PES LEAGUE (1v1) | `100%` | Live | 16 `PESLEAGUE` cmds, dynamic banners, Balanced Stats 1v1, persistent rankings |
| Online Co-op | `100%` | Live | Casual Match, Clan Match & myClub CO-OP via `MODE_CS` / GameRelay `Lltcp` (`ch=0/1/5/9..15`), binary-verified 18-man myClub squad election (`18/36/54` buckets + 94-field `PlayerParam` CSV), full-time verdicts, Clan stats (`ONLINE`/`MYCLUB`) & HTTP `CLAN_RANKING`, full Clan CRUD/Settings/Search/Requests (`JOIN`/`INVITE` + `ACCEPT`/`REJECT` sync), Follow & Reject lists, idempotent Co-op Level XP |
| myClub | `100%` | Live | All 136/136 cmds live (`0` stubs, incl. 3 myClub CO-OP squad cmds): Onboarding (`mc.usm` intro movie, Sabatini/Aramburu/Fischer/Roldan starter managers, authentic Loan Players, non-looping tutorial, Reset Team), Konami-balanced GP/Coins economy & 7-day Daily Login Bonus, Records (50/100/200 Coins), patch-agnostic `DpFileList.bin` CPK scanner with binary Legend/dummy separation, Agents/Scouts/Managers/Auctions, VS COM & atomic post-match progression, VS COM & Online Challenge Cups, myClub Divisions (Online 1v1 & SIM) + HTTP rankings, Cloud Match Bonus, myClub Store, Custom Inbox/News/Popup & `/api/*` REST API + `/admin` editors |
| Team Play Lobby (11v11) | `100%` | Live | 22-slot `MULTI` / `MOMLobby` rooms (`PL_VS_PL` & `PL_VS_COM`), `MODE_CS` / GameRelay `Lltcp` relay, side/captain sync (`CMD_SET_GAMEMEMBERENV`), per-side team chat, kick/block (`ERR_JOINKICKEDROOM`), spectator-safe `END`/`LEAVE_GAME` barriers, mid-match `ABNORMALEND` recovery, persistent 13-position ratings (`CMD_SET/GET_POSITION_RATING`) & 6-role Room Best Players (`CMD_GET_ROOM_BESTPLAYER`) |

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
