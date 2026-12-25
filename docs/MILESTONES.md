# PES 2018 Revived — Milestones & Roadmap

Last updated: **2026-12-25**.

## Per-Mode Completion Summary

**Overall Weighted Mode Progress: `100.0%` (`8 / 8` modes Live)**

| Mode | Progress | Status | Implemented / Remaining |
|---|---:|---|---|
| Friendly Match Lobby (1v1) | `100%` | Live | Lobby/block/rooms, owner handover, chat, gameplan save, full P2P 1v1 match, Elo & history |
| Quick Match | `100%` | Live | Matchmaking options, queue/cancel, P2P `CMD_GET_GAMERELAY`, full 1v1 match & Elo persistence |
| Online Divisions | `100%` | Live | `OC_RANK`, 478 teams (`TEAM_A`–`E`), 10-match `D12`–`D1` seasons, promotion/relegation & HTTP rankings |
| Online Competition (Qualifier & Playoff) | `100%` | Live | 28 `COMPLG` cmds, rolling windows, Top-16 knockout playoff brackets, Custom Cup & PNG Banner/Logo Editor |
| PES LEAGUE (1v1) | `100%` | Live | 16 `PESLEAGUE` cmds + `ONLINE_AD`, dynamic banners, Balanced Stats 1v1, persistent rankings |
| Online Co-op | `100%` | Live | Casual Match, Clan Match & myClub CO-OP verified live end-to-end via `MODE_CS` / GameRelay `Lltcp` (`ch=0/1/5/9..15`), binary-verified 18-man myClub squad election (`18/36/54` buckets + 94-field `PlayerParam` CSV), full-time verdicts, atomic Clan stats (`ONLINE`/`MYCLUB`) & HTTP `CLAN_RANKING`/`BYID`, full Clan CRUD/Settings/Search/Requests (`JOIN`/`INVITE` + `ACCEPT`/`REJECT` confirm sync), Follow & Reject lists, idempotent Co-op Level XP (`FINISHED`) |
| myClub | `100%` | Live | All `136/136` commands live & verified (`schema v15`, `344` total server routes, `0` stubs, incl. 3 myClub CO-OP squad assembly cmds): Onboarding (`mc.usm` intro movie, Sabatini/Aramburu/Fischer/Roldan starter managers, authentic Loan Players, non-looping tutorial, Reset Team), Konami-balanced GP/Coins economy & 7-day Daily Login Bonus, Records (50/100/200 Coins), patch-agnostic `DpFileList.bin` split-CPK scanner with binary Legend/dummy separation, Agents/Scouts/Managers/Auctions, VS COM & atomic post-match progression, VS COM & Online Challenge Cups, Divisions (Online 1v1 & SIM) + HTTP rankings, Cloud Match Bonus, myClub Store, Custom Inbox (GP/Coins/Special Agent/Top Agent/Scout/Item), Custom News/Popup (`myclub_news_reads` per-account read tracking), `/api/*` REST API & `/admin` editors |
| Team Play Lobby (11v11) | `100%` | Live | 22-slot `MULTI` / `MOMLobby` rooms (`PL_VS_PL` & `PL_VS_COM`), `MODE_CS` / GameRelay `Lltcp` relay (`sg_identifier="mom_<rid>"`), side/captain sync (`CMD_SET_GAMEMEMBERENV`), per-side team chat, kick/block (`ERR_JOINKICKEDROOM`), spectator-safe `END`/`CMD_LEAVE_GAME` barriers, mid-match `CMD_SEND_ABNORMALEND` recovery & playerlist sync, persistent 13-position ratings (`CMD_SET/GET_POSITION_RATING`) & 6-role Room Best Players (`CMD_GET_ROOM_BESTPLAYER`) — **Verified Live (`2-0 NORMAL_END` Full Time + `9-0` VS COM)** |

---

