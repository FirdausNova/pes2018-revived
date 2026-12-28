# PES 2018 Revived — Issue Tracker

Active and resolved issues tracked during reverse engineering and live testing.

---

## Open Issues

*None currently open.* (All tracked protocol/gameplay blockers `OPEN-01` through `OPEN-07` are resolved and all 8/8 online modes are live in `v1.0.0`; see [docs/MILESTONES.md](MILESTONES.md) for the complete release history.)

---

## Resolved Issues

### [FIXED-01] `No. of Rooms: 0` in Match Room List despite active rooms
- **Cause**: `gameenv` string fields (`cpuLevel`, `injury`, `exGame`, `pkOnOff`, `limitTime`) were sent as `int`, `game_rating_limit` was `0` instead of `"NONE"`, booleans used `"ON"`/`"OFF"` instead of `"YES"`/`"NO"`, and `gamer.pid` was missing.
- **Fix**: Aligned with `sub_1419AC6E0` and real `CMD_SET_GAMEENV` captures. **Verified Live.**

### [FIXED-02] Immediate room exit + `CODE:VZLN128` on `Set up Match Room`
- **Cause**: `CMD_REQWATCHL_ROOMPLAYERLIST_NTL` lacked `pid` and used wrong types for `ntl_nat_type`/`is_owner`; server also did not push `CMD_REQWATCHL_ROOMLIST (rqid=0, ADD)` after `CMD_CREATEJOIN_ROOM`.
- **Fix**: Added `rqid=0` WatchList pushes on `CMD_CREATEJOIN_ROOM` (`ADD`) & `CMD_SET_GAMEENV` (`UPDATE`) and fixed player list schema. **Verified Live.**

### [FIXED-03] `You were unable to join the Session. CODE:UQOW169` on 2-client room join
- **Cause**: `CMD_SEND_SYSTEM_NOTICE` was not forwarded as `CMD_WATCH_SYSTEM_NOTICE (rqid=0)` to target `pid_list`, causing P2P NTL handshake timeout.
- **Fix**: Implemented `CMD_SEND_SYSTEM_NOTICE` -> `CMD_WATCH_SYSTEM_NOTICE` & `CMD_SEND_NOTICE` -> `CMD_WATCH_NOTICE` forwarding. **Verified Live.**

### [FIXED-04] Host PC and LAN client accounts swapped on reconnect
- **Cause**: Dynamic login slot assignment allowed whichever client reconnected first to claim `slot=1`.
- **Fix**: Permanently pinned local host IPs (`127.0.0.1`, server LAN IP) to `slot=1` and non-local LAN clients to `slot >= 2`. **Verified Live.**

### [FIXED-05] `Select lobby` displayed `Block 01: 1/100` before entering Block 01
- **Cause**: `_cmd_get_blocklist` returned `lobby_player_count(lobby_id)` instead of counting sessions actually joined to each `block_id`.
- **Fix**: Count `player_num` per `block_id` from `self._active_sessions`. **Verified via Unit Tests.**

### [FIXED-06] Stuck on Match Room screen after pressing `Start Match`
- **Cause**: `_cmd_set_gamemember` required all members in `rm.entries`, whereas the host can trigger `CMD_SET_GAMEMEMBER` with only 1 entry recorded.
- **Fix**: Allow `SETENV` transition when `len(rm.members) >= 2` and `len(rm.entries) >= 1` on `CMD_SET_GAMEMEMBER`. **Verified Live (reached `GAMELOAD`).**

### [FIXED-07] Corrupted `match_id` (`b'match_id\xce'`) in `CMD_SEND_STATS_DATA`
- **Cause**: `CMD_GET_MATCHID` returned an integer instead of a string.
- **Fix**: Cast `match_id` to `str(...)`. **Verified Live (`match_id='100100'`).**

### [FIXED-08] Sandboxie-Plus `0xc0000142` & VirtualBox lacking DX11 GPU passthrough
- **Resolution**: Tested with real multi-client setups (LAN & dual-window PC). **Verified Live.**

