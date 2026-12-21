# Contributing & Workflow — PES 2018 Revived

The day-to-day working agreement for this project: how to branch and commit, how to verify a change, how to release, and how this repo relates to its future rewrite. Code structure lives in `docs/ARCHITECTURE.md`; size limits and refactoring live in `docs/MAINTAINABILITY.md`.

---

## 1. Daily Workflow

1. **Start from a clean `main`:** `git status` is empty, `git pull` is up to date.
2. **Branch for anything bigger than a one-commit fix** (new mode, refactor, protocol change).
3. **Commit often, in small steps,** one logical change per commit (see "Commit and push cadence" in section 2).
4. **Verify** (section 4) before anything lands on `main`.
5. **Push often.** Push your branch right after each commit or at least every hour, and always at the end of a session, even if the work is unfinished. Unpushed commits are not a backup.
6. **Update docs in the same session** (a separate `docs:` commit): `PROTOCOL.md`, `MILESTONES.md`, `ISSUES.md`, and the README status table.

---

## 2. Git Rules

### Branches

```powershell
git switch -c feat/quickmatch        # new mode or feature
git switch -c fix/room-handover      # bug fix that needs several commits
git switch -c refactor/gamerelay     # restructuring
git switch -c docs/contributing      # documentation only
```

Merge back when tests pass and the live check is done:

```powershell
git switch main
git merge feat/quickmatch
git push
git branch -d feat/quickmatch
```

Tiny fixes (one commit, tests green) can go straight to `main`.

### Commit and push cadence

Committing often and pushing often is good practice. The one rule that changes by branch: **what is allowed to be pushed.**

| Where | Commit | Push |
|---|---|---|
| **Feature / fix / refactor branch** | As often as you like, after every small working step. Work-in-progress commits are fine | Right after each commit, or at least hourly. A broken or half-done state is okay here |
| **`main`** | Only finished, logical changes | Only when tests pass and the server starts. `main` never holds a broken state |

Why commit often:

- Each commit is a restore point. If an experiment goes wrong, `git restore .` or `git revert` returns you to the last good step instead of losing an afternoon.
- Small commits make `git bisect` and `git revert` precise. A 15-file commit cannot be partly undone.
- Commit before every risky step (protocol change, big move, deleting code).

Why push often:

- Pushing is the backup. A disk failure or a lost laptop wipes any unpushed work.
- Your commit history becomes a progress log, which is valuable in reverse-engineering work (when did this command start working?).
- It lets you continue from another machine (Windows PC or the Arch laptop).

Guardrails:

- **Check before every commit:** `git status` and `git diff --stat`. Once pushed, a secret, `.db` file, or game file lives in history. Do not stage anything you did not mean to.
- **Never push a broken `main`.** Use a branch for unfinished work.
- **Do not rewrite pushed history on `main`.** On your own feature branch, if you tidy up WIP commits, use `git push --force-with-lease` (never plain `--force`) and only while nobody else uses that branch.
- **Tidy before merging.** Messy WIP commits (`wip`, `try again`, `fix typo`) are fine on a branch. Before merging into `main`, either give them real messages, or squash them into one meaningful commit:

  ```powershell
  git switch main
  git merge --squash feat/quickmatch
  git commit -m "feat(quickmatch): implement matchmaking queue and pairing"
  ```

  Use a squash for noisy branches. Keep the individual commits when each one is already a clean, logical step (for example the one-module-per-commit refactors).
- **Commit and push are separate decisions.** Commit whenever a step works. Push whenever you would hate to lose it, which is almost always.

### Commits

- **One logical change per commit.** Feature and docs are separate commits. Refactor and behavior change are separate commits.
- **Message format:** `<type>(<area>): <what and why in one line>`

| Type | Use for |
|---|---|
| `feat` | new behavior or mode |
| `fix` | bug fix |
| `refactor` | structure change, no behavior change |
| `test` | tests only |
| `docs` | documentation only |
| `chore` | tooling, ignore files, scripts |

Examples:

```
feat(quickmatch): implement CMD_START_MATCHING queue and pairing
fix(room): use game_entry_no=-1 when un-entered
refactor(gamerelay): extract packet parsing to gamerelay/packets.py
docs: sync PROTOCOL and MILESTONES for Online Competition
```

Avoid bare `Fix ...` / `Add ...` messages and commits that mix a feature with its docs.