## Milestone 1: Core Transport, Crypto & Login — DONE (Verified Live)
- [x] Reverse engineering of `PES2018.exe` (Patch 1.05.00, Data Pack 4.00)
- [x] `NclMio` (word-swapped Blowfish ECB + XOR + MD5) & `NclEnhancedMio` (cross-platform AES-256-CBC via Windows CNG `bcrypt.dll` fast path + pure-Python FIPS-197 / optional `cryptography` fallback + SHA-256)
- [x] Async TCP Gate/Account/Menu/Lobby server (`10000`), HTTP GateInfo/AuthSteam/Avatar/Rankings/Assets/Flow/Portal server (`80`), UDP STUN server (`3478`), and UDP GameRelay server (`15000`)
- [x] Full login flow, dual same-PC `ACCOUNT -> MENU` FIFO handoff, player profile creation, SQLite persistence (`pes18_revived.db`), HTTP Avatars, News, LiveUpdate check, and SQLite Game Plan persistence (`CMD_SET_GAMEPLAN` / `CMD_GET_GAMEPLAN`)
- [x] Public Web User Portal (`/` & `/downloads`) with `hosts` setup, LiveUpdate status, and optional license patch downloads (1 MB chunked `/dlc/` streaming) + Web Admin Panel (`/admin`) for session logout, new account creation, account switching, Custom Online Information (News & Privacy Policy / EULA) Editor, Custom Cup Editor (CRUD + timer reset), LiveUpdate management, and custom PNG Banner/Logo uploads
- [x] Unit & end-to-end protocol test suite (`tests/` — 29 modular files, **119/119 passing** on Python 3.12 & 3.15, including **344-route** smoke check, FIPS-197 / cross-platform AES parity tests, Web User Portal / Custom Online Information / EULA & chunked HTTP streaming tests, `CMD_GET_SERVER_ENV` schema/override tests, Online Competition & Playoff bracket tests, PES LEAGUE 1v1 end-to-end & persistence tests, myClub Phases 1–4e + myClub CO-OP 18-man squad election & 94-field `PlayerParam` CSV tests, Online Co-op `MODE_CS` / GameRelay `Lltcp` `ch=6..15` TX-unlock & `ch=9` lockstep + Clan CRUD/Settings/Search/Requests/Follow/Reject + Full-Time Clan Stats & HTTP `CLAN_RANKING` tests, Team Play Lobby 11v11 `MULTI` rooms/GameRelay `SC`/position ratings/room best-player/kick/mid-match abandon tests, CRIWARE CPK / LiveUpdate / `install_patch` tests & memory hygiene tests)
- [x] Modular server architecture (Phase 1 & 2): `pes18_server/handlers/` package (gate, player, lobby, room, room_push, match, teamplay, quickmatch, quickmatch_relay, divisions, competition, competition_rankings, competition_playoff, pesleague, pesleague_stats, coop_rooms, coop_matching, coop_clans, coop_social, myclub*, results, session) + `models.py` + `room_store.py` + `teamplay_store.py` + `match_store.py` + `division_store.py` + `competition_store/` package + `pesleague_store/` package + `myclub_store/` package + `coop_store.py` + `coop_social_store.py` + `coop_stats_store.py` + `info_store.py` + `team_data.py` + `aes_pure.py` + `aes_win32.py` + `portal_ui.py` + `http_portal.py` + `http_api.py` + `admin_*` + `http_admin*` + route-table `http_server.py` + helper-factored `tcp_server.py` + [docs/ARCHITECTURE.md](ARCHITECTURE.md)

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

