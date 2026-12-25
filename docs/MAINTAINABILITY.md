# Maintainability Guide — Keeping `pes18_revived` Clean

How to decide when a file or function is too big, what to do about it, and how to stop the project from rotting while new modes keep landing. Companion to `docs/ARCHITECTURE.md` (module map and dependency rules).

---

## 1. The Short Answer

| Question | Answer |
|---|---|
| Under what size should I **not** refactor? | Source files **under ~300 lines**, functions **under ~50 lines**, unless they clearly mix two responsibilities |
| When do I start **planning** a split? | File **> 400 lines**, function **> 80 lines** |
| When is a split **mandatory**? | File **> 600–800 lines**, function **> 120 lines**, or any time you cannot describe the file in one sentence without "and" |
| Do I refactor everything at once? | No. One module or one function per commit, tests green after each |
| Does size alone decide? | No. Size is the alarm, **responsibility count** is the diagnosis (see §2) |

---

## 2. Thresholds

| Item | Healthy | Watch (plan a split) | Must split |
|---|---:|---:|---:|
| Source module | ≤ 300 | 301–400 | > 400 (hard stop ~600) |
| Handler mixin | ≤ 300 | 301–400 | > 400 |
| Store (SQLite or in-memory) | ≤ 300 | 301–400 | > 400 |
| Test file | ≤ 300 | 301–500 | > 500 |
| Function / method (source) | ≤ 50 | 51–80 | > 80 (hard stop ~120) |
| Test function (e2e) | ≤ 100 | 101–150 | > 150 |
| Class | ≤ 10 methods | 11–15 | > 15, or > 300 lines |
| Function parameters | ≤ 4 | 5–6 | > 6 (group into a dataclass) |
| Nesting depth | ≤ 3 | 4 | > 4 (use early returns or extract) |

Why these numbers: a file around 300 lines fits in a few screens and can be reviewed in one sitting. Above ~400 lines, people (and AI assistants) start losing track of what else lives in the file, and merge conflicts and "where does this go?" questions climb. Treat these as alarms, not laws.

### Exemptions (do not split just for line count)

- **Route tables** (`CommandDispatcher.__init__`): one line per command, nothing to extract. Keep it, or let each mixin export its own `ROUTES` (§5.5).
- **Schema DDL** (`_init_schema`, `_init_*_schema`): a block of `CREATE TABLE` reads fine as one piece.
- **Pure data tables** (`team_data.py`): data, not logic.
- **A single cohesive state machine or codec** (for example one protocol parser): split only if it has independent sub-parts. Do not cut a function in half at a random line.

---

## 3. Diagnose Before You Cut

Ask these before splitting. If the answer to #1 is "no", size alone is not a reason.

1. **Can I describe this file in one sentence without "and"?**
   `gamerelay_server.py`: "UDP socket server **and** packet parsing **and** channel reliability **and** roster logic" → split.
2. **Do two groups of functions use disjoint state?** If group A never touches what group B touches, they are separate modules.
3. **Do changes for feature X keep touching this file even though X is not its job?** (shotgun surgery) → responsibility leak.
4. **Do I scroll to find the right function?** If a rename or grep is needed every time, the file is too wide.
5. **Does the file have a "section divider" comment (`# --- Foo ---`)?** Each divider is a candidate module boundary.

---

## 4. Refactor Rules (Every Time)

1. **Tests first.** Run `python -m unittest discover -s tests -v` and note the count. After the refactor the count must be the same.
2. **One move per commit.** One module, one function. Never "refactor everything" in a single commit.
3. **No logic changes while moving.** Move code as-is, then change behavior in a separate commit.
4. **Keep public imports working.** Re-export from `__init__.py` so callers do not change.
5. **Run the size audit** (`python tools/check_sizes.py`) before and after.
6. **Live-check anything touching match flow**, relay, or push paths. Unit tests do not catch every protocol regression.
7. **`main` stays working.** Use a branch for anything bigger than one or two commits.
8. **Commit message:** `refactor(<area>): <what moved>`, one line, no behavior words.

---

## 5. Recipes by Problem

### 5.1 Fat module with several responsibilities → package

Turn `foo.py` into `foo/` and split by responsibility. Start with the least entangled piece.

```
git mv pes18_server/gamerelay_server.py pes18_server/gamerelay/server.py   # keeps history
```

