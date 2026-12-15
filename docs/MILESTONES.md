# PES 2018 Revived — Milestones & Roadmap

Last updated: **2026-12-16**.

---

## Milestone 1: Core Transport, Crypto & Login — DONE (Verified Live)
- [x] Reverse engineering of `PES2018.exe` (Patch 1.05.00, Data Pack 4.00)
- [x] `NclMio` (word-swapped Blowfish ECB + XOR + MD5) & `NclEnhancedMio` (cross-platform AES-256-CBC via Windows CNG `bcrypt.dll` fast path + pure-Python FIPS-197 / optional `cryptography` fallback + SHA-256)
- [x] Async TCP Gate/Account/Menu/Lobby server (`10000`), HTTP GateInfo/AuthSteam/Avatar/Rankings/Assets/Flow/Portal server (`80`), UDP STUN server (`3478`), and UDP GameRelay server (`15000`)
- [x] Full login flow, dual same-PC `ACCOUNT -> MENU` FIFO handoff, player profile creation, SQLite persistence (`pes18_revived.db`), HTTP Avatars, News, LiveUpdate check, and SQLite Game Plan persistence (`CMD_SET_GAMEPLAN` / `CMD_GET_GAMEPLAN`)
- [x] Public Web User Portal (`/` & `/downloads`) with `hosts` setup, LiveUpdate status, and optional license patch downloads (1 MB chunked `/dlc/` streaming) + Web Admin Panel (`/admin`) for session logout, new account creation, account switching, Custom Online Information (News & Privacy Policy / EULA) Editor, Custom Cup Editor (CRUD + timer reset), LiveUpdate management, and custom PNG Banner/Logo uploads
- [x] Unit & end-to-end protocol test suite (`tests/` — 17 modular files, **58/58 passing**, including **213-route** smoke check, FIPS-197 / cross-platform AES parity tests, Web User Portal / Custom Online Information / EULA & chunked HTTP streaming tests, `CMD_GET_SERVER_ENV` schema/override tests, Online Competition & Playoff bracket tests, PES LEAGUE 1v1 end-to-end & persistence tests, CRIWARE CPK / LiveUpdate / `install_patch` tests, GameRelay Lltcp protocol tests & memory hygiene tests)
- [x] Modular server architecture (Phase 1 & 2): `pes18_server/handlers/` package (gate, player, lobby, room, match, quickmatch, divisions, competition, competition_playoff, pesleague, pesleague_stats, coop_rooms, coop_matching, results, session) + `models.py` + `room_store.py` + `match_store.py` + `division_store.py` + `competition_store/` package + `pesleague_store/` package + `coop_store.py` + `team_data.py` + `aes_pure.py` + `aes_win32.py` + `portal_ui.py` + `http_portal.py` + `admin_ui.py` + `admin_cup_ui.py` + `http_admin.py` + route-table `http_server.py` + helper-factored `tcp_server.py` + [docs/ARCHITECTURE.md](ARCHITECTURE.md)

---

## Milestone 2: Multi-Client LAN & Friendly Match Lobby — DONE (Verified Live)
- [x] Real 2-client LAN & dual-window PC test setup
- [x] IP-pinned account slots + 5-second FIFO `ACCOUNT -> MENU` lease preventing account swaps on reconnect / dual launch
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

## Milestone 4: Post-Match, Chat, Quick Match & Online Divisions — DONE (Core Verified Live)
- [x] Persist match history & Elo rating (`K=32`, W/L/D/streak/goal stats) to SQLite (`match_store.py`) and serve `CMD_GET_GAMERESULTS` (`PES2018.exe sub_14197E810` schema) — **Verified Live**
- [x] Register menu/match telemetry & store commands (`CMD_SET_GAMEPLAYER_PLAYTIME`, `CMD_GET_STORE_PRODUCT_LIST`, `CMD_GET_STORE_TRANSACTION_STATE`, `CMD_GET_GAMERELAY_QUALITYCHECKLIST`) with IDA-verified response schemas — *Verified via Unit Tests*
- [x] Room & Block Text Chat (`CMD_SEND_TEXTCHAT` -> echo `CMD_WATCH_TEXTCHAT` with `PES2018.exe sub_141999A00` schema & `CHAT_SEND`/`CHAT_BAN` filtering) — *Verified via Unit Tests*
- [x] `CMD_GET_GAME_TEAM_LIST` (all 478 official PES 2018 Data Pack 4.00 clubs & national teams with `TEAM_A`–`TEAM_E` classes & `division_point` values) — **Verified Live**
- [x] Quick Match (`CMD_START_MATCHING` -> `CMD_WATCH_MATCHING` -> `CMD_GET_GAMERELAY` P2P -> full match to Full Time) — **Verified Live**
- [x] Online Divisions & Rankings (`OC_RANK` matchmaking, 10-match seasons `D12`–`D1`, `CMD_GET_DIVISION_INFO`, `CMD_GET_DIVISION_POINT_INFO`, `CMD_FINISH_SEASON`, and HTTP JSON rankings `CMD_GET_DIVISION_RANKING*` / `CMD_GET_RANKING*`) — **Verified Live** (`0-1 RANK_MATCH`, `D12`, `+370 pts`, `remaining=9`)
- [x] Match Analytics telemetry (`CMD_GET_MATCH_ANALYZE`, `CMD_SEND_MATCH_ANALYZE`, `PES2018.exe sub_1418DEC20` schema) — *Verified via Unit Tests*