## Milestone 8: myClub Phase 1 — Menu, Starter Squad, Economy & Inbox — DONE (Verified Live)
- [x] Modular `pes18_server/myclub_store/` package (`constants.py`, `schema.py`, `economy.py`, `squad.py`, `serializers.py`) with versioned SQLite migrations (`myclub_schema_version` v1 -> v2), server-authoritative transactional GP/Coins ledger (`with self._conn:`), and deterministic `pid`-seeded 18-man starter squad + coach (numeric IDs only; zero game assets distributed)
- [x] Modular `pes18_server/handlers/` myClub handlers (`myclub.py`, `myclub_menu.py`, `myclub_inbox.py`) implementing 32 binary-verified `PES2018.exe` commands across entry/catalogs, user profile, players/coaches/squads, Main Menu, Divisions (`D12` 10-match season), Inbox (`PRESENTLIST` / `RECV_MYCLUB_PRESENT`), Squad Save (`GAMEPLAN`/`GAMEPLAYER`/`NAME`), and auxiliary queries
- [x] Key `PES2018.exe` RE findings applied: `CMD_RECV_MYCLUB_PRESENT` `receive_result_list[].result` enum (`SUCCESS_ADDED`, `0x1402C2260` / `0x140E91955`), player `contract_term` in minutes (`90 = 1 match`, `0x140DFF64A`), coach `contract_term` in matches (`uint8`, `0x140C97607`), and coach `adaptability_rate` scaled by `100,000` (`0x186A0`, `sub_1412DFB10` `0x1412DFB60..0x1412DFB86`)
- [x] **Verified Live**: myClub Main Menu (`test FC`, `D12`, `D. SIMEONE`), `Squad 1` (18 players with real names/faces, `Remaining Contract Duration: 10`, normal `Team Spirit`), Inbox welcome gift claim (`15,000 -> 25,000 GP` with zero error), and SQLite persistence verified across restart + `tests/test_myclub.py`

---

## Milestone 9: myClub Phase 2 — Squad, Contract, Release, EXP Trainers & Boosts — DONE (Verified Live)
- [x] Extended `pes18_server/myclub_store/` with versioned SQLite schema migration `v2 -> v3` (`myclub_items`, `myclub_staff`, `myclub_player_numbers`, `myclub_profile_extras`, `adaptability_rate` on `myclub_coaches`, `coach_unique_ids_json` on `myclub_squads`) and modular `actions.py` + `training.py` mixins; expanded deterministic starter roster to 22 players (18 in `Squad 1` + 4 Reserves) so client-side Release & Convert to Trainer thresholds work out of the box
- [x] Added 28 IDA Pro Hex-Rays verified Phase 2 commands (`245 -> 273` routes) across `pes18_server/handlers/myclub_actions.py` & `pes18_server/handlers/myclub_training.py`: contract renewals (`GP`/Coins/Contract Ticket), player & coach release, Lock/Unlock (`PROTECTED_ENABLE`/`DISABLE`), custom uniform numbers, Squad CRUD (`CREATE`/`COPY`/`DELETE`/`GET_MAIN_SQUAD`/`SET_SQUAD_COACH`), player/scout slot expansion, team name/base/hometown settings, EXP trainers (`GET`/`CREATE`/`USE_MYCLUB_STAFF`), stamina recovery, tactical training, and coach adaptability/management boosts
- [x] Deep IDA Pro Hex-Rays audit of encoders, decoders, `OnResponse` handlers (`sub_140E6DB30`, `sub_140E70780`, `sub_140E96960`, `sub_140E9CA00`), and `sub_140DF1300`: fixed `base_player_info.play_style` string enum (`PLAY_STYLE_NONE`), accurate `exp_current_level` gauge delta, and `CMD_GET_MYCLUB_MAIN_SQUAD` (`sub_1419D5450`)
- [x] **Verified Live**: Contract renewal, Lock/Unlock, Release, Convert to EXP Trainer (`CMD_CREATE_MYCLUB_STAFF`), Apply EXP Trainer & level-up (`CMD_USE_MYCLUB_STAFF`), and Squad Create/Switch (`CMD_CREATE_MYCLUB_SQUAD`) verified live in `PES2018.exe` + `tests/test_myclub_phase2.py`

---

