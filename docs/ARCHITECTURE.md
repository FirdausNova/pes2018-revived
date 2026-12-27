# Architecture Guide — PES 2018 Revived

A map of the codebase: what each module is for, how a request flows through the server, where new code should go, and the conventions that keep the project maintainable. Pair it with [docs/PROTOCOL.md](PROTOCOL.md) (wire protocol and `PES2018.exe` RE notes), [docs/CONTRIBUTING.md](CONTRIBUTING.md) (workflow, verification, releases), and [docs/MAINTAINABILITY.md](MAINTAINABILITY.md) (size thresholds, refactoring recipes, and automated size guard).

---

## 1. Request Flow

```text
PES2018.exe client
   │  TCP :10000 (NclMio / NclEnhancedMio)   HTTP :80 (GateInfo, Auth, Assets, /admin)   UDP :3478 (STUN)   UDP :15000 (GameRelay)
   ▼                                          ▼                                            ▼                  ▼
tcp_server.py ──► mio.py + crypto.py         http_server.py ──► admin_ui.py               stun_server.py     gamerelay/ (UDP Lltcp)
   │
   ▼
msgpack_codec.py  (bytes ⇄ dict)
   │
   ▼
handlers/__init__.py  CommandDispatcher.dispatch()   (msgid → handler via _routes, 344 routes)
   │
   ▼
handlers/<domain>.py  _cmd_*()  ──►  database.py / *_store.py (SQLite & in-memory stores)
   │
   ▼
response dict ──► msgpack ──► frame ──► client            (+ optional server push, rqid=0)
```

Key ideas:

- **Request/response:** every request has a `msgid` (command name) and `rqid`. `dispatch()` fills `msgid`, `rqid` and `result` in the reply if a handler does not.
- **Push:** the server can send messages with `rqid=0` (room list updates, chat relay, matchmaking finish, competition player counts, match verdict). Handlers do this through `_push_to_pid` and the `_broadcast_*` helpers in `handlers/room.py` (with bounded per-session push queues).
- **Unknown commands** are logged as warnings and answered with `RESULT_OK`, so a missing command never kills the client. Watch the log for `Unhandled command`.

---

## 2. Module Map

### Entry points

| File | Responsibility |
|---|---|
| `run_server.py` | Launcher. Builds `Database`, `CommandDispatcher`, and the TCP/HTTP/STUN/GameRelay servers, handles Ctrl+C |
| `config.example.json` | Sample server config (copy to gitignored `config.json` for local host, ports, `pes_game_dir`, and lobby definitions) |
| `tools/bot_opponent.py` | Test client (`simulate` and `host` modes) for lobby/room verification without a second PC |
| `tools/build_liveupdate_cpk.py` | CLI builder for PES 2018 LiveUpdate CPKs (`LIVE00000000`, 14 root `.bin` + `version_wu.bin`) and 3,080-byte `DpFileList.bin` |
| `tools/install_patch.py` | Universal license/DLC CPK installer & HTTP sync tool (`install`, `make-manifest`, `uninstall`) with automatic `DpFileList.bin` backup |
| `tools/check_sizes.py` | Automated size audit ratchet against `tools/size_baseline.json` (`--strict`, `--update-baseline`) |
| `tools/backfill_steam_ids.py` | Atomic SQLite backup + safe backfill CLI for unambiguous single-account `accounts.steam_id` values |

### Transport, protocol & web UI (no game rules)

