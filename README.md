# PES 2018 Revived — Private Server

Clean-room private server emulator for **Pro Evolution Soccer 2018 (PC x64, Patch 1.05.00, Data Pack 4.00)** built with pure Python 3.10+ stdlib (+ Windows CNG `bcrypt.dll`), reverse-engineered directly from `PES2018.exe`.

## Project Status

- **Verified Live In-Game**:
  - **Core Auth & Web Admin (`/admin`)**: Login, dual same-PC `ACCOUNT -> MENU` FIFO handoff, Player Profile, HTTP Avatar, News, LiveUpdate check, Custom Cup Editor, and Custom PNG Banner/Logo uploader
  - **Friendly Match Lobby (2-Player Online Gameplay)**: Select Server, Select Block, Room List, Room Creation/Options (`CMD_SET_ROOM_OPTION`), Room Join, Owner Handover (`AppointOwner`), Room & Block Text Chat (`CMD_SEND_TEXTCHAT` -> `CMD_WATCH_TEXTCHAT`), P2P Handshake (`CMD_WATCH_SYSTEM_NOTICE`), Start Match (`SETENV`), Team Selection, Online Match Menu, Kickoff (`GAMELOAD`), **live synchronized 2-player P2P gameplay on the pitch** with full local DB player stats & normal body models, Full-Time verdict push (`CMD_WATCH_GAMEADDPOINT`), clean rematch return (`CMD_LEAVE_GAME`), and SQLite Match History & Elo (`CMD_GET_GAMERESULTS`)
  - **Quick Match & Online Divisions**: All 478 official PES 2018 Data Pack 4.00 clubs & national teams (`CMD_GET_GAME_TEAM_LIST`, `TEAM_A`–`TEAM_E`), `OC_RANK` matchmaking, 10-match Division seasons (`D12`–`D1`), post-match Division points, and HTTP JSON Rankings (`CMD_GET_DIVISION_RANKING*` / `CMD_GET_RANKING*`)
  - **Online Competitions (`COMPLG`) & Custom Cup Editor**: Persistent SQLite competition catalog + full CRUD in `/admin`, live `Time Left` countdown (`< 99:59` window), `Rating: OFF` & eligibility rules, SQLite Game Plan persistence (`CMD_SET_GAMEPLAN` / `CMD_GET_GAMEPLAN`), custom PNG **Banner** (`1000×100 px`, 10:1) & **Logo** (`256×256 px`, 1:1) serving via `UtilDlImg` (`GET /pes18/banner|logo?fname=...`), and per-competition `COMPE` matchmaking + standings
  - **Online Co-op (Partial / Deferred `[OPEN-06]`)**: Co-op lobby, clans, Casual Match group matching, and UDP `Lltcp` GameRelay (`MODE_CS` 256B handshake, `ch=0`/`ch=1`/`ch=5` roster ACK, `ch=14`/`ch=15`, `CMD_SET_GAMERELAY_CHECK_RES NOERR`) verified live; post-`NOERR` match entry deferred pending multi-client testers

![PES 2018 Revived — Live 2-Player Online Match](docs/assets/live_gameplay.jpg)

- **Upcoming Modes & Features Planned for Reverse Engineering**:
  - **PES LEAGUE Mode** (`PESLEAGUE` competitions, seasonal rankings, qualification flow & `PES_LEAGUE_BANNER`)
  - **myClub Mode** (squad/manager management, GP & Coins economy, Agents/Scouts/Auctions, contracts/stamina, Ranked/VS COM/SIM matches, player EXP)
  - **Team Play Lobby (`11v11` / Multi-User Lobby)** (fixed-cursor multi-slot rooms, position assignment & sync)
  - **Online Competition Playoff / Knockout Brackets** (live 2-player `COMPE` match verification + automated Round of 16 -> Final bracket progression & rewards)
  - **Online Co-op Post-`NOERR` Match Entry (`[OPEN-06]`)** (`ch=14`/`ch=15` RTT/probe completion for 2vCOM / 3vCOM / 3v3 & Co-op Level/Clan points)
  - **LiveUpdate CPK Hosting (`/flow` `CMD_GET_DLC_FILELIST`)** (synced roster/option-file distribution across clients)
  - **`CMD_GET_SERVER_ENV` Timeout Tuning (`[OPEN-03]`)** (preventing `GNCX331` loading timeouts on slower machines)
  - **Cross-Platform AES-256-CBC Backend** (Linux/macOS/CI support alongside Windows CNG `bcrypt.dll`)