## Milestone 10: myClub Phase 3 — Agents, Scouts, Managers, Loans, Auctions & Visual `/admin` Editor — DONE (Verified Live)
- [x] Added 30 IDA Pro Hex-Rays verified Phase 3 commands (`273 -> 303` routes) across `pes18_server/handlers/myclub_agents.py`, `myclub_managers.py`, and `myclub_auctions.py`: Top/Special Agents (2-step Buy + Ball-Spin Roulette), 1–3 Scout Combination & Simulator, Manager Market (`Coach.bin` native formations), Loan Players, `CMD_CHECK_MYCLUB_STORE`, and full Scout Auction House (Search, Watch/Wish List, Live Bidding with atomic outbid GP refunds, Final Round Reservation/Cancel, Price Rankings, Tender Users, Reports & automatic expiry settlement)
- [x] Extended `pes18_server/myclub_store/` with schema migrations `v3 -> v6` (`myclub_owned_agents`, `myclub_agent_usage`, `myclub_auctions`, `myclub_auction_bids`, `myclub_auction_watch`, `myclub_auction_wish`, `myclub_custom_agents` with multi-club `team_ids` & custom box-draw `player_ids`) + `agents.py`, `auctions.py`, `auction_lists.py`, `custom_agents.py`, `recruit_pool.py`, `recruit_serializers.py`, `cpk_scanner.py`, and `recruit_catalog.py`
- [x] Reverse-engineered `PES2018.exe` roulette animation gate (`sub_140C92340 @ 0x140C923CD`: `sum(lottery_ball_cnt_list[0..4]) == 100`), `Chances of signing` `rate_table[5]` scale (`100000` = `100.000%`), `Player.bin` 192-byte bitfield unpacker (`sub_141273490`) + exact Lv.30 OVR engine (`sub_141B1AC30` @ `0x1425CA280..0x1425CA9B0`), `Team.bin` (1400B) & `Country.bin` (1348B, `nation_id = (u32 @ 0 >> 10) & 0x1FF`)
- [x] Built optional runtime local CPK scanner (auto-loads 16,418 SmokePatch X20 players, 556 clubs, 214 nations & 569 coaches in 0.12s; zero game files in repo, deterministic 87-player DP4 fallback for CI) and upgraded `/admin` with a **Visual myClub Special Agent Editor** (League checkboxes, searchable multi-club chip picker, nation dropdown, manual Box Draw player search picker, real-time Pool/Odds preview, CPK rescan, and atomic GP/Coins Quick Top-Up)
- [x] **Verified Live**: Ball-spin roulette animations, 100% matched roulette vs. card ball colors, accurate `Chances of signing` percentages (`25.1%` Black / `74.9%` Gold), full 16,418-player SmokePatch X20 pool, and `/admin` Visual Agent Editor + Top-Up verified live in `PES2018.exe` + `tests/test_myclub_phase3.py` & `tests/test_myclub_admin_cpk.py`

---