| File | Responsibility |
|---|---|
| `pes18_server/tcp_server.py` | Asyncio TCP gate server (port 10000). Connection loop, frame assembly, dispatch, push delivery |
| `pes18_server/httpd/http_server.py` | Asyncio HTTP server: `GateInfo.php`, `CMD_AUTH_STEAM`, `/avatar`, `/flow` (`CMD_GET_DLC_FILELIST`), `/division_rank*`, `/rank*`, `/banner`, `/logo`, `/adfile`, `/info/`, `/health`, plus `/` & `/downloads` (portal) and `/dlc/<file>` (chunked streaming) |
| `pes18_server/httpd/http_portal.py` | `PortalHttpHandlersMixin`: public player portal (`GET /`, `GET /downloads`) and 1 MB chunked disk streaming for `GET/HEAD /dlc/<file>` |
| `pes18_server/httpd/http_web_api.py` | `WebApiHttpMixin`: `/api/web/v1/*` JSON endpoints (Bearer-only auth, CORS allowlist, HTTPS proxy enforcement, per-endpoint rate limits) |
| `pes18_server/webapi/web_security.py` | Proxy-aware client IP resolution, HTTPS check, exact CORS matching, and multi-bucket sliding-window rate limiter for `/api/web/v1/*` |
| `pes18_server/webapi/web_api_public.py` | Public `/api/web/v1/*` payload builders (`status`, `launcher`, `modes`, `changelog`) |
| `pes18_server/webapi/web_api_player.py` | Authenticated `/api/web/v1/me/*` payload builders (`profile`, `stats`) |
| `pes18_server/portal_ui.py` | HTML renderer for the public Player Portal (server status, `hosts` guide, active LiveUpdate status, optional license patch manifest downloads) |
| `pes18_server/store/dlc_store.py` | LiveUpdate CPK hosting store (`dlc/liveupdate.json`, `patch_manifest.json` reader, safe `/dlc/` path resolution, MD5/SHA-256 verification) |
| `pes18_server/cpk.py` | Pure-Python CRIWARE CPK v7.14 reader/writer (`@UTF`, `TOC `, `ETOC`) and 3,080-byte `DpFileList.bin` codec |
| `pes18_server/httpd/http_admin.py` | `AdminHttpHandlersMixin`: `/admin` routes for session management, LiveUpdate CPK upload/toggle/delete, custom Online Information / Privacy Policy CRUD, custom cup CRUD, banner/logo upload, and `[Test Only]` Playoff start/reset |
| `pes18_server/httpd/http_admin_myclub.py` | `AdminMyClubHttpMixin`: `/admin/myclub/*` routes for Special Agent CRUD, atomic GP/Coins Top-Up, local CPK rescan, and JSON search/preview endpoints |
| `pes18_server/admin/admin_ui.py` | HTML page layout, styles, Custom Cup Editor form & JS for `/admin` |
| `pes18_server/admin/admin_myclub_ui.py` | HTML panel renderer for the `/admin` visual myClub Special Agent Editor (league checkboxes, club/player pickers, live preview, GP/Coins Top-Up) |
| `pes18_server/admin/admin_myclub_js.py` | Client-side JavaScript for `/admin` club/player search pickers, chip tags, and live pool/odds preview |
| `pes18_server/admin/admin_cup_ui.py` | Row renderers for `/admin` accounts, cup table, PNG asset uploaders, and `[Test Only]` Playoff controls |
| `pes18_server/admin/admin_info_ui.py` | HTML/JS renderer for the `/admin` Custom Online Information (News) and Privacy Policy (`EULA_PES`) editor |
| `pes18_server/stun_server.py` | RFC 5389 UDP STUN binding responses (port 3478) |
| `pes18_server/gamerelay/` | Modular asyncio UDP GameRelay (`SC` / `Lltcp` `MODE_CS`) package (port 15000): `constants.py`, `crypto.py` (RC4/RC4-CBC/RFC 1071/outer envelope), `packets.py` (Middle/Inner Lltcp chunks, `ch=5` roster, 2B CS envelopes, Msp sniffer), `cs_routing.py` (Mode 0/1/2/3 & `ch=9` lockstep routing, TX-unlock), `state.py` (per-peer/channel reliable seq & RETX), `control.py` (`ch=0`/`ch=1`), `peers.py` (registry, handshake, roster push, delivery), `protocol.py` (`_GameRelayProtocol` & `Pes18GameRelayServer`). Re-exported via `gamerelay_server.py` & `gamerelay_cs.py` shims |
| `pes18_server/mio.py` | `NclMio` / `NclEnhancedMio` framing, bounded reassembly, capped zlib decompression |
| `pes18_server/crypto.py` | `NclMio` XOR, word-swapped Blowfish ECB, cross-platform `NclCryptAes` facade (`auto` / `win32` / `pure`) |
| `pes18_server/aes_win32.py` | Windows CNG `bcrypt.dll` AES-CBC fast path (loaded only on `win32`) |
| `pes18_server/aes_pure.py` | Pure-Python FIPS-197 AES-128/192/256 CBC backend (with optional `cryptography` acceleration) for Linux/macOS/CI |
| `pes18_server/msgpack_codec.py` | Pure-Python MessagePack encoder/decoder matching the game's serializer |
| `pes18_server/config.py` | `ServerConfig` loader and protocol constants verified against `PES2018.exe` |
| `pes18_server/team_data.py` | Static catalog of 478 official PES 2018 Data Pack 4.00 clubs & national teams (`TEAM_A`–`TEAM_E`, `division_point`) |