---

## Milestone 5: Online Competitions (`COMPLG`), Playoff & Custom Cup Editor — DONE (Verified Live)
- [x] All 28 IDA-verified `COMPLG` commands (`CMD_GET_COMPLG_LIST`, `CMD_GET_COMPLG_INFO`, `CMD_JOIN_COMPLG`, `CMD_SET_COMPLG_TEAM`, `CMD_GET_COMPLG_PRE_RESULTS`, `CMD_GET_COMPLG_MYRESULTS`, `CMD_GET_COMPLG_TEAMRANKING`, `CMD_GET_COMPLG_GOALRANKING`, `CMD_GET_COMPLG_ASSISTRANKING`, `CMD_GET_COMPLG_TOURNAMENT`, `CMD_GET_COMPLG_PLAYOFF_*`, `CMD_REQWATCH_COMPLG_*`, etc.)
- [x] Persistent SQLite `competitions` catalog + **Custom Cup Editor** in `/admin` (create, edit, delete, toggle enabled, reset countdown timer) — **Verified Live** (`Unimma Cup`)
- [x] Live ticking `Time Left` countdown (`< 99:59` window verified via `sub_140C36A50`) & `Rating: OFF` (`entry_limit_rating_max = 9999` verified via `sub_140C45860`) — **Verified Live** (`Time left: 58:07`)
- [x] SQLite Game Plan persistence (`CMD_SET_GAMEPLAN` / `CMD_GET_GAMEPLAN`, fixing scrambled formations on entry) — **Verified Live**
- [x] Custom PNG **Banner** (`1000×100 px`, 10:1) & **Logo** (`256×256 px`, 1:1) upload + HTTP serving via `UtilDlImg` (`sub_140F3D4C0`), extensionless AFP filename fix (`sub_1400C83E0`), and clean `NO_LICENSE` menu theme override to prevent UCL emblem overlap (`sub_140DE44C0`) — **Verified Live**
- [x] Knockout / Playoff Bracket Engine (`competition_store/playoff.py` + `handlers/competition_playoff.py`): Top-16 seeding, automatic BYE cascading for 2–16 players (`MATCH_1` -> `MATCH_2` -> `MATCH_3` -> `MATCH_4`), IDA-verified `OnlineModeTaskCompeWatching` push state machine (`CMD_WATCH_COMPLG_MATCH_START_TIME` -> `END_PRE (YES)` -> `END (FINAL_ADVANCEMENT)` -> `MenuMode=3` sync -> `MATCH_START (time_limit=1800)` -> `END_MATCH (NORMAL_END)` -> `END (END_PLAYOFF)`), `CMD_GET_COMPLG_TOURNAMENT` / `PLAYOFF_MATCH_NTL` / `PLAYOFF_PLAY_OK` / `PLAYOFF_RESULTS` / `COMMENDATION_DATA`, Champion/Runner-Up GP rewards, and `[Test Only]` Start Playoff / Reset Qualifier triggers in `/admin` — **Verified Live** (full 2-player Final `0-2 NORMAL_END` -> `CMD_WATCH_COMPLG_END_MATCH` / `END_PLAYOFF` -> `CMD_GET_COMPLG_COMMENDATION_DATA` -> clean exit)

---

