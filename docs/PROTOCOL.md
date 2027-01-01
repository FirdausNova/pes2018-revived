# PES 2018 Revived — Protocol & Reverse Engineering Notes

Verified target binary: **`PES2018.exe` (PC x64, Patch 1.05.00, Data Pack 4.00, 221,529,088 bytes, `ImageBase 0x140000000`)**.

---

## 1. Endpoints & Transport

| Component | Verified Value | Provenance (VA / Function) |
|---|---|---|
| Gate Host | `pes18-pc-gate.cs.konami.net` | `.idata` `0x1422de4f8` (ptr `.sbss` `0x142dc7980`), `sub_140F432A0` |
| Gate Port | `10000` (`0x2710`), tag `"GATE"` | `sub_140F43330` (`mov eax, 0x2710`) |
| STUN Host | `pes18-pc-stun.cs.konami.net` (UDP `3478`) | `.idata` `0x1422de548` (ptr `.sbss` `0x142dc79a0`) |
| GameRelay (`SC` / `Lltcp`) | UDP `15000` (`MODE_CS` 256-byte outer/session keys) | `sub_140F4B3E0`, `sub_141CE0270`, `sub_141CD4F30` |
| NTL GateInfo HTTP | `http://ntl.service.konami.net/ntl/api/GateInfo.php` | `.idata` `0x1424e3448` (`sub_140F28140`) |
| Info HTTP | `http://info.service.konami.net/XME998-E1/info/` | `.idata` `0x1422de518` |
| `CMD_AUTH_STEAM` | HTTP `application/x-www-form-urlencoded` | `sub_141B115E0` |
| `CMD_GET_AVATAR_HTTP` | HTTP POST `/avatar` -> JSON (`avatar_data` Base64, `avatar_data_size <= 32768`) | `sub_1418D08F0`, `sub_1415DCDC0` |
| `CMD_GET_DLC_FILELIST` | HTTP POST `/flow` -> JSON (`dlcfile_list_count`, `dlcfile_list`) | `sub_141A1B1C0` |
| Online Rankings HTTP | HTTP POST `/division_rank*`, `/rank*` -> JSON (`total_rank_num`, `rank_list`) | `sub_141A16980`, `sub_141A259F0`, `sub_140EC4A70` |
| Competition PNG Assets | HTTP GET `/pes18/banner`, `/pes18/logo`, `/pes18/adfile?fname=<name>` -> raw PNG (≤ 256 KB) | `UtilDlImg` `sub_140F3D4C0`, `OnlineCompeTex` `sub_140C26DB0` |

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

### Match Start, Teams & Player Parameters (`0x140edeaa0`)
- `CMD_GET_GAME_TEAM_LIST`: serves all 478 official PES 2018 Data Pack 4.00 clubs & national teams (`pes18_server/team_data.py`) with `team_class` (`TEAM_A`–`TEAM_E`) and `division_point`.
- `CMD_ENTRY_GAME` -> update `rm.entries`, push `CMD_WATCH_ENTRY_GAME (rqid=0)` + `CMD_REQWATCHL_ROOMPLAYERLIST_NTL (UPDATE)`.
- `CMD_SET_GAMEMEMBER` -> when `len(rm.members) >= 2` and at least 1 entry is active, transition state to `"SETENV"` and push `CMD_WATCH_DECIDE_GAMEENV` + `CMD_WATCH_ROOMSTATE (event="StateChanged", state="SETENV")`.
- `CMD_GET_MATCHID` -> `match_id` must be a **string** (not an integer).
- `CMD_GET_PLAYER_PARAMETERLIST` (`CommandObjectCmdGetPlayerParameterList::OnResponse` @ `0x140edeaa0`):
  - **Must** return `{"param_playerlist": [""] * len(player_list)}`.
  - If `param_playerlist` is empty (`[]` or omitted), the loop at `0x140edeb15` is skipped while `0x140edec30` still overwrites the squad with a zeroed struct (40 OVR, `GK`, stick-figure physique).
  - Sending an empty string `""` per player triggers the fallback at `0x140edeb20..0x140edeb7b`, copying all `0x5e` (94) real player parameters from the local game database.

### Post-Match Verdict & Match History (`sub_141A6B050`, `sub_14197E810`)
- In-match telemetry: deduplicated `CMD_ADD_SCORE` (normal & PK shootout goals) and `CMD_ADD_FOUL`.
- When all room members reach `CMD_CHANGE_GAMEPHASE phase="END"`, server computes Elo (`K=32`), updates Division / Competition records as applicable, persists the match to SQLite (`match_store.py`), and pushes **`CMD_WATCH_GAMEADDPOINT (rqid=0)`** (`sub_141A6B050`: `result_id`, `winner`, `gameend_reason`, `rating`, `old_rating`, `gp`, `score` array).
- `CMD_GET_GAMERESULTS` (`sub_14197E810`): returns persisted match history (`rlist_num`, `rlist` with `game_date`, `match_category`, `pk_flag`, `winner`, `score`).
- On `CMD_LEAVE_GAME`, once all room members return, server resets room state to `"WAITING"`, clears `rm.entries`, pushes `CMD_WATCH_ENTRY_GAME(entry_count=0)` + `CMD_REQWATCHL_ROOMPLAYERLIST_NTL (UPDATE)` (`game_entry_no=-1`), and pushes `CMD_WATCH_ROOMSTATE`.
  - **Friendly room rematch reset (`RESULTWAIT` → `WAITING`)**: In `PES2018.exe`, room state enum values are registered at `0x1402bdfb0` (`1=WAITING`, `2=SETENV`, `3=GAME`, `4=RESULT`, `6=RESULTWAIT`, lookup `0x1418c8290`). `OnlineModeTaskLobbyRoomMain` (`0x140e1e423..0x140e1e46b`, consuming `CommandObjectCmdWatchRoomstateFree::OnResponse` @ `0x140ede300`) checks `cmp old_state, 6` (`0x140e1e440`) when `WAITING` arrives and **only** calls `OnlineModeMultiPlay::Reset()` (`0x140dd9cb0`, clearing player maps `+0x180`/`+0x190`) on a `RESULTWAIT (6)` → `WAITING (1)` transition. Pushing `WAITING` directly from `SETENV` leaves Match 1's entries in memory, doubling `CMD_SET_GAMEMEMBERENV` (4 entries instead of 2) and causing double cursors on both teams in Match 2. Non-multi rooms therefore push `CMD_WATCH_ROOMSTATE (StateChanged, RESULTWAIT)` immediately before `CMD_WATCH_ROOMSTATE (StateChanged, WAITING)`.

### Game Plan Persistence (`sub_141A55060`, `sub_141A1EA60`)
- `CMD_SET_GAMEPLAN` (`sub_141A55060`): client sends `plan_id` (`int`, e.g. `1..3`) and `plan_data` (4224-byte raw binary blob); server stores `(pid, plan_id, plan_data)` in SQLite `game_plans`.
- `CMD_GET_GAMEPLAN` (`sub_141A1EA60`): client requests `plan_id`; server returns `{result: "NOERR", plan_data: bytes}` when saved, or **omits `plan_data`** (or returns `b""`) when none exists so the client keeps the club's default formation instead of corrupting the lineup.

### Server Environment & Match Timeouts (`CMD_GET_SERVER_ENV`)
- Decoder: `sub_141B0F0E0` (`CmdGetServerEnvResult`, constructor `sub_141B0E640`), applied into `OnlineServerEnv` (`*(sub_140F23540() + 16)`, defaults in `sub_140F23390`) by `CommandObjectCmdGetServerEnv::OnResponse` (`sub_140FAD630`).
- **23 MessagePack response keys** (not `{"str": ""}`, which belonged to adjacent `CMD_CHECK_STRING` at `0x1425BD084`):
  - Match timeouts (all in **seconds**, configurable via `config.json` `"server_env"`):
    - `match_client_timeout_load_timeout` (client default `180`, server default `300`): multiplied by FPS (`*(v7 + 48)`) in `sub_141C6CDE0` (`GameModeMatchListenerMatch.cpp:1387`) — prevents premature `GNCX331` loading disconnects on slower PCs / Wine.
    - `match_client_timeout_long_outofplay` (client default `120`, server default `180`): multiplied by `1000` ms in `sub_141DB1B60` (`MatchOnline.cpp:984`).
    - `match_client_timeout_init_not_end` (client default `240`, server default `300`): multiplied by `1000` ms in `sub_141DB1B60`.
    - `match_client_timeout_cmd_lack` (client default `180`, server default `180`): multiplied by `1000` ms in `sub_141DB1B60`.
  - Other keys: `normalend_all_rate_level`, `normalend_10_rate_level`, `manner_warning_at_login` (`"YES"`/`"NO"`), `manner_warning_at_result`, `ntl_allow_rtt_peak`, `ntl_allow_rtt_avg`, `proto_opt`, `max_division` (`"D12"`), `teamlobby_game_rating_border_normal` (`600`), `teamlobby_game_rating_border_hard` (`700`), `matching_retry_max`, `ps3_use_http_only`, `cheat_border_time` (`20000` ms), `is_revision_check`, `quality_check_wait_sec` (`3600` -> `1000LL * sec`), `trigger_keep_alive`, `matchrejectpid_max` (`400`), `is_check_myclub_level`, `log_update_level`.

---

## 5. Online Competitions (`COMPLG`) & Custom PNG Banners / Logos

### Competition Catalog & Details (`sub_1419FB040`, `sub_1419F6E10`, `sub_140EBF520`)
- **Enum tables verified in `PES2018.exe`**:
  - `condition` (`sub_1402B5190`): `NORMAL`, `LIVEUPDATE`
  - `gametime` (`sub_1402B5290`): `TIME_5`, `TIME_10`, `TIME_15` — **must be a 3-element array** (`[pre, playoff, final]`) in `CMD_GET_COMPLG_INFO` (`sub_1419F6E10`), otherwise client crashes.
  - `compe_license` (`sub_1402B5570`): `NO_LICENSE`, `UEFA_CHAMPIONS_LEAGUE`, `COPA_BRIDGESTONE_LIBERTADORES`, `COPA_BRIDGESTONE_LIBERTADORES_NEXT`, `OTHER`
  - `compe_kind` (`sub_1402B5970`): 15 valid kinds (`WEPES_CLUB_OPEN`, `UEFA_Champions_League`, `International_Cup_Online`, etc.). Note that `CMD_GET_COMPLG_LIST` requests pass `compe_kind="KONAMI_CHAMPIONSHIP"` as a placeholder, so the server filters by `compe_mode` (`NORMAL` / `PESLEAGUE` / `MYCLUB` / `MYCLUB_PESLEAGUE`).
  - `guest_count` in `CMD_GET_COMPLG_INFO` must be an `int` (not a list/string).
- **`Time Left` 99:59 Clamp (`sub_140C36A50` @ `0x140C36A8F`)**:
  - The competition timer computes `minutes = remaining_seconds // 60` and clamps any value `>= 6000s` (100 minutes) to a frozen `99:59`. Competitions therefore use fixed rolling windows (`5–99` minutes, default `60` minutes) so `Time Left` ticks down live.
- **`Rating: OFF` Threshold (`sub_140C45860`)**:
  - `Competition Details` prints `"OFF"` (message ID `33816652`) only when `entry_limit_rating_min == 0` AND `entry_limit_rating_max >= 9999` (`0x270F`). Sending `max = 0` makes `PES2018.exe` print `"0 or lower"` (`33358037`).