### Command handling (`pes18_server/handlers/`)

| File | Mixin | Owns |
|---|---|---|
| `__init__.py` | `CommandDispatcher` | Composes all mixins, owns the `_routes` table (344 routes), `dispatch()`, `cleanup_session()` |
| `session.py` | — | `ClientSession` dataclass (per-connection state, bounded push queue) |
| `gate.py` | `GateHandlersMixin` | Server list/version/time/env, URL list (`BANNER`, `LOGO`, `ADFILE`, rankings, etc.), challenge code, login + FIFO `ACCOUNT -> MENU` handoff, maintenance, news, DLC, store, heartbeat, log, disconnect, `_cmd_noop_ok` |
| `player.py` | `PlayerHandlersMixin` | Player list/create/select, profile, avatar, language, GP achievements, match reject list, SQLite game plan save/load (`CMD_SET_GAMEPLAN` / `CMD_GET_GAMEPLAN`) |
| `lobby.py` | `LobbyHandlersMixin` | Lobby list/info/join/leave, block list/join/leave |
| `room_push.py` | `RoomPushMixin` | Room/player WatchList serializers (`_pack_room_*`) and bounded per-session push/broadcast helpers (`_push_to_pid`, `_broadcast_*`) |
| `room.py` | `RoomHandlersMixin` | Room create/join/leave, WatchList queries, room options (`CMD_SET_ROOM_OPTION`), text chat relay |
| `match.py` | `MatchHandlersMixin` | Entry game, game members/team/phase, P2P notices, NTL endpoint exchange, `CMD_GET_GAME_TEAM_LIST`, player parameters |
| `teamplay.py` | `TeamPlayHandlersMixin` | Team Play Lobby (11v11 / `MULTI` / `MOMLobby`): `CMD_GET_ENTRY_GAME`, `CMD_SET_GAMEMEMBERENV`, `CMD_GET_ROOM_BESTPLAYER`, `CMD_SET/GET_POSITION_RATING`, `CMD_SEND_KICK_REQUEST`, mid-match `ABNORMALEND` recovery |
| `quickmatch.py` | `QuickMatchHandlersMixin` | Quick Match / `OC_RANK` / `COMPE` / `PES_LEAGUE` options and matching queues (`CMD_START_MATCHING`, `CMD_CANCEL_MATCHING`) |
| `quickmatch_relay.py` | `QuickMatchRelayHandlersMixin` | GameRelay (`P2P` vs `SC`) endpoint negotiation (`CMD_GET_GAMERELAY`, `CMD_SET_GAMERELAY_CHECK_RES`, `CMD_SEND_MATCHING_RESULT`) |
| `divisions.py` | `DivisionsHandlersMixin` | Online Divisions season info, point tables, season finish (`CMD_GET_DIVISION_*`, `CMD_FINISH_SEASON`) |
| `competition.py` | `CompetitionHandlersMixin` | Online Competitions (`COMPLG` catalog, detail, join/leave, team registration, live player/matchlist watches) |
| `competition_rankings.py` | `CompetitionRankingsHandlersMixin` | Online Competition qualifier standings (`PRE_RESULTS`), player history (`MYRESULTS`), team/goal/assist rankings |
| `competition_playoff.py` | `CompetitionPlayoffHandlersMixin` | Online Competition Knockout / Playoff bracket queries (`CMD_GET_COMPLG_TOURNAMENT`, `PLAYOFF_RESULTS`, `PLAYOFF_MATCH_NTL`, `PLAYOFF_PLAY_OK`, `COMMENDATION_DATA`) and `CMD_WATCH_COMPLG_*` server pushes |
| `pesleague.py` | `PesLeagueHandlersMixin` | PES LEAGUE mode entry/exit, main menu info, competition catalog/details, overview, participation right, team list, join/leave |
| `pesleague_stats.py` | `PesLeagueStatsHandlersMixin` | PES LEAGUE 1v1 menu state, rankings (`RANKING` / `RANKING_BYID`), results, rewards, ad file, queue-key resolution & verdict recording |
| `coop_rooms.py` | `CoopRoomsHandlersMixin` | Online Co-op room lifecycle, settings, and member WatchList pushes |
| `coop_clans.py` | `CoopClansHandlersMixin` | Online Co-op main menu, profile, clan CRUD, settings/search/requests, match data, and Co-op level progression |
| `coop_social.py` | `CoopSocialHandlersMixin` | Online Co-op Follow/Lock & Reject lists (`CMD_FOLLOW_USER`, `CMD_GET_FOLLOW_LIST`, `CMD_LOCK_FOLLOW_USER`, `CMD_SET/GET_COOP_REJECT*`) |
| `coop_matching.py` | `CoopMatchingHandlersMixin` | Online Co-op Casual Match group matching (`CMD_START_COOP_GROUP_MATCHING`) and VS COM opponent assignment |
| `myclub.py` | `MyClubHandlersMixin` | myClub Phase 1 entry handlers (`SERVER_ENV`, `USER_INFO`, `GAMEPLAYERLIST`, `COACHLIST`, `SQUADLIST`, catalogs, VS COM result sync) |
| `myclub_menu.py` | `MyClubMenuHandlersMixin` | myClub Main Menu, Divisions (`D12`, 10-match season), Squad Gameplan, Login/Cloud bonuses, and Event Feed |
| `myclub_inbox.py` | `MyClubInboxHandlersMixin` | myClub Inbox (`PRESENTLIST` / `RECV_MYCLUB_PRESENT` atomic claim), Achievements, Squad Save (`GAMEPLAN`/`GAMEPLAYER`/`NAME`), and auxiliary menu/squad queries |
| `myclub_actions.py` | `MyClubActionsHandlersMixin` | myClub Phase 2 contracts (`EXTEND_*`), player/coach release (`SELL_*`), Lock/Unlock (`PROTECTED_*`), jersey numbers, Squad CRUD (`CREATE`/`COPY`/`DELETE`/`MAIN_SQUAD`/`COACH`), slot expansion & team settings |
| `myclub_training.py` | `MyClubTrainingHandlersMixin` | myClub Phase 2 EXP trainers (`GET`/`CREATE`/`USE_MYCLUB_STAFF`), stamina recovery (`USE_MYCLUB_ITEM_RECOVERY`), tactical training & coach adaptability/management boosts |
| `myclub_agents.py` | `MyClubAgentsHandlersMixin` | myClub Phase 3 Top/Special Agents (2-step Buy + Ball-Spin Roulette), Scouts, Simulator, Procurable Targets & `CMD_CHECK_MYCLUB_STORE` |
| `myclub_managers.py` | `MyClubManagersHandlersMixin` | myClub Phase 3 Manager Market (`MARKET_COACHLIST`/`BUY_MARKET_COACH`/`CONTRACT_NORMA`) & Loan Players (`RENTAL_GAMEPLAYERLIST`/`RENT`) |
| `myclub_auctions.py` | `MyClubAuctionsHandlersMixin` | myClub Phase 3 Scout Auction House (search, detail, live watch, bidding/outbid refunds, final-round reservations, watch/wish lists, rankings & reports) |
| `myclub_vscom.py` | `MyClubVscomHandlersMixin` | myClub Phase 4a VS COM matches (`COM_MATCH_INFO`, `VSCOM_OPPONENT`, `VSCOM_GAMERESULT`, `GAME_BONUS`, `SQUAD_BONUS_TARGET_PLAYERLIST`, `COMMENTARY_INFO`) |
| `myclub_compev.py` | `MyClubCompevHandlersMixin` | myClub Phase 4c VS COM Challenge Cup (10 `COMPEV` commands: mode/list/info/join/leave/reentry/mainmenu/sync) |
| `myclub_divisions.py` | `MyClubDivisionsHandlersMixin` | myClub Phase 4d Divisions (Online 1v1 & SIM state/verdict), Economy History (`HISTORYLIST`), and Match Ratings |
| `myclub_polish.py` | `MyClubPolishHandlersMixin` | myClub Phase 4e Achievements (`RECV`/`READ`/`SET`), Coach Contract Update, Special Training Item, Coin History & Wishlist Top |
| `results.py` | `ResultsHandlersMixin` | Score/foul tracking, post-match verdict builder (`CMD_WATCH_GAMEADDPOINT`), Elo/Division/Competition/PES LEAGUE standings updates, match history (`CMD_GET_GAMERESULTS`), analytics & abnormal-end telemetry |

