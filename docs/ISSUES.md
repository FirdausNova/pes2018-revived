# PES 2018 Revived — Issue Tracker

Active and resolved issues tracked during reverse engineering and live testing.

---

## Open Issues

### [OPEN-01] Live verification of 40 OVR / skinny player fix (`CMD_GET_PLAYER_PARAMETERLIST`)
- **Status**: Fix implemented in `pes18_server/handlers.py` (`param_playerlist: [""] * pcount`), pending live in-game verification.
- **Root Cause**: Disassembly at `0x140edeaa0` showed that an empty `param_playerlist` skips the loop while still overwriting the squad with a zeroed struct (40 OVR, `GK`, stick-figure body). Returning `""` per player triggers the local DB fallback (`0x140edeb20..0x140edeb7b`).
- **Verification**: Enter Online Match Menu (e.g., Arsenal vs Liverpool) and confirm real ratings (87/85/83) and normal body models are restored.

### [OPEN-02] Full match test through Full Time (`END`) & Rematch
- **Status**: Open (blocked on secondary test machine GPU performance under Wine during stadium `GAMELOAD` -> 60s timeout `DISCONN_P2P GNCX331_0x20000000`).
- **Impact**: Normal full-time end flow (`CMD_SEND_STATS_DATA`, `CMD_SEND_GAME_RESULT`, `CMD_REQ_GAMEADDPOINT`, `CMD_LEAVE_GAME` -> `CMD_WATCH_ROOMSTATE WAITING`) has not yet been verified live through the final whistle.
- **Workaround**: Lower resolution/Render Quality in `Settings.exe` on the secondary machine, or test between two PCs capable of rendering the stadium.

### [OPEN-03] `CMD_GET_SERVER_ENV` currently returns `{"str": ""}`
- **Status**: Open (Medium Priority).
- **Details**: PES 2018's default loading timeout (~60s) disconnects slower clients with `GNCX331` during `GAMELOAD`. Verify `CMD_GET_SERVER_ENV` timeout fields in `PES2018.exe` to allow longer `load_timeout` values.

### [OPEN-04] Room Text Chat not echoed (`CMD_SEND_TEXTCHAT`)
- **Status**: Open (Low Priority).
- **Details**: Currently mapped to `_cmd_noop_ok`, so chat messages do not appear in the room (the client relies on the server echoing `CMD_WATCH_TEXTCHAT`).

### [OPEN-05] `CMD_GET_GAME_TEAM_LIST` returns empty `NOERR`
- **Status**: Open (Low Priority for Friendly Match Lobby; Required for Quick Match / Online Divisions).
- **Details**: Friendly Match Lobby works without it, but Quick Match requires the server to provide selectable club entries (`team_id`, `team_class`, `division_point`).

### [OPEN-06] `CMD_GET_STORE_PRODUCT_LIST` & `CMD_GET_STORE_TRANSACTION_STATE` log unhandled warnings
- **Status**: Open (Cosmetic / Non-blocking).
- **Details**: Sent when entering online menus; currently answered with bare `NOERR` and a `[WARNING]` log line.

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
- **Fix**: Cast `match_id` to `str(...)`. **Verified via Unit Tests.**

### [FIXED-08] Sandboxie-Plus `0xc0000142` & VirtualBox lacking DX11 GPU passthrough
- **Resolution**: Switched to a real 2-machine LAN setup (Windows PC + Arch Linux Wine). **Verified Live.**
