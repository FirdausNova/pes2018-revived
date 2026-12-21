# Custom Patch & Database Rules — PES 2018 Revived

`pes18_revived` is **100% patch-agnostic**: it distributes **zero** copyrighted game files and does **not** hardcode any third-party patch name or filename. It works identically with vanilla **Data Pack 4.00** or **any custom CPK patch** (community license packs, season updates, or self-authored CPKs).

This guide documents the **native `PES2018.exe` (PC x64 Patch 1.05.00 / Data Pack 4.00) engine rules** that govern custom CPK patches, how `pes18_server` automatically adapts to any patch stack, what is safe vs. unsafe to modify for online play, and how to diagnose common patch issues.

---

## 1. How `PES2018.exe` Mounts CPK Patches (`download/DpFileList.bin`)

`PES2018.exe` uses CRIWARE CriFs virtual filesystem layering. Files are resolved from **bottom to top** (highest priority wins):

| Priority | Source | Location | Purpose |
|---:|---|---|---|
| 1 (Lowest) | Base Game CPKs | `Data/dt10_x64.cpk` .. `dt44_all.cpk` | Vanilla PES 2018 database, kits, faces, stadiums, UI |
| 2 | Official Data Packs | `download/dt80_100E_x64.cpk` .. `dt80_400E_x64.cpk` | Official Konami DP 1.00–4.00 updates |
| 3 | **Custom Patch CPKs** | `download/*.cpk` listed in `download/DpFileList.bin` | Community / custom licenses, kits, rosters, faces, stadiums |
| 4 (Highest) | **LiveUpdate** | `LIVE00000000` (from server `/dlc/`) | Server-pushed `common/etc/pesdb/` weekly/roster overlay |

### Exact `DpFileList.bin` Binary Rules
- **Fixed size**: **`3,080` bytes** (`8`-byte header `<II` = `(version, entry_count)` + up to `64` × `48`-byte slots).
- **Slot layout (`48` bytes)**: `<I` `dp_ver` + `<I` `exe_ver` + `36`-byte null-padded ASCII filename + `<I` `enabled` (`1` = active, `0` = skipped).
- **Last enabled entry wins**: if CPK #5 and CPK #12 both contain `common/etc/pesdb/Player.bin`, `PES2018.exe` loads CPK #12's copy.
- **Official Data Pack slots stay first**: keep `dt80_100E_x64.cpk` (`100 / 10200`) through `dt80_400E_x64.cpk` (`400 / 10500`) at the top of `DpFileList.bin`, and append custom patch CPKs below them (`dp_ver = 0, exe_ver = 0` or `400 / 10500`).
- **Executable compatibility**: `PES2018.exe` must remain **PC x64 Patch 1.05.00** (Data Pack 4.00); do not mix Data Pack 1–3 binaries with a Patch 1.05.00 server.
- **CPK packing rules** (when authoring your own CPK): standard CRIWARE CPK2 format, unencrypted TOC, aligned to `2048` bytes, internal paths lowercase/POSIX (`common/etc/pesdb/Player.bin`, `common/render/symbol/...`). `pes18_server/cpk.py` supports both reading and writing valid PES 2018 CPKs and `DpFileList.bin`.

### How `pes18_server` Auto-Discovers Any Custom Patch (Zero Hardcoding)
- On startup (and via **Rescan Local CPK** in `/admin`), [cpk_scanner.py](../pes18_server/myclub_store/cpk_scanner.py) reads `download/DpFileList.bin` in **reverse order** (highest priority first) from `PES18_GAME_DIR` (or `pes_game_dir` in `config.json`).
- **Split-CPK overlay support**: even if a custom patch puts `Player.bin` in CPK A, `Team.bin` in CPK B, and leaves `Coach.bin` / `Country.bin` / `CompetitionEntry.bin` in `dt80_400E_x64.cpk` or `dt10_x64.cpk`, each `common/etc/pesdb/*.bin` file is resolved individually through the full `DpFileList.bin` → `dt80_400E_x64.cpk` → `Data/dt10_x64.cpk` stack — matching `PES2018.exe`'s own virtual filesystem.
- If no local PES 2018 directory is configured (e.g. headless Linux server / CI), the server falls back cleanly to its built-in 87-player numeric DP4 pool.