### Data layer

| File | Responsibility |
|---|---|
| `pes18_server/models.py` | Dataclasses: `AccountRecord`, `PlayerRecord`, `MatchRecord`, `RoomRecord` |
| `pes18_server/database.py` | `Database` class composing store mixins + core SQLite DDL (`accounts`, `players`, `account_bindings`, `player_gameplans`) |
| `pes18_server/store/account_store.py` | `AccountStoreMixin`. Accounts, login bindings / account switching, player profiles, avatars, GP/achievements, and saved game plans |
| `pes18_server/steam_id.py` | `SteamLinkStoreMixin` & `LoginIpLeaseTracker`. SteamID64 15-hex / 17-dec parsing, safe non-overwrite linkage, admin unlink/relink, and unambiguous backfill |
| `pes18_server/store/web_auth_store.py` | `WebAuthStoreMixin`. SQLite `web_login_codes` (60s single-use SHA-256) and `web_sessions` (1-hour Bearer-only SHA-256) |
| `pes18_server/store/match_store.py` | `MatchStoreMixin`. `matches` table, Elo (`compute_elo`), atomic match recording & history queries |
| `pes18_server/store/division_store.py` | `DivisionStoreMixin`. `division_seasons` table, promotion/relegation rules, and HTTP leaderboard queries |
| `pes18_server/competition_store/` | `CompetitionStoreMixin` package (`constants.py`, `schema.py`, `catalog.py`, `assets.py`, `standings.py`, `playoff.py`). `competitions`, `comp_entries`, `comp_matches`, `comp_assets`, `comp_playoffs` tables; rolling `< 99:59` windows; Top-16 knockout bracket engine with BYE cascade; custom cup CRUD; extensionless asset filename migration; `NO_LICENSE` override for custom logos |
| `pes18_server/pesleague_store/` | `PesLeagueStoreMixin` package (`schema.py`, `catalog.py`, `standings.py`). `pesleague_competitions`, `pesleague_entries`, `pesleague_profiles` tables; seeded 1v1 events; dynamic default PNG banner generation; points/W-D-L/goal-diff rankings |
| `pes18_server/store/coop_store.py` | `CoopStoreMixin`. SQLite `coop_profiles` / `coop_clans` + in-memory Co-op rooms & Casual Match groups |
| `pes18_server/store/coop_social_store.py` | `CoopSocialStoreMixin`. SQLite Clan join/invite requests, follow/lock lists, and Co-op reject lists |
| `pes18_server/store/coop_stats_store.py` | `CoopStatsStoreMixin`. SQLite Clan division/rating stats (`ONLINE`/`MYCLUB`), HTTP `CLAN_RANKING`, and idempotent Co-op Level XP |
| `pes18_server/store/teamplay_store.py` | `TeamPlayStoreMixin`. SQLite `player_position_ratings` (13 position slots + 6 role best-player buckets for Team Play Lobby 11v11) |
| `pes18_server/store/info_store.py` | `InfoStoreMixin`. SQLite `online_announcements` & `eula_documents` for custom in-game News and Privacy Policy / EULA text |
| `pes18_server/myclub_store/` | `MyClubStoreMixin` package (`constants.py`, `schema.py`, `schema_ddl.py`, `economy.py`, `squad.py`, `actions.py`, `training.py`, `agents.py`, `auctions.py`, `auction_lists.py`, `custom_agents.py`, `vscom.py`, `progression.py`, `compev.py`, `compev_banners.py`, `divisions.py`, `achievements.py`, `recruit_pool.py`, `recruit_serializers.py`, `cpk_scanner.py`, `recruit_catalog.py`, `serializers.py`). Versioned SQLite schema (`myclub_schema_version` v11), transactional GP/Coins ledger & inbox, deterministic 22-player starter roster, contracts, releases, EXP trainers, Agents/Scouts/Managers/Loans/Auctions, custom Special Agents, VS COM state/ladder/bonuses, atomic post-match progression + `myclub_match_dedup` idempotency, VS COM Challenge Cup (`COMPEV`) catalog/entries/rewards + PNG banners, myClub Divisions (Online 1v1 & SIM) seasons/matches/ratings/rankings, live Achievements/Records & coach/training/wishlist polish, and optional runtime SmokePatch/DP4 CPK scanner |
| `pes18_server/store/room_store.py` | `RoomStoreMixin`. **In-memory** lobby membership, active rooms, NTL endpoints |