### [FIXED-09] All online players turned into 40 OVR `GK` stick figures (`CMD_GET_PLAYER_PARAMETERLIST`)
- **Cause**: Disassembly of `CommandObjectCmdGetPlayerParameterList::OnResponse` (`0x140edeaa0`) showed that an empty/omitted `param_playerlist` skips the per-player loop while still overwriting the squad with a zeroed struct (40 OVR, `GK`, zeroed physique sliders).
- **Fix**: Return `{"param_playerlist": [""] * len(player_list)}` so each player hits the `size == 0` fallback (`0x140edeb20..0x140edeb7b`), copying all `0x5e` (94) real stats and body models from the local database. **Verified Live (normal players in live 2-player online gameplay).**

### [FIXED-10] Full match completion through Full Time (`END`), Verdict Push & Rematch Return (was `OPEN-01`)
- **Resolution**: Implemented deduplicated `CMD_ADD_SCORE`, `CMD_ADD_FOUL`, `CMD_REQ_GAMEADDPOINT`, and `PES2018.exe`-verified (`sub_141A6B050`) `CMD_WATCH_GAMEADDPOINT` verdict push when all room members reach `CMD_CHANGE_GAMEPHASE phase='END'`. **Verified Live (completed 5-0 `NORMAL_END` match on both clients with clean `CMD_LEAVE_GAME` return to room `WAITING`, zero `DISCONN_P2P` / `OLXH186`).**