---

## 2. Binary `common/etc/pesdb/*.bin` Engine Rules (`PES2018.exe` Verified)

Database `.bin` files inside PES 2018 CPKs are either raw fixed-width record arrays or zlib-compressed with a 16-byte `...WESYS` header (magic `b"WESYS"` at bytes `3..8`, zlib stream starting at byte `16`). Any custom patch must preserve these native record layouts:

| File | Record Size | Key Offsets / Rules (`PES2018.exe` Verified) |
|---|---:|---|
| `Player.bin` | `192` bytes | `player_id` at offset `8` (`<I`); `nation_id` = `u32[3] & 0x1FF`; registered position = `(u32[9] >> 9) & 0xF` (`0..12`); abilities unpacked via `sub_141273490`; Lv. 30 OVR computed via `sub_141B1AC30` (exact match for roulette ball colors: `White <70`, `Bronze 70–74`, `Silver 75–79`, `Gold 80–84`, `Black 85+`); display name at `144..192` (fallback `98..144`), Japanese name at `52..98`. |
| `Team.bin` | `1,400` bytes | `team_id` at offset `8` (`<I`); English club name at `24..94`; **team classification nibble** `ttype = (u32_at_20 >> 8) & 0xF`: `0/1` = National teams & standard league clubs, **`2` = Classic / Legend teams**, `4/5/6/12/14` = Other/Continental clubs, **`10` = Master League Default teams**. |
| `PlayerAssignment.bin` | `16` bytes | `<4I` `(_, player_id, team_id, _)`. Links players to clubs (`team_id >= 100`) and national teams (`1..99`). |
| `CompetitionEntry.bin` | `12` bytes | `<I4H` `(team_id, _u1, _entry_id, _u2, comp_id)`. Maps clubs to domestic leagues used by myClub Scouts: `15=LEAGUE_ENG`, `16=LEAGUE_ITA`, `17=LEAGUE_SPA`, `18=LEAGUE_FRA`, `19=LEAGUE_NET`, `20=LEAGUE_POR`, `21=LEAGUE_BRA`, `22=LEAGUE_ARG`, `23=LEAGUE_CHL`, `11/12=LEAGUE_OTHER_EURO`. |
| `SpecialPlayerAssignment.bin` | `8` bytes | `<IHH` `(player_id, slot, kind)`. `kind 1..4` = `ML_NEWFACE_*` (Master League youth regens), **`kind 5` = `EXTRA` (official myClub Legends)**, **`kind 6` = `MONTAGE_PRESET` (`FACE EDIT 01..18`)**, `kind 7` = `JAPAN_RESERVE`. |
| `PlayerDeleteList.bin` | `4` bytes | `<I` `player_id`. Players marked deleted/retired by Konami or the patch; excluded from myClub pools. |
| `Coach.bin` | `108` bytes | `<I` `coach_id` at offset `0`; English manager name at `62..108`. **Engine rule**: any `coach_id` missing from active `Coach.bin` renders as an **invisible silhouette with blank name** unless registered via `CMD_GET_MYCLUB_SPECIAL_COACH_DATA_LIST`. |
| `Country.bin` | `1,348` bytes | `country_id = (u32_at_0 >> 10) & 0x1FF`; English nation name at `288..358` (fallback `218..288`). |
| `Tactics.bin` / `TacticsFormation.bin` | variable | `Coach.bin` managers use `formation_data = ""` so `PES2018.exe` loads real local tactics (`sub_140DF0450`); special/starter managers require exact 1056-byte Base64 `formation_data` (two 396-byte Offensive/Defensive halves, 33 × 12-byte `<IHBBI` records). |