### Custom PNG Banner & Logo Pipeline (`UtilDlImg` + `OnlineCompeTex` + AFP)
- `CMD_GET_URLLIST` exposes `BANNER`, `LOGO`, `ADFILE`, and `PES_LEAGUE_BANNER` base URLs.
- `OnlineCompeTex` (`sub_140C26DB0` -> `UtilDlImg` `sub_140F3D4C0`) fetches `GET <url>?fname=<filename>` using async WinHTTP (`0x10000000`) into a **256 KB (`0x40000`)** buffer and decodes raw PNG bytes via **libpng 1.6.28** (`sub_1418B9B80`, RGB & RGBA supported, no hard pixel dimension cap in `sub_1418BF4C0`).
- **CRITICAL — Extensionless Filename Rule (`sub_140C27D80` vs `sub_1400C83E0`)**:
  - `OnlineCompeTex` (`sub_140C27D80` -> `sub_141C23FB0`) registers the texture in the UI map (`qword_142FE7AA8`) under the **verbatim `fname` string**.
  - When rendering (`sub_140C34C60` -> `sub_140DAFE60` -> `sub_141C22430` -> `sub_1400CF120` -> `sub_140052380` -> `sub_1400C83E0`), AFP calls `strrchr(name, '.')` (ASCII `46`) and **truncates everything from `.` onwards** (plus strips `/` and `\`) before lookup (`sub_141C23D90`).
  - Therefore, any `fname` containing `.` (such as `.png`) fails lookup (`-4`), causing `sub_140DAFE60` to skip `loadingIcon_off` / `tex_on` and leave the cyan spinner spinning forever. Filenames must be extensionless (e.g., `compe_5_banner_1797293930202`, matching Konami's own `compeBanner-konami` / `compeLogo-konami`).
- **Banner Aspect Ratio & Logo Theme Isolation**:
  - `sub_140DB0080` stretches `width` and `height` independently to fit the slot (`Competition List` ~`11.67:1`, `Competition Details` ~`9.63:1`), so **`1000×100 px` (10:1)** is recommended for `BANNER` and **`256×256 px` (1:1)** for `LOGO`.
  - `sub_140DE44C0` + `sub_140C36EA0` + `sub_140C360A0` load `sub_140D11860` (with a static baked-in `UEFA CHAMPIONS LEAGUE` emblem behind the logo slot) whenever `compe_license == UEFA_CHAMPIONS_LEAGUE` or `compe_kind == UEFA_Champions_League`. Serving `NO_LICENSE` + non-UCL `compe_kind` when a custom logo is present switches to `sub_140D15E80` so the custom logo displays cleanly with no overlap.

### Knockout / Playoff Bracket Protocol (`sub_1402B6B60`, `sub_140EC3680`, `sub_140EC3960`, `sub_1419FDB90`)
- **Competition `status` enum (`sub_1402B6B60`)**: `NOCREATE`, `CREATED`, `PERMITSTART`, `ENTRY`, `STARTED` (Qualifying Round), `ENTRY_CLOSED`, `MATCH_CLOSED` (Knockout / Playoff), `FINISHED` (Champion crowned), `CANSELED`, `END`, `CLEARED`, `DELETED`.
- **`match_count` enum (`sub_1418C7E30`, consumed by `sub_140EC3680`)**: `MATCH_1` (Round of 16, 8 games in `game_result_1`), `MATCH_2` (Quarter-Finals, 4 games in `game_result_2`), `MATCH_3` (Semi-Finals, 2 games in `game_result_3`), `MATCH_4` (Final, 1 game in `game_result_4`).
- **`CMD_GET_COMPLG_TOURNAMENT` (`sub_141A0E4C0` / `sub_140EC3680` / `sub_140EC3960`)**:
  - `player_list` (up to 16 qualified players): `last_result` is a MessagePack **integer** (not `"NON"`). `sub_140EC3960` looks up players in `player_list` by `pid` (`sub_140EC34B0`).
  - `game_result_1..4` items: `is_end` must be `"TRUE"` or `"FALSE"` (`sub_140EC3960` literally `memcmp`s against `"TRUE"`), `home_score`/`away_score` are nested `packb({"score_1st", "score_2nd", "score_ex1st", "score_ex2nd", "score_pk"})` blobs, alongside `home_pid`, `away_pid`, `win_pid`.
- **`CMD_GET_COMPLG_PLAYOFF_MATCH_NTL` (`sub_1419FDB90` / `sub_140EC0AA0`) & `CMD_GET_COMPLG_PLAYOFF_PLAY_OK` (`sub_141A00BF0`)**:
  - `match_table` items wrap `packb({"home": packb({...}), "away": packb({...})})` with NTL addresses (`host_addr`, `reflexive_addr`, `relayed_addr`, `ntl_nat_type`), team info, `has_guestplayer="NO"`, `ml_team_type="NONE"`.
  - When both paired players send `CMD_GET_COMPLG_PLAYOFF_PLAY_OK`, the server creates a `COMPE` P2P match room and pushes `CMD_WATCH_COMPLG_MATCH_START` + `CMD_WATCH_MATCHING` (`FINISH`).
- **`CMD_GET_COMPLG_PLAYOFF_RESULTS` (`sub_141A02EA0`)**: adds `my_result` (`sub_1402B5320`: `NON`, `SECOND_ROUND_EXIT`, `FINAL_ADVANCEMENT`, `BEST_8`, `BEST_4`, `SECOND_PLACE`, `VICTORY`), `my_pre_rank`, `my_team_id`, `team_name`.
- **Playoff Server Pushes (`rqid=0`, processed by `OnlineModeTaskCompeWatching.cpp` `sub_140F1BA70` + `sub_140F1C2C0`)**:
  - `CMD_WATCH_COMPLG_MATCH_START_TIME` (`sub_1480B1450`): `{"is_waiting_time": "TRUE", "match_start_time": int}` (must arrive before `FINAL_ADVANCEMENT` for immediate transition to `Online/Compe/Sub/ProcGoPlayoff`)
  - `CMD_WATCH_COMPLG_END_PRE` (`sub_1480A4B20`): `{"is_pre_end": "YES"}` (3 bytes `"YES"`, NOT `"TRUE"`)
  - `CMD_WATCH_COMPLG_END` (`sub_140EDA810`, `sub_1402B5200`, `sub_1402B5320`): `{"end_kind": "SECOND_ROUND_EXIT"|"FINAL_ADVANCEMENT"|"END_PLAYOFF", "is_disqualified": "NO", "my_last_result": str}`
  - `CMD_WATCH_COMPLG_MATCH_START` (`sub_1480AB830`): `{"is_match_start": "YES", "time_limit": int}` (triggers `Online/Compe/Main/Menu` round launch; `time_limit` in seconds is enforced by `OnlineModeTaskCompeWatching.cpp:493` `ILXL493_0x0` `COMPE_TIMELIMIT` across the entire match, so server sends `1800`s)
  - `CMD_WATCH_COMPLG_END_MATCH` (`sub_140EDAC30`, `sub_1402B6D10`): `{"win_pid": int, "end_kind": "NORMAL_END", "is_pk": "YES"|"NO", "is_draw": "NO", "is_degradeNum": "NO"}`

---

## 6. Online Co-op & UDP GameRelay (`MODE_CS` / `Lltcp`)

- `CMD_GET_GAMERELAY` returns `"P2P"` for 1v1 modes (Friendly Lobby, Quick Match, Online Divisions, Online Competition) and `"SC"` (`MODE_CS` pointing to UDP `15000`) for Online Co-op.
- Verified `Lltcp` (`pes18_server/gamerelay_server.py`) wire stages:
  - 256-byte outer & session key crypto handshake (`sub_140F4B3E0` / `sub_141CE0270`).
  - `ch=0`: `SYN` / `SYN|ACK` / `ACK` / `PING` / `PONG`.
  - `ch=1`: sub-channel `SYN|ACK` (`sub_141CD4F30`) with merged per-channel Middle Packet chunks (`sub_141CD4AB5`).
  - `ch=5`: CS member roster broadcast & client ACK (`sub_141C796B0` / `sub_141C85CE0`), opening `ch=14` & `ch=15` and reaching `CMD_SET_GAMERELAY_CHECK_RES error_code=NOERR`.
  - Post-`NOERR` match start probe (`ch=14`/`ch=15`) is tracked in `[OPEN-06]`.

---

## 7. PES LEAGUE Protocol (`PES2018.exe` Verified)

PES LEAGUE uses a dedicated 16-command `CMD_*_PESLEAGUE_*` family (separate from `COMPLG`) plus HTTP banner downloads via `PES_LEAGUE_BANNER` (`GET /pes18/banner?fname=pesLeagueMainBannerDL` / `pesLeagueMyCulbMainBannerDL`).

### Menu & Listing Commands (Commit 1)
- **`CMD_JOIN_PESLEAGUE_COMPE_MODE`** (req `sub_141952320` -> `pid`, `compe_mode`; resp `sub_141952CA0` -> standard `msgid`, `rqid`, `result`).
- **`CMD_LEAVE_PESLEAGUE_COMPE_MODE`** (req `sub_14195E090` -> `pid`; resp `sub_14195E8E0` -> standard `msgid`, `rqid`, `result`).
- **`CMD_GET_PESLEAGUE_MAINMENU_INFO`** (req `sub_1418FFE20` -> `pid`, `mode`; resp `sub_1419003C0`):
  - `division` (str, constructor default `"NONE"`).
  - `new_result` (str, constructor default `"NO"` @ `0x142556094`).
- **`CMD_GET_PESLEAGUE_COMPE_LIST`** (req `sub_14190C140` -> `pid`, `mode`, `start_index`, `is_end`, `is_join_only`; resp `sub_14190D7B0` + item ctor `sub_14190C640`):
  - Top-level: `mode` (str), `compe_list` (list of `packb(...)` items), `list_num` (int), `list_max` (int).
  - Each `compe_list` item (`packb` dict): `compe_id` (int), `round_id` (int), `compe_name` (str), `type` (str), `start_date` (int), `end_date` (int), `entry_limit_division` (str), `entry_limit_division_min` (str), `entry_limit_division_max` (str), `is_end` (str), `banner_file_name` (str), `is_entry` (str), `compe_license` (str).
- **Default Main Banner (`UtilDlImg`)**: `GET /pes18/banner?fname=pesLeagueMainBannerDL` (and `pesLeagueMyCulbMainBannerDL`) serves a lightweight generated valid PNG (`<= 256 KB`) from `pesleague_store.py` unless overridden by an uploaded asset in `comp_assets`.

### Catalog, Details & Entry Commands (Commit 2)
- **Verified Enums**:
  - `compe_type` / `type` (`sub_1402BCAE0`, `sub_1418C8190`): `MATCHING` (0), `ON_COMPE` (1).
  - `match_type` (`sub_1402BCB50`, `sub_1418C81A0`): `PES_LEAGUE_MATCH_1VS1` (0), `PES_LEAGUE_MATCH_1VS1_RANDOM` (1), `PES_LEAGUE_MATCH_3VS3` (2), `PES_LEAGUE_MATCH_3VS3_RANDOM` (3).
  - `condition` (`sub_1402B5190`, `sub_1418C7D70`): `LIVEUPDATE` (0), `NORMAL` (1).
  - `entry_limit_division_min`/`max` (`sub_1402B7470`, `sub_1418C7EE0`): `NONE`, `D12`..`D1`.
- **`CMD_GET_PESLEAGUE_COMPE_INFO`** (req `sub_1419040E0` -> `pid`, `compe_id`, `round_id`; resp `sub_1419057B0`, consumer `sub_140E73B80`):
  - `compe_data` (`packb`, ctor `sub_1419042F0`), `entry_compe` (`YES`/`NO`), `team_id` (int), `clan_info` (`packb`, ctor `sub_141903FB0`), `compe_regulation` (`packb`, ctor `sub_141904640` — `match_time`, `condition`, `ranking_match_num`, `trade_num`, `extra_time`, `pk`, `guest`, `is_equalization`, `is_3member_coop`), `eula_url` (str).
- **`CMD_GET_PESLEAGUE_COMPE_OVERVIEW_INFO`** (req `sub_141915410`; resp `sub_141915DC0`): `overview_info` (str).
- **`CMD_GET_PESLEAGUE_COMPE_PARTICIPATION_RIGHT`** (req `sub_14191D1B0`; resp `sub_14191DD70`, ctor `sub_14191D320`): `participation_right` (`packb` with `compe_id`, `round_id`, `compe_name`, `banner_file_name`, `compe_type`, `start_date`, `end_date`, `need_match_num`, `need_point`, `player_point`, `clan_name`, `clan_owner_pid`, `clan_owner_name`, `is_get`).
- **`CMD_GET_PESLEAGUE_COMPE_TEAM_LIST`** (req `sub_141912030`; resp `sub_1419129D0`): `team_list` (int list, up to 800, populated from `team_data.GAME_TEAMS`), `team_list_num` (int).
- **`CMD_JOIN_PESLEAGUE_COMPE`** (req `sub_14194A740` -> `pid`, `compe_id`, `round_id`, `team_id`; resp `sub_14194B0D0` -> `{}`).
- **`CMD_LEAVE_PESLEAGUE_COMPE`** (req `sub_141957E50` -> `pid`; resp `sub_1419586A0` -> `{}`).

### 1v1 Main Menu, Rankings, Results, Rewards & Ad File (Commit 3)
- **Verified Enums & Schedule Math**:
  - `rank_type` (`sub_1402BCC00`, `sub_1418C81B0`): `POINT` (0), `RATING` (1).
  - Matching window check (`sub_140DF4BB0`): returns `4` (competition ended) if `compe_end_time <= now`, `3` if `match_end_date <= now`, or `1` (active matching window) when `(now - matching_first_date) % (matching_time + matching_interval) <= matching_time`.
- **`CMD_GET_PESLEAGUE_1VS1_MAINMENU_INFO`** (req `sub_141946390`; resp `sub_141946DF0`, consumer `sub_140E86BC0`): `matching_first_date`, `matching_time`, `matching_interval`, `compe_end_time`, `team_id`, `team_name`, `point`, `win_count`, `lose_count`, `draw_count`, `match_num`, `regulation_match_num`, `rank_type`.
- **`CMD_GET_PESLEAGUE_COMPE_RANKING`** (`sub_1419320E0`, `sub_140E7FD70`) & **`CMD_GET_PESLEAGUE_COMPE_RANKING_BYID`** (`sub_14193F350`, `sub_140E84930`): `rank_list` (`packb` items with `pid`, `entry_name`, `team_id`, `clan_owner_name` `packb`, `point`, `rank`, `win_count`, `draw_count`, `lose_count`, `match_num`, `get_score`, `lose_score`, `diff_score`, `recode_date`, `continuous_win`, `is_get_participation_right`, `is_mydata`), `rank_type`, `list_num`, `list_max`, `update_date`.
- **`CMD_GET_PESLEAGUE_COMPE_RESULT_LIST`** (`sub_141928730`, `sub_140E7C710`): `result_list` (`packb` items), `result_list_num`.
- **`CMD_GET_PESLEAGUE_COMPE_REWARD_INFO`** (`sub_141917A70`): `reward_info` (str).
- **`CMD_GET_PESLEAGUE_COMPE_REWARD_LIST`** (`sub_141923E80`): `reward_list` (list of `packb`), `reward_list_num`.
- **`CMD_GET_ONLINE_AD_FILE`** (`sub_141AB78B0`): `ad_banner_file_name`, `ad_signage_file_name`.

---

## 8. LiveUpdate & CRIWARE CPK / `DpFileList.bin` Protocol (`PES2018.exe` Verified)

- **HTTP Flow (`CMD_GET_DLC_FILELIST` -> `/flow`)**:
  - Request builder `sub_141A1A220`, JSON response parser `sub_141A1B1C0`:
    - `msgid`, `rqid`, `result`, `dlcfile_list_count`, `dlcfile_list[]` (`name`, `size`, `url`, `hash`, `dlc_version`, `required_program_version`).
  - `file_type` enum (`sub_1402C2450`): `LIVEDATA`, `TORRENT`, `CPK` — on PC only `LIVEDATA` is queried by `LiveDataSetFlow.cpp` (`sub_141D21BB0`).
- **Integrity Verification (`LiveDataSetFlow.cpp` `sub_141D21BB0` case 5)**:
  - **No RSA / asymmetric signature check**. If `len(hash) == 32`, client verifies lowercase hex **MD5**; otherwise lowercase hex **SHA-256** (`sub_141E288E0` / `sub_1411EF270` / `sub_141E288D0`).
  - Version comparison (`case 3`): compares `atoi(dlc_version)` against local `common/etc/version/version_wu.bin` parsed by `sub_141257890` + `sub_141257600` (dot-free integer string e.g. `"100"` yields `100` in both `atoi` and `sub_141257600`).
  - Payload downloaded via `TaskLivedataDownload` (`sub_141E22F90`) is a **raw unencrypted CRIWARE CPK**; the game itself encrypts and saves it to SaveData slot `26` (`C:\ProgramData\KONAMI\PRO EVOLUTION SOCCER 2018\save\LIVE00000000` on Windows PC) via `sub_1411AEC00` case 6.
  - **Auto-login vs Mode Entry Behavior (`sub_141D21BB0`)**: on startup auto-login (`a1+160 == 1`, line 360), `LiveDataSetFlow` downloads/saves `LIVE00000000` silently in the background without showing the apply dialog; when entering Online modes or **Extras → Apply Live Update**, it checks `/flow` (0 download when `local >= server`) and shows `LiveDataSetDialog` (`"Live Update in progress"`, minimum `1000 ms` at line 474) while loading cached deltas into memory.
  - **Architectural Split (RAM vs Disk)**: because `LIVE00000000` is loaded entirely into RAM (`sub_1411AF440` + `sub_14000584C`) and encrypted per save, only small delta CPKs (≤ 32 MB) belong in LiveUpdate; large visual/license packs (emblems, minifaces, kits, faces, stadiums) are streamed from disk via `download/` + `DpFileList.bin` (syncable with `tools/install_patch.py`).
- **Global CRIWARE Binder Priority Hierarchy (`*(qword_142EFB0C0 + 384)` via `sub_1401DBE20`)**:
  - `data/dt*.cpk` (`sub_141255020`) → priority `0` / `2` (`criFsBinder_SetPriority` `sub_140002BBC`).
  - `download/DpFileList.bin` (`sub_141254AA0`, `3080` bytes = 8-byte header `<II` version/count + 64 × 48-byte slots `<II 36s I`) → priority **`4`**.
  - `LIVE00000000` (`sub_1411AEC00` case 12–13, loaded into RAM via `sub_1411AF440` + `sub_14000584C` and bound via `sub_140001868`) → priority **`100`** (highest), auto-mounted on boot (`case 0 -> 8 -> 12 -> 13`).
  - **CRIWARE `Sorted=1` TOC binary search order** (verified on official `dt80_400E_x64.cpk`): entries MUST be sorted by **uppercase full path** (`full_path.upper()`, e.g. `Coach.bin < common/etc/version/version_wu.bin < Player.bin`), otherwise `criFsBinder_Find` (`sub_140001BC0`) misses `version_wu.bin` and forces repeated LiveUpdate re-downloads.
- **14 Hot-Reloaded LiveUpdate Root Files (`sub_141D1E290` @ `0x14264A0D0`, `cpk_dat/` stripped by `sub_1412541A0`)**:
  - Must be **delta** overlays within `LiveDataSetFlow` (`sub_141D21BB0` lines 391–431) fixed `v123` array caps (record sizes from `sub_141D1E130`):
    - `PlayerWeekly.bin` (`12 B`, max `19200`), `Tactics.bin` (`12 B`, max `1200`), `TacticsFormation.bin` (`12 B`, max `39600`), `PlayerAssignment.bin` (`16 B`, max `19200`), `Player.bin` (`192 B`, max `9600`), `PlayerAppearance.bin` (`72 B`, max `9600`), `PlayerAppearanceSpike.bin` (`8 B`), `PlayerDeleteList.bin` (`4 B`, max `9600`), `CoachAssignment.bin` (`12 B`, max `600`), `Coach.bin` (`108 B`, max `600`), `CoachDeleteList.bin` (`4 B`, max `600`), `TeamWeekly.bin` (`8 B`, max `600`), `TeamWeeklyDiffList.bin` (`4 B`, max `600`), `PlayerLoan.bin` (`12 B`, max `9600`) — plus `common/etc/version/version_wu.bin`.
  - Copying full 16,000+ record base tables into `Player.bin` / `PlayerAppearance.bin` overflows `v123` and hangs `Apply Live Update`.

---

## 9. Additional IDA-Verified Menu, Profile & Lobby Commands (`PES2018.exe`)

- **`CMD_CREATE_PLAYER` & Player Display Name Limits (`PES2018.exe` IDA Pro Verified)**:
  - **UI input limit (`1`–`16` characters, counted per Unicode codepoint, not UTF-8 bytes)**:
    - `onlinelogin::MenuCreatingUserData` (vtable `0x142242938`, open `sub_140DC6570` -> `cmnTextInputDialog::Open` `sub_140D8EDE0`) uses global `TextInputConfig` at `0x142DC43F0` initialized by `sub_1402951D0`: `title_id = 0x01F70002` (`0x140295227`), `input_mode = 1` (`0x140295231`), `flags = 1` non-empty (`0x14029523b`), `max_length = 0x10` = `16` (`0x140295245`), validation callback `NULL` (`+0x00`).
    - `cmnTextInputDialog::Open` (`sub_140D8EDE0`) forwards `input_mode` via `sub_14125DBD0` (`kbd+0xD8` / `param+0x68`), `flags` via `sub_140BC82A0` (`kbd+0xE0` / `param+0x70`), and `max_length` via `sub_140DFC8B0` (`kbd+0xDC` / `param+0x6C`) into `sys::SoftwareKeyboard` (`0x1423f40a0`) / `sys::SoftwareKeyboardImplWin` (`0x1423f6560`).
    - `SoftwareKeyboardImplWin::sub_141262E80` (`0x141263317..0x141263396`) enforces `char_count <= [param+0x6C]` using `sub_141263D80` (`0x141263d80..0x141263daa`), which counts UTF-8 leading bytes (`(byte & 0xC0) != 0x80`), i.e. Unicode codepoints rather than raw bytes.
  - **Character filtering (`SoftwareKeyboardImplWin` + `TaskConnectAccount2`)**:
    - `sub_141262BF0` (`0x141262c82..0x141262c9a`) ignores C0 controls (`<= 0x1F`) and, when `input_mode == 1`, accepts only `U+0020..U+00FF` (`(cp - 32) <= 0xDF`), encoding to UTF-8 via `sub_141868300` -> `sub_141867F90`. `sub_141263720` additionally filters Arabic blocks (`U+0600..U+06FF`, `U+0750..U+077F`).
    - `sub_141262AA0` (`0x141262ab1..0x141262aca`) rejects empty input when `flags & 1 != 0`.
    - `onlinelogin::TaskConnectAccount2` (`sub_140DC1F00`, `0x140dc1f8b..0x140dc209a`) submits `CMD_CREATE_PLAYER` (`0x1425831e8`, `"name"` key `0x1425832d0`, serializer `sub_1419EA460`, option builder `sub_140EBAE40`) and specifically handles server errors `ERR_ALREADYEXISTS` (`0x142240668`), `ERR_INVALIDLETTER` (`0x142240680`), and `ERR_NGWORDINPNAME` (`0x142240698`).
    - Server validation (`pes18_server/player_name.py`) trims leading/trailing ASCII spaces (`U+0020`), enforces `1`–`16` characters, and allows `U+0020..U+007E` and `U+00A0..U+00FF` (excluding DEL `0x7F` and C1 controls `0x80..0x9F`).
  - **Response parser & model buffers (all dynamic `std::string`, no fixed `char[N]` cap at protocol/model layer)**:
    - `CMD_GET_PLAYERINFO` (`0x1425b8fc0`, `"name"` @ `0x1425b8994`): parser `sub_141AFDDB0` (`0x141afe181..0x141afe256`) -> `sub_1402CD430` (`std::string::assign`), consumers `sub_147C751A0` / `sub_147CFD0A0` -> `sub_140EB0E70` -> `OnlinePlayerInfo` (`sub_140DD5650` / `sub_140DD57A0`, `std::string`).
    - `CMD_GET_PLAYERLIST` (`0x14258d3b8`, `"name"` @ `0x14258d524`): parser `sub_141A23050` (`0x141a23681..0x141a23757`), consumer `sub_140EC82D0` -> `sub_140E1F930` (`std::string`).
    - `CMD_REQWATCHL_ROOMPLAYERLIST_NTL` (`0x14257b138`, `"name"` @ `0x14257b0b8`): parser `sub_1419BED00` (`0x1419bfe47..0x1419bfee6`), consumers `sub_140EAFE80` / `sub_140EB02B0` (`std::string`); `CMD_REQWATCHL_ROOMLIST` (`0x142577a38`) consumer `sub_140EA83A0` -> `sub_140E124A0` (`std::string`).
    - `CMD_GET_DIVISION_RANKING` / `CMD_GET_RANKING(_BYID)` (`"name"` @ `0x14258a47c`): JSON parser `sub_141A16980` (`0x141a16be1..0x141a16c6c`, `sub_1403D3870` `push_back`), consumers `sub_140EC4A70` / `sub_140EC9A50` (`std::string`).
- **`CMD_GET_POSITION_RATING`** (string `0x14254d4b8`, resp ctor `sub_1418D3060` 13 position slots, decoder `sub_1418D3BD0`):
  - `pos_rating_list` (list of `packb({"position": str, "rating": int, "game_count": int})`), `total_position_rating` (`int`), `total_position_match_num` (`int`).
- **`CMD_GET_DMM_NOTIFICATION`** (string `0x14255e2a8`, resp ctor `sub_14192C100`, decoder `sub_14192D490`):
  - `info_list` contains individually packed MessagePack rows. `info_list_num` is the row count. Each row has integer `date`, `id`, `compe_time`, string `type`, `title`, `body`, `compe_name`, `link_url`, `panel_body`, and separately packed `storelinkinfo` with string `link` and integer `service_id` (`0x14192E104`).
  - The decoder stores `id` at row offset +4 (`0x14192DA25`). The menu copies it at `0x140E7E05C` and supplies it as numeric `fname` at `0x140BC9F1F`. `EXTRA_EVENT` maps to 6 (`0x1402BC3FC`), passing the type filter at `0x140BC9E21`.
  - In-game testing with two distinct images showed that PES 2018 uses `DMM_BODY` for the Home tile and `DMM_TOP` for the detail popup. `CMD_GET_URLLIST` maps `DMM_BODY` to `/pes18/dmm/top` (594 × 264) and `DMM_TOP` to `/pes18/dmm/body` (1422 × 132). The paths and admin fields retain their original image assignments.
- **`CMD_SET_DMM_NOTIFICATION_READ`** (encoder `0x14194CCA0`, decoder `0x14194D280`):
  - Request includes `pid`, `id_list_size`, and `id_list` (array of integers). Response contains only `msgid`, `rqid` and `result`.
  - Revived records receipts per player and notification ID in SQLite. GET omits read entries because the client schema has no read flag.
- **`CMD_GET_DMM_ONLINE_NEWS`** (string `0x1425673a8`, resp ctor `sub_141959BD0`, decoder `sub_14195A9B0`):
  - `news_info` (`list`).
- **`CMD_GET_MANNER_WARN`** (string `0x14258cc78`, resp ctor `sub_141A20AD0`, decoder `sub_141A212C0`):
  - `warn_kind` (`str`, `"NONE"`).
- **`CMD_GET_MATCH_ANALYZE_ENV`** (string `0x1425549c8`, resp ctor `sub_1418F8870`, decoder `sub_1418F91D0`):
  - `posession`, `passtype`, `deffence`, `match_up`, `favorite_play` (each 3-int array), `favorite_play_rate` (`int`).
- **`CMD_REQWATCHL_BLOCK_MATCH_LIST`** (string `0x142592e80`, resp ctor `sub_141A3C830`, decoder `sub_141A3DA50`):
  - `list_type` (`"ADD"`), `list_num` (`int`), `list_key_name` (`"room_id"`), `list_data` (`list`).
- **Online Information News & Privacy Policy / EULA (`PES2018.exe` Verified)**:
  - `announce_type` enum (`sub_1418C7CF0`, table `0x142FE3198`, initialized `0x1402B49B4..0x1402B4A3E`): ONLY 4 valid strings — `[0] NO_BANNER_INFO`, `[1] BANNER_INFO`, `[2] COMPE_INFO`, `[3] PERSONAL_INFO`. Any other string leaves `announce_type = 6` (invalid), blocking `OnlineInformationNotice` (`0x140B1DA4D`) and `CmdGetInfobody::OnRequest` (`0x140EB3734`).
  - `CMD_GET_INFOBODY` (`sub_1419C6060`, `sub_140EB3870`): `param_1` and `param_2` are msgpack positive integers (`int`), and `BANNER_INFO` fetches its banner PNG from `UrlType[38] = TOPINFO`.
  - Privacy Policy / User Agreement (`ProcessOnlineInformationGetEura` `0x1411315E0` -> `sub_140E51B70` -> `sub_1418C82F0(9)`): looks up `UrlType[9] = EULA_PES` (and `49 = EULA_MYCLUB`, `55 = EULA_STORE`, `60 = EULA_PES_LEAGUE`, `71 = EULA_KONAMIID`) from `CMD_GET_URLLIST`, performs HTTP GET (`<= 128 KB`), and assigns the raw non-empty UTF-8 body directly via `sub_140DBA350` (`/pes18/eula`).
- **Global In-Game GP Achievements (`GPAchievementManager` `0x140DD0DA0..0x140DD1BA0`, `OnlineGPAchievementDisplay` `0x140DA6D50`)**:
  - **`CMD_GET_GP_ACHIEVEMENT`** (`sub_1419BD060`): response `{all_gp: uint, all_achievement_bit_array: list[uint32], pes_point: uint}` — unpacker (`0x1419BD4A8`) strictly requires MsgPack `POSITIVE_INTEGER` (`type == 2`). Default bit-array size in `GPAchievementManager` is **16 `uint32` words** (512 bits, `0x140DD1354`); bit test/set uses `word = ach_id >> 5`, `mask = 1 << (ach_id & 31)` (`sub_140DD0E90`, `sub_140DD1940`).
  - **`CMD_SET_GP_ACHIEVEMENT`** (req packer `sub_1418D0FF0`, resp unpacker `sub_1418D1570`): client sends **`new_achievement_bit_array`** (`list[uint32]`, `0x1418D14F3`) and does **not** send a GP amount. Server computes newly set bits (`incoming & ~stored`), awards exact Konami GP rewards from the **502-entry reward table** (`ach_id 0..501` = `0x000..0x1F5` @ `0x1425C8F00`, read by `sub_141B1AB30`, mirrored in `pes18_server/gp_achievements.py`) idempotently once per bit, persists `stored | incoming` while keeping `players.gp` and `myclub_profiles.gp` synchronized, and returns `{all_gp: uint, all_achievement_bit_array: list[uint32]}` with the same 16-word length (required by state-5 diff check at `0x140DD17C9`).
  - `OnlineGPAchievementDisplay` (`sub_140DA6D50`) displays the popup title via `sub_141B1AB50(ach_id)` and `"Acquire %d GP"` (`0x2940116`) via `sub_141B1AB30(ach_id)`. Returning persisted bits on `CMD_GET_GP_ACHIEVEMENT` prevents `sub_140DD1C60` (offline-to-online sync) and `sub_140DD1A60` from re-triggering completed popups on subsequent logins/matches.

---

## 10. myClub Entry Protocol — Phase 1 (`PES2018.exe` Verified)

### Group A: Server Env, Watch, Catalogs & VS COM Sync
- **`CMD_GET_MYCLUB_SERVER_ENV`** (`0x142562c78`, decoder `0x141945E1E..0x14194612C`):
  - `player_level_max` (`uint`), `player_level_need_exp` (`list[uint]`), `license_out_player_list` (`list[uint]`), `license_out_coach_list` (`list[uint]`).
- **`CMD_REQWATCH_MYCLUB_AUCTION_REFUNDED_GP`** (`0x14254d008`, decoder `0x1418D2A09`):
  - `refunded_gp_list` (`list[packb]` with `product_id`, `agent_skill`, `agent_skill_team`, `agent_skill_nation`, `gp`).
- **`CMD_GET_MYCLUB_SPECIAL_COACH_DATA_LIST`** (`0x142575350`, decoder `0x1419A079B`):
  - `special_coach_list` (`list[packb]` with `coach_id`, `nationality_id`, `coach_name`, `coach_name_jpn`, `offensive_main_concept`, `defensive_main_concept`).
- **`CMD_GET_MYCLUB_PROCURABLE_GAMEPLAYERLIST`** (`0x1425a0b28`, decoder `0x141A82161`):
  - `gameplayer_list` (`list[packb]` with `gameplayer_id`, `level_limit`), `gameplayer_list_num` (`uint`).
- **`CMD_GET_MYCLUB_MARKET_SCOUTLIST`** (`0x14255b588`, decoder `0x14191B6BB`):
  - `agent_list` (`list[packb]`), `agent_list_num` (`int`).
- **`CMD_SET_MYCLUB_VSCOM_GAMERESULT`** (`0x14254c298`, decoder `0x1418CE970..0x1418CFD44`):
  - `player_data` (`packb` with `pid`, `pes_pname`, `rating_type`, `rating`, `oldrating`, `rating_boost_type`, `rating_boost_rate`, `rating_compe`, `team_id`, `side`, `contWin_num`, `is_first`), `gameend_reason` (`str`).

### Group B: myClub User Profile & Economy
- **`CMD_GET_MYCLUB_USER_INFO`** (`0x1425a3728`, decoder `0x141A8F0C2..0x141A8FF7B`):
  - `gp` (`uint`), `pes_point` (`uint`), `progress_status` (`str`, enum `0x142548038..0x142548110`: `PROGRESS_CREATE_TEAM` .. `PROGRESS_CONTINUE_MYCLUB`), `team_name`, `team_name_short`, `base_team_id` (`uint`), slot extension costs (`extend_team_player_max_*`, `extend_team_scout_max_*`), `total_get_player_num`, `norma_point_*`, `scout_agent_max`, `tutorial_*`, `team_name_commentary_id`, `home_town` (`packb` with `nation_id`, `label`, `name`).

### Group C: Owned Players, Coaches & Squads
- **`CMD_GET_MYCLUB_GAMEPLAYERLIST`** (`0x14254ec58`, decoder `0x1418D9AEC..0x1418DB404`):
  - `gameplayer_list` (`list[packb]` with `gameplayer_id`, `games`, `goal`, `assist`, `injury` `packb`, `tiredness`, `contract_term` in **minutes** where `90` = 1 match — verified at `0x140DFF64A` `cmp dword ptr [rax+0x28], 0x5a`, so 10 matches = `900`, `gameplayer_cost`, `rating`, `concept` `packb`, `is_rental`, `sell_gp`, `contract_gp`, `contract_pes_point`, `uniform_number`, `player_level_need_exp` `list[uint]`, `level_info` `packb`, `is_protected`, `redcard_info_list`, `default_overall`), `gameplayer_list_num`, `gameplayer_list_max`.
- **`CMD_GET_MYCLUB_COACHLIST`** (`0x142574570`, decoder `0x14199C03B..0x14199D340`):
  - `coach_list` (`list[packb]` with `coach_unique_id`, `coach_id`, `contract_term` in matches `uint8` `0x140C97607`, `offensive_main_concept` `packb`, `defensive_main_concept` `packb`, `formation_data`, `overall`, `management`, `adaptability`, `adaptability_rate` scaled by `100000` `0x186A0` = 100% familiarity verified at `sub_1412DFB10` `0x1412DFB60..0x1412DFB86`, `sell_gp`, `contract_gp`, `contract_pes_point`, `current_point_*`, `is_use_variable_formation`, `is_coach_texture_use`), `coach_list_num`.
- **`CMD_GET_MYCLUB_SQUADLIST`** (`0x1425615f0`, decoder `0x14193DA47..0x14193E80A`):
  - `squad_list` (`list[packb]` with `squad_id`, `name`, `member_list` of `packb({gameplayer_id, uniform_number, player_level, parameters})`, `member_num`, `is_entry_compe`, `coach_id_list` `list[uint]`, `coach_unique_id_list` `list[uint]`, `gameplan_data_size`, `gameplan_data`), `squad_list_num`, `main_squad_id`, `cloud_squad_id`.

### Group D (Wave 2): Main Menu, Divisions, Squad Gameplan & Bonuses
- **`CMD_GET_MYCLUB_SQUAD_GAMEPLAN`** (`0x14192FFAC..0x141930010`): `gameplan_data_size` (`uint`), `gameplan_data` (`str`).
- **`CMD_SET_MYCLUB_MAIN_SQUAD`** (`0x14199A239`) & **`CMD_SET_MYCLUB_CLOUD_SQUAD`** (`0x141990809`): `{}`.
- **`CMD_GET_MYCLUB_DIVISION_INFO`** (`0x141A7E1FB..0x141A7F089`): `division_info` (`list[packb]` of 2 entries: Divisions & Divisions SIM — `division`, `demotion_point`, `promotion_point`, `doublerank_promotion_point`, `other_match_num` > 0 prevents Season Ended loop, `match_record` `packb`, `match_history_list`).
- **`CMD_FINISH_MYCLUB_SEASON`** (`0x141A797F1`): `player_extend_ticket_num` (`uint`).
- **`CMD_GET_MYCLUB_MAINMENU_INFO`** (`0x1419CC251..0x1419CD95E`): `com_countWin_num`, `com_match_num`, `cpu_level`, `oppo_level`, `com_result_list_num`, `com_result_list`, `rank`, `rank_total_num`, `rank_coach`, `rank_coach_total_num`, `present_num`, `scount_num`, `resume_match`, `exist_*`, `is_free_enable`, `is_coop_enable`, `is_pesleague_enable`, `game_result_wdl`, `is_auction_state_changed`, `achievement_info` (`packb`).
- **`CMD_GET_MYCLUB_LOGIN_BONUS`** (`0x14196F2AB..0x141970283`): `login_bonus_list`, `login_bonus_list_num`, `today_bonus_number`, `is_bonus`.
- **`CMD_GET_MYCLUB_CLOUDMATCH_BONUS`** (`0x141989BA1..0x14198C30C`): `cloud_bonus` (`packb`), `match_num`, `win_num`, `lose_num`, `draw_num`, `match_list`, `match_list_num`.
- **`CMD_GET_MYCLUB_ITEMLIST`** (`0x1419695AB`), **`CMD_GET_MYCLUB_AGENTLIST`** (`0x1419848AB`), **`CMD_GET_MYCLUB_MARKET_AGENTLIST`** (`0x1418E177B`), **`CMD_GET_MYCLUB_EVENT_FEED`** (`0x141956C8E`).

### Group E: Inbox (Present Box), Achievements & Squad Save
- **`CMD_GET_MYCLUB_PRESENTLIST`** (`0x1418F1F5B..0x1418F2EA4`): `present_list` (`list[packb]` with `present_id`, `name`, `title`, `body`, `entity_id`, `grade`, `skill`, `player_level`, `contract_term`, `present_type` enum `0x1402BC079..0x1402BC0F1` `SCOUT`/`SPECIAL_AGENT`/`TOP_AGENT`/`COACH`/`GP`/`PES_POINT`, `item` `packb`, `date`, `count`, `team_id`, `nation_id`), `present_list_num`.
- **`CMD_RECV_MYCLUB_PRESENT`** (`0x1419627BC..0x141963884`, `OnResponse` `0x140E91610`): req `present_id`, `is_all` (`YES`/`NO`); resp `receive_result_list` (`list[packb]` with `item` `packb` + `result` enum `sub_141961D40` / `0x1402C2260`: `SUCCESS_ADDED`, `SUCCESS_EXTEND`, `FAIL_DUPLICATE`, `FAIL_FULL`), `receive_result_list_num`.
- **`CMD_GET_MYCLUB_ACHIEVEMENTLIST`** (`0x14196CF6C..0x14196E441`): `achievement_list`, `achievement_list_num`.
- **`CMD_SET_MYCLUB_SQUAD_GAMEPLAN`** (`0x1419A9AB9`), **`CMD_SET_MYCLUB_SQUAD_GAMEPLAYER`** (`0x1419B6C69`), **`CMD_SET_MYCLUB_SQUAD_NAME`** (`0x1419BBAB9`): `{}`.
- **Auxiliary Menu & Squad Queries**:
  - **`CMD_GET_URGENT_ANNOUNCEMENT`** (`0x141919019..0x14191973A`): `is_announcement` (`NO`/`YES`), `announcement_data` (`packb` with `online_mode`, `announcement_type`, `announcement_id`, `read_check`, `title`, `body`).
  - **`CMD_GET_MYCLUB_AUCTION_REPORT_LIST`** (`0x1419B8B9E..0x1419B9166`): `auction_report_list`, `total_auction_report_list_num`.
  - **`CMD_GET_MYCLUB_PLAYER_NUMBER_FIXATION`** (`0x1418D72CE..0x1418D7A72`): `player_number_list`, `player_number_list_num`.
  - **`CMD_GET_MYCLUB_CLOUD_SQUADID`** (`0x1418D5F51`): `squad_id` (`uint`).

### Phase 2: Squad & Economy Actions (`PES2018.exe` IDA Pro Hex-Rays Verified)
- **Consumable Item Enums**:
  - `item_type` (`sub_1418C80B0` / `sub_1402BBB70`, `0x142FE3FC0`): `RECOVERY_ONE`, `RECOVERY_ALL`, `EXTEND_PLAYER`, `EXTEND_COACH`, `TACTICS_TRAINING`, `IMPROVE_TEAM_ADAPTABILITY_RATE`, `IMPROVE_MANAGEMENT`, `SPECIAL_TRAINING_COACH`.
  - `item_variation` (`sub_1418C80C0` / `sub_1402BBCA0`, `0x142FE4458`): `NONE`, `SMALL`, `MEDIUM`, `LARGE`.
- **Sub-menu Lists**:
  - **`CMD_GET_MYCLUB_RENTAL_GAMEPLAYERLIST`** (`sub_141A8C190`): `rental_gameplayer_list`, `rental_gameplayer_list_num`.
  - **`CMD_GET_MYCLUB_IS_FIRST_MEMBERLIST`** (`sub_141A96E20`): `is_first` (`YES`/`NO`).
  - **`CMD_GET_MYCLUB_GAMEPLAYER_EXPERIENCE`** (`sub_1419D9540`): `exp_list`, `exp_list_num`.
- **Contracts, Releases, Protection & Uniform Numbers**:
  - **`CMD_EXTEND_MYCLUB_GAMEPLAYER`** (`sub_14194C0D0`): req `gameplayer_id_list`, `use_pes_point`; resp `contract_term_list` (`list[packb({gameplayer_id, contract_term})]`), `gp`, `pes_point`.
  - **`CMD_EXTEND_MYCLUB_ITEM_GAMEPLAYER`** (`sub_141954A90`): req `gameplayer_id`; resp `contract_term` (`packb({gameplayer_id, contract_term})`), `extend_ticket` (`uint`).
  - **`CMD_EXTEND_MYCLUB_COACH`** (`sub_141948210`): req `coach_unique_id`, `use_pes_point`; resp `contract_term` (`uint`), `gp`, `pes_point`.
  - **`CMD_SELL_MYCLUB_GAMEPLAYER`** (`sub_1419759F0`) & **`CMD_SELL_MYCLUB_COACH`** (`sub_141970CB0`): resp `gain_gp`, `gp`.
  - **`CMD_SET_MYCLUB_PROTECTED_ENABLE`** (`0x1419133E9`), **`CMD_SET_MYCLUB_PROTECTED_DISABLE`** (`0x141916749`), **`CMD_SET_MYCLUB_PLAYER_NUMBER_FIXATION`** (`0x1418E2897`): `{}`.
- **Squad CRUD, Slot Extensions & Team Settings**:
  - **`CMD_CREATE_MYCLUB_SQUAD`** (`sub_1419200A0`) & **`CMD_COPY_MYCLUB_SQUAD`** (`sub_14192EEE0`): resp `squad_id` (`uint`).
  - **`CMD_GET_MYCLUB_MAIN_SQUAD`** (`sub_1419D5450`): resp `squad` (`packb`), `gameplayer_list` (`list[packb]`), `gameplayer_list_num` (`uint`), `coach_list` (`list[packb]`), `coach_list_num` (`uint`).
  - **`CMD_DELETE_MYCLUB_SQUAD`** (`0x14193C209`), **`CMD_SET_MYCLUB_SQUAD_COACH`** (`0x1419A3252`, req `squad_id`, `coach_unique_id`, `tacticsPlanKind`, `gameplan_data`), **`CMD_SET_MYCLUB_TEAM_NAME`** (`0x1419C7330`, req `team_name`, `team_name_short`, `is_check_team_name`, `is_check_team_name_short`, `team_name_commentary_id`), **`CMD_SET_MYCLUB_TEAM_BASE`** (`0x1419C3B30`), **`CMD_SET_MYCLUB_HOMETOWN`** (`0x1419724A2`): `{}`.
  - **`CMD_EXTEND_MYCLUB_TEAM_PLAYERMAX`** (`sub_14195BCA0`) & **`CMD_EXTEND_MYCLUB_TEAM_SCOUTMAX`** (`sub_141964310`): req `use_pes_point`; resp `gp`, `pes_point`, `gameplayer_list_max`/`scout_max`, `next_extend_*`.
- **EXP Trainers (Staff), Stamina Recovery & Coach/Tactical Boosts**:
  - **`CMD_GET_MYCLUB_STAFF_LIST`** (`sub_1418EF970`) & **`CMD_CREATE_MYCLUB_STAFF`** (enc `sub_1418E6A90`, dec `sub_1418E7900`, `OnRequest` `0x140E6D8D0`, `OnResponse` `0x140E6DB30`, converter `sub_140DF1300`): `staff_list` / `staff_info_list` (`list[packb({id: uint, base_player_info: packb({gameplayer_id: uint, gameplayer_level: uint, registared_position: str, position: list[str], stronger_foot: str, overall: uint, ability: list[uint], play_style: str, nation_id: uint, club_team_id: uint}), base_exp: uint})]`). Note: `play_style` is a **string enum** (e.g. `PLAY_STYLE_NONE`, parsed by `sub_140DE9B40`), NOT an integer!
  - **`CMD_USE_MYCLUB_STAFF`** (enc `sub_1418F5820`, dec `sub_1418F6EB0`, `OnRequest` `0x140E70600`, `OnResponse` `0x140E70780`): req `player_info` (`packb`), `staff_info_list` (`list[packb]`); resp `gameplayer_id`, `exp_added`, `exp_info_pre`, `exp_info_post` (`parameters` parsed as 94-int CSV by `sub_140DF7920`, skipped safely when `""`), `sell_gp`, `contract_gp`, `contract_pes_point`, `traning_result` (`list[packb]` — exact Konami spelling, 23 `m_*` `uint` keys), `traning_result_num`.
  - **`CMD_USE_MYCLUB_ITEM_RECOVERY`** (enc `sub_1418DB9B0`, dec `sub_1418DC0C0`): req `gameplayer_id_list`, `is_all`, `use_pes_point`; resp `pes_point`.
  - **`CMD_USE_MYCLUB_TACTICAL_TRAINING`** (enc `sub_141985AD0`, dec `sub_1419860A0`, `OnResponse` `0x140E9CA00`): req `squad_id`, `coach_unique_id`, `is_offensive_formation`, `use_count`; resp `gameplayer_list`.
  - **`CMD_USE_MYCLUB_ADAPTABILITY_RATE_ITEM`** (enc `sub_1419772C0`, dec `sub_141977860`) & **`CMD_USE_MYCLUB_MANAGEMENT_ITEM`** (enc `sub_141981F70`, dec `sub_141982510`): req `coach_unique_id`, `use_count`; resp `coach` (`packb`).

### Phase 3: Agents, Scouts, Managers, Loans & Auction House (`PES2018.exe` IDA Pro Hex-Rays Verified)
- **Verified Enums & Ball Rarity Order**:
  - `agent.type` (`sub_140DE8F50` -> `sub_1402BB9F0` @ `0x142FE4268`): `SCOUT`, `TOP`, `SPECIAL`.
  - `agent.skill` (`sub_140DE8E10` -> `sub_1402BA700` @ `0x142FE25A0`, 138 strings): `TOP_POSITION_LARGE_{FW,MF,DF,GK}`, `SPECIAL`, `SPECIAL_TEAM`, `SPECIAL_NATIONALY` (exact Konami typo!), `LEAGUE_*`, `NATION_*`, `POSITION_*`, `AGE_*`, `ABILITY_*`, `STYLE_*`, `STRONGER_FOOT_*`.
  - `rate_table[5]`, `rate_player_num[5]`, `lottery_ball_cnt_list[5]` (`sub_140C92400` @ `unk_142DB5B68 = [4,3,2,1,0]` & `sub_140C93FE0`): wire index `0 = White (<70)`, `1 = Bronze (70-74)`, `2 = Silver (75-79)`, `3 = Gold (80-84)`, `4 = Black (85+)`. `rate_table[5]` sums to **`100000`** (`100.000%`; client divides each entry by `1000` to display `xx.x%` in `Chances of signing`).
  - `auction_state` (`sub_140DE92C0` -> `sub_1402B4AD0` @ `0x142FE3A20`): `AUCTION_USER_STATE_NONE`, `AUCTION_USER_STATE_FINAL_ROUND`, `AUCTION_USER_STATE_BID_PARTICIPATION`, `AUCTION_USER_STATE_HIGHEST_BIDER`, `AUCTION_USER_STATE_NOT_BE_FINAL_ROUND_BID`, `AUCTION_USER_STATE_REJECTED`.
  - `ranking_kind` (`0x1402C1E9A`): `WEEKLY`, `ALL`.
- **Group 3A — Top/Special Agents, Scouts & 2-Step Ball-Spin**:
  - **`CMD_GET_MYCLUB_MARKET_AGENTLIST`** (dec `sub_1418E13C0`, `OnResponse` `0x140E6BBD0`): `market_agent_list` (`list[packb({agent_id, name, name_jp, skill, grade, pes_point, gp, rate: packb({rate_table, rate_player_num}), type, target_level, limit_count, use_count, bgm_id})]`), `market_agent_list_num`.
  - **`CMD_GET_MYCLUB_AGENTLIST`** (dec `sub_1419844F0`, `OnResponse` `0x140E9C3F0`) & **`CMD_GET_MYCLUB_MARKET_SCOUTLIST`** (dec `sub_14191B300`): `agent_list` (`list[packb({agent_id, name, name_jp, skill, grade, count, type, rate, target_level, team_id, nation_id, sell_gp, bgm_id})]`), `agent_list_num`.
  - **`CMD_BUY_MYCLUB_MARKET_AGENT`** (enc `sub_1419A7090`, dec `sub_1419A7690`, `OnResponse` `0x140EA6530`): Step 1 of ball-spin — req `agent_id`, `use_pes_point`; resp `lose_pes_point`, `pes_point`, `gp` (grants +1 owned agent).
  - **`CMD_USE_MYCLUB_AGENT`** (enc `sub_1419DCBC0`, dec `sub_1419DDC40`, `OnResponse` `0x140EB8360`): Step 2 of ball-spin / 1–3 Scout signing — req `agent_list` (`list[packb]`), `agent_list_num`; resp `gameplayer` (`packb` — `default_overall` determines player card ball color: `>=85` Black, `80–84` Gold, `75–79` Silver, `70–74` Bronze, `<70` White), `lottery_ball_cnt_list` (`list[uint]`, **5 elements MUST sum to exactly `100` (`0x64`)** per `sub_140C92340 @ 0x140C923CD` or client skips ball-spin roulette!), `lottery_effect` (`uint`), `agent_bonus_item_list` (`list[packb]`).
  - **`CMD_CHECK_MYCLUB_STORE`** (`0x14255ABF8`): req `pid`; resp `is_enable` (`YES`/`NO`).
  - **`CMD_SELL_MYCLUB_SCOUT`** (enc `sub_14198D5B0`, dec `sub_14198E560`, `OnResponse` `0x140E9E320`): req `agent_list`; resp `gain_gp`, `gp`.
  - **`CMD_GET_MYCLUB_PROCURABLE_GAMEPLAYERLIST`** (enc `sub_141A817F0`, dec `0x141A82161`): req `is_top_agent`, `agent_id`; resp `gameplayer_list` (`list[packb({gameplayer_id, level_limit})]`), `gameplayer_list_num`.
  - **`CMD_GET_MYCLUB_PROCURABLE_GAMEPLAYERLIST_SCOUT`** (dec `sub_141A83A70`, `OnResponse` `0x140EE2770`): req `agent_list`, `agent_list_num`; resp `gameplayer_list`, `gameplayer_list_num`, `rate`.
  - **`CMD_GET_MYCLUB_PROCURABLE_SCOUTLIST_GAMEPLAYER`** (dec `sub_141A97CB0`, `OnResponse` `0x140EE7C40`): req `gameplayer` (`uint`); resp `agent_list`, `agent_list_num`.
  - **`CMD_GET_MYCLUB_IS_FIRST_AGENT_MULTIPLE`** (dec `sub_141A95FF0`): `is_first`; **`CMD_SEND_MYCLUB_LOTTERY_SKIP`** (`0x142558CD8`): `{}`.
- **Group 3B — Sign Managers & Loan Players**:
  - **`CMD_GET_MYCLUB_MARKET_COACHLIST`** (dec `sub_141A7FC30`, `OnResponse` `0x140EE1A00`, converter `sub_140DF0450`): `market_coach_list` (`list[packb({coach_id, gp, pes_point, overall, offensive_main_concept, defensive_main_concept, formation_data: "", is_locked, management, adaptability, adaptability_rate, is_use_variable_formation})]`), `market_coach_list_num`, `now_time`, `end_time`. Note: `formation_data == ""` makes `PES2018.exe` load real formations/tactics from local `Coach.bin` (`sub_1412690B0`).
  - **`CMD_GET_MYCLUB_IS_MARKET_COACH_AVAILABLE`** (enc `sub_1418FCE50`, dec `sub_1418FD390`, `OnResponse` `0x147906EE0`): req `coach_id`; resp `is_get` (`YES`/`NO`).
  - **`CMD_BUY_MYCLUB_MARKET_COACH`** (dec `sub_141A75B40`, `OnResponse` `0x140EDF1B0`): req `coach_id`, `use_pes_point`, `is_coach_texture_use`; resp `gp`, `pes_point`, `coach` (`packb`), `is_first`.
  - **`CMD_GET_MYCLUB_COACH_CONTRACT_NORMA`** (enc `sub_1419A6050`, dec `sub_1419A6590`): req `coach_unique_id`; resp `current_point_*`, `norma_point_*`, `is_contract_end`.
  - **`CMD_GET_MYCLUB_DEFAULT_RENTAL_GAMEPLAYERLIST`** (dec `sub_141A89950`) & **`CMD_GET_MYCLUB_RENTAL_GAMEPLAYERLIST`** (dec `sub_141A8C190`): `rental_gameplayer_list` (`list[packb({gameplayer: packb, gp, pes_point, open_date, close_date})]`), `rental_gameplayer_list_num`.
  - **`CMD_RENT_MYCLUB_GAMEPLAYER`** (enc `sub_141A93CA0`, dec `sub_141A942A0`): req `gameplayer_id`, `use_pes_point`; resp `gp`, `pes_point`.
- **Group 3C — Scout Auction House**:
  - **`CMD_GET_MYCLUB_REFINE_SEARCH_AUCTION_LIST`** (enc `sub_141921460`, dec `sub_141922460`, converter `sub_140DE9170`), **`CMD_GET_MYCLUB_AUCTION_WATCH_LIST`** (dec `sub_14192AEB0`), **`CMD_GET_MYCLUB_AUCTION_REPORT_LIST`** (dec `sub_1419B9340`): `auction_info_list` / `auction_report_list` (`list[packb({product_id, scout_id, grade, agent_skill, agent_skill_team, agent_skill_nation, price_now, bid_num, time_limit, finalround_end_time, auction_state, is_bid_user_max, update_time, is_highest_bider, is_register_watchlist, is_bid})]`), `total_auction_info_list_num` / `total_auction_report_list_num`. Note exact single-`'d'` Konami typo `is_highest_bider`!
  - **`CMD_GET_MYCLUB_AUCTION_SCOUT_DETAIL`** (dec `sub_141925E70`, converter `sub_140DE8FF0`), **`CMD_TENDER_MYCLUB_AUCTION_SCOUT`** (enc `sub_14195C800`, dec `sub_14195CE60`), **`CMD_TENDER_MYCLUB_AUCTION_SCOUT_FINALROUND_RESERVATION`** (enc `sub_1419C8340`, dec `sub_1419C88E0`), **`CMD_TENDER_MYCLUB_AUCTION_SCOUT_FINALROUND_RESERVATION_CANCEL`** (dec `sub_1419CE3F0`): `auction_scout_detail` (`packb` with double-`'d'` `is_highest_bidder`, `price_start`, `auction_start_time`, `auction_end_time`, `finalround_end_time`, `is_reservation`, `second_price`, `third_price`, `my_price`, `reservation_price`), plus `gp` (and `gain_gp` on cancel).
  - **`CMD_WATCH_MYCLUB_AUCTION_SCOUT_DETAIL`** (dec `sub_141937CB0`): `update_auction_scout_detail` (`packb({auction_agent_id, price_now, bid_num, auction_state, is_finished, successful_bid_pid, is_bid_user_max, second_price, third_price, my_price, reservation_price})`).
  - **`CMD_LEAVE_MYCLUB_AUCTION_SCOUT_DETAIL`** (`0x142565348`), **`CMD_ADD/DELETE_MYCLUB_AUCTION_WATCH_LIST`** (`0x142562598`/`0x142563C48`), **`CMD_ADD/DELETE_MYCLUB_AUCTION_WISH_LIST`** (`0x142575F98`/`0x142577238`): `{}`.
  - **`CMD_GET_MYCLUB_AUCTION_WISH_LIST`** (dec `sub_1419B52F0`): `wish_info_list` (`list[packb({wishlist_id, skill, grade, team_id, nation_id, is_exhibited})]`), `total_wish_info_list_num`.
  - **`CMD_GET_MYCLUB_AUCTION_PRICE_RANKING`** (dec `sub_1418EDEA0`): `auction_price_ranking` (`list[packb({product_id, rank, scout_id, grade, skill, team_id, nation_id, price, end_time})]`), `auction_price_ranking_num`.
  - **`CMD_GET_MYCLUB_AUCTION_SCOUT_TENDER_USERINFOLIST`** (dec `sub_1419DB2E0`): `auction_tender_userlist` (`list[packb({pid, npid, xuid, xuid_one, psn_user_id, name})]`), `auction_tender_userlist_num`.
  - **`CMD_GET_MYCLUB_AUCTION_SUCCESSFUL_BID_INFO`** (dec `sub_1418E4E30`): `auction_successful_bid_list` (`list[uint]`), `auction_successful_bid_list_num`, `best_bid_amount_price`, `best_bid_amount_day`, `average_bid_price`.
- **Local CPK Player Database & Exact Lv.30 OVR (`pes18_server/myclub_store/cpk_scanner.py`)**:
  - **`Player.bin`** (192 bytes/record; note SmokePatch X20 `smkdb_sy.cpk` stores `common/etc/pesdb/Player.Bin` with capital `B`): bitfields at `dword[2..10]` unpacked by `PES2018.exe sub_141273490` (`pid = a2[2]`, `nation_id = a2[3] & 0x1FF`, `reg_pos = (a2[9] >> 9) & 0xF`, 24 6-bit abilities `+ 40`), Lv.30 OVR computed by `sub_141B1AC30` using the 20×13 weight table (`0x1425CA280..0x1425CA9B0`) and 100-entry LUT so server-side ball rarity matches client roulette ball color 100%.
  - **`CompetitionEntry.bin`** (12 bytes/record `<I4H`): domestic league IDs (`15=ENG, 16=ITA, 17=SPA, 18=FRA, 19=NET, 20=POR, 21=BRA, 22=ARG, 23=CHL`) take precedence over continental cups (`11/12=UCL`) when mapping club IDs to `LEAGUE_*` Scout skills.

### Phase 4a: myClub VS COM Match Flow (`PES2018.exe` IDA Pro Hex-Rays Verified)
- **Verified Enums**:
  - `cpu_level` (`0x1402B7260`): `VERYEASY` (Beginner), `EASY` (Amateur), `NORMAL` (Regular), `HARD` (Professional), `VERYHARD` (Top Player), `HARDEST` (Superstar), `LEGEND` (Legend).
  - `game_res` (`0x1402B7CB0`): `WIN`, `DRAW`, `LOSE`.
  - `bonus_kind` (`0x1402BBA80`): `TEAM_LEVEL`, `GAME_RANK`, `EVENT`, `SPECIAL_MATCH`, `SQUAD_BONUS`, `ELECTED_MYPLAYER_NUM`.
  - `winner_side` (`0x1402BF740`): `WINNER_HOME`, `WINNER_AWAY`, `WINNER_NONE`.
- **Commands (`handlers/myclub_vscom.py`, `myclub_store/vscom.py`, `MYCLUB_SCHEMA_VERSION = 7`)**:
  - **`CMD_GET_MYCLUB_COM_MATCH_INFO`** (enc `sub_141A79D70`, dec `sub_141A7A343`, `OnResponse` `sub_140EE02B0`): resp `match_stats` (`packb({division, rating, match_num, win_num, lose_num, draw_num, contWin_num, contWinMax_num, goal, lostGoal})`).
  - **`CMD_GET_MYCLUB_VSCOM_OPPONENT`** (enc `sub_141A90A70`, dec `sub_141A91130`, `OnResponse` `sub_140EE5930`): req `is_coach_mode`, `is_team_power_lv`; resp `side` (`HOME`/`AWAY`), `cpu_level`, `team_name`, `team_name_short`, `base_team_id`, `team_data` (`packb` matching squad schema), `pes_pname`, `pid` (**`0xFFFFFFFF` / uint32 `-1` at `0x140EE5A53` & `0x141A92F37`** triggers `PES2018.exe`'s native `Team.bin` real-club loader via `base_team_id`!), `gameplan_data_size`, `gameplan_data`, `coach_adaptability_rate` (`[100000, 0, 0]`), `concept_data`, `team_name_commentary_id`.
  - **`CMD_SET_MYCLUB_VSCOM_GAMERESULT`** (enc `sub_1418CC8D0`, dec `sub_1418CE590`): req `cpu_level`, `gameend_reason`, `winner_side`, `ex_flag`, `pk_flag`, `team` (`list[uint]`: `[home_base_team_id, away_base_team_id]`), `score` (`list[packb({score_1st, score_2nd, score_ex1st, score_ex2nd, score_pk})]`, 2 entries `[HOME, AWAY]`), `gameplayer_played_info_list`, `is_coach_mode`, `past_game_played_pid` (`0` on login flush, user's `pid` on completed matches), `is_interrupt` (`YES` on mid-match disconnect flush); resp `player_data`, `gameend_reason`.
  - **`CMD_GET_MYCLUB_GAME_BONUS`** (enc `sub_1419D0020`, dec `sub_1419D0590`, `OnResponse` `sub_140EB6350`): resp `gain_gp`, `gp` (must be `!= 0` at `0x140EB6474`), `agent` (`packb` post-match free Scout), `special_match_bonus_list`, `squad_bonus_item_list`, `gp_bonus_list` (`list[packb({bonus_kind, bonus_rate})]` where `bonus_rate` is divided by **`100.0f`** at `0x140EB64CE` / `0x141FA1E78`), `gp_bonus_list_num`, `gp_bonus_elected_myplayer_num`, `base_gp`, `game_res`, `match_num`, `new_cpu_level`, `old_cpu_level`, `is_first_win`, `is_cpu_match_ss_trophy`.
  - **`CMD_GET_MYCLUB_SQUAD_BONUS_TARGET_PLAYERLIST`** (enc `sub_14199EB10`, dec `sub_14199F050`): req `compe_id`; resp `gameplayer_id_list`, `gameplayer_id_list_num`, `need_player_num`.
  - **`CMD_GET_MYCLUB_COMMENTARY_INFO`** (dec `sub_141993440`, `OnResponse` `sub_140E9FCC0`): req `match_category`, `team_spirit`, `team_power_level`; resp `team_spirit_prematch`, `team_power_level_prematch`, `total_match_num`, `cont_win_num`, `cont_win_max`, `coach_match_num`, `is_coach_norma_clear`, `coach_extended`, `gameplayer_extended_list`, `is_compe_winner`, `division_num` (13 uints), `division_stats` (`list[packb({division, win_num, lose_num, draw_num, promotion, demotion})]`), `get_player_result` (`list[packb({num, gameplayer_id})]`).
  - **Squad Gameplan Byte Size (`sub_140E7F490` -> `sub_140DE7D20` -> `sub_140DE7C60`)**: `gameplan_data_size` in both `CMD_GET_MYCLUB_SQUADLIST` and `CMD_GET_MYCLUB_SQUAD_GAMEPLAN` MUST be the **raw decoded byte length (`528`)**, NOT the Base64 string length (`704`). Returning `704` triggers `a2 != 528` rejection in `sub_140DE7C60`, causing PES 2018 to discard custom player positions and fall back to default `Coach.bin` slots.
  - **`CMD_SET_MYCLUB_VSCOM_GAMERESULT` Login Flush (`sub_140E63590` @ `0x140E63629`, live-verified)**: on login cleanup calls, client sends `past_game_played_pid = 0`, `is_interrupt = "NO"`, `winner_side = "WINNER_NONE"`, `score = 0-0`, and empty `gameplayer_played_info_list`; on real completed matches, client sends `past_game_played_pid = <user_pid>` and `len(gameplayer_played_info_list) >= 11` (and sets `is_interrupt = "YES"` only when flushing an interrupted match). Server ignores calls with `is_interrupt == "YES"` or no active/real match signals.

### Phase 4b: Post-Match EXP, Stamina, Contract & Manager Norma (`PES2018.exe` IDA Pro Verified)
- **`CMD_GET_MYCLUB_GAMEPLAYER_EXPERIENCE`** (dec `sub_1419D9540`, strings `0x14257FC38..0x14257FD98`): resp `exp_list` (`list[packb({gameplayer_id, exp_match, exp_info_prematch: pack_level_info, exp_info_postmatch: pack_level_info})]`), `exp_list_num`. Note (live-verified): `player_level_need_exp[lvl - 1]` is **per-level step XP** (`DEFAULT_LEVEL_STEP_EXP`), and players already at `level >= level_limit` MUST receive `exp_match = 0` so the client animation does not overflow to `Lv. 31 / 30`.
- **`CMD_GET_MYCLUB_COACH_CONTRACT_NORMA`** (enc `sub_1419A6050`, dec `sub_1419A6590`, strings `0x142576868..0x1425768D8`): req `coach_unique_id`; resp `current_point_division`, `current_point_sim`, `current_point_vscom`, `norma_point_division`, `norma_point_sim`, `norma_point_vscom`, `is_contract_end` (`YES`/`NO`).
- **Player Contract & Stamina**: `contract_term` is in match minutes (`90 = 1 match`, verified at `sub_140DFF600 @ 0x140DFF654` & `sub_140BE4210 @ 0x140BE42C9`); `tiredness` is `uint32` (`sub_1418D9710 @ 0x1418DA0BE`, `0` = full stamina bar). See [docs/MYCLUB_RULES.md](MYCLUB_RULES.md) for all progression formulas & idempotency rules.

### myClub First-Time Onboarding, Intro Movie & Tutorial (`PES2018.exe` IDA Pro Verified Blueprint)
- **7-State `progress_status` Enum** (`sub_1402BD580`, `qword_142FE3818..0x142FE3848`, strings `0x142548038..0x142548110`):
  1. `0`: `PROGRESS_CREATE_TEAM` (`0x142548110`) — triggers the **myClub Intro Movie**, team base/name creation, starter manager selection, and starter loan player pick.
  2. `1`: `PROGRESS_MEMBER_CHANGE` (`0x1425480F8`) — Tutorial Step 1: Squad Management / swapping a player.
  3. `2`: `PROGRESS_CONTRACT_SPECIAL_AGENT` (`0x1425480C8`) — Tutorial Step 2: Free Tutorial Special Agent (`CMD_GET_MYCLUB_MARKET_AGENTLIST` request includes `is_tutorial = "YES"`, string `0x142550580`).
  4. `3`: `PROGRESS_SCOUT_SETTING` (`0x1425480A0`) — Tutorial Step 3: Signing via Scout.
  5. `4`: `PROGRESS_ACHIEVEMENT_LIST` (`0x142548080`) — Tutorial Step 4: Checking myClub Records / Achievements.
  6. `5`: `PROGRESS_INFO_MYCLUB` (`0x142548068`) — Tutorial Step 5: Final tutorial summary info.
  7. `6`: `PROGRESS_CONTINUE_MYCLUB` (`0x142548038`) — Tutorial completed; normal myClub Main Menu.
- **4 Onboarding / Tutorial Commands**:
  - **`CMD_GET_MYCLUB_DEFAULT_COACHLIST`** (`0x14259FBE0`, strings `0x14259F8F0..0x14259FBA8`): resp `default_coach_list` (`list[packb]` identical to `pack_market_coach`), `default_coach_list_num`.
  - **`CMD_CREATE_MYCLUB_TEAM`** (`0x14259EBF8`, strings `0x14259ED10..0x14259EE50`): req `team_name`, `team_name_short`, `base_team_id`, `coach_id`, `rental_gameplayer_id`, `is_check_team_name`, `is_check_team_name_short`, `is_coach_texture_use`, `team_name_commentary_id`, `home_town` (`packb({nation_id, label, name})`); resp `{}`.
  - **`CMD_SEND_MYCLUB_PROGRESS_STATUS`** (`0x1425A45C8`, strings `0x1425A46B8..0x1425A4728`): req `status` (current `PROGRESS_*`); resp `next_status` (next `PROGRESS_*` state).
  - **`CMD_RESET_MYCLUB_TEAM`** (`0x14256AD18`, strings `0x14256AD14..0x14256AE40`): req `pid`; resp `{}` (resets `progress_status` back to `PROGRESS_CREATE_TEAM` to replay the intro movie and tutorial).

### Phase 4c: VS COM Challenge Cup (`COMPEV`, 10 Commands — `PES2018.exe` IDA Pro Verified)
- **Verified Enums**:
  - `compe_mode` (live-verified & `sub_1402B70C0`): PES2018.exe sends **`COM`** for VS COM Challenge Cup (`CMD_JOIN_COMPEV_MODE`, `CMD_GET_COMPEV_MYENTRY_COMPEID`, `CMD_GET_COMPEV_LIST`); also supports `EVENT_COM_COMPE` / `VSCOM_COMPE` aliases (`EVENT_COMPE` for Online Challenge Cup).
  - `compe_kind` (`sub_1402B5750`, `sub_1418C7DD0`, `0..3`): `ONEMATCH`, `KO`, `LEAGUE`, `COMEVENT`.
  - `compe_license` (`sub_1418C7DB0`, `0..4`): `NO_LICENSE`, `UEFA_CHAMPIONS_LEAGUE`, `COPA_BRIDGESTONE_LIBERTADORES`, `COPA_BRIDGESTONE_LIBERTADORES_NEXT`, `OTHER`.
  - `entry_type` (`sub_1418C7DC0`, `0..6`): `NONE`, `PART`, `PERFECT`, `NATIONAL`, `CLUB`, `TEAMSPIRIT`, `TEAMSTRENGTH`, `COACH`.
  - `compe_log.status` (`sub_1418C7E00`): `PROGRESS`, `END`.
  - `compe_log.result` (`sub_1402B5870`, `sub_1418C7DF0`): `NORESULT`, `FINISHWIN`, `FINISHLOSE`.
  - `match_history[].win_lose` (`sub_1418C7F30`): `WIN`, `DRAW`, `LOSE`, `FORFEITEDGAME`, `RESULTRETURNWAIT`.
- **10 `COMPEV` Commands** (`pes18_server/handlers/myclub_compev.py`, `pes18_server/myclub_store/compev.py`, schema `v9`):
  - **`CMD_JOIN_COMPEV_MODE`** (`0x142562908`) / **`CMD_LEAVE_COMPEV_MODE`** (`0x142572BA8`): req `compe_mode`; resp `{}`.
  - **`CMD_GET_COMPEV_MYENTRY_COMPEID`** (dec `sub_141968120`, `OnResponse` `sub_140E93030`): req `compe_mode`; resp `compe_mode`, `compe_id` (`0` if not entered), `compe_cpu_level`.
  - **`CMD_GET_COMPEV_LIST`** (dec `sub_141941E50`, `OnResponse` `sub_140E85140`): req `compe_list_kind`, `compe_mode`; resp `compe_list_kind`, `compe_num`, `compe_list` (`list[packb(compe_info)]`). Active cups returned for `NOW_PLAY`; `OLD_ALL`/`OLD_MY`/`SCHEDULE` return `[]`.
  - **`CMD_GET_COMPEV_INFO`** (dec `sub_141934E40`, `OnResponse` `sub_140E80E00`): req `compe_id`; resp `compe_data` (`packb({compe_info, clear_match_num, clear_win_point, ad_file_name, logo_file_name, event_compe_reward_list: [packb({cleared_count, compe_reward: pack_myclub_present})], event_compe_reward_info, usable_ball_id})`).
  - **`CMD_JOIN_COMPEV`** (`0x142560D58`) / **`CMD_LEAVE_COMPEV`** (`0x142570F18`) / **`CMD_REENTRY_COMPEV`** (`0x142576ED8`): join, abandon, or re-enter a Challenge Cup (re-entry clears `match_history` & resets `status="PROGRESS", result="NORESULT"` while preserving `cleared_count`).
  - **`CMD_GET_COMPEV_MAINMENU_INFO`** (dec `sub_1419665E0`, `OnResponse` `sub_140E92600`): req `target_pid`, `compe_id`; resp `compe_log` (`packb({status, result, match_history: [packb({division_point, enemy_team_id, home_score, away_score, enemy_side, enemy_name, is_finished_match, win_lose, enemy_cpu_level})], cleared_count})`).
  - **`CMD_SYNC_COMPEV_PROGRESS`** (`0x142579448`): req `target_pid`, `room_id`; resp `{}`.
  - **Match Execution Reuse**: VS COM Challenge Cup matches run through `CMD_GET_MYCLUB_VSCOM_OPPONENT` (serving the active cup's scheduled opponent) and `CMD_SET_MYCLUB_VSCOM_GAMERESULT` (atomically advancing `match_history`, evaluating `ONEMATCH`/`KO`/`LEAGUE` completion, and delivering First-Time / Repeat Clear GP rewards to `myclub_inbox` inside the same deduplicated transaction).

### Phase 4d: myClub Divisions (Online 1v1 & SIM), History, Ratings & Rankings (`PES2018.exe` Verified)
- **`CMD_START_MATCHING` (`matching_type` `sub_1402BD700`)**: myClub Divisions sends `matching_type = "MYCLUB_RANK"` with `is_coach_mode = "NO"` (Online 1v1) or `"YES"` (SIM). Server isolates SIM into queue/room `MYCLUB_RANK_SIM` and populates `ml_team_name`, `ml_base_team_id`, and myClub `division`/`rating` in `CMD_WATCH_MATCHING`.
- **`CMD_GET_MYCLUB_DIVISION_INFO`** (`sub_141A7E1FB..0x141A7F089`, `0x14259EB90`): req `is_season_end`; resp `division_info` (`[packb(online_state), packb(sim_state)]`) backed by `myclub_division_seasons` & `myclub_division_matches` (`schema v10`).
- **`CMD_FINISH_MYCLUB_SEASON`** (`0x14259F0A8`): req `is_coach` (`YES`/`NO`); evaluates `D12..D1` `TITLE` (+3 tickets) / `DOUBLE_PROMOTION` (+2) / `PROMOTION` (+1) / `STAY` / `DEMOTION`, atomically adds `CONTRACT_RENEWAL_TICKET` to `myclub_items`, resets to fresh 10-match season; resp `player_extend_ticket_num`.
- **`CMD_GET_MYCLUB_HISTORYLIST`** (`0x142560580..0x142560980`): req `start_index`; resp `myclub_history_list` (`list[packb({date, history_data_kind, history_data_in, history_data_out})]`), `myclub_history_list_num`, `index`, `myclub_history_list_total` (backed by `myclub_economy_ledger`).
- **`CMD_SEND_MYCLUB_MATCH_RATING`** (`0x14256D8F8`): req `rating_list` (`list[packb({gameplayer_id, rating})]`), `opponent_rating_list`, `rating_num`, `opponent_rating_num`; resp `{}` (persisted to `myclub_match_ratings`).
- **HTTP Rankings (`CMD_GET_MYCLUB_RANKING` & `CMD_GET_MYCLUB_RANKING_BYID_CLIENT`)** (`0x1425A1480..0x1425A2068`, `UrlType` `MYCLUB_RANKING` & `MYCLUB_RANKING_BYID`): HTTP POST `/pes18/myclub_rank` & `/pes18/myclub_rank_byid` with `start_index`, `sort`, `order`, `is_coach` (`NO` Online / `YES` SIM), `np_account_id`; JSON response `{msgid, rqid, result, date, total_rank_num, rank_list: [{user, rank, team_id, team_name}]}`.

### Phase 4e: Achievements, Coach & Training Polish, Coin History, Wishlist & MYCLUB Competitions (`PES2018.exe` Verified)
- **`CMD_GET_MYCLUB_ACHIEVEMENTLIST`** (`0x14256B318`) / **`CMD_RECV_MYCLUB_ACHIEVEMENT_BONUS`** (`0x14256E348`) / **`CMD_SEND_MYCLUB_READ_ACHIEVEMENTLIST`** / **`CMD_SET_MYCLUB_ACHIEVEMENT`**: 10 authentic `achievement_category` enums (`PLAY_VSCOM_MATCH`, `JOIN_VSCOM_COMPE`, `PLAY_RANK_MATCH`, `PLAY_RANK_MATCH_COACH`, `GET_PLAYER_BY_TOP_AGENT`, `GET_PLAYER_BY_SPECIAL_AGENT`, `GET_PLAYER_BY_SCOUT`, `GET_COACH`, `EXTEND_PLAYER_CONTRACT`, `RECV_PRESENT`, verified at `0x254447D`), synced dynamically from live SQLite tables + `myclub_achievements` (`schema v11`), with atomic idempotent GP reward claiming.
- **`CMD_UPDATE_MYCLUB_COACH_CONTRACT`** (`0x142550CF8`): req `coach_unique_id`; resp `next_norma`, `contract_term`.
- **`CMD_USE_MYCLUB_SPECIAL_TRAINING_COACH_ITEM`** (`0x1425731B8`): req `gameplayer_id`, `use_item_list`; resp `exp_added`, `exp_info_pre`, `exp_info_post`, `sell_gp`, `contract_gp`, `contract_pes_point`, `traning_result`, `traning_result_num`.
- **`CMD_GET_MYCLUB_INCREASED_COINLIST`** (`0x142568648`): req `start_index`; resp `increased_pes_point_list`, `increased_pes_point_list_num`, `index`, `pes_point_buy`, `pes_point_free`, `increased_coin_list_total`, `use_expiration_date`.
- **`CMD_SET_MYCLUB_WISHLIST_AT_TOP`**: req `wishlist_id`; resp `{}` (bumps `myclub_auction_wish.priority` so promoted scouts sort first).
- **myClub Online Competition (`COMPLG` `compe_mode = "MYCLUB"`)**: auto-seeded `myClub Open Cup` (`MyClub_Open`) & `myClub SIM Championship` (`MyClub_Open_Coach_Mode`) in `competition_store` reusing full Qualifier + Top-16 Playoff brackets.
- **myClub Main Menu Unlock Flags & `LAST 20 RESULTS` (`sub_140EB5020`, `0x14257D7B0..0x14257DA40`)**:
  - `PES2018.exe` has a copy-paste bug in `sub_140EB5020`: `is_free_enable`, `is_pesleague_enable`, and `is_coop_enable` all overwrite the same struct byte `[v86 + 76]` (Friendly Match lock), so all three must be `"YES"` (and `config.json` must include a `lobby_type="MYCLUB"` lobby) to unlock `myClub FRIENDLY MATCH`.
  - `exist_compe` & `exist_compe_joinnable` (`[v86 + 64..65]`) unlock `myClub COMPETITIONS` when active `MYCLUB` competitions exist.
  - `game_result_wdl` packs up to 5 `{team_id, game_result}` structs (`WIN`/`DRAW`/`LOSE`) for the 5 club-emblem shields on `LAST 20 RESULTS`; `com_result_list` packs `{team_id, com_level, oppo_level, game_result}`; `achievement_info` packs `{achievement_num, achievement_total_num, achievement_notice_kind: "NONE"|"PRESENT"}`.
- **Online Challenge Cup (`COMPEV` live wire `compe_mode="EVENT"`)**: canonicalized to `"EVENT_COMPE"`, seeded as cups `5101` (`Online Step-Up Challenge`, `ONEMATCH`) & `5102` (`Online Champions Challenge`, `LEAGUE`) in schema `v12` with pure-Python PNG banners/logos (`compev_banner_5101`..`5102`, `compev_logo_5101`..`5102`) and `exist_online_challenge` / `exist_online_challenge_not_cleared` flags.
- **myClub Store (Coins Shop & Steam MicroTxn — `handlers/myclub_store_shop.py`, `httpd/http_store.py`)**:
  - **Security default (`server.store_purchase_enabled = false`)**: unverified coin purchases are disabled by default. When disabled, `CMD_CHECK_MYCLUB_STORE` returns `is_enable: "NO"`, `CMD_GET_STORE_PRODUCT_LIST` marks items `is_purchasable: "NO"`, `STEAM_ITEM_LIST` returns `item_list: []`, startup/state checks (`CMD_GET_STORE_TRANSACTION_STATE`, `CMD_GET_STEAM_STORE_STATE`, `CMD_ROLLBACK_STORE_TRANSACTION`) still return `NOERR` / `state: "NONE"`, and start/end purchase calls (`CMD_START_STORE_TRANSACTION`, `CMD_END_STORE_TRANSACTION`, `CMD_START_STEAM_STORE`, `CMD_END_STEAM_STORE`) return `ERR_SERVICE_UNAVAILABLE` (`0x14254a3c8`, with schema fields like `orderid: 0` / `transaction_id: 0` intact) without crediting Coins. Set `server.store_purchase_enabled: true` only for trusted local/LAN testing.
  - TCP: `CMD_CHECK_MYCLUB_STORE` (`0x14255ABF8` -> `is_enable: "YES"|"NO"`), `CMD_GET_STORE_PRODUCT_LIST` (`0x1425B9E48`, dec `sub_141B04040` -> 6 Coin packs `101..106`: `100`..`5800` Coins), `CMD_GET_STORE_TRANSACTION_STATE` (`0x1425BA3A4`, dec `sub_141B05950`), `CMD_START_STORE_TRANSACTION` (`0x1425BA6B8` -> `transaction_id`), `CMD_END_STORE_TRANSACTION` (`0x1425B9968` -> atomic/idempotent Coin credit when enabled), `CMD_ROLLBACK_STORE_TRANSACTION` (`0x1425BBCC8`), `CMD_SEND_STORE_TRANSACTION_ERROR_INFO` (`0x1425BAAC8`).
  - HTTP (`CMD_GET_URLLIST` types verified in `sub_1402BEB20`): `STEAM_ITEM_LIST` (`/pes18/steam_item_list`), `STEAM_STORE_START` (`CMD_START_STEAM_STORE` `0x1425BAFE0` -> `orderid`), `STEAM_STORE_END` (`CMD_END_STEAM_STORE` `0x1425BB460` -> atomic Coin credit when enabled), `STEAM_STORE_STATE` (`CMD_GET_STEAM_STORE_STATE` `0x1425BB8D0` -> `state`), `STORELINK` (`CMD_GET_STORELINK` `0x1425AB290` -> `storelinkinfo`).
  - **PC Steamworks Note (`0x14252B560`)**: `PES2018.exe` PC invokes `FCS_Steam::PImpl::OnSteamMicroTxnAuthorizationResponse` and `ActivateGameOverlayToWebPage` via `steam_api64.dll` for checkout; offline/emulated Steam clients without live Valve Overlay callbacks cannot trigger real Steam checkout dialogs even when the server returns `is_enable="YES"` and all 6 Coin packs (use `/admin` to grant Coins directly on private servers).
- **Complete myClub Binary Audit (`PES2018.exe` Patch 1.05.00 — 139 total myClub `CMD_*`)**:
  - **Implemented**: `126` TCP routes (`0` on `noop_ok`) + `7` HTTP routes (`MYCLUB_RANKING*` & `STEAM_STORE*`/`STORELINK`) = **133/136 active commands (`97.8%`, `100%` of single-client myClub)**.
  - **Dead/Unused Enum Strings (0 xrefs, no ScriptBind class)**: `CMD_DELETE_MYCLUB_STAFF` (`0x1422F4158`), `CMD_GET_MYCLUB_FEATURED_AUCTION_SCOUT` (`0x1422F8650`), `CMD_GET_MYCLUB_GAMEPLAYER_NEED_EXPERIENCELIST` (`0x1422F86F0`).
  - **Implemented Onboarding, Opening Movie (`cpk_dat/movie/mc.usm` @ `0x142086770`), Tutorial & Starter Managers (`schema v13..v14`)**:
    - `CMD_RESET_MYCLUB_TEAM` (`0x14256AD18`): resets club to `PROGRESS_CREATE_TEAM` with `0 GP` (preserves myClub Coins).
    - `CMD_GET_MYCLUB_SPECIAL_COACH_DATA_LIST` (`0x142575100..0x142575350`) + `CMD_GET_MYCLUB_DEFAULT_COACHLIST` (`0x14259F750..0x14259FBE0`): registers authentic starter managers **SABATINI** (4-2-3-1), **ARAMBURU** (4-3-3), **FISCHER** (4-3-1-2), **ROLDAN** (3-1-3-3) (`coach_id 900001..900004`, Management `280`, Leadership `68`, Adaptability `65`, exact 1056-byte Base64 `formation_data`, generic silhouette portraits).
    - `CMD_CREATE_MYCLUB_TEAM` (`0x14259EBF8`) + `CMD_SEND_MYCLUB_PROGRESS_STATUS` (`0x1425A45C8`, ctor `sub_141A947A0`): monotonic forward-only progression across `0x142548038..0x142548110` (`PROGRESS_CREATE_TEAM -> PROGRESS_MEMBER_CHANGE -> PROGRESS_CONTRACT_SPECIAL_AGENT -> PROGRESS_SCOUT_SETTING -> PROGRESS_ACHIEVEMENT_LIST -> PROGRESS_INFO_MYCLUB -> PROGRESS_CONTINUE_MYCLUB`).
    - **Tutorial Auto-Progression (`sub_140C594F0` @ `0x140c59535` & `sub_1411312A0` @ `0x141131331`)**: `PES2018.exe` does NOT call `CMD_SEND_MYCLUB_PROGRESS_STATUS` after Special Agent, Scout, or Records; instead it refreshes via `CMD_GET_MYCLUB_USER_INFO`. Server therefore auto-advances `progress_status` atomically inside `CMD_USE_MYCLUB_AGENT` (`SPECIAL` -> `PROGRESS_SCOUT_SETTING`, `SCOUT` -> `PROGRESS_ACHIEVEMENT_LIST`) and `CMD_RECV_MYCLUB_ACHIEVEMENT_BONUS` / `CMD_SEND_MYCLUB_READ_ACHIEVEMENTLIST` (`-> PROGRESS_CONTINUE_MYCLUB`), preventing infinite tutorial loops.
    - Live Daily Login Bonus (`CMD_GET_MYCLUB_LOGIN_BONUS`, 7-day cycle `7,500 GP + 70 Coins`/week -> Inbox) and live Event Feed (`CMD_GET_MYCLUB_EVENT_FEED`).
  - **3 myClub CO-OP Squad Assembly Commands (`pes18_server/handlers/myclub_coop.py`, IDA Pro Verified)**:
    - `CMD_GET_MYCLUB_ALL_COOP_MEMBER_LIST` (`0x1425A86E8`, unpack `sub_141AAB950`, handler `sub_140EEB6C0`, election `sub_140F0DBE0` in `OnlineModeTaskCoopMyClubElectedSquadPlayer.cpp`): req `coop_player_list`; resp `coop_memberlist[{pid, gameplayer_id, parameters}]`, `coop_memberlist_num`. **CRITICAL**: `sub_140F0DBE0` switches strictly on `coop_memberlist_num in {18, 36, 54}` (`18` per human teammate, `1..3` humans) — any other count leaves `max_bucket = 3` and overflows the 54-slot stack buffer `v169` (instant client crash). Do NOT deduplicate across teammates (deduplication is handled client-side in `sub_140F0DBE0`); empty `parameters = ""` tells `sub_140EEB6C0` to load base stats from local DB `sub_141269490`.
    - `CMD_SET_MYCLUB_COOP_MEMBER_LIST` (`0x14257BAE8`, builder `sub_140EB2B70`): called by the host *after* `sub_140F0DBE0` finishes local 18-man election; req `member_list[{pid, gameplayer_id, parameters}]` (`parameters` is literal `"NotImplement"`, must be sanitized to `""`), `member_list_num = 18`; resp `{}`.
    - `CMD_GET_MYCLUB_CONFIRM_COOP_SQUAD` (`0x1425A9850..0x1425A9CC0`, unpack `sub_141AB0FF0`, handler `sub_140EED680`): resp `my_team`, `elected_myplayerlist[{gameplayer_id, overall}]`, `elected_myplayerlist_num`, `all_elected_playerlist[{gameplayer_id, overall}]`. **CRITICAL**: both `sub_140EED680` and `sub_140E6E320` (`CMD_WATCH_COOP_VSCOM_OPPONENT`) unconditionally zero a 40-byte `PlayerParam` buffer and parse `member_list[].parameters` via `sub_140DF7920` (comma-separated **94 decimal integers** matching `sub_141273490`) with **no local-DB fallback** — sending `""` leaves all abilities at 40, position `GK`, and zeroed height/weight (Slenderman). Implemented in `pes18_server/myclub_store/player_params.py`.
  - **0 Stubbed Single-Client Handlers Remaining**:
    - `CMD_GET_MYCLUB_CLOUDMATCH_BONUS` (`0x1425708B0`, `0x256f340..0x256f680`): backed by `myclub_cloud_matches`; settles every 10 Cloud Squad matches into an atomic Inbox GP reward (`1,000 + 300*W + 150*D` GP) with idempotent claim tracking.
    - `CMD_GET_URGENT_ANNOUNCEMENT`: `PES2018.exe` has no separate read-ack command and calls `CMD_GET_URGENT_ANNOUNCEMENT` on every return to the myClub Main Menu; server tracks delivered announcements per account in `myclub_news_reads (pid, announce_id, read_at)` and returns `"read_check": "YES"` once per `(pid, announce_id)`.
- **LiveUpdate Weekly Condition Binary Format (`PlayerWeekly.bin` & `TeamWeekly.bin`)**:
  - Parsed by `sub_1412984F0` from `LiveDataSetFlow` `v123` (`PlayerWeekly.bin` copied at `v123 + 8`, count at `v123 + 0x39EF48`, max `0x4B00` = `19,200` records; `TeamWeekly.bin` at `v123 + 0x381148`, count at `v123 + 0x39EF70`, max `600` records) and queried via `sub_1412AFBB0(player_id)` -> `sub_1412ABFD0` / `sub_1412ABF00`:
    - `PlayerWeekly.bin` record (`12` bytes, little-endian `<III`): `player_id` (`+0`), reserved `0` (`+4`), `condition_code & 7` (`+8`).
    - `TeamWeekly.bin` record (`8` bytes, little-endian `<II`): `team_id` (`+0`), `condition_code & 7` (`+4`).
    - **Condition Rating enum** (verified in `sub_141D1FAE0`, `sub_140BF4620`, `sub_141E06950`): `4 = A` (`ratingUpdate_0`, Green), `3 = B` (`ratingUpdate_1`, Light Green), `2 = C` (`ratingUpdate_2`, Yellow / Neutral), `1 = D` (`ratingUpdate_3`, Orange), `0 = E` (`ratingUpdate_4`, Red), `5 / -1 = ratingUpdate_none`.
  - Implemented in `pes18_server/liveupdate_delta.py`, `store/liveform_store.py`, `admin/admin_liveform_ui.py`, and `httpd/http_liveform.py`.

---

## 11. Online Co-op GameRelay `MODE_CS` (`"SC"`) Channel Modes & Clan Invite Flow (`PES2018.exe` IDA Pro Verified)

- **Exact `MODE_CS` Data Channel Mode Table (`sub_140F590D0` callers + `sub_141C79C10` / `sub_141C79F80` / `sub_141C7A1B0`)**:
  - **Mode `0` (Direct raw — `ch=6`, `sub_140FCC740`)**: C→S sends raw bytes (`sub_141C79F80` `v14==0`); S→C reads raw bytes without 2-byte CS header (`sub_141C79C10` `v14==0`, sets `*out_src = server_node_id 0`).
  - **Mode `0` Lockstep Input Relay (`ch=9`, `sub_140FCCE80` / `sub_140FCE2F0` / `sub_140FCDDA0` / `0x140FD5050` / `0x141DCCE0E`)**: In `MODE_CS`, `*(a1 + 0xB0) == 0` disables local loopback on `SendCh9`, and for 1-pad clients (`*(a1 + 0x50) == 0`) C→S sends raw payload to `server_node_id=0`. On `RecvCh9` (`0x140FCE094` `r13b == 1`), `PES2018.exe` unconditionally strips a **1-byte header `byte[0] = ((src_node_id & 0x1F) << 3) | (extra_bits & 0x07)`** (`0x140FD5050`) and expects its own `src_node_id` echoed back (`0x141DCCE0E`). Server therefore prepends `bytes([(sender.node_id & 0x1F) << 3])` and broadcasts `ch=9` to **all peers including the sender**.
  - **Mode `0` C→S Server Sinks (`ch=11` telemetry `0x141DB96AA`, `ch=13` 3-byte RTT/delay monitor `0x140FCB6B0` / `0x140FCC0C0`)**: ACKed locally by the server; must NOT be forwarded raw to other peers (`ch=11` has no client receiver, and `ch=13` S→C expects a 4-bit quality nibble map rather than the 3-byte C→S `(uint16_be rtt_ms, uint8 delay)` struct).
  - **Mode `1` (Unicast P2P-via-Relay — `ch=14` `Msp`, opened in `sub_140F9FD90`)**: C→S wraps 2-byte CS header (`has_dst=1, dst=peer_id, has_src=0`); S→C requires 2-byte CS header (`has_dst=0, has_src=1, src=sender_id`).
  - **Mode `2` (`ch=10, 12, 15`, `sub_140FCCE80` & `sub_140F9FD90`) & Mode `3` (`ch=7, 8`, `sub_140FC3C50`)**: C→S sends **RAW payload with NO 2-byte CS header** (`sub_141C7A1B0`), while S→C (`sub_141C79C10` `v14 != 0`) **REQUIRES a 2-byte CS header with `has_dst=0, has_src=1, src=sender_id`** (`sub_141C85750`).
  - **`[OPEN-06]` Root Cause #1 (CS Envelope)**: During `TaskMatchSession::CheckConnectionStatus` (`sub_140DDF790`), each client broadcasts `Msp` msg `16` every 1s on `ch=15` (Mode `2`, raw C→S). Relaying `ch=15` without wrapping `build_cs_data_envelope(msg, src_node_id=sender.node_id)` caused receiving clients to discard 100% of `ch=15` broadcasts.
  - **`[OPEN-06]` Root Cause #2 (Lltcp Sub-Channel TX-Unlock Gate)**: In `PES2018.exe` (`sub_141CC68E0` → `sub_141CA9E90` → `sub_141CB65B0`), Lltcp refuses to flush ANY queued outgoing message on `ch=6..15` while `*(ch_obj + 760) == 0`. That byte is set to `1` only inside `sub_141CCA570` when the client receives a MiddlePacket chunk for that channel (even an empty 6-byte chunk carrying only `ack_seq=0`). After `ch=1 SYN|ACK(14/15)`, the client creates `ch_obj` and sends empty `(14, 14, ack=0)` & `(15, 15, ack=0)` chunks; if the server does not reply with empty `(14, 14, ack=0)` / `(15, 15, ack=0)` chunks, BOTH clients deadlock on `"Checking Connection Status."` without ever emitting `CMD_REVISION_CHECK`. Fixed in `pes18_server/gamerelay_cs.py` (`should_send_tx_unlock_ack`) + `gamerelay_server.py` (`_handle_data_channel` + channel state reset on `FIN`/`RST`).
- **Co-op Match Entry & StartGame (`OnlineModeTaskCoopStartGame` `sub_140F0C560`)**:
  - `CMD_SET_GAMERELAY_CHECK_RES` (`handlers/quickmatch_relay.py`) synchronizes checks across both virtual `RoomRecord` and `CoopRoomRecord` (supporting 1-human solo Co-op VS COM as well as 2–6 human Co-op rooms) before pushing `CMD_WATCH_GAMERELAY_CHECK_RES(error_code="NOERR")`.
  - Post-`NOERR` sequence: `CMD_SET_GAMEMEMBER` → `CMD_SET_GAMEMEMBERENV` (response unpacker `0x141A54280`, `{}`) → `CMD_SET_GAMETEAM` → `CMD_GET_MATCHID` → `CMD_GET_COOP_MATCH_DATA` (`0x1425A8EE8`: `match_data_size`, `match_data`).
- **Clan CRUD, Settings, Search, Invite/Entry & Follow Flow (`coop_store.py` + `coop_social_store.py` + `handlers/coop_clans.py`)**:
  - `CMD_GET_CLAN_SETTINGS` (`0x1425AD9E0`) / `CMD_SET_CLAN_SETTINGS` (`0x1425AD508`): both wrap/unpack `clan_basic_settings` (`clan_name`, `owner_info`, `enable_request`, `clan_comment`, `is_banned`); renaming checks uniqueness (`ERR_ALREADYEXISTS`).
  - `CMD_GET_CLAN_INFO` (`0x1425ADE48`) / `CMD_GET_CLAN_LIST` (`0x1425AECA8`): `clan_info` packs `basic_settings`, `clan_members`, `clan_member_num`, `clan_stats_online`, `clan_stats_myclub` (each with `current_division`, `current_rating`, `season_match_stats`, `total_match_stats`, `season_win_count`, `residual_div_first_count`). `CMD_GET_CLAN_LIST` unpacks `search_options` (`clan_name`, `enable_request`, `is_joined_clan`, `start_index`) and returns `clan_list`, `clan_list_num`, `all_list_num`, `start_index`.
  - `CMD_GET_CLAN_SIMPLE_INFO_LIST` (`0x1425AE8B8`, req `owner_pid_list` → `clan_simple_info_list`, `clan_simple_info_list_num`) & `CMD_GET_CLAN_MEMBER_MODE` (`0x1425B21C8`, req `pid` → `clan_members`, `clan_member_num`).
  - `CMD_INVITE_CLAN` (`0x1425B0378`), `CMD_CANCEL_CLAN_INVITE` (`0x1425B3488`), `CMD_ACCEPT_CLAN_INVITE` (`0x1425B2978`), `CMD_ENTRY_CLAN` (`0x1425B0028`), `CMD_CANCEL_CLAN_ENTRY` (`0x1425B3128`), `CMD_ACCEPT_CLAN_ENTRY` (`0x1425B2618`), `CMD_EXPEL_CLAN_MEMBER` (`0x1425B0A18`) (all take `target_pid`, resp `{}`); `CMD_REJECT_CLAN_REQUEST` (`0x1425B2CD8`) & `CMD_CONFIRM_CLAN_REQUEST` (`0x1425B37E8`) unpack `request_list` entries containing `appliciant_user_id`.
  - `CMD_GET_CLAN_REQUEST_LIST` (`0x1425AF8C8`) → `request_info_list`, `request_info_list_num`; `CMD_GET_CLAN_PENDING_LIST` (`0x1425AFD48`) → `pending_info_list`, `pending_info_list_num`. Entry fields (parsed by `0x140E4B3F0` + UI 2×4 dispatch matrix `0x142DB66F8`): `type` (`"JOIN"`=0 / `"INVITE"`=1, registered at `0x1402B4FC0`; `"ENTRY"` parses as invalid `2` and blocks Accept!), `status` (`"PENDING"`=0 → Accept/Reject dialog in `REQUEST_LIST`, `"REQUEST"`=1 → Cancel dialog in `PENDING_LIST`, `"ACCEPT"`=2 / `"REJECT"`=3 → Confirm dialog, registered at `0x1402B5030`), `is_new`, `appliciant_user_id` (exact Konami spelling), `is_coop_beginner`, `is_follow`, `date`, `applicant_clan_name`.
  - `CMD_FOLLOW_USER` (`0x1425B0D78`, req `follow_pid_list`/`unfollow_pid_list`), `CMD_GET_FOLLOW_LIST` (`0x1425B11F0` → `follow_list[{user_id, is_locked, is_coop_beginner, is_clan_member}]`, `follow_list_num`), `CMD_LOCK_FOLLOW_USER` (`0x1425B1608`, req `target_pid`/`is_lock`), `CMD_SET_COOP_REJECT` (`0x1425B1990`) / `CMD_GET_COOP_REJECT_LIST` (`0x1425B1E20`).
  - `CMD_GET_COOP_LEVEL_RESULT` (`0x14254B9C0`, req `match_id` → `coop_level_user_list[]`, verified `status` enum `0x14254B9B0`: `"FINISHED"` for normal completion, settled idempotently once per `match_id`).
  - HTTP `CLAN_RANKING` (`/pes18/clan_rank`) & `CLAN_RANKING_BYID` (`/pes18/clan_rank_byid`, `0x1425AC358..0x1425ACE88`): JSON response `{msgid, rqid, result, date, clan_ranking[{rank, rating, division_change_type, basic_settings, match_stats}], clan_ranking_num, clan_ranking_all_list_num}` backed by SQLite `clan_stats` (`ONLINE` / `MYCLUB`).

## 12. Team Play Lobby (`MULTI` / 11v11 / `MOMLobby`, `PES2018.exe` IDA Pro Verified)

- **Client Flow & Task Classes (`Online/MOMLobby/`, `0x14210F780..0x142342FC0`)**:
  - `OnlineModeTaskMOMLobbyRoomMain` (`sub_140E56450`, `sub_140E56F80`, `sub_140E584E0`, `sub_140E57410`) manages the 22-slot Team Play room.
  - `MOMLobbyCmdGetGamerelay::OnResponse` (`sub_140E939E0`, vtable `0x142287A88`): right after `CMD_CREATEJOIN_ROOM` or `CMD_JOIN_ROOM_NTL`, `MOMLobby` calls `CMD_GET_GAMERELAY` and stores `gamerelay.gamerelay_index` (`room_data+32`), `ip_addr` (`room_data+40`), `port` (`room_data+72`), and `sg_identifier` (`room_data+80`).
  - `MOMLobbyProcessConnectMatchRelay` (`sub_141169960`) and `sub_140E56450` launch `TaskConnectMatchSession(ip_addr, port)` (`sub_140F1A2B0` → `sub_140F19EE0`), which hardcodes `*(_DWORD*)v2 = 2` (`MODE_CS` / `"SC"`) and connects to the UDP GameRelay (`Lltcp`, up to 31 nodes in `gamerelay_server.py`).
  - `sub_140E584E0` requires `sub_140F2D320(match_session) != 0` before accepting `CMD_WATCH_ROOMSTATE` transition to `SETENV` (otherwise aborts with error `34537641`).
  - **Post-match / Abandon 30-second client reconnect cooldown (`0x140E584E0` → `0x140E57E70` → `0x140E56450`)**: `RoomState` enum registered at `0x1402BDFB0` (`0=NA`, `1=WAITING`, `2=SETENV`, `3=GAME`, `4=RESULT`, `5=DISCONWAIT`, `6=RESULTWAIT`, `7=FORFEITEDGAME`, `8=RESULTRETURNWAIT`). Only two call sites construct `TaskConnectMatchSession` (`0x140F1A2B0`): `MOMLobbyProcessConnectMatchRelay` (`0x141169BE0`, initial Create/Join with 0s delay when `WAITING`) and `OnlineModeTaskMOMLobbyRoomMain::sub_140E56450` (`0x140E56744`). When a match finishes or is abandoned (`CMD_SEND_ABNORMALEND`), `PES2018.exe` tears down its `Lltcp` GameRelay session (`SUBCH 0x40` + `CTRL 0x40/0x10`); when `room_state == 1 (WAITING)` with `!IsGameRelayConnected()`, `sub_140E584E0` (`LABEL_37`) hardcodes queueing event `0x1071217` (`sub_140E57E70`, **30,000 ms timer**) followed by `0x107120E` (`sub_140E56450`). Pushing `WAITING` immediately when the last active participant abandons minimizes this client-side cooldown; `_handle_teamplay_abnormalend` also broadcasts `CMD_REQWATCHL_ROOMPLAYERLIST_NTL` (`UPDATE`) so `game_entry_no` (`-1`) and `side` stay in sync.
  - `OnlineModeTaskSyncSelectSideInMulti` (`sub_140E59BF0`, `sub_140E5A800`, `sub_140E5AB80`, `sub_140E5B080`): side selection (`HOME`/`AWAY`/captain) runs over `MatchSession` (`Msp` `CMD_SELECT_SIDE` / `CMD_RESULT_SIDE`, up to `22` slots) and commits finalized sides via `CMD_SET_GAMEMEMBERENV`.
- **Verified Team Play Command Schemas**:
  - `CMD_CREATEJOIN_ROOM` (`sub_1419E8580`, `0x142582D68`): carries `max_players` (`<= 22`), `is_anyplayers`, `is_select_gk`, `vs_com` (`"PL_VS_PL"` / `"PL_VS_COM"`, `0x1425464E8`), `use_original_player`, `is_invite_limit`, `auto_start_num`, `game_rating_limit`. All echoed in `CMD_REQWATCHL_ROOMLIST` (`sub_1419AC6E0`).
  - `CMD_ENTRY_GAME` (`sub_1419EADD0` / `sub_1419EB8C0`): request `{entry, side}` → response `{entryflag, gameNum}`; broadcasts `CMD_WATCH_ENTRY_GAME` (`sub_14194D7A0`).
  - `CMD_GET_ENTRY_GAME` (`sub_1419605D0` / `sub_1419606C0` / `sub_141960E90` / `OnResponse sub_140E90ED0`): response `{entry_count, entrygame[<=22]}` where each element is `packb({pid, entryNum, gameNum})` (distinct from `CMD_ENTRY_GAME`'s `{entryflag, gameNum}`).
  - `CMD_SET_GAMEMEMBERENV` (`sub_141A54130`, `0x142597538`): request `{list_num, envlist[<=22]}` with `{pid, side, sideLeader}` → `{}`.
  - `CMD_GET_POSITION_RATING` (`sub_1418D3060` / `sub_1418D3BD0`, `0x14254D4B8`): req `{target_pid}` → `{pos_rating_list[<=13] of {position, rating, game_count}, total_position_rating, total_position_match_num}`.
  - `CMD_SET_POSITION_RATING` (`sub_14191C380`, `0x14255B868`): req `{position, rating}` → `{}` (13 positions: `position_GK`, `position_CB`, `position_LSB`, `position_RSB`, `position_DMF`, `position_CMF`, `position_LMF`, `position_RMF`, `position_OMF`, `position_LWG`, `position_RWG`, `position_ST`, `position_CF`).
  - `CMD_GET_ROOM_BESTPLAYER` (`sub_14190AB90` / `sub_14190AC80` / `OnResponse sub_140E74B90`, `0x142557F30`): req `{room_id}` → `{position_best_player[13], role_best_player[6]}` of `packb({pid, rating, game_count})`.
  - `CMD_SEND_KICK_REQUEST` (`0x142300778`): kicks target member and blocks rejoin via `ERR_JOINKICKEDROOM` (`0x1422FA6C0`).
  - Match category for Team Play Lobby verdicts (`CMD_WATCH_GAMEADDPOINT`): `"TEAM_FREE_MATCH"` (`0x142546DC8`); `END` and `CMD_LEAVE_GAME` barriers track active entered participants so idle room spectators do not stall match completion or rematch resets.