```
gamerelay/
├── __init__.py      # re-export the public class, e.g. Pes18GameRelayServer
├── server.py        # socket lifecycle only (create endpoint, start/stop)
├── packets.py       # parse/build packet structures (pure functions, easy to unit test)
├── channels.py      # Lltcp channel state, ACK/retransmission
├── session.py       # peer/session state, roster, readiness
└── constants.py     # opcodes, channel ids, sizes
```

Order of extraction: constants → pure packet functions → channel logic → session state → what is left is the server shell.

### 5.2 Giant dispatch function → table of handlers

`datagram_received` (≈300 lines), `http_server._route`, `render_admin_page` style chains become:

```python
def datagram_received(self, data, addr):
    pkt = parse_packet(data)           # packets.py
    handler = self._handlers.get(pkt.kind)
    if handler is None:
        log.warning("unknown packet %s", pkt.kind)
        return
    handler(pkt, addr)                 # one small method per packet kind
```

Each handler method stays under ~50 lines and gets its own focused test.

### 5.3 Long function → named steps

Extract chunks that have a clear name: `_validate_*`, `_load_*`, `_apply_*`, `_build_*`, `_persist_*`. The parent reads like an outline.

```python
def record_competition_match(self, ...):
    ctx = self._load_competition_context(...)
    result = self._compute_result(ctx, ...)
    with self._conn:                       # one atomic transaction
        self._update_standings(result)
        self._insert_match_row(result)
```

Keep database writes together in one transaction so a failure cannot leave half-updated data.

### 5.4 Fat store → per-domain stores

`competition_store.py` mixes at least: catalog/CRUD, assets (banner/logo), matchmaking, standings, schema.

```
stores/competition/
├── schema.py        # CREATE TABLE
├── catalog.py       # list/get/create/update cups, eligibility
├── assets.py        # banner/logo/adfile storage
├── matchmaking.py   # COMPE queue and pairing
└── standings.py     # record results, rankings
```

Compose them with mixins (as `Database` already does) so `self.db.*` call sites stay the same.

### 5.5 Handler growth → one mixin per feature, routes owned by the mixin

When a feature grows, give it its own file under `handlers/` and let it export its routes, so `handlers/__init__.py` stops growing:

```python
# handlers/quickmatch.py
class QuickMatchHandlersMixin:
    def _quickmatch_routes(self) -> dict[str, Callable]:
        return {"CMD_START_MATCHING": self._cmd_start_matching, ...}

# handlers/__init__.py
self._routes = {}
for part in (self._gate_routes(), self._quickmatch_routes(), ...):
    self._routes.update(part)
```

Adding a feature then means adding a file and one line. Keep the route-count smoke test.

### 5.6 HTML built in Python → templates per section

`render_admin_page` (≈330 lines) should become one small function per panel (`_sessions_panel`, `_accounts_panel`, `_cup_editor_panel`, `_banner_panel`) plus a thin page assembler. Escape every dynamic value with `html.escape`.

### 5.7 Fat test file → one file per area

Split by feature (`test_competition_catalog.py`, `test_competition_matchmaking.py`, ...). Put shared setup in `tests/helpers.py`. Break a 150-line e2e test into steps with helper methods (`login()`, `create_room()`, `play_to_fulltime()`) so each test reads as a scenario.

---

## 6. Current Hotspots and Suggested Order

Numbers from the audit of `main` on 2026-12-15.

