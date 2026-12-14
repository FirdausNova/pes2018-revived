# PES 2018 Revived — Milestones & Roadmap

Last updated: **2026-12-14**.

---

## Milestone 1: Core Transport, Crypto & Login — DONE (Verified Live)
- [x] Reverse engineering of `PES2018.exe` (Patch 1.05.00, Data Pack 4.00)
- [x] `NclMio` (word-swapped Blowfish ECB + XOR + MD5) & `NclEnhancedMio` (AES-256-CBC via Windows CNG `bcrypt.dll` + SHA-256)
- [x] Async TCP Gate/Account/Menu/Lobby server (`10000`), HTTP GateInfo/AuthSteam/Avatar/Flow server (`80`), and UDP STUN server (`3478`)
- [x] Full login flow, player profile creation, SQLite persistence (`pes18_revived.db`), HTTP Avatars, News, and LiveUpdate check
- [x] Web Admin Panel (`/admin`) for session logout, new account creation, and account switching
- [x] Unit & end-to-end protocol test suite (`tests/` — 13 modular files, 34/34 passing, including 193-route smoke check, Online Competition tests, GameRelay Lltcp protocol tests & memory hygiene tests)
- [x] Modular server architecture (Phase 1 & 2): `pes18_server/handlers/` package (gate, player, lobby, room, match, quickmatch, divisions, competition, coop_rooms, coop_matching, results, session) + `models.py` + `room_store.py` + `match_store.py` + `division_store.py` + `competition_store.py` + `coop_store.py` + `team_data.py` + route-table `http_server.py` + helper-factored `tcp_server.py` + [docs/ARCHITECTURE.md](ARCHITECTURE.md)

---

## Milestone 2: Multi-Client LAN & Friendly Match Lobby — DONE (Verified Live)
- [x] Real 2-client LAN test setup: Windows PC (`192.168.18.10`, `slot=1`) + Arch Linux Wine (`192.168.18.61`, `slot=2`)
- [x] IP-pinned account slots preventing local/LAN account swaps on reconnect
- [x] Select Server (`CMD_GET_LOBBYLIST`) & Select Lobby per-block player counts (`CMD_GET_BLOCKLIST`)
- [x] Match Room List (`CMD_REQWATCHL_ROOMLIST`), Room Creation (`CMD_CREATEJOIN_ROOM` + `CMD_SET_GAMEENV`), and staying inside the Match Room without `CODE:VZLN128`
- [x] Real-time WatchList broadcasting (`rqid=0`, `ADD`/`UPDATE`/`DEL`) across clients
- [x] Simplified 1-server / 1-lobby navigation (`PES 18 Revived Server` -> `Friendly Match Rooms`), `CMD_SET_ROOM_OPTION` live updates, `game_entry_no = -1` un-entered fix (`sub_140EAFE80`), and clean room-leave / disconnect owner handover (`DEL` + `AppointOwner`)

---

## Milestone 3: P2P Session, Team Selection & Live Gameplay — DONE (Verified Live)
- [x] P2P session handshake via `CMD_SEND_SYSTEM_NOTICE` -> `CMD_WATCH_SYSTEM_NOTICE` (eliminating `CODE:UQOW169`) — **Verified Live**
- [x] Start Match (`CMD_ENTRY_GAME` + `CMD_SET_GAMEMEMBER` -> `CMD_WATCH_DECIDE_GAMEENV` + `CMD_WATCH_ROOMSTATE SETENV`) — **Verified Live**
- [x] `DATASYNC` -> `TEAMSELECT` -> `MATCHMENU` -> `GAMELOAD` -> `CMD_SEND_MATCH_TEAM_INFO` -> Kickoff & live 2-player P2P gameplay on the pitch — **Verified Live**
- [x] Fix for 40 OVR / `GK` / skinny player bug (`CMD_GET_PLAYER_PARAMETERLIST` -> `[""] * count`) & string `match_id` — **Verified Live**
- [x] In-match goal/foul telemetry (`CMD_ADD_SCORE` deduplication, `CMD_ADD_FOUL`) and `PES2018.exe`-verified (`sub_141A6B050`) `CMD_WATCH_GAMEADDPOINT` verdict push on `CMD_CHANGE_GAMEPHASE phase='END'` — **Verified Live**
- [x] Full match verified end-to-end through Full Time (`5-0 NORMAL_END` -> `CMD_WATCH_GAMEADDPOINT` -> `CMD_SEND_STATS_DATA` -> `CMD_SEND_GAME_RESULT` -> `CMD_LEAVE_GAME` -> clean return to room `WAITING` ready for rematch, zero `DISCONN_P2P` / `OLXH186`) — **Verified Live**