- **`main` always works:** tests pass and the server starts. If a change is half done, keep it on a branch.
- **Check before staging:** `git status` and `git diff --stat`. Never stage `*.db`, logs, game files, or credentials. `.gitignore` already covers the database and logs; keep it that way.
- **Move files with `git mv`** so history follows.
- **Never rewrite published history** (`push --force` on `main`). Fix mistakes with a new commit or `git revert`.

---

## 3. Documentation Rules

| File | Update when |
|---|---|
| `docs/PROTOCOL.md` | You learn or confirm anything about the wire protocol or `PES2018.exe` (include addresses / `sub_` names) |
| `docs/MILESTONES.md` | A mode or feature changes status |
| `docs/ISSUES.md` | A bug or limitation is found (`OPEN-nn`) or resolved (`FIXED-nn`, keep the old id) |
| `docs/ARCHITECTURE.md` | A module is added, moved, or its dependencies change |
| `README.md` | A mode reaches live-verified status, or run/connect steps change |

### README hygiene

- Keep it short and scannable: **what it is, status table, quick start, how to connect, links to docs.**
- Use a **status table** instead of long prose:

  | Mode | Status |
  |---|---|
  | Friendly match | Live |
  | Quick Match / Online Divisions | Live |
  | Online Competition | Live |
  | Online Co-op | Partial (`OPEN-06`) |
  | myClub, PES League, Team Play | Planned |

  Move per-mode detail to `MILESTONES.md`.
- **Do not call the project "clean-room".** It is reverse-engineered directly from `PES2018.exe`; "clean-room" has a specific meaning that does not apply. Say "reverse-engineered from the PES 2018 client".
- Keep the "Windows only" note until the AES fallback exists, and keep the disclaimer (unofficial fan project, not affiliated with Konami, no game files distributed).
- Use `<SERVER_IP>` as the placeholder in examples, not a personal LAN address.

---

## 4. Verification

### 4.1 Every commit

```powershell
python -m compileall -q pes18_server run_server.py tests tools
python -m unittest discover -s tests -v
python tools\check_sizes.py --strict
```

- Test count never goes down.
- Route-count smoke test updated if routes changed.
- `check_sizes.py --strict` passes (no new oversized file or function, no growth).

### 4.2 Live check (required before tagging, and after any change to room, match, relay, or push code)

Two real clients (or one real client plus `tools\bot_opponent.py`):

| Area | Check |
|---|---|
| Core | Login, profile, avatar, news, `/admin` opens |
| Friendly | Lobby → block → room → join → team select → kickoff → full time → verdict → rematch return |
| Data | Restart the server, confirm match history, Elo, and profile are still there |
| Quick Match / Divisions | Matchmaking finds an opponent, division points update after the match |
| Competition | Catalog lists, join, standings update, banner/logo display |
| Co-op (partial) | Lobby, clans, room, GameRelay handshake still reach `NOERR` |

Only test the modes the change could affect, but test the full friendly path after any transport or dispatcher change.

### 4.3 Soak test (memory and stability)

Run after changes to sessions, stores, buffers, timeouts, or pushes, and before each release.

1. Start the server and note the baseline memory:

   ```powershell
   while ($true) { Get-Process python | Select-Object Id, @{n='MB';e={[math]::Round($_.WorkingSet64/1MB,1)}}; Start-Sleep 60 }
   ```

2. In another terminal, loop the simulator for 1 to 2 hours (connect, play through room, disconnect):

   ```powershell
   while ($true) { python tools\bot_opponent.py simulate; Start-Sleep 2 }
   ```

3. **Pass criteria:**
   - Memory rises during warm-up, then **plateaus** (no steady climb).
   - After all clients disconnect, the `/admin` session list is empty and no rooms or lobby members remain.
   - No growing `Unhandled command` or traceback spam in the log.
   - `tests/test_memory_hygiene.py` passes.

4. If memory keeps climbing, use `tracemalloc` snapshots (compare before/after) to find which allocation site grows, then add a test for that case to `test_memory_hygiene.py`.

---

## 5. Releases and Tags

Versioning while on `0.x`:

