# Architecture Guide — PES 2018 Revived

A map of the codebase: what each module is for, how a request flows through the server, where new code should go, and the conventions that keep the project maintainable. Pair it with [docs/PROTOCOL.md](PROTOCOL.md) (wire protocol and `PES2018.exe` RE notes).

---

## 1. Request Flow

```text
PES2018.exe client
   │  TCP :10000 (NclMio / NclEnhancedMio frames)     HTTP (GateInfo, AuthSteam, /admin)     UDP :3478 (STUN)
   ▼                                                    ▼                                      ▼
tcp_server.py ──► mio.py + crypto.py (frame, XOR / Blowfish / AES, zlib)     http_server.py     stun_server.py
   │
   ▼
msgpack_codec.py  (bytes ⇄ dict)
   │
   ▼
handlers/__init__.py  CommandDispatcher.dispatch()   (msgid → handler via _routes)
   │
   ▼
handlers/<domain>.py  _cmd_*()  ──►  database.py (SQLite)  /  match_store.py (SQLite)  /  room_store.py (in-memory)
   │
   ▼
response dict ──► msgpack ──► frame ──► client            (+ optional server push, rqid=0)
```

Key ideas:

- **Request/response:** every request has a `msgid` (command name) and `rqid`. `dispatch()` fills `msgid`, `rqid` and `result` in the reply if a handler does not.
- **Push:** the server can send messages with `rqid=0` (room list updates, chat relay, match verdict). Handlers do this through `_push_to_pid` and the `_broadcast_*` helpers in `handlers/room.py`.
- **Unknown commands** are logged as warnings and answered with `RESULT_OK`, so a missing command never kills the client. Watch the log for `Unhandled command`.

---

## 2. Module Map

### Entry points

| File | Responsibility |
|---|---|
| `run_server.py` | Launcher. Builds `Database`, `CommandDispatcher`, and the TCP/HTTP/STUN servers, handles Ctrl+C |
| `config.json` | Host, ports, version strings, lobby definitions |
| `tools/bot_opponent.py` | Test client (`simulate` and `host` modes) for lobby/room verification without a second PC |

### Transport and protocol (no game logic)

| File | Responsibility |
|---|---|
| `pes18_server/tcp_server.py` | Asyncio TCP gate server (port 10000). Connection loop, frame assembly, dispatch, push delivery |
| `pes18_server/http_server.py` | Asyncio HTTP server: `GateInfo.php`, `CMD_AUTH_STEAM`, `/avatar`, `/flow`, info/trial endpoints, `/health`, web admin `/admin` |
| `pes18_server/stun_server.py` | RFC 5389 UDP STUN binding responses |
| `pes18_server/mio.py` | `NclMio` / `NclEnhancedMio` framing, reassembly, zlib |
| `pes18_server/crypto.py` | `NclMio` XOR, word-swapped Blowfish ECB, AES-256-CBC (Windows CNG) |
| `pes18_server/msgpack_codec.py` | Pure-Python MessagePack encoder/decoder matching the game's serializer |
| `pes18_server/config.py` | `ServerConfig` loader and protocol constants verified against `PES2018.exe` |

### Command handling (`pes18_server/handlers/`)

| File | Mixin | Owns |
|---|---|---|
| `__init__.py` | `CommandDispatcher` | Composes all mixins, owns the `_routes` table (87 routes), `dispatch()`, `cleanup_session()` |
| `session.py` | — | `ClientSession` dataclass (per-connection state) |
| `gate.py` | `GateHandlersMixin` | Server list/version/time/env, challenge code, login, maintenance, news, DLC, store, heartbeat, log, disconnect, `_cmd_noop_ok` |
| `player.py` | `PlayerHandlersMixin` | Player list/create/select, profile, avatar, language, GP achievements, match reject list |
| `lobby.py` | `LobbyHandlersMixin` | Lobby list/info/join/leave, block list/join/leave |
| `room.py` | `RoomHandlersMixin` | Room create/join/leave, WatchList serialization, room options (`CMD_SET_ROOM_OPTION`), text chat relay, push/broadcast helpers |
| `match.py` | `MatchHandlersMixin` | Entry game, game members/team/phase, P2P notices, NTL endpoint exchange, player parameters |
| `results.py` | `ResultsHandlersMixin` | Score/foul tracking, post-match verdict builder (`CMD_WATCH_GAMEADDPOINT`), match history (`CMD_GET_GAMERESULTS`), stats & abnormal-end telemetry |

