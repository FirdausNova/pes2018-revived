# myClub Economy & Progression Rules — PES 2018 Revived

This document defines the server-authoritative economy, post-match progression, and idempotency rules for **myClub** (`pes18_server/myclub_store/`). Every rule explicitly separates **binary-verified `PES2018.exe` behavior** (from IDA Pro Hex-Rays) from **server design choices / assumptions**, so implementation and tests follow one specification rather than ad-hoc numbers.

---

## 1. Atomic Transaction & Idempotency Contract (Server Guarantee)

- **Single SQLite transaction**: Recording a completed match (`record_myclub_vscom_result`) MUST apply **all** state changes inside one `with self._conn:` block:
  1. Deduplication check & insert into `myclub_match_dedup (match_key, pid, created_at)`
  2. GP credit (`myclub_profiles.gp` + `players.gp`) and audit entry in `myclub_economy_ledger`
  3. Post-match free Scout grant (`myclub_owned_agents`)
  4. VS COM record, CPU difficulty ladder step, daily first-win marker, `last_bonus_json`, and `last_exp_json` (`myclub_vscom_state`)
  5. Per-player progression (`myclub_players`: `exp_total`, `level`, `games`, `goals`, `assists`, `contract_term`, `tiredness`, `affinity`)
  6. Active manager progression (`myclub_coaches`: `contract_term`, `current_point_vscom`, `adaptability_rate`, automatic free extension when target met)
- **Failure rollback**: If any step raises an error mid-transaction, SQLite rolls back **all** changes so GP, EXP, stamina, contracts, scouts, and manager points never diverge.
- **Idempotency**: Replaying a match result with the same `match_key` (e.g. client retry of `CMD_SET_MYCLUB_VSCOM_GAMERESULT`) MUST NOT double-credit GP/EXP/Scouts or double-drain contracts/stamina; it returns the already-persisted snapshot.
- **Bonus & EXP reads are idempotent**: Calling `CMD_GET_MYCLUB_GAME_BONUS` or `CMD_GET_MYCLUB_GAMEPLAYER_EXPERIENCE` multiple times returns the latest persisted snapshot without mutating balances or player rows again.

---

## 2. Post-Match GP Rewards

### Binary-Verified (`PES2018.exe` IDA Pro Hex-Rays)
- `CMD_GET_MYCLUB_GAME_BONUS` (`sub_1419D0590`, `OnResponse` `sub_140EB6350`):
  - `gp != 0` required at `0x140EB6474`.
  - `gp_bonus_list[].bonus_rate` is an integer divided by **`100.0f`** (`0x140EB64CE` / `0x141FA1E78`), e.g. `115` renders as `× 1.15`.
  - `bonus_kind` enum (`0x1402BBA80`): `TEAM_LEVEL` (*Team Strength Bonus*), `GAME_RANK` (*Match Rank Bonus*), `EVENT`, `SPECIAL_MATCH`, `SQUAD_BONUS`, `ELECTED_MYPLAYER_NUM`.
  - `game_res` enum (`0x1402B7CB0`): `WIN`, `DRAW`, `LOSE`.
  - `cpu_level` enum (`0x1402B7260`): `VERYEASY`, `EASY`, `NORMAL`, `HARD`, `VERYHARD`, `HARDEST`, `LEGEND`.