### Persistent vs. transient state

| State | Where | Survives restart? |
|---|---|---|
| Accounts, players, bindings, saved game plans | SQLite (`database.py`) | Yes |
| Match history, Elo, streaks | SQLite (`match_store.py`) | Yes |
| Online Division seasons & points | SQLite (`division_store.py`) | Yes |
| Competition catalog, entries, match results, playoff brackets & custom PNG banners/logos | SQLite (`competition_store/`) | Yes |
| PES LEAGUE competitions, entries, points, W/D/L & profiles | SQLite (`pesleague_store/`) | Yes |
| Co-op player profiles, clans, social & stats | SQLite (`coop_store.py`, `coop_social_store.py`, `coop_stats_store.py`) | Yes |
| Team Play Lobby 11v11 per-position ratings | SQLite (`teamplay_store.py`) | Yes |
| Custom Online Information news & Privacy Policy / EULA text | SQLite (`info_store.py`) | Yes |
| myClub profiles, GP/Coins ledger, owned player/coach IDs, squads & inbox | SQLite (`myclub_store/`) | Yes |
| Lobby membership, rooms, NTL endpoints, matchmaking queues, competition countdown windows, GameRelay peers | Memory (`room_store.py`, `competition_store/`, `coop_store.py`, `gamerelay/`) | No |
| Per-connection session | `ClientSession` | No |