---

## 3. Reserved IDs, Legends & Manager Rules for Patch Authors

1. **Preserve Starter Clone IDs (`55249..55271`)**
   - Konami's original myClub White-ball starter squad (*I. Hettich* .. *A. Hervey*) uses `gameplayer_id 55249..55271`. Custom patches should **not** delete or repurpose these 23 IDs; otherwise freshly created myClub clubs will load missing/corrupted starter cards.
2. **Avoid Replacing Core `Coach.bin` IDs Without Keeping `Coach.bin` Consistent**
   - `pes18_server` automatically filters `MARKET_COACHES` against the active CPK's `Coach.bin` IDs (`get_active_coach_ids()`), so deleting a vanilla coach ID will never show an invisible silhouette in `Hire New Managers` — that entry is simply skipped cleanly.
   - Initial onboarding starter managers (**SABATINI**, **ARAMBURU**, **FISCHER**, **ROLDAN**, `coach_id 900001..900004`) are registered dynamically over the wire via `CMD_GET_MYCLUB_SPECIAL_COACH_DATA_LIST` and do not depend on `Coach.bin`, so they work on **every** patch.
3. **Automatic Legend vs. Regular Player Separation (Patch-Agnostic)**
   - The server classifies players strictly using PES 2018's own binary metadata:
     - **Legends (`is_legend = True`)**: `Team.bin` Classic teams (`ttype == 2`), `SpecialPlayerAssignment.bin` (`kind == 5`), the 42 numeric DP4 Legend IDs, or `★` name prefix.
     - **Dummy / Fake Players (excluded completely)**: `ML_NEWFACE_*` (`kind 1..4`), `MONTAGE_PRESET` (`kind 6` / `FACE EDIT`), Master League Default squads (`ttype == 10`), `PES UNITED` / `WE UNITED` (`team_id 199, 200`), starter clones (`55249..55271`), and `PlayerDeleteList.bin`.
   - **Rule**: Legends are **excluded from all Scouts, Top Agents, Welcome Special Agent, and regular Special Agents** (authentic Konami myClub behavior). To offer Legends in-game, enable the **`Legends / Classics`** (`LEAGUE_LEGENDS`) filter or pick them manually in `/admin` → *myClub Special Agent Editor*.
4. **Loan Players (`LOAN_PLAYERS`)**
   - Default loan IDs (`2586`, `35496`, `40002`, `3997`, `36718`, `36998`, `45023`, `40323`) use standard DP4 player IDs present across vanilla DP4 and standard custom patches. If a radical overhaul patch deletes one of those IDs, update `LOAN_PLAYERS` accordingly.

---

## 4. What Is Safe vs. Unsafe to Modify (Database vs. Cosmetic Matrix)

| Asset Category | Internal CPK Path(s) | Must Match Across All P2P Players? | Notes |
|---|---|:-:|---|
| **Database Tables** (`Player`, `Team`, `PlayerAssignment`, `Coach`, `Tactics*`, `Competition*`) | `common/etc/pesdb/*.bin` | **YES (Mandatory)** | Deterministic lockstep P2P simulation requires identical stats, rosters, and formations on both PCs; mismatches cause immediate disconnect/desync. |
| **Gameplay Mods** (`dt18_x64.cpk` physics/AI edits) | `Data/dt18_x64.cpk` or `common/match/` | **YES (Mandatory)** | Different ball physics or AI logic immediately breaks P2P lockstep. Keep vanilla `dt18_x64.cpk` unless every player installs the exact same gameplay mod. |
| **Kits, Club Emblems & League Logos** | `common/character0/model/character/uniform/`, `common/render/symbol/` | Recommended | Purely visual (does not desync matches), but syncing ensures both players see authentic licensed kits and badges. |
| **Faces & Minifaces** | `common/character0/model/character/face/`, `common/render/symbol/player/` | Optional | Purely visual. Missing face IDs safely fall back to generic models/silhouettes. |
| **Scoreboards & Broadcast Overlays** | `common/menu/flash/`, `common/render/symbol/scoreboard/` | **No (Client-Local)** | Safe to remove or swap per PC if you prefer the original PES 2018 scoreboard. |
| **Menu / Tournament Themes (e.g. World Cup UI)** | `common/menu/`, `common/movie/` | **No (Client-Local)** | Safe to strip from custom patch CPKs to restore original PES 2018 menus without affecting online play. |
| **Stadiums, Turfs, Adboards & Audio/Chants** | `common/bg/model/bg/`, `common/sound/` | **No (Client-Local)** | Purely visual/audio. (Avoid selecting a custom stadium ID that the other player does not have installed.) |