### Server Design Choice (Authentic Konami PES 2018 Economy Scale, `schema v14`)
| Parameter | Value |
|---|---|
| `base_gp` (VS COM) | `WIN = 950`, `DRAW = 550`, `LOSE = 350` |
| `base_gp` (Divisions 1v1 / SIM) | `WIN = 1,100`, `DRAW = 650`, `LOSE = 400` |
| `TEAM_LEVEL` multiplier (`bonus_rate`) | `110` (`× 1.10`) |
| `GAME_RANK` multiplier (`bonus_rate`) | `VERYEASY = 100`, `EASY = 105`, `NORMAL = 115`, `HARD = 125`, `VERYHARD = 135`, `HARDEST = 150`, `LEGEND = 175` |
| Formula | `round(base_gp * (team_rate / 100) * (rank_rate / 100)) + (1500 if daily_first_win else 0)` |
| Daily First Win of the Day | `+1,500 GP` once per UTC calendar day (`YYYY-MM-DD`) on `WIN` |
| Onboarding & Welcome Gifts | `0 GP` after Reset Team (Coins preserved), `2,500 GP` Welcome Inbox, `1` Silver+ Welcome Special Agent + `3` modest 3★ Scouts, `1×` each starter item |
| Daily Login Bonus (7-day cycle) | `1,000 GP -> 20 Coins -> 1,500 GP -> 20 Coins -> 2,000 GP -> 30 Coins -> 3,000 GP` (`7,500 GP + 70 Coins` / week) |
| Challenge Cups & Records | VS COM Cups `5,000 / 10,000 / 15,000 GP` (repeat `500 / 1,000 / 1,500 GP`), Online Cups `5,000 / 10,000 GP`, Records `50 / 100 / 200 myClub Coins` (`PES_POINT`, matching Konami PES 2018) |
| Free Scout Reward | 1 Scout per completed match: `grade = 4` (Win vs `VERYHARD+`), `3` (Win), `2` (Draw), `1` (Loss) |
| Legend & Dummy Separation | Classified from CPK binary tables (`Team.bin` `ttype==2` Classic teams, `SpecialPlayerAssignment.bin` `kind==5` EXTRA Legends, DP4 42 Legend IDs); Legends are excluded from all Scouts, Top Agents, and regular Special Agents (available via `LEAGUE_LEGENDS` / custom Box Draws in `/admin`), while ML NewFace/Default/Montage/PES United dummies are excluded completely |
| CPU Difficulty Ladder | 2 consecutive `WIN`s promote 1 tier; 2 consecutive `LOSE`s demote 1 tier; `DRAW` resets streak |

---

## 3. Player EXP & Level-Up Curve

### Binary-Verified (`PES2018.exe` IDA Pro Hex-Rays & Live Experience Screen)
- `CMD_GET_MYCLUB_SERVER_ENV` (`sub_141945E1E`) & `CMD_GET_MYCLUB_GAMEPLAYERLIST`: serve `player_level_max = 50` and `player_level_need_exp`, where **`player_level_need_exp[lvl - 1]` is the per-level step XP needed for `Lv. lvl -> Lv. (lvl + 1)`** (`DEFAULT_LEVEL_STEP_EXP = 120 * (2*lvl - 1)`, whose telescoping sum equals `DEFAULT_LEVEL_NEED_EXP[L-1] = 120 * (L-1)^2`).
- `CMD_SET_MYCLUB_VSCOM_GAMERESULT` (`sub_1418CC8D0` @ `0x14254BE40..0x14254BF90`): client sends `gameplayer_played_info_list` (`list[packb({gameplayer_id, play_time, position})]`), `goal_player_list` (`list[uint]`), and `assist_player_list` (`list[uint]`).
- `CMD_GET_MYCLUB_GAMEPLAYER_EXPERIENCE` (`sub_1419D9540` @ `0x14257FC38..0x14257FD98`): returns `exp_list` of `packb({gameplayer_id, exp_match, exp_info_prematch, exp_info_postmatch})` and `exp_list_num`. If a player is already at `level >= level_limit` (e.g. `Lv. 30 / 30`), **`exp_match` MUST be `0`** — sending `exp_match > 0` with `exp_to_next_level == 0` causes `PES2018.exe` to animate an overflow past the cap (`Lv. 31 / 30`).

