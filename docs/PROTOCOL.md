# PES 2018 Revived — Protocol & Reverse Engineering Notes

Verified target binary: **`PES2018.exe` (PC x64, Patch 1.05.00, Data Pack 4.00, 221,529,088 bytes, `ImageBase 0x140000000`)**.

---

## 1. Endpoints & Transport

| Component | Verified Value | Provenance (VA / Function) |
|---|---|---|
| Gate Host | `pes18-pc-gate.cs.konami.net` | `.idata` `0x1422de4f8` (ptr `.sbss` `0x142dc7980`), `sub_140F432A0` |
| Gate Port | `10000` (`0x2710`), tag `"GATE"` | `sub_140F43330` (`mov eax, 0x2710`) |
| STUN Host | `pes18-pc-stun.cs.konami.net` (UDP `3478`) | `.idata` `0x1422de548` (ptr `.sbss` `0x142dc79a0`) |
| NTL GateInfo HTTP | `http://ntl.service.konami.net/ntl/api/GateInfo.php` | `.idata` `0x1424e3448` (`sub_140F28140`) |
| Info HTTP | `http://info.service.konami.net/XME998-E1/info/` | `.idata` `0x1422de518` |
| `CMD_AUTH_STEAM` | HTTP `application/x-www-form-urlencoded` | `sub_141B115E0` |
| `CMD_GET_AVATAR_HTTP` | HTTP POST `/avatar` -> JSON (`avatar_data` Base64, `avatar_data_size <= 32768`) | `sub_1418D08F0`, `sub_1415DCDC0` |
| `CMD_GET_DLC_FILELIST` | HTTP POST `/flow` -> JSON (`dlcfile_list_count`, `dlcfile_list`) | `sub_141A1B1C0` |

---

## 2. Framing & Encryption (`NclMio` / `NclEnhancedMio`)

- **Command Serialization**: MessagePack map (`sub_140F2BB40`, `sub_140F2BC70`, `sub_1419EE2F0`). Success code: `result = "NOERR"`.
- **Standard `NclMio`**:
  - 24-byte header (`BE16 msgId`, `BE16 bodyLen <= 1040`, `BE32 seq`, `MD5[16]`), 4-byte XOR key `5B 9F 2E 64` (`0x142DE3B4C`).
  - `NclCryptBlowfish`: Blowfish ECB 8-byte blocks with 32-bit word swap, 56-byte key (`0x142DC78F0`).
- **Enhanced `NclEnhancedMio`** (`msgId` `0x1060` / `0x1070..0x1072`):
  - 56-byte header (`BE16 msgId`, `BE16 bodyLen`, `IV[16]`, followed by AES-256-CBC encrypted region: `BE32 seq`, `SHA256[32]`, `body + PKCS#7`).
- **Payload `NclMioMessage`**: `[BE32 messageLength][BE32 originalSize][u8 isCompressed][MessagePack (optional zlib)]`.

---

## 3. WatchList & Server Push Rules (Verified Live)