- **Pre-release (`v0.7.0-alpha.1`, `v0.7.0-alpha.2`, …)**: a phase of a multi-phase mode (e.g. myClub) is live-verified and green on CI, while the mode is not yet usable end-to-end. Gives a safe restore point without burning minor numbers.
- **Minor (`v0.7.0`)**: a new mode becomes usable end-to-end and live-verified (e.g. menu, squad, economy, and at least one match mode), or a large structural change lands.
- **Patch (`v0.7.1`)**: fixes and small improvements after a release.

Release steps:

1. `main` is clean, tests & CI are green, and the live check (4.2) passed for affected areas (plus soak test 4.3 for minor releases).
2. Update `MILESTONES.md` and the README status table.
3. Tag and push:

   ```powershell
   git tag -a v0.7.0-alpha.2 -m "myClub Phase 2 (pre-release): contracts, release, EXP trainers, squad CRUD & boosts"
   git push origin v0.7.0-alpha.2
   ```

4. Optional: on GitHub Releases, check **"Set as a pre-release"** for `-alpha.N` tags. Reserve full official Releases for `v0.x.0` and patch releases.

Tag before risky work (big refactor, protocol rewrite) so there is a known-good point to return to.

---

## 6. Repository Policy (Python reference and the rewrite)

The plan is two repositories:

| Repo | Role |
|---|---|
| `pes2018-revived` (this one, Python) | **Reference implementation.** Documents and verifies the protocol, serves as the black-box test client (`tools/bot_opponent.py`) |
| New repo (language TBD, for example `pes2018-revived-go`) | **Active development** after parity work starts |

Rules:

1. **Until the new repo passes the live check, this repo stays the main one.** Do not archive early.
2. **Mark the status in README** once the new repo exists:

   ```markdown
   > **Status: reference implementation.** Active development continues in [pes2018-revived-<lang>](LINK).
   > This repo only receives protocol corrections and critical fixes.
   ```

3. **`docs/PROTOCOL.md` is the single source of truth** and moves with active development. Leave a "snapshot as of <date>, latest in the new repo" note here.
4. **Port in layers, verifying each:** `crypto` / `mio` / `msgpack` (reuse Python test vectors) → gate and login → lobby → room → match → modes. Run `bot_opponent.py` against the new server after each layer, then a live check.
5. **Archive this repo** (Settings → Archive) only after the new server passes the full live check and soak test. Keep history, stars, and links; never delete or rename.
6. **Before the rewrite starts, finish the current modes** here so the port copies a stable design, not a moving target.

---

## 7. Security & Public-Hosting Checklist (Implemented Opt-In Controls)

All items below are implemented and unit-tested (`tests/test_security.py`). Defaults stay open for frictionless LAN play; enable them in `config.json` (or env vars) before exposing the server to a public VPS/internet:

| Item | Config / Control | Status |
|---|---|---|
| `/admin` & `/api/*` authentication | Set `server.admin_token` in `config.json` or `PES18_ADMIN_TOKEN` env var (Bearer / `X-API-Key` for `/api/*`; `/admin/login` `HttpOnly` HMAC cookie for browsers) | **Done** (`http_security.py`) |
| Restrict `/admin` & `/api/*` to localhost | Set `server.admin_localhost_only: true` in `config.json` (blocks non-loopback peers with `403`) | **Done** (`http_security.py`) |
| Banner/logo & CPK upload validation | Strict PNG signature + IHDR dimension/size check (`validate_png_image`, max `256 KB` / `2048×2048`) & CRIWARE `CPK ` header check (`DlcStore`) | **Done** (always enforced) |
| HTTP rate limiting & TCP connection caps | Set `server.http_rate_limit_rpm` (sliding 60s window, `429 Retry-After`) and `server.max_tcp_connections_per_ip` | **Done** (`http_security.py`, `tcp_server.py`) |
| Cross-platform AES backend | Windows CNG `bcrypt.dll` fast path + pure-Python FIPS-197 / optional `cryptography` fallback | **Done** (`aes_pure.py`, `aes_win32.py`) |

---

## 8. Definition of Done

A feature or fix is done when:

- [ ] Tests added and passing, test count not lower
- [ ] `check_sizes.py --strict` passes
- [ ] Live check done for the affected area
- [ ] Docs updated (`PROTOCOL`, `MILESTONES`, `ISSUES`, README status table)
- [ ] Commits follow the message format (WIP commits tidied or squashed before merging), `main` still works
- [ ] Pushed, with nothing sensitive in the diff (`git status` and `git diff --stat` checked)