### Server Design Choice (Assumption)
- **Eligible players**: Owned players present in `gameplayer_played_info_list` with `play_time > 0` (fallback: first 11 members of the user's active main squad if the request omits `gameplayer_played_info_list`).
- **Base match EXP** (for full 90' appearance): `WIN = 180`, `DRAW = 120`, `LOSE = 90`.
- **Play-time scaling**: `max(45, round(base_exp * min(play_time, 90) / 90))` for any player with `play_time > 0`.
- **Performance bonus**: `+60 EXP` per goal in `goal_player_list`, `+40 EXP` per assist in `assist_player_list`.
- **Difficulty multiplier**: `round((scaled_base + perf_bonus) * (rank_rate / 100.0))`.
- **Level cap**: `level` advances along `DEFAULT_LEVEL_NEED_EXP` up to the player's `level_limit` (default `30`, max `50`). `exp_total` continues to clamp cleanly at the level cap's threshold if already maxed, and `exp_to_next_level = 0` at cap.

---

## 4. Player Contracts & Match Stats

### Binary-Verified (`PES2018.exe` IDA Pro Hex-Rays)
- `myclub_players.contract_term` is stored in **match minutes**, NOT match count (`sub_140DFF600` @ `0x140DFF654`: checks `contract_term >= 90`; `sub_140BE4210` @ `0x140BE42C9`: renders remaining matches as `contract_term / 90`).
  - Default new player contract = `900` minutes = `10` matches.

### Server Design Choice (Assumption)
- Every participating player (`play_time > 0`):
  - `contract_term = max(0, contract_term - 90)` (1 match consumed).
  - `games += 1`, `goals += goals_in_match`, `assists += assists_in_match`.
- Unused bench and reserve players: **0** contract minutes deducted.

---

## 5. Stamina (`tiredness`)

### Binary-Verified (`PES2018.exe` IDA Pro Hex-Rays)
- `CMD_GET_MYCLUB_GAMEPLAYERLIST` (`sub_1418D9710` @ `0x1418DA0BE`): `tiredness` is a `uint32` (`0` = 100% full stamina bar; `CMD_USE_MYCLUB_ITEM_RECOVERY` resets `tiredness = 0`).

### Server Design Choice (Assumption)
- Scale: `0` (full stamina) to `100` (exhausted).
- **Participating players**: `tiredness = min(100, tiredness + max(5, round(20 * min(play_time, 90) / 90)))` (~20 tiredness per full 90' match).
- **Rested players** (owned players who did NOT participate in the match): passive recovery `tiredness = max(0, tiredness - 25)` per completed match, rewarding squad rotation.

---

## 6. Manager Contract & Contract Extension Option (`Norma`)

### Binary-Verified (`PES2018.exe` IDA Pro Hex-Rays)
- `myclub_coaches.contract_term` is stored in **matches** (`uint8`, `0x140C97607`, default `25`).
- `CMD_GET_MYCLUB_COACH_CONTRACT_NORMA` (`sub_1419A6590` @ `0x142576868..0x1425768D8`): returns `current_point_division`, `current_point_sim`, `current_point_vscom`, `norma_point_division`, `norma_point_sim`, `norma_point_vscom`, and `is_contract_end` (`YES`/`NO`).
- `CMD_GET_MYCLUB_COACHLIST` (`pack_myclub_coach`) also carries `current_point_division`, `current_point_sim`, and `current_point_vscom`.

### Server Design Choice (Assumption)
- Active squad's main manager (`coach_unique_id_list[0]`):
  - `contract_term = max(0, contract_term - 1)` per completed match.
  - Earns `WIN = +3`, `DRAW = +1`, `LOSE = 0` points toward `current_point_vscom` (target `norma_point_vscom = 15`).
  - **Free automatic extension**: When `contract_term` reaches `0` and any category has `current_point_* >= 15`, the manager's contract extends for free (`contract_term = 25`), `current_point_*` resets to `0`, and `is_contract_end = "NO"`. Otherwise when `contract_term == 0`, `is_contract_end = "YES"`.

---

## 7. Team Spirit & Tactical Link Affinity

### Binary-Verified (`PES2018.exe` IDA Pro Hex-Rays)
- `sub_1412DFB10` (`0x1412DFB10..0x1412DFBC1`): client computes Team Spirit (`1..99`) from the active manager's `adaptability_rate` (`0..100000`, where `100000 = 100.00%`) and each player's 14 tactical-link `concept` attributes (`0..99`).

### Server Design Choice (Assumption)
- Each `myclub_players` row stores `affinity` (`0..99`, default `80`, serialized into all 14 `concept` fields in `pack_myclub_player()`).
- Each completed match increases participating players' `affinity` by **`WIN = +3`, `DRAW = +2`, `LOSE = +1`** (clamped to `99`).
- Active manager's `adaptability_rate` increases by **`+2,500`** (`+2.50%`, clamped to `100,000`).
- Result: playing matches naturally grows Squad Team Spirit from ~`78` toward **`99`** without needing Tactical Training items.