- The client receive dispatcher (`sub_140FAFF60` -> `sub_140FC9090` / `sub_140FB0260` -> `sub_140FC9380`) routes incoming packets:
  - **Initial WatchList replies** (`CMD_REQWATCHL_*`): use `rqid = req.rqid` and **`list_type = "ADD"`** (`sub_140F67CE0` only recognizes `"DEL"`, `"ADD"`, `"UPDATE"` — PES 2021's `"RELOAD"` does not exist in PES 2018 and silently drops pre-existing rooms).
  - **All server-initiated pushes** (subsequent `CMD_REQWATCHL_*` updates & `CMD_WATCH_*`): **MUST use `rqid = 0`**.
- **Room Creation Rules**:
  - Immediately after `CMD_CREATEJOIN_ROOM`, the server must push `CMD_REQWATCHL_ROOMLIST (rqid=0, list_type="ADD")` so the owner finds its own `pid` in the room list cache (without this, the client aborts with `CMD_LEAVE_ROOM` + `CODE:VZLN128`).
  - After `CMD_SET_GAMEENV`, store the `game_env` blob (with underscore) and push `CMD_REQWATCHL_ROOMLIST (rqid=0, list_type="UPDATE")`.
  - Do not push an extra `CMD_REQWATCHL_ROOMPLAYERLIST_NTL` update to a member before it sends `CMD_ENTRY_GAME`.

---

## 4. Key Lobby, P2P & Match Schemas

### Room & Player List (`sub_1419AC6E0`, `sub_1419BED00`, `sub_140EAFE80`)
- Boolean strings use `"YES"` / `"NO"` (not `"ON"` / `"OFF"`).
- `vs_com = "PL_VS_PL"`, `game_rating_limit = "NONE"` (string).
- `ntl_nat_type` is an `int` (e.g., `271581235`).
- **`game_entry_no` is a signed int (`-1` = not entered, `0+` = entered)**: `sub_140EAFE80` evaluates `is_entered = (game_entry_no >= 0)` (same signed rule as `CMD_WATCH_ENTRY_GAME` in `sub_140E89300`). Sending `0` when un-entered stalls `OnlineModeTaskLobbyRoomMain` (`sub_140E1D240` `case 3`) on `AppointOwner` and triggers premature `CMD_SET_GAMEMEMBER`.
- `CMD_SET_ROOM_OPTION` (`sub_141948C90` / `sub_1419494E0`): client sends `pid`, `name`, `password`, `is_anyplayers`, `auto_start_num`, `game_rating_limit`; server updates the room and broadcasts `CMD_REQWATCHL_ROOMLIST (UPDATE)`.
- `owner_pname` contains `psn_user_id` as a **nested MessagePack blob** (`{account_id, online_id, is_valid_cache}`).
- `CMD_SEND_IPANDPORT_NTL`: `address_family = 1` (IPv4) / `0` (empty), `sa_data` = 14-byte Base64 (`[BE16 port][2B pad][4B IPv4][6B pad]`).

### Room & Block Text Chat (`sub_141953600`, `sub_141999A00`, `sub_1402B4D70`)
- `CMD_SEND_TEXTCHAT`: request sends `channel` (`ROOM` / `TEAM` / `BLOCK`), `statement`, `list_flg` (`NOTHING` / `CHAT_SEND` / `CHAT_BAN`), `list_pid`.
- Server relays **`CMD_WATCH_TEXTCHAT (rqid=0, channel, from_pid, name, statement)`** to matching recipients including sender echo.

### P2P Session Signaling (`0x25B7FD8`)
- `CMD_SEND_SYSTEM_NOTICE (pid_list, data)` -> forward to each `pid` as **`CMD_WATCH_SYSTEM_NOTICE (rqid=0, result="NOERR", data=data)`**.
- `CMD_SEND_NOTICE (pid_list, data)` -> forward as **`CMD_WATCH_NOTICE (rqid=0)`**.
- `CMD_SEND_SYNC_NOTICE (pid_list, data)` -> forward as **`CMD_WATCH_SYNC_NOTICE (rqid=0)`**.

### Match Start & Player Parameters (`0x140edeaa0`)
- `CMD_ENTRY_GAME` -> update `rm.entries`, push `CMD_WATCH_ENTRY_GAME (rqid=0)` + `CMD_REQWATCHL_ROOMPLAYERLIST_NTL (UPDATE)`.
- `CMD_SET_GAMEMEMBER` -> when `len(rm.members) >= 2` and at least 1 entry is active, transition state to `"SETENV"` and push `CMD_WATCH_DECIDE_GAMEENV` + `CMD_WATCH_ROOMSTATE (event="StateChanged", state="SETENV")`.
- `CMD_GET_MATCHID` -> `match_id` must be a **string** (not an integer).
- `CMD_GET_PLAYER_PARAMETERLIST` (`CommandObjectCmdGetPlayerParameterList::OnResponse` @ `0x140edeaa0`):
  - **Must** return `{"param_playerlist": [""] * len(player_list)}`.
  - If `param_playerlist` is empty (`[]` or omitted), the loop at `0x140edeb15` is skipped while `0x140edec30` still overwrites the squad with a zeroed struct (40 OVR, `GK`, stick-figure physique).
  - Sending an empty string `""` per player triggers the fallback at `0x140edeb20..0x140edeb7b`, copying all `0x5e` (94) real player parameters from the local game database.

### Post-Match Verdict & Match History (`sub_141A6B050`, `sub_14197E810`)
- In-match telemetry: deduplicated `CMD_ADD_SCORE` (normal & PK shootout goals) and `CMD_ADD_FOUL`.
- When all room members reach `CMD_CHANGE_GAMEPHASE phase="END"`, server computes Elo (`K=32`), persists the match to SQLite (`match_store.py`), and pushes **`CMD_WATCH_GAMEADDPOINT (rqid=0)`** (`sub_141A6B050`: `result_id`, `winner`, `gameend_reason`, `rating`, `old_rating`, `gp`, `score` array).
- `CMD_GET_GAMERESULTS` (`sub_14197E810`): returns persisted match history (`rlist_num`, `rlist` with `game_date`, `match_category`, `pk_flag`, `winner`, `score`).
- On `CMD_LEAVE_GAME`, once all room members return, server resets room state to `"WAITING"`, clears `rm.entries`, pushes `CMD_WATCH_ENTRY_GAME(entry_count=0)` + `CMD_REQWATCHL_ROOMPLAYERLIST_NTL (UPDATE)` (`game_entry_no=-1`), and pushes `CMD_WATCH_ROOMSTATE (StateChanged, WAITING)`.