### Stripping Unwanted Scoreboards or Menu Themes from Any Patch
Because PES 2018 resolves CPKs per-file in `DpFileList.bin`, removing an unwanted theme or scoreboard requires **zero database edits**:
- Either disable/remove the cosmetic CPK (e.g. a dedicated `*_gfx.cpk` / `*_menu.cpk` / `*_scoreboard.cpk`) in `DpFileList.bin`, **or**
- Repack that CPK excluding only the unwanted `common/menu/...` / `scoreboard` asset paths while keeping all `common/etc/pesdb/` and kit/logo assets untouched.

---

## 5. `EDIT00000000` (Option Files) vs. CPKs vs. `LIVE00000000` (LiveUpdate)

This is one of the most common misunderstandings in PES 2018 modding:

1. **Why an Option File (`Documents/.../save/EDIT00000000`) Is NOT Enough for Online Modes**
   - `PES2018.exe` deliberately **ignores** `EDIT00000000` roster/stat edits in online modes (`Quick Match`, `Online Divisions`, `Online Competition`, `PES League`, `myClub`) to prevent stat-cheating.
   - To have licensed club names, rosters, kits, and logos in **online** modes, they **must** live inside mounted **CPKs** (`download/DpFileList.bin`) and/or the server's **LiveUpdate (`LIVE00000000`)**.
2. **How LiveUpdate (`LIVE00000000`) Interacts with Custom Patches**
   - When a client downloads `LIVE00000000` from `/dlc/` (via *Apply Live Update* or login sync), `PES2018.exe` overlays its `common/etc/pesdb/` files **above** `DpFileList.bin`.
   - **Rule**: Whenever you switch or update your custom patch database, regenerate `dlc/LIVE00000000` from your active CPK using [tools/build_liveupdate_cpk.py](../tools/build_liveupdate_cpk.py) so *Apply Live Update* stays 100% in sync with your custom patch instead of reverting rosters/names back to vanilla DP4.
3. **Never Commit Game/Patch Files to Git**
   - Keep `.cpk`, `.bin` databases, and `LIVE00000000` out of the repository. Distribute patch packs separately or over LAN/HTTP with `tools/install_patch.py`.

---

## 6. Troubleshooting Common Custom Patch Issues