## Milestone 11: myClub Phase 4a — VS COM Match Flow & Squad Gameplan Fix — DONE (Verified Live)
- [x] Added 5 IDA Pro Hex-Rays verified VS COM commands (`303 -> 308` routes) in `pes18_server/handlers/myclub_vscom.py` & `pes18_server/myclub_store/vscom.py` (`MYCLUB_SCHEMA_VERSION = 7`, DDL split into `schema_ddl.py`): `CMD_GET_MYCLUB_COM_MATCH_INFO`, `CMD_GET_MYCLUB_VSCOM_OPPONENT` (`pid = 0xFFFFFFFF` triggering `PES2018.exe`'s native `Team.bin` COM club loader), `CMD_SET_MYCLUB_VSCOM_GAMERESULT` (real 2-entry `team` uint IDs + `score` per-half `packb` structs + automatic HOME/AWAY detection + login-flush guard), `CMD_GET_MYCLUB_GAME_BONUS` (`gp != 0`, `bonus_rate / 100.0f`, daily first-win GP + free Scout), `CMD_GET_MYCLUB_SQUAD_BONUS_TARGET_PLAYERLIST`, and `CMD_GET_MYCLUB_COMMENTARY_INFO` (`sub_141993440` / `sub_140E9FCC0`)
- [x] Fixed myClub Squad Management position reset bug (`sub_140E7F490` -> `sub_140DE7D20` -> `sub_140DE7C60` requiring raw decoded `gameplan_data_size == 528` instead of 704-char Base64 length) via `raw_gameplan_byte_size()` across `CMD_GET_MYCLUB_SQUADLIST`, `CMD_GET_MYCLUB_MAIN_SQUAD`, and `CMD_GET_MYCLUB_SQUAD_GAMEPLAN`
- [x] **Verified Live**: Squad position persistence (`D. ALABA` staying at `LB`), zero ghost login GP, and full 90' VS COM match end-to-end through Full Time, Match Rewards, Scout reward, Manager Contract Extension screen, and clean return to myClub Main Menu with zero `Unhandled command` warnings + `tests/test_myclub_vscom.py`

---

## Milestone 12: myClub Phase 4b — Atomic Post-Match Progression & Idempotency — DONE (Verified Live)
- [x] Authored [docs/MYCLUB_RULES.md](MYCLUB_RULES.md) separating IDA-verified `PES2018.exe` behavior from server design formulas for GP, EXP, contracts, stamina, Manager Norma, Team Spirit, and transaction idempotency
- [x] Implemented `pes18_server/myclub_store/progression.py` (schema `v8`: `myclub_match_dedup`, `myclub_players.affinity`, `myclub_coaches.current_point_*`, `myclub_vscom_state.last_exp_json`) executing GP, Scout, EXP/level-up, `-90`m player contract, stamina drain/bench recovery, Team Spirit affinity growth, and Manager Contract Extension Norma inside a single atomic SQLite transaction (`with self._conn:`)
- [x] Wired real post-match `CMD_GET_MYCLUB_GAMEPLAYER_EXPERIENCE` (`sub_1419D9540`) & `CMD_GET_MYCLUB_COACH_CONTRACT_NORMA` (`sub_1419A6590`), switched wire `player_level_need_exp` to per-level step XP (`DEFAULT_LEVEL_STEP_EXP`), and clamped `Lv. 30/30` max-level players to `exp_match = 0` so client animation never overflows to `Lv. 31/30`
- [x] **Verified Live & Soak-Tested**: Full 7-0 VS COM win live-verified (`+4,518 GP`, 3★ Scout, Manager Contract Extension points, stamina/contract/Team Spirit updates, EXP level-ups), plus `tests/test_myclub_progression.py` (test-first idempotency & mid-tx rollback) and 200-match + 200-duplicate soak test (`0` GP drift, `0` session leaks)

---

## Upcoming Modes & Features Planned for Reverse Engineering (Roadmap)

The following PES 2018 modes and server subsystems are queued for future reverse engineering in `PES2018.exe` (IDA Pro / REA):

### 1. PES LEAGUE Mode (`compe_mode = "PESLEAGUE"`) — DONE (Verified Live)
- Implemented full 1v1 PES LEAGUE flow (`pesleague_store/`, `handlers/pesleague.py`, `handlers/pesleague_stats.py`) with 16 `CMD_*_PESLEAGUE_*` commands + `CMD_GET_ONLINE_AD_FILE`, default PNG banner serving, per-competition matchmaking queue isolation, and persistent SQLite standings/rankings. Verified end-to-end in a live 2-player 90' match (`1-0 NORMAL_END`).

### 2. myClub Mode (Phase 3+: Agents, Scouts, Auctions & Match Modes)
- [x] **Phase 1 (DONE — Verified Live)**: Onboarding/entry, deterministic starter squad + coach, server-authoritative transactional GP/Coins balances, Squad Management (`Team Spirit`, contract duration, save gameplan/members/name), and Inbox/Present Box claims (`myclub_store/`, `handlers/myclub*.py`).
- [x] **Phase 2 (DONE — Verified Live)**: Contract renewals (`GP`/Coins/Tickets), player & coach release, Lock/Unlock protection, uniform number fixation, Squad CRUD (`CREATE`/`COPY`/`DELETE`/`MAIN_SQUAD`/`COACH`), slot extensions, team settings, EXP trainers (`GET`/`CREATE`/`USE_MYCLUB_STAFF`), stamina recovery, tactical training, and coach boosts (`handlers/myclub_actions.py`, `handlers/myclub_training.py`, `myclub_store/actions.py`, `myclub_store/training.py`).
- [x] **Phase 3 (DONE — Verified Live)**: Top/Special Agents (2-step ball-spin roulette), 1–3 Scout combinations & simulator, Manager Market, Loan Players, Auction House (live bidding, automatic outbid GP refunds, final-round reservations, watch/wish lists, settlement), optional local SmokePatch/DP4 CPK scanner (`16,418` players with exact `PES2018.exe` Lv.30 OVR), and `/admin` Visual Special Agent Editor (`handlers/myclub_agents.py`, `myclub_managers.py`, `myclub_auctions.py`, `myclub_store/cpk_scanner.py`, `custom_agents.py`, `admin_myclub_ui.py`).
- [x] **Phase 4a (DONE — Verified Live)**: VS COM match flow (`COM_MATCH_INFO`, `VSCOM_OPPONENT`, `VSCOM_GAMERESULT`, `GAME_BONUS`, `SQUAD_BONUS_TARGET_PLAYERLIST`, `COMMENTARY_INFO`), CPU difficulty ladder (`VERYEASY`–`LEGEND`), daily First Win GP + free Scout reward, and 528-byte raw `gameplan_data_size` fix (`handlers/myclub_vscom.py`, `myclub_store/vscom.py`).
- [x] **Phase 4b (DONE — Verified Live, Tagged `v0.7.0`)**: Documented rules in [docs/MYCLUB_RULES.md](MYCLUB_RULES.md), atomic SQLite `v8` post-match progression (`myclub_store/progression.py`: EXP/level-up via `CMD_GET_MYCLUB_GAMEPLAYER_EXPERIENCE` with per-level `DEFAULT_LEVEL_STEP_EXP` & `Lv. 30/30` cap, `-90` min player contract, stamina drain/bench recovery, Team Spirit `affinity` growth, manager `-1` contract & `CMD_GET_MYCLUB_COACH_CONTRACT_NORMA` auto-extension, `myclub_match_dedup` idempotency + rollback tests in `tests/test_myclub_progression.py` + 200-match soak test).
- [x] **Phase 4c (DONE — Verified Live, Tagged `v0.7.1`)**: VS COM Challenge Cup (`10 COMPEV` commands in `handlers/myclub_compev.py`, `myclub_store/compev.py`, `compev_banners.py`, schema `v9`, 3 seeded cups `ONEMATCH`/`KO`/`LEAGUE` with stylized PNG banners/logos, live wire `compe_mode="COM"` & `add_limit_match_num_max=0xFFFFFFFF`, Inbox First-Time/Repeat GP rewards — verified live in full 6–1 win vs Arsenal FC with `+4,518 GP` match reward + `10,000 GP` Inbox reward & zero log warnings, `tests/test_myclub_compev.py`).
- [x] **Phase 4d (DONE)**: myClub Divisions (Online 1v1 & SIM `MYCLUB_RANK`/`MYCLUB_RANK_SIM` queue isolation, independent `D12`–`D1` 10-match seasons & promotion Contract Renewal Tickets in `CMD_FINISH_MYCLUB_SEASON`, `CMD_GET_MYCLUB_HISTORYLIST`, `CMD_SEND_MYCLUB_MATCH_RATING`, HTTP `MYCLUB_RANKING` & `MYCLUB_RANKING_BYID`, `schema v10`, `tests/test_myclub_divisions.py`).
- [x] **Phase 4e & Full Single-Client Completion (DONE — Verified Live, Tagged `v0.8.0`, `133/133` single-client cmds, `0` stubs)**:
  - **Modes & Polish**: myClub Online Competition (`compe_mode = "MYCLUB"` seeded cups), Online Challenge Cup (`compe_mode="EVENT"` -> `"EVENT_COMPE"`, cups `5101..5102` + PNG banners), `myClub FRIENDLY MATCH` unlock (`sub_140EB5020` fix + `lobby_id=2`), isolated myClub `LAST 20 RESULTS`, 10 live-synced **myClub Records awarding 50/100/200 myClub Coins** (`PES_POINT`), `CMD_UPDATE_MYCLUB_COACH_CONTRACT`, `CMD_USE_MYCLUB_SPECIAL_TRAINING_COACH_ITEM`, `CMD_GET_MYCLUB_INCREASED_COINLIST`, `CMD_SET_MYCLUB_WISHLIST_AT_TOP`, live **Cloud Match Bonus** (`CMD_GET_MYCLUB_CLOUDMATCH_BONUS`), and myClub Store (7 TCP + 5 HTTP Steam MicroTxn endpoints).
  - **Onboarding, Tutorial & Konami Authenticity**: `CMD_RESET_MYCLUB_TEAM`, `cpk_dat/movie/mc.usm` opening movie, authentic starter managers (**SABATINI**, **ARAMBURU**, **FISCHER**, **ROLDAN** with 1056-byte Base64 `formation_data`), authentic starter Loan Players (`Ibrahimović`, `Bale`, `Lewandowski`, `Robben`, `Sánchez`, 5–7 matches, `Lv. 30/42..45`), monotonic zero-loop tutorial auto-progression, authentic Konami GP/Coins economy balance (`schema v14`), 7-day Daily Login Bonus (`7,500 GP + 70 Coins`/week), and patch-agnostic `DpFileList.bin` split-CPK scanner with binary Legend/dummy separation (`Team.bin ttype==2`, `SpecialPlayerAssignment.bin kind==5`).
  - **Web REST API & `/admin` Ops**: JSON REST API (`/api/*` in `http_api.py`, documented in [docs/API.md](API.md)) + `/admin` UI (`admin_myclub_ops_ui.py`) for Custom Inbox gifts (`schema v15`: GP, Coins, Special Agent, Top Agent, Scout & Items — single & broadcast), Custom myClub News (`EVENT` ticker & `URGENT` campaign popup modal with per-account `myclub_news_reads` read-once tracking), and Web Club Switcher (`POST /api/myclub/club`), plus [docs/CUSTOM_PATCHES.md](CUSTOM_PATCHES.md).
- [x] **myClub CO-OP Squad Assembly (DONE — Verified Live, Tagged `v0.9.0`)**: `CMD_GET_MYCLUB_ALL_COOP_MEMBER_LIST` (`sub_141AAB950`/`sub_140EEB6C0`/`sub_140F0DBE0`, strict `18/36/54` per-teammate buckets + `pid`), `CMD_SET_MYCLUB_COOP_MEMBER_LIST` (`sub_140EB2B70`, `"NotImplement"` sanitization), and `CMD_GET_MYCLUB_CONFIRM_COOP_SQUAD` (`sub_141AB0FF0`/`sub_140EED680`, exact 94-field `PlayerParam` CSV via `myclub_store/player_params.py` matching `sub_141273490`/`sub_140DF7920`) — verified live into synced kickoff (`1ST`) on 2 windows with real heights/weights, OVRs, and positions (`tests/test_coop.py`, `tests/test_coop_polish.py`).

### 3. Team Play Lobby (`11v11` / Multi-User Lobby, Tagged `v1.0.0`) — DONE (Verified Live)
- Reverse-engineered `OnlineModeTaskMOMLobbyRoomMain` (`sub_140E56450`, `sub_140E56F80`, `sub_140E584E0`, `sub_140E57E70`), `MOMLobbyCmdGetGamerelay::OnResponse` (`sub_140E939E0`), `MOMLobbyProcessConnectMatchRelay` (`sub_141169960`), `OnlineModeTaskSyncSelectSideInMulti` (`sub_140E59BF0`), and `RoomState` enum (`0x1402BDFB0`) in `PES2018.exe` (IDA Pro Hex-Rays).
- Implemented `pes18_server/teamplay_store.py` (`player_position_ratings` SQLite persistence, 13 position slots + 6 role best-player buckets) and `pes18_server/handlers/teamplay.py` (`CMD_GET_ENTRY_GAME` schema fix, `CMD_SET_GAMEMEMBERENV`, `CMD_GET_ROOM_BESTPLAYER`, `CMD_SET_POSITION_RATING`, `CMD_GET_POSITION_RATING`, `CMD_SEND_KICK_REQUEST` / `ERR_JOINKICKEDROOM`, and mid-match `CMD_SEND_ABNORMALEND` verdict + `CMD_REQWATCHL_ROOMPLAYERLIST_NTL` sync).
- Enabled `CMD_GET_GAMERELAY` → `"SC"` (`MODE_CS` / UDP `Lltcp`, `sg_identifier="mom_<rid>"`) for `MULTI` lobbies, 22-slot rooms, `is_select_gk`/`vs_com` (`PL_VS_PL` & `PL_VS_COM`), per-side team chat, spectator-safe `END`/`CMD_LEAVE_GAME` barriers, and `TEAM_FREE_MATCH` verdicts (`tests/test_teamplay.py`, 6/6 tests).
- **Verified Live (`v1.0.0`)**: Full 2-player `PL_VS_PL` 22-slot Team Play match completed through Full Time (`2-0 NORMAL_END` -> `CMD_SET_POSITION_RATING` `CF=800`/`500` -> `CMD_WATCH_GAMEADDPOINT` `WINNER_HOME` -> `CMD_GET_POSITION_RATING` -> `CMD_LEAVE_GAME` -> `CMD_GET_ROOM_BESTPLAYER` -> clean rematch reconnect & owner handover, zero `Unhandled command` warnings) plus 2P+COM `PL_VS_COM` (`9-0`) & mid-match abandon recovery.

### 4. Online Co-op Match Entry, GameRelay `MODE_CS`, Clans & myClub CO-OP (`[FIXED-29]`, Tagged `v0.9.0`) — DONE (Verified Live)
- Solved all `MODE_CS` / GameRelay `Lltcp` (`pes18_server/gamerelay_server.py`) blockers via `PES2018.exe` binary RE:
  - Lltcp TX-unlock ACK on `ch=6..15` (`0x141CB20F4` / `0x141CCDF57`), fixing the 38-second `"Checking Connection Status."` hang (now passes in `0.6s`).
  - `ch=9` lockstep 1-byte header wrapping + sender self-echo (`0x141C73AF0` / `0x141C736B0`) and `ch=11`/`ch=13` non-broadcast sink isolation, fixing the stadium `GAMELOAD` hang into synced live kickoff (`1ST`).
  - Multi-member `CMD_SET_GAMERELAY_CHECK_RES` synchronization barrier and randomized top DP4 `TEAM_A` club selection on `0x3FFFF` sentinel in `CMD_START_COOP_VSCOM_OPPONENT`.
- Implemented binary-verified Clan Settings (`clan_basic_settings` wrapper + rename/comment/`enable_request`), Clan Search & Pagination (`search_options` + `all_list_num`), Clan Info stats (`clan_stats_online`/`clan_stats_myclub`), Request/Pending wire enums (`type="JOIN"`/`"INVITE"` at `0x1402B4FC0`, `status="PENDING"`/`"REQUEST"`/`"ACCEPT"`/`"REJECT"` at `0x1402B5030` + `0x142DB66F8` UI matrix) with `CMD_CONFIRM_CLAN_REQUEST` cleanup, Follow/Lock & Co-op Reject lists (`coop_social_store.py`, `handlers/coop_clans.py`, `handlers/coop_social.py`), plus Full-Time verdicts (`CMD_WATCH_GAMEADDPOINT`), persistent Clan stats (`ONLINE`/`MYCLUB`) & HTTP `CLAN_RANKING`/`CLAN_RANKING_BYID`, and idempotent CO-OP Level XP (`coop_stats_store.py`, `status="FINISHED"`).
- **Verified Live (`v0.9.0`)**: **Casual Match (2P+COM vs COM)**, **Clan Match (2P+COM vs COM)**, and **myClub CO-OP (2P+COM vs COM with 18-man squad election & 94-field `PlayerParam` CSV)** all verified live into synced kickoff (`phase='1ST'`) on 2 windows alongside Clan CRUD, search, request/accept, and HTTP Clan Rankings.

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
