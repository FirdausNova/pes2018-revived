# PES 2018 Revived — Milestones & Roadmap

Last updated: **2026-12-09**.

---

## Milestone 1: Core Transport, Crypto & Login — DONE (Verified Live)
- [x] Reverse engineering of `PES2018.exe` (Patch 1.05.00, Data Pack 4.00)
- [x] `NclMio` (word-swapped Blowfish ECB + XOR + MD5) & `NclEnhancedMio` (AES-256-CBC via Windows CNG `bcrypt.dll` + SHA-256)
- [x] Async TCP Gate/Account/Menu/Lobby server (`10000`), HTTP GateInfo/AuthSteam/Avatar/Flow server (`80`), and UDP STUN server (`3478`)
- [x] Full login flow, player profile creation, SQLite persistence (`pes18_revived.db`), HTTP Avatars, News, and LiveUpdate check
- [x] Web Admin Panel (`/admin`) for session logout, new account creation, and account switching
- [x] Unit & end-to-end protocol test suite (`tests/test_protocol.py` — 10/10 passing)

---

## Milestone 2: Multi-Client LAN & Friendly Match Lobby — DONE (Verified Live)
- [x] Real 2-client LAN test setup: Windows PC (`192.168.18.10`, `slot=1`) + Arch Linux Wine (`192.168.18.61`, `slot=2`)
- [x] IP-pinned account slots preventing local/LAN account swaps on reconnect
- [x] Select Server (`CMD_GET_LOBBYLIST`) & Select Lobby per-block player counts (`CMD_GET_BLOCKLIST`)
- [x] Match Room List (`CMD_REQWATCHL_ROOMLIST`), Room Creation (`CMD_CREATEJOIN_ROOM` + `CMD_SET_GAMEENV`), and staying inside the Match Room without `CODE:VZLN128`
- [x] Real-time WatchList broadcasting (`rqid=0`, `ADD`/`UPDATE`/`DEL`) across clients
- [x] Cross-LAN room discovery, preview, avatar fetch, and room join (`CMD_JOIN_ROOM_NTL`)

---

## Milestone 3: P2P Session, Team Selection & Live Gameplay — NEARLY DONE (95%)
- [x] P2P session handshake via `CMD_SEND_SYSTEM_NOTICE` -> `CMD_WATCH_SYSTEM_NOTICE` (eliminating `CODE:UQOW169`) — **Verified Live**
- [x] Start Match (`CMD_ENTRY_GAME` + `CMD_SET_GAMEMEMBER` -> `CMD_WATCH_DECIDE_GAMEENV` + `CMD_WATCH_ROOMSTATE SETENV`) — **Verified Live**
- [x] `DATASYNC` -> `TEAMSELECT` -> `MATCHMENU` -> `GAMELOAD` -> `CMD_SEND_MATCH_TEAM_INFO` -> Kickoff & live 2-player P2P gameplay on the pitch — **Verified Live**
- [x] Fix for 40 OVR / `GK` / skinny player bug (`CMD_GET_PLAYER_PARAMETERLIST` -> `[""] * count`) & string `match_id` — **Verified Live**
- [ ] Live verification of a full match through Full Time (`END` -> `CMD_SEND_STATS_DATA` -> `CMD_SEND_GAME_RESULT` -> `CMD_LEAVE_GAME` -> return to room `WAITING` for rematch)

---

## Milestone 4: Post-Match, Chat & Additional Matchmaking — PLANNED
- [ ] Persist match results (`CMD_SEND_GAME_RESULT` + `CMD_SEND_STATS_DATA`) to SQLite & serve Match History (`CMD_GET_GAMERESULTS`)
- [ ] Room Text Chat (`CMD_SEND_TEXTCHAT` -> echo `CMD_WATCH_TEXTCHAT` to all room members)
- [ ] `CMD_GET_GAME_TEAM_LIST` (full club list for Quick Match / Online Divisions)
- [ ] Quick Match (`CMD_START_MATCHING` -> `CMD_WATCH_MATCHING`)
- [ ] LiveUpdate CPK hosting via `/flow` (`CMD_GET_DLC_FILELIST`) for squad/option file syncing across clients
- [ ] Proper `CMD_GET_SERVER_ENV` timeout configuration (to prevent premature `GNCX331` timeouts on slower machines)

---

## Milestone 5: Extended Modes (Optional) — BACKLOG
- [ ] Online Divisions & Rankings (`CMD_GET_RANKING`, `CMD_GET_DIVISION_RANKING`)
- [ ] Online Co-op Lobby
- [ ] Competition / Tournament Mode
- [ ] MyClub Emulation