| Symptom | Exact `PES2018.exe` Cause | Fix |
|---|---|---|
| **Invisible manager** (blank name + teal silhouette) in `Hire New Managers` | Server sent a `coach_id` that your custom patch deleted from `Coach.bin`. | Ensure `PES18_GAME_DIR` points to your patched install and click **Rescan Local CPK** in `/admin` (server auto-filters missing `Coach.bin` IDs). |
| **Wrong ball color / OVR mismatch** in myClub ball-spin vs. player card | Server is reading vanilla DP4 / fallback pool instead of your active patch's `Player.bin`. | Point `PES18_GAME_DIR` (or `config.json` `pes_game_dir`) to the patched PES 2018 folder so `cpk_scanner.py` reads your patch's `DpFileList.bin`. |
| **Legends or `FACE EDIT` players appearing in Scouts** | Patch assigned Classics without setting `Team.bin` `ttype == 2` or `SpecialPlayerAssignment.bin` `kind == 5`. | Verify Classic teams in `Team.bin` have `(u32_at_20 >> 8) & 0xF == 2` and dummy presets remain in `SpecialPlayerAssignment.bin` (`kind 1..4, 6`). |
| **Immediate disconnect / desync right after kickoff** in 1v1 P2P | Player 1 and Player 2 have mismatched `common/etc/pesdb/*.bin` or `dt18_x64.cpk`. | Sync the exact same database CPKs and `DpFileList.bin` to all PCs with `tools/install_patch.py`. |
| **Generic logos/kits on Player 2** | Player 2 only received `LIVE00000000` (database only) without the kit/emblem CPKs. | Install the patch's kit/emblem CPKs + `DpFileList.bin` on Player 2 using `tools/install_patch.py`. |
| **"Live Update Downloading" loop or reverted team names** | `dlc/LIVE00000000` on server was built from a different database or mismatched version. | Rebuild `dlc/LIVE00000000` from your active CPK using `tools/build_liveupdate_cpk.py` and restart the server. |

---

## 7. Installing, Syncing & Verifying Any Custom Patch

### A. Point the Server to Your Patched PES 2018 Install
Set `PES18_GAME_DIR` (or `pes_game_dir` in `config.json`) before starting `run_server.py`:
```powershell
$env:PES18_GAME_DIR = "D:\Games\Pro Evolution Soccer 2018"
python run_server.py
```
Check the startup log to confirm your active CPK stack was detected automatically:
```text
Loaded <N> players (<R> regular, <L> legends), <C> clubs, <K> nations, <M> coaches from <active_db.cpk>
myClub player catalog: Custom Patch CPK (<active_db.cpk>) (<N> players)
```
After swapping CPKs at runtime, click **Rescan Local CPK** in `/admin` (no server restart required).

### B. Sync the Same Patch Cleanly Across Player PCs (`tools/install_patch.py`)
```powershell
# Copy/sync patch CPKs + auto-generate DpFileList.bin (backs up original DpFileList.bin first)
python tools/install_patch.py install --target "D:\PES2018-Player2" --from-dir "E:\Pro Evolution Soccer 2018\download"

# Same-drive zero-extra-disk-space sync using NTFS hardlinks
python tools/install_patch.py install --target "E:\PES2018-Player2" --from-dir "E:\Pro Evolution Soccer 2018\download" --hardlink

# Or publish patch_manifest.json + CPKs over LAN/HTTP and sync remotely
python tools/install_patch.py make-manifest --download-dir "E:\Pro Evolution Soccer 2018\download" --out dlc/patch_manifest.json
python tools/install_patch.py install --target "D:\PES2018-Player2" --from-server "http://<server-ip>/dlc"

# Roll back cleanly to vanilla DP4 DpFileList.bin
python tools/install_patch.py uninstall --target "D:\PES2018-Player2"
```

### C. 6-Point Verification Checklist for Any New Custom Patch
1. **Server Startup Log**: Confirm your patch's DB CPK is auto-detected via `DpFileList.bin` with non-zero `regular`, `legends`, `clubs`, and `coaches` counts.
2. **myClub Scouts**: Open **Contract → Scouts → Available Players** — verify **0 Legends**, **0 `FACE EDIT` dummies**, and exact ball-tier OVR parity.
3. **myClub Managers**: Open **Contract → Hire New Managers** — verify every manager row shows a real name and portrait (no invisible silhouettes).
4. **myClub Onboarding**: Verify **SABATINI / ARAMBURU / FISCHER / ROLDAN** and starter White-ball squad (`55249..55271`) render cleanly.
5. **LiveUpdate**: Verify login completes without looping and licensed club names/rosters stay intact after *Apply Live Update*.
6. **2-Client P2P Match**: Complete one 1v1 match (kickoff → goal → full-time) between two PCs on the synced patch to confirm zero lockstep desync.
