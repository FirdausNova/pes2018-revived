# PES 2018 Revived — Private Server

Clean-room private server emulator for **Pro Evolution Soccer 2018 (PC x64, Patch 1.05.00, Data Pack 4.00)** built with pure Python 3.10+ stdlib (+ Windows CNG `bcrypt.dll`), reverse-engineered directly from `PES2018.exe`.

## Project Status

- **Verified Live In-Game (2-Player Online Gameplay)**:
  - Login, Player Profile, HTTP Avatar, News, LiveUpdate check, and Web Admin Panel (`/admin`)
  - Friendly Match Lobby: Select Server, Select Block, Room List, Room Creation/Options (`CMD_SET_ROOM_OPTION`), Room Join, Owner Handover (`AppointOwner`), Room & Block Text Chat (`CMD_SEND_TEXTCHAT` -> `CMD_WATCH_TEXTCHAT`), P2P Handshake (`CMD_WATCH_SYSTEM_NOTICE`), Start Match (`SETENV`), Team Selection, Online Match Menu, Kickoff (`GAMELOAD`), **live synchronized 2-player P2P gameplay on the pitch** with full local DB player stats & normal body models, Full-Time verdict push (`CMD_WATCH_GAMEADDPOINT`), clean rematch return (`CMD_LEAVE_GAME`), and SQLite Match History & Elo (`CMD_GET_GAMERESULTS`)

![PES 2018 Revived — Live 2-Player Online Match](docs/assets/live_gameplay.jpg)

- **Documentation**:
  - [docs/PROTOCOL.md](docs/PROTOCOL.md) — Protocol specification, crypto, WatchList push rules, and `PES2018.exe` RE notes
  - [docs/MILESTONES.md](docs/MILESTONES.md) — Development milestones & roadmap
  - [docs/ISSUES.md](docs/ISSUES.md) — Open & resolved issue tracker

---

## Project Structure

```text
pes18_revived/
├── run_server.py                 # Main entrypoint (TCP 10000, HTTP 80/8080, UDP STUN 3478)
├── config.json                   # Server host, ports, version strings, and lobby definitions
├── pes18_server/
│   ├── config.py                 # Configuration loader
│   ├── crypto.py                 # NclMio XOR, word-swapped Blowfish ECB, AES-256-CBC (CNG)
│   ├── mio.py                    # NclMio / NclEnhancedMio framing, reassembly & zlib
│   ├── msgpack_codec.py          # Pure-Python MessagePack encoder/decoder
│   ├── tcp_server.py             # Async TCP Gate/Account/Menu/Lobby server + real-time push
│   ├── http_server.py            # Async HTTP server (GateInfo, AuthSteam, Avatar, Flow, /admin)
│   ├── stun_server.py            # Async UDP STUN server (RFC 5389)
│   ├── models.py                 # AccountRecord, PlayerRecord, MatchRecord & RoomRecord dataclasses
│   ├── room_store.py             # In-memory lobby, match room & NTL endpoint state
│   ├── match_store.py            # SQLite match history & Elo rating repository mixin
│   ├── database.py               # SQLite persistence for accounts & player profiles
│   └── handlers/                 # Modular PES 2018 NCL command dispatcher package
│       ├── __init__.py           # CommandDispatcher route registry (87 routes)
│       ├── session.py            # Per-connection ClientSession state
│       ├── gate.py               # Gate, auth/login, server info, store, news & heartbeat
│       ├── player.py             # Player creation, profile, avatar & GP/achievements
│       ├── lobby.py              # Server/lobby & block selection
│       ├── room.py               # Match rooms, WatchList serialization & real-time pushes
│       └── match.py              # P2P notices, NTL endpoints, Start Match, Elo verdicts & results
├── tests/
│   └── test_protocol.py          # Unit, route smoke & end-to-end protocol tests (15/15 passing)
├── tools/
│   └── bot_opponent.py           # Test bot client for lobby/room verification
└── docs/
    ├── PROTOCOL.md               # Protocol reference & PES2018.exe RE findings
    ├── MILESTONES.md             # Milestones & roadmap
    └── ISSUES.md                 # Issue tracker (open & resolved)
```

---

## Running the Server

No third-party Python packages are required (pure Python 3.10+ stdlib on Windows):

```powershell
python -u run_server.py --tcp-port 10000 --http-port 80 --stun-port 3478
```

> Note: Binding port `80` on Windows requires an Administrator terminal. The Web Admin Panel is available at `http://127.0.0.1/admin`.

## Running Tests

```powershell
python -m unittest discover -s tests -v
```

---

## Connecting PES 2018 Clients (Local / LAN)

Point the 8 Konami domains to your server's IP address (e.g., `192.168.18.10` for LAN or `127.0.0.1` for local) in:
- **Windows**: `C:\Windows\System32\drivers\etc\hosts`
- **Linux / Wine**: `/etc/hosts`

```text
192.168.18.10 pes18-pc-gate.cs.konami.net
192.168.18.10 pes18-pc-stun.cs.konami.net
192.168.18.10 ntl.service.konami.net
192.168.18.10 ntljp.service.konami.net
192.168.18.10 ntleu.service.konami.net
192.168.18.10 ntlus.service.konami.net
192.168.18.10 info.service.konami.net
192.168.18.10 pes18-trial.cs.konami.net
```

### Multi-Client LAN (Auto-Slot)
- Clients connecting from the host machine (`127.0.0.1` / server LAN IP) are permanently pinned to **`slot=1`**.
- Clients connecting from other LAN machines are automatically assigned **`slot=2+`**, allowing multiple clients sharing the same SteamID to keep separate accounts and `pid`s without colliding.