---

## 3. Dependency Rules

```text
run_server.py
   └─► transport (tcp/http/stun/gamerelay) ─► handlers ─► database ─► models
                   │                             │
                   └─► mio / crypto / msgpack / config / team_data   (leaf modules)
```

1. **Lower layers never import upper layers.** `models.py`, `crypto.py`, `mio.py`, `msgpack_codec.py`, `config.py`, `team_data.py` import nothing from handlers or servers.
2. **Handlers do not touch sockets.** They take a request dict and return a response dict. Pushes go through the helper in `room.py`.
3. **Servers do not contain game rules.** `tcp_server.py` and `http_server.py` call the dispatcher and the database, nothing more.
4. **Handler mixins share state through `self`** (`self.db`, `self.cfg`, `self._active_sessions`). Document cross-mixin calls in the mixin's docstring.

---

## 4. Where New Code Goes

| I want to add... | Put it in |
|---|---|
| A new `CMD_*` for login, URL list, news, server info | `handlers/gate.py` |
| A new `CMD_*` for profile, avatar, game plan, achievements | `handlers/player.py` |
| A new `CMD_*` for lobby or block navigation | `handlers/lobby.py` |
| A new `CMD_*` for rooms, chat, or WatchList pushes | `handlers/room.py` |
| A new `CMD_*` for match start, P2P, phases, teams | `handlers/match.py` |
| A new `CMD_*` for Online Competitions (`COMPLG`) | `handlers/competition.py` + `competition_store/` |
| A new `CMD_*` for scores, verdicts, or match history | `handlers/results.py` |
| A whole new feature (PES LEAGUE, myClub, Team Play 11v11) | A new `handlers/<feature>.py` mixin, plus a `*_store.py` mixin if it needs persistence |
| A new SQLite table | A new `*_store.py` mixin with its own `_init_*_schema()`, called from `Database.__init__` |
| A new HTTP endpoint or `/admin` control | `httpd/http_server.py` (route tables) + `admin/admin_ui.py` (HTML rendering) |
| A new constant verified from the binary | `config.py`, with the virtual address in a comment |