### [FIXED-11] Confusing 2-row identical Server/Lobby lists & silent abrupt room disconnect
- **Cause**: Both `Select server` and `Select lobby` had 2 similarly named entries (`PES 18 Revived - ...`), making the native 2-tier navigation look like a bounce-back; `cleanup_session` also skipped room-leave broadcasts on abrupt TCP disconnect.
- **Fix**: Simplified to 1 server (`PES 18 Revived Server`) and 1 lobby (`Friendly Match Rooms`), set `has_info="NO"` on `CMD_GET_LOBBYINFO`, kept `list_type="ADD"` on `CMD_REQWATCHL_ROOMLIST` (verified in `sub_140F67CE0`: `PES2018.exe` only supports `ADD`/`UPDATE`/`DEL`, not PES 2021's `RELOAD`), and wired `_leave_room_and_broadcast()` (`DEL` + `AppointOwner`) into `cleanup_session()`. **Verified Live (lobby flow) & Unit Tests (disconnect handover + pre-existing room discovery).**

### [FIXED-12] Unhandled warnings for store, playtime, and relay quality-check commands
- **Resolution**: Verified exact `PES2018.exe` response decoders for `CMD_GET_STORE_PRODUCT_LIST` (`sub_141B04040`), `CMD_GET_STORE_TRANSACTION_STATE` (`sub_141B05950`), `CMD_GET_GAMERELAY_QUALITYCHECKLIST` (`sub_141A1D260`), and `CMD_SET_GAMEPLAYER_PLAYTIME` (`0x142597cc8`), and registered dedicated handlers in `CommandDispatcher`. **Verified via Unit Tests.**

### [FIXED-13] Room & Block Text Chat not echoed (was `OPEN-04`)
- **Resolution**: Verified `CMD_SEND_TEXTCHAT` encoder (`sub_141953600`), `CMD_WATCH_TEXTCHAT` push decoder (`sub_141999A00`), and `list_flg` enum (`NOTHING` / `CHAT_SEND` / `CHAT_BAN` at `sub_1402B4D70`) in `PES2018.exe`, and implemented `_cmd_send_textchat` in `room.py` relaying `CMD_WATCH_TEXTCHAT (rqid=0)` to room/team/block members (including sender echo). **Verified via Unit Tests.**

### [FIXED-14] Infinite loading when new Room Owner leaves after creator exits (`AppointOwner`)
- **Cause**: Disassembly of `OnlineModeTaskLobbyRoomMain` (`sub_140E1D240`) and the `CMD_REQWATCHL_ROOMPLAYERLIST_NTL` model updater (`sub_140EAFE80` + `sub_1419BED00`) showed that `PES2018.exe` evaluates `is_entered = (game_entry_no >= 0)` (signed), so `-1` means not entered and `0+` means entered.
- **Fix**: Changed un-entered `game_entry_no` default to `-1`, implemented `_cmd_set_room_option` (`sub_141948C90`) with `CMD_REQWATCHL_ROOMLIST (UPDATE)` broadcast, pushed `UPDATE` before `AppointOwner`, and reset entry state on `CMD_LEAVE_GAME`. **Verified via Unit Tests.**

### [FIXED-15] `Owner: Player0` & `CODE:VZLN128` when launching two clients simultaneously on the same PC
- **Cause**: PES 2018 disconnects its short-lived `ACCOUNT` TCP socket ~1.2s before opening its persistent `MENU` TCP socket. Window 2's `ACCOUNT` socket stole `slot=1` during Window 1's gap, leaving `session.current_pid = None` (`owner_pid = 0` / `Player0`).
- **Fix**: Added a 5-second FIFO `ACCOUNT -> MENU` handoff lease queue in `GateHandlersMixin._cmd_login` plus defensive fallback resolution. **Verified Live.**

### [FIXED-16] `CMD_GET_GAME_TEAM_LIST` empty response preventing Quick Match / Online Divisions team class selection (was `OPEN-05`)
- **Resolution**: Extracted all 478 official PES 2018 Data Pack 4.00 clubs & national teams into `pes18_server/team_data.py` with `team_class` (`TEAM_A`–`TEAM_E`) and `division_point` values and wired `CMD_GET_GAME_TEAM_LIST` filtering. **Verified Live in Quick Match & Online Divisions.**

### [FIXED-17] Crash opening Online Competition details (`CMD_GET_COMPLG_INFO`) & `"Competition not found."`
- **Cause**: `CMD_GET_COMPLG_LIST` was filtering by `compe_kind` (client sends `"KONAMI_CHAMPIONSHIP"` as a placeholder) instead of `compe_mode`; `CMD_GET_COMPLG_INFO` sent `gametime` as a scalar string instead of a 3-element array (`[pre, playoff, final]`) and wrong `guest_count` type (`sub_1419F6E10`).
- **Fix**: Filtered `CMD_GET_COMPLG_LIST` by `compe_mode` and aligned `gametime` (3-element list) and `guest_count` (`int`) with `sub_1419F6E10`. **Verified Live.**

### [FIXED-18] Scrambled / inverted player positions when joining Online Competition (`CMD_GET_GAMEPLAN`)
- **Cause**: `CMD_SET_GAMEPLAN` / `CMD_GET_GAMEPLAN` (`sub_141A55060` / `sub_141A1EA60`) were mapped to `_cmd_noop_ok`, causing `PES2018.exe` to read an empty/corrupted game plan buffer and scramble players (e.g. CB at CF, CF at CB).
- **Fix**: Added SQLite `game_plans` table (`(pid, plan_id, plan_data)` 4224-byte raw blob) and dedicated `_cmd_set_gameplan` / `_cmd_get_gameplan` handlers in `handlers/player.py`. **Verified Live.**

### [FIXED-19] Online Competition `Time Left` frozen at `99:59`
- **Cause**: IDA (`sub_140C36A50` @ `0x140C36A8F`) proved `PES2018.exe` clamps `Time Left` to a frozen `99:59` whenever `remaining_seconds >= 6000` (100 minutes), and our rolling `compe_end_time` was `now + 10800`.
- **Fix**: Replaced floating window with fixed rolling `5–99` minute cycles (default 60 minutes) in `competition_store.py`. **Verified Live (`58:21` -> `58:07` ticking down).**

### [FIXED-20] Custom PNG competition banner/logo stuck on spinning loading icon (`loadingIcon_on`)
- **Cause**: IDA proved `OnlineCompeTex` (`sub_140C27D80` -> `sub_141C23FB0`) registers the decoded PNG under the verbatim `fname` string (`"...png"`), while AFP's bitmap resolver (`sub_140DAFE60` -> `sub_140052380` -> `sub_1400C83E0`) calls `strrchr(name, '.')` and strips everything from `.` onwards before lookup, failing with `-4` and never calling `loadingIcon_off` / `tex_on`.
- **Fix**: Generated extensionless asset names (`compe_<id>_<kind>_<ts_ms>`) without `.`, `/`, or `\` and added automatic startup migration for legacy `.png` rows in `competition_store.py`. **Verified Live (both custom banner & logo displayed in-game).**

### [FIXED-21] `Rating: 0 or lower` in Competition Details & baked-in UCL emblem overlapping custom logo
- **Cause**: `sub_140C45860` displays `"OFF"` only when `entry_limit_rating_min == 0` and `entry_limit_rating_max >= 9999` (`0x270F`); `sub_140DE44C0` + `sub_140C36EA0` load the UCL menu scene (`sub_140D11860`) with a static `UEFA CHAMPIONS LEAGUE` logo baked behind the custom logo slot whenever `compe_license == UEFA_CHAMPIONS_LEAGUE` or `compe_kind == UEFA_Champions_League`.
- **Fix**: Set `entry_limit_rating_max = 9999`, automatically served `NO_LICENSE` + non-UCL `compe_kind` when a custom logo is uploaded, and updated `/admin` banner size guide to the measured `1000×100 px` (`10:1`) ratio. **Verified Live.**

### [FIXED-22] `CMD_GET_SERVER_ENV` returned `{"str": ""}` instead of client timeout/env table (was `OPEN-03`)
- **Cause**: `CMD_GET_SERVER_ENV` was returning a placeholder `{"str": ""}`, leaving `PES2018.exe` with hardcoded fallback timeouts (`180s` load / `120s` out-of-play / `240s` init) and uninitialized `matchrejectpid_max=0` / `proto_opt="NotImplement"`.
- **Fix**: Reverse-engineered all 23 fields in `sub_141B0F0E0` (`CmdGetServerEnvResult`) + `sub_140FAD630` (`OnResponse`) + `sub_141C6CDE0` (`GameModeMatchListenerMatch.cpp:1387`, seconds × FPS) + `sub_141DB1B60` (`MatchOnline.cpp:984`, seconds × 1000 ms). Added `ServerEnvConfig` in `pes18_server/config.py` with `"server_env"` overrides in `config.json` (defaulting `load_timeout=300s`, `init_not_end=300s`, `long_outofplay=180s`, `cmd_lack=180s`). **Verified Live (online menu & Friendly Match in-game).**

### [FIXED-23] `Apply Live Update` spun indefinitely after downloading custom LiveUpdate CPK
- **Cause**: IDA Pro inspection of `LiveDataSetFlow.cpp` (`sub_141D21BB0` lines 391–431) and `sub_141D1E130` proved the 14 LiveUpdate root `.bin` files load into fixed-size delta arrays (`v123`: e.g., `Player.bin` max `9,600` records × `192 B`, `PlayerAppearance.bin` max `9,600` records × `72 B`). Packing full `16,441`-player `pesdb` tables into those delta slots overflowed `v123`.
- **Fix**: Added strict `v123` record-cap validation (`validate_delta_payload`) and `--delta-dir` support in `tools/build_liveupdate_cpk.py`, keeping large base/license assets in `download/` + `DpFileList.bin` and only small delta payloads in `LIVE00000000.cpk`. **Verified Live.**

### [FIXED-24] `"Downloading Live Update"` repeated on every login and menu transition
- **Cause**: Official `dt80_400E_x64.cpk` verification proved CRIWARE's `Sorted=1` TOC binary search (`criFsBinder_Find` `sub_140001BC0`) sorts entries by **uppercase full path** (`full_path.upper()`). Sorting by `(dir_name, file_name)` placed `common/etc/version/version_wu.bin` at index `[14]` instead of `[3]` (between `CoachDeleteList.bin` and `Player.bin`), so binary search missed `version_wu.bin`, left local LiveUpdate version at `0`, and re-downloaded on every `/flow` check.
- **Fix**: Updated `pes18_server/cpk.py` (`write_cpk`) to sort TOC entries by `full_path.upper()` and added regression tests in `tests/test_dlc.py`. **Verified Live (`v102` downloaded once on boot, 0 re-downloads across subsequent `/flow` checks and lobby entry).**

### [FIXED-25] Public Web User Portal, Chunked `/dlc/` Streaming & Cross-Platform AES-256-CBC (was `OPEN-07`)
- **Resolution**:
  - Added public player-facing Web User Portal (`pes18_server/portal_ui.py` + `pes18_server/http_portal.py`) at `GET /` and `GET /downloads` displaying server status, online count, copyable `hosts` snippet, active LiveUpdate (`LIVE00000000`) metadata, and optional Full-License Patch downloads read from the host's gitignored `dlc/patch_manifest.json` with one-command `tools/install_patch.py --from-server` sync instructions.
  - Added async 1 MB chunked disk streaming (`_try_stream_dlc`) for `GET/HEAD /dlc/<file>` so multi-GB CPK packs never load into RAM.
  - Split AES-256-CBC into `pes18_server/aes_win32.py` (Windows CNG fast path) and `pes18_server/aes_pure.py` (pure-Python FIPS-197 + optional `cryptography` acceleration) so the server and full test suite run natively on Windows, Linux, macOS, and CI. **Verified Live (`/` & `/downloads` portal, chunked `/dlc/` streaming, `PES2018.exe` login) & Unit Tests (`tests/test_portal.py`, `tests/test_crypto_codec.py`).**

### [FIXED-26] Online Information News items could not be opened & Privacy Policy / EULA failed to load
- **Cause**:
  1. Disassembly of `CmdGetGlobalinfotitlelist::OnResponse` (`0x140EAAAB0`), `sub_1418C7CF0` (`0x142FE3198`, init `0x1402B49B4`), `CmdGetInfobody::OnRequest` (`0x140EB3734`), and `OnlineInformationNotice` (`0x140B1DA4D`) proved `PES2018.exe` only accepts 4 `announce_type` enum strings (`NO_BANNER_INFO`, `BANNER_INFO`, `COMPE_INFO`, `PERSONAL_INFO`) and integer `param_1`/`param_2` (`0x1419C6B78`). Sending `"NORMAL"` left `announce_type = 6` (invalid), blocking item open.
  2. Disassembly of `ProcessOnlineInformationGetEura` (`0x1411315E0` -> `0x140E51B70`) proved the Privacy Policy / User Agreement screen queries `UrlType[9] = EULA_PES` from `CMD_GET_URLLIST` and fetches plain UTF-8 text via HTTP GET (`sub_140DBA350`). `EULA_PES` was missing from `CMD_GET_URLLIST`, so the client aborted without making an HTTP request.
- **Fix**: Switched `_cmd_get_globalinfotitlelist` & `_cmd_get_infobody` to `"NO_BANNER_INFO"` + integer `param_1=0`/`param_2=0`, added `EULA_PES`/`EULA_MYCLUB`/`EULA_STORE`/`EULA_PES_LEAGUE`/`EULA_KONAMIID`/`TOPINFO`/`DMM_TOP`/`DMM_BODY`/`ONLINE_AD` to `_cmd_get_urllist`, added `GET /pes18/eula` in `pes18_server/http_portal.py`, and backed both with SQLite CRUD (`pes18_server/info_store.py`) + a Custom Online Information & Privacy Policy Editor in `/admin` (`pes18_server/admin_info_ui.py`). **Verified Live in `PES2018.exe` & Unit Tests (`tests/test_portal.py`).**

### [FIXED-27] myClub Phase 1 Inbox `"maximum"` error, `Remaining Contract Duration: 0` & `Team Spirit: 1`
- **Cause**:
  1. Disassembly of `CommandObjectCmdRecvMyclubPresent::OnResponse` (`0x140E91955`, enum table `sub_141961D40` / `0x1402C2260`) proved `receive_result_list[].result` expects one of 4 enum strings (`SUCCESS_ADDED`, `SUCCESS_EXTEND`, `FAIL_DUPLICATE`, `FAIL_FULL`), not `RESULT_OK` (`"0x00000000"`).
  2. Disassembly of `0x140DFF64A` (`cmp dword ptr [rax + 0x28], 0x5a`) proved player `contract_term` is stored in **minutes (`90` = 1 match)**, while coach `contract_term` (`0x140C97607`) is stored directly in matches (`uint8`). Sending `10` yielded `10 // 90 = 0` matches (expired contract + red `!`).
  3. Disassembly of `sub_1412DFB10` (`0x1412DFB60..0x1412DFB86`) proved coach `adaptability_rate` is divided by **`100000.0`** (`0x186A0` = 100%). Sending `99` scaled Team Spirit by `0.00099`, clamping it to `1`.
- **Fix**: Returned `"SUCCESS_ADDED"` in `CMD_RECV_MYCLUB_PRESENT`, changed player default `contract_term` to `900` (`10 × 90` minutes) with an automatic `myclub_schema_version` `v1 -> v2` SQLite migration, updated coach `adaptability_rate` to `100000` (and starter player `concept` affinity to `80`), and added 4 auxiliary read-only handlers (`CMD_GET_URGENT_ANNOUNCEMENT`, `CMD_GET_MYCLUB_AUCTION_REPORT_LIST`, `CMD_GET_MYCLUB_PLAYER_NUMBER_FIXATION`, `CMD_GET_MYCLUB_CLOUD_SQUADID`). **Verified Live in `PES2018.exe` & Unit Tests (`tests/test_myclub.py`).**

### [FIXED-28] myClub Phase 2 Release disabled on starter squad & `Convert to EXP Trainer` TCP disconnect (`play_style`)
- **Cause**:
  1. `PES2018.exe` client-side enforces a minimum of 18 owned players and non-squad membership before enabling Release / Convert to EXP Trainer; seeding only 18 starter players (all assigned to `Squad 1`) disabled both actions.
  2. Deep IDA Pro Hex-Rays audit of `CMD_CREATE_MYCLUB_STAFF` (`sub_1418E6A90` / `sub_1418E7900` / `OnResponse` `sub_140E6DB30`), `CMD_GET_MYCLUB_STAFF_LIST` (`sub_1418EF970`), and `sub_140DF1300` (`sub_140DE9B40`) proved `base_player_info.play_style` is a **string enum** (e.g. `"PLAY_STYLE_NONE"`), not an integer. Calling `int(info.get("play_style"))` raised `ValueError` and dropped the TCP session.
- **Fix**: Expanded deterministic starter roster to 22 players (18 in `Squad 1` + 4 Reserves), stored & serialized `myclub_staff.play_style` as `TEXT` (`'PLAY_STYLE_NONE'`), computed per-level `exp_current_level` in `pack_level_info`, and added `CMD_GET_MYCLUB_MAIN_SQUAD` (`sub_1419D5450`) to eliminate the squad-switch unhandled warning. **Verified Live in `PES2018.exe` (contract renewal, Lock/Unlock, Release, Convert to Trainer, Apply Trainer + level-up, Create/Switch Squad) & Unit Tests (`tests/test_myclub_phase2.py`).**

### [FIXED-29] Online Co-op `MODE_CS` / GameRelay `Lltcp` match entry & Clan/Follow protocol bugs (was `OPEN-06`)
- **Cause**:
  1. `Lltcp` data channels (`ch=6..15`) stayed TX-locked until the server sent an empty ACK-only chunk (`0x141CB20F4` / `0x141CCDF57`), causing a 38-second hang on `"Checking Connection Status."`.
  2. `ch=9` game lockstep required 1-byte header framing + sender self-echo (`0x141C73AF0` / `0x141C736B0`), while `ch=11` & `ch=13` are server-sink telemetry channels whose rebroadcast stalled `GAMELOAD`.
  3. Clan Settings/Search/Info/Requests missed the `clan_basic_settings` wrapper, `search_options` pagination, `clan_stats_online`/`myclub`, `Follow`/`Reject` handlers, and sent `type="ENTRY"` instead of `"JOIN"` (`0x140E4B3F0` / `0x142DB66F8`), blocking the Accept dialog.
- **Fix**: Added `MODE_CS` data-channel TX-unlock ACKs, `ch=9` lockstep framing + `ch=11/13` sink isolation in `pes18_server/gamerelay_server.py`, randomized top DP4 `TEAM_A` Casual clubs in `coop_matching.py`, and implemented full binary-verified Clan & Follow/Reject persistence (`coop_social_store.py`, `handlers/coop_clans.py`, `handlers/coop_social.py`) with `ACCEPT`/`REJECT` pending notifications cleared via `CMD_CONFIRM_CLAN_REQUEST`. **Verified Live (2-player Casual Match & 2-player Clan Match in-game synced `1ST` + Clan settings, search, join request & accept) & Unit Tests (`111/111` on Py3.15 & Py3.12).**

### [FIXED-30] Team Play Lobby (11v11 / `MULTI`) GameRelay `"SC"` requirement, `CMD_GET_ENTRY_GAME` schema mismatch & mid-match abandon sync
- **Cause**:
  1. `OnlineModeTaskMOMLobbyRoomMain::sub_140E584E0` requires an active `MODE_CS` (`"SC"`) UDP GameRelay session before accepting `CMD_WATCH_ROOMSTATE → SETENV` (otherwise aborts with error `34537641`), while `CMD_GET_GAMERELAY` returned `"P2P"` for all lobby rooms.
  2. `CMD_GET_ENTRY_GAME` was aliased to `_cmd_entry_game` (`{entryflag, gameNum}`), whereas `sub_141960E90` / `sub_140E90ED0` expects `{entry_count, entrygame[<=22]}` of `packb({pid, entryNum, gameNum})`.
  3. Mid-match `CMD_SEND_ABNORMALEND` (`NO_OPERATION` / `EXIT`) left dropped Team Play players without a `CMD_WATCH_GAMEADDPOINT` verdict, stalled remaining players' `END` barrier, and omitted `CMD_REQWATCHL_ROOMPLAYERLIST_NTL` (`UPDATE`) on abandon.
- **Fix**: Returned `"SC"` (`sg_identifier="mom_<rid>"`) from `CMD_GET_GAMERELAY` for `MULTI` lobbies, built dedicated `teamplay_store.py` & `handlers/teamplay.py` (all 6 Team Play commands + `_handle_teamplay_abnormalend` verdict/cleanup/`ROOMPLAYERLIST_NTL` broadcast), and documented `PES2018.exe`'s hardcoded 30,000 ms client-side post-match GameRelay reconnect cooldown (`sub_140E584E0` → `sub_140E57E70`). **Verified Live (`2-0 NORMAL_END` Full Time + `CMD_SET_POSITION_RATING` `CF=800`/`500` + `CMD_GET_ROOM_BESTPLAYER` + `9-0` VS COM & abandon recovery) & Unit Tests (`tests/test_teamplay.py`, `119/119` on Py3.15 & Py3.12).**

### [FIXED-31] Global in-game GP achievement popups (`"Kick off PES 2018! Acquire ... GP"`) repeated on every login & match
- **Cause**: Disassembly of `CMD_SET_GP_ACHIEVEMENT` (`sub_1418D0FF0` / `sub_1418D1570`), `GPAchievementManager` (`0x140DD0DA0..0x140DD1BA0`), and `OnlineGPAchievementDisplay` (`sub_140DA6D50`) proved the client sends completed bits under key **`new_achievement_bit_array`** (`list[uint32]`, 16 words = 512 bits) without any GP delta, expecting the server to OR newly set bits into storage and credit GP from Konami's 502-entry reward table (`0x1425C8F00`, `sub_141B1AB30`). `_cmd_set_gp_achievement` only looked for `achievement_bit_array` / `all_achievement_bit_array`, so `players.achievement_bits` stayed `[0]*16` forever and every `CMD_GET_GP_ACHIEVEMENT` re-triggered all local/startup achievements.
- **Fix**: Added `pes18_server/gp_achievements.py` with the exact 502-entry Konami GP reward table (`0x1425C8F00`) and unsigned 32-bit bitmask diffing, added atomic idempotent `apply_gp_achievement_bits` in `pes18_server/account_store.py` (syncing both `players.gp` and `myclub_profiles.gp` + `myclub_economy_ledger` inside one transaction), and updated `_cmd_get_gp_achievement` / `_cmd_set_gp_achievement` in `pes18_server/handlers/player.py`. **Verified Live in `PES2018.exe` (6 bits unlocked + synced to `myclub_profiles.gp`, subsequent retries returned `new_bits=[] +0 GP` with 0 duplicate popups) & Unit Tests (`tests/test_gp_achievements.py`, `124/124` on Py3.15 & Py3.12).**

### [OPEN-PUBLIC-GATE] Launcher account linking (`POST /api/web/v1/auth/link/*`) requires an in-game 6-digit confirmation code before public internet hosting
- **Risk**: Current IP-matched linking (`launcher_links`) enforces a single live TCP game account per IP (`MULTIPLE_ACTIVE_ACCOUNTS` when >1 account shares an IP) and name confirmation in the launcher. While safe for single-PC (`localhost_only`) and trusted LAN (`active_session_ip`) play, it is **not safe on untrusted public networks with shared IPs** (CGNAT, cybercafes, shared Wi-Fi): if only one victim is logged into the game behind a shared IP, another user on the same public IP can call `link/preview` + `link/confirm` and bind their launcher ID to the victim's account.
- **Required Before Public Launch**: Deliver a short-lived **6-digit confirmation code inside the active game session** (e.g., via in-game `PERSONAL_INFO` / room notification visible only on the game screen, never returned over HTTP) and require the launcher to submit that code in `POST /api/web/v1/auth/link/confirm` (or enforce cryptographic `steam_ticket` authentication). Until implemented, keep `web_auth_code_policy` restricted to `localhost_only` or trusted LANs.