## Milestone 6: PES LEAGUE Mode (`compe_mode = "PESLEAGUE"`) — DONE (Verified Live)
- [x] All 16 IDA-verified `CMD_*_PESLEAGUE_*` commands + `CMD_GET_ONLINE_AD_FILE` split cleanly into `handlers/pesleague.py` & `handlers/pesleague_stats.py`
- [x] Persistent SQLite `pesleague_store/` package (`schema.py`, `catalog.py`, `standings.py`) with seeded 1v1 competitions (`compe_id=101` Weekly Finals 1v1 & `compe_id=102` Season 1 Championship), dynamic PNG banner serving (`pesLeagueMainBannerDL` / `pesLeagueMyCulbMainBannerDL`), and all 478 official Data Pack 4.00 teams imported from `team_data.py`
- [x] IDA-verified `1VS1_MAINMENU_INFO` matching schedule (`sub_140DF4BB0`), per-`(compe_id, round_id)` matchmaking queue isolation (`PES_LEAGUE`), Balanced Stats (`is_equalization='YES'`), and automatic Full Time verdict persistence (`points`, `W/D/L`, `match_num`, `goals_for/against`, `continuous_win`, live `RANKING` / `RANKING_BYID`) — **Verified Live** (full 2-player 90' match `1-0 NORMAL_END` -> `pts=3, 1/5` & `pts=0, 1/5` -> zero unhandled commands)

---

## Milestone 7: LiveUpdate CPK Hosting, CRIWARE CPK Codec & License Patch Tooling — DONE (Verified Live)
- [x] IDA Pro reverse engineering of `CMD_GET_DLC_FILELIST` (`sub_141A1B1C0`), `LiveDataSetFlow.cpp` (`sub_141D21BB0`, MD5/SHA-256 verification with **no RSA signature**), SaveData slot `26` (`C:\ProgramData\KONAMI\PRO EVOLUTION SOCCER 2018\save\LIVE00000000` via `sub_1411AEC00`), global CRIWARE binder priority hierarchy (`dt*.cpk` = `0/2`, `DpFileList.bin` = `4`, `LIVE00000000` = `100`), `version_wu.bin` parser (`sub_141257890` / `sub_141257600`), `v123` 14-array delta record caps (`sub_141D1E130`), and CRIWARE `Sorted=1` TOC binary search order (`full_path.upper()`, verified against `dt80_400E_x64.cpk`)
- [x] Pure-Python CRIWARE CPK v7.14 reader/writer and `3,080`-byte `DpFileList.bin` codec (`pes18_server/cpk.py`)
- [x] Server-side LiveUpdate hosting (`pes18_server/dlc_store.py`, `/pes18/flow`, `GET/HEAD /dlc/<file>`, dynamic `livedata_version` in `CMD_GET_SVRVERSION`, and `/admin` upload/toggle/delete panel)
- [x] CLI LiveUpdate builder (`tools/build_liveupdate_cpk.py`, enforcing all 14 `v123` delta limits) & universal license/DLC patch installer and HTTP sync tool (`tools/install_patch.py`: `install --from-dir/--from-server/--hardlink`, `make-manifest`, `uninstall`)
- [x] **Verified Live**: `LIVE00000000.cpk` (`v102`) downloaded once on startup, verified & saved to `LIVE00000000`, applied cleanly on Online Lobby entry with zero re-downloads across logins/menus, alongside synced full-license `download/` + `DpFileList.bin` packs on P1 & P2 without modifying `PES2018.exe`

---

## Upcoming Modes & Features Planned for Reverse Engineering (Roadmap)

The following PES 2018 modes and server subsystems are queued for future reverse engineering in `PES2018.exe` (IDA Pro / REA):

### 1. PES LEAGUE Mode (`compe_mode = "PESLEAGUE"`) — DONE (Verified Live)
- Implemented full 1v1 PES LEAGUE flow (`pesleague_store/`, `handlers/pesleague.py`, `handlers/pesleague_stats.py`) with 16 `CMD_*_PESLEAGUE_*` commands + `CMD_GET_ONLINE_AD_FILE`, default PNG banner serving, per-competition matchmaking queue isolation, and persistent SQLite standings/rankings. Verified end-to-end in a live 2-player 90' match (`1-0 NORMAL_END`).

### 2. myClub Mode (Full Emulation)
- **Onboarding & Economy**: First-time myClub setup, starter squad grant, GP & myClub Coins balances, daily login bonuses, inbox/present box (`CMD_*_MYCLUB_*`), and store/achievement rewards.
- **Squad, Managers & Tactics**: Manager catalog & formations, Team Spirit calculation, player slots, contract renewals, stamina/recovery items, and player EXP/level progression.
- **Agents, Scouts & Auctions**: Top Agents, Special Agents (ball spinning animation & rarity tables), Scout combinations, and Auction House bidding.
- **myClub Match Modes**: myClub Ranked Match, VS COM Challenge Cup, SIM Match, myClub Online Competition (`compe_mode = "MYCLUB"`), and myClub Co-op.

### 3. Team Play Lobby (`11v11` / Multi-User Lobby)
- Reverse-engineer multi-user Team Play room creation, fixed-cursor player/position selection, multi-slot `CMD_REQWATCHL_ROOMPLAYERLIST_NTL` & `CMD_SET_GAMEMEMBER` schemas (up to 22 players), and relay/P2P session synchronization.

### 4. Online Co-op Match Entry Completion (`[OPEN-06]`, `MODE_CS` / GameRelay)
- Reverse-engineer the post-`CMD_SET_GAMERELAY_CHECK_RES (NOERR)` protocol on `Lltcp` `ch=14`/`ch=15` (`Msp`/RTT probe or `CMD_WATCH_GAMERELAY_CHECK_RES` trigger) to transition past `"Checking Connection Status."` into live 2vCOM / 3vCOM / 3v3 Co-op kickoff, plus post-match Co-op Level, rating, and Clan point persistence.

### 5. Online Competition Knockout / Playoff Bracket Engine — DONE (Verified Live)
- Implemented full SQLite-backed Top-16 knockout bracket engine (`comp_playoffs`), IDA-verified `CMD_GET_COMPLG_TOURNAMENT` / `PLAYOFF_MATCH_NTL` / `PLAYOFF_PLAY_OK` / `PLAYOFF_RESULTS` / `COMMENDATION_DATA` + `CMD_WATCH_COMPLG_*` pushes, Champion/Runner-Up GP rewards, and `[Test Only]` `/admin/cup/playoff` trigger/reset controls. Verified end-to-end in live 2-player Playoff Final (`0-2 NORMAL_END` -> `COMMENDATION_DATA`).

### 6. LiveUpdate & DLC File Hosting (`/flow` `CMD_GET_DLC_FILELIST`) — DONE (Verified Live)
- Reverse-engineered `CMD_GET_DLC_FILELIST` (`sub_141A1B1C0`), `LiveDataSetFlow.cpp` (`sub_141D21BB0`), global CRIWARE binder priority `100` (`sub_1411AEC00`), `v123` delta limits, and `Sorted=1` `full_path.upper()` TOC order. Implemented `dlc_store.py`, `cpk.py`, `/admin` LiveUpdate controls, `tools/build_liveupdate_cpk.py`, and `tools/install_patch.py` — **Verified Live (`v102`)**.

### 7. Server Environment & Timeout Configuration (`[FIXED-22]`, was `[OPEN-03]`) — DONE
- Reverse-engineered all 23 fields of `CMD_GET_SERVER_ENV` (`sub_141B0F0E0`, `sub_140FAD630`, `sub_141C6CDE0`, `sub_141DB1B60`) and added configurable `server_env` match timeout settings (`match_client_timeout_load_timeout=300s`, etc.) in `config.json` & `pes18_server/config.py`.

### 8. Cross-Platform Crypto Backend (Linux / macOS / CI) — DONE
- Split AES-256-CBC in `pes18_server/crypto.py` into `pes18_server/aes_win32.py` (Windows CNG `bcrypt.dll` fast path) and `pes18_server/aes_pure.py` (pure-Python FIPS-197 AES-128/192/256 CBC with optional `cryptography` acceleration). Verified against NIST FIPS-197 Appendix C.3 vectors and bit-for-bit parity with Windows CNG in `tests/test_crypto_codec.py`, removing `crypto.py::_run_cbc` from `tools/size_baseline.json` (now 9 legacy entries).

### 9. Web User Portal, Optional License Patch Download & Custom Online Information (`[FIXED-25]` / `[FIXED-26]`) — DONE (Verified Live)
- Implemented public player-facing web portal (`pes18_server/portal_ui.py`, `pes18_server/http_portal.py`) at `GET /` and `GET /downloads` showing live server status, online player count, copyable `hosts` snippet, active LiveUpdate (`LIVE00000000`) version/MD5, and an **Optional Full-License Patch Downloads** table reading `dlc/patch_manifest.json` with one-command `tools/install_patch.py --from-server` sync instructions and 1 MB chunked HTTP streaming for `GET/HEAD /dlc/<file>`.
- Fixed Online Information News (`NO_BANNER_INFO` / `0x142FE3198` + int `param_1`/`param_2`) and Privacy Policy / EULA (`UrlType[9] = EULA_PES` -> `GET /pes18/eula`), and added a SQLite-backed **Custom Online Information & Privacy Policy Editor** (`info_store.py`, `admin_info_ui.py`) in `/admin`. Verified live in `PES2018.exe` and `tests/test_portal.py`.