### Recipe: add a new command

1. Find the request/response field names in `PES2018.exe` (via IDA Pro / REA) and note the address in the handler's docstring or comment.
2. Add `def _cmd_xxx(self, session, req) -> dict` to the right mixin.
3. Register it in `_routes` in `handlers/__init__.py`: `"CMD_XXX": self._cmd_xxx`.
4. Add or extend a test (and update the baseline route count in `tests/test_routes.py`).
5. Run `python -m compileall -q pes18_server run_server.py tests tools`, `python -m unittest discover -s tests -v`, and `python tools\check_sizes.py --strict`, then verify live if it touches room/match/competition UI flow.
6. Update `docs/PROTOCOL.md`, `docs/MILESTONES.md`, and `docs/ISSUES.md`.
7. Commit with a focused message (`feat(<area>): ...` / `fix(<area>): ...`).

Never leave a command as an unregistered stub in production. Either implement it or map it to `_cmd_noop_ok` on purpose.

---

## 5. Size Budget

| Item | Target | Hard limit | Action when exceeded |
|---|---:|---:|---|
| Source module | ≤ 300 lines | ~400 | Split by domain (note: `handlers/competition.py` / `gamerelay_server.py` are remaining candidates for sub-module splitting as features grow) |
| Test file | ≤ 300 lines | ~500 | Split by area |
| Function | ≤ 50 lines | ~80 | Extract helpers (route/schema tables are exceptions) |
| Mixin | One domain | — | If its docstring needs "and" twice, split it |

Audit command (see [docs/MAINTAINABILITY.md](MAINTAINABILITY.md) for full thresholds and refactor recipes):

```powershell
python tools\check_sizes.py --strict
```

---

## 6. Conventions

- **Python 3.10+, stdlib only.** Do not add third-party dependencies without a strong reason.
- **Type hints** on all function signatures, `from __future__ import annotations` at the top of each module.
- **Naming:** handlers are `_cmd_<command_lowercase>`, store methods are verbs (`create_room`, `record_match_result`), constants are `UPPER_SNAKE`.
- **Logging:** `logging.getLogger("pes18.<area>")`. `INFO` for command traffic, `WARNING` for unhandled or unexpected input, `DEBUG` for payload dumps.
- **RE provenance:** every protocol constant or field layout that came from `PES2018.exe` gets its virtual address or `sub_` name in a comment, so it can be re-verified.
- **No logic changes during a move.** Refactor commits and behavior commits stay separate.
- **Persist only what must survive a restart.** Everything else stays in memory.

### Commit messages

```text
feat(area): ...       new behavior              fix(area): ...    bug fix
refactor(area): ...   no behavior change        test: ...         tests only
docs: ...             documentation only        chore: ...        tooling, ignore files
```

---

## 7. Testing Strategy

| Level | What it covers | Where |
|---|---|---|
| Unit | Crypto, MessagePack, MIO framing, GameRelay Lltcp | `tests/test_crypto_codec.py`, `tests/test_gamerelay.py` |
| Route smoke | Every registered route is callable, route count unchanged (241) | `tests/test_routes.py` |
| Memory hygiene | Bounded MIO/push buffers, stalled HTTP connection reaping, CNG handle safety | `tests/test_memory_hygiene.py` |
| Integration (in-process) | Real TCP/HTTP/UDP servers on temp ports and a temp database (65 tests total across 18 files) | `tests/test_servers.py`, `tests/test_accounts.py`, `tests/test_lobby_room.py`, `tests/test_match.py`, `tests/test_quickmatch.py`, `tests/test_divisions.py`, `tests/test_competition.py`, `tests/test_competition_admin.py`, `tests/test_competition_playoff.py`, `tests/test_pesleague.py`, `tests/test_coop.py`, `tests/test_dlc.py`, `tests/test_portal.py`, `tests/test_myclub.py` |
| Bot | Two simulated clients through a full lobby → room → entry flow | `tools/bot_opponent.py simulate` |
| Live | Real `PES2018.exe` clients, full match / mode walkthrough | Manual, before tagging a release |