### Data layer

| File | Responsibility |
|---|---|
| `pes18_server/models.py` | Dataclasses: `AccountRecord`, `PlayerRecord`, `MatchRecord`, `RoomRecord` |
| `pes18_server/database.py` | `Database` class. SQLite schema, accounts/players/bindings CRUD |
| `pes18_server/match_store.py` | `MatchStoreMixin`. `matches` table, Elo (`compute_elo`), atomic match recording & history queries |
| `pes18_server/room_store.py` | `RoomStoreMixin`. **In-memory** lobby membership, active rooms, NTL endpoints |

### Persistent vs. transient state

| State | Where | Survives restart? |
|---|---|---|
| Accounts, players, bindings | SQLite (`database.py`) | Yes |
| Match history, Elo, streaks | SQLite (`match_store.py`) | Yes |
| Lobby membership, rooms, NTL endpoints | Memory (`room_store.py`) | No |
| Per-connection session | `ClientSession` | No |

---

## 3. Dependency Rules

```text
run_server.py
   └─► transport (tcp/http/stun) ─► handlers ─► database ─► models
                   │                    │
                   └─► mio / crypto / msgpack / config   (leaf modules)
```

1. **Lower layers never import upper layers.** `models.py`, `crypto.py`, `mio.py`, `msgpack_codec.py`, `config.py` import nothing from handlers or servers.
2. **Handlers do not touch sockets.** They take a request dict and return a response dict. Pushes go through the helper in `room.py`.
3. **Servers do not contain game rules.** `tcp_server.py` and `http_server.py` call the dispatcher and the database, nothing more.
4. **Handler mixins share state through `self`** (`self.db`, `self.cfg`, `self._active_sessions`). Because of that, if a mixin calls a method from another mixin (for example `_push_to_pid` from `room.py`, `_build_verdict` from `results.py`), document it in the mixin's docstring.

---

## 4. Where New Code Goes

| I want to add... | Put it in |
|---|---|
| A new `CMD_*` for login, news, server info | `handlers/gate.py` |
| A new `CMD_*` for profile, avatar, achievements | `handlers/player.py` |
| A new `CMD_*` for lobby or block navigation | `handlers/lobby.py` |
| A new `CMD_*` for rooms, chat, or WatchList pushes | `handlers/room.py` |
| A new `CMD_*` for match start, P2P, phases, teams | `handlers/match.py` |
| A new `CMD_*` for scores, verdicts, or match history | `handlers/results.py` |
| A whole new feature (quick match, co-op, MyClub) | A new `handlers/<feature>.py` mixin, plus a store module if it needs persistence |
| A new SQLite table | A new `*_store.py` mixin with its own `_init_*_schema()`, called from `Database.__init__` |
| A new HTTP endpoint | `http_server.py` (route tables in `__init__`) |
| A new constant verified from the binary | `config.py`, with the virtual address in a comment |

### Recipe: add a new command

1. Find the request/response field names in `PES2018.exe` and note the address in the handler's docstring or comment.
2. Add `def _cmd_xxx(self, session, req) -> dict` to the right mixin.
3. Register it in `_routes` in `handlers/__init__.py`: `"CMD_XXX": self._cmd_xxx`.
4. Add or extend a test (and update the baseline route count in `tests/test_routes.py`).
5. Run the full suite, then play a quick match if it touches room or match flow.
6. Update `docs/PROTOCOL.md` and `docs/MILESTONES.md`.
7. Commit: `feat(<area>): handle CMD_XXX`.

Never leave a command as an unregistered stub in production. Either implement it or map it to `_cmd_noop_ok` on purpose.

