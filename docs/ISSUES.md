# PES 2018 Revived — Issue Tracker

Active and resolved issues tracked during reverse engineering and live testing.

---

## Open Issues

### [OPEN-03] `CMD_GET_SERVER_ENV` currently returns `{"str": ""}`
- **Status**: Open (Medium Priority).
- **Details**: PES 2018's default loading timeout (~60s) disconnects slower clients with `GNCX331` during `GAMELOAD`. Verify `CMD_GET_SERVER_ENV` timeout fields in `PES2018.exe` to allow longer `load_timeout` values.

### [OPEN-06] Online Co-op (`MODE_CS` / GameRelay) — post-`NOERR` match entry & multi-client testing
- **Status**: Open / Deferred (Needs Multi-Tester Verification).
- **Verified Working Live**:
  - Full Co-op menu, profile, clan CRUD, room list/create/join, Casual Match group matching (`CMD_START_COOP_GROUP_MATCHING` + `CMD_WATCH_COOP_GROUP_MATCHING`), vs-COM opponent assignment (`CMD_START_COOP_VSCOM_OPPONENT`), and `CMD_GET_GAMERELAY` → `"SC"` (`MODE_CS`).
  - Full UDP `Lltcp` (`pes18_server/gamerelay_server.py`) stack verified live with 2 `PES2018.exe` clients: 256-byte `MODE_CS` outer & session key handshake (`sub_140F4B3E0` / `sub_141CE0270`), `ch=0` `SYN/SYN|ACK/ACK/PING/PONG`, `ch=1` sub-channel `SYN|ACK` (`sub_141CD4F30`) with merged per-channel Middle Packet chunks (`sub_141CD4AB5`), `ch=5` CS member roster broadcast & client ACK (`sub_141C796B0` / `sub_141C85CE0`), opening `ch=14` & `ch=15`, and `CMD_SET_GAMERELAY_CHECK_RES error_code=NOERR`.
- **Remaining Work**:
  - Investigate why clients remain on `"Checking Connection Status."` after opening `ch=14` & `ch=15` (check whether `PES2018.exe` expects an initial `Msp` / RTT / peer-ready probe on `ch=14`/`ch=15` or server-side `CMD_WATCH_GAMERELAY_CHECK_RES` trigger for 2vCOM / 3vCOM / 3v3).
  - End-to-end gameplay testing across 2–6 clients (paused for now due to lack of multi-client testers).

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

### [FIXED-12] Unhandled warnings for store, playtime, and relay quality-check commands (was `OPEN-06`)
- **Resolution**: Verified exact `PES2018.exe` response decoders for `CMD_GET_STORE_PRODUCT_LIST` (`sub_141B04040`), `CMD_GET_STORE_TRANSACTION_STATE` (`sub_141B05950`), `CMD_GET_GAMERELAY_QUALITYCHECKLIST` (`sub_141A1D260`), and `CMD_SET_GAMEPLAYER_PLAYTIME` (`0x142597cc8`), and registered dedicated handlers in `CommandDispatcher`. **Verified via Unit Tests.**

### [FIXED-13] Room & Block Text Chat not echoed (was `OPEN-04`)
- **Resolution**: Verified `CMD_SEND_TEXTCHAT` encoder (`sub_141953600`), `CMD_WATCH_TEXTCHAT` push decoder (`sub_141999A00`), and `list_flg` enum (`NOTHING` / `CHAT_SEND` / `CHAT_BAN` at `sub_1402B4D70`) in `PES2018.exe`, and implemented `_cmd_send_textchat` in `room.py` relaying `CMD_WATCH_TEXTCHAT (rqid=0)` to room/team/block members (including sender echo). **Verified via Unit Tests.**

### [FIXED-14] Infinite loading when new Room Owner leaves after creator exits (`AppointOwner`)
- **Cause**: Disassembly of `OnlineModeTaskLobbyRoomMain` (`sub_140E1D240`) and the `CMD_REQWATCHL_ROOMPLAYERLIST_NTL` model updater (`sub_140EAFE80` + `sub_1419BED00`) showed that `PES2018.exe` evaluates `is_entered = (game_entry_no >= 0)` (signed), so `-1` means not entered and `0+` means entered. `_pack_room_player_entry` sent `game_entry_no = 0` for un-entered players, causing `CMD_ENTRY_GAME(FALSE)`'s immediate `ROOMPLAYERLIST` push to flip `is_entered` right back to `True` and stall `sub_140E1D240` forever in `case 3` (`if (!is_room_owner || is_entered) return;`). Additionally, `_cmd_set_room_option` was a no-op and did not update room options or broadcast `CMD_REQWATCHL_ROOMLIST (UPDATE)`.
- **Fix**: Changed un-entered `game_entry_no` default to `-1`, implemented `_cmd_set_room_option` (`name`, `password`, `is_anyplayers`, `auto_start_num`, `game_rating_limit` per `sub_141948C90`) with `CMD_REQWATCHL_ROOMLIST (UPDATE)` broadcast, pushed `CMD_REQWATCHL_ROOMLIST (UPDATE)` before `AppointOwner` in `_leave_room_and_broadcast`, and reset entry state on `CMD_LEAVE_GAME`. **Verified via Unit Tests (pending live retest).**

### [FIXED-15] `Owner: Player0` & `CODE:VZLN128` when launching two clients simultaneously on the same PC
- **Cause**: PES 2018 disconnects its short-lived `ACCOUNT` TCP socket ~1.2s before opening its persistent `MENU` TCP socket. When two same-PC instances launched together, Window 2's `ACCOUNT` socket stole `slot=1` during Window 1's gap, bumping Window 1's `MENU` socket to `slot=2` where `CMD_SET_CURRENTPLAYER(name="test")` found no match, leaving `session.current_pid = None` (`owner_pid = 0` / `Player0`) and triggering `CODE:VZLN128`.
- **Fix**: Added a 5-second FIFO `ACCOUNT -> MENU` handoff lease queue in `GateHandlersMixin._cmd_login` (cleared on admin logout/switch) plus defensive fallback resolution in `_cmd_set_currentplayer` and `_cmd_createjoin_room`. **Verified Live.**

### [FIXED-16] `CMD_GET_GAME_TEAM_LIST` empty response preventing Quick Match / Online Divisions team class selection (was `OPEN-05`)
- **Resolution**: Extracted all 478 official PES 2018 Data Pack 4.00 clubs & national teams into `pes18_server/team_data.py` with `team_class` (`TEAM_A`–`TEAM_E`) and `division_point` values and wired `CMD_GET_GAME_TEAM_LIST` filtering. **Verified Live in Quick Match & Online Divisions.**