Run:

```powershell
python -m compileall -q pes18_server run_server.py tests tools
python -m unittest discover -s tests -v
python tools\check_sizes.py --strict
python tools\bot_opponent.py simulate
```

---

## 8. Troubleshooting Checklist

| Symptom | Check first |
|---|---|
| Client cannot reach the server | `hosts` file entries for the 8 Konami domains, `public_host` in `config.json`, firewall for TCP 10000 / HTTP / UDP 3478 / UDP 15000 |
| Port 80 fails to bind | Needs an Administrator terminal on Windows, or use `--http-port 8080` |
| Client hangs after a command | Look for `Unhandled command` in the log, then add the handler or `noop_ok` route |
| Room list or chat does not update | Push path: `_push_to_pid`, `_broadcast_*`, `list_type` (`ADD`/`UPDATE`/`DEL` only in PES 2018), peer still in `_active_sessions` |
| Two same-PC clients collide on one account | FIFO `ACCOUNT -> MENU` lease queue in `handlers/gate.py` |
| Custom competition banner/logo stuck on spinner | Ensure `filename` has **no `.`, `/`, or `\`** (`PES2018.exe` AFP `sub_1400C83E0` truncates at `.`) and PNG size ≤ 256 KB |
| Competition `Time Left` frozen at `99:59` | `compe_end_time - now` must be `< 6000s` (100 min) per `sub_140C36A50` |
| Match ends without a result | `CMD_CHANGE_GAMEPHASE phase="END"` / `CMD_WATCH_GAMEADDPOINT` verdict push, `match_store.record_match_result` |

---

## 9. Known Limitations

- **Pure-Python AES speed on non-Windows:** on Linux/macOS without the optional `cryptography` package, `pes18_server/aes_pure.py` runs pure-Python FIPS-197 AES-256-CBC (zero dependencies, fast enough for TCP MIO control messages). Installing `cryptography` enables C-accelerated AES automatically on non-Windows hosts; Windows always uses built-in CNG `bcrypt.dll` (`aes_win32.py`).
- **Room & queue state is in memory:** a restart drops active lobbies, rooms, matchmaking queues, and GameRelay sessions (clients simply reconnect; SQLite catalog, accounts, match history, game plans, and custom PNG assets persist).
- **`RoomStoreMixin` lives inside `Database`:** kept to avoid changing `self.db.*` call sites. A later cleanup can move it to composition (`self.rooms = RoomStore()`).

---

## 10. Glossary

| Term | Meaning in this project |
|---|---|
| `msgid` / `rqid` | Command name and request id in every message. `rqid=0` marks a server push |
| `NclMio` / `NclEnhancedMio` | The game's message framing (XOR + MD5 header, or AES-256-CBC + SHA-256 for the enhanced variant) |
| Gate | The first server the client talks to (`GateInfo.php` over HTTP, then TCP 10000) |
| Lobby / Block | Server selection and the sub-group inside it, where rooms are listed |
| WatchList | A subscription-style list (`CMD_REQWATCHL_*`) that the server keeps updating by pushes |
| NTL endpoint | IP and port a client reports (`CMD_SEND_IPANDPORT_NTL`) so the opponent can connect P2P |
| STUN | UDP service that tells a client its public address for P2P |
| GameRelay (`SC` / `Lltcp`) | Konami's encrypted UDP relay protocol used for multi-client Co-op (`MODE_CS`) sessions |
| `UtilDlImg` / AFP | PES 2018's WinHTTP PNG downloader (`sub_140F3D4C0`, ≤ 256 KB) and ActionScript/Flash UI bitmap resolver (`sub_140052380`) |
| `COMPLG` | Online Competition (Tournament) command family (`CMD_*_COMPLG*`) |
| Verdict | The server push (`CMD_WATCH_GAMEADDPOINT`) sent at match end with scores and result |
| RE | Reverse engineering of `PES2018.exe` (see [docs/PROTOCOL.md](PROTOCOL.md)) |