- **Documentation**:
  - [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — Module map, request flow, dependency rules, size budget, and testing strategy
  - [docs/PROTOCOL.md](docs/PROTOCOL.md) — Protocol specification, crypto, WatchList push rules, `UtilDlImg` / AFP textures, and `PES2018.exe` RE notes
  - [docs/MILESTONES.md](docs/MILESTONES.md) — Development milestones & reverse-engineering roadmap
  - [docs/ISSUES.md](docs/ISSUES.md) — Open & resolved issue tracker

---

## Project Structure

```text
pes18_revived/
├── run_server.py                 # Main entrypoint (TCP 10000, HTTP 80/8080, UDP STUN 3478, UDP GameRelay 15000)
├── config.json                   # Server host, ports, version strings, and lobby definitions
├── pes18_server/
│   ├── config.py                 # Configuration loader & IDA-verified constants
│   ├── crypto.py                 # NclMio XOR, word-swapped Blowfish ECB, AES-256-CBC (CNG)
│   ├── mio.py                    # NclMio / NclEnhancedMio framing, bounded reassembly & zlib
│   ├── msgpack_codec.py          # Pure-Python MessagePack encoder/decoder
│   ├── tcp_server.py             # Async TCP Gate/Account/Menu/Lobby server + bounded real-time push
│   ├── http_server.py            # Async HTTP server (GateInfo, AuthSteam, Avatar, Rankings, Banner/Logo, Flow, /admin)
│   ├── admin_ui.py               # HTML renderer for /admin (Session control, Custom Cup Editor, Banner/Logo uploader)
│   ├── stun_server.py            # Async UDP STUN server (RFC 5389)
│   ├── gamerelay_server.py       # Async UDP GameRelay (SC / Lltcp MODE_CS) server
│   ├── models.py                 # AccountRecord, PlayerRecord, MatchRecord & RoomRecord dataclasses
│   ├── team_data.py              # 478 official PES 2018 DP 4.00 clubs & national teams (TEAM_A–TEAM_E)
│   ├── room_store.py             # In-memory lobby, match room & NTL endpoint state
│   ├── match_store.py            # SQLite match history & Elo rating repository mixin
│   ├── division_store.py         # SQLite Online Divisions seasons & HTTP rankings mixin
│   ├── competition_store.py      # SQLite Online Competitions catalog, entries, standings & PNG assets mixin
│   ├── coop_store.py             # SQLite Co-op profiles, clans & in-memory Co-op rooms/groups mixin
│   ├── database.py               # SQLite persistence for accounts, player profiles & game plans
│   └── handlers/                 # Modular PES 2018 NCL command dispatcher package
│       ├── __init__.py           # CommandDispatcher route registry (195 routes)
│       ├── session.py            # Per-connection ClientSession state
│       ├── gate.py               # Gate, auth/login, URL list, server info, store, news & heartbeat
│       ├── player.py             # Player creation, profile, avatar, game plan persistence & GP/achievements
│       ├── lobby.py              # Server/lobby & block selection
│       ├── room.py               # Match rooms, WatchList serialization, text chat & real-time pushes
│       ├── match.py              # Match start/leave, P2P notices, NTL endpoints, teams & phases
│       ├── quickmatch.py         # Quick Match & matchmaking queue (`CMD_START_MATCHING` / `CMD_GET_GAMERELAY`)
│       ├── divisions.py          # Online Divisions (`OC_RANK`, seasons, point tables)
│       ├── competition.py        # Online Competitions (`COMPLG` — 28 IDA-verified handlers)
│       ├── coop_rooms.py         # Online Co-op profiles, clans & room management
│       ├── coop_matching.py      # Online Co-op Casual Match group matching & VS COM
│       └── results.py            # Score/foul tracking, post-match Elo/Division/Comp verdicts & match history
├── tests/                        # Modular unit, route smoke & in-process integration tests (37/37 passing)
│   ├── helpers.py                # Shared ServerTestCase fixture & _rpc client helper
│   ├── test_crypto_codec.py      # MessagePack, Blowfish/AES crypto & NclMio framing tests
│   ├── test_servers.py           # HTTP (GateInfo, AuthSteam, Avatar, Flow) & UDP STUN tests
│   ├── test_accounts.py          # Account/profile persistence, dual-client FIFO handoff & auto-slot tests
│   ├── test_lobby_room.py        # Login/lobby/room flow, text chat & owner handover tests
│   ├── test_match.py             # Score/foul/verdict push & match_store Elo/streak tests
│   ├── test_quickmatch.py        # Quick Match queue, cancel & full match tests
│   ├── test_divisions.py         # Online Divisions season, matchmaking & HTTP JSON rankings tests
│   ├── test_competition.py       # Online Competitions CRUD, countdown, custom banners/logos, game plans & standings tests
│   ├── test_coop.py              # Online Co-op clans, rooms & Casual Match group matching tests
│   ├── test_gamerelay.py         # UDP GameRelay Lltcp crypto, ch=0/1/5/14/15 protocol tests
│   ├── test_memory_hygiene.py    # Bounded buffers, stalled HTTP reaping & CNG/cache leak tests
│   └── test_routes.py            # CommandDispatcher 195-route smoke test
├── tools/
│   └── bot_opponent.py           # Test bot client for lobby/room verification
└── docs/
    ├── ARCHITECTURE.md           # Codebase architecture, dependency rules & conventions
    ├── PROTOCOL.md               # Protocol reference & PES2018.exe RE findings
    ├── MILESTONES.md             # Milestones & reverse-engineering roadmap
    └── ISSUES.md                 # Issue tracker (open & resolved)
```

---

## Running the Server

**Windows only** (Python 3.10+ stdlib only, zero third-party packages — `pes18_server/crypto.py` uses Windows CNG `bcrypt.dll` for AES-256-CBC, so both the server and test suite currently require Windows):

```powershell
python -u run_server.py --tcp-port 10000 --http-port 80 --stun-port 3478 --gamerelay-port 15000
```

> Note: Binding port `80` on Windows requires an Administrator terminal (or pass `--http-port 8080`). The Web Admin Panel & Custom Cup Editor is available at `http://127.0.0.1/admin`.

## Running Tests

```powershell
python -m unittest discover -s tests -v
```

---

## Connecting PES 2018 Clients (Local / LAN)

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
- Clients connecting from the host machine (`127.0.0.1` / server LAN IP) are pinned to local slots with a 5-second FIFO `ACCOUNT -> MENU` handoff lease so simultaneous dual-window launches never collide.
- Clients connecting from other LAN machines are automatically assigned separate `slot=2+` accounts so multiple clients sharing the same SteamID keep distinct `pid`s.