| # | Target | Lines | Plan | Risk |
|---|---|---:|---|---|
| 1 | ~~`gamerelay_server.py`~~ | ~~1305~~ | **Done** — split into `pes18_server/gamerelay/` (`constants`, `crypto`, `packets`, `cs_routing`, `state`, `control`, `peers`, `protocol`; all ≤ 300 lines, `datagram_received`/`parse_middle_packet`/`_handle_subch_control` all ≤ 65 lines) with `gamerelay_server.py` & `gamerelay_cs.py` re-export shims; baseline reduced from `9` to `5` entries | High (verify live Co-op & Team Play after refactor) |
| 2 | ~~`competition_store.py`~~ | ~~1084~~ | **Done** — split into `pes18_server/competition_store/` (`constants`, `schema`, `catalog`, `assets`, `standings`, `playoff`; all ≤ 300 lines) | Medium |
| 3 | ~~`handlers/competition.py`~~ | ~~600~~ | **Done** — split rankings into `handlers/competition_rankings.py` and playoffs into `handlers/competition_playoff.py` | Medium |
| 4 | ~~`admin_ui.py::render_admin_page`~~ | ~~332~~ | **Done** — extracted CSS/JS constants and per-panel helpers (`_render_cup_editor_panel`, `_render_competitions_panel`, `_render_sessions_panel`, `_render_accounts_panel`) | Low |
| 5 | ~~`handlers/results.py::_build_verdict`~~ | ~~138~~ | **Done** — extracted `_record_compe_outcome`, `_record_division_outcome`, `_record_pesleague_outcome`, `_pack_verdict_players` | Medium |
| 6 | ~~`tests/test_competition.py`~~ | ~~596~~ | **Done** — split Cup Editor CRUD & PNG asset upload tests into `tests/test_competition_admin.py` | Low |
| 7 | ~~`database.py`~~ | ~~496~~ | **Done** — extracted `AccountStoreMixin` into `pes18_server/account_store.py` and schema DDL constants | Low |
| 8 | ~~`http_server.py`~~ | ~~470~~ | **Done** — extracted `/admin` routes into `pes18_server/http_admin.py` and `_format_ranking_entry` helper | Low |
| 9 | ~~`handlers/coop_rooms.py`, `quickmatch.py`, `room.py`, `coop_matching.py`~~ | ~~416–456~~ | **Done** — extracted `room_push.py`, `quickmatch_relay.py`, `coop_clans.py`, and helper methods (all ≤ 400 lines) | Low |

Do 4 and 6 first (low risk, quick wins), then 2, then 1 (biggest payoff, most careful).

---

## 7. Boy-Scout Rule and Refactor Budget

Refactoring does not need its own sprint:

- **When you touch a file that is already over the limit, leave it smaller.** Extract at least one function or one block along the way.
- **Never make an over-limit file bigger.** The audit script fails on growth (§8).
- **New feature = new file.** Do not append a new mode to `match.py` or `competition.py`. Create `handlers/<feature>.py` and `<feature>_store.py`.
- **Budget:** after every 2–3 feature commits, spend one commit on cleanup. If a feature took 1000 new lines, expect to owe ~100–200 lines of cleanup.
- **Rule of three:** copy-paste once is fine, twice is a warning, the third time extract a helper.

---

## 8. Automated Guard

`tools/check_sizes.py` (stdlib only) reports files and functions over the limits and compares them with `tools/size_baseline.json`.

```powershell
python tools\check_sizes.py                    # report
python tools\check_sizes.py --strict           # exit 1 on NEW violations or growth
python tools\check_sizes.py --update-baseline  # record current state (run once, then after each cleanup)
```

How it works (a "ratchet"):

- Existing offenders are recorded in the baseline. They are **allowed**, but may **not grow**.
- Any new file or function over the limit fails `--strict`.
- After you fix an offender, it shows as `fixed`. Run `--update-baseline` and commit so the bar only moves down.

Limits used by the script: source file 400, test file 500, source function 80, test function 150. `team_data.py` is exempt (data).

Optional: run `--strict` before each push (a git pre-push hook) or in CI once the Linux AES fallback exists.

---

## 9. Quick Checklist Before Merging a Feature

- [ ] New logic lives in its own `handlers/<feature>.py` / `<feature>_store.py`
- [ ] No file I touched grew past the limit (`check_sizes.py --strict` passes)
- [ ] No function I wrote is over 80 lines
- [ ] Route-count smoke test updated
- [ ] Tests added in `tests/test_<feature>.py`
- [ ] `ARCHITECTURE.md` module map and `PROTOCOL.md` updated
- [ ] Commit messages use `feat/fix/refactor/docs/test/chore(<area>):`

---

## 10. Anti-Patterns to Avoid

- **Splitting by line count only.** Cutting a file at line 400 produces `part1.py` / `part2.py` with the same tangle. Split by responsibility.
- **A `utils.py` or `helpers.py` dumping ground** in source code. Name modules by what they do (`packets.py`, `standings.py`).
- **Circular imports as a symptom.** If A needs B and B needs A, move the shared piece down into a lower layer (`models`, `constants`).
- **Refactor plus feature in one commit.** Impossible to review, impossible to bisect.
- **Premature abstraction.** Do not build a plugin system for two modes. Wait for the third.
- **Letting `main` break.** If a refactor is not finished, keep it on a branch.