---

## 5. Size Budget

| Item | Target | Hard limit | Action when exceeded |
|---|---:|---:|---|
| Source module | ≤ 300 lines | ~400 | Split by domain |
| Test file | ≤ 300 lines | ~500 | Split by area |
| Function | ≤ 50 lines | ~80 | Extract helpers (route/schema tables are exceptions) |
| Mixin | One domain | — | If its docstring needs "and" twice, split it |

Audit command:

```powershell
Get-ChildItem pes18_server\*.py, pes18_server\handlers\*.py, tests\*.py | ForEach-Object { "{0,5} lines  {1}" -f (Get-Content $_.FullName).Count, $_.Name } | Sort-Object -Descending
```

---

## 6. Conventions

- **Python 3.10+, stdlib only.** Do not add third-party dependencies without a strong reason (the "zero-dependency" claim is part of the project).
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

Rules: one logical change per commit, `main` always works (tests pass, server starts), docs updates in their own commit.

---

## 7. Testing Strategy

| Level | What it covers | Where |
|---|---|---|
| Unit | Crypto, MessagePack, MIO framing | `tests/test_crypto_codec.py` |
| Route smoke | Every registered route is callable, route count unchanged (87) | `tests/test_routes.py` |
| Integration (in-process) | Real TCP/HTTP/UDP servers on temp ports and a temp database | `tests/test_servers.py`, `tests/test_accounts.py`, `tests/test_lobby_room.py`, `tests/test_match.py` |
| Bot | Two simulated clients through a full lobby → room → entry flow | `tools/bot_opponent.py simulate` |
| Live | Real `PES2018.exe` clients, one full match | Manual, before tagging a release |

Rules: tests must pass alone and in any order; never use the real `pes18_revived.db`; the test count only goes up.

Run:

```powershell
python -m unittest discover -s tests -v
python tools\bot_opponent.py simulate
```

### Definition of done for a change

- [ ] Tests pass, new behavior has a test
- [ ] Route count in `tests/test_routes.py` updated if routes changed
- [ ] No module over the size budget
- [ ] Live check done if room/match flow changed
- [ ] `docs/` and `README.md` structure updated
- [ ] No `.db`, logs, game files, or credentials staged (`git status` before commit)

---

## 8. Troubleshooting Checklist

| Symptom | Check first |
|---|---|
| Client cannot reach the server | `hosts` file entries for the 8 Konami domains, `public_host` in `config.json`, firewall for TCP 10000 / HTTP / UDP 3478 |
| Port 80 fails to bind | Needs an Administrator terminal on Windows, or use `--http-port 8080` |
| Client hangs after a command | Look for `Unhandled command` in the log, then add the handler or `noop_ok` route |
| Room list or chat does not update | Push path: `_push_to_pid`, `_broadcast_*`, `list_type` (`ADD`/`UPDATE`/`DEL` only in PES 2018), peer still in `_active_sessions` |
| Two clients collide on one account | Auto-slot logic (host machine is slot 1, other LAN machines slot 2+) |
| Match ends without a result | `CMD_CHANGE_GAMEPHASE phase="END"` / `CMD_WATCH_GAMEADDPOINT` verdict push, `match_store.record_match_result` |
| Tests error on `WinDLL` | The server and tests are Windows only (AES uses CNG), see Known Limitations |

---

## 9. Known Limitations

- **Windows only:** `crypto.py` uses `ctypes.WinDLL` (Windows CNG `bcrypt.dll`) for AES-256-CBC. The server and the test suite currently require Windows. A pure-Python or `cryptography`-based fallback is needed for Linux or CI.
- **Room state is in memory:** a restart drops all lobbies and rooms (clients simply reconnect).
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
| Mixin | A class holding one domain's methods, combined into `CommandDispatcher` or `Database` |
| Verdict | The server push (`CMD_WATCH_GAMEADDPOINT`) sent at match end with scores and result |
| RE | Reverse engineering of `PES2018.exe` (see [docs/PROTOCOL.md](PROTOCOL.md)) |