---

## Milestone 4: Post-Match, Chat & Additional Matchmaking — IN PROGRESS
- [x] Persist match history & Elo rating (`K=32`, W/L/D/streak/goal stats) to SQLite (`match_store.py`) and serve `CMD_GET_GAMERESULTS` (`PES2018.exe sub_14197E810` schema) — *Verified via Unit Tests*
- [x] Register remaining menu/match telemetry & store commands (`CMD_SET_GAMEPLAYER_PLAYTIME`, `CMD_GET_STORE_PRODUCT_LIST`, `CMD_GET_STORE_TRANSACTION_STATE`, `CMD_GET_GAMERELAY_QUALITYCHECKLIST`) with IDA-verified response schemas — *Verified via Unit Tests*
- [x] Room & Block Text Chat (`CMD_SEND_TEXTCHAT` -> echo `CMD_WATCH_TEXTCHAT` with `PES2018.exe sub_141999A00` schema & `CHAT_SEND`/`CHAT_BAN` filtering) — *Verified via Unit Tests*
- [x] `CMD_GET_GAME_TEAM_LIST` (all 478 official PES 2018 Data Pack 4.00 clubs & national teams with `TEAM_A`–`TEAM_E` classes & `division_point` values) — **Verified Live**
- [x] Quick Match (`CMD_START_MATCHING` -> `CMD_WATCH_MATCHING` -> `CMD_GET_GAMERELAY` P2P -> full match to Full Time) — **Verified Live**
- [x] Match Analytics telemetry (`CMD_GET_MATCH_ANALYZE`, `CMD_SEND_MATCH_ANALYZE`, `PES2018.exe sub_1418DEC20` schema) — *Verified via Unit Tests*
- [ ] LiveUpdate CPK hosting via `/flow` (`CMD_GET_DLC_FILELIST`) for squad/option file syncing across clients
- [ ] Proper `CMD_GET_SERVER_ENV` timeout configuration (to prevent premature `GNCX331` timeouts on slower machines)

---

## Milestone 5: Extended Modes (Optional) — IN PROGRESS
- [x] Online Divisions & Rankings (`OC_RANK` matchmaking, 10-match seasons D12–D1, `CMD_GET_DIVISION_INFO`, `CMD_GET_DIVISION_POINT_INFO`, `CMD_FINISH_SEASON`, and HTTP JSON rankings `CMD_GET_DIVISION_RANKING*` / `CMD_GET_RANKING*`) — **Verified Live** (`0-1 RANK_MATCH`, `D12`, `+370 pts`, `remaining=9`)
- [ ] Online Co-op Lobby, Clans & UDP GameRelay (`MODE_CS` / `Lltcp`) — Lobby, Clans, Casual Match group matching, UDP `Lltcp` 256B handshake, `ch=0`/`ch=1`/`ch=5` roster ACK, `ch=14`/`ch=15` open & `CMD_SET_GAMERELAY_CHECK_RES NOERR` verified live; post-`NOERR` match entry deferred to `[OPEN-06]` in [docs/ISSUES.md](ISSUES.md)
- [x] Competition / Tournament Mode (`COMPLG` — all 28 IDA-verified commands, 4 dynamic competitions, SQLite entries/standings/team rankings, per-competition P2P `COMPE` matchmaking & post-match result recording) — *Implemented & Verified via Unit Tests (pending live 2-client test)*
- [ ] MyClub Emulation
